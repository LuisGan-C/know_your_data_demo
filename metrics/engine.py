"""Turn a metric request into parameterized DuckDB SQL over gold, and run it.

A request (`Query`) is: metric(s) + dimensions (`by`) + filters + period + top N +
sort + an optional comparison period. The engine:

1. checks it against the catalog (every metric can be cut by every dimension asked);
2. resolves the period against the data date;
3. groups the base metrics by (fact, window) and builds one CTE per group;
4. joins the CTEs on the dimensions and computes ratios as ratios of sums.

Only names from the catalog are written into the SQL. Every value that comes from a
request (filter values, dates, top N) is a `?` parameter, so a filter value can
never change the query.

Example: `Query(metrics=["ingreso_neto", "margen_pct"], by=["categoria"], period="ultimos_3m")`
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from metrics.catalog import Catalog, Fact, Metric, Text, default_catalog
from metrics.periods import CompareKey, Period, PeriodKey, comparison_period, custom_period, resolve_period


class QueryError(ValueError):
    """The request can't be answered as asked (unknown name, incompatible dimension...)."""


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metrics: list[str] = Field(min_length=1, max_length=8)
    by: list[str] = Field(default_factory=list, max_length=3)
    filters: dict[str, list[str]] = Field(default_factory=dict)
    period: PeriodKey | None = None
    start: date | None = None
    end: date | None = None
    top: int | None = Field(default=None, ge=1, le=10_000)
    sort: str | None = None
    ascending: bool = False
    compare: CompareKey | None = None

    @model_validator(mode="after")
    def _check(self) -> Query:
        if (self.start is None) != (self.end is None):
            raise ValueError("give both `start` and `end`, or neither")
        if self.start is not None and self.period is not None:
            raise ValueError("give either `period` or `start`/`end`, not both")
        if self.start is None and self.period is None:
            self.period = "ytd"
        for name, values in (("metrics", self.metrics), ("by", self.by)):
            if len(set(values)) != len(values):
                raise ValueError(f"`{name}` has duplicates")
        if any(not v for v in self.filters.values()):
            raise ValueError("every filter needs at least one value")
        if self.sort is not None and self.sort not in self.metrics + self.by:
            raise ValueError("`sort` must be one of the requested metrics or dimensions")
        return self


@dataclass
class Column:
    name: str
    kind: str  # "dimension" | "metric"
    label: Text
    unit: str | None = None


@dataclass
class Result:
    query: Query
    period: Period
    data_as_of: date
    rows: pd.DataFrame
    columns: list[Column]
    sql: str
    params: list[Any]
    definitions: dict[str, Text]
    comparison: Period | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Group:
    """Base metrics computed together: same fact, same window."""

    fact: Fact
    window_days: int | None
    metrics: list[Metric] = field(default_factory=list)


class MetricsEngine:
    """Answers `Query` objects from a gold DuckDB file (the warehouse or the published copy)."""

    def __init__(self, con: duckdb.DuckDBPyConnection, catalog: Catalog | None = None) -> None:
        self.con = con
        self.catalog = catalog or default_catalog()
        self.data_as_of, self.history_start = con.execute(
            "SELECT data_as_of, history_start FROM gold.meta_freshness").fetchall()[0]  # fmt: skip
        self._owns_connection = False

    @classmethod
    def open(cls, path: Path | str, catalog: Catalog | None = None) -> MetricsEngine:
        """Open a gold file read-only."""
        engine = cls(duckdb.connect(str(path), read_only=True), catalog)
        engine._owns_connection = True
        return engine

    def close(self) -> None:
        if self._owns_connection:
            self.con.close()

    # ------------------------------------------------------------------ public
    def resolve(self, query: Query) -> Period:
        if query.start is not None:
            return custom_period(query.start, query.end)  # type: ignore[arg-type]
        return resolve_period(query.period or "ytd", self.data_as_of, self.history_start)

    def run(self, query: Query) -> Result:
        self.validate(query)
        period = self.resolve(query)
        sql, params = self.build_sql(query, period)
        rows = self._execute(sql, params)
        comparison = None
        if query.compare:
            try:
                comparison = comparison_period(period, query.compare)
            except ValueError as exc:
                raise QueryError(str(exc)) from exc
            prev_sql, prev_params = self.build_sql(query.model_copy(update={"top": None}), comparison)
            rows = self._merge_comparison(query, rows, self._execute(prev_sql, prev_params))
        return Result(
            query=query, period=period, data_as_of=self.data_as_of, rows=rows,
            columns=self._columns(query), sql=sql, params=params, comparison=comparison,
            definitions={m: self.catalog.metrics[m].definition for m in query.metrics},
        )  # fmt: skip

    def validate(self, query: Query) -> None:
        cat = self.catalog
        for m in query.metrics:
            if m not in cat.metrics:
                raise QueryError(f"Unknown metric {m!r}")
        for d in [*query.by, *query.filters]:
            if d not in cat.dimensions:
                raise QueryError(f"Unknown dimension {d!r}")
        for d in query.filters:
            if cat.dimensions[d].is_time:
                raise QueryError(f"Filter by {d!r} is not supported: use the period instead")
        has_time = any(cat.dimensions[d].is_time for d in query.by)
        for m in query.metrics:
            for base in cat.base_metrics(m):
                fact = cat.facts[base.fact]  # type: ignore[index]
                for d in dict.fromkeys([*query.by, *query.filters]):
                    if not cat.supports(fact, cat.dimensions[d]):
                        raise QueryError(f"{m!r} can't be cut by {d!r} ({fact.label.en.lower()} has no {d})")
                if base.window_days and has_time:
                    raise QueryError(f"{m!r} uses a fixed {base.window_days}-day window and can't be split by time")
        if query.compare and has_time:
            raise QueryError("A comparison period can't be combined with a time dimension")

    # ------------------------------------------------------------------ SQL
    def build_sql(self, query: Query, period: Period) -> tuple[str, list[Any]]:
        cat = self.catalog
        groups: dict[tuple[str, int | None], _Group] = {}
        for name in query.metrics:
            for base in cat.base_metrics(name):
                g = groups.setdefault((base.fact, base.window_days), _Group(cat.facts[base.fact], base.window_days))  # type: ignore[arg-type,index]
                if base not in g.metrics:
                    g.metrics.append(base)

        dims = [cat.dimensions[d] for d in query.by]
        time_dims = [d for d in dims if d.is_time]
        params: list[Any] = []
        ctes: list[str] = []

        if any(g.fact.kind != "flow" for g in groups.values()):
            if time_dims:  # one as-of date per time bucket: its last day inside the period
                cols = ", ".join(f"t.{d.time_column} AS {d.name}" for d in time_dims)
                ctes.append(f"as_of_dates AS (SELECT {cols}, max(t.date) AS as_of FROM gold.dim_date t "
                            "WHERE t.date BETWEEN ? AND ? GROUP BY ALL)")  # fmt: skip
                params += [period.start, period.end]
            else:
                ctes.append("as_of_dates AS (SELECT CAST(? AS DATE) AS as_of)")
                params.append(period.end)

        for i, g in enumerate(groups.values()):
            ctes.extend(self._group_ctes(i, g, query, period, params))

        names = [d.name for d in dims]
        n = len(groups)
        if names:
            using = ", ".join(names)
            source = "c0" + "".join(f" FULL JOIN c{i} USING ({using})" for i in range(1, n))
        else:
            source = ", ".join(f"c{i}" for i in range(n))

        outputs = [*names]
        for name in query.metrics:
            m = cat.metrics[name]
            if m.ratio:
                num, den = m.ratio
                scale = "" if m.scale == 1 else f" * {float(m.scale)!r}"
                outputs.append(f"{num} / nullif({den}, 0){scale} AS {name}")
            else:
                outputs.append(name)

        if query.sort:
            order = [f"{query.sort} {'ASC' if query.ascending else 'DESC'} NULLS LAST"]
        elif time_dims:
            order = [f"{d.name} ASC" for d in time_dims]
        else:
            order = [f"{query.metrics[0]} DESC NULLS LAST"]
        order += [f"{d} ASC" for d in names if not any(o.startswith(f"{d} ") for o in order)]

        sql = "WITH " + ",\n".join(ctes) + f"\nSELECT {', '.join(outputs)}\nFROM {source}"
        if names or query.sort:
            sql += "\nORDER BY " + ", ".join(order)
        if query.top:
            sql += "\nLIMIT ?"
            params.append(query.top)
        return sql, params

    def _group_ctes(self, i: int, g: _Group, query: Query, period: Period, params: list[Any]) -> list[str]:
        cat = self.catalog
        fact = g.fact
        ctes: list[str] = []
        selects: list[str] = []
        joins: list[str] = []
        where: list[str] = []
        as_of_sql = "a.as_of"

        if fact.kind == "flow":
            source = f"{fact.table} f"
            if any(cat.dimensions[d].is_time for d in query.by):
                joins.append(f"JOIN gold.dim_date t ON t.date = f.{fact.date}")
        elif fact.kind == "balance":
            source = f"as_of_dates a JOIN {fact.table} f ON {fact.as_of_condition.replace('{as_of}', as_of_sql)}"  # type: ignore[union-attr]
        else:  # snapshot: the latest snapshot on or before each as-of date
            ctes.append(f"snap{i} AS (SELECT a.*, (SELECT max(s.{fact.date}) FROM {fact.table} s "
                        f"WHERE s.{fact.date} <= a.as_of) AS snapshot_date FROM as_of_dates a)")  # fmt: skip
            source = f"snap{i} a JOIN {fact.table} f ON f.{fact.date} = a.snapshot_date"

        for d in (cat.dimensions[n] for n in query.by):
            if d.is_time:
                selects.append(f"t.{d.time_column} AS {d.name}" if fact.kind == "flow" else f"a.{d.name}")
            else:
                selects.append(f"d_{d.name}.{d.column} AS {d.name}")
        for name in dict.fromkeys([*query.by, *query.filters]):
            d = cat.dimensions[name]
            if not d.is_time:
                joins.append(f"LEFT JOIN {d.table} d_{d.name} ON d_{d.name}.{d.key} = f.{d.key}")

        if fact.kind == "flow":
            start = period.start if g.window_days is None else period.end - timedelta(days=g.window_days - 1)
            where.append(f"f.{fact.date} BETWEEN ? AND ?")
            params += [start, period.end]
        for name, values in query.filters.items():
            d = cat.dimensions[name]
            where.append(f"d_{d.name}.{d.column} IN ({', '.join('?' * len(values))})")
            params += list(values)

        for m in g.metrics:
            agg = f"count(DISTINCT {m.expr})" if m.agg == "count_distinct" else f"sum({m.expr})"
            if m.where:
                agg += f" FILTER (WHERE {m.where.replace('{as_of}', as_of_sql)})"
            selects.append(f"{agg} AS {m.name}")

        body = f"SELECT {', '.join(selects)}\n    FROM {source}"
        if joins:
            body += "\n    " + "\n    ".join(joins)
        if where:
            body += "\n    WHERE " + " AND ".join(where)
        if query.by:
            body += "\n    GROUP BY ALL"
        ctes.append(f"c{i} AS (\n    {body}\n)")
        return ctes

    # ------------------------------------------------------------------ helpers
    def _execute(self, sql: str, params: list[Any]) -> pd.DataFrame:
        return self.con.execute(sql, params).df()

    def _merge_comparison(self, query: Query, cur: pd.DataFrame, prev: pd.DataFrame) -> pd.DataFrame:
        """Add <metric>_comp (comparison period) and <metric>_delta to every row."""
        prev = prev.rename(columns={m: f"{m}_comp" for m in query.metrics})
        if query.by:
            out = cur.merge(prev, on=query.by, how="left")
        else:
            out = cur.assign(**{f"{m}_comp": prev[f"{m}_comp"].iloc[0] for m in query.metrics})
        for m in query.metrics:
            unit = self.catalog.metrics[m].unit
            if unit in ("pct", "days"):  # difference in points / days
                out[f"{m}_delta"] = out[m] - out[f"{m}_comp"]
            else:  # relative change; undefined when the comparison is 0 or missing
                comp = out[f"{m}_comp"].astype(float)
                out[f"{m}_delta"] = out[m].astype(float) / comp.where(comp != 0) - 1
        return out

    def _columns(self, query: Query) -> list[Column]:
        cols = [Column(d, "dimension", self.catalog.dimensions[d].label) for d in query.by]
        for m in query.metrics:
            metric = self.catalog.metrics[m]
            cols.append(Column(m, "metric", metric.label, metric.unit))
            if query.compare:
                cols.append(Column(f"{m}_comp", "metric", Text(es=f"{metric.label.es} (comparación)",
                                                               en=f"{metric.label.en} (comparison)"), metric.unit))  # fmt: skip
                delta_unit = metric.unit if metric.unit in ("pct", "days") else "pct"
                cols.append(Column(f"{m}_delta", "metric", Text(es="Variación", en="Change"), delta_unit))
        return cols
