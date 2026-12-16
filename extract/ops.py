"""Pipeline bookkeeping in data/warehouse/ops.duckdb: run log and watermarks.

Kept separate from the analytics warehouse so the gold file that gets published
never contains operational data.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import duckdb

DDL = """
CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id        VARCHAR PRIMARY KEY,
    stage         VARCHAR NOT NULL,
    source_key    VARCHAR NOT NULL,   -- '<odoo url>|<database>'
    transport     VARCHAR,
    odoo_version  VARCHAR,
    full_refresh  BOOLEAN,
    started_at    TIMESTAMP NOT NULL, -- UTC
    finished_at   TIMESTAMP,
    status        VARCHAR NOT NULL,   -- running | ok | failed
    message       VARCHAR
);
CREATE TABLE IF NOT EXISTS extract_log (
    run_id          VARCHAR NOT NULL,
    model           VARCHAR NOT NULL,
    mode            VARCHAR NOT NULL, -- full | incremental | snapshot | skipped
    since           TIMESTAMP,        -- write_date lower bound (incremental only)
    rows_extracted  BIGINT,
    odoo_count      BIGINT,           -- ids existing in Odoo at the end of the run
    max_write_date  TIMESTAMP,
    seconds         DOUBLE,
    status          VARCHAR NOT NULL, -- ok | failed | skipped
    message         VARCHAR,
    PRIMARY KEY (run_id, model)
);
CREATE TABLE IF NOT EXISTS dq_results (
    run_id    VARCHAR NOT NULL,
    test      VARCHAR NOT NULL,       -- pytest node id, e.g. test_reconciliation.py::test_dso
    outcome   VARCHAR NOT NULL,       -- passed | failed | skipped
    message   VARCHAR,
    PRIMARY KEY (run_id, test)
);
CREATE TABLE IF NOT EXISTS watermarks (
    source_key      VARCHAR NOT NULL,
    model           VARCHAR NOT NULL,
    max_write_date  TIMESTAMP NOT NULL, -- UTC, as stored by Odoo
    run_id          VARCHAR NOT NULL,
    updated_at      TIMESTAMP NOT NULL,
    PRIMARY KEY (source_key, model)
);
"""


def utc_now() -> dt.datetime:
    """Naive UTC timestamp, second precision (matches Odoo's write_date)."""
    return dt.datetime.now(dt.UTC).replace(tzinfo=None, microsecond=0)


class OpsStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.con = duckdb.connect(str(path))
        self.con.execute(DDL)

    def close(self) -> None:
        self.con.close()

    # -- runs ---------------------------------------------------------------------------
    def start_run(
        self, run_id: str, stage: str, source_key: str, transport: str, version: str, full_refresh: bool
    ) -> None:
        self.con.execute(
            "INSERT INTO pipeline_runs VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 'running', NULL)",
            [run_id, stage, source_key, transport, version, full_refresh, utc_now()],
        )

    def finish_run(self, run_id: str, status: str, message: str | None = None) -> None:
        self.con.execute(
            "UPDATE pipeline_runs SET finished_at = ?, status = ?, message = ? WHERE run_id = ?",
            [utc_now(), status, message, run_id],
        )

    def log_model(
        self,
        run_id: str,
        model: str,
        mode: str,
        *,
        since: dt.datetime | None = None,
        rows: int | None = None,
        odoo_count: int | None = None,
        max_write_date: dt.datetime | None = None,
        seconds: float | None = None,
        status: str = "ok",
        message: str | None = None,
    ) -> None:
        self.con.execute(
            "INSERT OR REPLACE INTO extract_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [run_id, model, mode, since, rows, odoo_count, max_write_date, seconds, status, message],
        )

    def log_dq(self, run_id: str, results: list[tuple[str, str, str | None]]) -> None:
        self.con.executemany("INSERT OR REPLACE INTO dq_results VALUES (?, ?, ?, ?)",
                             [[run_id, t, o, m] for t, o, m in results])  # fmt: skip

    # -- watermarks -----------------------------------------------------------------------
    def get_watermark(self, source_key: str, model: str) -> dt.datetime | None:
        row = self.con.execute(
            "SELECT max_write_date FROM watermarks WHERE source_key = ? AND model = ?", [source_key, model]
        ).fetchone()
        return row[0] if row else None

    def set_watermark(self, source_key: str, model: str, max_write_date: dt.datetime, run_id: str) -> None:
        self.con.execute(
            "INSERT OR REPLACE INTO watermarks VALUES (?, ?, ?, ?, ?)",
            [source_key, model, max_write_date, run_id, utc_now()],
        )

    def clear_watermarks(self, source_key: str, models: list[str]) -> None:
        for model in models:
            self.con.execute("DELETE FROM watermarks WHERE source_key = ? AND model = ?", [source_key, model])
