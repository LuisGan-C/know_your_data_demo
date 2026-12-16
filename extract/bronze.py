"""Write bronze Parquet files.

Layout (one folder per model and run; silver reads them all and keeps the latest
version of each id):

    data/bronze/<model>/run=<run_id>/part-00000.parquet   extracted rows
    data/bronze/_ids/<model>/run=<run_id>/ids.parquet      every id that exists in Odoo at
                                                           that run (to detect deletions)

A run is written to `run=<run_id>.tmp/` and renamed only when complete, so a
crashed run never leaves a half-written folder that silver would read.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

PARQUET_OPTIONS = {"compression": "zstd"}


class BronzeWriter:
    """Streams Arrow batches of one model and run into a Parquet file."""

    def __init__(self, bronze_dir: Path, folder: str, run_id: str, schema: pa.Schema) -> None:
        self.final_dir = bronze_dir / folder / f"run={run_id}"
        self.tmp_dir = self.final_dir.with_name(self.final_dir.name + ".tmp")
        self.schema = schema
        self.rows = 0
        self._writer: pq.ParquetWriter | None = None

    def write(self, table: pa.Table) -> None:
        if self._writer is None:
            if self.tmp_dir.exists():
                shutil.rmtree(self.tmp_dir)
            self.tmp_dir.mkdir(parents=True)
            self._writer = pq.ParquetWriter(self.tmp_dir / "part-00000.parquet", self.schema, **PARQUET_OPTIONS)
        self._writer.write_table(table)
        self.rows += table.num_rows

    def commit(self, *, keep_empty: bool) -> Path | None:
        """Close and publish the run folder. With no rows, write an empty file only if keep_empty."""
        if self._writer is None and keep_empty:
            self.write(self.schema.empty_table())
        if self._writer is None:
            return None
        self._writer.close()
        if self.final_dir.exists():
            shutil.rmtree(self.final_dir)
        self.tmp_dir.rename(self.final_dir)
        return self.final_dir

    def abort(self) -> None:
        if self._writer is not None:
            self._writer.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)


def write_ids(bronze_dir: Path, folder: str, run_id: str, ids: list[int]) -> Path:
    """Write the full id list of a model (deletion detection) atomically."""
    final_dir = bronze_dir / "_ids" / folder / f"run={run_id}"
    tmp_dir = final_dir.with_name(final_dir.name + ".tmp")
    shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True)
    pq.write_table(pa.table({"id": pa.array(ids, pa.int64())}), tmp_dir / "ids.parquet", **PARQUET_OPTIONS)
    if final_dir.exists():
        shutil.rmtree(final_dir)
    tmp_dir.rename(final_dir)
    return final_dir


def check_source_marker(bronze_dir: Path, source_key: str) -> None:
    """Refuse to mix two Odoo instances in one bronze folder.

    The first run records which instance (URL + database) the folder belongs to.
    A client deployment uses its own KYD_DATA_DIR.
    """
    marker = bronze_dir / "_source.json"
    if marker.exists():
        recorded = json.loads(marker.read_text(encoding="utf-8")).get("source_key")
        if recorded != source_key:
            raise RuntimeError(
                f"{bronze_dir} holds data from '{recorded}', not '{source_key}'. "
                "Set KYD_DATA_DIR to a separate folder for each Odoo instance."
            )
        return
    bronze_dir.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"source_key": source_key}, indent=2), encoding="utf-8")
