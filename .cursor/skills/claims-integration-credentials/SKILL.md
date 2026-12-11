---
name: claims-integration-credentials
description: Wire Gmail, Microsoft Entra ID and Azure AI Foundry credentials into a local Claims Workbench .env without leaking them, and check which mode the stack is actually in. Use when a user wants to connect real Gmail intake, Entra sign-in or Foundry models, when /api/system still reports offline or dev, or when an integration returns 401/403.
---

# Integration credentials

Step-by-step setup lives in `docs/integrations/` (`gmail.md`, `entra.md`, `foundry.md`). This skill is the guardrail around using them.

## Rules

- Values go only in `.env` (gitignored) or the user's shell. Never in a tracked file, `.fde/`, a PR, a commit message or chat.
- Never ask the user to paste a secret into chat. Tell them which variable to set and let them edit `.env` themselves.
- Never print `.env`, `docker compose config` output or container environments. Check a variable is set with `grep -c '^FOUNDRY_API_KEY=.\+' .env`, not by echoing it.
- Creating Azure resources, app registrations, role assignments or Google Cloud projects needs the user's explicit go-ahead in this conversation, and usually their own account. Prepare the commands; let them run them.
- Use fictional claims only (the Elena scenarios) until compliance approves a replay set. Don't send real mail into a dev intake label.

## Is it actually connected?

```bash
curl -fsS localhost:8000/api/system
```

| Field | Offline value | Connected value | If it didn't change |
| --- | --- | --- | --- |
| `ai_mode` | `offline` | `foundry` | `AI_PROVIDER=foundry` and `FOUNDRY_ENDPOINT` both set? Restart the platform containers after editing `.env`. |
| `identity_provider` | `dev` | `entra` | `IDENTITY_PROVIDER=entra`. Needs the identity milestone's `claims_adapters/identity/entra.py`. |
| `intake_sources` | `["mailpit"]` | includes `gmail` | `INTAKE_SOURCES=mailpit,gmail`. Needs the intake milestone's Gmail adapter. |

The factory (`packages/claims_adapters/factory.py`) silently falls back to the offline AI stub when `FOUNDRY_ENDPOINT` is empty, so a typo looks like "working, but offline".

## Common failures

| Symptom | Likely cause |
| --- | --- |
| Foundry HTTP 401 with `FOUNDRY_AUTH=key` | Wrong key, or the resource has local auth disabled. Switch to `FOUNDRY_AUTH=entra`. |
| Foundry HTTP 401/403 with `FOUNDRY_AUTH=entra` | The Entra app's service principal lacks a data-plane role on the Foundry resource, or the tenant, client ID or secret is wrong. |
| Foundry HTTP 404 | Deployment name doesn't match `FOUNDRY_TIER_*`, or `FOUNDRY_API_STYLE` doesn't match the endpoint form. |
| `embedding size mismatch` | `EMBEDDING_DIM` differs from the deployment. It must be set before the first `migrate`; changing it later means a new database volume, which needs the user's approval. |
| Gmail `invalid_grant` | Refresh token revoked or expired. Consent screens in Testing status issue tokens that expire after 7 days. |
| Entra `AADSTS50011` | Redirect URI in the app registration doesn't exactly match `ENTRA_REDIRECT_URI`. |

`FOUNDRY_AUTH=entra` reuses `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID` and `ENTRA_CLIENT_SECRET` (client-credentials flow), the same app registration as workbench sign-in. See `docs/integrations/entra.md` for the role that app needs and the open question about splitting it.

For tier and model choice, use the `foundry-model-tiers` skill from the agent-tooling branch.
