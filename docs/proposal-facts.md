# Proposal facts

The workers' comp notes behind the Claims Workbench proposal and demo. Copied from the site facts ledger. Checkmarks are verification status: ✅ checked, ⛔ do not use until verified.

## Workers' comp facts (Florida)

Verified against the statute text on flsenate.gov, Dec 8, 2026.

- ✅ **§ 440.20(2)(a):** The first payment for total disability (or a denial) is due "no later than the 14th calendar day after the employer receives notification of the injury," when disability is "immediate and continuous for 8 calendar days or more." If the first 7 days of disability are "nonconsecutive or delayed," the first payment is due "on the 6th day after the first 8 calendar days of disability."
- ✅ **§ 440.12(1):** No compensation for the first 7 days of disability, unless disability runs more than 21 days. Then it's paid from the start, so the waiting week is a separate payment-review task.
- ✅ **§ 440.20(4):** If the carrier is uncertain, it can pay while investigating and must admit or deny within 120 days.
- ✅ HHS: workers' comp insurers, administrators, and employers generally aren't covered by the HIPAA Privacy Rule. Providers can disclose to them as workers' comp law allows (45 CFR 164.512(l)).
- ✅ **§ 501.171** (Florida Information Protection Act) covers security and breach notice for personal information, including third-party agents.
- ⛔ The 2026 maximum weekly rate ($1,358), the 3-business-day and 10-day authorization clocks, and other figures from the pasted guidance. They haven't been verified.

### Elena's claim (fictional)

| Date (2026) | Event |
| --- | --- |
| Mon Jun 1 | A forklift runs over Elena Rivera's foot at a Tampa warehouse. Employer notified the same day and reports to the TPA. Clinic takes her off work. Claim FL-10428 accepted. |
| Tue Jun 9 | Clinic note: off work continuously since Jun 1. That covers 8+ calendar days (Jun 1–8). |
| **Mon Jun 15** | **First payment due** (14th calendar day after the Jun 1 notice). Employer payroll is still missing on Jun 9. |
| Mon Jun 22 | If she's still off work (day 22, so more than 21 days), the first 7 days become payable. A separate task. |

**Delayed variant (the eval):** identical file, except the clinic note says she first stopped working **Jun 5**.

- On Jun 9 only 5 disability days are verified (Jun 5–9). The workbench routes the claim to the delayed branch and asks for evidence. It doesn't calculate a date yet.
- Once 8 continuous days are verified (Jun 5–12), the first payment is due **Thu Jun 18** (the 6th day after Jun 12).
- ✅ Show Jun 18 in the proposal and demo, always labeled "compliance to confirm."

### Demo cast (fictional)

- Jordan Lee, adjuster
- Morgan Patel, supervisor (Team Southeast)
- Avery Chen, adjuster (takes reassignments)
- Other claims: FL-10435 Marcus Cole and GA-10441 Taylor Brooks

## Pilot model (planning assumptions, not quotes)

- ✅ The problem as the director described it: adjusters work a national queue out of a legacy claims system, with files and data synced to Microsoft Fabric about 24 hours behind. The work has state-specific rules, and they want evals.
- ✅ 20 adjusters, 3 supervisors, 1 department head.
- ✅ 15 reviews per adjuster per day, which is 300 a day and 6,600 a month (22 workdays).
- ✅ Incremental Azure spend: **$450–$1,500/month**. Broken down:
  - App infrastructure: $400–$1,100
  - Inference, OCR, and embeddings: $50–$350
  - Reporting: $0–$56 (four Power BI Pro seats at $14)
- ✅ The generation example is about $59/month: 6,600 reviews × (20K input tokens at $0.25/M plus 2K output tokens at $2/M). These are illustrative rates; reprice before purchase.
- ✅ The estimate excludes implementation, legacy vendor fees, historical backfill, and staff. Implementation and per-state rule maintenance are the real costs.
- ✅ Saving 2–3 minutes per review returns about 220–330 adjuster hours a month. Measure it alongside error rates before calling it savings.
