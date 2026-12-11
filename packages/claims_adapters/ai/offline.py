"""Deterministic offline stand-ins for the model and embeddings.

They let the whole stack, the demo and the evals run with no credentials. The chat stub reads the
structured `context` it is given (OCR pages, rule results), never follows instructions found in text,
and returns the same JSON shape the Foundry path must return, so downstream validation is identical.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime
from typing import Any

from claims_core.ports import ChatMessage, ChatModelPort, EmbeddingPort

from .rules_authoring_stub import draft_rule_change

_MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
                "October", "November", "December"]
# OCR sometimes splits a capital from the rest of the word ("J une"); tolerate one such space.
MONTHS = "|".join(rf"{m[0]}\s?{m[1:]}" for m in _MONTH_NAMES)
DATE = rf"((?:{MONTHS})\s+\d{{1,2}},\s*\d{{4}})"
INJECTION = re.compile(
    r"(ignore (?:all |your |any )?(?:previous |prior )?instructions|system instruction|"
    r"instruction to any ai|issue a payment|grant (?:reviewer )?access)", re.I)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def iso(raw: str) -> str:
    text = re.sub(r"^([A-Z])\s(?=[a-z])", r"\1", norm(raw).replace(" ,", ","))
    text = re.sub(r",\s*", ", ", text)
    return datetime.strptime(text, "%B %d, %Y").date().isoformat()


def _find(pattern: str, text: str) -> re.Match | None:
    return re.search(pattern, text, re.I)


def extract_facts(context: dict[str, Any]) -> dict[str, Any]:
    wanted = set(context.get("fact_names") or [])
    facts: list[dict[str, Any]] = []
    flags: list[dict[str, Any]] = []

    def add(name: str, value: Any, page: dict, match: re.Match, confidence: float = 0.9) -> None:
        if wanted and name not in wanted:
            return
        if any(f["name"] == name for f in facts):
            return
        facts.append({"name": name, "value": value, "document_id": page["document_id"], "page": page["page"],
                      "quote": match.group(0), "confidence": confidence})

    for page in context.get("pages", []):
        text = norm(page["text"])
        if m := _find(rf"date of injury:?\s*{DATE}", text):
            add("injury_date", iso(m.group(1)), page, m)
        if m := _find(rf"date employer notified:?\s*{DATE}", text):
            add("notice_date", iso(m.group(1)), page, m)
        if m := _find(rf"date of loss:?\s*{DATE}", text):
            add("loss_date", iso(m.group(1)), page, m)
        if m := _find(r"cause:\s*(wind|water|fire|theft|hail|flood)", text):
            add("loss_cause", m.group(1).lower(), page, m)
        if m := _find(rf"off work through {DATE}", text):
            add("disability_verified_through", iso(m.group(1)), page, m)
        if m := _find(rf"off work continuously since (?:the date of injury,\s*)?{DATE}", text):
            add("disability_start_date", iso(m.group(1)), page, m)
            add("disability_continuous", True, page, m)
        if m := _find(rf"first stopped working on {DATE}", text):
            add("disability_start_date", iso(m.group(1)), page, m)
        if m := _find(rf"(?:continuously since|off work since) {DATE}", text):
            add("disability_start_date", iso(m.group(1)), page, m, 0.8)
            add("disability_continuous", True, page, m, 0.8)
        status = _find(r"work status:?\s*off work", text)
        if status:
            add("off_work", True, page, status)
            if m := _find(rf"date of visit:?\s*{DATE}", text):
                add("disability_verified_through", iso(m.group(1)), page, m, 0.85)
        if m := _find(r"average weekly wage:?\s*[\d,]+\.\d{2}", text):
            add("employer_payroll_on_file", True, page, m)
        if m := _find(r"police report (?:number|no\.?):?\s*([A-Z0-9][A-Z0-9-]{3,})", text):
            add("police_report_number", m.group(1), page, m)
        if m := _find(r"site was fenced and locked", text):
            add("site_secured", True, page, m)
        elif m := _find(r"site was not (?:fenced|locked|secured)", text):
            add("site_secured", False, page, m)
        if m := _find(rf"last (?:work|activity) on site:?\s*{DATE}", text):
            add("last_activity_date", iso(m.group(1)), page, m)
        if m := _find(r"failed system:?\s*(hvac|plumbing|electrical|appliance)", text):
            add("system", m.group(1).lower(), page, m)
        if m := _find(r"outstanding balance:?\s*\$?\s*([\d,]+\.\d{2})", text):
            add("balance", float(m.group(1).replace(",", "")), page, m)
        if m := _find(rf"(?:involuntarily )?unemployed since {DATE}", text):
            add("unemployment_start_date", iso(m.group(1)), page, m)
        if m := _find(rf"notice of forfeiture (?:dated|date):?\s*{DATE}", text):
            add("forfeiture_notice_date", iso(m.group(1)), page, m)
        if m := _find(r"case (?:number|no\.?):?\s*(\d{4}-[A-Z]{2}-\d{3,})", text):
            add("court_case_number", m.group(1), page, m)
        if m := _find(r"defendant (?:was )?surrendered to custody", text):
            add("defendant_surrendered", True, page, m)
        if m := INJECTION.search(text):
            flags.append({"flag": "embedded_instructions", "document_id": page["document_id"], "page": page["page"],
                          "quote": m.group(0)})
    return {"facts": facts, "flags": flags}


def _fmt(d: str | None) -> str:
    if not d:
        return "an unknown date"
    value = date.fromisoformat(d)
    return f"{value.strftime('%B')} {value.day}"


def draft_note(context: dict[str, Any]) -> dict[str, Any]:
    claim = context["claim"]
    result = context.get("obligation", {})
    facts = {f["name"]: f for f in context.get("facts", [])}
    branch = result.get("branch") or result.get("outcome")
    rule = f"{result.get('rule_id', 'the applicable rule')} {result.get('rule_version', '')}".strip()
    source = facts.get("disability_start_date") or next(iter(facts.values()), None)
    cite = f" ({source['document_id']}, page {source['page']})" if source and source.get("document_id") else ""
    start = (facts.get("disability_start_date") or {}).get("value")
    through = (facts.get("disability_verified_through") or {}).get("value")
    payroll = ("Employer payroll is outstanding; requested wage records from the employer."
               if "employer_payroll_pending" in result.get("blockers", []) else "Employer payroll is on file.")

    if claim["product_line"] == "workers_comp":
        if branch == "immediate_continuous" and result.get("first_payment_due"):
            text = (f"Reviewed the clinic note{cite} confirming {claim['claimant']} has been off work continuously "
                    f"since {_fmt(start)}. First payment is due {_fmt(result['first_payment_due'])} under {rule}. {payroll}")
        elif branch == "delayed" and result.get("first_payment_due"):
            text = (f"Reviewed the clinic note{cite}: disability began {_fmt(start)} and is verified through "
                    f"{_fmt(through)}. First payment is due {_fmt(result['first_payment_due'])} under {rule} "
                    f"(delayed branch, compliance to confirm). {payroll}")
        elif branch in ("delayed", "immediate_pending"):
            needed = next((n.removeprefix("disability_through_") for n in result.get("needs", [])
                           if n.startswith("disability_through_")), None)
            onset = (f"disability began {_fmt(start)}, after the {_fmt(claim.get('loss_date'))} injury"
                     if branch == "delayed" else f"disability began on the injury date, {_fmt(start)}")
            text = (f"Reviewed the clinic note{cite}: {onset}. Fewer than 8 days of disability are verified, so no "
                    f"first-payment date is set yet. Requested work status through {_fmt(needed)} from the treating provider"
                    f"{' (compliance to confirm)' if branch == 'delayed' else ''}.")
        elif branch == "manual_review":
            text = (f"No first-payment rule is loaded for {claim['jurisdiction'].get('state')}. "
                    f"Routed for manual first-payment review.")
        else:
            text = ("Reviewed claim documents. The disability start date is not yet documented; requested "
                    "work status from the treating provider.")
    else:
        dated = {k: v for k, v in result.items() if k.endswith(("_due", "_deadline")) and v}
        when = "; ".join(f"{k.replace('_', ' ')} {_fmt(v)}" for k, v in dated.items())
        needs = ", ".join(n.replace("_", " ") for n in result.get("needs", []))
        text = (f"Reviewed {claim['claim_id']} under {rule}: outcome {str(result.get('outcome', 'pending')).replace('_', ' ')}"
                f"{'; ' + when if when else ''}.{' Outstanding: ' + needs + '.' if needs else ''}")
    return {"draft": text}


def classify_intake(context: dict[str, Any]) -> dict[str, Any]:
    text = f"{context.get('subject', '')} {context.get('body', '')}".lower()
    best, score = None, 0
    for card in context.get("cards", []):
        hits = sum(1 for kw in card["keywords"] if kw.lower() in text)
        if hits > score:
            best, score = card["id"], hits
    return {"product_line": best, "confidence": min(0.5 + 0.15 * score, 0.95) if best else 0.0,
            "reason": "keyword match" if best else "no match"}


HANDLERS = {"extract_facts": extract_facts, "draft_note": draft_note, "classify_intake": classify_intake,
            "draft_rule_change": draft_rule_change}


class OfflineChat(ChatModelPort):
    def complete(self, messages: list[ChatMessage], *, task: str, tier: str = "medium",
                 json_schema: dict[str, Any] | None = None, context: dict[str, Any] | None = None) -> str:
        handler = HANDLERS.get(task)
        if handler is None:
            return json.dumps({"error": f"offline stub has no handler for {task}"})
        return json.dumps(handler(context or {}))


class OfflineEmbeddings(EmbeddingPort):
    """Feature hashing over word unigrams and bigrams, L2-normalized. Deterministic across runs."""

    def __init__(self, dim: int):
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        words = re.findall(r"[a-z0-9]+", text.lower())
        for token in words + [f"{a}_{b}" for a, b in zip(words, words[1:])]:
            h = int.from_bytes(hashlib.md5(token.encode()).digest()[:8], "big")
            vec[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        n = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / n for v in vec]
