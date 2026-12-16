"""Synthetic data generator CLI.

Usage (from the project root):
    python run_generator.py plan-master            # build data/scenario/master/*.csv (no Odoo)
    python run_generator.py load-master            # load master data into the demo Odoo (writes)
    python run_generator.py verify-master          # reconcile Odoo vs plan (read-only)
    python run_generator.py master                 # plan + load + verify
    python run_generator.py update-master          # push plan text fixes + segment tags to Odoo (writes) + verify
    python run_generator.py plan-tx                # simulate transactions (no Odoo) + report
    python run_generator.py report [--as-of DATE]  # expected KPIs + planted-insight checks
    python run_generator.py load-tx [--until DATE] # replay the plan into Odoo (writes; resumable) + verify
    python run_generator.py verify-tx              # reconcile Odoo transactions vs plan (read-only)

Target database comes from .env (ODOO_DB). The generator refuses to write to a
database whose name does not start with "kyd_" to avoid touching a real instance.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import date, timedelta

from check_odoo import print_report
from common.logging_utils import setup_logging
from common.odoo_client import OdooClient
from common.settings import load_odoo_settings
from generator.config import SCENARIO_DIR, ScenarioConfig
from generator.load_master import load_master
from generator.load_transactions import TransactionLoader
from generator.plan_master import build_master, read_master, summarize_master, write_master
from generator.plan_report import build_report
from generator.plan_simulation import build_plan, read_plan, write_plan
from generator.update_master import update_master
from generator.verify_master import verify_master
from generator.verify_transactions import verify_transactions

log = logging.getLogger("run_generator")

SAFE_DB_PREFIX = "kyd_"


def writable_client() -> OdooClient:
    settings = load_odoo_settings()
    if not settings.db.startswith(SAFE_DB_PREFIX):
        raise SystemExit(f"Refusing to write to database '{settings.db}': generator only writes to '{SAFE_DB_PREFIX}*'.")
    log.info("Target: %s (database '%s')", settings.url, settings.db)
    return OdooClient.from_settings(settings, read_only=False, timeout=1800)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "command",
        choices=["plan-master", "load-master", "verify-master", "master", "update-master", "plan-tx", "report",
                 "load-tx", "verify-tx"],
    )
    parser.add_argument("--seed", type=int, help="override the scenario seed")
    yesterday = date.today() - timedelta(days=1)
    parser.add_argument("--as-of", type=date.fromisoformat, default=yesterday,
                        help="report date (default: yesterday)")  # fmt: skip
    parser.add_argument("--until", type=date.fromisoformat, default=yesterday,
                        help="load transactions up to this date (default: yesterday)")  # fmt: skip
    args = parser.parse_args(argv)
    setup_logging()

    cfg = ScenarioConfig() if args.seed is None else ScenarioConfig(seed=args.seed)
    started = time.perf_counter()

    if args.command in ("plan-master", "master"):
        frames = build_master(cfg)
        write_master(frames)
        print(summarize_master(frames))
    if args.command in ("load-master", "master"):
        frames = read_master()
        ids = load_master(writable_client(), cfg, frames)
        log.info("Loaded: %s", ", ".join(f"{k} {len(v)}" for k, v in ids.items()))
    if args.command == "update-master":
        update_master(writable_client(), cfg, read_master())
    failed = False
    if args.command in ("verify-master", "master", "update-master"):
        results = verify_master(OdooClient.from_settings(load_odoo_settings()), cfg, read_master())
        print_report(results)
        failed = any(c.status == "FAIL" for c in results)
    if args.command == "plan-tx":
        plan = build_plan(cfg, read_master())
        write_plan(plan)
    if args.command in ("plan-tx", "report"):
        report = build_report(cfg, read_master(), read_plan(), args.as_of)
        print(report.text)
        print_report(report.checks)
        (SCENARIO_DIR / "plan_report.txt").write_text(report.text, encoding="utf-8")
        failed = any(c.status == "FAIL" for c in report.checks)
    if args.command == "load-tx":
        loader = TransactionLoader(writable_client(), cfg, read_master(), read_plan())
        loader.load(args.until)
    if args.command in ("load-tx", "verify-tx"):
        results = verify_transactions(OdooClient.from_settings(load_odoo_settings()), read_master(), read_plan())
        print_report(results)
        failed = any(c.status == "FAIL" for c in results)

    log.info("Finished in %.1fs", time.perf_counter() - started)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
