"""Run the data-quality tests (tests/dq) against the fresh build and record the results.

pytest runs in a separate process with KYD_DQ_DB pointing at kyd_build.duckdb, and
writes a JUnit XML report that is parsed into ops.duckdb (table dq_results).
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from common.settings import PROJECT_ROOT

log = logging.getLogger(__name__)


def run_dq(db_path: Path, report_path: Path) -> list[tuple[str, str, str | None]]:
    """Return [(test, outcome, message)] for every DQ test run against `db_path`."""
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.unlink(missing_ok=True)
    env = {**os.environ, "KYD_DQ_DB": str(db_path)}
    cmd = [sys.executable, "-m", "pytest", "tests/dq", "-q", "-p", "no:cacheprovider", f"--junitxml={report_path}"]
    proc = subprocess.run(cmd, cwd=PROJECT_ROOT, env=env, capture_output=True, text=True)
    if not report_path.exists():
        raise RuntimeError(f"pytest did not produce a report (exit {proc.returncode}):\n{proc.stdout[-2000:]}{proc.stderr[-2000:]}")
    results = []
    for case in ET.parse(report_path).getroot().iter("testcase"):
        name = f"{Path(case.get('file') or case.get('classname', '').replace('.', '/')).name}::{case.get('name')}"
        failure = case.find("failure") if case.find("failure") is not None else case.find("error")
        skipped = case.find("skipped")
        if failure is not None:
            results.append((name, "failed", (failure.get("message") or "")[:1000]))
        elif skipped is not None:
            results.append((name, "skipped", (skipped.get("message") or "")[:300]))
        else:
            results.append((name, "passed", None))
    return results
