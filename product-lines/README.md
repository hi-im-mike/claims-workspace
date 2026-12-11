# Product lines

Each line of business is a product-line card plus one workflow card per workflow. Cards, widgets,
mappers, skills and rule packs live in git; changes go through PRs. Run `make cards-lint` before
pushing (CI runs the same check in `tests/test_cards.py`).

```
<lob>/card.yaml                          tile, intake keywords, rule packs, and the ceiling (tools, widget actions, CSP)
<lob>/workflows/<wf>/card.yaml           steps, skills, tiers, mapper, rules, checkpoints, budget, facts, widget block
<lob>/workflows/<wf>/overlays/*.yaml     jurisdiction overlays: {state}, {state, county}, {state, county, city}
<lob>/workflows/<wf>/mapper.yaml         declarative fact -> rule-input mapper (claims_core/mappers.py)
<lob>/workflows/<wf>/fixtures/*.yaml     mapper golden fixtures, run through the mapper and the rules engine
<lob>/skills/<name>/SKILL.md             runtime skill (front matter: name, version, task, tier, tools, output_schema)
<lob>/skills/<name>/fixtures/*.yaml      skill eval fixtures, run on the offline stub
<lob>/rules/*.yaml                       rule packs (services/rules)
_shared/{skills,prompts,schemas,widgets} shared skills, versioned prompts, model output schemas, widget templates
_schema/*.schema.json                    JSON Schema for the three card files (`python -m claims_core.card_lint schema`)
```

## Layering

Overlays apply most specific last. They may change `name`, `description`, `widget.params` at any
layer; narrow `steps[].tools`, `widget.actions`, `widget.security_policy` and `budget`; and override
`widget.template` or `widget.view_schema` only at state level. Overlays cannot add steps or actions,
and nothing can exceed the product-line ceiling or the skill's declared tools.

`cards.resolve(product_line, workflow, jurisdiction)` returns the resolved card and its `card_sha`, a
hash of the resolved card plus the widget template, view schema, mapper, skill and prompt hashes. A run
pins `card_sha` and calls `cards.record_version(conn, resolved)` so `card_versions` keeps the exact card.

## Widgets

A widget is one static HTML file with inline CSS and JS that renders the view model in
`_shared/widgets/review/view.schema.json` and talks to its host only over the MCP Apps bridge. It has no
claim data, no network access and no storage. The card host gets everything it needs from
`cards.describe(resolved, audience)`: the `ui://claims/cards/<card_id>` resource, allowed actions, primary
actions per mode, actions that need an in-widget confirmation, action roles, and the CSP header.

Shared pieces live in `_shared/widgets/runtime/`: `card-runtime.js` (the MCP Apps bridge plus the
standard states, confirm step, disabled-with-reason actions, overflow menu, focus restore and announcer)
and `card-tokens.css` (Fluent 2 token names, light and dark). Templates keep `/* @inline <file> */ …
/* @end <file> */` markers and the committed template has the files inlined, so the reviewed file is the
served, hashed file. After editing either runtime file, run `make widgets` (or
`python -m claims_core.widget_build`); `make cards-lint` reports `runtime_stale` until you do.

The lint enforces the UX rules from the orchestration plan (section 6.8): at most two primary actions per
display mode, primary and confirm actions within `widget.actions`, approval actions always confirmed,
the Teams audience read-only with a summary view, no placeholder or demo-cast content, and template
checks (inline only, network-free, no `100vh`, MCP Apps handshake and size reporting, one `role="status"`).
`card_lint.lint_view(view, demo_tenant=...)` applies the content rules to a rendered view model.

Audience and action roles use the identity personas: `adjuster`, `supervisor`, `department_head`,
`compliance`, `platform`.
