"""Intake source registry: INTAKE_SOURCES names map to adapter constructors."""
from __future__ import annotations

from collections.abc import Callable

from claims_core.config import Settings
from claims_core.ports import IntakeSourcePort

from .base import AttachmentStore


def _mailpit(s: Settings, store: AttachmentStore) -> IntakeSourcePort:
    from .mailpit import MailpitSource
    return MailpitSource(s.mailpit_base_url, store)


def _imap(s: Settings, store: AttachmentStore) -> IntakeSourcePort:
    from .imap import ImapSource
    return ImapSource(s.imap_host, s.imap_user, s.imap_password, s.imap_folder, store, port=s.imap_port)


def _gmail(s: Settings, store: AttachmentStore) -> IntakeSourcePort:
    from .gmail import GmailSource
    return GmailSource(s.gmail_client_id, s.gmail_client_secret, s.gmail_refresh_token, s.gmail_label, store,
                       backfill=s.gmail_backfill)


def _graph_mail(s: Settings, store: AttachmentStore) -> IntakeSourcePort:
    from .graph_mail import GraphMailSource, graph_client
    return GraphMailSource(graph_client(s), s.graph_mailbox, s.graph_mail_folder, store, since=s.graph_mail_since)


def _graph_teams(s: Settings, store: AttachmentStore) -> IntakeSourcePort:
    from .graph_mail import graph_client
    from .graph_teams import GraphTeamsSource
    return GraphTeamsSource(graph_client(s), s.graph_team_id, s.graph_channel_id, store)


def _slack(s: Settings, store: AttachmentStore) -> IntakeSourcePort:
    from .slack import SlackSource
    return SlackSource(s.slack_bot_token, s.slack_channel_id)


def _salesforce(s: Settings, store: AttachmentStore) -> IntakeSourcePort:
    from .salesforce import SalesforceSource
    return SalesforceSource(s.salesforce_instance_url, s.salesforce_access_token)


SOURCES: dict[str, Callable[[Settings, AttachmentStore], IntakeSourcePort]] = {
    "mailpit": _mailpit, "imap": _imap, "gmail": _gmail, "graph_mail": _graph_mail,
    "graph_teams": _graph_teams, "slack": _slack, "salesforce": _salesforce,
}


def build(name: str, settings: Settings) -> IntakeSourcePort:
    if name not in SOURCES:
        raise ValueError(f"unknown intake source {name!r}; known: {', '.join(SOURCES)}")
    return SOURCES[name](settings, AttachmentStore(settings.intake_attachment_dir))
