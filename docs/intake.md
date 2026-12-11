# Intake gateway

`python -m intake_gateway` (compose service `intake`) polls every source named in `INTAKE_SOURCES`,
stores each new message in `intake_items`, classifies it, and routes it onto the event backbone.
`python -m intake_gateway --once` runs a single poll and classify pass and prints counts.

The stack runs fully offline. The default source is `mailpit`, which reads the local catch-all
mailbox (UI at http://localhost:8025, SMTP on port 1025). `make send-email` drops a demo message in.

## Flow

```
source.poll(cursor) ─> intake_items (status received) + intake.item.received + cursor   [one transaction]
classify:  claim reference verified in legacy ─> matched  ─> routed_to claim/<id>
           else small-tier model picks a card  ─> routed   ─> routed_to product_line/<id>
           else (or several claims, or low confidence) ─> triage
           ─> intake_items updated + intake.item.classified                              [one transaction]
supervisor POST /api/intake/{id}/route ─> matched|routed (classification "manual") + intake.item.classified
```

- **Idempotent.** The `intake_id` is derived from `source` + `external_id`, and `(source, external_id)` is
  unique. The cursor commits together with the items, so a crash re-reads the same window and nothing
  duplicates.
- **Message text is evidence.** The model only sees the subject and body as quoted JSON context, under
  the shared `system_policy` prompt. Its answer can only name a product line from the loaded cards
  (`intake_keywords` in `card.yaml`). A claim is matched only by a claim ID that the legacy system
  confirms, never by the model.
- **Legacy outage.** The item stays `received` (`attempts`, `last_error`) and is retried on the next
  pass. After 5 failures it goes to triage.
- **Attachments** are saved content-addressed under `INTAKE_ATTACHMENT_DIR`
  (`<source>/<sha[:2]>/<sha>-<name>`, sanitized names, 25 MB cap). The API exposes the filename, type and size, never the path.
- A gateway only classifies items from its own enabled sources.

### Events

| Event | `subject_ref` | Payload (references only) |
| --- | --- | --- |
| `intake.item.received` | `intake/<intake_id>` | `intake_id`, `source`, `attachment_count` |
| `intake.item.classified` | `claim/<claim_id>` when matched, else `intake/<intake_id>` | `intake_id`, `source`, `status` (`matched`, `routed`, `triage`), `product_line`, `matched_claim_id`, `classification` (`claim_reference`, `model`, `manual`, `none`), `confidence`, `routed_to` |

`correlation_id` is the `intake_id` for both. Claim-scoped consumers such as the card stream and the orchestrator see a
matched item through `claim/<id>`. Intake does not write documents into the legacy system. Attaching a matched
item to the claim is a later, human-confirmed step.

### API (`/api/intake`, needs a session from `workbench_api.deps.current_principal`)

| Route | Who |
| --- | --- |
| `GET /api/intake?status=&source=&limit=` | Matched items: anyone with access to the claim (`authz.can_access_claim`). Unmatched items: supervisors and platform users, narrowed by their product lines. |
| `GET /api/intake/{id}` | The same rule. Includes the body. Hidden items return 404. |
| `GET /api/intake/sources` | Supervisor or platform. Shows the last poll time and status counts per enabled source. |
| `POST /api/intake/{id}/route` `{"claim_id"}` or `{"product_line"}` | Supervisor or platform. Routing to a claim also needs access to that claim. |

## Sources

| `INTAKE_SOURCES` name | What it reads | Cursor | Status |
| --- | --- | --- | --- |
| `mailpit` | Local Mailpit over its REST API (Mailpit has no IMAP server) | newest `Created` timestamp plus the IDs that share it | default, tested live in the stack |
| `imap` | Any IMAP mailbox, read-only (`BODY.PEEK`) | `UIDVALIDITY:last UID` | mock-tested |
| `gmail` | Gmail API messages carrying `GMAIL_LABEL` | Gmail `historyId` | mock-tested |
| `graph_mail` | Exchange Online shared mailbox through Microsoft Graph, app-only | delta link | mock-tested |
| `graph_teams` | Top-level posts in one Teams channel through Graph, app-only | delta link | mock-tested |
| `slack` | Top-level messages in one channel, text only | message `ts` | stub, mock-tested |
| `salesforce` | Inbound `EmailMessage` rows (Email-to-Case), text only | `CreatedDate` | stub, mock-tested |

Every mail source (Mailpit, IMAP, Gmail `format=raw`, Graph `$value`) goes through one MIME parser, so
bodies, attachments and thread references behave the same everywhere. A source with missing settings
fails at startup with the names of the settings it needs. The gateway logs that source as disabled and
keeps running the others.

### Gmail

1. In Google Cloud, create a project and enable the Gmail API. Under OAuth consent, add the
   `https://www.googleapis.com/auth/gmail.readonly` scope. For Workspace, use an internal app.
2. Create an OAuth client of type "Desktop app" and note its client ID and secret.
3. Get a refresh token for the intake mailbox once, for example with Google's OAuth Playground
   (gear icon, "Use your own OAuth credentials", scope above, then exchange the code for tokens).
4. In Gmail, create the label (default `claims-intake`) and a filter that applies it to intake mail.
5. Set the variables and restart intake:
   ```
   INTAKE_SOURCES=mailpit,gmail
   GMAIL_CLIENT_ID=...  GMAIL_CLIENT_SECRET=...  GMAIL_REFRESH_TOKEN=...  GMAIL_LABEL=claims-intake
   ```
   The first poll reads the newest `GMAIL_BACKFILL` labelled messages. Later polls read the History API.
   A message labelled after it arrived is picked up too. An expired `historyId` falls back to a fresh listing.

### Microsoft Graph (mail and Teams)

1. In Entra ID, open App registrations and create a new single-tenant registration. You can reuse the
   workbench registration (`ENTRA_*`), or set `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID` and `GRAPH_CLIENT_SECRET` for a separate one.
2. Under API permissions, add Microsoft Graph application permissions and grant admin consent:
   - mail: `Mail.Read`
   - Teams: `ChannelMessage.Read.All`, which is a protected API (Microsoft may require the
     [protected API request form](https://learn.microsoft.com/en-us/graph/teams-protected-apis)),
     and `Files.Read.All` to download files shared in posts.
3. Limit mail access to the intake mailbox. Application `Mail.Read` covers every mailbox until you add a
   restriction. In Exchange Online PowerShell:
   ```powershell
   New-DistributionGroup -Name "Claims Intake Graph" -Type Security -Members claims-intake@tpa.example
   New-ApplicationAccessPolicy -AppId <client-id> -PolicyScopeGroupId "Claims Intake Graph" `
     -AccessRight RestrictAccess -Description "Claims intake gateway"
   Test-ApplicationAccessPolicy -AppId <client-id> -Identity claims-intake@tpa.example
   ```
4. Set the variables:
   ```
   INTAKE_SOURCES=mailpit,graph_mail,graph_teams
   GRAPH_MAILBOX=claims-intake@tpa.example   GRAPH_MAIL_FOLDER=inbox   GRAPH_MAIL_SINCE=2026-06-01T00:00:00Z
   GRAPH_TEAM_ID=<team group id>             GRAPH_CHANNEL_ID=19:...@thread.tacv2
   ```
   Find the team and channel IDs with "Get link to channel" in Teams. The URL carries both.
   Teams replies are not part of the channel delta and are not read. System messages and deleted posts are skipped.
   A shared file that can't be downloaded is left out of the item, and the post is still stored.

### IMAP, Slack, Salesforce

- IMAP: `IMAP_HOST`, `IMAP_PORT` (993, TLS), `IMAP_USER`, `IMAP_PASSWORD` (an app password where the
  provider requires one), `IMAP_FOLDER`. Messages are never flagged or moved.
- Slack (stub): a bot token with `channels:history` (or `groups:history`), invited to `SLACK_CHANNEL_ID`.
  Files and thread replies are not read.
- Salesforce (stub): `SALESFORCE_INSTANCE_URL` and a `SALESFORCE_ACCESS_TOKEN` from a connected app.
  Token refresh and attachment download are not implemented.

## Verification without credentials

- `tests/test_intake_adapters.py`: every adapter against mocked provider HTTP (respx) or a fake IMAP
  connection. Covers paging, cursors, token caching, label, delta and history handling, and attachment storage.
- `tests/test_intake_classify.py`: the routing decisions, including injection text and invalid model answers.
- `tests/test_intake_gateway.py`: idempotent ingest, events, outage retry, and API scoping and manual routing
  (needs the database).
- `tests/test_intake_stack.py`: a real email with a PDF attachment through Mailpit and the running gateway, then
  to RabbitMQ (needs the stack).

Gmail and Graph have not been run against real tenants, because no credentials were available.
