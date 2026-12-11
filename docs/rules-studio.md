# Rules studio (offline rules authoring)

AI may help write rules. Only a published, human-approved rule version decides. The studio is off the claim
path: the orchestrator never calls it and only loads published packs from the rules service.

```
request ─> assistant (tier-large | offline stub) ─> draft (PR-shaped, git patch) ─> submit ─> gate
        ─> author sign-off + compliance approval (two people) ─> publish: signed rule_pack_version
        ─> rule_pack.published (outbox)            rollback = publish an older version's rules as a new one
```

| Piece | Where |
| --- | --- |
| Assistant, bounded to two attempts, tier `large` | `packages/claims_core/rules_authoring/assistant.py`, prompt `product-lines/_shared/prompts/rules_authoring.md` |
| Offline model stub (`draft_rule_change`) | `packages/claims_adapters/ai/rules_authoring_stub.py` (amended day counts, county holiday calendars) |
| `rules-authoring` tool scope | `claims_core/rules_authoring/tools.py`; MCP at `/mcp/rules-authoring/sse`, its own token audience |
| Allowlisted source snapshots | `data/rule-sources/` (fictional); `RULES_SOURCES_LIVE=true` fetches allowlisted hosts |
| Drafts and patches | `rule_drafts` table; `GET /api/rules-studio/drafts/{id}/patch` is `git am`-able |
| Gate, change sets, signed publish, rollback | `services/rules/rules_engine/{gate,changesets,signing,actors}.py`; contract in `services/rules/contract/README.md` |
| Schema | migration `0007` (drafts, change sets, evaluation log, immutable `rule_packs`) |

The scope reads packs, mappers and the fictional contract fixtures, fetches allowlisted sources, evaluates
candidates in a sandbox, runs the gate and writes drafts. It has no claim tool, no approval tool and no
publish tool. Claim-scoped run tokens don't open it, and its tokens don't open `/mcp`. The impact diff runs
inside the rules service over a de-identified evaluation log; the assistant only sees counts from it.

## Try it

Studio routes need a session for the platform or compliance role (dev personas `pnguyen`, `qharper`).

```bash
H="Authorization: Bearer $PNGUYEN_SESSION"
curl -s -X POST localhost:8000/api/rules-studio/drafts -H "$H" -H 'content-type: application/json' -d '{
  "product_line": "property", "effective_from": "2026-07-01",
  "text": "Florida shortens the property inspection window from 14 to 10 days.",
  "source_urls": ["https://rules-sources.example/fl/oir-2026-07-inspection"]}'
curl -s localhost:8000/api/rules-studio/drafts/$DRAFT/patch -H "$H" > draft.patch   # git am draft.patch
curl -s -X POST localhost:8000/api/rules-studio/drafts/$DRAFT/submit -H "$H"         # -> change set + gate report
# author, then a compliance approver (different person), each with the sha256 they reviewed:
curl -s -X POST localhost:8000/api/rules-studio/changesets/$CS/review -H "$H" -d '{"changeset_sha256": "..."}'
curl -s -X POST localhost:8000/api/rules-studio/changesets/$CS/publish -H "Authorization: Bearer $QHARPER_SESSION" \
  -H 'content-type: application/json' -d '{"changeset_sha256": "..."}'
curl -s localhost:8002/packs/property/2026.07.0/verify
```

`tests/test_rules_studio_stack.py` runs this whole flow, plus a rollback, against the stack.
