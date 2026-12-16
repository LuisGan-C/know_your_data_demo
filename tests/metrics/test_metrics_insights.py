"""Insight functions I1-I9 on the tiny hand-checked fixture (data as of 2026-03-15; see conftest.py)."""

from __future__ import annotations

import math
from datetime import date

import pytest

from metrics import MetricsEngine
from metrics.insights import Insights
from metrics.periods import custom_period


@pytest.fixture(scope="module")
def ins(fixture_con) -> Insights:
    return Insights(MetricsEngine(fixture_con))


def _check_common(r, insight: str) -> None:
    assert r.insight == insight
    assert r.headline.es and r.headline.en and r.definition.es and r.definition.en
    assert r.queries and all(isinstance(sql, str) and isinstance(params, list) for sql, params in r.queries)


def test_i1_seasonality_and_yoy(ins) -> None:
    r = ins.seasonality_yoy()
    _check_common(r, "I1")
    assert r.summary["closed_through"] == date(2026, 2, 28)  # March is still open
    assert r.summary["yoy_growth"] == pytest.approx((1100 + 450) / 400 - 1)  # Jan-Feb 2026 vs Jan-Feb 2025
    assert r.rows.iloc[0]["mes"] == "enero"


def test_i2_margin_trend(ins) -> None:
    r = ins.margin_trend(grain="mes", by="categoria", period="ytd")
    _check_common(r, "I2")
    assert r.summary["worst"] == "Limpieza"  # 50% in Jan -> -20% in Mar
    assert r.summary["change_pp"] == pytest.approx(-70)
    total = ins.margin_trend(grain="mes", by=None, period="ytd")
    assert list(total.rows["_total"]) == ["Total"]


def test_i3_pareto(ins) -> None:
    r = ins.pareto_products(top_share=0.5)
    _check_common(r, "I3")
    assert r.summary["n_top"] == 1
    assert r.summary["top_share"] == pytest.approx(450 / (450 + 110))
    assert list(r.rows["codigo"]) == ["P1", "P2"]


def test_i4_negative_margin(ins) -> None:
    r = ins.negative_margin_products(period="mes_actual")
    _check_common(r, "I4")
    assert list(r.rows["codigo"]) == ["P1", "P2"]  # the credit note (-150) and the line sold below cost (-20)
    assert r.summary["loss"] == pytest.approx(-170)
    assert r.summary["negative_lines"] == 2
    assert ins.negative_margin_products(period="ultimos_3m").summary["n_products"] == 0


def test_i3_pareto_custom_period_and_filters(ins) -> None:
    jan = ins.pareto_products(period=custom_period(date(2026, 1, 1), date(2026, 1, 31)), top_share=0.5)
    assert jan.period.start == date(2026, 1, 1) and jan.period.end == date(2026, 1, 31)
    assert list(jan.rows["utilidad_bruta"]) == pytest.approx([300, 100])  # invoice 1 only
    assert jan.summary["top_share"] == pytest.approx(300 / 400)

    beto = ins.pareto_products(filters={"vendedor": ["Beto"]}, top_share=0.5)
    assert list(beto.rows["codigo"]) == ["P2", "P1"]  # P1: 150 sold - 150 credited = 0
    assert list(beto.rows["utilidad_bruta"]) == pytest.approx([30, 0])
    assert beto.summary["top_share"] == pytest.approx(1.0)
    credited = ins.pareto_products(period="ytd", filters={"vendedor": ["Beto"]})  # 450 sold, 450 credited
    assert math.isnan(credited.summary["top_share"])  # no positive profit: no share to report

    cleaning = ins.pareto_products(filters={"categoria": ["Limpieza"], "equipo": ["Norte"]})
    assert list(cleaning.rows["codigo"]) == ["P2"]
    assert cleaning.rows.iloc[0]["utilidad_bruta"] == pytest.approx(100 - 20)  # Beto's (Sur) 30 left out


def test_i4_negative_margin_custom_period_and_filters(ins) -> None:
    march = custom_period(date(2026, 3, 1), date(2026, 3, 15))
    r = ins.negative_margin_products(period=march)
    assert r.period == march
    assert list(r.rows["codigo"]) == ["P1", "P2"] and r.summary["loss"] == pytest.approx(-170)

    north = ins.negative_margin_products(period=march, filters={"equipo": ["Norte"]})
    assert list(north.rows["codigo"]) == ["P2"]  # the line sold below cost
    assert (north.summary["loss"], north.summary["negative_lines"]) == (pytest.approx(-20), 1)
    south = ins.negative_margin_products(period=march, filters={"equipo": ["Sur"]})
    assert list(south.rows["codigo"]) == ["P1"]  # the credit note
    assert south.summary["negative_lines"] == 1


def test_sales_filters_are_parameters_and_checked(ins) -> None:
    r = ins.negative_margin_products(period="todo", filters={"vendedor": ["x' OR 1=1 --"]})
    assert r.rows.empty and r.summary["negative_lines"] == 0
    assert all("OR 1=1" not in sql for sql, _ in r.queries)  # the value went in as a parameter
    with pytest.raises(ValueError):
        ins.pareto_products(filters={"mes": ["2026-01"]})  # time dimensions aren't filters
    with pytest.raises(ValueError):
        ins.pareto_products(filters={"no_such_dimension": ["x"]})


def test_i5_discount_by_salesperson(ins) -> None:
    r = ins.discount_by_salesperson(period="todo")
    _check_common(r, "I5")
    top = r.rows.iloc[0]
    assert top["vendedor"] == "Ana" and top["rank_ingreso"] == 1
    assert top["descuento_pct"] == pytest.approx(100 / 1700)
    assert top["brecha_margen_pp"] == pytest.approx((530 / 1600 - 30 / 60) * 100)


def test_i6_dead_stock(ins) -> None:
    r = ins.dead_stock()
    _check_common(r, "I6")
    assert r.summary["value"] == pytest.approx(1500)
    assert r.summary["share_of_inventory"] == pytest.approx(1500 / 3300)
    assert r.summary["products"] == 1 and len(r.rows) == 2
    assert ins.dead_stock(as_of=date(2026, 2, 28)).summary["value"] == pytest.approx(1000)
    assert ins.dead_stock(min_days=245).summary["value"] == pytest.approx(500)


def test_i6_dead_stock_filters(ins) -> None:
    """At 2026-03-15: Taladro/Herramienta/CEDIS 1,800 (5 days), Escoba/Limpieza/CEDIS 1,000 (243 days),
    Escoba/Limpieza/Saltillo 500 (250 days). Filters narrow the total that the share divides by too."""
    cedis = ins.dead_stock(filters={"almacen": ["CEDIS"]}).summary
    assert (cedis["value"], cedis["inventory_value"]) == (pytest.approx(1000), pytest.approx(2800))
    assert cedis["share_of_inventory"] == pytest.approx(1000 / 2800)
    assert cedis["aging"] == pytest.approx({"0-30": 1800, "31-90": 0, "91-180": 0, "180+": 1000})

    saltillo = ins.dead_stock(filters={"almacen": ["Saltillo"]})
    assert list(saltillo.rows["almacen"]) == ["Saltillo"]
    assert saltillo.summary["share_of_inventory"] == pytest.approx(1.0)

    tools = ins.dead_stock(filters={"categoria": ["Herramienta"]})
    assert tools.rows.empty and tools.summary["value"] == 0 and tools.summary["inventory_value"] == pytest.approx(1800)
    assert tools.summary["products"] == 0 and tools.summary["share_of_inventory"] == 0

    both = ins.dead_stock(filters={"categoria": ["Limpieza"], "almacen": ["CEDIS", "Saltillo"]}).summary
    assert (both["value"], both["share_of_inventory"], both["lines"]) == (pytest.approx(1500), pytest.approx(1.0), 2)


def test_i6_dead_stock_filters_are_parameters_and_checked(ins) -> None:
    r = ins.dead_stock(filters={"almacen": ["x' OR 1=1 --"]})
    assert r.rows.empty and r.summary["inventory_value"] == 0
    assert all("OR 1=1" not in sql for sql, _ in r.queries)
    for bad in ({"vendedor": ["Ana"]}, {"mes": ["2026-03"]}, {"almacen": []}):  # not on the inventory fact
        with pytest.raises(ValueError):
            ins.dead_stock(filters=bad)


def test_i7_ar_aging_and_late_payers(ins) -> None:
    r = ins.ar_aging()
    _check_common(r, "I7")
    assert r.summary["buckets"] == pytest.approx({"Al corriente": 522, "1-30": 116, "31-60": 0, "61-90": 0, "90+": 464})
    assert r.summary["dso"] == pytest.approx(1102 / (1276 + 522 + 116 + 69.6) * 90)
    by_customer = ins.ar_aging(by="cliente")
    assert list(by_customer.rows["cliente"]) == ["Cliente A", "Cliente B"]
    assert list(by_customer.rows["vencido"]) == pytest.approx([580, 0])
    with pytest.raises(ValueError):
        ins.ar_aging(by="producto")

    late = ins.late_payers(min_invoices=1)
    _check_common(late, "I7")
    assert list(late.rows["cliente"]) == ["Cliente B", "Cliente A"]
    assert list(late.rows["dias_atraso_promedio"]) == pytest.approx([33, -4])


def test_i7_ar_aging_filters(ins) -> None:
    """Open at 2026-03-15: inv 2 (Beto, Sur, Cliente B/Regular) 522 current; inv 3 (Ana, Norte, Cliente A) 116,
    5 days late; inv 5 (Ana) 464, 90+. Invoicing incl. IVA 2025-12-16..2026-03-15: Ana 1,276 + 116, Beto 522 + 69.6."""
    ana = ins.ar_aging(filters={"vendedor": ["Ana"]}).summary
    assert (ana["balance"], ana["overdue"], ana["over_90"]) == (pytest.approx(580), pytest.approx(580), pytest.approx(464))
    assert ana["buckets"] == pytest.approx({"Al corriente": 0, "1-30": 116, "31-60": 0, "61-90": 0, "90+": 464})
    assert ana["dso"] == pytest.approx(580 / 1392 * 90)

    south = ins.ar_aging(filters={"equipo": ["Sur"]}).summary
    assert (south["balance"], south["overdue"]) == (pytest.approx(522), 0)
    assert south["dso"] == pytest.approx(522 / (522 + 69.6) * 90)
    assert ins.ar_aging(filters={"segmento": ["Regular"]}).summary["buckets"] == pytest.approx(south["buckets"])

    by_sp = ins.ar_aging(by="vendedor")
    assert list(by_sp.rows["vendedor"]) == ["Ana", "Beto"] and list(by_sp.rows["vencido"]) == pytest.approx([580, 0])
    assert list(ins.ar_aging(by="vendedor", filters={"equipo": ["Sur"]}).rows["vendedor"]) == ["Beto"]

    nobody = ins.ar_aging(filters={"vendedor": ["x' OR 1=1 --"]})
    assert nobody.rows.empty and nobody.summary["balance"] == 0 and math.isnan(nobody.summary["dso"])
    assert all("OR 1=1" not in sql for sql, _ in nobody.queries)
    with pytest.raises(ValueError):
        ins.ar_aging(filters={"categoria": ["Limpieza"]})  # products aren't on the receivables fact


def test_i7_late_payers_filters(ins) -> None:
    """Paid in the last 365 days: inv 1 (Cliente A, Norte) 4 days early; inv 6 (Cliente B, Sur) 33 days late."""
    south = ins.late_payers(min_invoices=1, filters={"equipo": ["Sur"]})
    assert list(south.rows["cliente"]) == ["Cliente B"]
    assert (south.rows.iloc[0]["dias_atraso_promedio"], south.rows.iloc[0]["saldo"]) == (pytest.approx(33), pytest.approx(522))
    north = ins.late_payers(min_invoices=1, filters={"vendedor": ["Ana"]})
    assert list(north.rows["vencido"]) == pytest.approx([580])  # 116 + 464, both past due
    none = ins.late_payers(min_invoices=1, filters={"segmento": ["No such segment"]})
    assert none.rows.empty and none.summary["worst"] is None and none.headline.es and none.headline.en
    with pytest.raises(ValueError):
        ins.late_payers(filters={"almacen": ["CEDIS"]})


def test_i8_churned_customers_filters(ins) -> None:
    """Cliente B (Beto, Sur) last invoiced 2026-03-12 (a credit note); 180 days before it: 60 + 450 - 450 = 60."""
    everyone = ins.churned_customers(inactive_days=3, min_prior_revenue=50)
    assert list(everyone.rows["cliente"]) == ["Cliente A", "Cliente B"]
    south = ins.churned_customers(inactive_days=3, min_prior_revenue=50, filters={"equipo": ["Sur"]})
    assert list(south.rows["cliente"]) == ["Cliente B"] and south.rows.iloc[0]["ingreso_previo"] == pytest.approx(60)
    ana = ins.churned_customers(inactive_days=3, min_prior_revenue=50, filters={"vendedor": ["Ana"]})
    assert list(ana.rows["cliente"]) == ["Cliente A"] and ana.rows.iloc[0]["ingreso_previo"] == pytest.approx(1200)


def test_i8_churned_customers(ins) -> None:
    r = ins.churned_customers(inactive_days=3, min_prior_revenue=100)
    _check_common(r, "I8")
    assert list(r.rows["cliente"]) == ["Cliente A"]
    assert r.rows.iloc[0]["ingreso_previo"] == pytest.approx(1200)
    assert r.rows.iloc[0]["dias_inactivo"] == 5
    assert ins.churned_customers().summary["n_customers"] == 0


def test_i9_sales_pacing(ins) -> None:
    r = ins.sales_pacing()
    _check_common(r, "I9")
    s = r.summary
    assert (s["working_days_elapsed"], s["working_days_total"]) == (12, 26)  # March 2026, Mon-Sat
    assert not s["closed"] and not s["early"]
    ana = r.rows.set_index("vendedor").loc["Ana"]
    assert ana["proyeccion_cierre"] == pytest.approx(100 / (12 / 26))
    feb = ins.sales_pacing(month="2026-02")
    assert feb.summary["closed"] and feb.summary["attainment"] == pytest.approx(450 / 1800)
    assert ins.sales_pacing(by="equipo").rows["equipo"].tolist()
    with pytest.raises(ValueError):
        ins.sales_pacing(month="2026-04")
