"""Dev identity: fixed fictional personas for local use and evals. Never enabled with IDENTITY_PROVIDER=entra."""
from __future__ import annotations

from claims_core.config import Settings
from claims_core.ports import IdentityPort, Principal

from . import session

PERSONAS: dict[str, Principal] = {p.subject: p for p in (
    Principal(subject="jlee", name="Jordan Lee", role="adjuster", team="Southeast",
              client_ids=["client-sunbelt", "client-harbor"]),
    Principal(subject="achen", name="Avery Chen", role="adjuster", team="Southeast",
              client_ids=["client-sunbelt", "client-harbor"]),
    Principal(subject="rkim", name="Riley Kim", role="adjuster", team="Southeast",
              client_ids=["client-harbor"], product_lines=["workers_comp"]),
    Principal(subject="mpatel", name="Morgan Patel", role="supervisor", team="Southeast",
              client_ids=["client-sunbelt", "client-harbor"]),
    Principal(subject="sortiz", name="Sam Ortiz", role="department_head", client_ids=["*"]),
    Principal(subject="qharper", name="Quinn Harper", role="compliance", client_ids=["*"]),
    Principal(subject="pnguyen", name="Pat Nguyen", role="platform", client_ids=["*"]),
)}

DESCRIPTIONS = {
    "jlee": "Adjuster, Team Southeast. Owns FL-10428, FL-10435, PR-20001.",
    "achen": "Adjuster, Team Southeast. Owns GA-10441; receives reassignments.",
    "rkim": "Adjuster limited to client-harbor workers' comp. Shows client scoping.",
    "mpatel": "Supervisor, Team Southeast. Sees the team's claims; reassigns and grants drill-down.",
    "sortiz": "Department head. Aggregates only; claim detail needs a time-boxed grant.",
    "qharper": "Compliance / QA. Read access for audit and replay.",
    "pnguyen": "Platform operations. No claim data.",
}


class DevIdentity(IdentityPort):
    provider = "dev"

    def __init__(self, settings: Settings):
        self.settings = settings
        self.secret = settings.session_secret or settings.dev_jwt_secret

    def personas(self) -> list[dict]:
        return [{**p.model_dump(), "description": DESCRIPTIONS.get(s, "")} for s, p in PERSONAS.items()]

    def login(self, subject: str) -> str:
        if subject not in PERSONAS:
            raise KeyError(subject)
        return session.issue(PERSONAS[subject], secret=self.secret,
                             ttl_minutes=self.settings.session_ttl_minutes, idp=self.provider)

    def authenticate(self, token: str) -> Principal:
        return session.decode(token, secret=self.secret, idp=self.provider)
