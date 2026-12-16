"""Load and validate the semantic-layer definitions (metrics/definitions/*.yaml).

The catalog is the single source of truth for what can be asked: dashboards, the MCP
tools and the evals all read it. Validation happens at load time, so a typo in the YAML
fails fast instead of producing a wrong number later.

Identifiers in the YAML (tables, columns, keys) are checked against a strict pattern:
they are the only names the engine ever writes into SQL. Values from requests are
always bound as parameters.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFINITIONS_DIR = Path(__file__).parent / "definitions"

_NAME = r"^[a-z][a-z0-9_]*$"
_TABLE = r"^gold\.[a-z][a-z0-9_]*$"

FactKind = Literal["flow", "balance", "snapshot"]
Unit = Literal["MXN", "pct", "days", "qty", "count"]


class Text(BaseModel):
    """A bilingual string."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    es: str = Field(min_length=1)
    en: str = Field(min_length=1)


class Fact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(pattern=_NAME)
    table: str = Field(pattern=_TABLE)
    kind: FactKind
    date: str | None = Field(default=None, pattern=_NAME)
    as_of_condition: str | None = None
    keys: tuple[str, ...] = ()
    label: Text

    @model_validator(mode="after")
    def _check(self) -> Fact:
        if self.kind in ("flow", "snapshot") and not self.date:
            raise ValueError(f"fact {self.name}: a {self.kind} fact needs `date`")
        if self.kind == "balance" and "{as_of}" not in (self.as_of_condition or ""):
            raise ValueError(f"fact {self.name}: a balance fact needs an `as_of_condition` using {{as_of}}")
        for k in self.keys:
            if not re.match(_NAME, k):
                raise ValueError(f"fact {self.name}: bad key {k!r}")
        return self


class Dimension(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(pattern=_NAME)
    label: Text
    table: str | None = Field(default=None, pattern=_TABLE)
    key: str | None = Field(default=None, pattern=_NAME)
    column: str | None = Field(default=None, pattern=_NAME)
    time_column: str | None = Field(default=None, pattern=_NAME)

    @property
    def is_time(self) -> bool:
        return self.time_column is not None

    @model_validator(mode="after")
    def _check(self) -> Dimension:
        entity = (self.table, self.key, self.column)
        if self.is_time == any(entity) or (not self.is_time and not all(entity)):
            raise ValueError(f"dimension {self.name}: give either `time_column`, or `table`, `key` and `column`")
        return self


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(pattern=_NAME)
    label: Text
    definition: Text
    unit: Unit
    public: bool = True
    # Base metric
    fact: str | None = None
    expr: str | None = None
    agg: Literal["sum", "count_distinct"] = "sum"
    where: str | None = None
    window_days: int | None = Field(default=None, ge=1, le=3660)
    # Ratio metric
    ratio: tuple[str, str] | None = None
    scale: float = 1.0

    @property
    def is_ratio(self) -> bool:
        return self.ratio is not None

    @model_validator(mode="after")
    def _check(self) -> Metric:
        base = (self.fact, self.expr)
        if self.is_ratio and any(base) or not self.is_ratio and not all(base):
            raise ValueError(f"metric {self.name}: give either `fact` and `expr`, or `ratio`")
        if self.is_ratio and (self.where or self.window_days):
            raise ValueError(f"metric {self.name}: `where`/`window_days` belong on the ratio's base metrics")
        return self


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    facts: dict[str, Fact]
    dimensions: dict[str, Dimension]
    metrics: dict[str, Metric]

    @model_validator(mode="after")
    def _check(self) -> Catalog:
        for m in self.metrics.values():
            if m.is_ratio:
                for part in m.ratio:  # type: ignore[union-attr]
                    if part not in self.metrics or self.metrics[part].is_ratio:
                        raise ValueError(f"metric {m.name}: ratio part {part!r} must be a base metric")
                continue
            if m.fact not in self.facts:
                raise ValueError(f"metric {m.name}: unknown fact {m.fact!r}")
            fact = self.facts[m.fact]
            if "{as_of}" in (m.where or "") and fact.kind == "flow":
                raise ValueError(f"metric {m.name}: {{as_of}} only exists for balance/snapshot facts")
            if m.window_days and fact.kind != "flow":
                raise ValueError(f"metric {m.name}: `window_days` only applies to flow facts")
        return self

    # ------------------------------------------------------------------ queries
    def base_metrics(self, name: str) -> list[Metric]:
        """The base metrics a metric is computed from (itself, or the ratio's two parts)."""
        m = self.metrics[name]
        return [self.metrics[p] for p in m.ratio] if m.ratio else [m]

    def facts_of(self, name: str) -> list[Fact]:
        names = dict.fromkeys(b.fact for b in self.base_metrics(name))
        return [self.facts[f] for f in names if f]

    def supports(self, fact: Fact, dim: Dimension) -> bool:
        return dim.is_time or dim.key in fact.keys

    def dims_for(self, *metric_names: str) -> list[str]:
        """Dimensions that can cut every one of the given metrics."""
        facts = [f for n in metric_names for f in self.facts_of(n)]
        return [d.name for d in self.dimensions.values() if all(self.supports(f, d) for f in facts)]

    def public_metrics(self) -> list[Metric]:
        return [m for m in self.metrics.values() if m.public]


def _read(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return {name: {"name": name, **spec} for name, spec in data.items()}


def load_catalog(directory: Path = DEFINITIONS_DIR) -> Catalog:
    """Read and validate facts.yaml, dimensions.yaml and metrics.yaml."""
    return Catalog(
        facts=_read(directory / "facts.yaml"),
        dimensions=_read(directory / "dimensions.yaml"),
        metrics=_read(directory / "metrics.yaml"),
    )


@lru_cache(maxsize=1)
def default_catalog() -> Catalog:
    """The project's catalog, loaded once per process."""
    return load_catalog()
