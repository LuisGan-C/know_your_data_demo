"""Semantic layer: metric and dimension definitions plus the engine that queries gold.

Dashboards, the MCP tools and the evals all go through here, so they always report
the same numbers.
"""

from metrics.catalog import Catalog, default_catalog, load_catalog
from metrics.engine import MetricsEngine, Query, QueryError, Result
from metrics.insights import InsightResult, Insights
from metrics.periods import Period, comparison_period, custom_period, resolve_period

__all__ = [
    "Catalog", "InsightResult", "Insights", "MetricsEngine", "Period", "Query", "QueryError", "Result",
    "comparison_period", "custom_period", "default_catalog", "load_catalog", "resolve_period",
]  # fmt: skip
