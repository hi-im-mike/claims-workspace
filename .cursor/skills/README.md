# Agent skills in this repo

Cursor loads every `<name>/SKILL.md` under this folder. There are three groups.

## Repo-specific skills (written for this repo)

| Skill | Use when |
| --- | --- |
| `claims-fde-workspace` | Reading or writing anything under `.fde/` (charter, ADRs, traces, runbooks), or choosing which FDE skill fits a milestone |
| `claims-controls-review` | Reviewing or writing any change that touches claims, documents, events, AI calls, tools or write-back |
| `claims-parallel-milestones` | Working on a milestone branch stacked on `cursor/claims-docker-stack-586b` that touches shared files (migrations, `events.py`, `config.py`, `app.py`, compose) |
| `claims-rule-packs` | Editing or reviewing a rule pack, a mapper, or rules-engine contract fixtures |
| `claims-integration-credentials` | Wiring Gmail, Entra ID or Foundry credentials into a local `.env`, or debugging why the stack still runs offline |

The agent-tooling branch (`cursor/agent-tooling-mcp-d239`) adds `claims-stack-docker`, `claims-rabbitmq-ops` and `foundry-model-tiers`. The skills above don't repeat them and link to them by name.

Product-line runtime skills (the prompts the workbench's own model calls use) live in `product-lines/**/skills/`, not here.

## Vendored FDE skills (third party, pinned)

45 skills plus `_shared/` from [rpraharaj/forward-deployed-engineer](https://github.com/rpraharaj/forward-deployed-engineer), copyright 2026 Rajesh Praharaj and FDE Skills contributors, MIT licensed. The license text is in [`LICENSE-fde-skills.txt`](LICENSE-fde-skills.txt).

- **Pinned commit:** `cfcd4be9e1c27777e05c9c7a3016eb7793ab64e4` (2026-12-10, "Install FDE evaluation dependencies in CI")
- **Installed with:** the upstream `scripts/install-skills.py`, unmodified copies
- **Packs:**

| Pack | Skills |
| --- | --- |
| `fde-core` | access-and-onboarding, adoption-plan, blast-radius, change-control-navigation, characterization-tests, context-strategy, delivery-plan, deploy-runbook, enablement-handoff, env-bootstrap, escalation-and-renegotiation, estimation, fde-orient, feasibility-probe, git-archaeology, handover-pack, incident-triage, knowledge-interview, nfr-baseline, nfr-validation, outcome-measurement, ownership-map, release-readiness, repo-recon, requirements-to-spec, safe-change, security-compliance-check, solution-design, stakeholder-brief, test-data-strategy, trace-the-flow, use-case-selection, verification-plan, workflow-discovery |
| `fde-ai` | agent-action-safety, ai-evaluation |
| `fde-data` | data-archaeology, data-pipeline-work, db-change-management |
| `fde-platform` | contract-design, cots-configuration, integration-adapter |
| `fde-operate` | ci-forensics, observability-gap, post-deploy-watch |

`fde-migration` and `fde-product` are left out: this engagement isn't a replatform or decommission, and there's no shared product to feed back into.

Don't edit vendored folders. Put repo-specific guidance in a `claims-*` skill instead, so a refresh stays a clean copy. Upstream notes that Cursor isn't one of its runtime-tested hosts; the skills are plain Agent Skills files and are read the same way as ours.

### Refreshing to a newer upstream commit

```bash
git clone https://github.com/rpraharaj/forward-deployed-engineer /tmp/fde
git -C /tmp/fde checkout <new-commit>
# Remove only the vendored folders (listed above) and _shared/, never the claims-* skills
python3 /tmp/fde/scripts/install-skills.py --dest .cursor/skills \
  --packs fde-core fde-ai fde-data fde-platform fde-operate
cp /tmp/fde/LICENSE .cursor/skills/LICENSE-fde-skills.txt
```

Then update the pinned commit above, review the diff like any other dependency bump, and check that `.fde/` artifacts still follow `_shared/workspace-conventions.md`. To confirm the copies are unmodified, run `diff -r /tmp/fde/<pack>/skills/<skill> .cursor/skills/<skill>` at the pinned commit.
