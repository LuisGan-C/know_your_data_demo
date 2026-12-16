"""Fixtures for the dashboard tests (Streamlit AppTest, in-process, no browser).

`fixture_gold`: the hand-checked fixture from tests/fixture_gold.py written to a DuckDB
file under temp_files/pytest/ (the app reads a file, through KYD_DUCKDB_PATH).
`published_gold`: data/publish/kyd_gold.duckdb; tests using it are skipped when absent.
`render(page, lang, gold)`: run the app on a gold file and open one page.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from common.settings import PROJECT_ROOT
from dashboards.core.data import DEFAULT_GOLD
from dashboards.core.nav import PAGES
from tests.fixture_gold import write_fixture_gold

APP = PROJECT_ROOT / "dashboards" / "app.py"
FIXTURE_FILE = PROJECT_ROOT / "temp_files" / "pytest" / "kyd_fixture_gold.duckdb"


@pytest.fixture(scope="session")
def fixture_gold() -> Path:
    return write_fixture_gold(FIXTURE_FILE)


@pytest.fixture(scope="session")
def published_gold() -> Path:
    if not DEFAULT_GOLD.exists():
        pytest.skip("No published gold file: run `run_pipeline.py --stage publish`.")
    return DEFAULT_GOLD


@pytest.fixture
def render(monkeypatch) -> Callable[..., AppTest]:
    def _render(slug: str, lang: str, gold: Path, timeout: int = 60) -> AppTest:
        monkeypatch.setenv("KYD_DUCKDB_PATH", str(gold))
        at = AppTest.from_file(str(APP), default_timeout=timeout)
        at.session_state["lang"] = lang
        at.run()
        if slug != "hallazgos":  # the default page
            at.switch_page(PAGES[slug][0]).run()
        return at

    return _render
