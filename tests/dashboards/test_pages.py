"""Every dashboard page renders (ES and EN) and its KPI tiles show the semantic layer's numbers.

Fixture numbers are hand-checked (data as of 2026-03-15; see tests/fixture_gold.py):
YTD = 2026-01-01..03-15, revenue 900+200+450+100-450 = 1,200, gross profit 380,
discount 100 / gross 1,300; same period of 2025: revenue 400, gross profit 150.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from dashboards.core import fmt
from dashboards.core.i18n import STRINGS
from dashboards.core.nav import PAGES
from metrics import Insights, MetricsEngine, Query

TITLES = {"hallazgos": ("Hallazgos", "Findings"), "margen": ("Margen", "Margin"),
          "inventario": ("Inventario", "Inventory"), "cobranza": ("Cobranza", "Collections")}  # fmt: skip
# Spanish UI strings that differ from their English version (long enough to search as substrings).
SPANISH_ONLY = sorted({es for es, en in STRINGS.values() if es != en and len(es) >= 8})


def assert_ok(at: AppTest) -> None:
    messages = [f"{e.message}\n" + "\n".join(e.stack_trace[-8:]) for e in at.exception]
    assert not messages, "\n\n".join(messages)


def visible_text(at: AppTest) -> list[str]:
    texts = [e.value for kind in ("title", "caption", "markdown", "info") for e in getattr(at, kind)]
    texts += [e.label for kind in ("metric", "expander", "selectbox", "multiselect") for e in getattr(at, kind)]
    return [x for x in texts if isinstance(x, str)]


# ---------------------------------------------------------------- every page renders
def test_every_page_is_covered() -> None:
    assert set(PAGES) == set(TITLES), "add the new page to TITLES (and its KPI checks) in this file"


@pytest.mark.parametrize("lang", ["es", "en"])
@pytest.mark.parametrize("slug", list(PAGES))
def test_page_renders(render, fixture_gold: Path, slug: str, lang: str) -> None:
    at = render(slug, lang, fixture_gold)
    assert_ok(at)
    assert at.title[0].value == TITLES[slug][0 if lang == "es" else 1]
    assert at.metric, "the page shows its KPI tiles"
    assert at.echarts_chart, "the page shows charts"
    for chart in at.echarts_chart:  # every chart has an accessible name: its takeaway, not its type
        assert chart.alt and chart.alt.strip(), f"chart {chart.key} has no alt"
    if lang == "en":
        leaked = [(s, x) for x in visible_text(at) for s in SPANISH_ONLY if s in x]
        assert not leaked, f"Spanish UI text in EN mode: {leaked}"


# ---------------------------------------------------------------- KPI tiles = engine numbers
def findings_kpis(gold: Path) -> list[str]:
    """Hallazgos' four tiles, computed straight from the engine."""
    engine = MetricsEngine.open(gold)
    try:
        ytd = engine.run(Query(metrics=["ingreso_neto", "margen_pct"], period="ytd", compare="anio_anterior")).rows.iloc[0]
        ar = engine.run(Query(metrics=["cxc_vencido"])).rows.iloc[0]
        dead = Insights(engine).dead_stock().summary
    finally:
        engine.close()
    return [fmt.money(ytd.ingreso_neto), fmt.pct(ytd.margen_pct), fmt.money(ar.cxc_vencido), fmt.money(dead["value"])]


def margin_kpis(gold: Path, filters: dict | None = None, **period) -> list[str]:
    """Margen's four tiles, computed straight from the engine."""
    engine = MetricsEngine.open(gold)
    try:
        r = engine.run(Query(metrics=["ingreso_neto", "utilidad_bruta", "margen_pct", "descuento_pct"],
                             filters=filters or {}, **(period or {"period": "ytd"}))).rows.iloc[0]  # fmt: skip
    finally:
        engine.close()
    return [fmt.money(r.ingreso_neto), fmt.money(r.utilidad_bruta), fmt.pct(r.margen_pct), fmt.pct(r.descuento_pct)]


def tiles(at: AppTest) -> list[str]:
    return [m.value for m in at.metric]


def test_findings_kpis_on_fixture(render, fixture_gold: Path) -> None:
    at = render("hallazgos", "es", fixture_gold)
    assert_ok(at)
    assert tiles(at) == findings_kpis(fixture_gold)
    # hand-checked: revenue 1,200; margin 380/1,200; overdue 116 (1-30) + 464 (90+); 1,500 stock idle 180+ days
    assert tiles(at) == ["$1,200", "31.7%", "$580", "$1,500"]
    assert at.metric[0].delta.startswith("+200.0%")  # vs 400 in Jan 1 - Mar 15, 2025


def test_margin_kpis_on_fixture(render, fixture_gold: Path) -> None:
    at = render("margen", "es", fixture_gold)
    assert_ok(at)
    assert tiles(at) == margin_kpis(fixture_gold)
    assert tiles(at) == ["$1,200", "$380", "31.7%", "7.7%"]
    assert [m.delta.split(" ")[0] for m in at.metric] == ["+200.0%", "+153.3%", "-5.8", "+7.7"]


# ---------------------------------------------------------------- chart data = engine numbers
def bar_values(at: AppTest, key: str) -> tuple[list[str], list[float]]:
    """(category labels, bar values) of a one-series bar chart, read from its ECharts spec."""
    spec = at.echarts_chart(key=key).spec
    axis = spec["yAxis"] if spec["yAxis"].get("type") == "category" else spec["xAxis"]
    return axis["data"], [item["value"] for item in spec["series"][0]["data"]]


def test_margin_charts_equal_engine(render, fixture_gold: Path) -> None:
    at = render("margen", "es", fixture_gold)
    assert_ok(at)
    engine = MetricsEngine.open(fixture_gold)
    try:
        by_cat = engine.run(Query(metrics=["margen_pct", "ingreso_neto"], by=["categoria"], period="ytd")).rows
        by_sp = engine.run(Query(metrics=["descuento_pct", "ingreso_neto"], by=["vendedor"], period="ytd")).rows
    finally:
        engine.close()
    labels, values = bar_values(at, "margen_cat")
    expected = by_cat[by_cat["ingreso_neto"] > 0].set_index("categoria")["margen_pct"]
    assert dict(zip(labels, values)) == pytest.approx(expected.to_dict())
    assert dict(zip(labels, values)) == pytest.approx({"Herramienta": 300 / 900, "Limpieza": 80 / 300})
    labels, values = bar_values(at, "margen_disc")  # Beto's net YTD sales are 0: left out
    expected = by_sp[by_sp["ingreso_neto"] != 0].set_index("vendedor")["descuento_pct"]
    assert dict(zip(labels, values)) == pytest.approx(expected.to_dict())


def test_findings_aging_charts_equal_insights(render, fixture_gold: Path) -> None:
    at = render("hallazgos", "es", fixture_gold)
    assert_ok(at)
    engine = MetricsEngine.open(fixture_gold)
    try:
        ins = Insights(engine)
        stock, ar = ins.dead_stock().summary["aging"], ins.ar_aging().summary["buckets"]
    finally:
        engine.close()
    for key, expected in (("card_I6_3", stock), ("card_I7_6", ar)):
        spec = at.echarts_chart(key=key).spec
        assert spec["xAxis"]["data"] == list(expected)
        assert [item["value"] for item in spec["series"][0]["data"]] == pytest.approx(list(expected.values()))


# ---------------------------------------------------------------- Margen filters and periods
def test_margin_category_filter(render, fixture_gold: Path) -> None:
    at = render("margen", "es", fixture_gold)
    at.multiselect(key="margen_categoria").select("Limpieza").run()
    assert_ok(at)
    assert tiles(at) == margin_kpis(fixture_gold, {"categoria": ["Limpieza"]})
    assert tiles(at)[:3] == ["$300", "$80", "26.7%"]  # 200 + 100 revenue, 100 - 20 profit


def test_margin_filter_with_no_sales(render, fixture_gold: Path) -> None:
    """Beto's YTD sale was fully credited (450 - 450): empty charts, no crash."""
    at = render("margen", "en", fixture_gold)
    at.multiselect(key="margen_vendedor").select("Beto").run()
    assert_ok(at)
    assert tiles(at)[0] == "$0"
    # Pareto has nothing to rank (no positive profit): the card says so instead of drawing NaNs.
    assert STRINGS["no_data"][1] in [i.value for i in at.info]


def test_margin_all_history_has_no_comparison(render, fixture_gold: Path) -> None:
    at = render("margen", "es", fixture_gold)
    at.selectbox(key="margen_period").select("todo").run()
    assert_ok(at)
    assert tiles(at) == margin_kpis(fixture_gold, period="todo")
    assert not any(m.delta for m in at.metric)  # AppTest reports "no delta" as ""


def test_margin_custom_one_month_range(render, fixture_gold: Path) -> None:
    at = render("margen", "es", fixture_gold)
    at.selectbox(key="margen_period").select("rango").run()
    at.date_input(key="margen_range").set_value((date(2026, 1, 1), date(2026, 1, 31))).run()
    assert_ok(at)
    assert tiles(at) == margin_kpis(fixture_gold, start=date(2026, 1, 1), end=date(2026, 1, 31))
    assert tiles(at)[0] == "$1,100"
    assert any(STRINGS["trend_needs_months"][0] in c.value for c in at.caption)


# ---------------------------------------------------------------- Inventario (snapshot at the data date)
# Fixture stock at 2026-03-15: Taladro/Herramienta/CEDIS 1,800 (5 days idle), Escoba/Limpieza/CEDIS 1,000
# (243 days), Escoba/Limpieza/Saltillo 500 (250 days). Cost of sales 2025-12-16..2026-03-15 = 850.
def inventory_kpis(gold: Path, filters: dict | None = None) -> list[str]:
    """Inventario's four tiles, computed straight from the engine at the data date."""
    engine = MetricsEngine.open(gold)
    try:
        d = engine.data_as_of
        r = engine.run(Query(metrics=["valor_inventario", "valor_sin_movimiento_180", "dias_inventario",
                                      "dias_sin_movimiento"], filters=filters or {}, start=d, end=d)).rows.iloc[0]  # fmt: skip
    finally:
        engine.close()
    return [fmt.money(r.valor_inventario), fmt.money(r.valor_sin_movimiento_180), f"{fmt.number(r.dias_inventario)} días",
            f"{fmt.number(r.dias_sin_movimiento)} días"]  # fmt: skip


def test_inventory_kpis_on_fixture(render, fixture_gold: Path) -> None:
    at = render("inventario", "es", fixture_gold)
    assert_ok(at)
    assert tiles(at) == inventory_kpis(fixture_gold)
    # 3,300 in stock; 1,500 idle 180+ days; 3,300 / 850 x 90 = 349; (1,800x5 + 1,000x243 + 500x250) / 3,300 = 114
    assert tiles(at) == ["$3,300", "$1,500", "349 días", "114 días"]
    assert at.metric[1].delta == "45% del inventario"
    assert not at.selectbox, "inventory is a snapshot: no period selector"


def test_inventory_charts_equal_insight_and_engine(render, fixture_gold: Path) -> None:
    at = render("inventario", "es", fixture_gold)
    assert_ok(at)
    engine = MetricsEngine.open(fixture_gold)
    try:
        aging = Insights(engine).dead_stock().summary["aging"]
    finally:
        engine.close()
    spec = at.echarts_chart(key="inv_age").spec
    assert spec["xAxis"]["data"] == list(aging) == ["0-30", "31-90", "91-180", "180+"]
    assert [i["value"] for i in spec["series"][0]["data"]] == pytest.approx(list(aging.values()))
    assert list(aging.values()) == pytest.approx([1800, 0, 0, 1500])
    assert bar_values(at, "inv_dead_wh") == (["CEDIS", "Saltillo"], pytest.approx([1000, 500]))
    assert bar_values(at, "inv_dead_cat") == (["Limpieza"], pytest.approx([1500]))  # Herramienta has none: left out
    # AppTest dataframes carry no key: the products table is the one listing days without movement per line.
    products = next(d.value for d in at.dataframe if "ultimo_movimiento" in d.value.columns)
    assert list(products["almacen"]) == ["CEDIS", "Saltillo"] and list(products["valor"]) == pytest.approx([1000, 500])


def test_inventory_warehouse_filter(render, fixture_gold: Path) -> None:
    at = render("inventario", "en", fixture_gold)
    at.multiselect(key="inventario_almacen").select("Saltillo").run()
    assert_ok(at)
    assert tiles(at) == [x.replace("días", "days") for x in inventory_kpis(fixture_gold, {"almacen": ["Saltillo"]})]
    # 500 in stock, all idle; Saltillo's cost of sales 300 - 300 + 30 = 30 -> 500 / 30 x 90 = 1,500 days
    assert tiles(at) == ["$500", "$500", "1,500 days", "250 days"]
    assert at.metric[1].delta == "100% of inventory"
    assert bar_values(at, "inv_dead_wh") == (["Saltillo"], pytest.approx([500]))


def test_inventory_category_without_dead_stock(render, fixture_gold: Path) -> None:
    """Herramienta has stock but none idle 180+ days: the dead-stock cards say "no data", no crash."""
    at = render("inventario", "es", fixture_gold)
    at.multiselect(key="inventario_categoria").select("Herramienta").run()
    assert_ok(at)
    # 1,800 / (600 + 300 - 300) x 90 = 270. The engine's dead-stock sum is NULL (no rows): with stock, the tile says $0.
    assert tiles(at) == ["$1,800", "$0", "270 días", "5 días"]
    assert [c.key for c in at.echarts_chart] == ["inv_age"]
    assert sum(i.value == STRINGS["no_data"][0] for i in at.info) == 3  # by warehouse, by category, products


def test_inventory_empty_selection(render, fixture_gold: Path) -> None:
    """A warehouse with no stock of the chosen category: every card says "no data"."""
    at = render("inventario", "es", fixture_gold)
    at.multiselect(key="inventario_almacen").select("Saltillo").run()
    at.multiselect(key="inventario_categoria").select("Herramienta").run()
    assert_ok(at)
    assert tiles(at) == ["–", "–", "–", "–"]
    assert not at.echarts_chart
    assert sum(i.value == STRINGS["no_data"][0] for i in at.info) == 4


# ---------------------------------------------------------------- Cobranza (balance at the data date)
# Fixture AR open at 2026-03-15: inv 2 (Beto, Sur, Cliente B) 522 current; inv 3 (Ana, Norte, Cliente A) 116,
# 5 days late; inv 5 (Ana) 464, 90+. Invoicing incl. IVA in the 90 days: 1,276 + 522 + 116 + 69.6 = 1,983.6.
def collections_kpis(gold: Path, filters: dict | None = None) -> list[str]:
    """Cobranza's four tiles, computed straight from the engine at the data date."""
    engine = MetricsEngine.open(gold)
    try:
        d = engine.data_as_of
        r = engine.run(Query(metrics=["cxc_saldo", "cxc_vencido", "cxc_vencido_90", "dso"], filters=filters or {},
                             start=d, end=d)).rows.iloc[0]  # fmt: skip
    finally:
        engine.close()
    return [fmt.money(r.cxc_saldo), fmt.money(r.cxc_vencido), fmt.money(r.cxc_vencido_90), f"{fmt.number(r.dso)} días"]


def test_collections_kpis_on_fixture(render, fixture_gold: Path) -> None:
    at = render("cobranza", "es", fixture_gold)
    assert_ok(at)
    assert tiles(at) == collections_kpis(fixture_gold)
    assert tiles(at) == ["$1,102", "$580", "$464", "50 días"]  # DSO 1,102 / 1,983.6 x 90 = 50
    assert at.metric[1].delta == "53% del saldo"
    assert not at.selectbox, "receivables are a balance: no period selector"
    assert any(STRINGS["ar_incl_iva"][0] in c.value for c in at.caption)


def test_collections_charts_equal_insights(render, fixture_gold: Path) -> None:
    at = render("cobranza", "es", fixture_gold)
    assert_ok(at)
    engine = MetricsEngine.open(fixture_gold)
    try:
        buckets = Insights(engine).ar_aging().summary["buckets"]
    finally:
        engine.close()
    spec = at.echarts_chart(key="cob_age").spec
    assert spec["xAxis"]["data"] == list(buckets)
    assert [i["value"] for i in spec["series"][0]["data"]] == pytest.approx(list(buckets.values()))
    assert list(buckets.values()) == pytest.approx([522, 116, 0, 0, 464])
    assert bar_values(at, "cob_overdue_sp") == (["Ana"], pytest.approx([580]))  # Beto owes nothing overdue
    # Defaults need 3+ paid invoices (late payers) and 100,000 MXN of prior sales (churn): none in the fixture.
    assert sum(i.value == STRINGS["no_data"][0] for i in at.info) == 2


def test_collections_bucket_labels_in_english(render, fixture_gold: Path) -> None:
    at = render("cobranza", "en", fixture_gold)
    assert_ok(at)
    assert at.echarts_chart(key="cob_age").spec["xAxis"]["data"][0] == "Current"


def test_collections_team_filter(render, fixture_gold: Path) -> None:
    at = render("cobranza", "en", fixture_gold)
    at.multiselect(key="cobranza_equipo").select("Sur").run()
    assert_ok(at)
    assert tiles(at)[0] == collections_kpis(fixture_gold, {"equipo": ["Sur"]})[0]
    # Sur: 522 open, nothing overdue (the engine's sums are NULL: the tiles say $0); DSO 522 / 591.6 x 90 = 79
    assert tiles(at) == ["$522", "$0", "$0", "79 days"]
    assert at.metric[1].delta == "0% of the balance"
    assert [c.key for c in at.echarts_chart] == ["cob_age"]  # no salesperson has anything overdue


def test_collections_salesperson_filter(render, fixture_gold: Path) -> None:
    at = render("cobranza", "es", fixture_gold)
    at.multiselect(key="cobranza_vendedor").select("Ana").run()
    assert_ok(at)
    assert tiles(at) == collections_kpis(fixture_gold, {"vendedor": ["Ana"]})
    assert tiles(at)[:3] == ["$580", "$580", "$464"]
    assert at.metric[1].delta == "100% del saldo"


def test_collections_empty_selection(render, fixture_gold: Path) -> None:
    """Ana is on Norte: Ana + Sur selects nothing. Every card says "no data"."""
    at = render("cobranza", "es", fixture_gold)
    at.multiselect(key="cobranza_vendedor").select("Ana").run()
    at.multiselect(key="cobranza_equipo").select("Sur").run()
    assert_ok(at)
    assert tiles(at) == ["–", "–", "–", "–"]
    assert not at.echarts_chart
    assert sum(i.value == STRINGS["no_data"][0] for i in at.info) == 4


# ---------------------------------------------------------------- the published file (local demo data)
def test_published_file_kpis(render, published_gold: Path) -> None:
    findings = render("hallazgos", "es", published_gold, timeout=180)
    assert_ok(findings)
    assert tiles(findings) == findings_kpis(published_gold)
    margin = render("margen", "en", published_gold, timeout=180)
    assert_ok(margin)
    assert tiles(margin) == margin_kpis(published_gold)
    inventory = render("inventario", "es", published_gold, timeout=180)
    assert_ok(inventory)
    assert tiles(inventory) == inventory_kpis(published_gold)
    collections = render("cobranza", "es", published_gold, timeout=180)
    assert_ok(collections)
    assert tiles(collections) == collections_kpis(published_gold)
