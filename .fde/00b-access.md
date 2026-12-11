# Access register

**Engagement:** Claims Workbench — Florida first-payment pilot
**Author:** FDE
**Date:** 2026-12-10
**Status:** draft
**Source revision:** claims-workspace@11ac6d3
**Confidence:** Every item below is `[unverified]` against a real tenant: nothing has been requested yet. Local equivalents are confirmed working.

Never record a secret, tenant ID, client ID or mailbox address here. Record where it lives and who owns it.

| # | Access | Needed for | Local stand-in | Owner | State | Lead time | Setup doc |
|---|---|---|---|---|---|---|---|
| 1 | Legacy claims system API (read, change feed, note write) | Everything live; write-back | `legacy-sim` | Client IT + vendor | not requested | Longest; vendor contract | `traces/legacy-sim.md` |
| 2 | Compliance-approved Florida replay set (de-identified) | Shadow pilot, evals | Elena fixtures (fictional) | Compliance | not requested | Weeks | — |
| 3 | Microsoft Foundry resource + `tier-small`, `tier-medium`, `tier-large`, `embed` deployments | Real extraction and drafting | Offline stub (`AI_PROVIDER=offline`) | Client Azure owner | not requested | Days (quota can be longer) | `docs/integrations/foundry.md` |
| 4 | Entra app registration for workbench sign-in, with app roles | Real users, authz | Dev personas (`IDENTITY_PROVIDER=dev`) | Entra admin | not requested | Days; admin consent | `docs/integrations/entra.md` |
| 5 | Data-plane role on Foundry for the workbench service principal (only with `FOUNDRY_AUTH=entra`) | Keyless Foundry calls | API key | Azure owner | not requested | Days | `docs/integrations/foundry.md` |
| 6 | Gmail API OAuth client + intake label | Gmail intake | Mailpit | Google Workspace admin | not requested | Days; consent screen | `docs/integrations/gmail.md` |
| 7 | Exchange shared mailbox / Teams channel via Graph | Graph intake (if used instead of Gmail) | Mailpit | Entra / Exchange admin | not requested | Days | — (intake milestone) |
| 8 | Entra app for the IT-admin MCP server (developer tooling) | Agent tooling only | — | Entra admin | not requested | Days | `docs/agent-tooling.md` on `cursor/agent-tooling-mcp-d239` |

## Critical path

Items 1 and 2 gate the shadow pilot and can't be compressed later; request them first. Items 3 and 4 gate a realistic demo on real models and real sign-in but have offline stand-ins. Items 6 and 7 are interchangeable: pick the channel the client actually uses (charter open question 4).
