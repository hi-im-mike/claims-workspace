"""Florida first-payment replay through the whole pipeline (cases/fl_replay.yaml)."""
from __future__ import annotations

from pathlib import Path

import pytest

from evals.harness import replay

CASES = replay.load_cases(Path(__file__).parent / "cases" / "fl_replay.yaml")


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_fl_replay(case: replay.Case, stack, capabilities, record_property):
    capabilities.ensure(*case.requires)
    outcome = replay.run(stack, case, capabilities.has)
    if outcome.skipped_checks:
        record_property("skipped_checks", outcome.skipped_checks)
    assert not outcome.failures, "\n".join(outcome.failures)
