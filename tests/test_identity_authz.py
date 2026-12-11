import time
import uuid

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from claims_adapters import factory
from claims_adapters.identity import session
from claims_adapters.identity.dev import PERSONAS, DevIdentity
from claims_adapters.identity.entra import EntraIdentity, EntraLoginError
from claims_adapters.legacy.fake import FakeLegacy
from claims_core import authz, run_tokens, tools, widget_authz
from claims_core.authz import Forbidden
from claims_core.config import Settings, get_settings
from claims_core.db import execute, fetch_one, tx

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "app-client-id"
ROLE_MAP = ('{"Claims.Adjuster": {"role": "adjuster"},'
            ' "grp-southeast": {"team": "Southeast", "client_ids": ["client-sunbelt"]},'
            ' "Claims.Supervisor": {"role": "supervisor", "client_ids": ["client-harbor"]}}')


# ---- sessions and dev personas ------------------------------------------------------------

def test_dev_persona_session_round_trip():
    idp = DevIdentity(get_settings())
    principal = idp.authenticate(idp.login("mpatel"))
    assert principal == PERSONAS["mpatel"]


def test_unknown_persona_and_forged_sessions_are_refused():
    idp = DevIdentity(get_settings())
    with pytest.raises(KeyError):
        idp.login("root")
    forged = jwt.encode({**jwt.decode(idp.login("jlee"), options={"verify_signature": False}), "role": "compliance"},
                        "guess", algorithm="HS256")
    with pytest.raises(session.InvalidSession):
        idp.authenticate(forged)
    with pytest.raises(session.InvalidSession):
        idp.authenticate("")


def test_session_from_another_identity_provider_is_refused():
    token = session.issue(PERSONAS["jlee"], secret=get_settings().dev_jwt_secret, ttl_minutes=5, idp="entra")
    with pytest.raises(session.InvalidSession, match="different identity provider"):
        DevIdentity(get_settings()).authenticate(token)


def test_expired_session_is_refused():
    token = session.issue(PERSONAS["jlee"], secret="s", ttl_minutes=-1, idp="dev")
    with pytest.raises(session.InvalidSession):
        session.decode(token, secret="s", idp="dev")


# ---- Entra OIDC -----------------------------------------------------------------------------

@pytest.fixture()
def entra():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True) | {"kid": "k1", "use": "sig"}
    s = Settings(identity_provider="entra", entra_tenant_id=TENANT, entra_client_id=CLIENT, entra_client_secret="cs",
                 entra_role_map=ROLE_MAP, session_secret="prod-secret", entra_authority_host="https://login.test",
                 entra_issuer_host="https://login.test")

    def id_token(**overrides):
        claims = {"iss": f"https://login.test/{TENANT}/v2.0", "aud": CLIENT, "tid": TENANT, "oid": "oid-jordan",
                  "name": "Jordan Lee", "roles": ["Claims.Adjuster"], "groups": ["grp-southeast"],
                  "exp": int(time.time()) + 300, "iat": int(time.time())} | overrides
        return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})

    return EntraIdentity(s), id_token, {"keys": [jwk]}


def _authorize_params(url: str) -> dict:
    return dict(httpx.URL(url).params)


@respx.mock
def test_entra_code_flow_validates_id_token_and_maps_scope(entra):
    idp, id_token, jwks = entra
    url, flow = idp.begin()
    params = _authorize_params(url)
    assert url.startswith(f"https://login.test/{TENANT}/oauth2/v2.0/authorize")
    assert params["code_challenge_method"] == "S256" and params["client_id"] == CLIENT
    token_route = respx.post(f"https://login.test/{TENANT}/oauth2/v2.0/token").mock(
        return_value=httpx.Response(200, json={"id_token": id_token(nonce=params["nonce"])}))
    respx.get(f"https://login.test/{TENANT}/discovery/v2.0/keys").mock(return_value=httpx.Response(200, json=jwks))

    principal = idp.complete(code="abc", state=params["state"], flow_cookie=flow)

    sent = dict(httpx.QueryParams(token_route.calls[0].request.content.decode()))
    assert sent["code_verifier"] and sent["grant_type"] == "authorization_code"
    assert (principal.subject, principal.name, principal.role, principal.team, principal.client_ids) == (
        "oid-jordan", "Jordan Lee", "adjuster", "Southeast", ["client-sunbelt"])
    assert idp.authenticate(idp.login(principal)) == principal


@respx.mock
@pytest.mark.parametrize("case", ["state", "nonce", "tenant", "audience", "signature"])
def test_entra_rejects_tampered_flows(entra, case):
    idp, id_token, jwks = entra
    url, flow = idp.begin()
    params = _authorize_params(url)
    overrides = {"nonce": params["nonce"]}
    if case == "nonce":
        overrides["nonce"] = "other"
    if case == "tenant":
        overrides["tid"] = "other-tenant"
    if case == "audience":
        overrides["aud"] = "someone-else"
    raw = id_token(**overrides)
    if case == "signature":
        raw = raw[:-4] + ("AAAA" if not raw.endswith("AAAA") else "BBBB")
    respx.post(f"https://login.test/{TENANT}/oauth2/v2.0/token").mock(return_value=httpx.Response(200, json={"id_token": raw}))
    respx.get(f"https://login.test/{TENANT}/discovery/v2.0/keys").mock(return_value=httpx.Response(200, json=jwks))
    with pytest.raises(EntraLoginError):
        idp.complete(code="abc", state="forged" if case == "state" else params["state"], flow_cookie=flow)


def test_entra_role_map_picks_highest_role_and_refuses_unmapped(entra):
    idp, _, _ = entra
    p = idp.map_claims({"oid": "o", "name": "Morgan Patel", "roles": ["Claims.Adjuster", "Claims.Supervisor"],
                        "groups": ["grp-southeast"]})
    assert p.role == "supervisor" and p.client_ids == ["client-harbor", "client-sunbelt"]
    with pytest.raises(EntraLoginError, match="no workbench role"):
        idp.map_claims({"oid": "o", "name": "x", "groups": ["grp-southeast"]})


def test_entra_requires_its_own_session_secret():
    with pytest.raises(ValueError, match="SESSION_SECRET"):
        EntraIdentity(Settings(identity_provider="entra", entra_tenant_id=TENANT, entra_client_id=CLIENT))


# ---- scope ceilings (no database) ----------------------------------------------------------

def test_client_product_line_and_jurisdiction_ceilings():
    fake = FakeLegacy.with_demo_claims()
    fl, ga = fake.get_claim("FL-10428"), fake.get_claim("GA-10441")
    assert not authz.in_scope(PERSONAS["rkim"], fl)  # client-harbor only
    assert authz.in_scope(PERSONAS["rkim"], ga)
    assert not authz.in_scope(PERSONAS["jlee"].model_copy(update={"jurisdictions": ["GA"]}), fl)
    assert not authz.in_scope(PERSONAS["jlee"].model_copy(update={"product_lines": ["property"]}), fl)


# ---- database-backed policy ----------------------------------------------------------------

@pytest.fixture()
def fake_legacy(monkeypatch):
    fake = FakeLegacy.with_demo_claims()
    monkeypatch.setattr(factory, "legacy", lambda: fake)
    return fake


@pytest.fixture()
def clean(db):
    def wipe():
        with tx() as conn:
            execute(conn, "delete from assignments where claim_id in ('FL-10428', 'GA-10441')")
            execute(conn, "delete from access_grants where claim_id in ('FL-10428', 'GA-10441')")
            execute(conn, "delete from run_token_revocations where claim_id in ('FL-10428', 'GA-10441') or run_id like 'test-%'")
            execute(conn, "delete from widget_correlations where claim_id in ('FL-10428', 'GA-10441')")
    wipe()
    yield
    wipe()


def test_role_scoped_access(db, clean, fake_legacy):
    fl, ga = fake_legacy.get_claim("FL-10428"), fake_legacy.get_claim("GA-10441")
    with db.connect() as conn:
        reasons = {s: (authz.access_reason(conn, PERSONAS[s], fl), authz.access_reason(conn, PERSONAS[s], ga))
                   for s in PERSONAS}
    assert reasons == {
        "jlee": ("assigned", None), "achen": (None, "assigned"), "rkim": (None, None),
        "mpatel": ("team", "team"), "sortiz": (None, None), "qharper": ("compliance", "compliance"),
        "pnguyen": (None, None),
    }


def test_reassignment_overlay_moves_access_and_revokes_delegations(db, clean, fake_legacy):
    fl = fake_legacy.get_claim("FL-10428")
    with tx() as conn:
        old_token = run_tokens.verify(run_tokens.mint_for_step(conn, claim=fl, run_id="test-r1", step_id="s",
                                                              tools=["get_claim"], acting=PERSONAS["jlee"]))
        svc_token = run_tokens.verify(run_tokens.mint_for_step(conn, claim=fl, run_id="test-r2", step_id="s",
                                                              tools=["get_claim"]))
        widget = widget_authz.issue(conn, run_id="test-r1", claim=fl, card_sha="sha", audience="workbench",
                                    actions=["review.approve_note"], principal=PERSONAS["jlee"])
    time.sleep(1.1)
    with pytest.raises(Forbidden):
        with tx() as conn:
            authz.reassign(conn, PERSONAS["jlee"], fl, "Avery Chen", "self-service")
    with tx() as conn:
        result = authz.reassign(conn, PERSONAS["mpatel"], fl, "Avery Chen", "coverage")
    assert result == {"claim_id": "FL-10428", "adjuster": "Avery Chen", "previous": "Jordan Lee", "changed": True}
    with tx() as conn:
        assert not authz.can_access_claim(conn, PERSONAS["jlee"], fl)
        assert authz.can_approve(conn, PERSONAS["achen"], fl)
        with pytest.raises(run_tokens.InvalidRunToken, match="revoked"):
            run_tokens.require_active(conn, old_token)
        run_tokens.require_active(conn, svc_token)
        with pytest.raises(Forbidden, match="expired"):
            widget_authz.check(conn, correlation_id=widget["correlation_id"], run_id="test-r1",
                               action="review.approve_note", audience="workbench", principal=PERSONAS["jlee"], claim=fl)
        assert fetch_one(conn, "select 1 from outbox where event_type = 'claim.reassigned' and subject_ref = 'claim/FL-10428'")
        assert fetch_one(conn, "select 1 from audit.entries where action = 'claim.reassigned' and claim_id = 'FL-10428'")


def test_department_head_drilldown_is_time_boxed_and_audited(db, clean, fake_legacy):
    fl = fake_legacy.get_claim("FL-10428")
    head = PERSONAS["sortiz"]
    with tx() as conn:
        with pytest.raises(Forbidden, match="reason"):
            authz.grant_access(conn, head, fl, reason=" ")
        g = authz.grant_access(conn, head, fl, minutes=999, reason="QA sample for June scorecard")
    assert g["kind"] == "drilldown"
    with tx() as conn:
        assert fetch_one(conn, "select 1 from outbox where event_type = 'claim.access.granted' and subject_ref = 'claim/FL-10428'")
        assert authz.access_reason(conn, head, fl) == "grant"
        assert not authz.can_approve(conn, head, fl)
        minutes = fetch_one(conn, "select extract(epoch from expires_at - now()) / 60 as m from access_grants where grant_id = :g",
                            g=g["grant_id"])["m"]
        assert minutes <= get_settings().drilldown_grant_minutes
        with pytest.raises(Forbidden):
            authz.grant_access(conn, head, fl, grantee="pnguyen", reason="help")
        authz.revoke_grant(conn, head, g["grant_id"], fl)
        assert authz.access_reason(conn, head, fl) is None
        execute(conn, "insert into access_grants (grant_id, principal, claim_id, granted_by, expires_at) values ('gx', 'sortiz', 'FL-10428', 'x', now() - interval '1 minute')")
        assert authz.access_reason(conn, head, fl) is None


def test_supervisor_grant_cannot_widen_client_scope(db, clean, fake_legacy):
    fl = fake_legacy.get_claim("FL-10428")
    with tx() as conn:
        authz.grant_access(conn, PERSONAS["mpatel"], fl, grantee="rkim", reason="cover")
        assert not authz.can_access_claim(conn, PERSONAS["rkim"], fl)  # grants don't apply to adjusters' ceiling


# ---- run tokens ----------------------------------------------------------------------------

def test_run_token_tools_are_clamped_to_card_ceiling_and_user_access(db, clean, fake_legacy):
    fl = fake_legacy.get_claim("FL-10428")
    with tx() as conn:
        t = run_tokens.verify(run_tokens.mint_for_step(conn, claim=fl, run_id="test-r3", step_id="s",
                                                      tools=["get_claim", "append_claim_note", "search_claim_evidence"]))
        assert t.allowed_tools == ["get_claim", "search_claim_evidence"] and not t.user_acting
        with pytest.raises(Forbidden):
            run_tokens.mint_for_step(conn, claim=fl, run_id="test-r3", step_id="s", tools=["get_claim"],
                                     acting=PERSONAS["achen"])


def test_revoked_run_is_refused_mid_session(db, clean, fake_legacy):
    raw = run_tokens.mint(claim_id="FL-10428", client_id="client-sunbelt", run_id=f"test-{uuid.uuid4().hex[:6]}",
                          step_id="s", allowed_tools=["get_claim"])
    token = run_tokens.verify(raw)
    assert tools.call("get_claim", token)["claim_id"] == "FL-10428"
    with tx() as conn:
        run_tokens.revoke_run(conn, token.run_id, "run cancelled")
    with pytest.raises(run_tokens.InvalidRunToken, match="revoked"):
        tools.call("get_claim", token)


# ---- widget correlation IDs ----------------------------------------------------------------

def test_widget_correlation_checks(db, clean, fake_legacy):
    fl = fake_legacy.get_claim("FL-10428")
    jlee = PERSONAS["jlee"]
    with tx() as conn:
        with pytest.raises(Forbidden):
            widget_authz.issue(conn, run_id="run-a", claim=fl, card_sha="sha", audience="workbench",
                               actions=["card.get_view"], principal=PERSONAS["achen"])
        w = widget_authz.issue(conn, run_id="run-a", claim=fl, card_sha="sha", audience="workbench",
                               actions=["card.get_view", "review.approve_note"], principal=jlee)
        teams = widget_authz.issue(conn, run_id="run-a", claim=fl, card_sha="sha", audience="teams",
                                   actions=["card.get_view", "review.approve_note"], conversation_id="conv-1")
        short = widget_authz.issue(conn, run_id="run-a", claim=fl, card_sha="sha", audience="workbench",
                                   actions=["card.get_view"], principal=jlee, ttl_seconds=1)
    assert teams["actions"] == ["card.get_view"]

    def check(**kw):
        args = dict(correlation_id=w["correlation_id"], run_id="run-a", action="review.approve_note",
                    audience="workbench", principal=jlee, claim=fl) | kw
        with tx() as conn:
            return widget_authz.check(conn, **args)

    assert check()["claim_id"] == "FL-10428"
    for bad, match in (({"correlation_id": "wc_nope"}, "unknown"), ({"run_id": "run-b"}, "does not match"),
                       ({"audience": "teams"}, "does not match"), ({"action": "review.delete"}, "not allowed"),
                       ({"principal": PERSONAS["mpatel"]}, "another user"),
                       ({"claim": fake_legacy.get_claim("GA-10441")}, "claim")):
        with pytest.raises(Forbidden, match=match):
            check(**bad)
    with pytest.raises(Forbidden, match="not allowed"):
        check(correlation_id=teams["correlation_id"], audience="teams", principal=None, conversation_id="conv-1")
    assert check(correlation_id=teams["correlation_id"], audience="teams", action="card.get_view", principal=None,
                 conversation_id="conv-1")
    with pytest.raises(Forbidden, match="another conversation"):
        check(correlation_id=teams["correlation_id"], audience="teams", action="card.get_view", principal=None,
              conversation_id="conv-2")
    time.sleep(1.2)
    with pytest.raises(Forbidden, match="expired"):
        check(correlation_id=short["correlation_id"], action="card.get_view")
    with tx() as conn:
        widget_authz.revoke_run(conn, "run-a")
    with pytest.raises(Forbidden, match="expired"):
        check()


# ---- HTTP: sign-in, queue, reassignment ----------------------------------------------------

@pytest.fixture()
def client(db, clean, fake_legacy):
    from workbench_api.app import app
    return TestClient(app)


def _login(client, subject):
    r = client.post("/api/auth/dev/login", json={"subject": subject})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_api_requires_session_and_scopes_queue(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/access/claims", headers={"Authorization": "Bearer junk"}).status_code == 401
    assert client.post("/api/auth/dev/login", json={"subject": "root"}).status_code == 400
    providers = client.get("/api/auth/providers").json()
    assert providers["provider"] == "dev" and {p["subject"] for p in providers["personas"]} == set(PERSONAS)

    queues = {s: sorted(c["claim_id"] for c in client.get("/api/access/claims", headers=_login(client, s)).json())
              for s in PERSONAS}
    assert queues == {"jlee": ["FL-10428"], "achen": ["GA-10441"], "rkim": [], "mpatel": ["FL-10428", "GA-10441"],
                      "sortiz": [], "qharper": ["FL-10428", "GA-10441"], "pnguyen": []}

    jlee = _login(client, "jlee")
    assert client.get("/api/access/claims/GA-10441", headers=jlee).status_code == 403
    assert client.get("/api/access/claims/FL-10428", headers=jlee).json()["can_approve"] is True
    assert client.get("/api/auth/me", headers=jlee).json()["principal"]["name"] == "Jordan Lee"


def test_api_cookie_session_reassign_and_drilldown(client):
    r = client.post("/api/auth/dev/login", json={"subject": "mpatel"})
    assert "httponly" in r.headers["set-cookie"].lower()
    assert client.get("/api/auth/me").json()["principal"]["role"] == "supervisor"  # cookie carried by the client
    assert client.post("/api/access/claims/FL-10428/assignment", json={"adjuster": "Avery Chen", "reason": "PTO"}).status_code == 200
    client.post("/api/auth/logout")
    client.cookies.clear()
    assert client.get("/api/auth/me").status_code == 401

    assert [c["claim_id"] for c in client.get("/api/access/claims", headers=_login(client, "jlee")).json()] == []
    achen = sorted(c["claim_id"] for c in client.get("/api/access/claims", headers=_login(client, "achen")).json())
    assert achen == ["FL-10428", "GA-10441"]
    assert client.post("/api/access/claims/FL-10428/assignment", json={"adjuster": "Jordan Lee"},
                       headers=_login(client, "achen")).status_code == 403

    head = _login(client, "sortiz")
    assert client.get("/api/access/claims/FL-10428", headers=head).status_code == 403
    g = client.post("/api/access/claims/FL-10428/grants", json={"reason": "QA sample"}, headers=head).json()
    detail = client.get("/api/access/claims/FL-10428", headers=head).json()
    assert detail["access"] == "grant" and detail["can_approve"] is False
    with tx() as conn:
        assert fetch_one(conn, "select 1 from audit.entries where action = 'claim.read.grant' and actor = 'sortiz'")
    assert client.delete(f"/api/access/claims/FL-10428/grants/{g['grant_id']}", headers=head).status_code == 200
    assert client.get("/api/access/claims/FL-10428", headers=head).status_code == 403
