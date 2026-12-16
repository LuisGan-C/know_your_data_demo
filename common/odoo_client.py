"""Minimal Odoo external-API client over XML-RPC (Python standard library only).

Why XML-RPC: it is available on every Odoo version a client is likely to run
(14 through 19+). Odoo 19 also offers the newer JSON-2 API and marks XML-RPC as
deprecated, so this module is the single place to add a JSON-2 transport later.

`read_only=True` restricts calls to read methods. The analytics pipeline must
always use a read-only client; only the bootstrap and the synthetic data
generator (local demo instance) create writable clients.
"""

from __future__ import annotations

import http.client
import logging
import time
import xmlrpc.client
from typing import Any

from common.settings import OdooSettings

log = logging.getLogger(__name__)

READ_METHODS = frozenset(
    {"search", "search_read", "search_count", "read", "read_group", "fields_get", "name_search", "check_access_rights"}
)


class OdooError(RuntimeError):
    """Raised for authentication problems or forbidden calls."""


class _TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, timeout: float) -> None:
        super().__init__()
        self._timeout = timeout

    def make_connection(self, host: Any) -> http.client.HTTPConnection:
        conn = super().make_connection(host)
        conn.timeout = self._timeout
        return conn


class _TimeoutSafeTransport(xmlrpc.client.SafeTransport):
    def __init__(self, timeout: float) -> None:
        super().__init__()
        self._timeout = timeout

    def make_connection(self, host: Any) -> http.client.HTTPConnection:
        conn = super().make_connection(host)
        conn.timeout = self._timeout
        return conn


def server_proxy(url: str, timeout: float = 120) -> xmlrpc.client.ServerProxy:
    """Create an XML-RPC proxy with a socket timeout (seconds)."""
    transport_cls = _TimeoutSafeTransport if url.startswith("https") else _TimeoutTransport
    return xmlrpc.client.ServerProxy(url, transport=transport_cls(timeout), allow_none=True)


def wait_for_server(base_url: str, timeout_s: float = 180, poll_s: float = 3) -> dict[str, Any]:
    """Poll Odoo until it answers `version()`; return the version info."""
    common = server_proxy(f"{base_url}/xmlrpc/2/common", timeout=10)
    deadline = time.monotonic() + timeout_s
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            return common.version()
        except (OSError, xmlrpc.client.ProtocolError) as exc:  # server still starting
            last_error = exc
            time.sleep(poll_s)
    raise TimeoutError(f"Odoo at {base_url} did not respond within {timeout_s}s: {last_error}")


class OdooClient:
    """Thin wrapper around Odoo's `common` and `object` XML-RPC services."""

    def __init__(
        self,
        url: str,
        db: str,
        username: str,
        password: str,
        *,
        read_only: bool = True,
        timeout: float = 120,
    ) -> None:
        self.url = url.rstrip("/")
        self.db = db
        self.username = username
        self._password = password
        self.read_only = read_only
        self._common = server_proxy(f"{self.url}/xmlrpc/2/common", timeout)
        self._models = server_proxy(f"{self.url}/xmlrpc/2/object", timeout)
        self._uid: int | None = None

    @classmethod
    def from_settings(cls, settings: OdooSettings, *, read_only: bool = True, timeout: float = 120) -> OdooClient:
        return cls(
            settings.url, settings.db, settings.username, settings.password, read_only=read_only, timeout=timeout
        )

    def server_version(self) -> dict[str, Any]:
        """Return Odoo's version info (no authentication needed)."""
        return self._common.version()

    @property
    def uid(self) -> int:
        if self._uid is None:
            uid = self._common.authenticate(self.db, self.username, self._password, {})
            if not uid:
                raise OdooError(f"Authentication failed for user '{self.username}' on database '{self.db}'.")
            self._uid = uid
            log.debug("Authenticated as uid=%s on %s/%s", uid, self.url, self.db)
        return self._uid

    def execute(self, model: str, method: str, *args: Any, **kwargs: Any) -> Any:
        """Call `model.method(*args, **kwargs)` through execute_kw."""
        if self.read_only and method not in READ_METHODS:
            raise OdooError(f"Read-only client refused write-capable call {model}.{method}().")
        try:
            return self._models.execute_kw(self.db, self.uid, self._password, model, method, list(args), kwargs)
        except xmlrpc.client.Fault as exc:
            # Odoo's XML-RPC server cannot serialize a None return value. The
            # method has already run and its transaction is committed by then,
            # so a None-returning action (e.g. stock.quant.action_apply_inventory)
            # is a success.
            if "cannot marshal None" in exc.faultString:
                return None
            raise

    def search_read(
        self,
        model: str,
        domain: list | None = None,
        fields: list[str] | None = None,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        if fields is not None:
            kwargs["fields"] = fields
        return self.execute(model, "search_read", domain or [], **kwargs)

    def model_exists(self, model: str) -> bool:
        return self.execute("ir.model", "search_count", [("model", "=", model)]) > 0

    def field_names(self, model: str) -> set[str]:
        return set(self.execute(model, "fields_get", attributes=["type"]).keys())
