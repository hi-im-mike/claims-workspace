# Hiring manager evaluation

Stance: a hiring manager for a forward-deployed engineer (FDE), solutions architect, or senior and staff AI-platform engineer. The question is what this body of work says about the person who directed it. The builder is "Mike": 2 of the 37 commits are his (the interactive demo and docs), and 35 are by "Cursor Agent." The CV claims in `docs/fde-engagement.md` are unverified.

## How to read the evidence

Almost all the code was produced by AI agents in one evening, working in parallel on branches. The commits run from 7:47 PM to 10:06 PM ET on Dec 10, 2026. So the repo is evidence of **judgment, framing, specification, verification discipline and agent orchestration**. It is weak evidence of **hand-written code quality** or **debugging under pressure**. A hiring manager should score those separately and test the second in person.

## Scored rubric

Each dimension is scored 1–10, where 5 means "meets the bar for a senior hire."

| Dimension | Weight | Score | Evidence |
| --- | --- | --- | --- |
| Problem framing and domain understanding | 15% | 9 | The Elena case turns one statute (§ 440.20(2)(a)) into two branches and three replay fixtures. It spots that the 24-hour-stale Fabric copy can't drive same-day work. It separates "AI cites, rules decide, human approves." |
| Systems and controls design | 15% | 8 | Outbox and inbox, approval bound to `draft_sha256` + `claim_version`, `operation_id` with reconcile-before-retry, run tokens that bind `claim_id`, permissions before search, references-only queues. These are senior instincts for regulated systems. |
| Written communication | 10% | 9 | The proposal, PDF, event catalog and PR bodies are clear and specific, and they state limits ("Not verified: …"). The facts ledger uses ✅ and ⛔ status for each claim. |
| Honesty about evidence | 10% | 8 | Every PR lists what wasn't run (Foundry, Entra, Gmail, Graph). The evals mark known defects as strict xfail instead of hiding them. Placeholder packs are labeled `illustrative`. It loses points because the headline "78 passed" reads stronger than a regex stub on self-made fixtures warrants. |
| Scoping and prioritization | 15% | 3 | The engagement doc says "one queue, one rule, one write." The repo has seven lines of business, a rules studio, personas, a warehouse with MLflow and Metabase, Teams widget UX rules, and chat and GL/BOP proposals. The builder knows how to scope on paper, but didn't hold to it once agents made building cheap. |
| Integration and ownership (finishing) | 15% | 3 | Ten open PRs, zero merged, zero review comments. Three PRs carry stand-in copies of `deps.py`, there are five parallel migrations off `0002`, and a self-reported approval-policy mismatch. CI ran once, on one PR. Lots got started; nothing has been landed. |
| Hands-on engineering depth | 10% | ? (4 provisional) | It can't be judged from this repo. The specifications agents received were precise enough to produce coherent code, which is a real skill. But there's no evidence the builder can read, debug and defend this code without the agents. Test it in person. |
| Leverage with AI tooling | 10% | 9 | This is top-tier orchestration: parallel milestone lanes with shared-file conventions (pre-assigned migration IDs, append-only events and config), and evals that found real defects in sibling lanes. Few candidates can run this many agents to a coherent design. |
| **Weighted total** | 100% | | **6.5 / 10**, which becomes **7.0** for FDE and solutions roles, where framing and communication weigh more |

## Strengths a hiring manager would note

- **Translates regulation into testable logic.** The Florida rule, the delayed-onset branch, the waiting-week chain and "compliance to confirm" labels show someone who reads the statute, not a blog post.
- **Gets the hard parts of write-back right.** Timeout-after-commit, no blind retries, exactly one note per approval, and approval voided on edit or a new claim version. Most AI demos skip all of this.
- **Security-minded by default.** Document text is treated as data, the widget runs in a sandbox with an opaque origin and per-card CSP, there are no agent write tools, and content capture is off in traces.
- **Writes for the customer.** The proposal speaks to a director's concerns (freshness, deadlines, write-back, data spread) and to cost honestly ("planning assumptions, not quotes").
- **Builds evals early.** "This replay is the first eval I'd write" is the right reflex, and it was followed through (#11).
- **Very high throughput** with a coordinated multi-agent workflow.

## Weaknesses and risk signals

- **Scope discipline breaks under cheap generation.** This is the biggest flag for an FDE role, where the job is to say no and ship the narrow thing. A customer handed 37k unreviewed lines across 20 services for a 20-adjuster pilot would be worried, not impressed.
- **Doesn't finish the loop.** There's no merge, no review and no CI on the base branch. A hiring manager would ask whether this person lands work or keeps opening fronts.
- **Mistakes plumbing tests for product evidence.** The offline stub is regex against self-generated PDFs. Shipping that as "evidence quality: passed" without a real-model number is a framing risk in front of a skeptical client.
- **Microsoft-stack gravity.** Foundry, Entra, Teams and Fabric are fine for this client, but the work shows less range outside that ecosystem.
- **Unknown individual coding depth,** as noted above. The CV is strong (production claims AI on Foundry, a CDC pipeline, payments integrations, team leadership), but it's self-reported here.

## Conclusion by role

| Role | Decision | Why |
| --- | --- | --- |
| Forward-deployed engineer or solutions architect (insurance or regulated) | **Strong yes to interview, likely hire** | Excellent framing, controls, customer writing and domain fluency. Coach on scope. |
| AI platform lead or engineering manager | **Yes to interview** | Strong orchestration and design. Probe finishing and review culture. |
| Senior or staff hands-on backend IC | **Interview, hire contingent on the technical loop** | The repo doesn't show individual coding depth. |
| Early-stage founding engineer | **Maybe** | Velocity and judgment are there, but scope creep without integration is costly at a startup. |

## Interview loop I'd run

1. **Code defense, no agent, 60 minutes.** Walk through `workers/writeback.py` from #8 and the reconcile path. Then live-fix the #11 indexer defect, where a redelivered `legacy.document.added` leaves a document stuck in `indexing` because the status write happens before inbox dedupe.
2. **Scope-cut exercise.** "You have 8 weeks at 20 hours a week. Which of PRs #2–#11 survive, and in what merge order?" The right answer keeps most of #2, #3, #8 and #11 and parks the rest.
3. **Evidence design.** "How would you prove extraction quality on real files to a compliance officer?" Look for labeled ground truth, inter-rater agreement, per-fact precision and recall, and citation accuracy, rather than more synthetic evals.
4. **Customer simulation.** The legacy vendor says note writes have no receipt and no idempotency key. What do you propose? Look for the documented fallback, a read-after-write reconcile, and the impact on exit criteria.
5. **Reference check.** Verify the claim that HomeCare AI claim triage reached production on Foundry with human review, and the Copilot Studio migration.
