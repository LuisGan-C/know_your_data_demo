"""Read-only access to Odoo for the extraction pipeline.

`OdooSource` is the one interface the extractor talks to. Two transports:

- `Json2Source`: Odoo 19+ JSON-2 API (`POST /json/2/<model>/<method>`, bearer
  API key). The default, and Odoo's recommended API from version 19 on.
- `XmlRpcSource`: XML-RPC with the same API key used as the password. Works on
  Odoo 14-19 (deprecated in 19), so a client on Odoo 17 or 18 only changes
  ODOO_TRANSPORT in .env.

Both refuse any method that is not a read: the pipeline can never write to a
client's Odoo, even if a bug asked it to.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
import xmlrpc.client
from abc import ABC, abstractmethod
from typing import Any

from common.odoo_client import OdooClient, OdooError
from common.settings import ExtractSettings

log = logging.getLogger(__name__)

READ_METHODS = frozenset({"search", "search_read", "search_count", "read", "fields_get"})
RETRIES = 3


class ModelNotFound(OdooError):
    """The model is not installed on this Odoo (version or module difference)."""


class OdooSource(ABC):
    """Read-only Odoo access shared by every transport."""

    name: str = "abstract"

    def __init__(self, settings: ExtractSettings) -> None:
        self.settings = settings
        self.base_context: dict[str, Any] = {"lang": settings.lang, "active_test": False}

    # -- transport -------------------------------------------------------------------------
    @abstractmethod
    def _call(self, model: str, method: str, kwargs: dict[str, Any]) -> Any:
        """Send one model-level call; kwargs already include `context`."""

    @abstractmethod
    def server_version(self) -> str:
        """Odoo's server version string, e.g. '19.0-20251208'."""

    def call(self, model: str, method: str, **kwargs: Any) -> Any:
        """Call a read method with the pipeline's context, retrying network errors."""
        if method not in READ_METHODS:
            raise OdooError(f"Extraction source refused non-read call {model}.{method}().")
        kwargs["context"] = {**self.base_context, **kwargs.get("context", {})}
        for attempt in range(1, RETRIES + 1):
            try:
                return self._call(model, method, kwargs)
            except (ConnectionError, TimeoutError, urllib.error.URLError) as exc:
                if attempt == RETRIES:
                    raise
                wait = 2**attempt
                log.warning("%s.%s failed (%s); retry %d/%d in %ds", model, method, exc, attempt, RETRIES, wait)
                time.sleep(wait)
        raise AssertionError("unreachable")

    # -- helpers used by the extractor -----------------------------------------------------
    def fields_get(self, model: str) -> dict[str, dict[str, Any]]:
        """Field metadata the API user can see (fields it may not read are left out).

        Raises ModelNotFound when the model is not installed. (The read-only user
        has no access to ir.model, so existence is tested this way.)
        """
        return self.call(model, "fields_get", attributes=["type", "store", "relation", "string"])

    def search_count(self, model: str, domain: list) -> int:
        return self.call(model, "search_count", domain=domain)

    def search_read(self, model: str, domain: list, fields: list[str], limit: int, order: str) -> list[dict]:
        return self.call(model, "search_read", domain=domain, fields=fields, limit=limit, order=order)

    def search_ids(self, model: str, domain: list, limit: int, order: str = "id") -> list[int]:
        return self.call(model, "search", domain=domain, limit=limit, order=order)


class Json2Source(OdooSource):
    """Odoo 19+ JSON-2 API, authenticated with an API key."""

    name = "json2"

    def __init__(self, settings: ExtractSettings, timeout: float = 300) -> None:
        super().__init__(settings)
        self.timeout = timeout

    def _request(self, path: str, body: dict[str, Any] | None) -> Any:
        headers = {"X-Odoo-Database": self.settings.db, "Authorization": f"bearer {self.settings.api_key}"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            f"{self.settings.url}{path}", data=data, headers=headers, method="POST" if body is not None else "GET"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(detail)
                detail = f"{payload.get('name', '')}: {payload.get('message', detail)}"
            except json.JSONDecodeError:
                detail = detail[:300]
            if exc.code == 404 and "does not exist" in detail:
                raise ModelNotFound(detail) from exc
            if exc.code >= 500 and "psycopg" not in detail:
                # Let call() retry gateway/server hiccups like a dropped connection.
                raise ConnectionError(f"HTTP {exc.code} on {path}: {detail}") from exc
            raise OdooError(f"HTTP {exc.code} on {path}: {detail}") from exc

    def _call(self, model: str, method: str, kwargs: dict[str, Any]) -> Any:
        return self._request(f"/json/2/{model}/{method}", kwargs)

    def server_version(self) -> str:
        return str(self._request("/json/version", None).get("version", "unknown"))


class XmlRpcSource(OdooSource):
    """XML-RPC transport (Odoo 14-19); the API key replaces the password."""

    name = "xmlrpc"

    def __init__(self, settings: ExtractSettings, timeout: float = 300) -> None:
        super().__init__(settings)
        self._client = OdooClient(
            settings.url, settings.db, settings.login, settings.api_key, read_only=True, timeout=timeout
        )

    def _call(self, model: str, method: str, kwargs: dict[str, Any]) -> Any:
        # XML-RPC's execute_kw takes the domain positionally for search* methods.
        kwargs = dict(kwargs)
        args = [kwargs.pop("domain")] if "domain" in kwargs else []
        try:
            return self._client.execute(model, method, *args, **kwargs)
        except xmlrpc.client.Fault as exc:
            if f"Object {model} doesn't exist" in exc.faultString:
                raise ModelNotFound(exc.faultString) from exc
            raise OdooError(exc.faultString.strip().splitlines()[-1][:500]) from exc

    def server_version(self) -> str:
        return str(self._client.server_version().get("server_version", "unknown"))


def make_source(settings: ExtractSettings) -> OdooSource:
    """Build the transport named by ODOO_TRANSPORT."""
    return Json2Source(settings) if settings.transport == "json2" else XmlRpcSource(settings)
