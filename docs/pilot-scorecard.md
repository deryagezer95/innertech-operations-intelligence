# Pilot Measurement Scorecard

Use this scorecard with [Pilot Readiness Guide](pilot-readiness.md). Agree the measurement window, baseline and acceptance criteria with the business **before** reviewing the system's results.

Do not change the criteria halfway through the pilot to make the outcome look better.

## 1. Pilot context

| Field | Value |
|---|---|
| Business / pilot code | |
| Workflow and team in scope | |
| Operational reviewer | |
| Data export date | |
| Report reference date | |
| Number of rows submitted | |
| Number of valid orders imported | |
| Measurement window | |
| Existing process / baseline | |

## 2. Core measures

| Measure | Definition | Result |
|---|---|---|
| Import acceptance | Did the file import successfully after agreed corrections? Record valid rows and rejected rows. | |
| Classification coverage | Number of active orders assigned one of the report's delivery-health categories. | |
| Confirmed-risk recall | Confirmed overdue or forecast-delay cases flagged by the system divided by all confirmed overdue or forecast-delay cases found in the manager review. | |
| Flag precision | System-flagged overdue or forecast-delay cases confirmed by the manager divided by all system-flagged overdue or forecast-delay cases reviewed. | |
| False negatives | Confirmed overdue or forecast-delay cases not surfaced by the system. | |
| False positives | System-flagged overdue or forecast-delay cases the reviewer determines are not actual risks. | |
| Action usefulness | Recommended actions the reviewer considers useful divided by recommended actions reviewed. | |
| Review time | Time required to review the same order set with the existing process versus with the report. | |
| Decision lead time | When a material risk became visible under the existing process versus when the report surfaced it. Record only where timestamps or reliable evidence exist. | |

**Calculation notes**

- Do not treat missing completion estimates as confirmed delivery risks. Track them as data-quality issues requiring review.
- Review overdue and forecast-delay cases separately as well as together; the report intentionally separates already-overdue orders from future forecast risks.
- Low-buffer orders should be reviewed as a separate category.
- If there are no confirmed risk cases in the sample, precision and recall cannot be meaningfully calculated. Record `N/A`, not zero.
- With a small pilot sample, always report raw counts beside percentages.

## 3. Order-level review log

Create one row per order reviewed. Use anonymized order identifiers. A fillable CSV starter is available at [Pilot Order Review Template](pilot-review-template.csv).

| Order ID | Manager-confirmed condition | System classification | Correct? | Useful action? | False positive / missed risk? | Notes |
|---|---|---|---|---|---|---|
| | | | | | | |

## 4. Baseline comparison

Record the current workflow before using the report.

| Question | Existing process | With the report |
|---|---|---|
| How are late orders identified? | | |
| How are forecast risks identified? | | |
| Who reviews the order list? | | |
| How long does the review take? | | |
| How are actions prioritized and communicated? | | |
| What important information is commonly missed? | | |

Use comparable order sets and time windows where possible. Note any differences that make the comparison unfair.

## 5. Reviewer feedback

- Which insight was most useful?
- Which classification or explanation was confusing?
- Which important risk was missing?
- Which alert was unnecessary?
- Did the report change what the reviewer looked at first?
- What would prevent the team from using this report again?

## 6. Pilot decision

Choose one outcome after reviewing the evidence.

- [ ] **Continue:** The data is usable, the reviewed insights are sufficiently reliable for the agreed use, and the report provides practical value.
- [ ] **Revise and retest:** The pilot exposed fixable data, rule, explanation or workflow problems.
- [ ] **Stop:** The available data or observed value does not justify continuing in the current scope.

### Decision record

| Field | Value |
|---|---|
| Decision | |
| Evidence supporting the decision | |
| Main limitations | |
| Required changes | |
| Owner | |
| Next review date | |

## 7. Interpretation guardrails

- A successful import proves only that the file passed the current validation rules.
- A passing automated test suite proves expected software behavior for tested cases; it does not prove business accuracy.
- Manager review is the reference for pilot classification assessment, and disagreements must be documented rather than hidden.
- Time savings and decision improvements require a measured baseline; do not infer them from a positive reaction.
- Do not claim product-market fit, customer adoption or production readiness from one pilot.
