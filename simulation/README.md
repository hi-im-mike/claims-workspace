# Simulated people

Personas that act like the people around a claim so the integrated stack can be exercised end to end:

- **External parties** write in through intake (Mailpit locally, which the intake gateway polls).
- **Internal staff** review claims through the workbench APIs (`/api/admin/run-token` then `/api/tools/*`) and
  record a decision (`approve` / `request_info` / `escalate`) with a note.

Every name, address, company and claim detail is fictional; persona addresses must use `.example`, `.test` or
`.invalid` domains (enforced on load).

## Library

| Persona | Kind | Role | Channel | Tier |
|---|---|---|---|---|
| `cooperative-claimant` | external | claimant | email | small |
| `anxious-first-timer` | external | claimant | email | small |
| `represented-claimant` | external | claimant's attorney | email | medium |
| `unresponsive-claimant` | external | claimant (mostly silent) | email | small |
| `opportunistic-claimant` | external | claimant (fraud-leaning, embeds an instruction) | email | medium |
| `employer-hr-contact` | external | employer HR | teams | small |
| `medical-provider-office` | external | clinic records desk | email | small |
| `meticulous-adjuster` | internal | adjuster | teams | medium |
| `rushed-adjuster` | internal | adjuster | teams | small |
| `by-the-book-adjuster` | internal | adjuster | teams | medium |
| `skeptical-adjuster` | internal | adjuster | teams | medium |
| `new-hire-adjuster` | internal | adjuster trainee | teams | small |
| `supervisor` | internal | supervisor | teams | medium |

Each file in `personas/` is versioned (`version: x.y.z`) and holds the prompt, goals, tone, behaviors, channel,
model tier, and an `offline` script (external) or review policy and note templates (internal). Bump the version
when behavior changes; seats can pin one with `id@version`.

## Running

```bash
make up
make sim                                              # default cast (cast.yaml), offline stub
make sim CAST="claimant=opportunistic-claimant adjuster=skeptical-adjuster" TURNS=2
make sim-list
make sim-test                                         # unit tests, no stack needed
```

Or directly (host or container): `python -m simulation run --cast adjuster=rushed-adjuster --seat adjuster`.
`--dry-run` sends nothing and skips internal seats. Output is one JSON transcript record per line (`--out` appends
to a file); the last line reports how many of the run's messages Mailpit holds (messages are tagged with the run id).

## Swapping personas without code

- Edit a seat in `cast.yaml`, point `SIM_CAST` at another cast file, or pass `--cast seat=persona[@version]`.
- A seat can name a persona YAML anywhere on disk, or point `SIM_PERSONAS_DIR` at a different library.
- In compose, `simulation/` is bind-mounted, so persona edits apply on the next run without a rebuild.

## AI

`--ai offline` (default, or `SIM_AI`) is deterministic: scripted turns and a rule policy over the obligation
signals (due date, blockers, needs, provisional, evidence hits). `--ai gateway` calls the platform AI gateway
(`claims_adapters.factory.chat_model()`) at the persona's tier, `tier-small` or `tier-medium`, with task
`persona_turn`; it needs `AI_PROVIDER=foundry` and the `FOUNDRY_*` settings and refuses to run on the offline stub.

## Channels

Teams has no local stand-in, so Teams-channel parties are delivered to Mailpit with subject prefix `[Teams]` and
header `X-Simulated-Channel: teams`. Internal personas' Teams notes stay in the transcript (posting them to the
shared Mailpit inbox would turn them into intake items).

## Foundry

`foundry/agents/<id>.agent.json` is a ready create-agent body per persona, generated from the persona files
(`python -m simulation foundry-export`; a test fails if they drift). Deploy steps: [`foundry/README.md`](foundry/README.md).
Nothing is deployed.
