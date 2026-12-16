"""Publish: copy the gold tables (only) into a standalone kyd_gold.duckdb for the hosted app.

The published file holds no silver, no ops log and nothing from Odoo beyond the gold
star schema. Tables keep their `gold.` schema, so the same metric SQL runs on the
warehouse and on the published copy. The file is written to a .tmp name and renamed
when complete, next to a manifest (data as of, row counts, sha256).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import duckdb

log = logging.getLogger(__name__)

# Not "gold.duckdb": DuckDB names a database after its file, and a database called
# "gold" makes every `gold.<table>` reference ambiguous with the gold schema.
PUBLISHED_NAME = "kyd_gold.duckdb"
MANIFEST_NAME = "kyd_gold.manifest.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def publish_gold(source: Path, out_dir: Path) -> dict:
    """Write out_dir/gold.duckdb from the gold schema of `source`. Returns the manifest."""
    if not source.exists():
        raise FileNotFoundError(f"No warehouse to publish: {source}")
    out_dir.mkdir(parents=True, exist_ok=True)
    out, tmp = out_dir / PUBLISHED_NAME, out_dir / f"{PUBLISHED_NAME}.tmp"
    for p in (tmp, Path(f"{tmp}.wal")):
        p.unlink(missing_ok=True)

    published_at = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    con = duckdb.connect(str(tmp))
    try:
        con.execute(f"ATTACH '{source.as_posix().replace(chr(39), chr(39) * 2)}' AS src (READ_ONLY)")
        tables = [r[0] for r in con.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = 'src' AND schema_name = 'gold' "
            "ORDER BY 1").fetchall()]  # fmt: skip
        if "meta_freshness" not in tables:
            raise RuntimeError(f"{source} has no gold.meta_freshness: build the warehouse first")
        con.execute("CREATE SCHEMA gold")
        for t in tables:
            if t == "meta_freshness":
                con.execute("CREATE TABLE gold.meta_freshness AS "
                            "SELECT *, CAST(? AS TIMESTAMP) AS published_at_utc FROM src.gold.meta_freshness",
                            [published_at])  # fmt: skip
            else:
                con.execute(f"CREATE TABLE gold.{t} AS SELECT * FROM src.gold.{t}")
        counts = {t: con.execute(f"SELECT count(*) FROM gold.{t}").fetchall()[0][0] for t in tables}
        data_as_of = con.execute("SELECT data_as_of FROM gold.meta_freshness").fetchall()[0][0]
        con.execute("DETACH src")
        con.execute("CHECKPOINT")
    finally:
        con.close()

    try:
        os.replace(tmp, out)
    except PermissionError as exc:
        raise RuntimeError(f"Could not replace {out}: is it open in another program (dashboard, DuckDB CLI)?") from exc

    manifest = {
        "file": PUBLISHED_NAME,
        "data_as_of": data_as_of.isoformat(),
        "published_at_utc": published_at.isoformat(),
        "source": source.name,
        "tables": counts,
        "size_bytes": out.stat().st_size,
        "sha256": _sha256(out),
    }
    manifest_tmp = out_dir / f"{MANIFEST_NAME}.tmp"
    manifest_tmp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.replace(manifest_tmp, out_dir / MANIFEST_NAME)
    log.info("Published %s (data as of %s, %d tables, %.1f MB).", out, data_as_of, len(counts), manifest["size_bytes"] / 1e6)
    return manifest
