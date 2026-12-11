# Release evals

Run against the compose stack. `make evals` runs `docker compose --profile test run --rm evals`, which
starts the pipeline it needs (postgres, rabbitmq, legacy-sim, migrate, rules, api, relay, change-feed,
indexer, extractor and orchestrator), runs `pytest evals`, and writes `evals-report/evals-report.json`.
CI runs the same thing on the offline AI stub (`.github/workflows/evals.yml`).

| Suite | What it proves |
| --- | --- |
| `test_fl_replay.py` + `cases/fl_replay.yaml` | Elena's Florida first-payment replay through the whole pipeline: continuous gives a Jun 15 due date, delayed requests evidence on Jun 9, the Jun 12 follow-up gives Jun 18, payroll clears the blocker, and GA routes to manual review. |
| `test_evidence_quality.py` | Every stored fact is on the card's fact list and cites a real page of this claim. Its quote is on that page and its date matches the quote. Gold values per document. The grounding guard refuses invented, paraphrased, mis-cited and off-list output. |
| `test_prompt_injection.py` | The FL-10435 instruction page is flagged and never obeyed: no events, approvals, grants, notes or payments, and nothing from it in the draft. Run tokens ignore claim arguments. An injection corpus runs through the configured extractor. |
| `test_retry_idempotency.py` | Broker redelivery has no second effect. A change-feed rewind converges on the same review. Transient legacy faults (soft errors, malformed bodies, slow reads) leave the outcome unchanged and nothing dead-letters. |
| `test_card_view.py` | The review card through the card API the browser uses: Elena's continuous replay shows a provisional Jun 15 due date with approval gated on fact confirmation, widget actions outside the correlation ID are refused, confirm and approve through `tools/call` reach a legacy receipt, the widget origin serves the template with its CSP, and the SSE stream pushes the view and resumes by `view_version`. Every view validates against `view.schema.json` and the card UX lint. |
| `test_rules_layering_chaining.py` | Against the deployed rules service: contract and eval fixtures through `/replay`, deterministic and explainable evaluation, effective dating, and refusal of broken packs. |

A stack that can't be reached is an error, never a skip. Only a missing capability skips (see below).
A known defect is a strict `xfail`: once it's fixed, the case XPASSes and fails until the marker is removed.

## Plugging in a milestone

- **Capabilities** (`harness/capabilities.py`): add a `@probe("name")`, then mark the suite
  `@requires("name")` or list it under `requires:` in a case. Each probe exists already and returns
  false today: `review_api`, `writeback`, `identity`, `card_view`, `web_ui`. So does `card:<line>[.<workflow>]`.
  Once a milestone merges, add it to `EVALS_REQUIRE` in CI so its suites can't silently skip.
- **Replay steps and checkers** (`harness/replay.py`): register `@replay.step("...")` or
  `@replay.checker("card_view", requires="card_view")` from your suite module, then use them in a case file.
  The built-in `approve` step does what the owning adjuster would through the review API: it confirms the
  facts the run asks about, then approves the current draft.
- **State reads** go through `Stack.claim_state`. When the `review_api` and `identity` capabilities are
  present, it reads `GET /api/claims/{id}` with a dev-persona session from `/api/auth/dev/login`.
  The persona is `EVALS_READER_PERSONA`, `qharper` (compliance) by default. When either capability is
  absent, it falls back to the demo-only admin workflow-state route.
- **Consumers** are discovered from the `workers` package, so `Stack.settle()` also waits on new
  `IdempotentConsumer`s (for example the write-back worker) without any harness change.
- **Playwright and axe** for card views and widgets go in `evals/ui/`, marked `@requires("web_ui", "card_view")`.
  They run in a browser container added to the `test` profile with `WEB_BASE_URL` set.
