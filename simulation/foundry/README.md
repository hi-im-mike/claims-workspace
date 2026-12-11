# Registering personas as Azure AI Foundry agents (later)

Not deployed: Azure access is not set up yet. These are the steps for when it is.

Each `agents/<persona-id>.agent.json` is the request body for the Foundry Agent Service create-agent call:
`name` (`sim-<persona-id>`), `model` (the tier deployment, `tier-small` or `tier-medium`), `instructions` (the same
system prompt the local gateway path uses), `temperature`, `response_format`, empty `tools`, and `metadata`
(persona id/version, kind, role, channel, tier, `fictional_data_only`). Regenerate after editing personas:

```bash
python -m simulation foundry-export && python -m simulation foundry-check
```

## Prerequisites

1. A Foundry project in a non-production subscription, with deployments named `tier-small` and `tier-medium`
   (the same names the platform's AI gateway uses; see `.env.example`).
2. An identity with the **Azure AI User** role on the project (developer: `az login`; CI: a service principal or
   workload identity federation; no keys in the repo).
3. `pip install azure-ai-projects azure-identity` (not a platform dependency; install only where you deploy from).

## Deploy (idempotent by name)

```python
import json, pathlib
from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential

client = AIProjectClient(endpoint="https://<resource>.services.ai.azure.com/api/projects/<project>",
                         credential=DefaultAzureCredential())
existing = {a.name: a for a in client.agents.list_agents()}
for path in sorted(pathlib.Path("simulation/foundry/agents").glob("*.agent.json")):
    spec = json.loads(path.read_text())
    if spec["name"] in existing:
        client.agents.update_agent(existing[spec["name"]].id, **spec)
    else:
        client.agents.create_agent(**spec)
```

SDK method names have moved between `azure-ai-projects` preview releases; check them against the installed
version. The REST equivalent is `POST {project_endpoint}/assistants?api-version=<current>` with the same body.

## Using hosted personas

1. Verify in the Foundry playground: open `sim-<id>`, send a situation JSON like the one the runner builds
   (`{"turn": 0, "situation": {...}}`), and confirm the reply matches the JSON contract in the instructions.
2. Wire the runner: add a `foundry-agent` brain that creates a thread per persona session, posts the same payload,
   and reads the reply. The persona files stay the source of truth; Foundry is only the host.
3. Internal personas can later get the workbench's read-only tools by attaching the workbench MCP endpoint (`/mcp`)
   as an MCP tool, authorized with a scoped run token per step, instead of the runner calling `/api/tools`.
4. Keep tenancy separate: simulation agents live in a test project and only ever see fictional claims.
