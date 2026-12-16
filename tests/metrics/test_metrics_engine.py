"""The metrics engine on a tiny hand-checked gold fixture (data as of 2026-03-15).

Expected values are computed by hand from tests/metrics/conftest.py.
"""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from metrics import MetricsEngine, Query, QueryError, default_catalog

YTD_REVENUE = 900 + 200 + 450 + 100 - 450  # 2026-01-01 .. 2026-03-15
YTD_COST = 600 + 100 + 300 + 120 - 300
YTD_GROSS = 1000 + 200 + 500 + 100 - 500
YTD_DISCOUNT = 100 + 0 + 50 + 0 - 50


@pytest.fixture(scope="module")
def engine(fixture_con) -> MetricsEngine:
    return MetricsEngine(fixture_con)


def run(engine: MetricsEngine, **kw):
    return engine.run(Query(**kw))


def one(engine: MetricsEngine, metric: str, **kw) -> float:
    return run(engine, metrics=[metric], **kw).rows[metric].iloc[0]


def test_catalog_loads_and_is_bilingual() -> None:
    cat = default_catalog()
    assert {"ingreso_neto", "margen_pct", "dso", "valor_inventario", "avance_meta_pct"} <= set(cat.metrics)
    for m in cat.metrics.values():
        assert m.label.es and m.label.en and m.definition.es and m.definition.en


def test_sales_totals_and_ratios_of_sums(engine) -> None:
    r = run(engine, metrics=["ingreso_neto", "costo_venta", "margen_pct", "descuento_pct", "num_facturas",
                             "num_clientes", "ticket_promedio"])  # fmt: skip
    row = r.rows.iloc[0]
    assert r.period.start == date(2026, 1, 1) and r.period.end == date(2026, 3, 15)  # default: ytd
    assert row.ingreso_neto == pytest.approx(YTD_REVENUE)
    assert row.costo_venta == pytest.approx(YTD_COST)
    assert row.margen_pct == pytest.approx((YTD_REVENUE - YTD_COST) / YTD_REVENUE)
    assert row.descuento_pct == pytest.approx(YTD_DISCOUNT / YTD_GROSS)
    assert row.num_facturas == 3  # invoices 1, 2, 3 (the credit note is not an invoice)
    assert row.num_clientes == 2
    assert row.ticket_promedio == pytest.approx(YTD_REVENUE / 3)


def test_group_by_dimension_and_default_sort(engine) -> None:
    rows = run(engine, metrics=["ingreso_neto"], by=["vendedor"]).rows
    assert list(rows["vendedor"]) == ["Ana", "Beto"]
    assert list(rows["ingreso_neto"]) == pytest.approx([1200, 0])


def test_time_dimension_sorted_by_time(engine) -> None:
    rows = run(engine, metrics=["ingreso_neto"], by=["mes"]).rows
    assert list(rows["mes"]) == ["2026-01", "2026-02", "2026-03"]
    assert list(rows["ingreso_neto"]) == pytest.approx([1100, 450, -350])


def test_filters_top_and_sort(engine) -> None:
    assert one(engine, "ingreso_neto", filters={"categoria": ["Limpieza"]}) == pytest.approx(300)
    rows = run(engine, metrics=["ingreso_neto"], by=["producto"], top=1).rows
    assert list(rows["producto"]) == ["Taladro"]
    rows = run(engine, metrics=["ingreso_neto"], by=["producto"], sort="ingreso_neto", ascending=True).rows
    assert list(rows["producto"]) == ["Escoba", "Taladro"]


def test_filter_values_are_parameters_not_sql(engine) -> None:
    evil = "x') OR 1=1 --"
    r = run(engine, metrics=["ingreso_neto"], by=["cliente"], filters={"cliente": [evil]})
    assert r.rows.empty
    assert evil not in r.sql and evil in r.params


def test_custom_range_and_named_periods(engine) -> None:
    assert one(engine, "ingreso_neto", start=date(2026, 2, 1), end=date(2026, 2, 28)) == pytest.approx(450)
    assert one(engine, "ingreso_neto", period="mes_actual") == pytest.approx(-350)
    assert one(engine, "ingreso_neto", period="anio_anterior") == pytest.approx(460)
    assert one(engine, "ingreso_neto", period="todo") == pytest.approx(YTD_REVENUE + 460)


def test_receivables_balance_as_of_period_end(engine) -> None:
    r = run(engine, metrics=["cxc_saldo", "cxc_vencido", "cxc_vencido_90", "cxc_vencido_pct", "dso"])
    row = r.rows.iloc[0]
    assert row.cxc_saldo == pytest.approx(522 + 116 + 464)  # open on 2026-03-15
    assert row.cxc_vencido == pytest.approx(116 + 464)
    assert row.cxc_vencido_90 == pytest.approx(464)
    assert row.cxc_vencido_pct == pytest.approx(580 / 1102)
    invoiced_90d = 1276 + 522 + 116 + 69.6  # invoices dated 2025-12-16 .. 2026-03-15
    assert row.dso == pytest.approx(1102 / invoiced_90d * 90)


def test_receivables_by_month_use_each_month_end(engine) -> None:
    rows = run(engine, metrics=["cxc_saldo"], by=["mes"]).rows
    assert list(rows["mes"]) == ["2026-01", "2026-02", "2026-03"]
    assert list(rows["cxc_saldo"]) == pytest.approx([1276 + 464 + 69.6, 522 + 464 + 69.6, 1102])


def test_inventory_uses_latest_snapshot_on_or_before_period_end(engine) -> None:
    assert one(engine, "valor_inventario") == pytest.approx(3300)
    assert one(engine, "valor_sin_movimiento_180") == pytest.approx(1500)
    assert one(engine, "valor_inventario", period="mes_anterior") == pytest.approx(3400)
    assert one(engine, "valor_inventario", start=date(2026, 2, 1), end=date(2026, 2, 15)) == pytest.approx(4000)
    rows = run(engine, metrics=["valor_inventario"], by=["mes"]).rows
    assert list(rows["valor_inventario"]) == pytest.approx([4000, 3400, 3300])
    rows = run(engine, metrics=["valor_inventario"], by=["almacen"]).rows.set_index("almacen")
    assert rows.loc["Saltillo", "valor_inventario"] == pytest.approx(500)
    assert one(engine, "dias_sin_movimiento") == pytest.approx((1800 * 5 + 1000 * 243 + 500 * 250) / 3300)


def test_cross_fact_ratios(engine) -> None:
    rows = run(engine, metrics=["ingreso_neto", "meta_ventas", "avance_meta_pct"], by=["vendedor"]).rows
    rows = rows.set_index("vendedor")
    assert rows.loc["Ana", "avance_meta_pct"] == pytest.approx(1200 / 3000)
    assert rows.loc["Beto", "meta_ventas"] == pytest.approx(2400)
    cost_90d = 600 + 100 + 300 + 120 - 300 + 30  # 2025-12-16 .. 2026-03-15
    assert one(engine, "dias_inventario") == pytest.approx(3300 / cost_90d * 90)


def test_comparison_period(engine) -> None:
    r = run(engine, metrics=["ingreso_neto", "margen_pct"], compare="anio_anterior")
    row = r.rows.iloc[0]
    assert r.comparison.start == date(2025, 1, 1) and r.comparison.end == date(2025, 3, 15)
    assert row.ingreso_neto_comp == pytest.approx(400)
    assert row.ingreso_neto_delta == pytest.approx(YTD_REVENUE / 400 - 1)
    assert row.margen_pct_delta == pytest.approx((YTD_REVENUE - YTD_COST) / YTD_REVENUE - 150 / 400)


@pytest.mark.parametrize(("kw", "message"), [
    ({"metrics": ["no_existe"]}, "Unknown metric"),
    ({"metrics": ["ingreso_neto"], "by": ["color"]}, "Unknown dimension"),
    ({"metrics": ["cxc_saldo"], "by": ["producto"]}, "can't be cut by 'producto'"),
    ({"metrics": ["avance_meta_pct"], "by": ["categoria"]}, "can't be cut by 'categoria'"),
    ({"metrics": ["dso"], "by": ["mes"]}, "90-day window"),
    ({"metrics": ["ingreso_neto"], "filters": {"mes": ["2026-01"]}}, "use the period"),
    ({"metrics": ["ingreso_neto"], "by": ["mes"], "compare": "anio_anterior"}, "time dimension"),
    ({"metrics": ["ingreso_neto"], "period": "todo", "compare": "periodo_anterior"}, "no comparison"),
])  # fmt: skip
def test_rejected_queries(engine, kw, message) -> None:
    with pytest.raises(QueryError, match=message):
        engine.run(Query(**kw))


@pytest.mark.parametrize("kw", [
    {"metrics": []},
    {"metrics": ["ingreso_neto"], "start": date(2026, 1, 1)},
    {"metrics": ["ingreso_neto"], "period": "ytd", "start": date(2026, 1, 1), "end": date(2026, 2, 1)},
    {"metrics": ["ingreso_neto"], "period": "esta_semana"},
    {"metrics": ["ingreso_neto"], "sort": "costo_venta"},
    {"metrics": ["ingreso_neto"], "filters": {"cliente": []}},
    {"metrics": ["ingreso_neto"], "top": 0},
    {"metrics": ["ingreso_neto"], "sql": "DROP TABLE x"},
])  # fmt: skip
def test_invalid_requests(kw) -> None:
    with pytest.raises(ValidationError):
        Query(**kw)


def test_every_metric_runs_with_every_supported_dimension(engine) -> None:
    """Catches typos in the YAML expressions: each metric x each dimension it supports compiles and runs."""
    cat = engine.catalog
    for name in cat.metrics:
        windowed = any(b.window_days for b in cat.base_metrics(name))
        for dim in cat.dims_for(name):
            if windowed and cat.dimensions[dim].is_time:
                continue
            engine.run(Query(metrics=[name], by=[dim]))
        engine.run(Query(metrics=[name]))
