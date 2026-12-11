import time
import uuid

import httpx
import jwt
import pytest
import respx

from claims_adapters import factory
from claims_adapters.legacy.fake import FakeLegacy
from claims_core import run_tokens, tools
from claims_core.authz import Forbidden
from claims_core.config import Settings, get_settings
from claims_core.db import execute, tx


def token(claim_id="FL-10428", client_id="client-sunbelt", allowed=("get_claim", "search_claim_evidence")):
    return run_tokens.verify(run_tokens.mint(claim_id=claim_id, client_id=client_id, run_id="r1", step_id="s1",
                                             allowed_tools=list(allowed)))


def test_run_token_round_trip_binds_claim():
    t = token()
    assert t.claim_id == "FL-10428" and t.allowed_tools == ["get_claim", "search_claim_evidence"]


def test_tampered_or_expired_tokens_fail():
    raw = run_tokens.mint(claim_id="FL-10428", client_id="client-sunbelt", run_id="r", step_id="s", allowed_tools=[])
    forged = jwt.encode({**jwt.decode(raw, options={"verify_signature": False}), "claim_id": "GA-10441"}, "wrong", algorithm="HS256")
    with pytest.raises(run_tokens.InvalidRunToken):
        run_tokens.verify(forged)
    expired = run_tokens.mint(claim_id="FL-10428", client_id="client-sunbelt", run_id="r", step_id="s", allowed_tools=[], ttl=-5)
    with pytest.raises(run_tokens.InvalidRunToken):
        run_tokens.verify(expired)


def test_tool_outside_allowlist_is_refused():
    with pytest.raises(Forbidden, match="not allowed"):
        tools.call("get_obligations", token())


def test_unknown_tool_is_refused():
    with pytest.raises(Forbidden, match="unknown tool"):
        tools.call("append_claim_note", token(allowed=("append_claim_note",)))


@pytest.fixture()
def fake_legacy(monkeypatch):
    fake = FakeLegacy.with_demo_claims()
    monkeypatch.setattr(factory, "legacy", lambda: fake)
    return fake


def test_search_is_bound_to_token_claim_even_if_args_say_otherwise(db, fake_legacy):
    doc_own, doc_other = f"T-{uuid.uuid4().hex[:6]}", f"T-{uuid.uuid4().hex[:6]}"
    emb = factory.embeddings()
    with tx() as conn:
        for doc, claim, client, text in ((doc_own, "FL-10428", "client-sunbelt", "off work since June 1"),
                                         (doc_other, "GA-10441", "client-harbor", "off work since June 5 shoulder")):
            execute(conn, """insert into documents (document_id, claim_id, client_id, doc_type, filename, claim_version, status)
                             values (:d, :c, :cl, 'clinic_note', 'x.pdf', 1, 'indexed')""", d=doc, c=claim, cl=client)
            execute(conn, """insert into document_chunks (document_id, claim_id, client_id, page, chunk_index, content, embedding)
                             values (:d, :c, :cl, 1, 0, :t, cast(:e as vector))""",
                    d=doc, c=claim, cl=client, t=text, e="[" + ",".join(map(str, emb.embed([text])[0])) + "]")
    try:
        hits = tools.call("search_claim_evidence", token(), {"query": "off work", "claim_id": "GA-10441"})
        docs = {h["document_id"] for h in hits}
        assert doc_own in docs and doc_other not in docs
    finally:
        with tx() as conn:
            execute(conn, "delete from document_chunks where document_id = any(:d)", d=[doc_own, doc_other])
            execute(conn, "delete from documents where document_id = any(:d)", d=[doc_own, doc_other])


def test_token_for_wrong_client_cannot_read_claim(db, fake_legacy):
    with pytest.raises(Forbidden):
        tools.call("get_claim", token(claim_id="GA-10441", client_id="client-sunbelt"))


@respx.mock
def test_foundry_gateway_routes_tiers_to_deployments():
    from claims_adapters.ai.foundry import FoundryChat
    from claims_core.ports import ChatMessage

    s = Settings(ai_provider="foundry", foundry_endpoint="https://foundry.example", foundry_api_key="k")
    for tier in ("small", "medium", "large"):
        route = respx.post(f"https://foundry.example/openai/deployments/tier-{tier}/chat/completions").mock(
            return_value=httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]}))
        FoundryChat(s).complete([ChatMessage(role="user", content="x")], task="t", tier=tier, json_schema={"type": "object"})
        assert route.called and route.calls[0].request.headers["api-key"] == "k"
    with pytest.raises(ValueError, match="unknown tier"):
        FoundryChat(s).complete([], task="t", tier="huge")
