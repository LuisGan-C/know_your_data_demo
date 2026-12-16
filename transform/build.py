"""Build the warehouse: bronze -> silver -> gold, then swap it in after the DQ checks.

Files in data/warehouse/:
    kyd_build.duckdb   rebuilt from scratch on every build (silver + gold schemas)
    kyd.duckdb         the live warehouse; replaced by the build only after DQ passes
    ops.duckdb         run log, watermarks, DQ results (never published)

Readers never see a half-built warehouse, and a failed build leaves the live
file untouched.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from string import Template

import duckdb

from common.settings import TransformSettings
from extract.config import ExtractConfig
from extract.ops import utc_now
from transform.silver import build_silver, table_name

log = logging.getLogger(__name__)

GOLD_SQL_DIR = Path(__file__).parent / "sql" / "gold"


def warehouse_paths(data_dir: Path) -> dict[str, Path]:
    wh = data_dir / "warehouse"
    return {"build": wh / "kyd_build.duckdb", "live": wh / "kyd.duckdb", "ops": wh / "ops.duckdb"}


def _sql_literal(value: str) -> str:
    return value.replace("'", "''")


def _targets_source(path: Path) -> str:
    if path.exists():
        return (f"read_csv('{_sql_literal(path.as_posix())}', header = true, "
                "types = {'month': 'VARCHAR', 'salesperson_login': 'VARCHAR'})")  # fmt: skip
    log.warning("Targets file %s not found: targets_monthly will be empty.", path)
    return "(SELECT NULL::VARCHAR AS month, NULL::VARCHAR AS salesperson_login, NULL::DOUBLE AS target_amount WHERE false)"


def _last_extract(ops_path: Path) -> tuple[str, str]:
    """(run_id, odoo_version) of the latest extraction run, for the freshness stamp."""
    if not ops_path.exists():
        return "", ""
    con = duckdb.connect(str(ops_path), read_only=True)
    try:
        row = con.execute("SELECT run_id, odoo_version FROM pipeline_runs WHERE stage = 'extract' "
                          "ORDER BY run_id DESC LIMIT 1").fetchall()  # fmt: skip
    finally:
        con.close()
    return (row[0][0], row[0][1] or "") if row else ("", "")


def _expected_counts(con: duckdb.DuckDBPyConnection, config: ExtractConfig, bronze_dir: Path) -> None:
    """silver.meta_counts: silver rows vs ids Odoo reported in the latest id list (DQ input)."""
    con.execute("CREATE OR REPLACE TABLE silver.meta_counts (model VARCHAR, silver_rows BIGINT, odoo_ids BIGINT)")
    for spec in config.models:
        id_runs = sorted(p for p in (bronze_dir / "_ids" / spec.folder).glob("run=*") if not p.name.endswith(".tmp"))
        exists = con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'silver' "
                             "AND table_name = ?", [table_name(spec.model)]).fetchall()[0][0]  # fmt: skip
        if not id_runs or not exists:
            continue
        con.execute(
            f"INSERT INTO silver.meta_counts SELECT '{spec.model}', (SELECT count(*) FROM silver.{table_name(spec.model)}), "
            f"(SELECT count(*) FROM read_parquet('{id_runs[-1].as_posix()}/ids.parquet'))"
        )


def build_warehouse(settings: TransformSettings, config: ExtractConfig) -> dict[str, int]:
    """Rebuild kyd_build.duckdb from bronze. Returns {gold table: rows}."""
    paths = warehouse_paths(settings.data_dir)
    for p in (paths["build"], paths["build"].with_suffix(".duckdb.wal")):
        p.unlink(missing_ok=True)
    run_id, odoo_version = _last_extract(paths["ops"])
    params = {
        "built_at": utc_now().isoformat(sep=" "),
        "extract_run_id": _sql_literal(run_id),
        "odoo_version": _sql_literal(odoo_version),
        "timezone": _sql_literal(settings.timezone),
        "segment_tag": _sql_literal(settings.segment_tag),
        "targets_source": _targets_source(settings.targets_csv),
    }
    con = duckdb.connect(str(paths["build"]))
    try:
        # Session-only helpers: UTC datetimes from Odoo -> local business dates.
        con.execute("SET TimeZone = 'UTC'")
        tz = params["timezone"]
        con.execute(f"CREATE OR REPLACE TEMP MACRO local_ts(ts) AS timezone('{tz}', ts AT TIME ZONE 'UTC')")
        con.execute(f"CREATE OR REPLACE TEMP MACRO local_date(ts) AS CAST(timezone('{tz}', ts AT TIME ZONE 'UTC') AS DATE)")

        build_silver(con, config, settings.data_dir / "bronze")
        _expected_counts(con, config, settings.data_dir / "bronze")
        for sql_file in sorted(GOLD_SQL_DIR.glob("*.sql")):
            sql = Template(sql_file.read_text(encoding="utf-8")).substitute(params)
            log.info("gold: %s", sql_file.name)
            con.execute(sql)
        tables = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables "
                                            "WHERE table_schema = 'gold' ORDER BY 1").fetchall()]  # fmt: skip
        counts = {t: con.execute(f"SELECT count(*) FROM gold.{t}").fetchall()[0][0] for t in tables}
        as_of = con.execute("SELECT data_as_of FROM gold.meta_freshness").fetchall()[0][0]
    finally:
        con.close()
    for t, n in counts.items():
        log.info("gold.%s: %s rows", t, f"{n:,}")
    log.info("Built %s (data as of %s).", paths["build"], as_of)
    return counts


def swap_in(settings: TransformSettings) -> Path:
    """Replace the live warehouse with the build (call only after DQ passed)."""
    paths = warehouse_paths(settings.data_dir)
    if not paths["build"].exists():
        raise FileNotFoundError(f"No build to swap in: {paths['build']}")
    try:
        os.replace(paths["build"], paths["live"])
    except PermissionError as exc:
        raise RuntimeError(f"Could not replace {paths['live']}: is it open in another program "
                           "(dashboard, DuckDB CLI)? Close it and run the dq stage again.") from exc  # fmt: skip
    log.info("Swapped in: %s", paths["live"])
    return paths["live"]
