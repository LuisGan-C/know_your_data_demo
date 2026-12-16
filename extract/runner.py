"""Extract configured Odoo models into bronze Parquet.

Modes per model and run:
- full:        no watermark yet (first run) or --full-refresh: every row.
- incremental: rows with write_date > watermark.
- snapshot:    configured `mode: snapshot` (e.g. stock.quant): every row, every run.

Watermark rule. Odoo stamps write_date with the *start* time of the database
transaction, so a transaction still open during our read can later commit rows
dated earlier than what we already saw. The watermark therefore never advances
past (run start - lookback_minutes):

    watermark = min(max write_date seen, run start - lookback)

On an idle database a second run reads nothing; on a busy one it re-reads the
last few minutes, and silver keeps one row per id (latest write_date).

Deletions: after reading a model, the run also stores the full list of ids that
exist in Odoo (`bronze/_ids/`); silver drops ids missing from the latest list.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from dataclasses import dataclass
from typing import Any

from common.settings import ExtractSettings
from extract.bronze import BronzeWriter, check_source_marker, write_ids
from extract.config import ExtractConfig, ModelSpec
from extract.ops import OpsStore, utc_now
from extract.schema import UNSUPPORTED_TYPES, arrow_schema, parse_odoo_datetime, records_to_table
from extract.sources import ModelNotFound, OdooSource

log = logging.getLogger(__name__)

ODOO_DT_FORMAT = "%Y-%m-%d %H:%M:%S"
IDS_PAGE = 50_000


class ExtractError(RuntimeError):
    """A model cannot be extracted as configured (missing field, no access, ...)."""


@dataclass
class ModelResult:
    model: str
    mode: str
    rows: int = 0
    odoo_count: int | None = None
    seconds: float = 0.0
    status: str = "ok"
    message: str | None = None
    since: dt.datetime | None = None  # watermark used (incremental runs)
    max_write_date: dt.datetime | None = None


def new_run_id(now: dt.datetime | None = None) -> str:
    """Sortable, filesystem-safe run id, e.g. 20261210T153000Z."""
    return (now or utc_now()).strftime("%Y%m%dT%H%M%SZ")


def resolve_fields(spec: ModelSpec, meta: dict[str, dict[str, Any]]) -> tuple[dict[str, str], list[str]]:
    """Return ({field: odoo_type} to read, warnings). Raise ExtractError on config problems.

    `meta` comes from fields_get *as the API user*, so a field the user may not read
    shows up here as missing, which is what we want.
    """
    warnings: list[str] = []
    missing = [f for f in spec.fields if f not in meta]
    if missing:
        raise ExtractError(
            f"{spec.model}: fields not found or not readable by the API user: {', '.join(missing)}. "
            "Check the Odoo version/modules, or move them to optional_fields."
        )
    absent_optional = [f for f in spec.optional_fields if f not in meta]
    if absent_optional:
        warnings.append(f"optional fields not available, skipped: {', '.join(absent_optional)}")
    wanted = ["id", "write_date", *spec.fields, *[f for f in spec.optional_fields if f in meta]]
    types = {f: meta[f]["type"] for f in wanted}

    bad_types = [f for f, t in types.items() if t in UNSUPPORTED_TYPES]
    if bad_types:
        raise ExtractError(f"{spec.model}: binary/image fields are not extracted: {', '.join(bad_types)}")
    if spec.mode == "incremental":
        computed = [f for f in wanted if f != "id" and not meta[f].get("store", True)]
        if computed:
            raise ExtractError(
                f"{spec.model}: non-stored fields can go stale in incremental mode: {', '.join(computed)}. "
                "Read them from the model that stores them, or use mode: snapshot."
            )
    clashes = [f"{f}_name" for f, t in types.items() if t == "many2one" and f"{f}_name" in types]
    if clashes:
        raise ExtractError(f"{spec.model}: column name clash with many2one names: {', '.join(clashes)}")
    return types, warnings


class Extractor:
    def __init__(
        self,
        source: OdooSource,
        settings: ExtractSettings,
        config: ExtractConfig,
        ops: OpsStore,
        *,
        run_id: str,
        full_refresh: bool = False,
    ) -> None:
        self.source = source
        self.settings = settings
        self.config = config
        self.ops = ops
        self.run_id = run_id
        self.full_refresh = full_refresh
        self.bronze_dir = settings.data_dir / "bronze"
        self.source_key = f"{settings.url}|{settings.db}"
        self.started_at = utc_now()

    # -- public ---------------------------------------------------------------------------
    def run(self, specs: list[ModelSpec]) -> list[ModelResult]:
        """Extract each model; a failing model is logged and the others continue."""
        check_source_marker(self.bronze_dir, self.source_key)
        version = self.source.server_version()
        log.info("Run %s: %s (%s, Odoo %s), %d models%s", self.run_id, self.source_key, self.source.name,
                 version, len(specs), ", FULL REFRESH" if self.full_refresh else "")  # fmt: skip
        self.ops.start_run(self.run_id, "extract", self.source_key, self.source.name, version, self.full_refresh)
        results = []
        for spec in specs:
            t0 = time.monotonic()
            try:
                result = self.extract_model(spec)
            except Exception as exc:  # noqa: BLE001 - recorded, run continues, exit code reflects it
                log.error("%s: FAILED: %s", spec.model, exc)
                result = ModelResult(spec.model, "failed", status="failed", message=str(exc)[:1000])
            result.seconds = round(time.monotonic() - t0, 2)
            self.ops.log_model(self.run_id, spec.model, result.mode, rows=result.rows, odoo_count=result.odoo_count,
                               seconds=result.seconds, status=result.status, message=result.message,
                               since=result.since, max_write_date=result.max_write_date)  # fmt: skip
            results.append(result)
        failed = [r.model for r in results if r.status == "failed"]
        self.ops.finish_run(self.run_id, "failed" if failed else "ok", f"failed: {', '.join(failed)}" if failed else None)
        return results

    def check(self, specs: list[ModelSpec]) -> list[tuple[str, str, str]]:
        """Validate the config against Odoo without extracting: [(model, status, detail)]."""
        out = []
        for spec in specs:
            try:
                try:
                    meta = self.source.fields_get(spec.model)
                except ModelNotFound:
                    out.append((spec.model, "SKIP" if spec.optional else "FAIL", "model does not exist"))
                    continue
                types, warnings = resolve_fields(spec, meta)
                count = self.source.search_count(spec.model, list(spec.domain))
                detail = f"{len(types)} fields, {count:,} rows"
                out.append((spec.model, "WARN" if warnings else "OK", "; ".join([detail, *warnings])))
            except Exception as exc:  # noqa: BLE001 - reported per model
                out.append((spec.model, "FAIL", str(exc)[:300]))
        return out

    # -- one model ------------------------------------------------------------------------
    def extract_model(self, spec: ModelSpec) -> ModelResult:
        try:
            meta = self.source.fields_get(spec.model)
        except ModelNotFound:
            if spec.optional:
                log.info("%s: not on this Odoo version; skipped (optional).", spec.model)
                return ModelResult(spec.model, "skipped", status="skipped", message="model does not exist")
            raise ExtractError(f"model {spec.model} does not exist (mark it optional: true if expected)") from None

        types, warnings = resolve_fields(spec, meta)
        for w in warnings:
            log.warning("%s: %s", spec.model, w)
        schema = arrow_schema(types)
        base_domain: list[Any] = list(spec.domain)

        watermark = None
        if spec.mode == "snapshot":
            mode = "snapshot"
        else:
            watermark = None if self.full_refresh else self.ops.get_watermark(self.source_key, spec.model)
            mode = "full" if watermark is None else "incremental"
        domain = base_domain + ([("write_date", ">", watermark.strftime(ODOO_DT_FORMAT))] if watermark else [])

        writer = BronzeWriter(self.bronze_dir, spec.folder, self.run_id, schema)
        max_wd: dt.datetime | None = None
        odoo_count: int | None = None
        try:
            last_id = 0
            while True:
                batch = self.source.search_read(spec.model, domain + [("id", ">", last_id)], list(types),
                                                limit=spec.batch_size, order="id")  # fmt: skip
                if not batch:
                    break
                writer.write(records_to_table(batch, types, schema, self.run_id, self.started_at))
                last_id = batch[-1]["id"]
                batch_max = max((r["write_date"] for r in batch if r.get("write_date")), default=None)
                if batch_max:
                    wd = parse_odoo_datetime(batch_max)
                    max_wd = wd if max_wd is None or wd > max_wd else max_wd
                if writer.rows % (spec.batch_size * 10) < spec.batch_size:
                    log.info("  %s: %s rows...", spec.model, f"{writer.rows:,}")
                if len(batch) < spec.batch_size:
                    break
            if mode == "snapshot":
                odoo_count = writer.rows
            else:
                ids = self._all_ids(spec, base_domain)
                write_ids(self.bronze_dir, spec.folder, self.run_id, ids)
                odoo_count = len(ids)
            writer.commit(keep_empty=mode in ("full", "snapshot"))
        except BaseException:
            writer.abort()
            raise

        result = ModelResult(spec.model, mode, rows=writer.rows, odoo_count=odoo_count,
                             message="; ".join(warnings) or None, since=watermark, max_write_date=max_wd)  # fmt: skip

        if mode != "snapshot":
            new_wm = self._next_watermark(watermark, max_wd)
            if new_wm is not None:
                self.ops.set_watermark(self.source_key, spec.model, new_wm, self.run_id)
        if mode == "full" and odoo_count != writer.rows:
            note = f"row count {writer.rows:,} != Odoo count {odoo_count:,} (records changed during the run?)"
            log.warning("%s: %s", spec.model, note)
            result.message = "; ".join(filter(None, [result.message, note]))
        log.info("%s: %s, %s rows (Odoo has %s)", spec.model, mode, f"{writer.rows:,}",
                 f"{odoo_count:,}" if odoo_count is not None else "?")  # fmt: skip
        return result

    def _next_watermark(self, previous: dt.datetime | None, max_seen: dt.datetime | None) -> dt.datetime | None:
        """min(max write_date seen, run start - lookback), never moving backwards."""
        if max_seen is None:
            return previous
        safe_limit = self.started_at - dt.timedelta(minutes=self.config.lookback_minutes)
        candidate = min(max_seen, safe_limit)
        return max(candidate, previous) if previous else candidate

    def _all_ids(self, spec: ModelSpec, base_domain: list[Any]) -> list[int]:
        ids: list[int] = []
        last_id = 0
        while True:
            page = self.source.search_ids(spec.model, base_domain + [("id", ">", last_id)], limit=IDS_PAGE)
            ids.extend(page)
            if len(page) < IDS_PAGE:
                return ids
            last_id = page[-1]
