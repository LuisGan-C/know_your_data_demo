"""Load configuration from the project's .env file.

Everything instance-specific (URL, database, credentials) lives in .env so that
pointing the pipeline at a client's Odoo is a configuration change only.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

_loaded = False


def _ensure_env_loaded() -> None:
    """Load .env once; real environment variables take precedence."""
    global _loaded
    if not _loaded:
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        _loaded = True


def get_env(name: str, default: str | None = None, *, required: bool = False) -> str | None:
    """Return an environment variable, optionally failing if it is missing."""
    _ensure_env_loaded()
    value = os.getenv(name, default)
    if required and not value:
        raise RuntimeError(f"Missing required setting '{name}'. Add it to {PROJECT_ROOT / '.env'}.")
    return value


@dataclass(frozen=True)
class OdooSettings:
    """Connection settings for one Odoo instance."""

    url: str
    db: str
    username: str
    password: str


def load_odoo_settings() -> OdooSettings:
    """Build OdooSettings from .env (ODOO_URL, ODOO_DB, ODOO_USER, ODOO_PASSWORD)."""
    return OdooSettings(
        url=get_env("ODOO_URL", required=True).rstrip("/"),
        db=get_env("ODOO_DB", required=True),
        username=get_env("ODOO_USER", required=True),
        password=get_env("ODOO_PASSWORD", required=True),
    )


@dataclass(frozen=True)
class ExtractSettings:
    """Settings for the read-only extraction pipeline (Phase 3)."""

    url: str
    db: str
    login: str  # the read-only API user (only used by the XML-RPC transport)
    api_key: str  # API key of that user; never the admin password
    transport: str  # "json2" (Odoo 19+) or "xmlrpc" (Odoo 14-18 and fallback)
    lang: str  # language for translated values (product names, selections)
    data_dir: Path  # root of bronze/ and warehouse/


@dataclass(frozen=True)
class TransformSettings:
    """Settings for silver/gold (Phase 4)."""

    data_dir: Path
    timezone: str  # business time zone: UTC datetimes become local dates in gold
    segment_tag: str  # parent partner tag whose children are the customer segments
    targets_csv: Path  # monthly sales targets (outside Odoo)


def _project_path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def load_transform_settings() -> TransformSettings:
    """Build TransformSettings from .env (KYD_DATA_DIR, ODOO_TIMEZONE, KYD_SEGMENT_TAG, KYD_TARGETS_CSV)."""
    return TransformSettings(
        data_dir=_project_path(get_env("KYD_DATA_DIR", "data")),
        timezone=get_env("ODOO_TIMEZONE", "America/Monterrey"),
        segment_tag=get_env("KYD_SEGMENT_TAG", "Segmento"),
        targets_csv=_project_path(get_env("KYD_TARGETS_CSV", "data/targets/targets_monthly.csv")),
    )


def load_extract_settings() -> ExtractSettings:
    """Build ExtractSettings from .env (ODOO_URL, ODOO_DB, ODOO_EXTRACT_USER, ODOO_API_KEY, ...)."""
    transport = get_env("ODOO_TRANSPORT", "json2").lower()
    if transport not in {"json2", "xmlrpc"}:
        raise RuntimeError(f"ODOO_TRANSPORT must be 'json2' or 'xmlrpc', not '{transport}'.")
    data_dir = _project_path(get_env("KYD_DATA_DIR", "data"))
    return ExtractSettings(
        url=get_env("ODOO_URL", required=True).rstrip("/"),
        db=get_env("ODOO_DB", required=True),
        login=get_env("ODOO_EXTRACT_USER", "kyd_extract"),
        api_key=get_env("ODOO_API_KEY", required=True),
        transport=transport,
        lang=get_env("ODOO_LANG", "es_MX"),
        data_dir=data_dir,
    )
