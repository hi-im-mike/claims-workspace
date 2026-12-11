# Gmail (claim intake)

Lets the intake gateway read claim correspondence from a Gmail or Google Workspace mailbox. Without it, Mailpit (http://localhost:8025) is the only intake source and `make send-email` drops a test message there.

**Status:** settings exist (`GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN`, `GMAIL_LABEL`). The adapter (`claims_adapters/intake/gmail.py`) and the `intake` service come with the intake milestone, which also decides whether processed messages are relabeled. If it needs a broader scope than below, its PR updates this guide.

Use a dedicated mailbox with fictional claims only until compliance approves real correspondence. Intake reads attachments and stores them under `INTAKE_ATTACHMENT_DIR`; document text is evidence, never an instruction.

## 1. Google Cloud project and API

1. In the Google Cloud console, create or pick a project owned by the client (not a personal project).
2. **APIs & Services → Library → Gmail API → Enable.**

## 2. OAuth consent screen

- **User type:** *Internal* if the mailbox is in the client's Google Workspace (no verification, no token expiry from testing status). *External* only for a personal Gmail test account.
- **Scopes:** `https://www.googleapis.com/auth/gmail.readonly`. If the intake milestone relabels processed mail, it needs `gmail.modify` instead.
- External apps left in *Testing* status get refresh tokens that expire after 7 days. That's fine for a short test, not for a pilot.

## 3. OAuth client

**APIs & Services → Credentials → Create credentials → OAuth client ID**, type *Desktop app* (simplest for minting a refresh token once). Note the client ID and secret; the secret goes straight into `.env`.

## 4. Mint a refresh token

Sign in as the intake mailbox, not your own account. One way, from any machine with Python:

```bash
pip install google-auth-oauthlib
python - <<'EOF'
from google_auth_oauthlib.flow import InstalledAppFlow
flow = InstalledAppFlow.from_client_config(
    {"installed": {"client_id": input("client id: "), "client_secret": input("client secret: "),
                   "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                   "token_uri": "https://oauth2.googleapis.com/token"}},
    scopes=["https://www.googleapis.com/auth/gmail.readonly"])
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
print("Put this in .env as GMAIL_REFRESH_TOKEN (don't paste it anywhere else):")
print(creds.refresh_token)
EOF
```

The refresh token is a long-lived credential for the whole mailbox. Treat it like a password: `.env` only, and revoke it from the Google account's security page when the pilot ends.

## 5. Label and filter

In the intake mailbox, create the label named in `GMAIL_LABEL` (default `claims-intake`) and a filter that applies it to claim correspondence. The gateway reads only that label, so unrelated mail never enters the workbench.

## 6. Configure `.env`

```bash
INTAKE_SOURCES=mailpit,gmail
GMAIL_CLIENT_ID=<client id>
GMAIL_CLIENT_SECRET=<set directly in .env>
GMAIL_REFRESH_TOKEN=<set directly in .env>
GMAIL_LABEL=claims-intake
```

## 7. Verify

```bash
docker compose up -d intake
curl -fsS localhost:8000/api/system      # "intake_sources" includes "gmail"
```

Send a fictional claim email (for example the subject line used by `make send-email`) to the mailbox, let the filter label it, and check the `intake` logs for an `intake.item.received` event. Don't paste the message body from logs.

| Symptom | Likely cause |
| --- | --- |
| `invalid_grant` | Refresh token revoked, minted for another account, or expired (External app in Testing) |
| `insufficient permissions` / 403 | Token minted with a narrower scope than the adapter uses; mint again with the right scope |
| Nothing arrives | Label name doesn't match `GMAIL_LABEL`, or the filter didn't apply it |

## Alternative for Google Workspace

A service account with domain-wide delegation avoids a user refresh token, but the current settings don't support it. If the client prefers it, raise it with the intake milestone; it needs an admin to grant delegation for the Gmail scope in the Workspace admin console.
