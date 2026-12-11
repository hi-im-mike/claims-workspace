"""Intake adapters against mocked provider APIs. No credentials or network needed."""
import base64
import json
from email.message import EmailMessage
from pathlib import Path

import httpx
import pytest
import respx

from claims_adapters.intake import registry
from claims_adapters.intake.base import AttachmentStore, IntakeConfigError, html_to_text, parse_mime, safe_filename
from claims_adapters.intake.gmail import GmailSource
from claims_adapters.intake.graph_mail import GraphClient, GraphMailSource
from claims_adapters.intake.graph_teams import GraphTeamsSource, share_id
from claims_adapters.intake.imap import ImapSource
from claims_adapters.intake.mailpit import MailpitSource
from claims_adapters.intake.salesforce import SalesforceSource
from claims_adapters.intake.slack import SlackSource
from claims_core.config import Settings

PDF = b"%PDF-1.4 fictional work status"


def mime(subject="FL-10428 work status", body="Off work through June 15.", attach=True, msg_id="<m1@example>") -> bytes:
    msg = EmailMessage()
    msg["From"] = "Bayshore Records <Records@Bayshore-OccHealth.example>"
    msg["To"] = "claims-intake@tpa.example"
    msg["Subject"] = subject
    msg["Message-ID"] = msg_id
    msg["Date"] = "Tue, 09 Jun 2026 08:39:00 -0400"
    msg.set_content(body)
    msg.add_alternative(f"<p>{body}</p>", subtype="html")
    if attach:
        msg.add_attachment(PDF, maintype="application", subtype="pdf", filename="../../work_status.pdf")
    return msg.as_bytes()


@pytest.fixture()
def store(tmp_path) -> AttachmentStore:
    return AttachmentStore(tmp_path)


def test_parse_mime_prefers_plain_text_and_stores_attachments_safely(store, tmp_path):
    item = parse_mime("mailpit", "x1", mime(), store)
    assert item.sender == "records@bayshore-occhealth.example"
    assert item.subject == "FL-10428 work status"
    assert item.body == "Off work through June 15."
    assert item.thread_ref == "<m1@example>"
    assert item.received_at.isoformat() == "2026-06-09T08:39:00-04:00"
    [att] = item.attachments
    assert att.filename == "work_status.pdf" and att.size == len(PDF)
    assert Path(att.path).read_bytes() == PDF
    assert Path(att.path).resolve().is_relative_to(tmp_path.resolve())


def test_html_only_mail_and_filename_sanitizing():
    text = html_to_text("<div>Hi<br>there</div><script>x()</script><p>A &amp; B</p>")
    assert text.split() == ["Hi", "there", "A", "&", "B"] and "x()" not in text
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("") == "attachment"


@respx.mock
def test_mailpit_reads_new_messages_once_in_arrival_order(store):
    base = "http://mailpit:8025"
    listing = respx.get(f"{base}/api/v1/messages").mock(return_value=httpx.Response(200, json={"messages": [
        {"ID": "b", "Created": "2026-06-09T12:40:00Z"},
        {"ID": "a", "Created": "2026-06-09T12:39:00Z"},
    ]}))
    respx.get(f"{base}/api/v1/message/a/raw").mock(return_value=httpx.Response(200, content=mime(subject="first")))
    respx.get(f"{base}/api/v1/message/b/raw").mock(return_value=httpx.Response(200, content=mime(subject="second")))
    source = MailpitSource(base, store)

    items, cursor = source.poll(None)
    assert [i.subject for i in items] == ["first", "second"]
    assert [i.external_id for i in items] == ["a", "b"]
    assert json.loads(cursor) == {"created": "2026-06-09T12:40:00+00:00", "ids": ["b"]}

    again, same = source.poll(cursor)
    assert again == [] and same == cursor

    listing.mock(return_value=httpx.Response(200, json={"messages": [
        {"ID": "c", "Created": "2026-06-09T12:40:00Z"},
        {"ID": "b", "Created": "2026-06-09T12:40:00Z"},
        {"ID": "a", "Created": "2026-06-09T12:39:00Z"},
    ]}))
    respx.get(f"{base}/api/v1/message/c/raw").mock(return_value=httpx.Response(200, content=mime(subject="tie")))
    items, cursor = source.poll(cursor)
    assert [i.subject for i in items] == ["tie"]
    assert json.loads(cursor)["ids"] == ["b", "c"]


class FakeImap:
    def __init__(self, messages: dict[int, bytes], validity: str = "77"):
        self.messages, self.validity, self.readonly, self.calls = messages, validity, None, []

    def login(self, user, password):
        self.calls.append(("login", user))

    def select(self, folder, readonly=False):
        self.readonly = readonly
        return "OK", [str(len(self.messages)).encode()]

    def response(self, code):
        return code, [self.validity.encode()]

    def uid(self, command, *args):
        if command == "SEARCH":
            low = int(args[1].split()[1].split(":")[0])
            hits = [str(u).encode() for u in sorted(self.messages) if u >= low]
            # IMAP returns the highest UID for "n:*" even when n is past it.
            return "OK", [b" ".join(hits or [str(max(self.messages)).encode()])]
        uid = int(args[0])
        return "OK", [(f"{uid} (BODY[] {{1}}".encode(), self.messages[uid]), b")"]

    def logout(self):
        self.calls.append(("logout",))


def test_imap_reads_by_uid_read_only_and_resets_on_uidvalidity_change(store):
    fake = FakeImap({3: mime(subject="three"), 5: mime(subject="five")})
    source = ImapSource("imap.example", "intake", "app-password", "INBOX", store, connect=lambda h, p: fake)
    items, cursor = source.poll(None)
    assert [i.subject for i in items] == ["three", "five"] and cursor == "77:5"
    assert fake.readonly is True and items[0].external_id == "77:3"

    items, cursor = source.poll(cursor)
    assert items == [] and cursor == "77:5"

    fake.validity = "78"
    items, cursor = source.poll("77:5")
    assert len(items) == 2 and cursor == "78:5"


def _gmail_raw(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


@respx.mock
def test_gmail_backfills_label_then_follows_history(store):
    api = "https://gmail.googleapis.com/gmail/v1/users/me"
    token = respx.post("https://oauth2.googleapis.com/token").mock(
        return_value=httpx.Response(200, json={"access_token": "at-1", "expires_in": 3600}))
    respx.get(f"{api}/labels").mock(return_value=httpx.Response(200, json={"labels": [
        {"id": "INBOX", "name": "INBOX"}, {"id": "Label_9", "name": "claims-intake"}]}))
    respx.get(f"{api}/profile").mock(return_value=httpx.Response(200, json={"historyId": "1000"}))
    respx.get(f"{api}/messages").mock(return_value=httpx.Response(200, json={"messages": [{"id": "m2"}, {"id": "m1"}]}))

    def message(request, message_id):
        assert request.headers["authorization"] == "Bearer at-1"
        assert request.url.params["format"] == "raw"
        labels = ["Label_9"] if message_id != "m4" else ["INBOX"]
        return httpx.Response(200, json={"id": message_id, "threadId": f"t-{message_id}", "labelIds": labels,
                                         "internalDate": str(1781008740000 + int(message_id[1:]) * 1000),
                                         "raw": _gmail_raw(mime(subject=message_id))})

    respx.get(url__regex=rf"{api}/messages/(?P<message_id>m\d+)").mock(side_effect=message)
    source = GmailSource("cid", "secret", "refresh", "claims-intake", store)

    items, cursor = source.poll(None)
    assert [i.subject for i in items] == ["m1", "m2"] and cursor == "1000"
    assert items[0].thread_ref == "t-m1" and items[0].attachments

    history = respx.get(f"{api}/history").mock(return_value=httpx.Response(200, json={"historyId": "1010", "history": [
        {"messagesAdded": [{"message": {"id": "m3"}}]},
        {"labelsAdded": [{"message": {"id": "m4"}, "labelIds": ["Label_9"]}]},
    ]}))
    items, cursor = source.poll(cursor)
    assert history.calls.last.request.url.params["startHistoryId"] == "1000"
    assert [i.subject for i in items] == ["m3"] and cursor == "1010"
    assert token.call_count == 1

    history.mock(return_value=httpx.Response(404, json={"error": {"code": 404}}))
    items, cursor = source.poll("5")
    assert cursor == "1000" and [i.subject for i in items] == ["m1", "m2"]


@respx.mock
def test_gmail_missing_label_is_a_config_error(store):
    respx.post("https://oauth2.googleapis.com/token").mock(return_value=httpx.Response(200, json={"access_token": "t"}))
    respx.get("https://gmail.googleapis.com/gmail/v1/users/me/labels").mock(return_value=httpx.Response(200, json={"labels": []}))
    with pytest.raises(IntakeConfigError):
        GmailSource("cid", "secret", "refresh", "claims-intake", store).poll(None)


def _graph(token_calls: list) -> GraphClient:
    def token(request):
        token_calls.append(dict(httpx.QueryParams(request.content.decode())))
        return httpx.Response(200, json={"access_token": "graph-at", "expires_in": 3600})
    respx.post("https://login.microsoftonline.com/tenant-1/oauth2/v2.0/token").mock(side_effect=token)
    return GraphClient("tenant-1", "app-1", "secret-1")


@respx.mock
def test_graph_mail_walks_delta_pages_and_fetches_mime(store):
    calls: list = []
    graph = _graph(calls)
    g = "https://graph.microsoft.com/v1.0"
    respx.get(f"{g}/users/intake%40tpa.example/mailFolders/inbox/messages/delta").mock(
        return_value=httpx.Response(200, json={"value": [{"id": "AAA", "receivedDateTime": "2026-06-09T12:39:00Z"}],
                                               "@odata.nextLink": f"{g}/next-page"}))
    respx.get(f"{g}/next-page").mock(return_value=httpx.Response(200, json={
        "value": [{"id": "BBB", "receivedDateTime": "2026-06-09T12:41:00Z"}, {"id": "OLD", "@removed": {"reason": "deleted"}}],
        "@odata.deltaLink": f"{g}/delta-token-1"}))
    for mid in ("AAA", "BBB", "CCC"):
        respx.get(f"{g}/users/intake%40tpa.example/messages/{mid}/$value").mock(
            return_value=httpx.Response(200, content=mime(subject=mid)))
    source = GraphMailSource(graph, "intake@tpa.example", "inbox", store)

    items, cursor = source.poll(None)
    assert [i.subject for i in items] == ["AAA", "BBB"] and cursor == f"{g}/delta-token-1"
    assert calls[0]["scope"] == "https://graph.microsoft.com/.default"
    assert calls[0]["grant_type"] == "client_credentials"

    respx.get(f"{g}/delta-token-1").mock(return_value=httpx.Response(200, json={
        "value": [{"id": "CCC", "receivedDateTime": "2026-06-09T13:00:00Z"}], "@odata.deltaLink": f"{g}/delta-token-2"}))
    items, cursor = source.poll(cursor)
    assert [i.subject for i in items] == ["CCC"] and cursor == f"{g}/delta-token-2"
    assert len(calls) == 1


@respx.mock
def test_graph_teams_reads_posts_skips_system_messages_and_downloads_shared_files(store):
    graph = _graph([])
    g = "https://graph.microsoft.com/v1.0"
    file_url = "https://tpa.sharepoint.com/sites/intake/Shared%20Documents/work_status.pdf"
    respx.get(f"{g}/teams/team-1/channels/19:abc@thread.tacv2/messages/delta").mock(
        return_value=httpx.Response(200, json={"@odata.deltaLink": f"{g}/teams-delta-1", "value": [
            {"id": "1001", "messageType": "message", "createdDateTime": "2026-06-09T12:39:00Z", "subject": "FL-10428",
             "from": {"user": {"id": "u1", "displayName": "Clinic Liaison"}},
             "body": {"contentType": "html", "content": "<p>Updated <b>work status</b> attached</p>"},
             "attachments": [{"id": "a1", "contentType": "reference", "contentUrl": file_url, "name": "work_status.pdf"}]},
            {"id": "1002", "messageType": "systemEventMessage", "createdDateTime": "2026-06-09T12:40:00Z", "body": {}},
            {"id": "1003", "messageType": "message", "deletedDateTime": "2026-06-09T12:41:00Z", "body": {}},
        ]}))
    respx.get(f"{g}/shares/{share_id(file_url)}/driveItem/content").mock(
        return_value=httpx.Response(200, content=PDF, headers={"content-type": "application/pdf"}))
    source = GraphTeamsSource(graph, "team-1", "19:abc@thread.tacv2", store)

    [item], cursor = source.poll(None)
    assert cursor == f"{g}/teams-delta-1"
    assert item.external_id == "19:abc@thread.tacv2:1001" and item.sender == "Clinic Liaison"
    assert item.body == "Updated work status attached"
    assert Path(item.attachments[0].path).read_bytes() == PDF


@respx.mock
def test_graph_teams_unreadable_attachment_is_skipped(store):
    graph = _graph([])
    g = "https://graph.microsoft.com/v1.0"
    respx.get(f"{g}/teams/t/channels/c/messages/delta").mock(return_value=httpx.Response(200, json={
        "@odata.deltaLink": "x", "value": [{"id": "1", "createdDateTime": "2026-06-09T12:39:00Z",
                                            "body": {"contentType": "text", "content": "hi"},
                                            "attachments": [{"contentType": "reference", "contentUrl": "https://sp/x"}]}]}))
    respx.get(url__regex=rf"{g}/shares/.*").mock(return_value=httpx.Response(403))
    [item], _ = GraphTeamsSource(graph, "t", "c", store).poll(None)
    assert item.attachments == [] and item.body == "hi"


@respx.mock
def test_slack_stub_reads_top_level_human_messages_after_cursor():
    history = respx.get("https://slack.com/api/conversations.history").mock(return_value=httpx.Response(200, json={
        "ok": True, "messages": [
            {"type": "message", "ts": "1781008800.000200", "user": "U1", "text": "FL-10428 status"},
            {"type": "message", "subtype": "channel_join", "ts": "1781008790.000100", "user": "U2"},
        ]}))
    items, cursor = SlackSource("xoxb-1", "C1").poll("1781008700.000000")
    assert history.calls.last.request.url.params["oldest"] == "1781008700.000000"
    assert [i.body for i in items] == ["FL-10428 status"] and cursor == "1781008800.000200"


@respx.mock
def test_salesforce_stub_queries_inbound_email_messages():
    query = respx.get("https://tpa.my.salesforce.com/services/data/v61.0/query").mock(
        return_value=httpx.Response(200, json={"records": [
            {"Id": "02s1", "CreatedDate": "2026-06-09T12:39:00.000+0000", "FromAddress": "Adjuster <A@Example.com>",
             "Subject": "Re: FL-10428", "TextBody": None, "HtmlBody": "<p>Payroll attached</p>",
             "Parent": {"CaseNumber": "00001042"}}]}))
    [item], cursor = SalesforceSource("https://tpa.my.salesforce.com", "sf-token").poll(None)
    soql = query.calls.last.request.url.params["q"]
    assert "Incoming = true" in soql and "CreatedDate > 1970-01-01T00:00:00Z" in soql
    assert item.body == "Payroll attached" and item.sender == "a@example.com" and item.thread_ref == "00001042"
    assert cursor == "2026-06-09T12:39:00Z"


@pytest.mark.parametrize("name", ["imap", "gmail", "graph_mail", "graph_teams", "slack", "salesforce"])
def test_credentialed_sources_refuse_to_start_without_settings(name, tmp_path):
    with pytest.raises(IntakeConfigError):
        registry.build(name, Settings(intake_attachment_dir=str(tmp_path), entra_tenant_id="", graph_mailbox=""))


def test_graph_falls_back_to_entra_app_registration(tmp_path):
    s = Settings(intake_attachment_dir=str(tmp_path), entra_tenant_id="t", entra_client_id="c",
                 entra_client_secret="s", graph_mailbox="intake@tpa.example")
    assert registry.build("graph_mail", s).graph.tenant_id == "t"


def test_unknown_source_name():
    with pytest.raises(ValueError):
        registry.build("fax", Settings())
