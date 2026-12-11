"""What the running stack can do, probed once per session.

Suites and replay cases declare what they need (`@requires("card_view")`, or `requires:` in a case
file). A missing capability skips with a reason instead of failing, so suites for milestones that have
not merged yet can live in the tree. `EVALS_REQUIRE=a,b` turns those skips into failures, which is how
CI pins a capability once its milestone has merged.

To plug in a new milestone, add a probe here and mark its suite with `requires(...)`.
"""
from __future__ import annotations

import os
import shutil
from typing import Callable

import httpx
import pytest

from .stack import Stack

Probe = Callable[[Stack], bool]
PROBES: dict[str, Probe] = {}


def probe(name: str) -> Callable[[Probe], Probe]:
    def register(fn: Probe) -> Probe:
        PROBES[name] = fn
        return fn
    return register


def _paths(stack: Stack, *needles: str) -> bool:
    return stack.has_path(*needles)


@probe("demo_admin")
def _demo_admin(stack: Stack) -> bool:
    return _paths(stack, "/api/admin/scenario/")


@probe("offline_ai")
def _offline(stack: Stack) -> bool:
    return stack.ai_mode == "offline"


@probe("review_api")
def _review_api(stack: Stack) -> bool:
    """Review-writeback milestone: approve and confirm-fact endpoints on the claim/review API."""
    return stack.has_review_api


@probe("writeback")
def _writeback(stack: Stack) -> bool:
    return "worker-writeback" in stack.consumers


@probe("identity")
def _identity(stack: Stack) -> bool:
    """Identity milestone with the dev provider: persona sessions from /api/auth/dev/login."""
    return stack.has_identity


@probe("card_view")
def _card_view(stack: Stack) -> bool:
    """UI milestone: card view model at /api/cards/{run_id} (and its stream)."""
    return _paths(stack, "/api/cards/")


@probe("web_ui")
def _web_ui(stack: Stack) -> bool:
    """Playwright + axe suites: a reachable web origin and a browser in this container."""
    url = os.environ.get("WEB_BASE_URL")
    if not url or shutil.which("chromium") is None and not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return False
    try:
        return httpx.get(url, timeout=3).status_code < 500
    except httpx.HTTPError:
        return False


def card(product_line: str, workflow: str | None = None) -> bool:
    from claims_core import cards

    try:
        cards.get_workflow(product_line, workflow)
        return True
    except KeyError:
        return False


class Capabilities:
    def __init__(self, stack: Stack):
        self.stack = stack
        self.cache: dict[str, bool] = {}
        self.required = {c.strip() for c in os.environ.get("EVALS_REQUIRE", "").split(",") if c.strip()}

    def has(self, name: str) -> bool:
        if name not in self.cache:
            if name.startswith("card:"):
                product_line, _, workflow = name.removeprefix("card:").partition(".")
                self.cache[name] = card(product_line, workflow or None)
            elif name in PROBES:
                self.cache[name] = PROBES[name](self.stack)
            else:
                raise KeyError(f"unknown capability {name!r}; known: {sorted(PROBES)} or card:<product_line>[.<workflow>]")
        return self.cache[name]

    def ensure(self, *names: str) -> None:
        missing = [n for n in names if not self.has(n)]
        if not missing:
            return
        hard = [n for n in missing if n in self.required]
        if hard:
            pytest.fail(f"required capability missing from the stack: {hard}", pytrace=False)
        pytest.skip(f"stack lacks capability: {', '.join(missing)}")

    def summary(self) -> dict[str, bool]:
        return {name: self.has(name) for name in sorted(PROBES)}


def requires(*names: str) -> pytest.MarkDecorator:
    return pytest.mark.requires(*names)
