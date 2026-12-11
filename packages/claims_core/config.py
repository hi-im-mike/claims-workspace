from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    tenant_id: str = "demo-client"
    demo_as_of: date = date(2026, 6, 9)

    database_url: str = "postgresql+psycopg://claims:claims@localhost:5432/workbench"
    warehouse_database_url: str = "postgresql+psycopg://warehouse:warehouse@localhost:5433/warehouse"
    rabbitmq_url: str = "amqp://claims:claims@localhost:5672/%2F"

    legacy_adapter: str = "csv"
    legacy_base_url: str = "http://localhost:8001"
    legacy_timeout_seconds: float = 3.0

    rules_base_url: str = "http://localhost:8002"

    ai_provider: str = "offline"
    foundry_endpoint: str = ""
    foundry_api_key: str = ""
    foundry_api_version: str = "2024-10-21"
    foundry_api_style: str = "azure_openai"
    foundry_auth: str = "key"
    foundry_tier_small: str = "tier-small"
    foundry_tier_medium: str = "tier-medium"
    foundry_tier_large: str = "tier-large"
    foundry_embedding_deployment: str = "embed"
    embedding_dim: int = 1536

    ocr_provider: str = "tesseract"

    identity_provider: str = "dev"
    dev_jwt_secret: str = "dev-only-change-me"
    run_token_secret: str = "dev-only-run-token-secret"
    run_token_ttl_seconds: int = 600
    session_ttl_minutes: int = 480
    entra_tenant_id: str = ""
    entra_client_id: str = ""
    entra_client_secret: str = ""
    entra_redirect_uri: str = "http://localhost:8080/api/auth/entra/callback"
    entra_role_map: str = ""

    intake_sources: str = "mailpit"
    intake_poll_seconds: float = 5.0
    intake_attachment_dir: str = "/data/intake"
    mailpit_base_url: str = "http://localhost:8025"
    mailpit_smtp_host: str = "localhost"
    mailpit_smtp_port: int = 1025
    imap_host: str = ""
    imap_user: str = ""
    imap_password: str = ""
    imap_folder: str = "INBOX"
    gmail_client_id: str = ""
    gmail_client_secret: str = ""
    gmail_refresh_token: str = ""
    gmail_label: str = "claims-intake"
    graph_mailbox: str = ""
    graph_team_id: str = ""
    graph_channel_id: str = ""
    slack_bot_token: str = ""
    slack_channel_id: str = ""
    salesforce_instance_url: str = ""
    salesforce_access_token: str = ""

    product_lines_dir: Path = Path("product-lines")
    worker_poll_seconds: float = 2.0
    writeback_reconcile_grace_seconds: float = 5.0

    # identity-authz
    session_secret: str = ""
    session_cookie_secure: bool = False
    entra_authority_host: str = "https://login.microsoftonline.com"
    entra_issuer_host: str = "https://login.microsoftonline.com"
    drilldown_grant_minutes: int = 60
    max_grant_minutes: int = 480
    widget_correlation_ttl_seconds: int = 3600

    # --- warehouse and analytics ---
    etl_run_hour: int = 2
    etl_lag_days: int = 1
    etl_poll_seconds: float = 30.0
    warehouse_reader_password: str = "metabase-reader"
    mlflow_tracking_uri: str = "http://localhost:5000"
    shadow_model_name: str = "claims-escalation-shadow"
    shadow_poll_seconds: float = 30.0
    metabase_url: str = "http://localhost:3000"
    metabase_admin_email: str = "admin@claims.local"
    metabase_admin_password: str = "warehouse-admin-1"

    # --- intake gateway ---
    imap_port: int = 993
    gmail_backfill: int = 50
    graph_tenant_id: str = ""
    graph_client_id: str = ""
    graph_client_secret: str = ""
    graph_mail_folder: str = "inbox"
    graph_mail_since: str = ""
    intake_min_confidence: float = 0.6

    # --- rules authoring (offline rules studio) ---
    rules_approval_secret: str = "dev-only-rules-approval-secret"
    rules_authoring_token_ttl_seconds: int = 900
    rules_sources_dir: Path = Path("data/rule-sources")
    rules_source_allowlist: str = "www.flsenate.gov,www.legis.ga.gov,rules-sources.example"
    rules_sources_live: bool = False

    # --- workbench UI and card host ---
    workbench_public_url: str = "http://localhost:8080"
    widget_origin: str = "http://localhost:8090"
    widget_frame_ancestors: str = "http://localhost:8080"
    card_stream_poll_seconds: float = 1.0
    card_stream_heartbeat_seconds: float = 15.0

    @property
    def enabled_intake_sources(self) -> list[str]:
        return [s.strip() for s in self.intake_sources.split(",") if s.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
