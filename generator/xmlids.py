"""Idempotent record creation using Odoo external IDs (ir.model.data).

Every record the generator creates is tagged `kyd_demo.<name>`. Re-running a
loader therefore finds existing records instead of duplicating them, and a
crashed run can simply be restarted.
"""

from __future__ import annotations

import logging
from typing import Any

from common.odoo_client import OdooClient
from generator.config import XMLID_MODULE

log = logging.getLogger(__name__)


class XmlIds:
    """Lookup/create helper for one external-ID module."""

    def __init__(self, client: OdooClient, module: str = XMLID_MODULE) -> None:
        self.client = client
        self.module = module
        self._cache: dict[str, dict[str, int]] = {}

    def existing(self, model: str) -> dict[str, int]:
        """All external-ID names of this module for `model` -> res_id (cached)."""
        if model not in self._cache:
            rows = self.client.search_read(
                "ir.model.data", [("module", "=", self.module), ("model", "=", model)], ["name", "res_id"]
            )
            self._cache[model] = {r["name"]: r["res_id"] for r in rows}
        return self._cache[model]

    def register(self, model: str, pairs: list[tuple[str, int]]) -> None:
        """Attach external IDs to existing records."""
        if not pairs:
            return
        self.client.execute(
            "ir.model.data",
            "create",
            [{"module": self.module, "name": n, "model": model, "res_id": rid, "noupdate": True} for n, rid in pairs],
        )
        self.existing(model).update(dict(pairs))

    def adopt(self, model: str, name: str, res_id: int) -> int:
        """Tag a record Odoo already had (e.g. the default warehouse)."""
        if name not in self.existing(model):
            self.register(model, [(name, res_id)])
        return self.existing(model)[name]

    def ensure(
        self,
        model: str,
        rows: list[tuple[str, dict[str, Any]]],
        *,
        batch_size: int = 100,
        context: dict[str, Any] | None = None,
    ) -> dict[str, int]:
        """Create the rows whose external ID does not exist yet; return name -> id for all rows."""
        known = self.existing(model)
        missing = [(n, v) for n, v in rows if n not in known]
        for start in range(0, len(missing), batch_size):
            chunk = missing[start : start + batch_size]
            kwargs = {"context": context} if context else {}
            ids = self.client.execute(model, "create", [v for _, v in chunk], **kwargs)
            self.register(model, list(zip([n for n, _ in chunk], ids, strict=True)))
            log.info("  %s: created %d/%d", model, min(start + batch_size, len(missing)), len(missing))
        if not missing:
            log.info("  %s: all %d already exist", model, len(rows))
        return {n: known[n] for n, _ in rows}
