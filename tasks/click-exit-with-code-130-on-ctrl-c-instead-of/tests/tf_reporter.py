"""Pytest plugin that records one outcome per test node id.

Loaded with ``-p tf_reporter`` (the directory holding this file must be on
PYTHONPATH). Writes ``{"tests": {nodeid: outcome}, "collect_errors": [...]}``
to the path in the ``TF_REPORT`` environment variable.

Outcomes: passed | failed | skipped | xfailed | xpassed.
A failure in setup or teardown marks the test failed, so a test only counts
as passed when every phase succeeded.
"""

from __future__ import annotations

import json
import os

_results: dict[str, str] = {}
_collect_errors: list[str] = []


def pytest_runtest_logreport(report):  # noqa: ANN001 - pytest hook
    nodeid = report.nodeid
    current = _results.get(nodeid)
    if report.failed:
        _results[nodeid] = "failed"
        return
    if current == "failed":
        return
    if report.when == "setup" and report.skipped:
        _results[nodeid] = "skipped"
    elif report.when == "call":
        if hasattr(report, "wasxfail"):
            _results[nodeid] = "xfailed" if report.skipped else "xpassed"
        elif report.skipped:
            _results[nodeid] = "skipped"
        elif report.passed:
            _results[nodeid] = "passed"


def pytest_collectreport(report):  # noqa: ANN001 - pytest hook
    if report.failed:
        _collect_errors.append(report.nodeid or "<session>")


def pytest_sessionfinish(session, exitstatus):  # noqa: ANN001 - pytest hook
    path = os.environ.get("TF_REPORT")
    if not path:
        return
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "tests": _results,
                "collect_errors": _collect_errors,
                "exitstatus": int(exitstatus),
            },
            fh,
            indent=1,
            sort_keys=True,
        )
