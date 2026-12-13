"""Create a linked, fully synthetic multi-sheet reference-factory workbook."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

COMPANY, SITE = "CO-DEMO-001", "SITE-MRS-001"
TRT = timezone(timedelta(hours=3), name="TRT")


def _date(anchor: date, offset: int) -> str:
    return (anchor + timedelta(days=offset)).isoformat()


def _time(anchor: date, offset: int, hour: int, minute: int = 0) -> str:
    value = datetime.combine(anchor + timedelta(days=offset), time(hour, minute), TRT)
    return value.isoformat(timespec="minutes")


def _build_data(anchor: date):
    """Return worksheet headers, rows and scenario notes with stable IDs."""
    tables = {}

    def add(name, headers, rows):
        tables[name] = (headers.split(), rows)

    add("Company", "company_id company_name base_currency default_timezone", [
        (COMPANY, "Anadolu Precision Components (Synthetic)", "TRY", "Europe/Istanbul")
    ])
    add("Sites", "site_id company_id site_code site_name timezone", [
        (SITE, COMPANY, "MRS-01", "Mersin Machining and Assembly Plant (Synthetic)", "Europe/Istanbul")
    ])
    add("Customers", "customer_id company_id external_code customer_name active", [
        ("CUS-001", COMPANY, "C-1001", "Aegean Pump Systems", True),
        ("CUS-002", COMPANY, "C-1002", "Northstar Industrial", True),
        ("CUS-003", COMPANY, "C-1003", "Cedar Process Equipment", True),
        ("CUS-004", COMPANY, "C-1004", "Meridian Engineering", True),
        ("CUS-005", COMPANY, "C-1005", "Atlas Fluid Technologies", True),
    ])
    add("Products", "product_id company_id sku product_name product_type base_uom active", [
        ("PRD-001", COMPANY, "FG-PH-100", "Pump Housing", "finished_good", "pcs", True),
        ("PRD-002", COMPANY, "FG-MB-200", "Mounting Bracket", "finished_good", "pcs", True),
        ("PRD-003", COMPANY, "FG-VB-300", "Valve Body", "finished_good", "pcs", True),
        ("PRD-004", COMPANY, "FG-AF-400", "Assembly Frame", "finished_good", "pcs", True),
    ])

    orders = [
        ("SO-001", "ORD-26001", "CUS-001", "PRD-001", 100, -8, 7, "released"),
        ("SO-002", "ORD-26002", "CUS-002", "PRD-002", 250, -7, 4, "in_progress"),
        ("SO-003", "ORD-26003", "CUS-003", "PRD-003", 80, -3, 14, "confirmed"),
        ("SO-004", "ORD-26004", "CUS-004", "PRD-004", 50, -10, -1, "in_progress"),
        ("SO-005", "ORD-26005", "CUS-005", "PRD-001", 60, -2, 10, "new"),
    ]
    add("SalesOrders", "sales_order_id company_id site_id customer_id order_number order_date requested_delivery_date status currency", [
        (oid, COMPANY, SITE, cid, number, _date(anchor, od), _date(anchor, due), status, "TRY")
        for oid, number, cid, _pid, _qty, od, due, status in orders
    ])
    add("SalesOrderLines", "sales_order_line_id sales_order_id line_number product_id ordered_qty uom unit_price", [
        (f"{oid}-L01", oid, 1, pid, qty, "pcs", 1250 if pid == "PRD-001" else 620)
        for oid, _number, _cid, pid, qty, *_ in orders
    ])

    production = [
        ("PROD-001", "MO-26001", "PRD-001", 100, 40, "in_progress", -5, 2, "SO-001"),
        ("PROD-002", "MO-26002", "PRD-002", 250, 80, "in_progress", -4, 1, "SO-002"),
        ("PROD-003", "MO-26003", "PRD-003", 80, 0, "released", 1, 5, "SO-003"),
        ("PROD-004", "MO-26004", "PRD-004", 50, 20, "delayed", -7, -2, "SO-004"),
        ("PROD-005", "MO-26005", "PRD-001", 60, 0, "planned", 3, 7, "SO-005"),
    ]
    add("ProductionOrders", "production_order_id company_id site_id production_number product_id planned_qty completed_qty status planned_start planned_finish", [
        (pid, COMPANY, SITE, number, product, qty, done, status, _time(anchor, start, 8), _time(anchor, finish, 17))
        for pid, number, product, qty, done, status, start, finish, _so in production
    ])
    add("ProductionOrderDemand", "demand_id production_order_id sales_order_line_id allocated_qty uom", [
        (f"POD-{i:03d}", pid, f"{so}-L01", qty, "pcs")
        for i, (pid, _num, _product, qty, *_rest, so) in enumerate(production, 1)
    ])

    work_centers = [
        ("WC-010", SITE, "010", "Laser Cutting", "machine_hours", True),
        ("WC-020", SITE, "020", "CNC Machining", "machine_hours", True),
        ("WC-030", SITE, "030", "Assembly", "labor_hours", True),
        ("WC-040", SITE, "040", "Quality Control", "labor_hours", True),
    ]
    add("WorkCenters", "work_center_id site_id work_center_code work_center_name capacity_uom active", work_centers)
    machine_rows = [
        ("MCH-010", SITE, "WC-010", "LASER-01", "Fiber Laser 01", "laser_cutter", True),
        ("MCH-020", SITE, "WC-020", "CNC-01", "CNC Mill 01", "cnc_mill", True),
        ("MCH-021", SITE, "WC-020", "CNC-02", "CNC Mill 02", "cnc_mill", True),
        ("MCH-030", SITE, "WC-030", "ASM-01", "Assembly Cell 01", "assembly_cell", True),
        ("MCH-040", SITE, "WC-040", "QA-01", "Inspection Station 01", "inspection_station", True),
    ]
    add("Machines", "machine_id site_id work_center_id machine_code machine_name machine_type active", machine_rows)

    route_specs = {
        "PRD-001": [(10, "CUT", "WC-010", 900, 30), (20, "MILL", "WC-020", 1200, 45), (30, "ASSEMBLE", "WC-030", 600, 90), (40, "INSPECT", "WC-040", 300, 20)],
        "PRD-002": [(10, "CUT", "WC-010", 600, 25), (20, "MILL", "WC-020", 900, 35), (30, "ASSEMBLE", "WC-030", 400, 70), (40, "INSPECT", "WC-040", 240, 15)],
        "PRD-003": [(10, "CUT", "WC-010", 800, 28), (20, "MILL", "WC-020", 1000, 42), (30, "INSPECT", "WC-040", 300, 18)],
        "PRD-004": [(10, "CUT", "WC-010", 700, 32), (20, "MILL", "WC-020", 1000, 48), (30, "ASSEMBLE", "WC-030", 650, 100), (40, "INSPECT", "WC-040", 300, 22)],
    }
    add("Routings", "routing_id product_id version status effective_from effective_to", [
        (f"RT-{product}", product, "1.0", "active", _date(anchor, -180), "")
        for product in route_specs
    ])
    route_ops, route_lookup = [], {}
    for product, operations in route_specs.items():
        for seq, code, wc, setup, cycle in operations:
            row = (f"ROP-{product}-{seq:02d}", f"RT-{product}", seq, code, wc, setup, cycle, "pcs")
            route_ops.append(row)
            route_lookup[(product, seq)] = row
    add("RoutingOperations", "routing_operation_id routing_id sequence operation_code work_center_id setup_time_seconds cycle_time_seconds output_uom", route_ops)

    states = {
        "PROD-001": {10: (100, "completed"), 20: (40, "in_progress"), 30: (0, "queued"), 40: (0, "queued")},
        "PROD-002": {10: (250, "completed"), 20: (80, "in_progress"), 30: (0, "queued"), 40: (0, "queued")},
        "PROD-003": {10: (0, "planned"), 20: (0, "planned"), 30: (0, "planned")},
        "PROD-004": {10: (50, "completed"), 20: (20, "blocked"), 30: (0, "queued"), 40: (0, "queued")},
        "PROD-005": {10: (0, "planned"), 20: (0, "planned"), 30: (0, "planned"), 40: (0, "planned")},
    }
    machine_by_wc = {"WC-010": "MCH-010", "WC-020": "MCH-020", "WC-030": "MCH-030", "WC-040": "MCH-040"}
    work_ops = []
    for pid, number, product, qty, _done, _status, start, _finish, _so in production:
        for seq, (done, status) in states[pid].items():
            route = route_lookup[(product, seq)]
            op_offset = start + max(0, seq // 10 - 1)
            actual_start = _time(anchor, start, 8) if status in {"completed", "in_progress", "blocked"} else ""
            actual_finish = _time(anchor, start, 16) if status == "completed" else ""
            work_ops.append((f"WOO-{pid}-{seq:02d}", pid, route[0], seq, route[4], machine_by_wc[route[4]], qty, done, status, _time(anchor, op_offset, 8), _time(anchor, op_offset, 17), actual_start, actual_finish))
    add("WorkOrderOperations", "work_order_operation_id production_order_id routing_operation_id sequence work_center_id machine_id planned_qty completed_qty status planned_start planned_finish actual_start actual_finish", work_ops)
    add("OperationEvents", "operation_event_id work_order_operation_id event_type occurred_at quantity reason_code notes", [
        ("EVT-001", "WOO-PROD-001-20", "operation_started", _time(anchor, -2, 8, 15), "", "", "Synthetic CNC start."),
        ("EVT-002", "WOO-PROD-001-20", "quantity_completed", _time(anchor, -1, 15, 30), 40, "", "Partial quantity reported."),
        ("EVT-003", "WOO-PROD-002-20", "operation_started", _time(anchor, -3, 9), "", "", "Synthetic CNC queue scenario."),
        ("EVT-004", "WOO-PROD-004-20", "operation_blocked", _time(anchor, -2, 11), "", "MATERIAL_WAIT", "Waiting for material release."),
    ])

    add("WorkCalendars", "work_calendar_id site_id calendar_name timezone", [
        ("CAL-MRS-01", SITE, "Mersin Standard Weekday Shift", "Europe/Istanbul")
    ])
    add("Shifts", "shift_id work_calendar_id shift_name weekday start_local_time end_local_time effective_from effective_to", [
        (f"SHIFT-{day + 1}", "CAL-MRS-01", "Day Shift", day, "08:00", "17:00", _date(anchor, -180), "")
        for day in range(5)
    ])
    add("CalendarExceptions", "calendar_exception_id work_calendar_id start_at end_at exception_type reason", [
        ("CAL-EX-001", "CAL-MRS-01", _time(anchor, 5, 8), _time(anchor, 5, 17), "planned_closure", "Synthetic planned plant maintenance day.")
    ])
    add("DowntimeEvents", "downtime_event_id site_id machine_id work_center_id start_at end_at downtime_type planned reason_code", [
        ("DT-001", SITE, "MCH-020", "WC-020", _time(anchor, -1, 10), _time(anchor, 1, 14), "unplanned_breakdown", False, "SPINDLE_FAULT"),
        ("DT-002", SITE, "MCH-010", "WC-010", _time(anchor, 4, 13), _time(anchor, 4, 15), "planned_maintenance", True, "PREVENTIVE_SERVICE"),
    ])

    materials = [
        ("MAT-001", COMPANY, "RM-AL-6061", "Aluminium billet 6061", "kg", True),
        ("MAT-002", COMPANY, "RM-ST-304", "Stainless steel sheet 304", "kg", True),
        ("MAT-003", COMPANY, "RM-FST-M8", "M8 fastener kit", "pcs", True),
        ("MAT-004", COMPANY, "RM-COAT-BLK", "Black protective coating", "L", True),
    ]
    add("Materials", "material_id company_id material_code material_name base_uom active", materials)
    bom_specs = {
        "PRD-001": [("MAT-001", 1.5, "kg", .02), ("MAT-003", 4, "pcs", 0)],
        "PRD-002": [("MAT-002", 2, "kg", .02), ("MAT-003", 4, "pcs", 0), ("MAT-004", .08, "L", 0)],
        "PRD-003": [("MAT-002", 1.25, "kg", .02), ("MAT-003", 2, "pcs", 0)],
        "PRD-004": [("MAT-002", 2, "kg", .02), ("MAT-001", .5, "kg", .02), ("MAT-003", 8, "pcs", 0), ("MAT-004", .15, "L", 0)],
    }
    add("BOMs", "bom_id product_id version status effective_from effective_to", [
        (f"BOM-{product}", product, "1.0", "active", _date(anchor, -180), "") for product in bom_specs
    ])
    bom_lines = []
    for product, lines in bom_specs.items():
        for line, (material, qty, uom, scrap) in enumerate(lines, 1):
            bom_lines.append((f"BOML-{product}-{line:02d}", f"BOM-{product}", line, material, qty, uom, scrap))
    add("BOMLines", "bom_line_id bom_id line_number material_id quantity_per uom scrap_factor", bom_lines)

    allocations = {
        "PROD-001": {"MAT-001": 40, "MAT-003": 400},
        "PROD-002": {"MAT-002": 300, "MAT-003": 1000, "MAT-004": 20},
        "PROD-003": {"MAT-002": 100, "MAT-003": 160},
        "PROD-004": {"MAT-001": 25, "MAT-002": 100, "MAT-003": 400, "MAT-004": 7.5},
        "PROD-005": {"MAT-001": 15, "MAT-003": 240},
    }
    requirements, allocated_totals = [], {row[0]: 0 for row in materials}
    index = 1
    for pid, _number, product, qty, _done, _status, start, *_ in production:
        for material, per_unit, uom, scrap in bom_specs[product]:
            allocated = allocations[pid].get(material, 0)
            required = qty * per_unit * (1 + scrap)
            allocated_totals[material] += allocated
            requirements.append((f"REQ-{index:03d}", pid, material, required, allocated, uom, _time(anchor, start, 8), ""))
            index += 1
    add("MaterialRequirements", "material_requirement_id production_order_id material_id required_qty allocated_qty uom required_at work_order_operation_id", requirements)
    add("InventoryLocations", "inventory_location_id site_id location_code location_name", [
        ("INV-MAIN-01", SITE, "RAW-MAIN", "Main Raw Material Store")
    ])
    on_hand = {"MAT-001": 100, "MAT-002": 600, "MAT-003": 2500, "MAT-004": 40}
    units = {row[0]: row[4] for row in materials}
    add("InventoryBalances", "inventory_balance_id material_id inventory_location_id on_hand_qty reserved_qty uom as_of_at", [
        (f"BAL-{material}", material, "INV-MAIN-01", on_hand[material], allocated_totals[material], units[material], _time(anchor, 0, 7))
        for material in on_hand
    ])

    add("Suppliers", "supplier_id company_id supplier_code supplier_name active", [
        ("SUP-001", COMPANY, "S-2001", "Bosphorus Metals Supply", True),
        ("SUP-002", COMPANY, "S-2002", "Marmara Industrial Components", True),
        ("SUP-003", COMPANY, "S-2003", "Anatolia Surface Materials", True),
    ])
    po_specs = [
        ("PO-001", "PUR-26001", "SUP-002", -2, "confirmed", "MAT-001", 200, 6),
        ("PO-002", "PUR-26002", "SUP-001", -4, "partially_received", "MAT-002", 300, 2),
        ("PO-003", "PUR-26003", "SUP-002", -3, "confirmed", "MAT-003", 500, 1),
        ("PO-004", "PUR-26004", "SUP-003", -1, "confirmed", "MAT-004", 60, 3),
    ]
    add("PurchaseOrders", "purchase_order_id company_id site_id supplier_id po_number order_date status currency", [
        (po, COMPANY, SITE, supplier, number, _date(anchor, ordered), status, "TRY")
        for po, number, supplier, ordered, status, _mat, _qty, _promise in po_specs
    ])
    add("PurchaseOrderLines", "purchase_order_line_id purchase_order_id line_number material_id ordered_qty uom promised_date", [
        (f"{po}-L01", po, 1, material, qty, units[material], _date(anchor, promised))
        for po, _number, _supplier, _ordered, _status, material, qty, promised in po_specs
    ])
    add("GoodsReceipts", "goods_receipt_id purchase_order_id received_at supplier_document_number", [
        ("GR-001", "PO-002", _time(anchor, -1, 14), "SYN-GRN-26001"),
        ("GR-002", "PO-003", _time(anchor, -1, 11), "SYN-GRN-26002"),
    ])
    add("GoodsReceiptLines", "goods_receipt_line_id goods_receipt_id purchase_order_line_id inventory_location_id received_qty uom", [
        ("GRL-001", "GR-001", "PO-002-L01", "INV-MAIN-01", 100, "kg"),
        ("GRL-002", "GR-002", "PO-003-L01", "INV-MAIN-01", 500, "pcs"),
    ])

    scenarios = [
        ("CNC downtime", "CNC-01 downtime overlaps the reference date; linked operations are active, planned or blocked.", "DowntimeEvents; WorkOrderOperations"),
        ("Aluminium shortage", "Required aluminium exceeds allocated quantity and on-hand stock; the open PO is promised after the first affected need date.", "MaterialRequirements; InventoryBalances; PurchaseOrderLines"),
        ("Steel allocation pressure", "Steel demand is partially allocated; its PO has a partial receipt and an outstanding balance.", "MaterialRequirements; InventoryBalances; GoodsReceipts"),
        ("Overdue order", "ORD-26004 has a requested delivery date before the reference date and a delayed production order.", "SalesOrders; ProductionOrders"),
        ("Planned maintenance", "A future plant closure and laser maintenance event reduce planned availability in the sample horizon.", "CalendarExceptions; DowntimeEvents"),
    ]
    return tables, scenarios


def _format_sheet(sheet):
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    fill = PatternFill("solid", fgColor="24324A")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    sheet.row_dimensions[1].height = 28
    for cells in sheet.columns:
        width = min(max(max((len(str(c.value or "")) for c in cells[:100]), default=10) + 2, 12), 48)
        sheet.column_dimensions[get_column_letter(cells[0].column)].width = width


def generate_demo_factory(output_path: str | Path | None = None, reference_date: date | None = None) -> Path:
    """Generate a synthetic reference factory with linked records and test cases."""
    anchor = date.today() if reference_date is None else reference_date
    path = Path(output_path) if output_path is not None else Path(__file__).resolve().parents[1] / "data" / "demo_factory.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    tables, scenarios = _build_data(anchor)

    workbook = Workbook()
    guide = workbook.active
    guide.title = "ScenarioGuide"
    for row in [
        ("field", "value"),
        ("dataset_type", "SYNTHETIC - NOT REAL CUSTOMER OR FACTORY DATA"),
        ("reference_date", anchor.isoformat()),
        ("company", "Anadolu Precision Components (Synthetic)"),
        ("site", "Mersin Machining and Assembly Plant (Synthetic)"),
        ("purpose", "Engineering validation and product demonstration only."),
        ("date_handling", "Operational dates and timestamps are relative to reference_date."),
    ]:
        guide.append(row)
    cases = workbook.create_sheet("ScenarioCases")
    cases.append(("scenario", "description", "evidence_sheets"))
    for row in scenarios:
        cases.append(row)
    for name, (headers, rows) in tables.items():
        sheet = workbook.create_sheet(name)
        sheet.append(headers)
        for row in rows:
            sheet.append(row)
    for sheet in workbook.worksheets:
        _format_sheet(sheet)
    workbook.save(path)
    workbook.close()
    return path


if __name__ == "__main__":
    path = generate_demo_factory()
    print(f"Synthetic factory workbook generated: {path}")
    print("Dataset type: SYNTHETIC - NOT REAL CUSTOMER OR FACTORY DATA")