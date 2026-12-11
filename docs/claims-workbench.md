---
title: Proposal — Claims Workbench
summary: How I'd put today's claim evidence and statutory deadlines in front of adjusters while Fabric runs a day behind.
---

<p class="kicker">Proposal · legacy adapter · PostgreSQL + pgvector · RabbitMQ · versioned rules · Microsoft Fabric · human review</p>

Here's how I'd approach the problem we discussed. AI finds and cites the evidence. Versioned rules calculate the deadline. The adjuster decides.

## The problem

Adjusters work a national queue out of a legacy claims system. Statutory clocks run on today's facts. The Fabric copy runs about 24 hours behind, so it can't drive today's work. The hard parts:

- **Freshness.** A clinic note that arrives this morning can change a deadline today.
- **Rules.** Each state and workflow has its own triggers, calendars, and exceptions.
- **Write-back.** A legacy write can time out after it commits. A blind retry creates a duplicate note.
- **Sensitive text spreads.** One medical note can end up in OCR text, vectors, prompts, drafts, and traces. Every copy needs the same controls.

## The approach

<div class="flow">
  <div class="node"><b>Legacy adapter</b><span>live claim, documents, changes</span></div>
  <div class="arrow">→</div>
  <div class="node"><b>Indexing</b><span>OCR, full text, pgvector</span></div>
  <div class="arrow">→</div>
  <div class="node"><b>Evidence</b><span>AI proposes facts with page citations</span></div>
  <div class="arrow">→</div>
  <div class="node accent"><b>Rules</b><span>versioned state tables</span></div>
  <div class="arrow">→</div>
  <div class="node accent"><b>Adjuster</b><span>verifies, edits, approves</span></div>
  <div class="arrow">→</div>
  <div class="node"><b>Write-back</b><span>one note, legacy receipt</span></div>
</div>

<div class="flow">
  <div class="node"><b>Legacy system</b><span>existing sync, about 24h behind</span></div>
  <div class="arrow">→</div>
  <div class="node"><b>Fabric</b><span>history, Power BI, shadow ML</span></div>
</div>

Live claim state comes from the legacy system, through an adapter limited to supported operations. Workflow state lives in Postgres with pgvector: reviews, approvals, receipts, and claim-scoped search. Fabric is for history and ML, off the critical path.

## Elena's claim, two outcomes

On Mon Jun 1, a forklift runs over Elena Rivera's foot at a Tampa warehouse (fictional). Her employer is notified and reports to the TPA that day. On Tue Jun 9, a clinic note lands in the legacy system. Under [Florida Statutes § 440.20(2)(a)](https://www.flsenate.gov/Laws/Statutes/2026/440.20), what that note says decides the first payment date.

| Clinic note says | Branch | What the workbench shows |
| --- | --- | --- |
| Off work continuously since Jun 1 | Immediate and continuous: 8+ days verified (Jun 1–8) | First payment due **Mon Jun 15**, the 14th day after notice. Flags missing employer payroll. |
| First stopped working Jun 5 | Delayed: only 5 days verified (Jun 5–9) | No date yet. Requests evidence on Jun 9. Once 8 days are verified (Jun 5–12), due **Thu Jun 18**. *Compliance to confirm.* |

Same file, one changed date, two different obligations. The Jun 9 Fabric refresh covers activity only through Jun 8, so it doesn't have the clinic note at all. In the continuous case, if Elena is still off work on Mon Jun 22 (day 22), the first 7 days become payable under § 440.12. That's a separate payment-review task. This replay is the first eval I'd write.

## What I'd ship first

- One queue, one Florida workflow (first payment), and one write: `append_claim_note`.
- Payment stays in the legacy system.
- Shadow mode first, against real queue work.
- Exit criteria: the critical rule, access, and reconciliation fixtures pass, and shadow-review quality is acceptable to your team.
- Fallback: if the vendor can't support a reliable write and receipt, ship an editable draft plus a deep link to the claim.

## Five controls

1. **Claim-scoped retrieval.** Permissions apply before search, not after.
2. **Document text can't authorize actions.** Text inside a document is evidence, never an instruction.
3. **Approval is bound to the exact text and claim version.** `review.approved` carries `draft_sha256` and `claim_version`. Any edit voids it.
4. **The write is idempotent.** Each write has a stable `operation_id`. On a timeout (`legacy.note.unconfirmed`), I reconcile before any retry.
5. **Model input is minimized, and the audit store is restricted.** Queues carry references, not claim text.

Live exceptions show in the workbench. Trends show in Fabric. Errors are classified as near miss, process error, or E&O incident.

## Cloud or on-prem

| Layer | Azure hybrid | On-prem |
| --- | --- | --- |
| App | React + FastAPI on private Azure Container Apps, Entra ID | Same containers on Docker Swarm or your platform |
| Legacy link | On-site adapter over private connectivity | Same adapter on the internal network |
| State and search | Azure Database for PostgreSQL + pgvector, RabbitMQ | Local PostgreSQL + pgvector, RabbitMQ |
| Inference | Approved Azure Document Intelligence and model endpoints | Local OCR, embeddings, and model on a sized host |
| Reporting | Fabric, Power BI, MLflow | Local reporting, self-hosted MLflow, optional aggregate export to Fabric |

The workflow, rules, and evals are the same on both. On-prem fits if claim documents and inference must stay on site.

## Cost

Planning assumptions, not quotes: 20 adjusters, 3 supervisors, and 1 department head, at 15 reviews per adjuster per day (6,600 a month).

- Incremental Azure spend: $450–$1,500/month: $400–$1,100 for app infrastructure; $50–$350 for inference, OCR, and embeddings; $0–$56 for reporting (four Power BI Pro seats).
- Generation is about $59/month at illustrative token rates. I'd reprice before purchase.
- Saving 2–3 minutes per review returns about 220–330 adjuster hours a month. I'd measure that alongside error rates before calling it savings.

The real cost is implementation and per-state rule upkeep. The estimate excludes implementation, legacy vendor fees, historical backfill, and staff.

## What I'd want to learn from your team

- Which legacy system you run, and which operations it supports for reads, change feeds, and note writes.
- How state EDI (FROI/SROI) works today.
- How diaries and reserves are handled.
- Which states and workflows come first.
- Data-residency rules for claim documents and inference.

## Try the demo

<a href="/apps/claims-workbench-demo/" target="_blank" rel="noopener">Open the Claims Workbench demo</a>. Start as Adjuster on Elena's claim, then click **Infrastructure map** to watch it move through the system. All data is fictional.
