"""Client for the running compose stack: demo controls, state reads and a precise "pipeline settled" wait.

Every read of workflow state goes through `claim_state`. With the authorized claim API and dev identity
present it reads `GET /api/claims/{id}` as a dev persona (compliance by default: it can read every client
and its reads are audited). Without them it falls back to the demo-only admin workflow-state route.
"""
from __future__ import annotations

import importlib
import inspect
import os
import pkgutil
import time
from functools import cached_property
from typing import Any

import httpx

from claims_core.db import engine, fetch_all, fetch_one

API = os.environ.get("API_BASE_URL", "http://api:8000")
RULES = os.environ.get("RULES_BASE_URL", "http://rules:8002")
LEGACY = os.environ.get("LEGACY_BASE_URL", "http://legacy-sim:8001")
SETTLE_TIMEOUT = float(os.environ.get("EVALS_SETTLE_TIMEOUT", "180"))
QUIET_SECONDS = float(os.environ.get("EVALS_QUIET_SECONDS", "2.5"))
READER = os.environ.get("EVALS_READER_PERSONA", "qharper")
SESSION_REFRESH_SECONDS = 600
ABSENT_QUEUE_GRACE_SECONDS = float(os.environ.get("EVALS_ABSENT_QUEUE_GRACE", "20"))


class StackError(AssertionError):
    pass


def consumer_bindings() -> dict[str, list[str]]:
    """Every IdempotentConsumer in the `workers` package and the event types it consumes.

    Discovered, not listed, so a consumer added by another milestone (write-back, intake) is waited on
    without changing the harness.
    """
    import workers
    from claims_core.bus import IdempotentConsumer

    found: dict[str, list[str]] = {}
    for info in pkgutil.iter_modules(workers.__path__):
        if info.name.startswith("_"):
            continue
        try:
            module = importlib.import_module(f"workers.{info.name}")
        except Exception:
            continue
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if issubclass(cls, IdempotentConsumer) and cls is not IdempotentConsumer and getattr(cls, "name", None):
                found[cls.name] = list(cls.event_types)
    return found


class Stack:
    def __init__(self, api: str = API, rules: str = RULES, legacy: str = LEGACY):
        self.api = httpx.Client(base_url=api, timeout=30)
        self.rules = httpx.Client(base_url=rules, timeout=30)
        self.legacy = httpx.Client(base_url=legacy, timeout=30)
        self._sessions: dict[str, tuple[float, str]] = {}

    # ---- reachability -------------------------------------------------------------------------
    def wait_ready(self, timeout: float = 120) -> dict[str, Any]:
        deadline, last = time.monotonic() + timeout, None
        while time.monotonic() < deadline:
            try:
                system = self.api.get("/api/system").json()
                if system.get("legacy") and system.get("rules"):
                    return system
                last = system
            except (httpx.HTTPError, ValueError) as exc:
                last = repr(exc)
            time.sleep(2)
        raise StackError(f"stack not ready after {timeout}s: {last}")

    @cached_property
    def system(self) -> dict[str, Any]:
        return self.api.get("/api/system").json()

    @property
    def ai_mode(self) -> str:
        return self.system["ai_mode"]

    @cached_property
    def api_paths(self) -> set[str]:
        return set(self.api.get("/openapi.json").json().get("paths", {}))

    def has_path(self, *needles: str) -> bool:
        return any(all(n in p for n in needles) for p in self.api_paths)

    @property
    def has_review_api(self) -> bool:
        return "/api/claims/{claim_id}" in self.api_paths and self.has_path("/approve") and self.has_path("confirm")

    @property
    def has_identity(self) -> bool:
        return "/api/auth/dev/login" in self.api_paths

    # ---- dev-persona sessions -------------------------------------------------------------------
    def headers(self, subject: str = READER) -> dict[str, str]:
        # time.monotonic() counts from boot, so a fresh CI runner can sit below the refresh window: a missing
        # session must always log in rather than rely on the elapsed-time check.
        issued, token = self._sessions.get(subject, (0.0, ""))
        if not token or time.monotonic() - issued > SESSION_REFRESH_SECONDS:
            token = self._post("/api/auth/dev/login", {"subject": subject})["token"]
            self._sessions[subject] = (time.monotonic(), token)
        return {"Authorization": f"Bearer {token}"}

    def as_persona(self, method: str, path: str, subject: str = READER, **kwargs: Any) -> httpx.Response:
        response = self.api.request(method, path, headers=self.headers(subject), **kwargs)
        if response.status_code == 401:
            self._sessions.pop(subject, None)
            response = self.api.request(method, path, headers=self.headers(subject), **kwargs)
        return response

    @cached_property
    def personas(self) -> list[dict[str, Any]]:
        return self.api.get("/api/auth/providers").json().get("personas", [])

    def owner_persona(self, claim_id: str) -> str:
        """The dev persona of the adjuster who currently owns the claim (the only one who may approve)."""
        adjuster = self.claim_state(claim_id)["claim"]["adjuster"]
        for persona in self.personas:
            if persona["name"] == adjuster and persona["role"] == "adjuster":
                return persona["subject"]
        raise StackError(f"no dev persona for {claim_id}'s adjuster {adjuster!r}")

    # ---- demo controls ------------------------------------------------------------------------
    def _post(self, path: str, json: Any = None) -> dict[str, Any]:
        response = self.api.post(path, json=json)
        if response.status_code >= 400:
            raise StackError(f"POST {path} -> {response.status_code}: {response.text}")
        return response.json()

    def reset(self) -> None:
        """Back to the June 9 seed, then wait for the re-emitted seed changes to finish processing."""
        self.legacy.delete("/admin/faults")
        try:
            self.settle(timeout=30)
        except StackError:
            pass  # a stuck pipeline from the previous case is exactly what reset clears
        self._post("/api/admin/reset")
        self.wait_for_event("legacy.claim.created")
        self.settle()

    def scenario(self, name: str) -> dict[str, Any]:
        document = self._post(f"/api/admin/scenario/{name}")["document"]
        self.wait_for_event("legacy.document.added", document_id=document["FILE_ID"])
        self.settle()
        return document

    def clock(self, as_of: str) -> None:
        self._post("/api/admin/clock", {"as_of": as_of})

    def fault(self, mode: str, count: int = 1) -> None:
        self._post("/api/admin/faults", {"mode": mode, "count": count})

    def run_token(self, claim_id: str, tools: list[str]) -> str:
        return self._post("/api/admin/run-token", {"claim_id": claim_id, "tools": tools})["token"]

    def call_tool(self, token: str, name: str, args: dict[str, Any] | None = None) -> httpx.Response:
        return self.api.post(f"/api/tools/{name}", json=args or {}, headers={"Authorization": f"Bearer {token}"})

    # ---- state --------------------------------------------------------------------------------
    def claim_state(self, claim_id: str) -> dict[str, Any]:
        if self.has_review_api and self.has_identity:
            response = self.as_persona("GET", f"/api/claims/{claim_id}")
        else:
            response = self.api.get(f"/api/admin/claims/{claim_id}/workflow-state")
        if response.status_code != 200:
            raise StackError(f"workflow state for {claim_id}: {response.status_code} {response.text}")
        return response.json()

    def query(self, sql: str, **params: Any) -> list[dict[str, Any]]:
        with engine().connect() as conn:
            return fetch_all(conn, sql, **params)

    def query_one(self, sql: str, **params: Any) -> dict[str, Any] | None:
        with engine().connect() as conn:
            return fetch_one(conn, sql, **params)

    def events(self, claim_id: str | None = None, event_type: str | None = None) -> list[dict[str, Any]]:
        return self.query("""select id, event_id, event_type, correlation_id, envelope, published_at from outbox
                             where (cast(:s as text) is null or subject_ref = :s)
                               and (cast(:t as text) is null or event_type = :t) order by id""",
                          s=f"claim/{claim_id}" if claim_id else None, t=event_type)

    def page_texts(self, document_id: str) -> dict[int, str]:
        rows = self.query("""select page, string_agg(content, E'\n' order by chunk_index) as text
                             from document_chunks where document_id = :d group by page""", d=document_id)
        return {r["page"]: r["text"] for r in rows}

    # ---- waiting ------------------------------------------------------------------------------
    def wait_for_event(self, event_type: str, timeout: float = 60, **payload: Any) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for row in self.events(event_type=event_type):
                if all(row["envelope"]["payload"].get(k) == v for k, v in payload.items()):
                    return row
            time.sleep(0.5)
        raise StackError(f"no {event_type} {payload} within {timeout}s")

    @cached_property
    def consumers(self) -> dict[str, list[str]]:
        """Discovered consumers that a running worker is attached to.

        A consumer whose worker isn't running (code present, container not started) would never drain its
        events, so it is left out rather than hanging settle(); the writeback probe relies on the same view.
        """
        return self.attached(consumer_bindings())

    def attached(self, bindings: dict[str, list[str]], timeout: float = 60) -> dict[str, list[str]]:
        import pika

        from claims_core.bus import connect

        start = time.monotonic()
        deadline, grace, found = start + timeout, start + ABSENT_QUEUE_GRACE_SECONDS, {}
        connection = connect(retries=10)
        try:
            channel = connection.channel()
            while True:
                absent = set()
                for name in set(bindings) - set(found):
                    try:
                        if channel.queue_declare(name, passive=True).method.consumer_count:
                            found[name] = bindings[name]
                    except pika.exceptions.ChannelClosedByBroker:
                        absent.add(name)
                        channel = connection.channel()
                now = time.monotonic()
                # A worker still retrying its broker connection has no queue yet, so a missing queue only
                # means "never started" once the grace period is over.
                if len(found) == len(bindings) or (len(found) + len(absent) == len(bindings) and now > grace) \
                        or now > deadline:
                    return found
                time.sleep(1)
        finally:
            connection.close()

    def backlog(self) -> dict[str, int]:
        """Unpublished outbox rows, events a bound consumer has not recorded in its inbox, and DLQ depth."""
        counts = {"unpublished": self.query_one("select count(*) as n from outbox where published_at is null")["n"]}
        for consumer, types in self.consumers.items():
            counts[consumer] = self.query_one(
                """select count(*) as n from outbox o where o.event_type = any(:types)
                   and not exists (select 1 from inbox i where i.consumer = :c and i.event_id = o.event_id)""",
                types=types, c=consumer)["n"]
        counts["indexing"] = self.query_one("select count(*) as n from documents where status = 'indexing'")["n"]
        return counts

    def dead_letters(self) -> dict[str, int]:
        import pika

        from claims_core.bus import connect

        depths: dict[str, int] = {}
        connection = connect(retries=3)
        try:
            channel = connection.channel()
            for consumer in self.consumers:
                try:
                    depths[consumer] = channel.queue_declare(f"{consumer}.dlq", passive=True).method.message_count
                except pika.exceptions.ChannelClosedByBroker:
                    channel = connection.channel()
        finally:
            connection.close()
        return depths

    def settle(self, timeout: float = SETTLE_TIMEOUT, quiet: float = QUIET_SECONDS) -> None:
        """Wait until every outbox event is published and consumed and nothing new appeared for `quiet` s."""
        deadline = time.monotonic() + timeout
        stable_since, last_marker = None, None
        while time.monotonic() < deadline:
            backlog = self.backlog()
            marker = self.query_one("select coalesce(max(id), 0) as id from outbox")["id"]
            if not any(backlog.values()) and marker == last_marker:
                stable_since = stable_since or time.monotonic()
                if time.monotonic() - stable_since >= quiet:
                    return
            else:
                stable_since = None
            last_marker = marker
            time.sleep(0.5)
        raise StackError(f"pipeline did not settle in {timeout}s: backlog={self.backlog()} dlq={self.dead_letters()}")
