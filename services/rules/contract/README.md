# Rules engine contract

The workbench talks to the rules engine only over HTTP. Any implementation (this Python one, or a
future Rust/Axum one) is a valid drop-in if it:

1. Serves the endpoints in [`openapi.json`](openapi.json): `POST /evaluate`, `POST /replay`,
   `POST /packs/validate`, `POST /packs/publish`, `GET /packs`, `GET /packs/{product_line}/{version}`,
   `GET /packs/{product_line}/{version}/verify`, `POST /packs/{product_line}/rollback`, `POST /gate`,
   `POST /sandbox/evaluate`, `POST /changesets`, `GET /changesets`, `GET /changesets/{id}`,
   `POST /changesets/{id}/approvals`, `GET /healthz`.
2. Accepts rule packs matching [`schemas/pack.schema.json`](schemas/pack.schema.json) (authored as YAML under
   `product-lines/<line>/rules/`), and returns evaluations matching
   [`schemas/evaluate-response.schema.json`](schemas/evaluate-response.schema.json).
3. Passes every fixture in [`fixtures/`](fixtures/): the `*.json` files through `/replay`, and the
   `packs/*.yaml` files through `/packs/validate` (each must be rejected with HTTP 422).
4. Produces the same `pack.sha256` (SHA-256 of the pack as canonical JSON: sorted keys, no whitespace,
   aliases as authored, dates ISO-8601) and the same `inputs_sha256` for the same request.

## Semantics a replacement must preserve

- **Scope matching.** A rule applies when each non-null `scope` field equals the request's jurisdiction
  (case-insensitive). Specificity: city (3) > county (2) > state (1) > product line (0).
- **Layering per `key`.** The most specific matching rule wins. If it has `mode: extend`, the next less
  specific rule for that key also applies, and so on until a `replace` rule. Rules cut off this way are
  reported in `trace` with `status: overridden` and `by`.
- **Chaining.** `rule_outcome: [key, expected]` is true when the first evaluated rule for `key` produced
  `expected`. Dependencies come from `depends_on` plus every `rule_outcome` reference. Packs with unknown
  references or cycles are rejected at validate/publish time. Rules evaluate in dependency order.
- **Inputs.** If a rule's `inputs.required` facts are missing, the rule's outcome is `insufficient_inputs`
  and the missing names are added to `needs`; its condition and calculator do not run.
- **Calculators** are named, pure functions (`fl_first_payment_due`, `waiting_week_payable`, `days_after`,
  `threshold`). A replacement must implement the same names with the same results. `days_after` takes an
  optional `holidays` list (local closures, such as a county calendar) that business-day counting skips. Reserved result keys
  `needs`, `labels`, `blockers` merge into the outcome; `outcome_from` names the result key used as the outcome.
- **Result summary.** `result` carries the primary rule's outcome and values (first rule with
  `primary: true`, else the first evaluated), plus needs/blockers/labels merged across all evaluated rules.
- **Publishing is by change set only.** `POST /changesets` runs the gate (below) and stores the change set;
  `POST /changesets/{id}/approvals` records the author's sign-off and a compliance approval from a
  different person; `POST /packs/publish {changeset_id}` re-runs the gate and publishes. Each call carries
  `X-Actor-Assertion`: a single-use HS256 JWT (`RULES_APPROVAL_SECRET`, audience `rules-service`, issuer
  `claims-workbench-api`) naming the user, role and action, and for reviews and publish the exact change-set
  `sha256`. There is no role header. A published `(product_line, pack_version)` is immutable (a database
  trigger refuses updates and deletes); its record is signed (HMAC-SHA256, `RULES_SIGNING_KEY`, checked by
  `/verify`) and carries `effective_from`, `effective_to`, the change set and both approvals. Publishing writes
  `rule_pack.published` to the workbench outbox in the same transaction.
- **Rollback** publishes an earlier version's rules as a new `pack_version` with a new `effective_from`,
  through the same gate and approvals. Nothing published is changed.
- **Pack selection.** The active pack for a product line is the published pack effective on `as_of`
  with the latest `effective_from`, then `pack_version`.

## Publish gate (`POST /gate`, and on every submit and publish)

Deterministic, no AI. Errors block publish; warnings go to reviewers.

| Check | Fails on |
| --- | --- |
| paths | files other than `product-lines/<line>/rules/*.yaml`, `.../workflows/<wf>/mapper.yaml`, `services/rules/contract/fixtures/*.json`; edits to another line's fixtures |
| schema | unknown keys (typos), pydantic errors, unknown calculators or args, unsupported operators, a changed rule that kept its `version`, an already published `pack_version`, a new jurisdiction rule without a citation |
| layering | two rules for one key at the same scope, more than one primary key in a jurisdiction, a rule that newly overrides another unless listed in `acknowledged_overrides` |
| chain | cycles, unknown references, `rule_outcome` waiting for an outcome no rule can produce (dead branch) |
| mapper | expressions outside the closed set, a rule input the card mapper doesn't produce |
| replay | any fixture for the line failing on the version it routes to (candidate if effective on `as_of`, else the published one) |
| coverage | a `then`/`else` branch or `rule_outcome` chain of a touched rule with no fixture (untouched gaps are warnings) |

The impact diff re-evaluates the de-identified evaluation log (last 30 days; identifying and free-text
facts are dropped at write time) and the fixtures with the pack in effect and with the candidate, and lists
changed outcomes and deadlines. `/gate` returns only counts for logged samples; full detail is on the
stored change set for reviewers.

## Swapping implementations

Run both engines side by side and replay the fixtures plus a sample of recorded production requests
against each (`POST /replay`); switch `RULES_BASE_URL` only when outputs match. See
`.fde/adr/0002-rules-engine-python-swappable.md`.

Regenerate `openapi.json` and the pack/request schemas after a model change:

```bash
cd services/rules && python -c "import json; from rules_engine.app import app; open('contract/openapi.json','w').write(json.dumps(app.openapi(), indent=2))"
```
