"""Pick adapters from configuration. The only place that knows which implementations exist."""
from __future__ import annotations

from functools import lru_cache

from claims_core.config import get_settings
from claims_core.ports import (
    ChatModelPort, EmbeddingPort, IdentityPort, IntakeSourcePort, LegacyClaimsPort, OcrPort, RulesPort,
)


@lru_cache
def legacy() -> LegacyClaimsPort:
    s = get_settings()
    if s.legacy_adapter == "fake":
        from .legacy.fake import FakeLegacy
        return FakeLegacy.with_demo_claims()
    if s.legacy_adapter == "csv":
        from .legacy.csv_http import CsvLegacyAdapter
        return CsvLegacyAdapter(s.legacy_base_url, timeout=s.legacy_timeout_seconds)
    raise ValueError(f"unknown LEGACY_ADAPTER {s.legacy_adapter}")


@lru_cache
def chat_model() -> ChatModelPort:
    s = get_settings()
    if s.ai_provider == "foundry" and s.foundry_endpoint and s.foundry_chat_deployment:
        from .ai.foundry import FoundryChat
        return FoundryChat(s)
    from .ai.offline import OfflineChat
    return OfflineChat()


@lru_cache
def embeddings() -> EmbeddingPort:
    s = get_settings()
    if s.ai_provider == "foundry" and s.foundry_endpoint and s.foundry_embedding_deployment:
        from .ai.foundry import FoundryEmbeddings
        return FoundryEmbeddings(s)
    from .ai.offline import OfflineEmbeddings
    return OfflineEmbeddings(s.embedding_dim)


def ai_mode() -> str:
    from .ai.offline import OfflineChat
    return "offline" if isinstance(chat_model(), OfflineChat) else "foundry"


@lru_cache
def ocr() -> OcrPort:
    from .ocr.tesseract import TesseractOcr
    return TesseractOcr()


@lru_cache
def identity() -> IdentityPort:
    s = get_settings()
    if s.identity_provider == "entra":
        from .identity.entra import EntraIdentity
        return EntraIdentity(s)
    from .identity.dev import DevIdentity
    return DevIdentity(s)


@lru_cache
def rules() -> RulesPort:
    from .rules.http import HttpRules
    return HttpRules(get_settings().rules_base_url)


def intake_sources() -> list[IntakeSourcePort]:
    s = get_settings()
    from .intake import registry
    return [registry.build(name, s) for name in s.enabled_intake_sources]
