"""The few chart builders every page uses: ECharts options for st.echarts_chart.

They follow the dataviz method:
- ranked bars in one hue; "this one is the story" = one accent bar, the rest gray;
- ordered buckets (aging) in a validated one-hue ordinal ramp;
- bars <= 20px thick, value label at the tip (one number);
- 2px lines; no dual axes, no pies.

Colors: Streamlit's chart theme draws text, axes, grid, tooltips and fonts in the viewer's
light or dark mode, and a series without a color takes the first slot of
`chartCategoricalColors` in .streamlit/config.toml (= theme.LIGHT/DARK.series). Only
colors with a job (the gray "rest", the ordinal ramps, the total line) are set here,
from theme.palette().

st.echarts_chart takes JSON only (no JavaScript formatters), so labels and tooltips
arrive as ready-made strings formatted by fmt.py. Data is inline in series.data, not a
dataset: per-item colors and labels need item objects, every chart has fewer than
~1,000 points, and each one has its own table view (widgets.chart_card).
"""

from __future__ import annotations

import html
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd

from dashboards.core.theme import palette

ROW_PX = 34  # one horizontal bar row
BAR_PX = 20  # bar thickness within the row


@dataclass(frozen=True)
class Chart:
    """An ECharts option and the height (px) to draw it at."""

    spec: dict[str, Any]
    height: int


def _num(v: Any) -> float | None:
    """A JSON-safe number: ECharts rejects NaN, so missing values become null."""
    if v is None:
        return None
    f = float(v)
    return None if math.isnan(f) else f


def _label(s: Any) -> str:
    """Literal text for an ECharts label: braces would be read as a template."""
    return str(s).replace("{", "(").replace("}", ")")


def _tip(*lines: Any) -> str:
    """A tooltip (ECharts renders it as HTML): escape data text such as product names."""
    return "<br/>".join(_label(html.escape(str(x))) for x in lines)


def _grid(compact: bool, right: int = 16, top: int | None = None) -> dict[str, Any]:
    return {"left": 4, "right": right, "top": top if top is not None else (8 if compact else 16), "bottom": 4,
            "containLabel": True}  # fmt: skip


def _row_height(n: int, compact: bool) -> int:
    return max(110 if compact else 140, ROW_PX * n + (30 if compact else 50))


def _value_axis(show: bool, percent: bool, **extra: Any) -> dict[str, Any]:
    label: dict[str, Any] = {"show": show}
    if percent:
        label["formatter"] = "percent"
    return {"type": "value", "axisLabel": label, **extra}


def hbar(labels: Sequence[str], values: Sequence[float], text: Sequence[str], *, highlight: str | None = None,
         hover: Sequence[str] | None = None, percent: bool = False, reference: float | None = None,
         compact: bool = False) -> Chart:  # fmt: skip
    """Ranked horizontal bars (first item on top). `highlight` = the one accent bar; the rest gray."""
    p = palette()
    vals = [_num(v) for v in values]
    items = []
    for lab, v, txt, hv in zip(labels, vals, text, hover or text):
        item: dict[str, Any] = {
            "value": v,
            "label": {"formatter": _label(txt), "position": "left" if (v or 0) < 0 else "right"},
            "tooltip": {"formatter": _tip(lab, hv)},
        }
        if highlight is not None and lab != highlight:
            item["itemStyle"] = {"color": p.deemph}
        items.append(item)
    present = [v for v in vals if v is not None]
    lo, hi = min([0.0, *present]), max([0.0, *present])
    span = (hi - lo) or 1.0
    series: dict[str, Any] = {"type": "bar", "data": items, "barMaxWidth": BAR_PX, "label": {"show": True}}
    if reference is not None:
        series["markLine"] = {"silent": True, "symbol": "none", "label": {"show": False},
                              "data": [{"xAxis": reference}]}  # fmt: skip
    x_axis = _value_axis(not compact, percent, min=lo - span * (0.25 if lo < 0 else 0), max=hi + span * 0.22)
    x_axis["axisLabel"]["showMaxLabel"] = False  # the padded max (room for the labels) isn't a round number
    spec = {
        "grid": _grid(compact),
        "tooltip": {"trigger": "item"},
        "xAxis": x_axis,
        "yAxis": {"type": "category", "data": [_label(x) for x in labels], "inverse": True,
                  "axisTick": {"show": False}},  # fmt: skip
        "series": [series],
    }
    return Chart(spec, _row_height(len(items), compact))


def columns(labels: Sequence[str], values: Sequence[float], *, colors: Sequence[str] | None = None,
            text: Sequence[str] | None = None, hover: Sequence[str] | None = None, height: int = 220,
            compact: bool = False) -> Chart:  # fmt: skip
    """Vertical columns (e.g. ordered aging buckets or calendar months). No `colors`: one hue."""
    vals = [_num(v) for v in values]
    items = []
    for i, (lab, v) in enumerate(zip(labels, vals)):
        item: dict[str, Any] = {"value": v}
        if colors is not None:
            item["itemStyle"] = {"color": colors[i]}
        if text is not None:
            item["label"] = {"formatter": _label(text[i])}
        shown = (hover or text or [None] * len(vals))[i]
        item["tooltip"] = {"formatter": _tip(lab, shown if shown is not None else v)}
        items.append(item)
    present = [v for v in vals if v is not None]
    y_axis = _value_axis(not compact, False, min=min([0.0, *present]))
    if text is not None:  # headroom for the labels above the tallest column
        top = max([0.0, *present])
        y_axis["max"] = top * 1.2 if top > 0 else 1
        y_axis["axisLabel"]["showMaxLabel"] = False
    spec = {
        "grid": _grid(compact),
        "tooltip": {"trigger": "item"},
        "xAxis": {"type": "category", "data": [_label(x) for x in labels], "axisTick": {"show": False}},
        "yAxis": y_axis,
        "series": [{"type": "bar", "data": items, "barMaxWidth": BAR_PX * 2, "barCategoryGap": "45%",
                    "label": {"show": text is not None, "position": "top"}}],  # fmt: skip
    }
    return Chart(spec, height)


def emphasis_lines(df: pd.DataFrame, x: str, y: str, series: str, *, highlight: str | None,
                   total: pd.DataFrame | None, names: dict[str, str], percent: bool = True,
                   value_text: Callable[[float], str] | None = None, height: int = 320,
                   compact: bool = False) -> Chart:  # fmt: skip
    """One series in the accent hue, the total in secondary ink, every other series in thin gray.

    `names`: legend labels for keys "highlight", "total", "others". `value_text(v)` formats tooltips and the
    end labels (default: 12.3%).
    """
    p = palette()
    fmt = value_text or (lambda v: f"{v:.1%}")
    has_total = total is not None and not total.empty
    xs = sorted(set(df[x]) | (set(total[x]) if has_total else set()))

    def aligned(g: pd.DataFrame) -> list[float | None]:
        by_x = dict(zip(g[x], g[y]))
        return [_num(by_x.get(v)) for v in xs]

    def story(g: pd.DataFrame, name: str) -> list[dict[str, Any]]:
        """Data items with a tooltip each, and the last value labelled at the line's end."""
        vals = aligned(g)
        items: list[dict[str, Any]] = [
            {"value": v, "tooltip": {"formatter": _tip(name, f"{xv}: {fmt(v)}")}} if v is not None else {"value": None}
            for xv, v in zip(xs, vals)
        ]  # fmt: skip
        last = max((i for i, v in enumerate(vals) if v is not None), default=None)
        if last is not None:
            items[last]["label"] = {"show": True, "position": "right", "formatter": _label(fmt(vals[last]))}
        return items

    out: list[dict[str, Any]] = []
    if highlight is not None:  # first series: takes the palette's accent in the viewer's mode
        out.append({"type": "line", "name": names["highlight"], "z": 4, "symbol": "circle", "symbolSize": 7,
                    "lineStyle": {"width": 2}, "data": story(df[df[series] == highlight], names["highlight"])})  # fmt: skip
    if has_total:
        out.append({"type": "line", "name": names["total"], "z": 3, "symbol": "circle", "symbolSize": 6,
                    "itemStyle": {"color": p.ink2}, "lineStyle": {"width": 2, "color": p.ink2},
                    "data": story(total, names["total"])})  # fmt: skip
    for name, g in df.groupby(series, sort=True):
        if name == highlight:
            continue
        out.append({"type": "line", "name": names["others"], "z": 2, "symbol": "none", "silent": True,
                    "tooltip": {"show": False}, "itemStyle": {"color": p.deemph},
                    "lineStyle": {"width": 1.5, "color": p.deemph}, "data": aligned(g)})  # fmt: skip
    spec = {
        "grid": _grid(compact, right=56, top=None if compact else 36),
        "tooltip": {"trigger": "item"},
        # One legend entry per name: the "others" lines share one, which toggles them all.
        "legend": {"show": not compact, "top": 0, "left": 0, "data": list(dict.fromkeys(s["name"] for s in out))},
        "xAxis": {"type": "category", "data": [_label(v) for v in xs], "boundaryGap": False},
        "yAxis": _value_axis(not compact, percent),
        "series": out,
    }
    return Chart(spec, height)


def pareto(rows: pd.DataFrame, top_share: float, share_value: float, *, x_title: str = "", y_title: str = "",
           label: str = "", height: int = 300, compact: bool = False) -> Chart:  # fmt: skip
    """Cumulative share of gross profit vs share of products (ranked), with the 20% point marked."""
    n = len(rows)
    ys = rows["participacion_acumulada"].clip(upper=1.0).tolist()
    data = [[0.0, 0.0]] + [[(i + 1) / n, _num(v)] for i, v in enumerate(ys)]
    point = {"coord": [top_share, share_value],
             "label": {"show": True, "position": "right", "formatter": _label(label)}}  # fmt: skip
    x_axis = _value_axis(not compact, True, min=0, max=1, splitLine={"show": False},
                         axisPointer={"label": {"formatter": "percent"}})  # fmt: skip
    y_axis = _value_axis(not compact, True, min=0, max=1)
    if not compact:  # axis titles, centered along each axis
        x_axis |= {"name": x_title, "nameLocation": "middle", "nameGap": 28}
        y_axis |= {"name": y_title, "nameLocation": "middle", "nameGap": 44}
    spec = {
        "grid": _grid(compact),
        "tooltip": {"trigger": "axis", "valueFormatter": "percent"},
        "xAxis": x_axis,
        "yAxis": y_axis,
        "series": [{"type": "line", "showSymbol": False, "lineStyle": {"width": 2}, "areaStyle": {"opacity": 0.1},
                    "data": data, "markPoint": {"symbol": "circle", "symbolSize": 10, "data": [point]}}],  # fmt: skip
    }
    return Chart(spec, height)
