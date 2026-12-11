# Agent tooling (MCP servers and skills)

`.cursor/mcp.json` wires five MCP servers into Cursor. No secret values live in the repo; each server reads credentials from your environment or signs you in with Entra ID.

| Server | What it controls | You need |
| --- | --- | --- |
| `docker` | Local stack through Docker's MCP Gateway (Docker CLI tool) | Docker Desktop 4.62+ with MCP Toolkit, or the `docker-mcp` CLI plugin; a profile named `claims-workbench` with the `docker` server added |
| `rabbitmq` | Broker queues, exchanges, DLQs (read-only by default) | `uv`; `CLAIMS_RABBITMQ_AMQP_URL` in your shell |
| `azure` | Azure resources, RBAC, quota, pricing, Foundry inference (read-only, selected namespaces) | Node 20+; `az login`; optionally `AZURE_SUBSCRIPTION_ID` |
| `foundry` | Foundry models, deployments, agents, evals (hosted, preview) | Entra sign-in; Reader (read) or Contributor (write) on the Foundry project |
| `entra` | Entra users, groups, app registrations via Microsoft Graph | An app registration in the tenant; `ENTRA_MCP_CLIENT_ID` in your shell |

One-time Docker setup:

```bash
docker mcp profile create --name claims-workbench
docker mcp profile server add claims-workbench --server catalog://mcp/docker-mcp-catalog/docker
```

Project skills live in `.cursor/skills/`: `claims-stack-docker`, `claims-rabbitmq-ops`, and `foundry-model-tiers` (tier design plus a reference Bicep file). For general Azure and Foundry workflows, install Microsoft's Azure plugin from the Cursor Marketplace instead of copying its skills here.

Nothing in this folder deploys to Azure on its own.
