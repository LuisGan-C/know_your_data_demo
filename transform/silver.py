"""Silver: one clean table per extracted Odoo model, generated from config/odoo_models.yaml.

For each model, `silver.<model_with_underscores>` (e.g. silver.sale_order_line) holds:
- incremental models: the latest version of every id across all bronze runs
  (highest write_date, then latest run), restricted to the ids that exist in
  Odoo according to the most recent id list (so deleted records disappear);
- snapshot models (stock.quant): the rows of the most recent run only.

Columns are bronze's, minus the bookkeeping `_extracted_at`. Datetimes stay in
UTC here; gold converts them to local dates with the `local_date()` macro.
Many2one `<field>_name` columns are kept for convenience, but gold takes entity
names from the dimension tables: a `_name` copied onto an old row is not
refreshed when the referenced record is renamed.
"""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb

from extract.config import ExtractConfig, ModelSpec

log = logging.getLogger(__name__)


def table_name(model: str) -> str:
    return model.replace(".", "_")


def _runs(folder: Path) -> list[Path]:
    """Completed run folders (run=<id>, not .tmp), oldest first."""
    return sorted(p for p in folder.glob("run=*") if p.is_dir() and not p.name.endswith(".tmp"))


def silver_sql(spec: ModelSpec, bronze_dir: Path) -> str | None:
    """SELECT for one model's silver table, or None when bronze has no data for it."""
    runs = _runs(bronze_dir / spec.folder)
    if not runs:
        return None
    if spec.mode == "snapshot":
        files = f"{runs[-1].as_posix()}/*.parquet"
        return f"SELECT * EXCLUDE (_extracted_at) FROM read_parquet('{files}')"
    files = f"{(bronze_dir / spec.folder).as_posix()}/run=*/*.parquet"
    id_runs = _runs(bronze_dir / "_ids" / spec.folder)
    exists = f"AND id IN (SELECT id FROM read_parquet('{id_runs[-1].as_posix()}/ids.parquet'))" if id_runs else ""
    # `filename` lets us skip *.tmp folders that a crashed run may have left behind.
    return f"""
        SELECT * EXCLUDE (_extracted_at, filename)
        FROM read_parquet('{files}', union_by_name = true, filename = true)
        WHERE filename NOT LIKE '%.tmp%' {exists}
        QUALIFY row_number() OVER (PARTITION BY id ORDER BY write_date DESC, _run_id DESC) = 1
    """


def build_silver(con: duckdb.DuckDBPyConnection, config: ExtractConfig, bronze_dir: Path) -> dict[str, int]:
    """Create every silver table; return {table: rows}."""
    con.execute("CREATE SCHEMA IF NOT EXISTS silver")
    counts: dict[str, int] = {}
    for spec in config.models:
        sql = silver_sql(spec, bronze_dir)
        name = table_name(spec.model)
        if sql is None:
            if not spec.optional:
                raise RuntimeError(f"No bronze data for {spec.model}; run the extract stage first.")
            log.info("silver.%s: skipped (optional model, no bronze data)", name)
            continue
        con.execute(f"CREATE OR REPLACE TABLE silver.{name} AS {sql}")
        counts[name] = con.execute(f"SELECT count(*) FROM silver.{name}").fetchall()[0][0]
        log.info("silver.%s: %s rows", name, f"{counts[name]:,}")
    return counts
