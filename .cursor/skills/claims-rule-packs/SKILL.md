---
name: claims-rule-packs
description: Edit, review or draft Claims Workbench rule packs (product-lines/<line>/rules/*.yaml), declarative fact mappers (workflows/<wf>/mapper.yaml) and rules-engine contract fixtures. Covers jurisdiction layering, chaining, fixtures per branch, immutability of published versions and two-person publish. Use when changing a deadline rule, adding a state, county or city overlay, changing a mapper, or reviewing an AI-drafted rule change.
---

# Rule packs and mappers

A published, human-approved rule version is the only thing that decides a deadline. AI may draft rule and mapper changes, never publish them (ADR-0004, ADR-0008).

## Where things are

- Packs: `product-lines/<line>/rules/*.yaml`, schema in `services/rules/contract/schemas/pack.schema.json`.
- Mappers: `product-lines/<line>/workflows/<wf>/mapper.yaml`, run by `packages/claims_core/mappers.py`.
- Contract and semantics (layering, chaining, calculators, pack selection, hashing): `services/rules/contract/README.md`. Read it before changing a pack.
- Fixtures: `services/rules/contract/fixtures/*.json` (replayed through `/replay`) and `fixtures/packs/*.yaml` (each must be rejected by `/packs/validate`).

## Making a change

1. **Pick the layer.** Product line → state → county → city; the most specific matching rule wins per `key`. Use `mode: extend` only when the parent rule should still apply. Don't override a parent by accident: check the `trace` for `status: overridden`.
2. **Cite the source.** Each rule names its statute or bulletin. If you can't cite it, stop and ask.
3. **Fixtures for every touched branch.** At least one fixture per branch, including the "insufficient inputs" path. For Florida first payment, keep the Elena cases in `docs/events.md` ("Delayed-onset eval") passing: continuous → due Jun 15; delayed as of Jun 9 → no date, `needs: disability_through_2026-06-12`; delayed Jun 12+ → due Jun 18, "compliance to confirm".
4. **Mapper changes stay declarative.** Use the closed expression set documented in `mappers.py`. A Python escape hatch needs engineer review and its own unit fixtures (ADR-0010). Mappers are pure; `missing[]` drives evidence requests.
5. **Validate locally.**

```bash
make unit                                  # platform and rules tests in containers
# /packs/validate takes JSON: either the pack object or the YAML text as a JSON string
python3 -c 'import json,sys; print(json.dumps(open(sys.argv[1]).read()))' <pack>.yaml \
  | curl -fsS -X POST localhost:8002/packs/validate -H 'content-type: application/json' --data-binary @-
```

6. **Bump the version, never edit a published one.** A published `(product_line, pack_version)` is immutable; different content returns HTTP 409. Rollback is publishing the previous content as a new version with a new `effective_from`.
7. **Publish is a separate, human step.** Today `/packs/publish` needs `X-Role: compliance`. The rules-authoring milestone replaces that with two-person approval (author plus compliance approver). Don't call publish from an agent.

## Reviewing an AI-drafted change

Label it as AI-drafted in the PR. Check: the layer is right, every rule cites a source, every touched branch has a fixture, the replay fixtures still pass, and the impact (which existing deadlines move) is stated. No live claim data in fixtures; use invented values and say so.
