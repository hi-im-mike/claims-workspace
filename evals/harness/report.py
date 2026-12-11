"""Release report: one JSON file per run with every case, its outcome and the stack it ran against."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest


class Report:
    def __init__(self, path: Path):
        self.path = path
        self.started = time.time()
        self.cases: list[dict[str, Any]] = []
        self.stack: dict[str, Any] = {}

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item: pytest.Item, call: pytest.CallInfo):
        outcome = yield
        report = outcome.get_result()
        if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
            entry = {"id": item.nodeid, "suite": item.module.__name__.rsplit(".", 1)[-1].removeprefix("test_"),
                     "outcome": report.outcome, "duration_s": round(report.duration, 2)}
            if hasattr(report, "wasxfail"):
                entry["outcome"] = "xfailed" if report.skipped else "xpassed"
                entry["reason"] = report.wasxfail
            elif report.outcome == "skipped" and isinstance(report.longrepr, tuple):
                entry["reason"] = report.longrepr[2].removeprefix("Skipped: ")
            elif report.outcome == "failed":
                entry["detail"] = str(report.longrepr)[-2000:]
            entry.update({k: v for k, v in item.user_properties})
            self.cases.append(entry)

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        totals: dict[str, int] = {}
        for case in self.cases:
            totals[case["outcome"]] = totals.get(case["outcome"], 0) + 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.started)),
            "duration_s": round(time.time() - self.started, 1),
            "exit_status": int(exitstatus), "totals": totals, "stack": self.stack, "cases": self.cases,
        }, indent=2, default=str))

    def pytest_terminal_summary(self, terminalreporter) -> None:
        terminalreporter.write_sep("-", f"evals report: {self.path}")
        if self.stack:
            terminalreporter.write_line(f"ai_mode={self.stack.get('ai_mode')} capabilities={self.stack.get('capabilities')}")


def install(config: pytest.Config) -> Report:
    report = Report(Path(os.environ.get("EVALS_REPORT", "evals-report.json")))
    config.pluginmanager.register(report, "evals-report")
    return report
