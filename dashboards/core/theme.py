"""Palette roles for the charts, light and dark.

Streamlit's chart theme draws the chart chrome (text, axes, grid, tooltips) in the
viewer's mode, and a series without a color takes the first slot of
`chartCategoricalColors` in .streamlit/config.toml, which must equal `series` below
(a test checks it). The roles here are the colors charts.py sets explicitly.

Values are the dataviz reference palette, validated with the skill's validator
(scripts/validate_palette.js) on 2026-12-11: categorical 8 slots light (surface #ffffff)
and dark (Streamlit's #0e1117) pass; the AR (5) and stock (4) ordinal ramps pass in both
modes. Light slots 2-5 are below 3:1 on white, so charts always ship visible labels and
a table view. Swap these values for a brand palette, re-run the validator, and update
config.toml.
"""

from __future__ import annotations

from dataclasses import dataclass

import streamlit as st


@dataclass(frozen=True)
class Palette:
    ink2: str  # secondary ink: the "total" reference line
    deemph: str  # de-emphasis gray for "the rest" in emphasis charts
    series: tuple[str, ...]  # categorical, fixed order (= config.toml chartCategoricalColors)
    ar_ramp: tuple[str, ...]  # ordinal: Al corriente -> 90+
    stock_ramp: tuple[str, ...]  # ordinal: 0-30 -> 180+


LIGHT = Palette(
    ink2="#666666", deemph="#c4c4c4",
    series=("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"),
    ar_ramp=("#84b9f3", "#519ced", "#257de0", "#1b64be", "#0f4a96"),
    stock_ramp=("#84b9f3", "#338ced", "#1b64be", "#0e3d7e"),
)  # fmt: skip
DARK = Palette(
    ink2="#9c9c9c", deemph="#555555",
    series=("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"),
    ar_ramp=("#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7"),
    stock_ramp=("#1757ac", "#338ced", "#6aabf1", "#b6d5f8"),
)  # fmt: skip


def mode() -> str:
    """'dark' when the viewer's Streamlit theme is dark, else 'light' (also in tests).

    Streamlit notes this can be stale on a session's first run and right after the
    viewer switches appearance, until the next rerun; only the explicit role colors
    depend on it (the chart chrome follows the mode in the browser).
    """
    try:
        return "dark" if st.context.theme.type == "dark" else "light"
    except Exception:  # noqa: BLE001 - no browser context (bare mode, AppTest)
        return "light"


def palette() -> Palette:
    return DARK if mode() == "dark" else LIGHT
