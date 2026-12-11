# Rules engine contract

The workbench talks to the rules engine only over HTTP. Any implementation (this Python one, or a
future Rust/Axum one) is a valid drop-in if it:

1. Serves the endpoints in [`openapi.json`](openapi.json): `POST /evaluate`, `POST /replay`,
   `POST /packs/validate`, `POST /packs/publish`, `GET /packs`, `GET /packs/{product_line}/{version}`, `GET /healthz`.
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
  `threshold`). A replacement must implement the same names with the same results. Reserved result keys
  `needs`, `labels`, `blockers` merge into the outcome; `outcome_from` names the result key used as the outcome.
- **Result summary.** `result` carries the primary rule's outcome and values (first rule with
  `primary: true`, else the first evaluated), plus needs/blockers/labels merged across all evaluated rules.
- **Publishing.** Requires `X-Role: compliance`. A published `(product_line, pack_version)` is immutable:
  republishing identical content is a no-op, different content is HTTP 409.
- **Pack selection.** The active pack for a product line is the published pack effective on `as_of`
  with the latest `effective_from`, then `pack_version`.

## Swapping implementations

Run both engines side by side and replay the fixtures plus a sample of recorded production requests
against each (`POST /replay`); switch `RULES_BASE_URL` only when outputs match. See
`.fde/adr/0002-rules-engine-python-swappable.md`.

Regenerate `openapi.json` and the pack/request schemas after a model change:

```bash
cd services/rules && python -c "import json; from rules_engine.app import app; open('contract/openapi.json','w').write(json.dumps(app.openapi(), indent=2))"
```
