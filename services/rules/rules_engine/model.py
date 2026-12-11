from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field


class Scope(BaseModel):
    state: str | None = None
    county: str | None = None
    city: str | None = None

    @property
    def specificity(self) -> int:
        """0 product line, 1 state, 2 county, 3 city."""
        return 3 if self.city else 2 if self.county else 1 if self.state else 0

    @property
    def level(self) -> str:
        return ["product_line", "state", "county", "city"][self.specificity]

    def matches(self, j: "Jurisdiction") -> bool:
        def eq(a: str | None, b: str | None) -> bool:
            return a is None or (b is not None and a.strip().lower() == b.strip().lower())
        return eq(self.state, j.state) and eq(self.county, j.county) and eq(self.city, j.city)


class Jurisdiction(BaseModel):
    state: str | None = None
    county: str | None = None
    city: str | None = None


class Branch(BaseModel):
    outcome: str | None = None
    outcome_from: str | None = None
    calc: dict[str, Any] | None = None
    needs: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    values: dict[str, Any] = Field(default_factory=dict)


class Citation(BaseModel):
    label: str
    url: str | None = None


class Rule(BaseModel):
    id: str
    key: str
    version: str
    title: str = ""
    workflow: str = "*"
    scope: Scope = Field(default_factory=Scope)
    mode: Literal["replace", "extend"] = "replace"
    primary: bool = False
    citation: Citation | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    when: Any = True
    then: Branch = Field(default_factory=lambda: Branch(outcome="yes"))
    else_: Branch = Field(default_factory=lambda: Branch(outcome="no"), alias="else")

    model_config = {"populate_by_name": True}

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"


class Pack(BaseModel):
    product_line: str
    pack_version: str
    effective_from: date
    effective_to: date | None = None
    description: str = ""
    rules: list[Rule]

    def canonical(self) -> str:
        return json.dumps(self.model_dump(mode="json", by_alias=True), sort_keys=True, separators=(",", ":"))

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.canonical().encode()).hexdigest()

    def effective(self, on: date) -> bool:
        return self.effective_from <= on and (self.effective_to is None or on <= self.effective_to)


class EvaluateRequest(BaseModel):
    product_line: str
    jurisdiction: Jurisdiction
    workflow: str
    facts: dict[str, Any] = Field(default_factory=dict)
    as_of: date
