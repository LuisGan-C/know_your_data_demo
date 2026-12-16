"""Data access for the dashboards: the published gold file, read-only, through metrics/ only.

One DuckDB connection per server process (st.cache_resource); each call uses its own
cursor because Streamlit runs sessions in threads. Results are cached per query: the
published file does not change while the app runs (restart the app after a publish).
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import streamlit as st

from common.settings import PROJECT_ROOT
from metrics import InsightResult, Insights, MetricsEngine, Query, Result
from metrics.periods import Period

DEFAULT_GOLD = PROJECT_ROOT / "data" / "publish" / "kyd_gold.duckdb"


def gold_path() -> Path:
    """KYD_DUCKDB_PATH if set (the hosted app, tests), else the local published file."""
    return Path(os.environ.get("KYD_DUCKDB_PATH") or DEFAULT_GOLD)


@st.cache_resource(show_spinner=False)
def _connection(path: str) -> duckdb.DuckDBPyConnection:
    if not Path(path).exists():
        raise FileNotFoundError(f"No published gold file at {path}: run `run_pipeline.py --stage publish`.")
    return duckdb.connect(path, read_only=True)


def engine() -> MetricsEngine:
    return MetricsEngine(_connection(str(gold_path())).cursor())


@st.cache_data(show_spinner=False)
def _run(path: str, query_json: str) -> Result:
    return engine().run(Query.model_validate_json(query_json))


def query(**kw: Any) -> Result:
    """Run a semantic-layer query (cached). Same arguments as metrics.Query."""
    return _run(str(gold_path()), Query(**kw).model_dump_json())


@st.cache_data(show_spinner=False)
def _insight(path: str, name: str, kwargs: dict[str, Any]) -> InsightResult:
    return getattr(Insights(engine()), name)(**kwargs)


def insight(name: str, **kw: Any) -> InsightResult:
    """Run an insight function from metrics.insights (cached), e.g. insight("dead_stock", min_days=180)."""
    return _insight(str(gold_path()), name, kw)


@st.cache_data(show_spinner=False)
def _freshness(path: str) -> dict[str, Any]:
    e = engine()
    return {"data_as_of": e.data_as_of, "history_start": e.history_start}


def data_as_of() -> date:
    return _freshness(str(gold_path()))["data_as_of"]


def history_start() -> date:
    return _freshness(str(gold_path()))["history_start"]


def resolve(period_kwargs: dict[str, Any]) -> Period:
    """The Period a page's period selection resolves to."""
    return engine().resolve(Query(metrics=["ingreso_neto"], **period_kwargs))


@st.cache_data(show_spinner=False)
def _dimension_values(path: str, dim: str, metric: str) -> list[str]:
    rows = engine().run(Query(metrics=[metric], by=[dim], period="todo")).rows
    rows = rows[rows[metric].fillna(0) != 0]
    return sorted(v for v in rows[dim].dropna().astype(str))


def dimension_values(dim: str, metric: str = "ingreso_neto") -> list[str]:
    """Values of a dimension where `metric` is non-zero over all history (for snapshot metrics such as
    valor_inventario: at the data date). Default: values with sales, so teams without sales are left out."""
    return _dimension_values(str(gold_path()), dim, metric)


def frame(result: Result | InsightResult) -> pd.DataFrame:
    return result.rows.copy()
