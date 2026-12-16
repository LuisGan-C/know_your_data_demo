"""Publish copies the gold schema only, stamps it, and the engine gives the same numbers on it."""

from __future__ import annotations

import hashlib
import json
import shutil

import duckdb
import pytest

from common.settings import PROJECT_ROOT
from metrics import MetricsEngine, Query
from metrics.publish import MANIFEST_NAME, PUBLISHED_NAME, publish_gold


@pytest.fixture
def work_dir(request):
    """A scratch folder under temp_files/ (the project's scratch area), emptied per test."""
    path = PROJECT_ROOT / "temp_files" / "pytest" / request.node.name
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


def test_publish_gold_only(work_dir, make_fixture_gold) -> None:
    src = work_dir / "warehouse.duckdb"
    con = duckdb.connect(str(src))
    make_fixture_gold(con)
    con.execute("CREATE SCHEMA silver; CREATE TABLE silver.secret AS SELECT 1 AS x; CREATE TABLE main.junk AS SELECT 1 AS x")
    src_tables = {r[0] for r in con.execute(
        "SELECT table_name FROM duckdb_tables() WHERE schema_name = 'gold'").fetchall()}  # fmt: skip
    con.close()

    out_dir = work_dir / "publish"
    publish_gold(src, out_dir)
    manifest = publish_gold(src, out_dir)  # publishing again replaces the file
    out = out_dir / PUBLISHED_NAME

    con = duckdb.connect(str(out), read_only=True)
    try:
        tables = con.execute("SELECT schema_name, table_name FROM duckdb_tables()").fetchall()
        assert {s for s, _ in tables} == {"gold"}
        assert {t for _, t in tables} == src_tables
        stamp = con.execute("SELECT data_as_of, published_at_utc FROM gold.meta_freshness").fetchall()[0]
        assert stamp[0].isoformat() == "2026-03-15" and stamp[1] is not None
    finally:
        con.close()

    assert json.loads((out_dir / MANIFEST_NAME).read_text(encoding="utf-8")) == manifest
    assert manifest["data_as_of"] == "2026-03-15"
    assert manifest["tables"]["fact_sales_line"] == 7
    assert manifest["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    assert not (out_dir / f"{PUBLISHED_NAME}.tmp").exists()

    queries = [Query(metrics=["ingreso_neto", "margen_pct"], by=["vendedor"]),
               Query(metrics=["cxc_saldo", "dso", "valor_inventario"])]  # fmt: skip
    a, b = MetricsEngine.open(src), MetricsEngine.open(out)
    try:
        for q in queries:
            assert a.run(q).rows.equals(b.run(q).rows)
    finally:
        a.close()
        b.close()


def test_publish_refuses_a_missing_warehouse(work_dir) -> None:
    with pytest.raises(FileNotFoundError):
        publish_gold(work_dir / "nope.duckdb", work_dir / "publish")
