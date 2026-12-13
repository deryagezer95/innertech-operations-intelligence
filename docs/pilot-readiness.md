# Pilot Readiness Guide

## Purpose

Prepare a controlled pilot of **Order-to-Delivery Intelligence** with one manufacturing, trading or export business.

The pilot tests whether the current CSV-based prototype can read the business's order data reliably, surface operational delivery risks, and give a manager useful information for deciding what to review next.

A successful technical run is not, by itself, proof of business value.

## Pilot scope

Included in the current prototype:

- Import one order CSV file.
- Validate the required fields and record formats.
- Classify active orders into overdue, forecast delay risk, low buffer, insufficient data or confirmed on track.
- Separate completed orders from active work.
- Produce portfolio metrics, explanations and recommended action groups.

Not included:

- Direct ERP, CRM or email integration.
- AI extraction from documents or messages.
- Database persistence, automated notifications or automatic changes to business records.
- Automated decisions on behalf of the business.

## Data contract

The importer expects a UTF-8 CSV file (UTF-8 BOM is supported).

| Column | Requirement | Format |
|---|---|---|
| `order_id` | Required | Unique, non-empty identifier |
| `customer` | Required | Non-empty text |
| `product` | Required | Non-empty text |
| `quantity` | Required | Positive whole number |
| `delivery_date` | Required | ISO date: `YYYY-MM-DD` |
| `status` | Required | Non-empty text |
| `estimated_completion_date` | Optional | ISO date or blank |

The importer rejects the full file if validation errors are found; it does not return a partial order list. Duplicate order IDs are checked without case sensitivity.

## Data protection

- Obtain the business's permission before using its data.
- Do not commit customer data, commercially sensitive data or production exports to this public repository.
- Share pilot files only through a channel approved by the business.
- Remove contact details, personal information and fields the prototype does not use.
- Replace customer names and order identifiers with stable pseudonyms when practical, so records can still be reviewed consistently.
- Keep dates and date intervals accurate for a live operational review. If dates are shifted for a test, shift the report's reference date consistently and document the transformation.
- Retain the source file only as long as agreed with the business; delete working copies when the pilot ends.

## Suggested pilot preparation checklist

- [ ] Confirm the business owner and operational reviewer.
- [ ] Agree which order workflow and team are in scope.
- [ ] Agree the data-sharing method and retention period.
- [ ] Obtain a representative CSV export with the seven supported columns.
- [ ] Anonymize identifiers and remove unused personal or confidential fields.
- [ ] Confirm that the export includes active and completed orders where available.
- [ ] Review date formats, status meanings and any local business conventions.
- [ ] Record how the business currently identifies late or at-risk orders.
- [ ] Agree the success measures in [Pilot Measurement Scorecard](pilot-scorecard.md) before reviewing the report.
- [ ] Run the importer and resolve data-quality errors with the data owner.
- [ ] Review every generated risk classification with the operational reviewer.
- [ ] Record useful findings, missed risks, false alarms and follow-up actions.

## Pilot execution

1. Record the export date, report reference date, row count and data owner.
2. Run the current application against the approved CSV file.
3. Save the generated report in the business-approved location.
4. Have the operational reviewer compare each order insight with the business's known order state.
5. Record whether each flagged item is correct and whether the recommended action is useful.
6. Record any known risk the report did not surface.
7. Discuss whether the report changes prioritization or reduces manual review effort.
8. Document limitations and agree whether another iteration is justified.

## Stop conditions

Pause the pilot rather than interpreting an unreliable report when:

- The file's source or permission is unclear.
- Required columns or dates cannot be mapped reliably.
- Status values have an unknown meaning that changes the interpretation of completion.
- The reviewer cannot verify the flagged cases.
- The data contains information that should not have been shared.

## Evidence required to call the pilot complete

A pilot is complete only when the team has:

- A documented data source and scope.
- A validation result and report generated from the approved dataset.
- A manager-reviewed record of correct flags, false positives and missed risks.
- Completed measurement fields in the scorecard.
- A written decision: continue, revise and retest, or stop.

A pilot-ready checklist is preparation, not evidence of customer adoption, product-market fit or production readiness.
