# InnerTech Manufacturing Operations Intelligence

## 1. Product definition

**Manufacturing Operations Intelligence (MOI)** is an operational decision-support layer for manufacturing, trading and export SMEs. It consolidates data already held in spreadsheets and business systems, evaluates order, production, capacity, machine and material risks, and explains which operational constraints may affect delivery commitments.

The product complements existing ERP, MRP and MES systems. It is not intended to replace transaction processing, accounting, inventory ledgers, shop-floor control or the customer's system of record.

**Order-to-Delivery Intelligence** remains the first module within this broader product.

## 2. Product principles

1. **Adapt to the business's data.** Do not require every customer to manually rebuild their records in one InnerTech CSV format.
2. **Normalize before analysis.** Convert imported sources into a documented canonical model before applying business rules.
3. **Evidence before explanation.** Every risk explanation must point to source fields, events or calculations that support it.
4. **Expose uncertainty.** Missing or incomplete inputs must result in a coverage warning or an unavailable analysis, not an invented conclusion.
5. **Human decision support.** Recommend and prioritize actions; do not silently change orders, inventory, production schedules or supplier commitments.
6. **Incremental onboarding.** A business can start with order data and enable production, capacity and material insights only when the required data is available.
7. **Security by design.** Customer data must not be committed to the public repository or used beyond the agreed purpose and retention period.

## 3. User-facing data onboarding

### 3.1 Initial supported source formats

- Excel workbooks (.xlsx), including multiple worksheets.
- CSV and TSV exports.
- Structured exports produced by ERP, MRP, inventory or production-planning systems when they can be exported to the formats above.

The first onboarding experience should let a user upload existing files, preview worksheets and columns, map source columns to InnerTech fields, review validation issues, and save a reusable mapping profile for the same source layout.

Column-name inference may suggest mappings, but ambiguous mappings require user confirmation. The product must not imply that every workbook can be interpreted without configuration. Suggestions should be conservative and explainable: unknown labels remain unmatched, duplicate source headers are flagged, and competing source columns for one canonical field require user resolution.

### 3.2 Later connectors

- PDF purchase orders, production documents and delivery documents.
- Email and attachment extraction.
- Direct ERP/MRP/MES APIs and scheduled imports.
- Machine/IoT telemetry where a customer has suitable, authorized data.

These are later capabilities, not current prototype features. Each connector needs its own parsing, validation, permissions and failure handling.

### 3.3 Canonical data model

The current single-order CSV is a small input contract for the first prototype. It is not the target customer-facing data format.

The normalized model should be relational and support at least these entities:

| Entity | Purpose |
|---|---|
| Company / site | Customer organization and operating/factory location boundary |\n| Source system / mapping profile | Origin of imported records and reusable source-column mapping |\n| Import batch / source record | Import attempt and row-level provenance back to file, sheet and row |\n| Customer | Customer identity and delivery relationship |
| Product | Finished good or sellable item |
| Sales order / order line | Customer demand, quantity and requested delivery |
| Production order | Manufacturing demand linked to one or more sales order lines |
| Bill of materials | Materials and quantities needed for a product |
| Routing / routing operation | Ordered production steps and standard operation times |
| Work center | Production area or shared capacity resource |
| Machine / equipment | Specific equipment assigned to work or a work center |
| Work order / operation execution | Planned and actual work, quantities, status and timestamps |
| Shift / work calendar | Available working time, planned closures and shifts |
| Downtime event | Equipment or work-center unavailability and reason |
| Inventory balance | Available, reserved and on-hand quantity by material/location |
| Material requirement | Material demand linked to a production order or operation |
| Purchase order / line | Ordered material, supplier and promised receipt |
| Supplier | Supplier identity and lead-time relationship |

Not every customer must provide every entity. The onboarding process should report which analyses are supported by the available data.

## 4. Analysis modules

### Module A — Order-to-Delivery Intelligence

Inputs: order lines, requested delivery dates, order status and estimated completion data.

Outputs:
- Overdue and forecast delivery risks.
- Low delivery buffer.
- Missing or inconsistent dates and status.
- Prioritized order review queue.
- Evidence-backed explanation for each classification.

This module evolves the existing prototype.

### Module B — Production Flow Intelligence

Inputs: production orders, routing operations, work orders, operation status, planned/actual start and finish times, quantities and work-center assignment.

Outputs:
- Work waiting between operations.
- Orders delayed at a production step.
- Planned-versus-actual operation duration variance.
- Work-in-progress by stage.
- Potential flow constraints and late-operation alerts.

### Module C — Capacity and Bottleneck Intelligence

Inputs: work centers, machines, routing requirements, remaining standard/planned hours, shifts, calendars, current load and downtime.

Initial calculations:
- Required workload by work center and time window.
- Available capacity by work center and time window.
- Load-to-capacity ratio.
- Queue size and waiting time where timestamps exist.
- Lost capacity associated with recorded downtime.
- Operations whose capacity constraints threaten order due dates.

A bottleneck should not be declared from utilization alone. The system should combine capacity load with queue, waiting-time, throughput and delivery-impact evidence where available. If the necessary history is missing, label the result as a capacity warning or possible constraint, not a confirmed root cause.

### Module D — Material and Supplier Intelligence

Inputs: bills of materials, material requirements, inventory balances, reservations, purchase orders, supplier promised dates and receipts.

Outputs:
- Material shortages against scheduled production demand.
- Orders exposed to a shortage.
- Purchase orders arriving after the required date.
- Inventory coverage and expected replenishment gaps.
- Supplier delays that may affect production or delivery.

### Module E — Operational Decision Layer

Connects the previous modules to answer:
- Which customer orders are at risk?
- Which production operation or work center contributes to the risk?
- Is the constraint capacity, recorded downtime, material availability, supplier timing or missing information?
- Which action should be reviewed first?
- What evidence supports the recommendation, and how complete is that evidence?

Each recommendation should include the relevant order, constraint, evidence, severity, confidence/coverage and suggested human follow-up.

## 5. Data coverage and confidence

Analyses must be gated by minimum data requirements.

| Analysis | Minimum data needed |
|---|---|
| Order delivery risk | Order, due date, status and a usable completion estimate or actual completion data |
| Production flow | Production/work orders, operation sequence, work-center assignment and timestamps/status |
| Capacity load | Work-center calendar/capacity plus remaining or planned operation hours |
| Machine downtime impact | Machine/work-center assignment, downtime intervals and affected production work |
| Material shortage | Material requirements/BOM, inventory availability/reservations and demand timing |
| Supplier delay impact | Purchase-order lines, promised dates, actual/expected receipt dates and linked material demand |

Do not use sensor-based predictive maintenance claims unless suitable machine telemetry and validated failure labels are available. Historical downtime reporting is a separate, more modest capability.

## 6. Product experience

The target product experience should include:

1. **Data workspace:** upload sources, inspect worksheets, map columns and resolve data-quality issues.
2. **Operations overview:** total orders, at-risk deliveries, production load, open constraints and material risks.
3. **Order detail:** trace an at-risk customer order through production operations and material dependencies.
4. **Work-center view:** compare available capacity, scheduled load, queue and downtime.
5. **Materials view:** identify shortages and late replenishment affecting production.
6. **Action queue:** prioritized recommendations with explanations and review status.
7. **Audit and evidence:** show which input records and calculations produced each insight.

A dashboard is a target product capability; the current application remains a command-line prototype.

## 7. Delivery roadmap

### Phase 0 — Product and data architecture
- Confirm product boundary and module definitions.
- Define canonical entities, relationships, IDs, units, timestamps and status vocabularies.
- Define data-quality, provenance, coverage and confidence rules.
- Document sample source layouts and mapping behavior.

### Phase 1 — Reference manufacturing dataset
- Generate a coherent synthetic factory dataset with linked customers, products, orders, bills of materials, production orders, routings, work centers, machines, calendars, work-order events, downtime, stock and supplier purchase orders.
- Ensure the records reconcile across modules and include deliberate test scenarios.
- Clearly label generated records as synthetic.

### Phase 2 — Flexible data ingestion
- Support multi-sheet Excel and multiple CSV/TSV files.
- Build source preview, field mapping, validation and saved mapping profiles.
- Preserve source-file and row provenance.
- Add import summaries and actionable data-quality errors.

### Phase 3 — Operational data foundation
- Implement the normalized domain model and persistence layer.
- Establish stable relationships between customer orders, production orders, operations, materials and suppliers.
- Add repeatable import and update behavior.

### Phase 4 — Intelligence engines
- Harden the current order-to-delivery engine.
- Add production flow analysis.
- Add capacity and bottleneck analysis.
- Add material and supplier risk analysis.
- Connect findings into evidence-backed order-level explanations.

### Phase 5 — Manager-facing application
- Build the data workspace, dashboard, order drill-down, work-center and material views, and action queue.
- Add user access controls, audit history and safe data handling.

### Phase 6 — Verification and pilot
- Test with synthetic datasets and suitable public benchmark data.
- Verify edge cases, missing data, conflicting records and time/calendar behavior.
- Only then approach a pilot business with a concrete demonstrable workflow.
- Conduct an authorized, anonymized pilot and measure errors, missed risks, action usefulness and review-time change.

## 8. Public and synthetic data policy

Public datasets can support engineering tests, but they do not replace an integrated customer dataset.

The UCI AI4I 2020 Predictive Maintenance Dataset contains 10,000 synthetic industrial-style records and is available under CC BY 4.0. It can help test selected machine-condition and failure-analysis components, but it does not provide the linked sales orders, routings, work-center schedules, inventory, supplier commitments and actual shop-floor history required for an end-to-end factory scenario.

For end-to-end product development, InnerTech should create and maintain its own coherent synthetic reference factory dataset. Each generated row must be traceable to its generation rules and must never be presented as customer or real factory data.

## 9. Current implementation checkpoint

The current branch contains an earlier working command-line prototype, canonical Python data-models, source-file inspection, deterministic column-mapping suggestions, per-worksheet mapping previews, explicit mapping confirmation, local SQLite persistence for mapping profiles, full selected-sheet row reading, a validated sales-order importer, and an initial SQLite operational store for the first order-data slice. The user confirmed 343 tests passed after the master-resolution preview and plan-validation layer, approved customer/product linking, company-scoped aliases, decision audit records and schema version 2 migration. A synthetic reference-factory workbook generator and four integrity/scenario tests were added, and the user confirmed 347 tests passed. A read-only 31-sheet workbook reader validates required worksheets/headers, primary keys, all declared foreign-key relationships and the scenario reference date while preserving source row numbers. A typed in-memory adapter converts all operational tabs into the existing domain dataclasses, uses deterministic UUIDs to preserve relationships, retains scenario metadata and all 154 source worksheet rows; seven adapter tests were added. A transactional `FactoryDatasetStore` now extends the existing operational SQLite database to persist all 143 canonical entities, an import manifest, all source rows and 143 row-to-entity links, with exact-file-checksum idempotency and rollback on conflicts. Eight persistence tests were added, and the user confirmed 372 tests passed. Company-scoped readback methods for production orders, work centers, machines, routings, shop-floor operations, downtime, materials, requirements, inventory balances, suppliers, purchase orders, work calendars, shifts and calendar exceptions are implemented; the user confirmed 376 tests passed before the capacity slice. Read-only analysis now identifies explicit/overdue production-operation issues, queued successors, material stock gaps and inbound PO/receipt context. The initial capacity engine estimates seven-day work-center load against calendar-adjusted capacity, applies full-closure exceptions and machine/work-center downtime, and retains operation/downtime evidence IDs. The user confirmed 392 tests passed after the Windows time-zone database dependency was added. A local end-to-end runner now validates the reference workbook, persists it, runs production-flow, material and capacity analyses, and prints a manager-oriented report. Five CLI tests have been added; local verification is pending with 397 total tests expected.

Implemented model groups include organization/customer/product, sales demand, production orders and operation flow, work centers and machines, calendars and downtime, BOM/material requirements, stock snapshots, suppliers and purchase orders, partial goods-receipt events, and source/import lineage.

The source inspector previews CSV, TSV and multi-sheet XLSX structure. The field mapper suggests canonical fields from a curated English/Turkish alias list. The source-mapping preview combines inspection and suggestions per worksheet. The mapping-profile builder accepts explicit source-column/canonical-field confirmations, and the profile store persists confirmed profiles locally with company-scoped reads. The source-row reader reads a selected worksheet, infers the sheet name only when an XLSX workbook has exactly one sheet, detects a delimited-file separator from the selected header row, preserves source row numbers and normalizes line endings/date-only values. The sales-order importer applies a confirmed profile and builds Customer, Product, SalesOrder and SalesOrderLine objects, plus an ImportBatch, SourceRecord provenance and row-level validation issues. The OperationalStore persists Company, Site, Customer, Product, SalesOrder, SalesOrderLine, ImportBatch and SourceRecord in local SQLite. A validated import is saved atomically; exact repeat imports are idempotent, unchanged canonical entities are reused across source files, and changed values raise a conflict instead of silently overwriting records. The `master_resolution.py` module builds a non-mutating preview against persisted customer/product masters using exact normalized primary-code/alias, name or product-identity matches, marks ambiguous candidates and validates explicit link/create-new choices. Suggestions are not auto-accepted. `OperationalStore.save_import` revalidates and applies the approved plan in the same transaction as the import: sales orders and order lines are linked to the selected canonical masters, alternate codes/SKUs are persisted as company-scoped aliases, and the batch stores the incoming-to-resolved master decisions. Later previews can recognize previously approved aliases. Re-imports are checked against the previously resolved target IDs. Still pending: a generalized user-facing import/review workflow for arbitrary customer files, separately approved canonical-master updates, a manager-facing application and production-grade access/security controls. The original order-to-delivery CLI remains separate from the newer persisted manufacturing analysis. The new analysis is read-only and evidence-backed, but its capacity output is a planning estimate rather than finite machine scheduling or a confirmed bottleneck diagnosis. The new local runner is a synthetic-reference demo workflow, not yet a configurable customer onboarding or multi-user service.

A synthetic reference-factory generator creates a clearly labelled 31-worksheet workbook with date-relative scenarios for an overdue order, CNC downtime, aluminium shortage, steel allocation pressure and planned maintenance; its output is ignored by Git. The read-only `factory_workbook_reader.py` validates all required sheets, headers, primary keys, foreign-key references and the reference date while preserving worksheet row numbers. `factory_dataset_adapter.py` converts the validated workbook into canonical dataclasses using deterministic UUIDs. `FactoryDatasetStore` persists all 143 canonical entities, 154 source rows and 143 row-to-entity links in the shared operational SQLite database, atomically and with exact-file idempotency/rollback. The user confirmed 372 tests for the persistence pipeline and 376 after company-scoped readbacks. `factory_analysis.py` runs production-flow and material-availability rules against persisted records. `factory_capacity_engine.py` adds an initial seven-day work-center load estimate using routing standards, recurring shifts, full-closure exceptions and recorded downtime. Machine-specific downtime reduces one machine's capacity share; work-center downtime reduces the full center. The output includes coverage warnings for missing calendars, unknown capacity units, unmodelled breaks/headcount and other assumptions. It does not perform finite scheduling or establish a confirmed bottleneck. Nine capacity tests have been added; local verification is pending with 392 total tests expected. A configurable upload/mapping/review workflow for arbitrary customer workbooks, separately approved canonical master updates, direct source-row-to-entity linkage for generic customer imports, a manager-facing UI and production-grade security remain future work.

## 10. Explicit non-goals

The product will not initially:
- Replace ERP, MRP, MES, accounting or warehouse-management systems.
- Execute production schedules or issue machine commands autonomously.
- Change inventory balances, purchase orders or customer commitments.
- Claim predictive maintenance without suitable telemetry and validation.
- Claim a confirmed bottleneck when the available records show only a possible capacity constraint.
- Claim production readiness, customer adoption or product-market fit based only on tests or synthetic demonstrations.

## 11. Definition of a credible first complete product

A first complete demonstrable product is reached when a user can:

1. Upload a realistic multi-sheet Excel workbook and/or related CSV exports without manually rebuilding them into the old single-order CSV.
2. Map and validate the source fields with clear error reporting.
3. Import linked order, production, work-center, machine and material records into the canonical model.
4. See order delivery risks and trace supported risks to production capacity, recorded downtime or material/supplier constraints.
5. Review evidence-backed recommendations in a manager-facing interface.
6. Export or share a report without exposing unrelated customer data.
7. Reproduce the same analysis from the same source data and report date.

This definition is a development target, not a claim that the current prototype already meets it.
