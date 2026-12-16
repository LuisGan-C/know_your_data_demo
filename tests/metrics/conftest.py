"""Fixtures for the semantic-layer tests.

`fixture_con`: the tiny hand-checked gold schema from tests/fixture_gold.py, in memory
(data as of 2026-03-15). It needs no warehouse, so these tests run anywhere (CI).

`warehouse_con`: the real warehouse (KYD_DQ_DB if set, else the live kyd.duckdb, else
the build), read-only; tests using it are skipped when none exists.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import duckdb
import pytest

from common.settings import load_transform_settings
from tests.fixture_gold import create_fixture_gold
from transform.build import warehouse_paths


@pytest.fixture(scope="session")
def make_fixture_gold() -> Callable[[duckdb.DuckDBPyConnection], None]:
    return create_fixture_gold


@pytest.fixture(scope="module")
def fixture_con():
    con = duckdb.connect(":memory:")
    create_fixture_gold(con)
    yield con
    con.close()


def _warehouse_path() -> Path | None:
    if os.environ.get("KYD_DQ_DB"):
        return Path(os.environ["KYD_DQ_DB"])
    paths = warehouse_paths(load_transform_settings().data_dir)
    return next((p for p in (paths["live"], paths["build"]) if p.exists()), None)


@pytest.fixture(scope="session")
def warehouse_con():
    path = _warehouse_path()
    if path is None or not path.exists():
        pytest.skip("No warehouse built yet: run `run_pipeline.py --stage all`.")
    con = duckdb.connect(str(path), read_only=True)
    yield con
    con.close()
