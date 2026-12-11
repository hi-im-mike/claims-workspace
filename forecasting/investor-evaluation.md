# Investor evaluation

Stance: a skeptical seed investor who has seen many "AI for claims" decks. The question is whether this becomes a venture-scale business across lines of business, not whether the code is nice.

## What is actually being pitched

Two things are blended together, and an investor has to separate them:

1. **An FDE engagement** (`docs/fde-engagement.md`). It covers one Florida TPA, about 20 adjusters, 2 months at up to 20 hours a week, and one workflow: workers' comp first-payment timing with a single note write-back. The PDF proposal asks for exactly this pilot.
2. **A platform** (PRs #3–#11 and the store docs). It's a strangler-fig layer around any legacy claims system with seven lines of business (workers' comp, property, builders risk, home warranty, flood, bail bonds, financial services), two more proposed (GL, BOP), a rules-authoring studio with two-person signed publish, intake from Gmail, Graph, Teams, Slack and Salesforce, a Teams widget path, a chat experience, simulated personas, and a warehouse with MLflow and Metabase.

The first is a credible, well-scoped consulting proposal. The second is what you'd have to fund. Right now the second rests entirely on evidence from the first, and that evidence is all synthetic.

## Scored rubric

Each dimension is scored 1–10, where 5 means "typical for a pre-seed claims-AI company."

| Dimension | Weight | Score | Weighted |
| --- | --- | --- | --- |
| Problem and pain clarity | 15% | 7 | 1.05 |
| Evidence of product working (real data, real users) | 20% | 1 | 0.20 |
| Market size and cross-line expansion | 10% | 5 | 0.50 |
| Defensibility | 15% | 3 | 0.45 |
| Go-to-market | 10% | 3 | 0.30 |
| Unit economics | 10% | 3 | 0.30 |
| Team and execution | 10% | 4 | 0.40 |
| Risk, compliance and controls design | 10% | 8 | 0.80 |
| **Total** | 100% | | **4.0 / 10** |

A further 0.2 is deducted for the scope-versus-evidence mismatch described below, which makes the headline **3.8 / 10. Decision: pass for now. Revisit after a paid, real-data shadow pilot.**

### Why each score

- **Problem, 7.** Statutory deadlines that run on same-day facts, while the analytics copy is 24 hours stale, is a real and specific pain. The Elena example shows how one date in a clinic note flips the branch, and it is the best thing in the pitch. It loses points because it is one director's description of one TPA, with no interviews, no baseline on-time rate, and no penalty or E&O dollars.
- **Evidence, 1.** There are zero real claims, zero real documents, zero users and zero merged code. Real Foundry, Entra, Gmail and Graph endpoints have never been called; all are mocked (the PR bodies say so, to their credit). The legacy system is a CSV simulator the project wrote. OCR runs on PDFs the project generated in Courier so that Tesseract reads the dates. Most damning: `packages/claims_adapters/ai/offline.py` extracts facts with regexes like `off work continuously since {DATE}`, written against those same generated documents. So the "evidence quality" and "prompt injection" evals mostly prove the stub matches its own fixtures. That's useful as plumbing tests, and close to zero as evidence that AI extraction works on real faxed clinic notes.
- **Market, 5.** US claims handling (carriers plus TPAs) is a large spend pool, and workers' comp alone has hundreds of TPAs and self-insured programs. But the cross-line story is weaker than the seven tiles suggest. Bail bonds, home warranty and "financial services" have different buyers, regulators, documents and sales cycles. They share a YAML shape, not a market. Six of the seven packs are labeled `illustrative` (for example, `bail_bonds/rules/forfeiture.yaml` says "Illustrative sample rules for framework testing (not legal guidance)"). The breadth is configuration, not product-market fit.
- **Defensibility, 3.** The stack is FastAPI, Postgres/pgvector, RabbitMQ, Tesseract, an LLM gateway and a JSON-logic rules engine. A competent team, or the client's own team using Copilot Studio inside the same Azure tenant, can rebuild it. The builder's own CV lists migrating 23 agents into Copilot Studio, which shows how available that path is. The code was produced by Cursor agents in one evening (commit timestamps run from 7:47 PM to 10:06 PM ET on Dec 10, 35 of 37 commits by "Cursor Agent"), which proves the point. The only potential moat is a **compliance-verified, continuously maintained jurisdiction-by-workflow deadline library** with fixtures and citations, plus integration depth with specific legacy vendors. Neither exists yet: one Florida rule is statute-checked, and the legacy vendor is unnamed.
- **Go-to-market, 3.** There's one warm lead (the director) and an FDE motion. That's a fine way to land customer one, but there's no ICP definition, pricing, channel, reference or second prospect. The strangler-fig design means every customer needs a bespoke legacy adapter (homegrown systems, Guidewire, Duck Creek, Origami, Ventiv, and others). That is services-led GTM with long security reviews and a compliance sign-off per state. Sales cycles in this market are typically long.
- **Unit economics, 3.** The proposal is honest that infrastructure is cheap, about $450–$1,500 a month, and that implementation and per-state rule upkeep are the real costs. See the next section; the value pool per customer is small at the pilot's scale.
- **Team and execution, 4.** There's one builder with relevant domain and integration history (CV in `docs/fde-engagement.md`, unverified), and a high-throughput agent workflow. There's no cofounder, compliance or legal partner, or sales owner. Execution discipline is the concern: ten parallel unmerged PRs, three of which carry stand-in copies of `deps.py`, five migrations branching from `0002`, and a self-reported policy mismatch on who may approve. That's what velocity without integration looks like.
- **Controls, 8.** This is genuinely strong. Approval is bound to `draft_sha256` plus `claim_version`. Write-back uses an `operation_id` with reconcile-before-retry after a timeout-after-commit. Document text is never an instruction. Queues carry references, not claim text. Run tokens bind `claim_id`. Rules decide, the model never computes dates, and rule publish needs two people. These are the right instincts for a regulated buyer, and they'd survive diligence by a carrier's security team better than most decks.

## Unit economics, roughed out

Inputs are from the proposal; the assumptions are mine.

- **Value from time saved.** 6,600 reviews a month × 2–3 minutes is 220–330 hours a month. At a $35–$50 loaded adjuster hour, that's about **$7.7k–$16.5k a month, or $92k–$198k a year**, for a 20-adjuster TPA. That's 1.3–2 FTEs.
- **Price ceiling.** At a typical 20–30% value-capture rate, that's **$20k–$60k ACV** per 20-adjuster customer from time savings alone. That's consulting-sized, not SaaS-sized.
- **Cost to serve.** Infrastructure runs $5k–$18k a year (proposal). The real costs are the bespoke legacy adapter per customer, plus compliance-verified rule maintenance per state and workflow. Florida first-payment is one cell in a matrix of more than 50 jurisdictions × several workflows × several lines of business, each needing counsel review and fixtures, and each changing when statutes change. Neither cost is estimated anywhere.
- **Where the money could be.** In avoided late-payment penalties, regulatory findings and E&O incidents, and in letting a TPA take more claims per adjuster. The proposal defines the E&O taxonomy (near miss, process error, incident) but never sizes it. Until it does, the economics read as "a nice tool for a small team."
- **Gross margin risk.** With a per-customer adapter and per-state rule upkeep, early gross margins look like a services firm's (40–60%), not software's (75%+). That only improves if the rule library is shared across many customers.

## Flaws and risks, bluntly

1. **The AI claim is untested.** The product's reason to exist is that a model reliably extracts cited, dated facts from messy medical and employer documents. Nothing measures that on real inputs.
2. **Legacy access is the gating risk, and it's unaddressed.** The proposal says so itself ("which legacy system you run, and which operations it supports"). If the vendor won't support a reliable note write with a receipt, the fallback is "an editable draft plus a deep link." That's a much weaker product.
3. **Scope inflation.** The builder's own engagement doc says "the scope stays small on purpose: one queue, one rule, one write." The repo now holds about 20 compose services (including Metabase, MLflow, a warehouse, Mailpit and shadow scoring), a 445-line orchestration plan, MCP Apps widgets designed to Teams Store UX rules, HMAC-signed two-person rule publishing, 13 simulated personas, and proposals for chat, agent panels and GL/BOP. For 20 adjusters, most of this is premature.
4. **Over-engineering that adds risk.** Every extra service is attack surface, review burden and migration conflict. A buyer's security team will ask why a first-payment pilot needs a Teams widget runtime and an MLflow registry.
5. **Nothing is reviewed or merged.** That's about 37k added lines across 10 PRs with zero review comments. An investor can't assume any of it works together. The integration plan (a migration merge revision, dropping stub files) is written but has never been executed.
6. **CI is barely there.** One workflow exists, only on PR #11, and it has run once (green, on the offline stub). The base branch has no CI, and no PR has a required check.
7. **Thin compliance cover outside Florida workers' comp.** The facts ledger marks unverified figures with ⛔, which is good practice. But six product lines ship deadline rules that are explicitly placeholders. One wrong deadline shown to an adjuster is an E&O event by the project's own taxonomy.
8. **Shadow ML with a proxy label.** #6 trains a logistic regression on a proxy, because "there is no supervisor-escalation history yet." That's honest, but it's demo furniture.
9. **Platform dependency.** The design is Azure- and Microsoft-centric (Foundry, Entra, Teams, Fabric). That fits Microsoft shops and is a harder sell elsewhere. Microsoft also ships Copilot Studio and Fabric features that overlap.
10. **Single-builder and AI-generated-code risk.** If the builder leaves, who understands 37k lines that no human reviewed? Diligence will ask for a code walkthrough by the founder. See [hiring-evaluation.md](hiring-evaluation.md).

## Market and competition

This section is from my general knowledge, not fresh research; verify it before relying on it.

- **Core claims systems** (Guidewire ClaimCenter, Duck Creek, Sapiens, Origami Risk and others) are adding AI assistants. A TPA already on one of them may wait for its vendor.
- **Claims-AI specialists** cover adjacent ground: workers' comp claim analytics and severity prediction, AI claims platforms, document-AI vendors for insurance intake, and claimant communication tools. Large incumbents have been acquiring in this space. For example, CCC announced it would acquire EvolutionIQ (claims guidance) in late 2024. That shows exits exist, and also that incumbents buy rather than lose.
- **The open gap this project targets** is narrower and real: same-day, cited, jurisdiction-specific deadline determination that sits beside any legacy system, with a human approval and an idempotent write. If the team owns that gap with a verified multi-state rule library, there's a product. The generic "claims copilot" is crowded.

## Is the strangler-fig, multi-line thesis viable?

- **The architecture is right for the buyer.** TPAs won't rip out their core system, so a layer beside it is the only sellable shape.
- **The economics of strangler-fig are services economics.** Each customer means a new adapter, new data mapping, new security review and new compliance sign-off. That's fine for a consultancy or a vertical specialist. It's hard to make venture returns on without a repeatable adapter (one legacy vendor, many customers) or a shared rule library.
- **Lines of business should expand by buyer, not by YAML.** The sensible sequence is workers' comp across states first (same buyer, same documents, a growing rule library), then adjacent workers' comp workflows (waiting week, 120-day admit or deny, EDI FROI/SROI). Only after that would I consider property or GL. Bail bonds and home warranty are distractions.

## What would make me invest

- A signed paid pilot (even small) with a named legacy system and confirmed write-and-receipt capability.
- Real-data extraction metrics: precision, recall and citation accuracy above an agreed bar on de-identified files, plus shadow-mode agreement with adjusters on deadlines.
- A quantified avoided-loss number from the client's history (late payments, penalties, findings).
- A second prospect on the same legacy system, or in the same state set.
- A cofounder or advisor with compliance or claims-operations authority, and a plan for who maintains the rule library.
