"""Fixtures for the data-quality tests: they run against a built warehouse file.

The file is KYD_DQ_DB if set (the pipeline's dq stage points it at the fresh
build), else data/warehouse/kyd_build.duckdb, else the live kyd.duckdb.
Tests are skipped when no warehouse has been built yet.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import duckdb
import pytest

from common.settings import load_transform_settings
from transform.build import warehouse_paths


def _db_path() -> Path | None:
    if os.environ.get("KYD_DQ_DB"):
        return Path(os.environ["KYD_DQ_DB"])
    paths = warehouse_paths(load_transform_settings().data_dir)
    for p in (paths["build"], paths["live"]):
        if p.exists():
            return p
    return None


@pytest.fixture(scope="session")
def con():
    path = _db_path()
    if path is None or not path.exists():
        pytest.skip("No warehouse built yet: run `run_pipeline.py --stage transform`.")
    c = duckdb.connect(str(path), read_only=True)
    yield c
    c.close()


@pytest.fixture(scope="session")
def scalar(con):
    """Run a query that returns one value."""

    def run(sql: str, params: list[Any] | None = None) -> Any:
        return con.execute(sql, params or []).fetchall()[0][0]

    return run


@pytest.fixture(scope="session")
def rows(con):
    """Run a query and return a list of tuples."""

    def run(sql: str, params: list[Any] | None = None) -> list[tuple]:
        return con.execute(sql, params or []).fetchall()

    return run
