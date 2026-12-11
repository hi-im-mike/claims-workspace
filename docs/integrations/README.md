# Integration setup

The stack runs with no credentials: the offline AI stub, dev personas and Mailpit stand in for Foundry, Entra ID and real mailboxes. These guides connect the real services one at a time.

| Integration | Guide | Turns on with | Code status at this revision |
| --- | --- | --- | --- |
| Microsoft Foundry (models) | [foundry.md](foundry.md) | `AI_PROVIDER=foundry` | Adapter exists (`claims_adapters/ai/foundry.py`); only tested against a mocked endpoint |
| Microsoft Entra ID (sign-in) | [entra.md](entra.md) | `IDENTITY_PROVIDER=entra` | Settings exist; adapter and login routes come with the identity milestone |
| Gmail (intake) | [gmail.md](gmail.md) | `INTAKE_SOURCES=mailpit,gmail` | Settings exist; adapter comes with the intake milestone |

Rules for all three:

- Secrets go in `.env` (gitignored) or your shell, never in a tracked file, a PR or chat. `.env.example` lists variable names only.
- Use fictional claims (the Elena scenarios) until compliance approves a replay set. Don't route real claim mail to a dev label or mailbox.
- After editing `.env`, recreate the platform containers (`docker compose up -d` re-reads `env_file`) and check `curl -fsS localhost:8000/api/system`.
- Record each access request in `.fde/00b-access.md` (state and owner, never values).

Developer tooling (MCP servers for Azure, Foundry and Entra administration) is separate and documented in `docs/agent-tooling.md` on the `cursor/agent-tooling-mcp-d239` branch.
