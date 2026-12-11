# Microsoft Entra ID (workbench sign-in)

Replaces the dev personas with real sign-in. Without it, `IDENTITY_PROVIDER=dev` issues dev sessions signed with `DEV_JWT_SECRET`.

**Status:** the settings exist in `packages/claims_core/config.py`. The Entra adapter (`claims_adapters/identity/entra.py`), the OIDC code-flow routes (`routes/auth.py`) and `deps.current_principal` arrive with the identity milestone. You can create the app registration now; sign-in works once that milestone merges. If the milestone changes a setting name or role value, its PR updates this guide.

## What the app registration is for

One registration, two uses at this revision:

1. **User sign-in** (OIDC authorization code flow) for adjusters, supervisors and department heads, with app roles mapped to workbench scope.
2. **Foundry calls** when `FOUNDRY_AUTH=entra`: the same client ID and secret request an app-only token for Cognitive Services ([foundry.md](foundry.md)).

Sharing one registration keeps setup short, but it means the workbench's sign-in secret also grants model access. Splitting them needs two more settings and a small code change in the Foundry adapter; it's recorded as open question 5 in `.fde/00-engagement.md` for the client's security team.

## 1. Register the app

An Entra admin (Application Administrator or higher) does this in the target tenant.

1. **Entra admin center → App registrations → New registration.** Name: `Claims Workbench (<environment>)`. Supported accounts: this organizational directory only.
2. **Authentication → Add a platform → Web.** Redirect URI: `http://localhost:8080/api/auth/entra/callback` for local; add the deployed URL per environment. It must match `ENTRA_REDIRECT_URI` exactly, including scheme and trailing path. Leave implicit grant off.
3. **Certificates & secrets → New client secret.** Short expiry (for example 90 days), and note the expiry date in `.fde/00b-access.md`. The value is shown once; put it straight into `.env` as `ENTRA_CLIENT_SECRET`.
4. **API permissions.** Microsoft Graph delegated `openid`, `profile`, `email` (and `User.Read` is added by default). No application permissions are needed for sign-in.
5. **Token configuration** (optional). Add the `groups` claim only if role mapping will use groups; app roles are preferred.

## 2. Define app roles

**App roles → Create app role**, allowed member types *Users/Groups*. Suggested values (the identity milestone confirms the final set):

| Display name | Value | Workbench role |
| --- | --- | --- |
| Claims adjuster | `Claims.Adjuster` | `adjuster` |
| Claims supervisor | `Claims.Supervisor` | `supervisor` |
| Claims department head | `Claims.DepartmentHead` | `department_head` |

Then **Enterprise applications → Claims Workbench → Users and groups** to assign people or groups to roles. Turn on *Assignment required* so unassigned users can't sign in.

## 3. Map roles to workbench scope

`ENTRA_ROLE_MAP` is JSON from app role value to the workbench scope (role, clients, team). Example from `.env.example`:

```json
{"Claims.Adjuster": {"role": "adjuster", "client_ids": ["client-sunbelt"], "team": "Southeast"}}
```

Authorization still runs server-side on every claim access (`claims_core/authz.py`): role, client, team and current assignment. The token only says who the user is and which role they hold.

## 4. Configure `.env`

```bash
IDENTITY_PROVIDER=entra
ENTRA_TENANT_ID=<directory (tenant) id>
ENTRA_CLIENT_ID=<application (client) id>
ENTRA_CLIENT_SECRET=<set directly in .env>
ENTRA_REDIRECT_URI=http://localhost:8080/api/auth/entra/callback
ENTRA_ROLE_MAP={"Claims.Adjuster":{"role":"adjuster","client_ids":["client-sunbelt"],"team":"Southeast"}}
```

Also replace `DEV_JWT_SECRET` (it signs workbench sessions) with a long random value.

## 5. Verify

```bash
docker compose up -d
curl -fsS localhost:8000/api/system      # "identity_provider": "entra"
```

Then sign in at http://localhost:8080 with an assigned test user. `AADSTS50011` means the redirect URI doesn't match; `AADSTS50105` means the user isn't assigned to the app.

## Related, but separate

- **Agent tooling:** the Microsoft MCP Server for IT Admins needs its own public-client registration (`ENTRA_MCP_CLIENT_ID`); see `docs/agent-tooling.md` on `cursor/agent-tooling-mcp-d239`. Don't reuse the workbench registration for it.
- **Graph intake** (shared mailbox, Teams channel) needs application permissions such as `Mail.Read` scoped by an application access policy; the intake milestone documents that.
