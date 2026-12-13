from datetime import date

from openpyxl import load_workbook

from scripts.generate_demo_factory import generate_demo_factory


REFERENCE_DATE = date(2026, 12, 13)


def _rows(workbook, name):
    sheet = workbook[name]
    headers = tuple(cell.value for cell in sheet[1])
    return [dict(zip(headers, values)) for values in sheet.iter_rows(min_row=2, values_only=True)]


def _assert_foreign_key(workbook, source_sheet, source_field, target_sheet, target_field):
    targets = {row[target_field] for row in _rows(workbook, target_sheet)}
    assert all(row[source_field] in targets for row in _rows(workbook, source_sheet))


def test_generator_creates_labeled_multi_sheet_reference_factory(tmp_path):
    path = generate_demo_factory(tmp_path / "demo_factory.xlsx", REFERENCE_DATE)
    workbook = load_workbook(path, data_only=True, read_only=True)
    try:
        values = {row["field"]: row["value"] for row in _rows(workbook, "ScenarioGuide")}
        assert values["dataset_type"].startswith("SYNTHETIC")
        assert values["reference_date"] == REFERENCE_DATE.isoformat()
        assert len(_rows(workbook, "Customers")) == 5
        assert len(_rows(workbook, "Products")) == 4
        assert len(_rows(workbook, "SalesOrders")) == 5
        assert len(_rows(workbook, "ProductionOrders")) == 5
        assert len(_rows(workbook, "WorkOrderOperations")) == 19
        assert len(_rows(workbook, "MaterialRequirements")) == 13
    finally:
        workbook.close()


def test_generated_factory_has_valid_relationships_across_worksheets(tmp_path):
    path = generate_demo_factory(tmp_path / "demo_factory.xlsx", REFERENCE_DATE)
    workbook = load_workbook(path, data_only=True, read_only=True)
    try:
        for source, field, target, target_field in [
            ("Sites", "company_id", "Company", "company_id"),
            ("Customers", "company_id", "Company", "company_id"),
            ("Products", "company_id", "Company", "company_id"),
            ("SalesOrders", "customer_id", "Customers", "customer_id"),
            ("SalesOrderLines", "sales_order_id", "SalesOrders", "sales_order_id"),
            ("SalesOrderLines", "product_id", "Products", "product_id"),
            ("ProductionOrders", "product_id", "Products", "product_id"),
            ("ProductionOrderDemand", "production_order_id", "ProductionOrders", "production_order_id"),
            ("ProductionOrderDemand", "sales_order_line_id", "SalesOrderLines", "sales_order_line_id"),
            ("Machines", "work_center_id", "WorkCenters", "work_center_id"),
            ("RoutingOperations", "routing_id", "Routings", "routing_id"),
            ("RoutingOperations", "work_center_id", "WorkCenters", "work_center_id"),
            ("WorkOrderOperations", "production_order_id", "ProductionOrders", "production_order_id"),
            ("WorkOrderOperations", "routing_operation_id", "RoutingOperations", "routing_operation_id"),
            ("WorkOrderOperations", "machine_id", "Machines", "machine_id"),
            ("OperationEvents", "work_order_operation_id", "WorkOrderOperations", "work_order_operation_id"),
            ("BOMs", "product_id", "Products", "product_id"),
            ("BOMLines", "bom_id", "BOMs", "bom_id"),
            ("BOMLines", "material_id", "Materials", "material_id"),
            ("MaterialRequirements", "production_order_id", "ProductionOrders", "production_order_id"),
            ("MaterialRequirements", "material_id", "Materials", "material_id"),
            ("InventoryBalances", "material_id", "Materials", "material_id"),
            ("InventoryBalances", "inventory_location_id", "InventoryLocations", "inventory_location_id"),
            ("PurchaseOrders", "supplier_id", "Suppliers", "supplier_id"),
            ("PurchaseOrderLines", "purchase_order_id", "PurchaseOrders", "purchase_order_id"),
            ("PurchaseOrderLines", "material_id", "Materials", "material_id"),
            ("GoodsReceipts", "purchase_order_id", "PurchaseOrders", "purchase_order_id"),
            ("GoodsReceiptLines", "goods_receipt_id", "GoodsReceipts", "goods_receipt_id"),
            ("GoodsReceiptLines", "purchase_order_line_id", "PurchaseOrderLines", "purchase_order_line_id"),
            ("GoodsReceiptLines", "inventory_location_id", "InventoryLocations", "inventory_location_id"),
            ("Shifts", "work_calendar_id", "WorkCalendars", "work_calendar_id"),
            ("CalendarExceptions", "work_calendar_id", "WorkCalendars", "work_calendar_id"),
        ]:
            _assert_foreign_key(workbook, source, field, target, target_field)
    finally:
        workbook.close()


def test_reference_scenarios_include_material_shortage_downtime_and_overdue_order(tmp_path):
    path = generate_demo_factory(tmp_path / "demo_factory.xlsx", REFERENCE_DATE)
    workbook = load_workbook(path, data_only=True, read_only=True)
    try:
        orders = _rows(workbook, "SalesOrders")
        overdue = [row for row in orders if row["requested_delivery_date"] < REFERENCE_DATE.isoformat()]
        assert any(row["order_number"] == "ORD-26004" for row in overdue)

        requirements = [row for row in _rows(workbook, "MaterialRequirements") if row["material_id"] == "MAT-001"]
        required = sum(float(row["required_qty"]) for row in requirements)
        allocated = sum(float(row["allocated_qty"]) for row in requirements)
        balance = next(row for row in _rows(workbook, "InventoryBalances") if row["material_id"] == "MAT-001")
        assert required > allocated
        assert float(balance["on_hand_qty"]) < required

        po = next(row for row in _rows(workbook, "PurchaseOrderLines") if row["material_id"] == "MAT-001")
        assert po["promised_date"] > min(row["required_at"][:10] for row in requirements)
        assert any(row["machine_id"] == "MCH-020" and row["planned"] is False for row in _rows(workbook, "DowntimeEvents"))
        assert any(row["status"] == "blocked" for row in _rows(workbook, "WorkOrderOperations"))
        assert len(_rows(workbook, "ScenarioCases")) >= 5
    finally:
        workbook.close()


def test_generator_rebases_due_and_promised_dates(tmp_path):
    next_date = date(2027, 1, 13)
    path = generate_demo_factory(tmp_path / "demo_factory.xlsx", next_date)
    workbook = load_workbook(path, data_only=True, read_only=True)
    try:
        orders = _rows(workbook, "SalesOrders")
        overdue = next(row for row in orders if row["order_number"] == "ORD-26004")
        aluminium_po = next(row for row in _rows(workbook, "PurchaseOrderLines") if row["material_id"] == "MAT-001")
        guide = {row["field"]: row["value"] for row in _rows(workbook, "ScenarioGuide")}
        assert guide["reference_date"] == next_date.isoformat()
        assert overdue["requested_delivery_date"] == "2027-01-12"
        assert aluminium_po["promised_date"] == "2027-01-19"
    finally:
        workbook.close()