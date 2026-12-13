# InnerTech Operations Intelligence

A local operational-intelligence prototype for B2B order-to-delivery and manufacturing workflows.

## Product direction

**Order-to-Delivery Intelligence** is designed to help manufacturing, trading and export businesses identify delivery risks, understand which orders need attention, and prioritize operational action using the order data they already maintain.

The product is intended to complement existing ERP and spreadsheet workflows, not replace an ERP system.

## Current capabilities

The repository contains two related command-line workflows.

### Original CSV order prototype
- Imports and validates single-order CSV records.
- Classifies delivery health using due dates and available completion estimates.
- Produces a management-facing report with explanations and grouped actions.

### Manufacturing Operations Intelligence prototype
- Validates a 31-worksheet synthetic factory workbook and converts 143 linked entities into canonical records.
- Persists the workbook transactionally in local SQLite, retaining 154 source rows and source-to-entity links.
- Analyses blocked, overdue and queued production operations, current-stock gaps, inbound procurement evidence and estimated work-center capacity.
- Aggregates operational evidence into rule-based customer-order risk levels with explanations and recommended actions.
- Prints an end-to-end management report from the local CLI.

The manufacturing workflow is a synthetic-reference demo, not yet a configurable customer onboarding interface or a production-ready multi-user service. The order-risk levels are rule-based categories, not probabilities or guaranteed delivery predictions.

## Legacy CSV workflow

## CSV input format

By default, the application reads `data/orders.csv`.

| Column | Requirement | Description |
|---|---|---|
| `order_id` | Required | Unique order identifier |
| `customer` | Required | Customer name |
| `product` | Required | Product or item |
| `quantity` | Required | Positive whole number |
| `delivery_date` | Required | Delivery deadline in `YYYY-MM-DD` format |
| `status` | Required | Current order status |
| `estimated_completion_date` | Optional | Estimated completion date in `YYYY-MM-DD` format; may be blank |

The importer supports UTF-8 CSV files, including files with a UTF-8 BOM. Duplicate order IDs are checked without case sensitivity. If any record is invalid, the import is rejected rather than returning a partial order list.

## Run the application

Use Python 3.10 or later.

Create and activate a virtual environment (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Run the report:

```powershell
python src/app.py
```

Run the test suite:

```powershell
python -m pytest -v
```

## Source file inspection (development module)

The standalone source inspector can preview the structure of:

- CSV files (UTF-8, including UTF-8 BOM; common delimiters are detected).
- TSV files.
- Excel workbooks (.xlsx), including multiple worksheets and hidden-sheet indicators.

It reports worksheet names, a candidate header row, column names, a small row preview and structural warnings such as blank or duplicate headers. The first non-empty row is only a candidate: a future onboarding workflow must let the user confirm or select the correct header row.

This module currently inspects files only. It does not import business records, save mapping profiles, write to a database or connect to the command-line reporting workflow.

Install the project dependencies (Excel workbook reader and IANA time-zone database):

```powershell
python -m pip install -r requirements.txt
```

The `tzdata` package supplies IANA time-zone definitions for Windows environments where the operating system does not expose an IANA zone database to Python's `zoneinfo` module.

## Source inspection and column mapping workflow (development modules)

The `source_inspector.py` module previews CSV, TSV and multi-sheet XLSX files. It reports worksheet names, candidate header rows, column labels, sample rows, hidden-sheet indicators and structural warnings.

The `field_mapper.py` module suggests canonical fields for known English and Turkish column labels using an explicit alias catalogue. It deliberately avoids fuzzy matching: unknown labels remain unmatched, ambiguous aliases are flagged, duplicate source columns are held back, and multiple columns targeting one canonical field are marked as a collision.

The `source_mapping_preview.py` module connects these two steps. A caller can inspect a file and receive mapping suggestions for each worksheet in one operation. The `mapping_profile_builder.py` module turns explicit, validated user choices into a `MappingProfile`, and the `mapping_profile_store.py` module persists confirmed profiles in local SQLite with company-scoped retrieval. Suggestions are never auto-accepted. There is not yet a user-facing mapping screen or a multi-user persistence service.

## Source rows and canonical sales-order import (development modules)

The `source_row_reader.py` module reads all non-empty rows from one selected CSV, TSV or XLSX worksheet. The caller supplies the confirmed header row. For an XLSX workbook with one worksheet, its name is inferred; multi-sheet workbooks require an explicit worksheet name. It detects CSV delimiters from the selected header row (so title rows above the header do not confuse detection), retains physical source row numbers, normalizes cell line endings and date-only Excel values, detects duplicate/blank headers and rejects extra values beyond the selected header.

The `sales_order_importer.py` module applies a confirmed `MappingProfile` to the selected worksheet and produces canonical `Customer`, `Product`, `SalesOrder` and `SalesOrderLine` records, along with an `ImportBatch`, row-level validation issues and `SourceRecord` provenance. A one-worksheet Excel workbook can be imported without passing `sheet_name`; a workbook with multiple worksheets requires an explicit selection.

The first import slice requires explicit mappings for order number/date/delivery date/status/currency, customer code/name, product SKU/name/type/base unit, quantity and sales-line unit. Line number and unit price are optional. If line number is not mapped, it is assigned by row order within each order. Dates must be ISO date/datetime values; decimal quantities and prices use a dot decimal separator.

Imports are all-or-nothing at the canonical-record result level: any validation issue marks the batch as rejected and returns no business records, while source-row provenance and issues remain available for review. IDs for customers, products, orders, lines, batches and source rows are deterministic for the same company/site/file/profile inputs, providing a basis for later duplicate-import handling.

The importer returns an **in-memory validated import result**. The separate `operational_store.py` module now persists the first canonical order slice after validation: Company, Site, Customer, Product, SalesOrder, SalesOrderLine, ImportBatch and SourceRecord. Existing company and site records must be registered before an import is saved.

## Confirmed mapping profiles and local persistence (development modules)

The `mapping_profile_builder.py` module converts explicit source-column/canonical-field choices into the `MappingProfile` data model. It validates that selected source columns exist on the chosen worksheet, that source headers are not ambiguous, and that canonical targets are not duplicated. Suggested mappings are never auto-accepted.

The `mapping_profile_store.py` module persists confirmed profiles in a local SQLite database. It supports save, company-scoped lookup, company-scoped listing, profile versioning and duplicate-version protection. A profile can be closed and loaded again after reopening the store.

Example:

```python
from mapping_profile_store import MappingProfileStore

with MappingProfileStore("data/innertech.db") as store:
    store.save(confirmed_profile)
    saved_profile = store.get_by_id(
        confirmed_profile.id,
        company_id=confirmed_profile.company_id,
    )
```

Local SQLite database files are ignored by Git. Keep customer data out of the repository and use the company-scoped methods when reading profiles. This is a local development persistence layer, not yet a multi-user database service. The user-facing mapping/import screen remains pending; the development importer and local operational persistence path are implemented.

## SQLite operational persistence (development module)

The `operational_store.py` module stores the first canonical sales-order import slice in local SQLite. Save a Company and its Site first, build a read-only master preview, collect an explicit choice for every imported customer and product, build a `MasterResolutionPlan`, and pass both the validated import result and plan to `OperationalStore.save_import()`.

Example:

```python
from operational_store import OperationalStore
from master_resolution import build_master_resolution_plan

with OperationalStore("data/innertech.db") as store:
    store.save_company(company)
    store.save_site(site)

    preview = store.preview_master_resolution(import_result)
    plan = build_master_resolution_plan(preview, confirmed_choices)
    saved = store.save_import(import_result, resolution_plan=plan)
    print(saved.status)
```

The import transaction writes customer and product masters, sales-order headers and lines, the import batch, source-row provenance and master-resolution decisions together. Every successful import requires a complete `MasterResolutionPlan` built from the latest store preview and explicit customer/product choices. Linked orders and lines point to the selected existing master IDs. A different source customer code or product SKU is stored as a company-scoped alias after the link is confirmed. Existing canonical master values are never silently overwritten; changed order or line values that conflict with stored records reject the full transaction. Exact repeat imports return `already_imported` when their resolved master targets are unchanged.

The mapping-profile and operational stores can use the same SQLite file. The operational schema is at version 2 and upgrades the first operational schema by adding customer-code aliases, product-SKU aliases and import master-resolution audit records. This remains a local development persistence layer, not a multi-user or production database service. A user-facing mapping/import/review screen, a separate master-data change-approval/update workflow and direct source-row-to-canonical-record links are still pending.

## Customer and product master review (development module)

The `master_resolution.py` module compares a validated import with the company's persisted customer and product masters. `OperationalStore.preview_master_resolution(import_result)` builds a read-only preview. It suggests candidates only from exact normalized customer primary-code/alias or name matches, exact product primary-SKU/alias matches, or an exact normalized product name/type/base-unit identity. It does not use fuzzy matching and never accepts a suggestion automatically. Previously approved aliases are included in later previews.

Each imported master requires an explicit `MasterResolutionChoice`: link to one of the candidates or create a new master when no exact code/SKU conflict exists. `build_master_resolution_plan` validates that every incoming customer and product has exactly one valid choice. 
A suggested candidate ID is only a display hint, not an accepted decision. The caller must collect one explicit choice for each imported customer and product, then submit the resulting plan:

```python
from master_resolution import build_master_resolution_plan

preview = store.preview_master_resolution(import_result)
plan = build_master_resolution_plan(preview, confirmed_choices)
save_result = store.save_import(import_result, resolution_plan=plan)
```

The `OperationalStore.save_import(import_result, resolution_plan=plan)` method revalidates the supplied plan inside the write transaction. It applies approved links to sales-order customer IDs and sales-order-line product IDs, stores alternate codes/SKUs as aliases, and records the decision and resolved target IDs against the import batch. Alias ownership is unique within a company; an alias cannot be reassigned to a different master. Repeating the same import must preserve the same resolved target IDs. A change to those targets is rejected rather than silently redirecting historical data. The plan is applied by the development API; an end-user review screen and a safe, separately approved workflow for changing an existing canonical master are not yet implemented.

## Generate demonstration data

A generator creates ten example orders covering completed, overdue, forecast-risk, low-buffer, on-track and missing-estimate scenarios.

```powershell
python scripts/generate_demo_orders.py
python src/app.py
```

**Note:** The generator overwrites `data/orders.csv`. Back up any business data in that file before running it.

## Report metric definitions

- **Overdue orders:** Active orders whose delivery deadline has passed.
- **Forecast delay risks:** Active orders whose estimated completion date is later than the delivery deadline, excluding orders already classified as overdue.
- **Low-buffer orders:** Active orders estimated to finish on the delivery deadline.
- **Missing completion estimates:** Active orders without an estimated completion date, unless they are already overdue.
- **Confirmed on-track orders:** Active orders with an estimated completion date earlier than the delivery deadline.
- **Deliveries due in the next 3 days:** Active orders due today through three days from the report date.
- **High priority orders:** Active orders at least seven days late.

The delivery-health categories are mutually exclusive in the report, so their counts reconcile to the number of active orders.

## Current limitations

This is a **technical prototype**, not a production-ready SaaS product. The current version:

- Uses a CSV file for the original order prototype and a fixed-schema, synthetic XLSX reference workbook for the manufacturing demo; general customer-workbook onboarding is not yet available.
- Runs through command-line workflows; there is no manager-facing web interface yet.
- Uses local SQLite for operational and mapping-profile persistence; this is not a multi-user or production database service.
- Does not yet connect to email, ERP, CRM or external business systems.
- Does not yet include AI-based document extraction or automated notifications.
- Provides rule-based operational analysis; it does not make decisions or take actions on behalf of a business.
- Has no configured GitHub Actions CI workflow; the latest 402-test verification was run locally.

These are potential future development areas and are not part of the current implemented feature set.

## Development direction

The product will be validated around a narrow operational problem before expanding its scope:

**Service -> Productized Service -> AI Operations System -> SaaS Platform**


## Pilot preparation

The repository includes two working documents for a controlled business pilot:

- [Pilot Readiness Guide](docs/pilot-readiness.md): data contract, privacy handling, preparation checklist, execution steps and completion evidence.
- [Pilot Measurement Scorecard](docs/pilot-scorecard.md): manager review, risk precision/recall, false positives, missed risks, action usefulness and baseline comparison.
- [Pilot Order Review Template](docs/pilot-review-template.csv): a fillable, anonymized order-level review log.

These documents prepare the pilot; they do not mean that a live business pilot has already taken place.

## Product architecture

The next product direction is **Manufacturing Operations Intelligence**: an intelligence layer that connects existing business data and explains order, production-flow, capacity, machine and material risks.

The architecture and staged development target are documented in [Product Architecture](docs/product-architecture.md). This is a roadmap, not a statement that these capabilities are already implemented.

## Market positioning and commercial model

The market-positioning hypothesis, founder-led business risks, adoption-friction strategy and proposed pricing structure are documented in [Market Positioning and Commercial Model](docs/market-positioning-and-commercial-model.md). Pricing is not finalized; it must be validated against customer value, onboarding effort and operating costs.

## Canonical manufacturing data model

The v1 entities, relationships, units, time rules, data lineage, validation rules and incremental implementation slices are documented in [Canonical Manufacturing Data Model](docs/domain-model-v1.md). Python dataclass models for the manufacturing entities are implemented. A reference-factory workbook can be converted to canonical records and persisted transactionally in local SQLite, with company-scoped readback APIs. Read-only production-flow, material-availability and initial seven-day work-center capacity/load analyses now run against persisted records. Full bottleneck diagnosis, general customer-file onboarding, the manager-facing application and production-grade security remain in development.

## Synthetic reference factory dataset

Generate a multi-sheet Excel workbook with linked synthetic company, customer, product, order, production, routing, work-center, machine, material, BOM, inventory, supplier and purchase-order records:

```powershell
python scripts/generate_demo_factory.py
```

The generator writes `data/demo_factory.xlsx`. It uses dates relative to the generation date and includes documented test scenarios for an overdue order, CNC downtime, aluminium shortage, steel allocation pressure and planned maintenance. The workbook contains 31 worksheets and is intended for engineering validation and product demonstration only; it does not contain real company or customer data. The generated workbook is ignored by Git so it remains a local demo fixture.

This dataset is not, by itself, evidence that production, capacity or material analysis engines have been implemented. Those engines must be built and verified separately.

## Run the end-to-end factory analysis demo

After installing dependencies and generating the synthetic workbook, run the complete local analysis flow:

```powershell
python scripts/run_factory_analysis.py
```

The command validates the 31-sheet reference workbook, converts its records to canonical entities, persists the dataset transactionally in local SQLite, then runs production-flow, material-availability and seven-day work-center capacity analysis. It prints a management-oriented report with evidence counts and data-coverage warnings. By default it reads `data/demo_factory.xlsx` and writes to `data/innertech.db`.

Use explicit paths and dates when needed:

```powershell
python scripts/run_factory_analysis.py --workbook data/demo_factory.xlsx --database data/factory-demo.db --analysis-date 2026-12-13 --planning-start 2026-12-14 --horizon-days 7
```

An identical source-file checksum is recognized as an already-imported dataset. The CLI is currently a local synthetic-reference-workbook demo, not yet a general customer workbook onboarding interface or a multi-user service.

## Inspect the synthetic factory workbook

After generating the reference workbook, the read-only structural and relationship validator can be called from Python:

```python
from factory_workbook_reader import inspect_factory_workbook

preview = inspect_factory_workbook("data/demo_factory.xlsx")
print(preview.is_valid, preview.record_count, preview.reference_date)

for issue in preview.issues:
    print(issue.worksheet, issue.row_number, issue.field, issue.message)
```

The reader checks all 31 required worksheets, required headers, duplicate or missing primary keys, declared foreign-key relationships and the scenario reference date. It retains source worksheet row numbers so issues can be traced back to Excel. The reader itself is a read-only validation layer; typed conversion and transactional persistence are provided by the separate adapter and store modules. It is not yet a configurable upload/mapping UI.

## Convert the synthetic workbook to canonical domain records

After validating the synthetic factory workbook, convert it to typed in-memory domain objects:

```python
from factory_dataset_adapter import load_factory_dataset

dataset = load_factory_dataset("data/demo_factory.xlsx")
print(dataset.entity_count)
print(len(dataset.sales_orders), len(dataset.production_orders))
print(len(dataset.material_requirements), len(dataset.purchase_orders))
```

The adapter converts all operational worksheets into the existing `domain_models.py` dataclasses, maps source IDs to stable UUIDs, preserves cross-entity relationships, and retains scenario metadata and original source rows. It refuses a preview with structural or reference issues. The adapter itself is an in-memory conversion step; the separate `FactoryDatasetStore` persists the converted dataset and its source lineage. This is still a strict reference-workbook pipeline, not a general-purpose customer-file importer.

## Persist the validated reference factory workbook (development module)

The typed adapter can be combined with `FactoryDatasetStore` to validate, convert and persist the full synthetic factory workbook in one call:

```python
from factory_dataset_store import FactoryDatasetStore

with FactoryDatasetStore("data/innertech.db") as store:
    result = store.save_factory_workbook("data/demo_factory.xlsx")
    print(result.status, result.total_entities, result.total_source_records)
```

The store extends the existing operational SQLite database and writes the factory's canonical entities, import batch, all worksheet source rows and source-row-to-entity links in one transaction. The file checksum provides exact-repeat detection; re-importing the identical workbook returns `already_imported`. If a record conflicts or a database constraint fails, the transaction rolls back. This remains a local development persistence module, not a multi-user or production database service. Canonical record updates are not performed by this import.

## Read persisted factory operational data

After persisting a reference dataset, the store exposes company-scoped readback methods for production orders, work centers, machines, routings, routing operations, work-order operations, downtime, materials, material requirements, inventory balances, suppliers and purchase orders:

```python
from factory_dataset_store import FactoryDatasetStore

with FactoryDatasetStore("data/innertech.db") as store:
    production = store.list_production_orders_for_company(company_id)
    operations = store.list_work_order_operations_for_company(company_id)
    materials = store.list_materials_for_company(company_id)
    requirements = store.list_material_requirements_for_company(company_id)
    balances = store.list_inventory_balances_for_company(company_id)
```

These APIs return canonical dataclasses and enforce company scope through the owning company/site relationships. Readback tests cover database reopening, relationship and Decimal preservation, calendar/shift persistence, and unknown-company isolation; the user confirmed 376 tests passed after this readback phase.

## Order-level delivery-risk analysis

The order_risk_engine.py module aggregates existing persisted-record findings by customer order. It reports high, medium, low or insufficient-data risk bands, linked production orders, blocked/overdue operations, queued dependencies, shared material-shortage exposure, linked overloaded-capacity days, supporting record IDs and recommended actions.

The current rules flag missed customer delivery dates, blocked/overdue production operations and linked overloaded-capacity estimates as high risk. Queued dependencies and shared material-shortage exposure are medium-risk signals. Missing production-demand links are classified as insufficient data unless a separate high-risk signal already exists. Shared stock shortages are explicitly described as exposure, not as a confirmed order-level material allocation.

The v1 engine does not yet compare future planned production completion with the customer requested-delivery date, calibrate risk using historical outcomes, guarantee that a low-risk order has complete operational evidence, or consolidate repeated recommendations into a deduplicated portfolio action queue. These are the next validation and decision-engine tasks.

### Current risk output from the synthetic demo

| Order | Risk | Main evidence |
|---|---|---|
| ORD-26004 | High | Missed requested date, blocked MILL step, three overdue operations |
| ORD-26002 | High | Three overdue operations and two queued dependencies |
| ORD-26001 | High | Three overdue operations and two queued dependencies |
| ORD-26005 | Medium | Shared aluminium stock-shortage exposure |
| ORD-26003 | Medium | Shared stainless-steel stock-shortage exposure |

These results come from the clearly labelled synthetic dataset and are not real customer outcomes.

## Initial production-flow, material and capacity analysis

The first read-only analysis slice runs against persisted records, not directly against the workbook:

```python
from datetime import date
from factory_dataset_store import FactoryDatasetStore
from factory_analysis import analyze_factory, load_factory_analysis_input

with FactoryDatasetStore("data/innertech.db") as store:
    inputs = load_factory_analysis_input(store, company_id, date.today())
    report = analyze_factory(inputs)

    print(report.blocked_operation_count)
    print(report.overdue_operation_count)
    print(report.material_shortage_count)
    print(report.overloaded_capacity_day_count)

    for finding in report.production_findings:
        print(finding.finding_type, finding.production_number, finding.explanation)

    for finding in report.material_findings:
        print(finding.material_code, finding.status, finding.shortage_qty, finding.explanation)

    for finding in report.capacity_findings:
        print(finding.day, finding.work_center_code, finding.status,
              finding.planned_load_minutes, finding.available_minutes)
```

Production-flow findings use recorded operation status, sequence, planned finish, quantities and linked customer-order evidence to identify explicit blockers, overdue incomplete steps and queued successors behind incomplete predecessors. They do not infer a bottleneck or the root cause of a block.

Material availability compares unallocated production requirements with the latest on-hand stock snapshots less recorded reservations. Open purchase-order lines and receipts are shown separately as inbound evidence; promised quantities are not counted as stock until received. Missing inventory snapshots or incompatible units produce coverage warnings instead of a guessed shortage.

The first capacity slice expands recurring shifts into timezone-aware dates, applies recognized full-closure calendar exceptions, and subtracts recorded downtime. Machine-specific downtime removes one machine's share of a machine-hour work center; it does not shut down the entire center. Future-dated operation load is distributed across the operation's planned working-shift window; overdue incomplete operations are carried into the analysis horizon as a separate backlog estimate. This remains a work-center planning estimate, not finite machine scheduling or confirmed bottleneck diagnosis. The source model does not record breaks, crew headcount, or an explicit routing-time basis, so those assumptions appear as coverage warnings. The user confirmed 402 tests passed for the integrated prototype.

The local end-to-end runner in scripts/run_factory_analysis.py validates the synthetic reference workbook, persists its canonical records, runs production-flow, material, capacity and order-level delivery-risk analyses, and prints a management-oriented report with evidence counts and coverage limitations. The Order Risk Engine links sales orders to production demand, aggregates blocked/overdue/queued operations, material-shortage exposure and overloaded-capacity evidence, then produces deterministic risk bands and recommended actions. These are explainable rules, not probabilities or promised completion dates. The user verified the integrated project locally with 402 passing tests.
