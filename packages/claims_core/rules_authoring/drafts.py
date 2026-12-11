"""Rules-studio drafts: AI-proposed change sets, stored for review and exported as a git patch.

A draft is PR-shaped: a title, a body (AI label, request, changelog, citations, gaps, gate summary) and
file changes limited to rule packs, mappers and rules contract fixtures. `patch` is mbox format, so
`git am` turns it into a commit for a normal pull request against the rules and cards repo.
"""
from __future__ import annotations

import difflib
import uuid
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..config import get_settings
from ..db import as_json, execute, fetch_all, fetch_one, tx

def repo_root() -> Path:
    return Path(get_settings().product_lines_dir).resolve().parent


AUTHOR_LINE = "Rules authoring assistant (AI draft) <rules-authoring@claims-workbench.invalid>"


class Draft(BaseModel):
    draft_id: str = Field(default_factory=lambda: f"rd-{uuid.uuid4().hex[:12]}")
    product_line: str
    title: str
    status: Literal["drafted", "needs_engineer", "gate_failed", "invalid_output", "submitted"] = "drafted"
    request: dict[str, Any] = Field(default_factory=dict)
    requested_by: dict[str, Any] = Field(default_factory=dict)
    files: dict[str, str] = Field(default_factory=dict)
    acknowledged_overrides: list[str] = Field(default_factory=list)
    changelog: list[str] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    explanation: str = ""
    ai: dict[str, Any] = Field(default_factory=lambda: {"generated": True})
    gate: dict[str, Any] | None = None
    changeset_id: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


def _normalized(files: dict[str, str]) -> dict[str, str]:
    return {p: t if t.endswith("\n") else t + "\n" for p, t in files.items()}


def _diff(path: str, old: str | None, new: str) -> str:
    if old == new:
        return ""
    head = f"diff --git a/{path} b/{path}\n" + ("new file mode 100644\n" if old is None else "")
    lines = difflib.unified_diff((old or "").splitlines(keepends=True), new.splitlines(keepends=True),
                                 "/dev/null" if old is None else f"a/{path}", f"b/{path}")
    body = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in lines)
    return head + body


def body_text(draft: Draft) -> str:
    ai = draft.ai or {}
    who = draft.requested_by.get("name") or draft.requested_by.get("subject", "unknown")
    lines = [f"AI-generated draft (tier {ai.get('tier', 'large')}, {ai.get('provider', 'offline')}); requested by {who}.",
             "Not publishable until the deterministic gate passes and the author and a compliance approver both approve.",
             ""]
    if draft.request.get("text"):
        lines += ["Request:", f"  {draft.request['text']}", ""]
    if draft.changelog:
        lines += ["Changelog:"] + [f"- {c}" for c in draft.changelog] + [""]
    if draft.citations:
        lines += ["Citations:"] + [f"- {c.get('rule_id', '')}: {c.get('label', '')} {c.get('url') or ''}".rstrip()
                                   for c in draft.citations] + [""]
    if draft.gaps:
        lines += ["Gaps flagged:"] + [f"- {g}" for g in draft.gaps] + [""]
    if draft.gate:
        failed = [c for c, v in draft.gate.get("checks", {}).items() if not v["passed"]]
        lines += [f"Gate: {'passed' if draft.gate.get('passed') else 'failed (' + ', '.join(failed) + ')'}"
                  f"; impact {draft.gate.get('impact', {}).get('changed', 0)} of"
                  f" {draft.gate.get('impact', {}).get('samples', 0)} samples change.", ""]
    return "\n".join(lines)


def render_patch(draft: Draft) -> str:
    root = repo_root()
    diffs = []
    for path, new in sorted(_normalized(draft.files).items()):
        target = root / path
        diffs.append(_diff(path, target.read_text() if target.exists() else None, new))
    header = (f"From 0000000000000000000000000000000000000000 Mon Sep 17 00:00:00 2001\nFrom: {AUTHOR_LINE}\n"
              f"Date: {format_datetime(datetime.fromisoformat(draft.created_at))}\n"
              f"Subject: [PATCH] [AI draft] {draft.title}\n\n")
    return header + body_text(draft) + "---\n\n" + "".join(d for d in diffs if d) + "-- \nclaims-workbench rules studio\n"


def save(data: dict[str, Any], *, author_subject: str) -> dict[str, Any]:
    draft = Draft.model_validate(data)
    draft.files = _normalized(draft.files)
    if draft.requested_by.get("subject") not in (None, author_subject):
        raise ValueError("a draft belongs to the person whose authoring session wrote it")
    draft.requested_by.setdefault("subject", author_subject)
    patch = render_patch(draft)
    with tx() as conn:
        execute(conn, """
            insert into rule_drafts (draft_id, product_line, status, requested_by, title, body, patch, changeset_id)
            values (:id, :pl, :status, :by, :title, cast(:body as jsonb), :patch, :cs)
            on conflict (draft_id) do update set status = excluded.status, title = excluded.title, body = excluded.body,
                patch = excluded.patch, updated_at = now()
        """, id=draft.draft_id, pl=draft.product_line, status=draft.status, by=author_subject, title=draft.title,
                body=as_json(draft.model_dump()), patch=patch, cs=draft.changeset_id)
    return {**draft.model_dump(), "patch": patch}


def get(draft_id: str) -> dict[str, Any] | None:
    with tx() as conn:
        row = fetch_one(conn, "select body, patch from rule_drafts where draft_id = :id", id=draft_id)
    return {**row["body"], "patch": row["patch"]} if row else None


def list_drafts(product_line: str | None = None) -> list[dict[str, Any]]:
    with tx() as conn:
        rows = fetch_all(conn, """
            select draft_id, product_line, status, requested_by, title, changeset_id, created_at from rule_drafts
            where (cast(:pl as text) is null or product_line = :pl) order by created_at desc limit 200
        """, pl=product_line)
    return rows


def mark_submitted(draft_id: str, changeset_id: str) -> None:
    with tx() as conn:
        execute(conn, """
            update rule_drafts set status = 'submitted', changeset_id = :cs, updated_at = now(),
                body = jsonb_set(jsonb_set(body, '{status}', '"submitted"'), '{changeset_id}', to_jsonb(cast(:cs as text)))
            where draft_id = :id
        """, id=draft_id, cs=changeset_id)
