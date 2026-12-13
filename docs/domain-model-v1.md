# InnerTech Canonical Manufacturing Data Model — v1

**Status:** Architecture specification with an in-progress implementation. Python dataclass models exist for the organization, demand, production, capacity, materials/procurement and source-lineage entities described below. CSV/TSV/XLSX inspection, selected-sheet reading, mapping confirmation, the first sales-order import workflow and its initial local persistence are implemented. Explicit customer/product master choices are applied transactionally to order/line relationships; alternate codes and SKUs are stored as company-scoped aliases, and decisions are recorded by import batch. The reference factory's canonical manufacturing records are also persisted transactionally through `FactoryDatasetStore` in local SQLite, with company-scoped readbacks for production, routing, calendar, capacity, material and procurement entities. This is a development persistence layer, not a production multi-tenant database.

## 1. Design objectives

The canonical model must let InnerTech combine different customer spreadsheets and system exports without forcing every customer to adopt one InnerTech-specific workbook.

The model must:

- Represent the relationships between customer demand, production, work-center capacity, machines, materials and suppliers.
- Preserve the source file, worksheet and row behind imported values.
- Distinguish planned values, estimates, actual events and calculated insights.
- Make incomplete data explicit rather than inventing values.
- Support one company with one or more production sites.
- Allow a first implementation with one site and a limited subset of entities, then expand without redesigning the whole model.
- Keep the current order-to-delivery prototype operational while the new model is introduced.

## 2. Modeling rules

### 2.1 Identifiers

Every canonical record has an immutable internal ID. Use UUIDs for internal IDs.

Business identifiers such as order number, SKU, machine code and supplier code are stored separately as external codes or their relevant business-code field. They are not assumed globally unique; uniqueness is scoped to the company or site and source system where appropriate.

Imported source identifiers must be retained so that a record can be traced back to the originating system.

### 2.2 Time and date

- Delivery commitments and supplier promised dates are calendar dates when the source supplies only a date.
- Actual and planned operation events use timestamps with timezone information.
- Store timestamps consistently in UTC; retain the source timezone or site timezone used to interpret local timestamps.
- Work calendars and shifts use the production site's local timezone.
- Never silently convert a date-only commitment into a timestamp or infer a shift calendar that the business did not provide.

### 2.3 Quantities, units and money

- Quantities use decimal-capable numeric storage; do not assume every manufactured or purchased quantity is an integer.
- Every quantity has an explicit unit of measure (UOM).
- Store operation durations in a consistent base unit (seconds) and display them in suitable units.
- Store currency amounts with an explicit ISO currency code and decimal precision; do not combine different currencies without a recorded conversion rate and effective date.
- Avoid floating-point arithmetic for quantities, costs and rates where exact decimal arithmetic is required.

### 2.4 Status and provenance

- Canonical statuses use documented internal values.
- Source-specific status labels are preserved in import provenance and mapped through a customer/source mapping profile.
- Do not treat an unknown source status as active, complete or cancelled without an explicit mapping decision.
- Every imported value should be traceable to an import batch, source file, worksheet (when relevant) and source row/record.
- Calculated insights must record the report reference time, rule/version and source records used.

## 3. Entity groups

The table below defines the v1 target. Some entities are required only when the corresponding analysis module is enabled.

### 3.1 Organization and source lineage

| Entity | Key fields | Purpose |
|---|---|---|
| Company | id, name, base_currency, default_timezone | Customer organization / data boundary |
| Site | id, company_id, code, name, timezone, address_region | Factory or operating location |
| SourceSystem | id, company_id, name, system_type | Origin such as ERP, spreadsheet process or MRP export |
| MappingProfile | id, company_id, source_system_id, name, version, mapping_definition | Reusable mapping from source columns and values to canonical fields |
| ImportBatch | id, company_id, source_system_id, mapping_profile_id, imported_at, source_file_name, checksum, status | One import attempt and its validation outcome |
| SourceRecord | id, import_batch_id, sheet_name, row_number, source_record_key, raw_payload | Original row-level provenance |

A source row can contribute to one or more canonical records. Canonical records should retain one or more SourceRecord links, not only a filename string.

### 3.2 Customers, products and demand

| Entity | Key fields | Purpose |
|---|---|---|
| Customer | id, company_id, external_code, name, active | Buyer/customer account |
| Product | id, company_id, sku, name, product_type, base_uom, active | Finished good, intermediate or item |
| SalesOrder | id, company_id, site_id, customer_id, order_number, order_date, requested_delivery_date, status, currency | Commercial order header |
| SalesOrderLine | id, sales_order_id, line_number, product_id, ordered_qty, uom, unit_price | Ordered product and quantity |

An order header may contain multiple lines. Delivery and production analysis should use line-level quantities and commitments when available. If the source provides only a header-level due date, preserve that fact and do not pretend it is line-specific.

### 3.3 Production definition and execution

| Entity | Key fields | Purpose |
|---|---|---|
| BillOfMaterial | id, product_id, version, status, effective_from, effective_to | Versioned material recipe for a product |
| BillOfMaterialLine | id, bom_id, material_id, quantity_per, uom, scrap_factor | Material quantity required per parent product |
| Routing | id, product_id, version, status, effective_from, effective_to | Ordered set of production operations |
| RoutingOperation | id, routing_id, sequence, operation_code, work_center_id, setup_time_seconds, cycle_time_seconds, output_uom | Standard production step |
| ProductionOrder | id, company_id, site_id, production_number, product_id, planned_qty, completed_qty, planned_start, planned_finish, status | Work required to manufacture a product |
| ProductionOrderDemand | id, production_order_id, sales_order_line_id, allocated_qty, uom | Links production supply to one or more customer order lines |
| WorkCenter | id, site_id, code, name, capacity_uom, active | Production area or shared resource group |
| Machine | id, site_id, work_center_id, code, name, machine_type, active | Specific production equipment |
| WorkOrderOperation | id, production_order_id, routing_operation_id, sequence, work_center_id, machine_id, planned_start, planned_finish, actual_start, actual_finish, planned_qty, completed_qty, status | Actual/planned execution of a production step |
| OperationEvent | id, work_order_operation_id, event_type, occurred_at, quantity, reason_code, notes | Append-only operation history such as started, paused, resumed, completed or quantity reported |

A production order may serve one or more sales order lines. The ProductionOrderDemand link makes this relationship explicit.

A work-center operation may not have a specific machine assigned yet. A missing machine assignment must not be interpreted as machine failure or machine unavailability.

### 3.4 Capacity and downtime

| Entity | Key fields | Purpose |
|---|---|---|
| WorkCalendar | id, site_id, name, timezone | Calendar defining working availability |
| Shift | id, work_calendar_id, name, weekday, start_local_time, end_local_time, effective_from, effective_to | Recurring shift template |
| CalendarException | id, work_calendar_id, start_at, end_at, exception_type, reason | Holiday, planned closure or one-off availability change |
| DowntimeEvent | id, site_id, work_center_id, machine_id, start_at, end_at, downtime_type, planned, reason_code | Recorded equipment or work-center unavailability |

Available capacity is derived from the assigned calendar and shifts, adjusted for calendar exceptions and downtime. Do not store an unexplained single capacity figure when it can be derived from underlying availability records.

A confirmed bottleneck requires evidence beyond high utilization alone. Relevant evidence may include queue growth, waiting time, throughput loss, operation lateness and delivery impact over a defined time window.

### 3.5 Materials, inventory and procurement

| Entity | Key fields | Purpose |
|---|---|---|
| Material | id, company_id, material_code, name, base_uom, active | Raw material or component |
| InventoryLocation | id, site_id, code, name | Warehouse or stock location |
| InventoryBalance | id, material_id, inventory_location_id, on_hand_qty, reserved_qty, as_of_at | Recorded inventory snapshot |
| MaterialRequirement | id, production_order_id, work_order_operation_id, material_id, required_qty, allocated_qty, uom, required_at | Material demand for production |
| Supplier | id, company_id, supplier_code, name, active | Supplier account |
| PurchaseOrder | id, company_id, site_id, supplier_id, po_number, order_date, status, currency | Procurement order header |
| PurchaseOrderLine | id, purchase_order_id, line_number, material_id, ordered_qty, uom, promised_date | Supplier commitment for a material line |\n| GoodsReceipt | id, purchase_order_id, received_at, supplier_document_number | A recorded supplier delivery event; supports multiple/partial receipts per purchase order |\n| GoodsReceiptLine | id, goods_receipt_id, purchase_order_line_id, inventory_location_id, received_qty, uom | Quantity received against a purchase-order line and put into a location |

InventoryBalance is a time-stamped snapshot, not a complete inventory ledger. If a source provides movements or lots, those can be added later as separate entities. Actual received quantities should be derived by summing GoodsReceiptLine events linked to a PurchaseOrderLine; do not maintain a second manually updated receipt total on the purchase-order line.

Material shortage analysis must account for units, reservations, required dates and the relevant production demand. Do not compare quantities with incompatible units.

## 4. Relationship map

The primary trace from a customer commitment to a possible production constraint is:

    Customer
      └── SalesOrder
            └── SalesOrderLine
                  └── ProductionOrderDemand
                        └── ProductionOrder
                              ├── WorkOrderOperation
                              │     ├── WorkCenter
                              │     │     └── Machine
                              │     ├── OperationEvent
                              │     └── DowntimeEvent (via work center or machine)
                              └── MaterialRequirement
                                    └── Material
                                          ├── InventoryBalance
                                          └── PurchaseOrderLine
                                                └── Supplier\n                                                └── GoodsReceipt\n                                                      └── GoodsReceiptLine

The product and its active BOM and Routing versions define what materials and operations are expected. Work calendars and shifts define when capacity is available.

## 5. Integrity and validation rules

1. Every child record must belong to the same company/site boundary as its parent relationship.
2. Business codes must be unique within their documented scope, not assumed globally unique.
3. Ordered, planned, completed, received, reserved and allocated quantities must be non-negative; completed/received amounts may not exceed their relevant totals unless the business explicitly supports overproduction or over-receipt.
4. Effective date ranges for BOM and Routing versions must be valid and non-ambiguous for the production date.
5. A WorkOrderOperation must reference a valid production order and work center. A machine assignment, if present, must be compatible with that work center.
6. Actual finish must not precede actual start. Planned finish must not precede planned start.
7. Downtime end must not precede downtime start. Open downtime events may have no end time and must be treated as ongoing.
8. Inventory balances, material requirements and purchase quantities must use compatible units or an explicit conversion.
9. Unknown source statuses, ambiguous dates and unmapped units must be surfaced as data-quality issues.
10. Missing optional production or capacity data disables only the analyses that depend on it; it must not invalidate otherwise usable order data.
11. Re-importing the same source file must not silently duplicate canonical records. Matching and update rules must be based on company, source system, source key and mapping/version rules.\n12. A purchase-order line may have multiple partial receipt events. Cumulative received quantity is derived from its GoodsReceiptLine records.\n13. UUID references in the current dataclasses do not by themselves prove that referenced records exist or belong to the same company/site. Enforce those cross-record and tenant-boundary rules in the repository/service layer before production use.
14. Derived insights must be reproducible from source record references, report date/time and rule version.

## 6. Analysis dependencies

| Analysis | Required core entities |
|---|---|
| Order delivery health | SalesOrder, SalesOrderLine, Customer and estimate/actual completion data |
| Production progress | ProductionOrder, WorkOrderOperation, OperationEvent |
| Work-in-progress by stage | ProductionOrder, WorkOrderOperation and operation status/timestamps |
| Work-center load | WorkOrderOperation, WorkCenter, WorkCalendar, Shift and CalendarException |
| Machine downtime impact | Machine, WorkCenter, DowntimeEvent and affected operations |
| Material shortage | MaterialRequirement, Material, InventoryBalance and compatible UOM |
| Supplier delay impact | PurchaseOrderLine, Supplier, MaterialRequirement and required dates |
| Order-to-cause trace | ProductionOrderDemand links plus the relevant operation/material/capacity records |

An analysis must expose which prerequisites were present, missing or inferred. Inferred relationships require user confirmation or a clearly marked confidence level.

## 7. Incremental implementation plan

Do not build every entity at once. Implement the model in verified slices while retaining the existing order-to-delivery tests.

### Slice 1 — Reference factory foundation
- Company, Site, Customer and Product.
- SalesOrder and SalesOrderLine.
- WorkCenter and Machine.
- ProductionOrder and ProductionOrderDemand.
- [x] Generate a coherent 31-worksheet synthetic factory dataset with stable relationships, scenario notes and date-relative operational events.

### Slice 2 — Production flow
- [x] Routing, RoutingOperation, WorkOrderOperation and OperationEvent canonical records.
- [x] Planned versus actual production progress and work-in-progress status analysis.
- [x] Identify explicit blockers, overdue incomplete operations and queued successors.

### Slice 3 — Capacity and downtime
- [x] Company-scoped readback for WorkCalendar, Shift and CalendarException records.
- [x] Initial seven-day work-center load/capacity estimate using routing setup/cycle standards, remaining quantities, recurring shifts, full-closure exceptions and downtime.
- [ ] Finite machine-level scheduling, richer downtime/crew/break calendars and bottleneck confirmation using queue, throughput and delivery-impact history.

### Slice 4 — Materials and procurement
- [x] Material, BOM and BOM lines.
- [x] InventoryLocation and InventoryBalance.
- [x] MaterialRequirement, Supplier, PurchaseOrder and PurchaseOrderLine.
- [x] Current-stock exposure analysis with inbound purchase-order/receipt evidence kept separate from on-hand stock.

### Slice 5 — Import lineage
- [x] In-memory SourceSystem, MappingProfile, ImportBatch and SourceRecord models.
- [x] CSV/TSV/XLSX structure inspection and per-sheet mapping suggestions.
- [x] Explicit mapping confirmation validation and MappingProfile construction.
- [x] Local SQLite persistence for confirmed mapping profiles, with company-scoped reads and version uniqueness.
- [x] Read all rows from one selected worksheet with original row-number provenance, selected-header delimiter detection, normalized cell line endings and date-only Excel values; infer a single-sheet workbook name and require explicit selection for multi-sheet workbooks.
- [x] First sales-order import slice: Customer, Product, SalesOrder and SalesOrderLine construction, row-level validation and ImportBatch/SourceRecord creation in memory.
- [x] Local SQLite persistence for Company, Site, Customer, Product, SalesOrder, SalesOrderLine, ImportBatch and SourceRecord, with company/site checks, relational constraints and transactional writes.
- [x] Exact repeat-import detection using deterministic batch identity; reuse unchanged canonical records across different source files and reject changed values without overwriting.
- [x] Non-mutating customer/product master-resolution preview against company-scoped persisted records, with exact normalized match rules and ambiguity indicators.
- [x] Validation of explicit link-existing/create-new choices; suggestions are never auto-accepted.
- [x] Apply approved master choices transactionally to sales-order customer and sales-line product references.
- [x] Persist company-scoped customer-code and product-SKU aliases; reuse them as candidate matches on later imports.
- [x] Persist import-level master-resolution decisions and reject repeat imports that would change the previously resolved target IDs.
- [x] Read the 31-sheet synthetic reference-factory workbook with required-sheet/header checks, primary-key validation, declared foreign-key checks, reference-date validation and original worksheet row provenance (read-only).
- [x] Convert validated reference workbook worksheets into all current canonical manufacturing dataclasses using deterministic UUIDs and preserve scenario metadata in memory.
- [x] Persist all converted factory entities transactionally in the shared operational SQLite database, with exact-file-checksum idempotency and rollback on conflicts.
- [x] Preserve all original worksheet rows as source records and link canonical source rows directly to their typed entity IDs.
- [x] Verify company-scoped readback APIs for production orders, work centers, machines, routings, operations, downtime, materials, inventory, suppliers and procurement (user confirmed 376 tests passed).
- [x] Verify evidence-based production-flow, material-availability and initial seven-day work-center capacity/load analyses against persisted records (user confirmed 392 tests passed).
- [x] Verify the end-to-end synthetic factory analysis CLI and manager-oriented report formatter (user confirmed 402 tests passed locally).
- [x] Add an explainable order-risk v1 that links sales orders to production demand and aggregates blocked/overdue operations, queued dependencies, material-shortage exposure and overloaded-capacity evidence; include recommended actions and evidence IDs (user confirmed 402 tests passed locally).
- [ ] Compare planned production completion with requested customer delivery dates and harden evidence-completeness checks before assigning low risk.
- [ ] Consolidate repeated order recommendations into a deduplicated, prioritized portfolio action queue.
- [ ] Provide a user-facing review screen and separately approved workflow for canonical master updates; complete configurable import orchestration.

## 8. Explicit compatibility rule

The existing src/order_model.py and CSV loader are part of the first working prototype. Do not replace or rename them as part of the first domain-model commit.

Introduce the new canonical model alongside the existing code. Add adapters and migrate one analysis slice at a time. Keep the original order-to-delivery tests green throughout the transition; add domain-model tests before connecting the new model to the reporting engine. The user confirmed 364 tests passed after the typed in-memory adapter was added, then 372 after transactional factory persistence, and 376 after company-scoped readback APIs. The initial production-flow/material analysis and seven-day capacity/load estimate were integrated and verified. The end-to-end CLI and Order Risk Engine v1 were subsequently integrated; the user confirmed 402 passing tests locally.

## 9. Current implementation status

The repository retains the original single-order CSV loader, rule-based delivery-risk and priority logic, and CLI report. Alongside that prototype, the current branch now contains Python dataclass models for:

- Company, Site, Customer and Product.
- SalesOrder, SalesOrderLine, ProductionOrder and ProductionOrderDemand.
- WorkCenter, Machine, Routing and RoutingOperation.
- WorkOrderOperation and OperationEvent.
- WorkCalendar, Shift, CalendarException and DowntimeEvent.
- Material, BillOfMaterial, BillOfMaterialLine and MaterialRequirement.
- InventoryLocation, InventoryBalance, Supplier, PurchaseOrder and PurchaseOrderLine.
- GoodsReceipt and GoodsReceiptLine for partial supplier deliveries.
- SourceSystem, MappingProfile, ImportBatch and SourceRecord for source lineage.

The user confirmed 376 tests after company-scoped readback APIs, 392 after production-flow/material/capacity analysis and 402 after end-to-end CLI and order-level risk integration. The user also ran the local synthetic end-to-end demo and verified order-level findings for five sample orders.

Implemented alongside the canonical models: structural inspection of CSV, TSV and multi-sheet XLSX files; deterministic English/Turkish column-mapping suggestions; per-worksheet mapping previews; explicit confirmation validation; local SQLite persistence for confirmed mapping profiles; full selected-worksheet row reading with selected-header delimiter detection and Excel sheet/date handling; a first sales-order import adapter; and a local SQLite operational store for Company, Site, Customer, Product, SalesOrder, SalesOrderLine, ImportBatch and SourceRecord. The operational store enforces the first company/site relationships, saves each validated import transactionally, recognizes exact repeat imports and refuses silent overwrites when existing canonical values change. Confirmed master-resolution plans are applied to customer/product foreign keys, company-scoped alternate codes/SKUs are stored and reused for future match previews, and import-level decisions are retained for audit. A synthetic 31-worksheet reference-factory workbook generator is implemented and tested. A strict, read-only multi-sheet reader verifies required tabs and headers, primary keys, declared foreign keys, downtime targets and the scenario reference date, while retaining source row numbers. A typed in-memory adapter converts the operational sheets into the existing manufacturing dataclasses, assigns stable UUIDs and retains scenario metadata and source rows. `FactoryDatasetStore` extends the shared operational SQLite database and persists all converted entities, source records and row-to-entity links as a single transaction. Identical file checksums are idempotent; conflicting values or relational constraints roll back the import. The generated reference workbook currently persists 143 canonical entities and 154 original worksheet rows. This remains local development persistence. Company-scoped typed readback APIs for production orders, work centers, machines, routings, routing operations, work-order operations, downtime, materials, material requirements, inventory, suppliers, purchase orders, production demands, supplier receipts, work calendars, shifts and calendar exceptions are implemented. The user confirmed 376 tests passed after the earlier readback phase. The read-only analysis layer identifies blocked/overdue production operations, queued successors and material stock gaps using persisted records; open purchase orders and receipt quantities remain separate inbound evidence. The initial capacity engine adds a seven-day work-center estimate using routing standards, remaining operation quantities, shift calendars, closure exceptions and recorded downtime. Machine-specific downtime subtracts one machine's capacity share, while center-level downtime subtracts the full work center. Results retain operation/downtime evidence IDs and warn when assumptions or required data are missing. It is not finite machine scheduling or confirmed bottleneck diagnosis. The user confirmed 392 tests passed for the initial capacity slice. The end-to-end CLI and report formatter were verified as part of a 402-test passing suite. Order Risk Engine v1 now adds order-level rule bands, explanations, source evidence IDs and recommended actions. A generalized end-user mapping/import/review UI, separately approved canonical master updates, a manager-facing application and production-grade access/security controls remain pending.

This document is the v1 design contract and an implementation status snapshot. Model availability must not be confused with a complete operational capability.
