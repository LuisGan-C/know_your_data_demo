"""Chart builders (dashboards/core/charts.py): the ECharts options and the dataviz rules they encode.

Outside a Streamlit session theme.mode() falls back to light, so role colors are the LIGHT palette.
"""

from __future__ import annotations

import json
import tomllib

import pandas as pd

from common.settings import PROJECT_ROOT
from dashboards.core import charts, theme
from dashboards.core.theme import DARK, LIGHT


def test_mode_without_a_browser_is_light() -> None:
    assert theme.mode() == "light"
    assert theme.palette() is LIGHT


def test_config_palette_matches_theme() -> None:
    """Series without a color take config.toml's palette: it must be the validated one in theme.py."""
    cfg = tomllib.loads((PROJECT_ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert tuple(cfg["theme"]["light"]["chartCategoricalColors"]) == LIGHT.series
    assert tuple(cfg["theme"]["dark"]["chartCategoricalColors"]) == DARK.series


def _items(chart: charts.Chart, series: int = 0) -> list[dict]:
    return chart.spec["series"][series]["data"]


def test_specs_are_json_only() -> None:
    """st.echarts_chart takes JSON: no NaN, no callables."""
    chart = charts.hbar(["a", "b"], [1.0, float("nan")], ["1", "–"])
    json.dumps(chart.spec, allow_nan=False)
    assert _items(chart)[1]["value"] is None


def test_hbar_one_accent_rest_gray() -> None:
    chart = charts.hbar(["Ana", "Beto", "Caro"], [0.14, 0.08, -0.02], ["14%", "8%", "-2%"], highlight="Ana",
                        reference=0.1, percent=True)  # fmt: skip
    items = _items(chart)
    assert "itemStyle" not in items[0]  # the accent: the theme's first palette slot, in the viewer's mode
    assert [i["itemStyle"]["color"] for i in items[1:]] == [LIGHT.deemph, LIGHT.deemph]
    assert [i["label"]["formatter"] for i in items] == ["14%", "8%", "-2%"]
    assert [i["label"]["position"] for i in items] == ["right", "right", "left"]  # negative bars: label outside
    spec = chart.spec
    assert spec["yAxis"]["inverse"] is True and spec["yAxis"]["data"] == ["Ana", "Beto", "Caro"]  # first on top
    assert spec["series"][0]["barMaxWidth"] == charts.BAR_PX
    assert spec["xAxis"]["min"] < -0.02 and spec["xAxis"]["max"] > 0.14  # room for the labels on both sides
    assert spec["xAxis"]["axisLabel"]["formatter"] == "percent"
    assert spec["series"][0]["markLine"]["data"] == [{"xAxis": 0.1}]
    assert chart.height == charts.ROW_PX * 3 + 50


def test_hbar_without_highlight_is_one_hue() -> None:
    assert all("itemStyle" not in i for i in _items(charts.hbar(["a", "b"], [2, 1], ["2", "1"])))


def test_text_from_data_is_escaped() -> None:
    chart = charts.hbar(["<b>Tornillo {x}</b>"], [1], ["$1"])
    assert chart.spec["yAxis"]["data"] == ["<b>Tornillo (x)</b>"]  # braces would be read as a template
    assert _items(chart)[0]["tooltip"]["formatter"] == "&lt;b&gt;Tornillo (x)&lt;/b&gt;<br/>$1"  # tooltips are HTML


def test_columns() -> None:
    chart = charts.columns(["0-30", "31-90", "91-180", "180+"], [4, 3, 2, 10], colors=LIGHT.stock_ramp,
                           text=["4", "3", "2", "10"])  # fmt: skip
    assert [i["itemStyle"]["color"] for i in _items(chart)] == list(LIGHT.stock_ramp)
    assert chart.spec["xAxis"]["type"] == "category"
    assert (chart.spec["yAxis"]["min"], chart.spec["yAxis"]["max"]) == (0, 12)  # 20% headroom for the labels
    plain = charts.columns(["a", "b"], [1, 2])
    assert all("itemStyle" not in i and "label" not in i for i in _items(plain))


def test_emphasis_lines() -> None:
    df = pd.DataFrame({
        "mes": ["2026-01", "2026-02"] * 3,
        "categoria": ["A", "A", "B", "B", "C", "C"],
        "margen_pct": [0.3, 0.1, 0.2, 0.2, 0.25, 0.3],
    })  # fmt: skip
    total = pd.DataFrame({"mes": ["2026-01", "2026-02"], "margen_pct": [0.25, 0.2]})
    chart = charts.emphasis_lines(df, "mes", "margen_pct", "categoria", highlight="A", total=total,
                                  names={"highlight": "A", "total": "Total", "others": "Otras"})  # fmt: skip
    series = chart.spec["series"]
    assert [s["name"] for s in series] == ["A", "Total", "Otras", "Otras"]
    assert "lineStyle" not in series[0] or "color" not in series[0]["lineStyle"]  # accent from the theme palette
    assert series[0]["z"] > series[1]["z"] > series[2]["z"]  # the story is drawn on top
    assert series[1]["lineStyle"]["color"] == LIGHT.ink2
    assert all(s["lineStyle"]["color"] == LIGHT.deemph and s["silent"] for s in series[2:])
    assert chart.spec["legend"]["data"] == ["A", "Total", "Otras"]  # one entry for all the rest
    end_labels = [s["data"][-1]["label"]["formatter"] for s in series[:2]]
    assert end_labels == ["10.0%", "20.0%"]
    assert [i["value"] for i in series[0]["data"]] == [0.3, 0.1]


def test_emphasis_lines_align_missing_months() -> None:
    df = pd.DataFrame({"mes": ["2026-01", "2026-02", "2026-02"], "categoria": ["A", "A", "B"],
                       "margen_pct": [0.3, 0.1, 0.2]})  # fmt: skip
    chart = charts.emphasis_lines(df, "mes", "margen_pct", "categoria", highlight="A", total=None,
                                  names={"highlight": "A", "total": "Total", "others": "Otras"})  # fmt: skip
    assert chart.spec["series"][1]["data"] == [None, 0.2]  # B has no January: a gap, not a shifted line


def test_pareto_curve() -> None:
    rows = pd.DataFrame({"producto": ["p1", "p2", "p3", "p4"],
                         "participacion_acumulada": [0.6, 0.9, 1.05, 1.0]})  # fmt: skip
    chart = charts.pareto(rows, 0.25, 0.6, label="20% → 60%")
    data = chart.spec["series"][0]["data"]
    assert [x for x, _ in data] == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert [y for _, y in data] == [0.0, 0.6, 0.9, 1.0, 1.0]  # clipped at 100% (a loss-making tail can overshoot)
    point = chart.spec["series"][0]["markPoint"]["data"][0]
    assert point["coord"] == [0.25, 0.6] and point["label"]["formatter"] == "20% → 60%"
