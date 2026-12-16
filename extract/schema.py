"""Turn Odoo records into typed Arrow tables for bronze.

Bronze stays close to the API's output, with two cleanups so every Parquet file
of a model has the same schema:

- Odoo returns `False` for an empty value of any type; here it becomes null
  (except for boolean fields, where False is a real value).
- A many2one `[id, "Name"]` is split into `<field>` (the id) and `<field>_name`
  (the display name in the extraction language), e.g. `partner_id`,
  `partner_id_name`. Renaming to dimension keys happens in silver.

Datetimes are UTC (Odoo stores and returns them in UTC); dates are calendar dates.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

import pyarrow as pa

ODOO_TO_ARROW: dict[str, pa.DataType] = {
    "integer": pa.int64(),
    "float": pa.float64(),
    "monetary": pa.float64(),
    "boolean": pa.bool_(),
    "char": pa.string(),
    "text": pa.string(),
    "html": pa.string(),
    "selection": pa.string(),
    "reference": pa.string(),
    "date": pa.date32(),
    "datetime": pa.timestamp("s"),
    "many2one": pa.int64(),
    "many2one_reference": pa.int64(),
    "one2many": pa.list_(pa.int64()),
    "many2many": pa.list_(pa.int64()),
}
# json, properties and any future type are kept as JSON text.
FALLBACK_TYPE = pa.string()
UNSUPPORTED_TYPES = frozenset({"binary", "image"})  # never extracted: large and useless for analytics

META_COLUMNS = [pa.field("_run_id", pa.string()), pa.field("_extracted_at", pa.timestamp("s"))]


def arrow_schema(field_types: dict[str, str]) -> pa.Schema:
    """Schema for the given {field: odoo_type}, in that order, plus metadata columns."""
    cols: list[pa.Field] = []
    for name, odoo_type in field_types.items():
        cols.append(pa.field(name, ODOO_TO_ARROW.get(odoo_type, FALLBACK_TYPE)))
        if odoo_type == "many2one":
            cols.append(pa.field(f"{name}_name", pa.string()))
    return pa.schema(cols + META_COLUMNS)


_DATETIME_RE = re.compile(r"^(\d{1,4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}):(\d{2}))?")


def parse_odoo_datetime(value: str) -> dt.datetime:
    """Parse Odoo's 'YYYY-MM-DD HH:MM:SS'. Odoo 19 writes datetime.min as '1-01-01 00:00:00'
    (product.value's opening zero-cost anchors), so the year is not always 4 digits."""
    m = _DATETIME_RE.match(value)
    if not m:
        raise ValueError(f"Unexpected Odoo datetime: {value!r}")
    parts = [int(p) if p else 0 for p in m.groups()]
    return dt.datetime(*parts)  # type: ignore[arg-type]


def _parse_date(value: str) -> dt.date:
    return parse_odoo_datetime(value).date()


def _convert(value: Any, odoo_type: str) -> Any:
    if odoo_type == "boolean":
        return bool(value)
    if value is False or value is None:
        return None
    if odoo_type == "date":
        return _parse_date(value)
    if odoo_type == "datetime":
        return parse_odoo_datetime(value)
    if odoo_type in ("one2many", "many2many"):
        return [int(v) for v in value]
    if odoo_type in ("integer", "many2one_reference"):
        return int(value)
    if odoo_type in ("float", "monetary"):
        return float(value)
    if odoo_type in ODOO_TO_ARROW:
        return value
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)


def records_to_table(
    records: list[dict[str, Any]],
    field_types: dict[str, str],
    schema: pa.Schema,
    run_id: str,
    extracted_at: dt.datetime,
) -> pa.Table:
    """Convert one API batch to an Arrow table with the model's fixed schema."""
    columns: dict[str, list[Any]] = {f.name: [] for f in schema}
    for rec in records:
        for name, odoo_type in field_types.items():
            value = rec.get(name, False)
            if odoo_type == "many2one":
                # [id, "Name"]; the JSON-2 API may also return a bare id or {"id":..,"display_name":..}
                if isinstance(value, (list, tuple)) and value:
                    columns[name].append(int(value[0]))
                    columns[f"{name}_name"].append(value[1] if len(value) > 1 else None)
                elif isinstance(value, dict):
                    columns[name].append(int(value["id"]))
                    columns[f"{name}_name"].append(value.get("display_name"))
                elif isinstance(value, int) and not isinstance(value, bool):
                    columns[name].append(value)
                    columns[f"{name}_name"].append(None)
                else:
                    columns[name].append(None)
                    columns[f"{name}_name"].append(None)
            else:
                columns[name].append(_convert(value, odoo_type))
    n = len(records)
    columns["_run_id"] = [run_id] * n
    columns["_extracted_at"] = [extracted_at] * n
    return pa.table(columns, schema=schema)
