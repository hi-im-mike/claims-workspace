# Forecasting: an outside evaluation of the Claims Workbench

Written Dec 10, 2026 (ET) by a reviewer asked to be skeptical, in two roles: an investor deciding whether to fund the product, and a hiring manager deciding what the work says about its builder. All four files are opinion backed by what is in the repo. None of it is verified market research.

| File | What it answers |
| --- | --- |
| [investor-evaluation.md](investor-evaluation.md) | Is the strangler-fig claims product worth funding across lines of business? Scored rubric, flaws, what is unproven, market, defensibility, go-to-market, unit economics, execution risk |
| [hiring-evaluation.md](hiring-evaluation.md) | What a hiring manager would conclude about the builder: strengths, weaknesses, signals, a scored rubric, and the interview loop I'd run |
| [forecast.md](forecast.md) | Likely outcomes over 12 months with probabilities, and the milestones that would move my view up or down |

## What I read

- Base branch `cursor/claims-docker-stack-586b` (PR [#2](https://github.com/hi-im-mike/claims-workspace/pull/2), about 7.8k added lines), including `docs/claims-workbench.md`, `docs/proposal-facts.md`, `docs/fde-engagement.md`, `docs/events.md` and the 7-page `docs/Claims_Workbench_Proposal (1).pdf`.
- Milestone PRs [#3](https://github.com/hi-im-mike/claims-workspace/pull/3) to [#11](https://github.com/hi-im-mike/claims-workspace/pull/11): identity, product lines, FDE skills and docs, warehouse, intake, review and write-back, personas, rules studio, evals. That's about 29.7k more added lines, all still open and unmerged.
- The project's store documents: the agent orchestration plan, plus proposals for agent tooling, chat, GL/BOP product lines and an agentic testing suite.

## Verdict in one paragraph

**The design is good and the evidence is thin.** The core idea is sound and well argued: AI cites evidence, versioned rules calculate statutory deadlines, a human approves, and the write is idempotent and reconciled. The controls are better than most seed-stage claims-AI pitches. But as of tonight nothing has touched a real claim, a real legacy system, a real model endpoint, a real identity tenant or a real user. The "evidence quality" evals pass because the offline stub is a regex extractor tuned to documents the project generated itself. None of the roughly 37k lines is merged or human-reviewed: zero reviews and zero comments across all ten PRs. Six of the seven lines of business run on rule packs labeled `illustrative`. The scope has grown far past the builder's own plan of "one queue, one rule, one write."

- **As an investment:** pass for now, with a weighted score of **3.8 / 10**. It's a strong services wedge, but not yet a venture-scale product. I'd revisit after a paid shadow pilot on real Florida claims.
- **As a hiring signal:** **6.5 / 10** overall, and **7.0 / 10** for FDE and solutions roles. Strong hire for forward-deployed, solutions or AI-platform-lead roles. Not yet proven for a senior hands-on IC role without a live technical loop.

## Top 10 fixes, ranked by impact

1. **Run on real data and publish the numbers.** Take 50–100 de-identified, real Florida lost-time files. Run extraction through a real Foundry `tier-medium` deployment and score precision, recall and citation accuracy against adjuster-labeled ground truth. Until then the whole AI value claim is unmeasured. This single result moves both evaluations more than anything else.
2. **Freeze scope to the 8-week plan.** Keep workers' comp, Florida, first payment, one queue and one note write. Park the other six lines, the GL/BOP proposal, the rules studio, personas, warehouse/MLflow/Metabase, the Teams widget path and chat as labeled, unmerged branches. The project contradicts its own scoping doc, which is the loudest negative signal for both audiences.
3. **Merge with human review, bottom-up.** Land #2, then #3 (identity), then #8 (review and write-back), then #11 (evals) with the migration merge revision. Delete the stub `deps.py` copies in #7, #8 and #10, and settle the supervisor-approval policy mismatch that #8 flags. Leave real review comments. Unreviewed agent output is a liability, not an asset.
4. **Make CI a required check on the base branch.** #11's workflow has run exactly once and passed (started Dec 10, 10:07 PM ET, offline stub, on the PR only), and the base branch has no CI. Merge it, add unit and lint jobs, and fix the two strict-xfail defects #11 found: the indexer leaves a redelivered document stuck in `indexing`, and `/packs/validate` returns 500 instead of 422.
5. **Pin down the real legacy system before more code.** Name the vendor, then prove read, change feed, note append and a receipt against its sandbox. The CSV simulator proves the adapter pattern, not the integration. This is the gating risk the proposal itself names and nothing has burned it down.
6. **Run every "mock-only" integration once for real and keep the evidence.** That means Foundry (chat and embeddings), an Entra test tenant with app roles, and one Gmail or Graph mailbox. Each is a short, cheap step that turns "designed" into "demonstrated."
7. **Reframe value around deadline compliance and E&O, not minutes.** The proposal's 2–3 minutes per review is worth about 220–330 adjuster hours a month. That's real, but it's roughly $90k–$200k a year at 20 adjusters, too small to carry a product. Baseline the on-time rate and the late-payment penalty and E&O dollars from the client's data, then price against avoided loss.
8. **Build the adjuster UI and put it in front of three adjusters.** Beyond the static demo in `web/`, there's no workbench UI. #4 mentions a "UI milestone," but no such PR exists, and neither does the tracing milestone that #2 lists. Usability with real adjusters is unproven.
9. **Turn rule packs into the moat: a compliance-verified jurisdiction library.** One rule (FL § 440.20/440.12) is statute-checked. Pick the top 5 workers' comp states by volume, get counsel sign-off, and publish a versioned coverage matrix. A maintained, cited, tested deadline library is the only asset here that competitors can't regenerate in an afternoon.
10. **Harden for a real pilot.** Add a threat model, Key Vault secrets, asymmetric signing for rule publish (HMAC today), server-side session revocation (stateless JWTs today), auth on `/api/admin/*` beyond a `DEMO_ADMIN` flag, retention and legal hold across OCR, vectors, drafts and traces, plus the vendor security questionnaire a TPA will send.
