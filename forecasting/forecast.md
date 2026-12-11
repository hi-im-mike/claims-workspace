# Forecast

Horizon: 12 months from Dec 10, 2026. Probabilities are my judgment, not a model. The outcomes are mutually exclusive and add up to 100%.

## Likely outcomes

| # | Outcome at 12 months | Probability | What it looks like |
| --- | --- | --- | --- |
| 1 | **Stalls before real data** | 35% | Legacy vendor access, data-residency review or compliance sign-off drags. Or the director's priorities change. The repo stays a demo. |
| 2 | **Hiring or engagement artifact only** | 30% | The work wins the builder the FDE engagement or a job. Most of the platform code is discarded or rewritten to fit the client's stack. The Florida rule logic, event contracts and controls survive as design. |
| 3 | **Shadow pilot on real Florida claims, no write-back** | 20% | The 8-week plan runs in some form. Extraction and deadline agreement are measured against adjusters. Write-back waits on the vendor or the exit criteria. |
| 4 | **Controlled write-back live at one TPA** | 10% | One approved note action reconciles in production. Expansion to 2–3 more workers' comp states is planned. |
| 5 | **Second paying customer or a repeatable product** | 5% | A second TPA, ideally on the same legacy system, buys the same workflow. The rule library starts to compound. |

The modal outcome is outcomes 1 or 2 (65%). The base rate is the reason: most AI pilots at insurers and TPAs stall at data access, security review or compliance sign-off, not at engineering. That risk hasn't been touched here. The project's best asset, its controls design, raises the odds that a pilot passes security review if one starts. That's why I put outcome 3 or better at 35% rather than lower.

## Milestones that would change my view

### Upward (and roughly how much)

| Milestone | Effect |
| --- | --- |
| Legacy vendor named, with note append and receipt proven in its sandbox | Biggest single de-risk. Outcome 1 drops by about 15 points, mostly toward outcome 3. |
| Real-model extraction metrics on 50+ de-identified Florida files, with citation accuracy ≥ 95% and deadline agreement with adjusters ≥ 98% | Moves the investor "evidence" score from 1 to about 5, and the total investor score to about 5. |
| A signed pilot SOW or PO, even small | Outcome 3 or better rises to about 50%. |
| Shadow mode shows deadlines caught that adjusters missed, or a measured penalty and E&O avoidance | Changes the value story from minutes to avoided loss, and the unit economics score from 3 to about 6. |
| Base branch with #2, #3, #8 and #11 merged under human review, CI required and green, the two xfail defects fixed | Hiring "finishing" score from 3 to about 7. Shows the builder lands work. |
| Compliance sign-off on workers' comp first-payment rules for 3–5 more states | The beginning of a defensible rule library. Defensibility score from 3 to about 5. |
| A second TPA on the same legacy system asks for the same workflow | Repeatability. Outcome 5 rises to about 15%, and this is the first venture-relevant signal. |

### Downward

| Milestone | Effect |
| --- | --- |
| Legacy vendor can't provide a write receipt or idempotency, so the product falls back to "draft plus deep link" | The product becomes a reading assistant. The investor case weakens a lot; the engagement still works. |
| Real-model extraction is noisy on faxed or handwritten clinic notes, with citation accuracy under 85% | The core premise is in doubt. The project would need document-AI tuning or human-heavy review, which erodes the time savings. |
| More lines of business or features added before any real-data result | Confirms the scope-discipline concern. The hiring score drops for FDE roles. |
| PRs merged without review, or CI disabled to get green | A strong negative hiring signal. It also raises security and diligence risk. |
| An incorrect deadline reaches an adjuster during shadow mode without being caught by the evals | It's an E&O-class event by the project's own taxonomy, and it hurts trust with compliance. |
| The core claims vendor ships an equivalent deadline assistant | Cuts the window for a standalone product. Pushes the project toward services or a partnership. |

## Leading indicators to track monthly

- The number of real (de-identified) documents processed, and the extraction precision, recall and citation accuracy on them.
- Deadline agreement with adjusters in shadow mode, with every disagreement explained as a model, rule or data issue.
- Legacy integration status: read, change feed, write, receipt.
- Jurisdictions with compliance-signed packs, out of the target set.
- Merged lines versus open lines, the percentage of PRs with human review, and the CI pass rate on the base branch.
- Cost per review on real Foundry tiers, compared with the proposal's illustrative $59 a month.
