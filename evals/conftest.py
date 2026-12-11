"""Release evals. Run against the compose stack: `make evals` (docker compose --profile test run --rm evals).

An unreachable stack is an error, never a skip: a release gate that silently skips is not a gate.
Only a missing *capability* (a milestone not merged yet) skips, and EVALS_REQUIRE can forbid that.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from evals.harness import report as report_module
from evals.harness.capabilities import Capabilities
from evals.harness.stack import Stack

ROOT = Path(__file__).resolve().parent
os.environ.setdefault("PRODUCT_LINES_DIR", str(ROOT.parent / "product-lines"))

_report: report_module.Report | None = None


def pytest_configure(config: pytest.Config) -> None:
    global _report
    config.addinivalue_line("markers", "requires(*capabilities): skip unless the stack has these capabilities")
    _report = report_module.install(config)


@pytest.fixture(scope="session")
def stack() -> Stack:
    s = Stack()
    s.wait_ready()
    return s


@pytest.fixture(scope="session")
def capabilities(stack: Stack) -> Capabilities:
    caps = Capabilities(stack)
    if _report is not None:
        _report.stack = {"ai_mode": stack.ai_mode, "system": stack.system, "capabilities": caps.summary(),
                         "consumers": sorted(stack.consumers)}
    return caps


@pytest.fixture(autouse=True)
def _requires(request: pytest.FixtureRequest) -> None:
    names = [n for m in request.node.iter_markers("requires") for n in m.args]
    if names:
        request.getfixturevalue("capabilities").ensure(*names)
