"""Microsoft Foundry adapters, addressed by tier.

The app asks for `small | medium | large`; this gateway maps tiers to the deployments `tier-small`,
`tier-medium`, `tier-large` (and `embed` for embeddings), matching .cursor/skills/foundry-model-tiers.
Swapping a model is a deployment change, not a code change.

Two API styles are supported because Foundry exposes both:
- `azure_openai`: {endpoint}/openai/deployments/{deployment}/chat/completions?api-version=...
- `inference`:    {endpoint}/models/chat/completions?api-version=... with "model": deployment
Auth is `key` (api-key header) or `entra` (client-credentials token for Cognitive Services), the latter
required when the account has local auth disabled.
"""
from __future__ import annotations

import json
from typing import Any

import httpx

from claims_core.config import Settings
from claims_core.ports import ChatMessage, ChatModelPort, EmbeddingPort

from ..resilience import retry_read

INFERENCE_API_VERSION = "2024-05-01-preview"
COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"
TIERS = ("small", "medium", "large")


class FoundryError(RuntimeError):
    pass


def tier_deployments(s: Settings) -> dict[str, str]:
    return {"small": s.foundry_tier_small, "medium": s.foundry_tier_medium, "large": s.foundry_tier_large}


class _FoundryClient:
    def __init__(self, s: Settings):
        if not s.foundry_endpoint:
            raise FoundryError("FOUNDRY_ENDPOINT is required when AI_PROVIDER=foundry")
        if s.foundry_auth == "key" and not s.foundry_api_key:
            raise FoundryError("FOUNDRY_API_KEY is required when FOUNDRY_AUTH=key")
        self.s = s
        self.client = httpx.Client(base_url=s.foundry_endpoint.rstrip("/"), timeout=60)
        self._msal = None

    def _headers(self) -> dict[str, str]:
        if self.s.foundry_auth == "entra":
            import msal

            if self._msal is None:
                self._msal = msal.ConfidentialClientApplication(
                    self.s.entra_client_id, client_credential=self.s.entra_client_secret,
                    authority=f"https://login.microsoftonline.com/{self.s.entra_tenant_id}")
            token = self._msal.acquire_token_for_client(scopes=[COGNITIVE_SCOPE])
            if "access_token" not in token:
                raise FoundryError("could not acquire an Entra token for Foundry")
            return {"Authorization": f"Bearer {token['access_token']}"}
        return {"api-key": self.s.foundry_api_key}

    def _path(self, operation: str, deployment: str) -> tuple[str, dict[str, str], dict[str, Any]]:
        if self.s.foundry_api_style == "inference":
            return f"/models/{operation}", {"api-version": INFERENCE_API_VERSION}, {"model": deployment}
        return f"/openai/deployments/{deployment}/{operation}", {"api-version": self.s.foundry_api_version}, {}

    def post(self, operation: str, deployment: str, body: dict[str, Any]) -> dict[str, Any]:
        path, params, extra = self._path(operation, deployment)

        def call() -> dict[str, Any]:
            response = self.client.post(path, params=params, json={**extra, **body}, headers=self._headers())
            if response.status_code == 429 or response.status_code >= 500:
                raise FoundryError(f"foundry HTTP {response.status_code}")
            if response.status_code >= 400:
                raise ValueError(f"foundry rejected request: HTTP {response.status_code}")
            return response.json()

        return retry_read(call, attempts=4, base=1.0, retry_on=(httpx.TransportError, FoundryError))


class FoundryChat(ChatModelPort):
    def __init__(self, s: Settings):
        self.api = _FoundryClient(s)
        self.deployments = tier_deployments(s)

    def complete(self, messages: list[ChatMessage], *, task: str, tier: str = "medium",
                 json_schema: dict[str, Any] | None = None, context: dict[str, Any] | None = None) -> str:
        if tier not in TIERS:
            raise ValueError(f"unknown tier {tier!r}")
        body: dict[str, Any] = {"messages": [m.model_dump() for m in messages], "temperature": 0}
        if json_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": task.replace(".", "_"), "schema": json_schema, "strict": False},
            }
        data = self.api.post("chat/completions", self.deployments[tier], body)
        content = data["choices"][0]["message"].get("content") or ""
        if json_schema:
            json.loads(content)
        return content


class FoundryEmbeddings(EmbeddingPort):
    def __init__(self, s: Settings):
        self.api = _FoundryClient(s)
        self.deployment = s.foundry_embedding_deployment
        self.dim = s.embedding_dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        data = self.api.post("embeddings", self.deployment, {"input": texts, "dimensions": self.dim})
        vectors = [item["embedding"] for item in sorted(data["data"], key=lambda d: d["index"])]
        if any(len(v) != self.dim for v in vectors):
            raise FoundryError(f"embedding size mismatch: expected {self.dim}; set EMBEDDING_DIM to the deployment's size")
        return vectors
