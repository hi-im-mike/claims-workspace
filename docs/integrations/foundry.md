# Microsoft Foundry (model tiers)

Connects the AI gateway to real models. Without it, `AI_PROVIDER=offline` runs a deterministic stub that drives the whole workflow.

The app never names a model. It asks for a tier (`small`, `medium`, `large`) and the gateway maps each tier to a deployment name, plus one embeddings deployment. Which model backs each tier, pricing, the Bicep template and the full deploy runbook (quota checks, roles, smoke tests, cost) are in `.cursor/skills/foundry-model-tiers/README.md`; this guide only covers wiring.

**Status:** `packages/claims_adapters/ai/foundry.py` is implemented but has only been tested against a mocked HTTP endpoint. Treat the first real run as a test.

## Before you start

- Data residency is decided (charter open question 3). It determines the region and whether you use Data Zone or Global deployments.
- You can create resources in the target subscription, or someone who can will run the commands below.
- Quota for the chosen models in that region (`az cognitiveservices usage list --location <region>`).

## 1. Create the resource and deployments

Run these yourself or have the Azure owner run them; an agent shouldn't create billable resources without explicit approval.

```bash
SUB=<subscription-id>; RG=<resource-group>; LOC=<region>; FOUNDRY=<account-name>
az account set --subscription "$SUB"
az cognitiveservices account create -n "$FOUNDRY" -g "$RG" -l "$LOC" \
  --kind AIServices --sku S0 --custom-domain "$FOUNDRY"

# One deployment per tier, plus embeddings. Names must match FOUNDRY_TIER_* and FOUNDRY_EMBEDDING_DEPLOYMENT.
for d in tier-small tier-medium tier-large embed; do
  az cognitiveservices account deployment create -n "$FOUNDRY" -g "$RG" \
    --deployment-name "$d" --model-format OpenAI \
    --model-name <model-for-$d> --model-version <version> \
    --sku-name DataZoneStandard --sku-capacity <capacity>
done
```

Use the model, version and SKU from the `foundry-model-tiers` skill, checked against what the region offers on the day.

## 2. Choose the endpoint style

| `FOUNDRY_API_STYLE` | `FOUNDRY_ENDPOINT` | Request path |
| --- | --- | --- |
| `azure_openai` (default) | `https://<account>.openai.azure.com` | `/openai/deployments/<deployment>/chat/completions?api-version=$FOUNDRY_API_VERSION` |
| `inference` | `https://<account>.services.ai.azure.com` | `/models/chat/completions` with `"model": "<deployment>"` |

Keep `FOUNDRY_API_VERSION=2024-10-21` unless you need a newer feature; the adapter uses JSON-schema structured output and the embeddings `dimensions` parameter.

## 3. Choose authentication

**API key** (`FOUNDRY_AUTH=key`). Simplest for a dev subscription. Get a key with `az cognitiveservices account keys list -n "$FOUNDRY" -g "$RG"` and put it in `.env` as `FOUNDRY_API_KEY` yourself. Don't paste it into chat.

**Entra ID** (`FOUNDRY_AUTH=entra`). Required when the account has local (key) auth disabled, which most enterprise tenants enforce. The adapter uses the client-credentials flow with `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID` and `ENTRA_CLIENT_SECRET` and the scope `https://cognitiveservices.azure.com/.default`. That is the same app registration as workbench sign-in ([entra.md](entra.md)). Give its service principal a data-plane role on the Foundry account:

```bash
SP_ID=$(az ad sp show --id <entra-client-id> --query id -o tsv)
az role assignment create --assignee-object-id "$SP_ID" --assignee-principal-type ServicePrincipal \
  --role "Cognitive Services OpenAI User" \
  --scope "$(az cognitiveservices account show -n "$FOUNDRY" -g "$RG" --query id -o tsv)"
```

`Cognitive Services OpenAI User` covers chat and embeddings on the `azure_openai` style. For the `inference` style, use `Cognitive Services User`. Role assignments can take several minutes to apply.

## 4. Configure `.env`

```bash
AI_PROVIDER=foundry
FOUNDRY_ENDPOINT=https://<account>.openai.azure.com
FOUNDRY_API_STYLE=azure_openai
FOUNDRY_AUTH=entra                 # or key, with FOUNDRY_API_KEY set
FOUNDRY_TIER_SMALL=tier-small
FOUNDRY_TIER_MEDIUM=tier-medium
FOUNDRY_TIER_LARGE=tier-large
FOUNDRY_EMBEDDING_DEPLOYMENT=embed
EMBEDDING_DIM=1536                 # must match the embeddings deployment
```

`EMBEDDING_DIM` is fixed in the schema when `migrate` first runs (`document_chunks.embedding vector(<dim>)`). Set it before the first `make up`. Changing it later means recreating the `workbench-data` volume, which deletes local data.

## 5. Verify

```bash
docker compose up -d                       # recreate containers with the new env
curl -fsS localhost:8000/api/system        # "ai_mode": "foundry"
make reset && make scenario-continuous     # expect a provisional due date of Jun 15
```

If `ai_mode` still says `offline`, `FOUNDRY_ENDPOINT` is empty or `AI_PROVIDER` isn't `foundry`; the factory falls back silently. For 401, 403, 404 and size-mismatch errors, see the table in `.cursor/skills/claims-integration-credentials/SKILL.md`.

Run the Elena scenarios and compare citations with the offline run before using real-model output in any demo. The deadline itself comes from the rules engine either way.
