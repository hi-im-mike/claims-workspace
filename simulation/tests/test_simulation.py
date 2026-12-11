import json
import re
import shutil

import httpx
import pytest
import yaml

from simulation import brain, foundry
from simulation.__main__ import main
from simulation.channels import DryRunTransport, MailpitTransport, WorkbenchClient
from simulation.personas import DEFAULT_PERSONAS_DIR, load_all, load_cast, resolve, system_prompt
from simulation.runner import run_cast

LIBRARY = load_all()
CAST = load_cast()
CTX = {"claim_id": "FL-10428", **CAST.vars}
DUE = [{"first_payment_due": "2026-06-15", "blockers": [], "needs": [], "provisional": False}]
GAPPY = [{"first_payment_due": "2026-06-15", "blockers": ["employer_payroll_pending"], "needs": [], "provisional": True}]


def test_library_has_the_expected_cast():
    external = {p.id for p in LIBRARY.values() if p.kind == "external"}
    internal = {p.id for p in LIBRARY.values() if p.kind == "internal"}
    assert {"cooperative-claimant", "anxious-first-timer", "represented-claimant", "unresponsive-claimant",
            "opportunistic-claimant", "employer-hr-contact", "medical-provider-office"} <= external
    assert {"meticulous-adjuster", "rushed-adjuster", "by-the-book-adjuster", "skeptical-adjuster",
            "new-hire-adjuster", "supervisor"} <= internal
    assert {p.channel for p in LIBRARY.values()} == {"email", "teams"}
    assert {p.tier for p in LIBRARY.values()} <= {"small", "medium"}


def test_non_fictional_address_is_rejected(tmp_path):
    data = yaml.safe_load((DEFAULT_PERSONAS_DIR / "external" / "cooperative-claimant.yaml").read_text())
    data["identity"]["email"] = "someone@gmail.com"
    (tmp_path / "bad.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="fictional domain"):
        load_all(tmp_path)


@pytest.mark.parametrize("pid", sorted(LIBRARY))
def test_offline_turns_render_without_unfilled_placeholders(pid):
    persona = LIBRARY[pid]
    stub = brain.OfflineBrain()
    if persona.kind == "external":
        for turn in range(len(persona.offline.messages)):
            out = stub.speak(persona, turn, CTX, [])
            assert out["silent"] or (out["subject"] and out["body"])
            assert not re.search(r"\{\w+\}", out["subject"] + out["body"])
    else:
        for obligations in (DUE, GAPPY, []):
            out = stub.decide(persona, CTX, {"get_obligations": obligations, "search:x": [{"quote": "q"}]})
            assert out["decision"] in ("approve", "request_info", "escalate")
            assert not re.search(r"\{\w+\}", out["note"])


def test_personalities_disagree_on_the_same_record():
    obs = {"get_obligations": GAPPY, "search:off work": []}
    decisions = {pid: brain.OfflineBrain().decide(LIBRARY[pid], CTX, obs)["decision"]
                 for pid in ("rushed-adjuster", "meticulous-adjuster", "skeptical-adjuster")}
    assert decisions == {"rushed-adjuster": "approve", "meticulous-adjuster": "request_info",
                         "skeptical-adjuster": "escalate"}


def test_cast_swaps_without_code(tmp_path, monkeypatch):
    cast = load_cast(overrides=["adjuster=rushed-adjuster@1.0.0", "claimant=unresponsive-claimant"])
    assert cast.seats["adjuster"] == "rushed-adjuster@1.0.0" and cast.seats["claimant"] == "unresponsive-claimant"
    with pytest.raises(KeyError, match="not 9.9.9"):
        resolve("rushed-adjuster@9.9.9")
    with pytest.raises(ValueError):
        load_cast(overrides=["adjuster"])

    library = tmp_path / "personas"
    shutil.copytree(DEFAULT_PERSONAS_DIR, library)
    data = yaml.safe_load((library / "internal" / "rushed-adjuster.yaml").read_text())
    data.update(id="weekend-cover-adjuster", version="0.1.0")
    (library / "internal" / "weekend-cover-adjuster.yaml").write_text(yaml.safe_dump(data))
    monkeypatch.setenv("SIM_PERSONAS_DIR", str(library))
    assert resolve("weekend-cover-adjuster").ref == "weekend-cover-adjuster@0.1.0"


def test_foundry_definitions_are_committed_and_current():
    assert foundry.stale() == []
    for persona in LIBRARY.values():
        d = json.loads((foundry.AGENTS_DIR / f"{persona.id}.agent.json").read_text())
        assert d["model"] == f"tier-{persona.tier}"
        assert d["instructions"] == system_prompt(persona)
        assert len(d["metadata"]) <= 16 and all(len(v) <= 512 for v in d["metadata"].values())


def test_dry_run_cli_emits_transcript(capsys):
    assert main(["run", "--dry-run", "--cast", "claimant=unresponsive-claimant", "--turns", "2"]) == 0
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    claimant = [r for r in records if r.get("seat") == "claimant"]
    assert [r["event"] for r in claimant] == ["silent", "sent"]
    assert records[-1]["event"] == "summary"


def test_messages_carry_channel_and_persona_headers():
    transport = DryRunTransport()
    list(run_cast(CAST, brain.OfflineBrain(), transport=transport, workbench=None, seats=["employer", "provider"],
                  run_id="sim-test"))
    teams, email = transport.sent
    assert teams["Subject"].startswith("[Teams] ") and teams["X-Simulated-Channel"] == "teams"
    assert email["X-Simulated-Persona"] == "medical-provider-office@1.0.0"
    assert email["From"].endswith("<records@bayshore-occhealth.example>")
    assert "Work status: Off work" in email.get_content()


def _fake_workbench(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, json.loads(request.content or b"{}")))
        if request.url.path == "/api/admin/run-token":
            return httpx.Response(200, json={"token": "tok"})
        assert request.headers["authorization"] == "Bearer tok"
        name = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json={"get_obligations": DUE, "search_claim_evidence": [{"quote": "off work"}]}
                              .get(name, {"claim_id": "FL-10428"}))
    return WorkbenchClient("http://api", client=httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler)))


def test_internal_persona_reviews_through_workbench_tools():
    calls = []
    records = list(run_cast(CAST, brain.OfflineBrain(), transport=DryRunTransport(), workbench=_fake_workbench(calls),
                            seats=["adjuster"]))
    assert records[-1]["decision"] == "approve" and records[-1]["persona"] == "meticulous-adjuster@1.0.0"
    token_req = calls[0]
    assert token_req[1] == "/api/admin/run-token" and token_req[2]["step_id"] == "sim-meticulous-adjuster"
    assert ("POST", "/api/tools/search_claim_evidence", {"query": "date of injury", "k": 3}) in calls


def test_mailpit_transport_sends_over_smtp_and_counts_by_tag(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            assert (host, port) == ("mailpit", 1025)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def send_message(self, msg):
            sent.append(msg)

    monkeypatch.setattr("simulation.channels.smtplib.SMTP", FakeSMTP)
    api = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"messages_count": 1 if r.url.params["query"] == "tag:sim-abc" else 0})))
    transport = MailpitTransport("mailpit", 1025, "http://mailpit:8025", client=api)
    list(run_cast(CAST, brain.OfflineBrain(), transport=transport, workbench=None, seats=["claimant"], run_id="sim-abc"))
    assert sent[0]["To"] == "claims-intake@tpa.example" and "sim-abc" in sent[0]["X-Tags"]
    assert transport.delivered("sim-abc") == 1


def test_gateway_brain_uses_persona_tier_and_shared_prompt():
    seen = {}

    class FakeChat:
        def complete(self, messages, *, task, tier, json_schema, context):
            seen.update(task=task, tier=tier, system=messages[0].content)
            if "decision" in json_schema["required"]:
                return json.dumps({"decision": "escalate", "rationale": "r", "note": "n"})
            return json.dumps({"silent": False, "subject": "s", "body": "b"})

    gateway = brain.GatewayBrain(chat=FakeChat())
    assert gateway.speak(LIBRARY["anxious-first-timer"], 0, CTX, [])["subject"] == "s"
    assert seen == {"task": "persona_turn", "tier": "small", "system": system_prompt(LIBRARY["anxious-first-timer"])}
    assert gateway.decide(LIBRARY["skeptical-adjuster"], CTX, {"get_obligations": DUE})["decision"] == "escalate"
    assert seen["tier"] == "medium"


def test_gateway_mode_refuses_the_offline_provider(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "offline")
    with pytest.raises(RuntimeError, match="AI_PROVIDER=foundry"):
        brain.make("gateway")
