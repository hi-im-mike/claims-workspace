# Architecture decision records

Numbered, never deleted. A reversal is a new ADR that supersedes the old one. `proposed` means deferred with a recommendation: the user hasn't decided yet. See `.cursor/skills/claims-fde-workspace/SKILL.md` for how to add one.

| ADR | Decision | Status |
| --- | --- | --- |
| [0001](0001-record-decisions-in-committed-fde-workspace.md) | Record decisions as ADRs in a committed `.fde/` workspace | accepted |
| [0002](0002-rules-engine-python-swappable.md) | Rules engine in Python behind a language-neutral HTTP contract | accepted |
| [0003](0003-plain-python-state-machine-orchestrator.md) | Plain-Python state machine on the bus for review runs | accepted |
| [0004](0004-deterministic-mappers-ai-authors-offline.md) | Deterministic per-card mappers; AI drafts rules offline only | accepted |
| [0005](0005-card-yaml-plus-single-file-widget.md) | Cards are YAML plus a single-file widget on the MCP Apps bridge | accepted |
| [0006](0006-run-rules-on-proposed-facts-as-provisional.md) | Rules run on proposed facts; obligation is provisional | accepted |
| [0007](0007-cards-and-rules-in-git-ai-drafts-as-prs.md) | Cards, widgets, packs and mappers in git; AI drafts as PRs | accepted |
| [0008](0008-two-person-rule-publish.md) | Two-person rule publish | accepted |
| [0009](0009-widget-template-overrides-product-line-or-state.md) | Widget template overrides only at product line or state | accepted |
| [0010](0010-declarative-yaml-mappers-with-reviewed-escape-hatch.md) | Declarative YAML mappers with a reviewed Python escape hatch | accepted |
| [0011](0011-claim-panel-fullscreen-queue-inline.md) | Claim panel fullscreen, queue previews inline | accepted |
| [0012](0012-wcag-2-2-aa-accessibility-target.md) | WCAG 2.2 AA, axe in CI, manual screen-reader pass | accepted |
| [0013](0013-live-card-data-transport.md) | Live card data via host-page SSE over the bridge | proposed |
| [0014](0014-teams-scope-read-only-later-phase.md) | Teams later, read-only summary plus deep link | proposed |
| [0015](0015-mcp-topology-separate-servers-one-gateway.md) | Separate MCP servers behind one gateway | proposed |
| [0016](0016-combined-review-card-separate-events.md) | One combined review card, separate events | proposed |
| [0017](0017-local-trace-backend-langfuse.md) | Langfuse locally, Azure Monitor in Azure | proposed |
| [0018](0018-prompt-response-retention-restricted-store.md) | Prompts and responses in a restricted store, 90-day TTL | proposed |
| [0019](0019-own-card-tokens-css.md) | Own `card-tokens.css` with Fluent token names | proposed |
| [0020](0020-parallel-milestones-preassigned-migrations.md) | Parallel milestones with pre-assigned migration IDs | accepted |
| [0021](0021-vendor-pinned-fde-skills.md) | Vendor pinned FDE skills with attribution | accepted |
| [0022](0022-card-stream-tails-the-outbox.md) | Card stream tails the outbox; card views projected on read | proposed |

ADRs 0003–0019 record section 12 of the agent orchestration design (resolved decisions 1–10 and deferred decisions 1–7, Dec 10, 2026). That design document is kept outside this repo; these ADRs are the in-repo record.
