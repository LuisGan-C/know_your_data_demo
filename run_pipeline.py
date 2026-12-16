"""KnowYourData analytics pipeline entry point.

Stages:

    python run_pipeline.py --stage extract                  # incremental (full on first run)
    python run_pipeline.py --stage extract --full-refresh   # re-read everything
    python run_pipeline.py --stage extract --models sale.order account.move
    python run_pipeline.py --stage extract --check          # validate config vs Odoo, no writes
    python run_pipeline.py --stage transform                # bronze -> silver -> gold (kyd_build.duckdb)
    python run_pipeline.py --stage dq                       # DQ tests; swap in as kyd.duckdb if all pass
    python run_pipeline.py --stage publish                  # gold-only data/publish/kyd_gold.duckdb
    python run_pipeline.py --stage all                      # extract -> transform -> dq -> publish
    python run_pipeline.py --stage status                   # last runs and watermarks

Connection settings come from .env (ODOO_URL, ODOO_DB, ODOO_API_KEY, ODOO_TRANSPORT).
The pipeline only ever reads from Odoo.
"""

from __future__ import annotations

import argparse
import logging
import sys

from common.logging_utils import setup_logging
from common.settings import load_extract_settings, load_transform_settings
from extract.config import load_extract_config
from extract.ops import OpsStore
from extract.runner import Extractor, new_run_id
from extract.sources import make_source
from metrics.publish import publish_gold
from transform.build import build_warehouse, swap_in, warehouse_paths
from transform.dq import run_dq

log = logging.getLogger("run_pipeline")


def _ops(settings) -> OpsStore:  # noqa: ANN001
    return OpsStore(settings.data_dir / "warehouse" / "ops.duckdb")


def stage_extract(args: argparse.Namespace) -> int:
    settings = load_extract_settings()
    config = load_extract_config()
    specs = config.select(args.models)
    source = make_source(settings)
    run_id = new_run_id()

    if args.check:
        extractor = Extractor(source, settings, config, ops=None, run_id=run_id)  # type: ignore[arg-type]
        log.info("Odoo %s via %s at %s/%s", source.server_version(), source.name, settings.url, settings.db)
        rows = extractor.check(specs)
        for model, status, detail in rows:
            print(f"{status:<5} {model:<28} {detail}")
        failed = sum(1 for _, s, _ in rows if s == "FAIL")
        print(f"\n{len(rows) - failed}/{len(rows)} models OK" + (f", {failed} FAILED" if failed else ""))
        return 1 if failed else 0

    ops = _ops(settings)
    try:
        extractor = Extractor(source, settings, config, ops, run_id=run_id, full_refresh=args.full_refresh)
        results = extractor.run(specs)
    finally:
        ops.close()

    print(f"\nRun {run_id}  ({settings.data_dir / 'bronze'})")
    print(f"{'model':<28}{'mode':<13}{'rows':>10}{'in Odoo':>10}{'sec':>8}  status")
    for r in results:
        count = f"{r.odoo_count:,}" if r.odoo_count is not None else "-"
        print(f"{r.model:<28}{r.mode:<13}{r.rows:>10,}{count:>10}{r.seconds:>8.1f}  {r.status}"
              + (f"  ({r.message})" if r.message else ""))  # fmt: skip
    failed = [r for r in results if r.status == "failed"]
    total = sum(r.rows for r in results)
    print(f"\n{len(results) - len(failed)}/{len(results)} models OK, {total:,} rows"
          + (f"; FAILED: {', '.join(r.model for r in failed)}" if failed else ""))  # fmt: skip
    return 1 if failed else 0


def stage_transform(_args: argparse.Namespace) -> int:
    counts = build_warehouse(load_transform_settings(), load_extract_config())
    print("\nGold tables:")
    for table, n in counts.items():
        print(f"  {table:<28}{n:>10,}")
    return 0


def stage_dq(_args: argparse.Namespace) -> int:
    """DQ tests on the build; swap it in as the live warehouse only if all pass."""
    settings = load_transform_settings()
    paths = warehouse_paths(settings.data_dir)
    run_id = new_run_id()
    results = run_dq(paths["build"], paths["build"].parent / "dq_report.xml")
    ops = OpsStore(paths["ops"])
    try:
        ops.start_run(run_id, "dq", "", "", "", False)
        ops.log_dq(run_id, results)
        failed = [r for r in results if r[1] == "failed"]
        passed = sum(1 for r in results if r[1] == "passed")
        skipped = sum(1 for r in results if r[1] == "skipped")
        ok = not failed and passed > 0
        ops.finish_run(run_id, "ok" if ok else "failed",
                       f"{passed} passed, {len(failed)} failed, {skipped} skipped")  # fmt: skip
    finally:
        ops.close()
    for test, _, message in failed:
        print(f"FAIL  {test}\n      {message}")
    print(f"\nDQ: {passed} passed, {len(failed)} failed, {skipped} skipped")
    if not ok:
        print(f"Build NOT swapped in; the live warehouse ({paths['live'].name}) is unchanged.")
        return 1
    swap_in(settings)
    print(f"Swapped in: {paths['live']}")
    return 0


def stage_publish(_args: argparse.Namespace) -> int:
    """Copy the live warehouse's gold tables into data/publish/kyd_gold.duckdb (+ manifest)."""
    settings = load_transform_settings()
    manifest = publish_gold(warehouse_paths(settings.data_dir)["live"], settings.data_dir / "publish")
    print(f"\nPublished {settings.data_dir / 'publish' / manifest['file']}: data as of {manifest['data_as_of']}, "
          f"{len(manifest['tables'])} tables, {manifest['size_bytes'] / 1e6:.1f} MB, sha256 {manifest['sha256'][:12]}")  # fmt: skip
    return 0


def stage_all(args: argparse.Namespace) -> int:
    """extract -> transform -> dq (+ swap) -> publish. Stops at the first failing stage."""
    for stage in (stage_extract, stage_transform, stage_dq, stage_publish):
        code = stage(args)
        if code:
            return code
    return 0


def stage_status(_args: argparse.Namespace) -> int:
    settings = load_extract_settings()
    ops = _ops(settings)
    try:
        print("Last runs:")
        print(ops.con.sql(
            "SELECT run_id, stage, transport, odoo_version, full_refresh, status, "
            "date_diff('second', started_at, finished_at) AS seconds, message "
            "FROM pipeline_runs ORDER BY run_id DESC LIMIT 5"))  # fmt: skip
        print("Last run per model:")
        print(ops.con.sql(
            "SELECT model, mode, rows_extracted, odoo_count, since, max_write_date, status "
            "FROM extract_log WHERE run_id = (SELECT max(run_id) FROM pipeline_runs WHERE stage = 'extract') "
            "ORDER BY model"))  # fmt: skip
    finally:
        ops.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="KnowYourData pipeline")
    parser.add_argument("--stage", required=True, choices=["extract", "transform", "dq", "publish", "all", "status"])
    parser.add_argument("--models", nargs="+", help="only these Odoo models (default: all configured)")
    parser.add_argument("--full-refresh", action="store_true", help="ignore watermarks and read every row")
    parser.add_argument("--check", action="store_true", help="validate config/odoo_models.yaml against Odoo")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    setup_logging(logging.DEBUG if args.verbose else logging.INFO)
    stages = {"extract": stage_extract, "transform": stage_transform, "dq": stage_dq, "publish": stage_publish,
              "all": stage_all, "status": stage_status}
    return stages[args.stage](args)


if __name__ == "__main__":
    sys.exit(main())
