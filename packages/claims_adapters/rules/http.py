"""RulesPort over HTTP. Swap the engine behind RULES_BASE_URL; nothing else changes."""
from __future__ import annotations

from datetime import date
from typing import Any

import httpx

from claims_core.ports import RulesPort

from ..resilience import retry_read


class RulesUnavailable(RuntimeError):
    pass


class HttpRules(RulesPort):
    def __init__(self, base_url: str, timeout: float = 5.0):
        self.client = httpx.Client(base_url=base_url, timeout=timeout)

    def evaluate(self, *, product_line: str, jurisdiction: dict[str, str | None], workflow: str,
                 facts: dict[str, Any], as_of: date) -> dict[str, Any]:
        body = {"product_line": product_line, "jurisdiction": jurisdiction, "workflow": workflow,
                "facts": facts, "as_of": as_of.isoformat()}

        def call() -> dict[str, Any]:
            response = self.client.post("/evaluate", json=body)
            if response.status_code >= 500:
                raise RulesUnavailable(f"rules engine HTTP {response.status_code}")
            response.raise_for_status()
            return response.json()

        try:
            return retry_read(call, retry_on=(httpx.TransportError, RulesUnavailable))
        except httpx.TransportError as exc:
            raise RulesUnavailable(type(exc).__name__) from exc

    def replay(self, fixtures: list[dict[str, Any]]) -> dict[str, Any]:
        response = self.client.post("/replay", json=fixtures)
        response.raise_for_status()
        return response.json()

    def packs(self) -> list[dict[str, Any]]:
        response = self.client.get("/packs")
        response.raise_for_status()
        return response.json()
