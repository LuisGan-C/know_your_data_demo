"""Unit tests for the extraction stage, against an in-memory fake Odoo (no server needed).

Run: python -m pytest tests -q
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from common.settings import ExtractSettings
from extract.config import ExtractConfig, ModelSpec
from extract.ops import OpsStore
from extract.runner import ExtractError, Extractor, resolve_fields
from extract.schema import arrow_schema, records_to_table
from extract.sources import ModelNotFound, OdooError, OdooSource

FIELDS = {
    "id": {"type": "integer", "store": True},
    "write_date": {"type": "datetime", "store": True},
    "name": {"type": "char", "store": True},
    "amount": {"type": "monetary", "store": True},
    "partner_id": {"type": "many2one", "store": True},
    "date": {"type": "date", "store": True},
    "tag_ids": {"type": "many2many", "store": True},
    "active": {"type": "boolean", "store": True},
    "display_name": {"type": "char", "store": False},
}


class FakeSource(OdooSource):
    """Implements the transport over a dict of records; evaluates the few domain terms we use."""

    name = "fake"

    def __init__(self, settings: ExtractSettings, records: dict[str, list[dict[str, Any]]]) -> None:
        super().__init__(settings)
        self.records = records
        self.calls: list[tuple[str, str]] = []

    def server_version(self) -> str:
        return "19.0-test"

    @staticmethod
    def _match(rec: dict[str, Any], domain: list) -> bool:
        for field, op, value in domain:
            v = rec[field]
            ok = {">": lambda: v > value, ">=": lambda: v >= value, "=": lambda: v == value}[op]()
            if not ok:
                return False
        return True

    def _call(self, model: str, method: str, kwargs: dict[str, Any]) -> Any:
        self.calls.append((model, method))
        if model not in self.records:
            raise ModelNotFound(f"the model '{model}' does not exist")
        if method == "fields_get":
            return FIELDS
        rows = sorted((r for r in self.records[model] if self._match(r, kwargs.get("domain", []))),
                      key=lambda r: r["id"])  # fmt: skip
        rows = rows[: kwargs.get("limit") or None]
        if method == "search_count":
            return len(rows)
        if method == "search":
            return [r["id"] for r in rows]
        if method == "search_read":
            return [{f: r[f] for f in kwargs["fields"]} for r in rows]
        raise AssertionError(method)


def rec(i: int, write_date: str, **kw: Any) -> dict[str, Any]:
    base = {"id": i, "write_date": write_date, "name": f"R{i}", "amount": 10.5 * i, "partner_id": [7, "Cliente"],
            "date": "2026-01-31", "tag_ids": [1, 2], "active": True, "display_name": f"R{i}"}  # fmt: skip
    base.update(kw)
    return base


@pytest.fixture
def env(tmp_path: Path):
    settings = ExtractSettings(url="http://fake", db="test", login="x", api_key="k", transport="json2",
                               lang="es_MX", data_dir=tmp_path)  # fmt: skip
    spec = ModelSpec("sale.order", fields=("name", "amount", "partner_id", "date", "tag_ids", "active"),
                     batch_size=2)  # fmt: skip
    config = ExtractConfig(models=(spec,), lookback_minutes=15)
    records = {"sale.order": [rec(i, f"2026-12-01 10:00:0{i}") for i in range(1, 6)]}
    source = FakeSource(settings, records)
    ops = OpsStore(tmp_path / "warehouse" / "ops.duckdb")
    yield settings, spec, config, source, ops
    ops.close()


def run(settings, config, source, ops, specs, run_id, **kw):  # noqa: ANN001, ANN201
    return Extractor(source, settings, config, ops, run_id=run_id, **kw).run(specs)


def read_run(settings: ExtractSettings, model: str, run_id: str):  # noqa: ANN201
    return pq.read_table(settings.data_dir / "bronze" / model / f"run={run_id}")


def test_full_then_incremental(env) -> None:
    settings, spec, config, source, ops = env
    [r1] = run(settings, config, source, ops, [spec], "R1")
    assert (r1.mode, r1.rows, r1.odoo_count, r1.status) == ("full", 5, 5, "ok")
    t = read_run(settings, "sale.order", "R1")
    assert t.column("id").to_pylist() == [1, 2, 3, 4, 5]
    assert t.column("partner_id").to_pylist()[0] == 7 and t.column("partner_id_name").to_pylist()[0] == "Cliente"
    assert t.column("date").to_pylist()[0] == dt.date(2026, 1, 31)

    # Nothing changed: the second run reads no rows and writes no data folder.
    [r2] = run(settings, config, source, ops, [spec], "R2")
    assert (r2.mode, r2.rows) == ("incremental", 0)
    assert not (settings.data_dir / "bronze" / "sale.order" / "run=R2").exists()

    # One record changes, one is deleted: only the change is read; the id list shows the deletion.
    source.records["sale.order"][1]["write_date"] = "2026-12-02 09:00:00"
    source.records["sale.order"][1]["amount"] = 99.0
    del source.records["sale.order"][4]
    [r3] = run(settings, config, source, ops, [spec], "R3")
    assert (r3.mode, r3.rows, r3.odoo_count) == ("incremental", 1, 4)
    assert read_run(settings, "sale.order", "R3").column("amount").to_pylist() == [99.0]
    ids = pq.read_table(settings.data_dir / "bronze" / "_ids" / "sale.order" / "run=R3").column("id").to_pylist()
    assert ids == [1, 2, 3, 4]


def test_full_refresh_ignores_watermark(env) -> None:
    settings, spec, config, source, ops = env
    run(settings, config, source, ops, [spec], "R1")
    [r] = run(settings, config, source, ops, [spec], "R2", full_refresh=True)
    assert (r.mode, r.rows) == ("full", 5)


def test_watermark_never_passes_run_start_minus_lookback(env) -> None:
    settings, spec, config, source, ops = env
    ext = Extractor(source, settings, config, ops, run_id="R1")
    recent = ext.started_at - dt.timedelta(minutes=1)
    old = ext.started_at - dt.timedelta(days=1)
    assert ext._next_watermark(None, recent) == ext.started_at - dt.timedelta(minutes=15)
    assert ext._next_watermark(None, old) == old
    assert ext._next_watermark(old + dt.timedelta(hours=1), old) == old + dt.timedelta(hours=1)  # never backwards
    assert ext._next_watermark(old, None) == old


def test_snapshot_reads_everything_every_run(env) -> None:
    settings, _, config, source, ops = env
    snap = ModelSpec("sale.order", fields=("name",), mode="snapshot", batch_size=10)
    run(settings, config, source, ops, [snap], "R1")
    [r] = run(settings, config, source, ops, [snap], "R2")
    assert (r.mode, r.rows) == ("snapshot", 5)


def test_optional_model_is_skipped_and_missing_model_fails(env) -> None:
    settings, spec, config, source, ops = env
    opt = ModelSpec("product.value", fields=("name",), optional=True)
    req = ModelSpec("stock.landed.cost", fields=("name",))
    results = run(settings, config, source, ops, [opt, req, spec], "R1")
    assert [r.status for r in results] == ["skipped", "failed", "ok"]
    status = ops.con.execute("SELECT status FROM pipeline_runs WHERE run_id = 'R1'").fetchone()[0]
    assert status == "failed"


def test_resolve_fields_rules() -> None:
    with pytest.raises(ExtractError, match="not found or not readable"):
        resolve_fields(ModelSpec("m", fields=("nope",)), FIELDS)
    with pytest.raises(ExtractError, match="non-stored"):
        resolve_fields(ModelSpec("m", fields=("display_name",)), FIELDS)
    types, warnings = resolve_fields(ModelSpec("m", fields=("display_name",), mode="snapshot"), FIELDS)
    assert "display_name" in types and not warnings
    types, warnings = resolve_fields(ModelSpec("m", fields=("name",), optional_fields=("margin",)), FIELDS)
    assert list(types) == ["id", "write_date", "name"] and "margin" in warnings[0]


def test_false_becomes_null_except_booleans() -> None:
    types = {"id": "integer", "name": "char", "partner_id": "many2one", "active": "boolean", "d": "datetime"}
    schema = arrow_schema(types)
    t = records_to_table([{"id": 1, "name": False, "partner_id": False, "active": False, "d": False}],
                         types, schema, "R", dt.datetime(2026, 1, 1))  # fmt: skip
    row = t.to_pylist()[0]
    assert row["name"] is None and row["partner_id"] is None and row["partner_id_name"] is None
    assert row["active"] is False and row["d"] is None


def test_odoo_datetime_min_is_parsed() -> None:
    # Odoo 19 product.value opening anchors are dated datetime.min, rendered without zero padding.
    types = {"id": "integer", "d": "datetime", "day": "date"}
    t = records_to_table([{"id": 1, "d": "1-01-01 00:00:00", "day": "2026-03-04"}],
                         types, arrow_schema(types), "R", dt.datetime(2026, 1, 1))  # fmt: skip
    row = t.to_pylist()[0]
    assert row["d"] == dt.datetime(1, 1, 1) and row["day"] == dt.date(2026, 3, 4)


def test_sources_refuse_write_methods(env) -> None:
    _, _, _, source, _ = env
    for method in ("write", "create", "unlink", "action_post", "execute_kw"):
        with pytest.raises(OdooError, match="refused"):
            source.call("sale.order", method)
