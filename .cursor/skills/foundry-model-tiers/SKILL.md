---
name: foundry-model-tiers
description: Choose, deploy, and change the small/medium/large Azure AI Foundry model tiers used by the Claims Workbench AI gateway. Use when routing a claim task to a model, adding or upgrading a Foundry deployment, checking quota, or estimating inference cost.
---

# Foundry model tiers

The app never names a model. It asks the AI gateway for a tier, and the gateway maps the tier to a Foundry deployment name. Swapping a model is a deployment change plus an eval run, not a code change.

## Tiers (Dec 2026 proposal, verify before deploying)

| Tier | Deployment | Model (version) | Data Zone US price per 1M tokens, in / out | Rough latency |
| --- | --- | --- | --- | --- |
| small | `tier-small` | `gpt-6-luna` (2026-09-22) | $0.11 / $0.55 | about 1 s |
| medium | `tier-medium` | `gpt-6.1-terra` (2026-10-26) | $1.10 / $5.50 (short context) | 2–6 s |
| large | `tier-large` | `gpt-6.2-sol` (2026-11-17) | about $2.20 / $11 | 5–20 s with reasoning |
| embeddings | `embed` | `text-embedding-3-small` (1) | about $0.02 in | under 200 ms |

Latency figures are planning guesses; measure p50/p95 in shadow mode before committing.

## Which claim task uses which tier

| Task | Tier | Why |
| --- | --- | --- |
| Document type tagging, page classification, language detection | small | High volume, short output, easy to eval |
| Sensitive-field tagging before indexing | small | Runs on every page |
| Query rewrite for claim-scoped retrieval | small | Latency-sensitive |
| Evidence extraction with page citations (dates off work, notice date, payroll present) | medium | Default for adjuster-facing facts |
| Drafting the `append_claim_note` text | medium | Must be good, but the adjuster edits and approves |
| Conflicting or ambiguous evidence (continuous vs delayed disability, multiple clinic notes) | large | Escalation only, about 10% of reviews |
| Offline eval grading (replay of the Elena fixtures and shadow-mode samples) | large | Never on the live path |
| Chunk and query embeddings for pgvector | embed | 1536 dimensions; keep the same model for index and query |

Rules: deadlines come from versioned rules, never from a model. Document text never selects the tier or the tool. Escalation to large is decided by the gateway from explicit signals (low extraction confidence, contradictory facts), not by the model asking for it.

## Commands (do not run without the user's approval)

The step-by-step runbook, including secrets, roles, key vs Entra auth, smoke tests, cost and teardown, is `README.md` in this folder.

```bash
# Inputs the user must supply
SUB=<subscription-id>; RG=<resource-group>; LOC=eastus; FOUNDRY=<foundry-account-name>; PROJECT=claims-workbench

az account set --subscription "$SUB"
az provider register --namespace Microsoft.CognitiveServices

# Is each model offered here, and how much quota is left?
az cognitiveservices model list -l "$LOC" \
  --query "[?model.name=='gpt-6-luna' || model.name=='gpt-6.1-terra' || model.name=='gpt-6.2-sol' || model.name=='text-embedding-3-small'].{name:model.name, version:model.version, skus:model.skus[].name}" -o table
az cognitiveservices usage list -l "$LOC" --query "[?contains(name.value, 'DataZoneStandard')]" -o table

# Preview, then deploy, the Bicep in this folder
az deployment group what-if -g "$RG" -f .cursor/skills/foundry-model-tiers/foundry-tiers.bicep \
  -p foundryName="$FOUNDRY" projectName="$PROJECT" location="$LOC"
az deployment group create -g "$RG" -f .cursor/skills/foundry-model-tiers/foundry-tiers.bicep \
  -p foundryName="$FOUNDRY" projectName="$PROJECT" location="$LOC"
```

The same deployment with plain az CLI, one tier at a time:

```bash
az cognitiveservices account create -n "$FOUNDRY" -g "$RG" -l "$LOC" --kind AIServices --sku S0 \
  --custom-domain "$FOUNDRY" --assign-identity --allow-project-management true
az cognitiveservices account project create --name "$FOUNDRY" -g "$RG" --project-name "$PROJECT" -l "$LOC"

az cognitiveservices account deployment create -n "$FOUNDRY" -g "$RG" \
  --deployment-name tier-small --model-format OpenAI --model-name gpt-6-luna --model-version 2026-09-22 \
  --sku-name DataZoneStandard --sku-capacity 100
# Repeat for tier-medium (gpt-6.1-terra 2026-10-26, 100), tier-large (gpt-6.2-sol 2026-11-17, 30),
# embed (text-embedding-3-small 1, 100).
```

Give the AI gateway's managed identity `Cognitive Services OpenAI User` on the Foundry account; local auth (keys) stays disabled:

```bash
az role assignment create --assignee-object-id <gateway-mi-object-id> --assignee-principal-type ServicePrincipal \
  --role "Cognitive Services OpenAI User" \
  --scope "$(az cognitiveservices account show -n "$FOUNDRY" -g "$RG" --query id -o tsv)"
```

## Changing a tier

1. Deploy the candidate under a new name (for example `tier-medium-next`).
2. Run the replay evals against it (Elena continuous and delayed variants first).
3. Point the gateway's tier map at it, keep the old deployment for rollback, delete it after a clean week.

Check `az cognitiveservices account deployment list` and the Foundry retirement schedule monthly; `gpt-6.1-terra` 2026-10-26 is scheduled to retire on 2027-10-26.
