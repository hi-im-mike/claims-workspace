# Deploying the Foundry model tiers

How to create the Azure AI Foundry resource, the four model deployments the AI gateway uses, and (optionally) the simulation persona agents, using `foundry-tiers.bicep` in this folder. `SKILL.md` covers how the agent picks tiers; this file is the deploy runbook.

**Status (Dec 11, 2026):** nothing is deployed. `packages/claims_adapters/ai/foundry.py` has only been tested against a mocked endpoint, so treat the first live run as a test. Model names, versions and prices below are from the Dec 2026 proposal; check them against `az cognitiveservices model list` on the day.

## Files

| Path | What it is |
| --- | --- |
| `.cursor/skills/foundry-model-tiers/foundry-tiers.bicep` | Foundry account (kind `AIServices`, S0), one project, and the four deployments |
| `.cursor/skills/foundry-model-tiers/SKILL.md` | Tier-to-task mapping and how to change a tier |
| `packages/claims_adapters/ai/foundry.py` | The gateway adapter that calls the deployments |
| `docs/integrations/foundry.md` | `.env` wiring for the running stack |
| `simulation/foundry/agents/*.agent.json` | Persona agent definitions (see [Simulation persona agents](#simulation-persona-agents)) |

## Model tiers

The app never names a model. It asks the gateway for a tier, and the gateway maps the tier to a deployment name through `FOUNDRY_TIER_*`. Swapping a model is a new deployment plus an eval run, not a code change.

| Deployment | Model (version) | Default capacity (K tokens/min) | Used by the gateway for |
| --- | --- | --- | --- |
| `tier-small` | `gpt-6-luna` (2026-09-22) | 100 | Intake routing, document type tagging, page classification, sensitive-field tagging before indexing, query rewrite for retrieval. Most simulation personas. |
| `tier-medium` | `gpt-6.1-terra` (2026-10-26) | 100 | The default tier: evidence extraction with page citations, drafting the `append_claim_note` text. Simulation personas that need more judgement. |
| `tier-large` | `gpt-6.2-sol` (2026-11-17) | 30 | Escalation only (failed validation, contradictory evidence, about 10% of reviews), offline eval grading, rules authoring. Never chosen by the model or by document text. |
| `embed` | `text-embedding-3-small` (1) | 100 | Chunk and query embeddings for pgvector, 1536 dimensions. Index and query must use the same model. |

All deployments use the `DataZoneStandard` SKU, so inference stays in the US data zone. `GlobalStandard` is about 10% cheaper but can process requests anywhere; only switch (`-p skuName=GlobalStandard`) if data residency allows it.

If a model is short on quota or missing in the region: `gpt-5.6-luna` can stand in for small or medium, and `gpt-6.1-sol` for large. Running medium on a Luna model cuts the pilot inference bill by about two thirds (see [Cost](#cost)); decide after shadow-mode evals.

## Authentication modes

The gateway picks its provider from `.env`:

| Setting | Behaviour |
| --- | --- |
| `AI_PROVIDER=offline` (default) | Deterministic stub (`claims_adapters/ai/offline.py`). No Azure needed; the whole workflow, evals and Elena scenarios run on it. Use this for local development. |
| `AI_PROVIDER=foundry`, `FOUNDRY_AUTH=key` | Sends `api-key: $FOUNDRY_API_KEY`. Needs the account deployed with `disableLocalAuth=false`. Simplest for a demo. |
| `AI_PROVIDER=foundry`, `FOUNDRY_AUTH=entra` | Gets a client-credentials token for `https://cognitiveservices.azure.com/.default` using `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `ENTRA_CLIENT_SECRET` (the workbench app registration). Works with keys disabled, which is the Bicep default and what most enterprise tenants enforce. |

If `AI_PROVIDER=foundry` but `FOUNDRY_ENDPOINT` is empty, the factory silently falls back to the offline stub. `curl localhost:8000/api/system` shows which mode is live (`"ai_mode"`).

Plan: start with `key` for the demo, then move to `entra` and redeploy with `disableLocalAuth=true` (the default) once the role assignment below is in place.

## Secrets and roles

Deploy-time secrets, used only by whoever runs `az` (a person or CI). Store them as environment secrets; never commit, print or paste the values.

| Name | What to put in it |
| --- | --- |
| `AZURE_TENANT_ID` | The **Directory (tenant) ID** from the app registration's Overview page. Not the client ID. |
| `AZURE_CLIENT_ID` | The **Application (client) ID** of the deploying service principal. |
| `AZURE_CLIENT_SECRET` | The secret's **Value** (about 40 characters, often contains `~`), shown once when the secret is created. Not the "Secret ID", which is a GUID. |
| `AZURE_SUBSCRIPTION_ID` | The target subscription. |

Those two mix-ups give `AADSTS90002 tenant not found` and `AADSTS7000215 invalid client secret` respectively.

Roles for the deploying service principal:

| Role | Scope | Why |
| --- | --- | --- |
| `Contributor` | Subscription, or `rg-claims-workbench` if an owner creates the group first | Create the resource group, account, project and deployments |
| `Role Based Access Control Administrator` (or `User Access Administrator`) | The Foundry account or resource group | Only for the Entra follow-up: granting the workbench identity data-plane access |
| `Cognitive Services OpenAI User` | The Foundry account | Only if the same principal runs the Entra smoke test |
| `Azure AI User` | The Foundry project | Only for registering persona agents |

Runtime identity for `FOUNDRY_AUTH=entra`: the workbench app registration (`ENTRA_CLIENT_ID`) needs `Cognitive Services OpenAI User` on the account for `FOUNDRY_API_STYLE=azure_openai`, or `Cognitive Services User` for `inference`. It can be the same principal as the deployer, but keeping them separate means the running app can't create or delete resources.

## Deploy

Defaults: region `eastus`, resource group `rg-claims-workbench`, project `claims-workbench`, public endpoint. The account name becomes a globally unique subdomain (`<name>.openai.azure.com`), so add a short suffix.

### 1. Sign in

```bash
az login --service-principal -u "$AZURE_CLIENT_ID" -p "$AZURE_CLIENT_SECRET" --tenant "$AZURE_TENANT_ID" -o none
az account set --subscription "$AZURE_SUBSCRIPTION_ID"
az account show --query "{name:name, state:state}" -o table      # state must be Enabled

RG=rg-claims-workbench; LOC=eastus; PROJECT=claims-workbench
FOUNDRY=claims-workbench-$(openssl rand -hex 2)                   # keep this name; you need it later
```

### 2. Discover before creating anything

```bash
az provider register --namespace Microsoft.CognitiveServices --wait
az group list --query "[].{name:name, location:location}" -o table
az cognitiveservices account list --query "[].{name:name, rg:resourceGroup, kind:kind, location:location}" -o table

# Are the four models offered as Data Zone Standard here?
az cognitiveservices model list -l "$LOC" \
  --query "[?model.name=='gpt-6-luna' || model.name=='gpt-6.1-terra' || model.name=='gpt-6.2-sol' || model.name=='text-embedding-3-small'].{name:model.name, version:model.version, skus:join(',', model.skus[].name)}" -o table

# Quota left (limit minus current, in K tokens/min) per model
az cognitiveservices usage list -l "$LOC" --query "[?contains(name.value, 'DataZoneStandard')].{name:name.value, used:currentValue, limit:limit}" -o table
```

Go ahead when each model lists `DataZoneStandard` at the version in the tier table and has free quota for the capacity you'll request. If not:
- A newer version is listed: put it in the `tiers` override below and note it in `SKILL.md`.
- eastus is short: try `centralus`, `northcentralus`, `southcentralus`, `westus` or `westus3`, which offered all four as Data Zone Standard in Dec 2026. Avoid `eastus2`, which lacks `gpt-6.1-terra` and `gpt-6.2-sol`.
- Still short: use the stand-in models above, or file a quota request.

An existing Foundry account in the subscription can be reused: deploy into its resource group with `foundryName` set to its name. Bicep updates it in place, so read the what-if output carefully.

### 3. Choose capacity

Capacity is a rate limit drawn from regional quota, not a charge: Data Zone Standard bills per token only. Smaller values just leave quota for other projects. A single request larger than the per-minute limit is always rejected, and a medium-tier review is about 20K tokens in, so don't go much below 30. For a demo:

```bash
cat > /tmp/tiers.demo.json <<'EOF'
[
  { "name": "tier-small",  "model": "gpt-6-luna",             "version": "2026-09-22", "capacity": 50 },
  { "name": "tier-medium", "model": "gpt-6.1-terra",          "version": "2026-10-26", "capacity": 50 },
  { "name": "tier-large",  "model": "gpt-6.2-sol",            "version": "2026-11-17", "capacity": 30 },
  { "name": "embed",       "model": "text-embedding-3-small", "version": "1",          "capacity": 50 }
]
EOF
```

Leave out `-p tiers=@...` to use the template defaults (100/100/30/100), which are sized for the pilot.

### 4. Preview, then deploy

```bash
az group create -n "$RG" -l "$LOC" --tags app=claims-workbench env=demo -o none

PARAMS=(foundryName="$FOUNDRY" projectName="$PROJECT" location="$LOC" disableLocalAuth=false tiers=@/tmp/tiers.demo.json)
az deployment group what-if -g "$RG" -f .cursor/skills/foundry-model-tiers/foundry-tiers.bicep -p "${PARAMS[@]}"
az deployment group create  -g "$RG" -f .cursor/skills/foundry-model-tiers/foundry-tiers.bicep -p "${PARAMS[@]}" \
  --query properties.outputs -o json
```

`disableLocalAuth=false` turns on key auth. Drop it (default `true`) for an Entra-only account. The four deployments are created one at a time, which takes a few minutes. Check them with:

```bash
az cognitiveservices account deployment list -n "$FOUNDRY" -g "$RG" \
  --query "[].{name:name, model:properties.model.name, version:properties.model.version, sku:sku.name, capacity:sku.capacity, state:properties.provisioningState}" -o table
```

### 5. Entra follow-up (when moving to `FOUNDRY_AUTH=entra`)

```bash
SP_ID=$(az ad sp show --id <workbench-entra-client-id> --query id -o tsv)
az role assignment create --assignee-object-id "$SP_ID" --assignee-principal-type ServicePrincipal \
  --role "Cognitive Services OpenAI User" \
  --scope "$(az cognitiveservices account show -n "$FOUNDRY" -g "$RG" --query id -o tsv)"
```

Role assignments can take several minutes to apply. Once the Entra smoke test passes, redeploy without `disableLocalAuth=false` to turn keys off, and rotate both keys.

## Workbench configuration

Get the endpoint (the gateway's default `azure_openai` style uses the `openai.azure.com` host):

```bash
az cognitiveservices account show -n "$FOUNDRY" -g "$RG" --query "properties.endpoints" -o json
```

Then set in `.env` (gitignored) and recreate the containers with `docker compose up -d`:

```bash
AI_PROVIDER=foundry
FOUNDRY_ENDPOINT=https://<FOUNDRY>.openai.azure.com
FOUNDRY_API_STYLE=azure_openai
FOUNDRY_API_VERSION=2024-10-21
FOUNDRY_AUTH=key                     # entra later; then FOUNDRY_API_KEY can be blank
FOUNDRY_API_KEY=                     # paste key1 yourself, see below
FOUNDRY_TIER_SMALL=tier-small
FOUNDRY_TIER_MEDIUM=tier-medium
FOUNDRY_TIER_LARGE=tier-large
FOUNDRY_EMBEDDING_DEPLOYMENT=embed
EMBEDDING_DIM=1536                   # fixed into the schema at first migrate
```

Get the key straight into your editor or secret store, not chat or logs: `az cognitiveservices account keys list -n "$FOUNDRY" -g "$RG" --query key1 -o tsv`.

For `FOUNDRY_API_STYLE=inference`, use `https://<FOUNDRY>.services.ai.azure.com` instead (the Bicep `foundryEndpoint` output). The persona agents use the project endpoint (`projectEndpoint` output): `https://<FOUNDRY>.services.ai.azure.com/api/projects/claims-workbench`.

## Smoke tests

**Direct call, each deployment (key auth).** Expect HTTP 200 and a short reply from each chat tier, and 1536 from embeddings.

```bash
EP=https://$FOUNDRY.openai.azure.com; V=2024-10-21
KEY=$(az cognitiveservices account keys list -n "$FOUNDRY" -g "$RG" --query key1 -o tsv)
AUTH=(-H "api-key: $KEY")
# Entra instead: AUTH=(-H "Authorization: Bearer $(az account get-access-token --resource https://cognitiveservices.azure.com --query accessToken -o tsv)")

for d in tier-small tier-medium tier-large; do
  curl -sS "$EP/openai/deployments/$d/chat/completions?api-version=$V" "${AUTH[@]}" -H "Content-Type: application/json" \
    -d '{"messages":[{"role":"user","content":"Reply with the single word ok."}]}' \
    | python3 -c "import json,sys; d=json.load(sys.stdin); print('$d', d.get('model') or d, (d.get('choices') or [{}])[0].get('message',{}).get('content'))"
done

curl -sS "$EP/openai/deployments/embed/embeddings?api-version=$V" "${AUTH[@]}" -H "Content-Type: application/json" \
  -d '{"input":["smoke test"],"dimensions":1536}' \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print('embed', len(d['data'][0]['embedding']))"
unset KEY
```

**Through the gateway adapter**, which also checks the `.env` wiring and the request shape the app really sends (temperature 0, JSON-schema output):

```bash
docker compose run --rm api python -c "
from claims_core.ports import ChatMessage
from claims_adapters.factory import chat_model, embeddings
chat = chat_model(); print(type(chat).__name__)        # must print FoundryChat, not OfflineChat
for tier in ('small', 'medium', 'large'):
    print(tier, chat.complete([ChatMessage(role='user', content='Reply with the single word ok.')], task='smoke', tier=tier))
print('embed', len(embeddings().embed(['smoke test'])[0]))
"
```

Then run the end-to-end check from `docs/integrations/foundry.md`: `make reset && make scenario-continuous` should still give a provisional due date of Jun 15, with citations comparable to the offline run.

If a tier passes the direct call but fails through the adapter with HTTP 400, look at the request parameters first (some reasoning models reject a fixed `temperature`). For 401/403/404 and size-mismatch errors, see `.cursor/skills/claims-integration-credentials/SKILL.md`.

## Simulation persona agents

The Bicep doesn't create agents. The 13 personas in `simulation/personas/` run locally either on the offline brain or through the gateway (`make sim` with `--ai gateway`, which uses `tier-small`/`tier-medium` like everything else). So once the tiers are deployed, the simulation works with no extra Azure resources.

Hosting them as Foundry Agent Service agents is optional. Each `simulation/foundry/agents/<id>.agent.json` is a create-agent body named `sim-<id>`, with `model` set to `tier-small` (7 personas) or `tier-medium` (6). After the tiers exist:

1. Regenerate and check the definitions: `python -m simulation foundry-export && python -m simulation foundry-check`.
2. Grant the deploying identity `Azure AI User` on the project.
3. Run the idempotent create-or-update script in `simulation/foundry/README.md` against the `projectEndpoint` output.

Agents themselves have no standing cost; their turns are billed as tier tokens. Keep them in a non-production project with fictional claims only, which is how the definitions are tagged (`fictional_data_only`).

## Cost

The account, project, deployments and agents have no standing charge. Data Zone Standard bills only per token, so an idle demo costs nothing and capacity doesn't change the bill.

| Usage | Rough monthly cost |
| --- | --- |
| Demo: a few hundred reviews plus some simulation runs | under $15 |
| Pilot: 6,600 reviews (small about $15, medium $150–$220, large $65–$85, embeddings under $5) | $235–$325 |
| Pilot with medium on `gpt-6-luna` or `gpt-5.6-luna` | $60–$120 |

Per 1M tokens in/out at Data Zone US list prices: `gpt-6-luna` $0.11 / $0.55, `gpt-6.1-terra` $1.10 / $5.50, `gpt-6.2-sol` about $2.20 / $11, `text-embedding-3-small` about $0.02 in. Set a budget alert on the resource group if it lives longer than the demo:

```bash
az consumption budget create --budget-name claims-workbench-demo --amount 50 --time-grain monthly \
  --start-date "$(date +%Y-%m-01)" --end-date "$(date -d '+1 year' +%Y-%m-01)" --resource-group "$RG" --category cost
```

## Teardown

```bash
az group delete -n "$RG" --yes
az cognitiveservices account list-deleted -o table
az cognitiveservices account purge -l "$LOC" -g "$RG" -n "$FOUNDRY"
```

Deleted Cognitive Services accounts are soft-deleted and keep their name for 48 hours. Purge to reuse the name immediately.

## Maintenance

Check `az cognitiveservices account deployment list` and the Foundry model retirement schedule monthly. Known retirements: `gpt-6.1-terra` 2026-10-26 on Oct 26, 2027; `text-embedding-3-small` on Feb 9, 2028; `gpt-6-luna` on Mar 11, 2028. To change a tier, follow "Changing a tier" in `SKILL.md`.
