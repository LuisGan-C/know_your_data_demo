"""Load and validate config/odoo_models.yaml (which models and fields to extract)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from common.settings import PROJECT_ROOT

DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "odoo_models.yaml"
MODES = ("incremental", "snapshot")
ALWAYS_FIELDS = ("id", "write_date")


@dataclass(frozen=True)
class ModelSpec:
    """Extraction settings for one Odoo model."""

    model: str
    fields: tuple[str, ...]
    optional_fields: tuple[str, ...] = ()
    domain: tuple[Any, ...] = ()
    mode: str = "incremental"
    optional: bool = False
    batch_size: int = 2000

    @property
    def folder(self) -> str:
        """Folder name in bronze: the model name as-is (dots are fine on every OS)."""
        return self.model


@dataclass(frozen=True)
class ExtractConfig:
    models: tuple[ModelSpec, ...]
    lookback_minutes: int = 15
    path: Path = field(default=DEFAULT_CONFIG_PATH)

    def select(self, names: list[str] | None) -> list[ModelSpec]:
        """Return the requested models (all when `names` is empty), in config order."""
        if not names:
            return list(self.models)
        known = {m.model: m for m in self.models}
        unknown = [n for n in names if n not in known]
        if unknown:
            raise ValueError(f"Models not in {self.path.name}: {', '.join(unknown)}")
        return [m for m in self.models if m.model in names]


def load_extract_config(path: Path = DEFAULT_CONFIG_PATH) -> ExtractConfig:
    """Parse the YAML file; raise ValueError with a clear message on mistakes."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    defaults = raw.get("defaults", {}) or {}
    default_batch = int(defaults.get("batch_size", 2000))
    specs: list[ModelSpec] = []
    for model, body in (raw.get("models") or {}).items():
        body = body or {}
        unknown_keys = set(body) - {"fields", "optional_fields", "domain", "mode", "optional", "batch_size"}
        if unknown_keys:
            raise ValueError(f"{model}: unknown keys {sorted(unknown_keys)} in {path.name}")
        mode = body.get("mode", "incremental")
        if mode not in MODES:
            raise ValueError(f"{model}: mode must be one of {MODES}, not '{mode}'")
        fields_ = [f for f in body.get("fields", []) if f not in ALWAYS_FIELDS]
        optional_fields = [f for f in body.get("optional_fields", []) if f not in ALWAYS_FIELDS]
        dupes = {f for f in fields_ + optional_fields if (fields_ + optional_fields).count(f) > 1}
        if dupes:
            raise ValueError(f"{model}: fields listed twice: {sorted(dupes)}")
        specs.append(
            ModelSpec(
                model=model,
                fields=tuple(fields_),
                optional_fields=tuple(optional_fields),
                domain=tuple(tuple(d) if isinstance(d, list) else d for d in body.get("domain", []) or []),
                mode=mode,
                optional=bool(body.get("optional", False)),
                batch_size=int(body.get("batch_size", default_batch)),
            )
        )
    if not specs:
        raise ValueError(f"No models configured in {path}")
    return ExtractConfig(models=tuple(specs), lookback_minutes=int(defaults.get("lookback_minutes", 15)), path=path)
