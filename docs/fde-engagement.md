---
title: Working together as your forward deployed engineer
summary: What I'd bring, how I'd work with your team, and where I've done it before.
---

## What I'd bring on day one

I've spent ten years building software that sits between a business and the systems it depends on: payments, insurance carriers, state compliance systems, CRMs, and AI models. Forward deployed work matches how I've worked: understand the customer's real problem, then ship the integration or feature that solves it.

| | Where I've done it |
| --- | --- |
| **AI in production** | Took HomeCare's AI-assisted claim triage and determination from pilot to production on Microsoft Foundry, with human review (BFC's first production AI for claims); migrated 23 Maverick insurance AI agents from Claude into governed Copilot Studio; member of BFC's AI Governance Board |
| **Data pipelines** | Built a real-time CDC pipeline (MongoDB → RabbitMQ → Postgres, 62 reporting views) feeding dashboards embedded in the POS; lead BFC's enterprise Microsoft Fabric Lakehouse, including entity resolution across Beacon, NowCerts, and Salesforce data over 25K+ records |
| **Integrations** | Payments (One Inc, Braintree, Ascend, CanPay, TransactFirst), carriers (Liberty Mutual, Victor, Bankers binding), NowCerts, Evident and DocuSign, Metrc/BioTrack, QuickBooks, NetSuite |
| **Customer-facing delivery** | Hosted client demos and partnered with vendors and integration experts to take features to production; executive board demos, stakeholder alignment, and vendor coordination; run the Lakehouse on a quarterly roadmap set with business-unit leaders |
| **Leading teams** | Managed engineering teams of up to 10, including an on/offshore team through a kiosk platform's initial go-live; mentoring; co-ran InnovationQuest with 9 cross-functional teams |
| **Getting things live** | Launched One Inc payments for Bankers Insurance; project lead on the BFC Legal Tool (service of process went from 1–2 hours to about 2 minutes); owned ongoing releases of a dispensary platform shipped as dedicated per-customer deployments |

## How I'd run the engagement

A **2-month engagement, up to 20 hours a week**, aimed at one Florida workflow from the Claims Workbench proposal. At that pace the scope stays small on purpose: one queue, one rule, one write action.

- **Small, reviewable pull requests.** Every change explains what it does and how it was tested.
- **Written updates** at the end of each working block: what shipped, what's next, what's blocked, and what I'd suggest.
- **Recommendations, not bare questions.** When something is ambiguous, I come back with a proposed answer.
- **Leave it documented**, so the work doesn't depend on me.

## The 8 weeks

| Weeks | Focus | You'd see |
| --- | --- | --- |
| 1–2 | Discovery | Time with adjusters on the queue. Proof that live claim, document, and write-back access works through the legacy system. A compliance-approved Florida replay set. A baseline of current handling time and error rates. |
| 3–5 | Florida shadow pilot | The workbench runs alongside adjusters without writing anything: cited evidence, the versioned first-payment rule, missing-data handling, and access tests passing. |
| 6–8 | Controlled write-back | If the shadow pilot meets the exit criteria (rule, access, and reconciliation fixtures pass; shadow-review quality acceptable to your team): one approved note action written back and reconciled. If the vendor can't support a reliable write and receipt: an editable draft plus a deep link. Payment stays in the legacy system. A written handoff and a go/no-go recommendation for the next states. |

## Work worth reading

- **Claims workbench proposal:** how I'd approach an AI-assisted claims workbench for your adjusters, with a clickable demo.
- **DispenseFirst reporting pipeline:** near-real-time analytics without querying the production database.
- **AI-assisted inventory receiving:** a proposal for where I'd take that platform next with Document Intelligence and pgvector.
- **HomeCare:** taking AI-assisted claim triage from pilot to production, with human review.
