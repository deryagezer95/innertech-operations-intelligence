from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from openpyxl import load_workbook
import pytest

from factory_dataset_adapter import (
    FactoryDatasetConversionError,
    build_factory_dataset,
    load_factory_dataset,
)
from factory_workbook_reader import WorkbookIssue, inspect_factory_workbook
from scripts.generate_demo_factory import generate_demo_factory


REFERENCE_DATE = date(2026, 12, 13)


def test_converts_all_factory_sheets_into_typed_domain_records(tmp_path):
    path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)
    preview = inspect_factory_workbook(path)

    dataset = build_factory_dataset(preview)

    assert dataset.reference_date == REFERENCE_DATE
    assert dataset.source_file_name == "factory.xlsx"
    assert dataset.entity_count == 143
    assert len(dataset.source_rows) == 154
    assert sum(row.entity_id is not None for row in dataset.source_rows) == 143
    assert len(dataset.companies) == 1
    assert len(dataset.sites) == 1
    assert len(dataset.customers) == 5
    assert len(dataset.products) == 4
    assert len(dataset.sales_orders) == 5
    assert len(dataset.sales_order_lines) == 5
    assert len(dataset.production_orders) == 5
    assert len(dataset.work_order_operations) == 19
    assert len(dataset.material_requirements) == 13
    assert len(dataset.scenario_cases) == 5


def test_converted_relationships_use_the_same_stable_uuid_references(tmp_path):
    path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)

    first = load_factory_dataset(str(path))
    second = load_factory_dataset(str(path))

    customer = next(item for item in first.customers if item.external_code == "C-1001")
    order = next(item for item in first.sales_orders if item.order_number == "ORD-26001")
    line = next(item for item in first.sales_order_lines if item.sales_order_id == order.id)
    production = next(item for item in first.production_orders if item.production_number == "MO-26001")
    demand = next(item for item in first.production_order_demands if item.production_order_id == production.id)

    assert isinstance(customer.id, UUID)
    assert order.customer_id == customer.id
    assert line.product_id in {product.id for product in first.products}
    assert demand.sales_order_line_id == line.id
    assert order.id == next(item.id for item in second.sales_orders if item.order_number == order.order_number)
    assert production.id == next(item.id for item in second.production_orders if item.production_number == production.production_number)


def test_preserves_decimal_quantities_and_timezone_aware_timestamps(tmp_path):
    path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)

    dataset = load_factory_dataset(str(path))

    order_line = dataset.sales_order_lines[0]
    operation = dataset.work_order_operations[0]
    shift = dataset.shifts[0]

    assert isinstance(order_line.ordered_qty, Decimal)
    assert isinstance(operation.planned_start, datetime)
    assert operation.planned_start.tzinfo is not None
    assert shift.start_local_time.isoformat() == "08:00:00"
    assert dataset.inventory_balances[0].available_qty == (
        dataset.inventory_balances[0].on_hand_qty
        - dataset.inventory_balances[0].reserved_qty
    )


def test_converts_every_operational_entity_family(tmp_path):
    path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)

    dataset = load_factory_dataset(str(path))

    assert len(dataset.work_centers) == 4
    assert len(dataset.machines) == 5
    assert len(dataset.routings) == 4
    assert len(dataset.routing_operations) == 15
    assert len(dataset.operation_events) == 4
    assert len(dataset.work_calendars) == 1
    assert len(dataset.calendar_exceptions) == 1
    assert len(dataset.downtime_events) == 2
    assert len(dataset.materials) == 4
    assert len(dataset.bills_of_materials) == 4
    assert len(dataset.bill_of_material_lines) == 11
    assert len(dataset.inventory_locations) == 1
    assert len(dataset.inventory_balances) == 4
    assert len(dataset.suppliers) == 3
    assert len(dataset.purchase_orders) == 4
    assert len(dataset.purchase_order_lines) == 4
    assert len(dataset.goods_receipts) == 2
    assert len(dataset.goods_receipt_lines) == 2


def test_refuses_to_convert_a_preview_with_validation_issues(tmp_path):
    path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)
    preview = inspect_factory_workbook(path)
    invalid_preview = replace(
        preview,
        issues=(WorkbookIssue("Customers", 2, "customer_id", "Invalid test issue."),),
    )

    with pytest.raises(FactoryDatasetConversionError, match="validation issues"):
        build_factory_dataset(invalid_preview)


def test_reports_domain_model_validation_errors_with_source_row(tmp_path):
    path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)
    workbook = load_workbook(path)
    workbook["SalesOrders"]["G2"] = "2026-12-01"
    workbook.save(path)
    workbook.close()

    preview = inspect_factory_workbook(path)
    assert preview.is_valid

    with pytest.raises(
        FactoryDatasetConversionError,
        match=r"SalesOrders.*row 2.*cannot be before",
    ):
        build_factory_dataset(preview)


def test_scenario_metadata_is_retained_for_later_explanations(tmp_path):
    path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)

    dataset = load_factory_dataset(str(path))

    cases = {case.name: case for case in dataset.scenario_cases}
    assert "CNC downtime" in cases
    assert "DowntimeEvents" in cases["CNC downtime"].evidence_sheets
    metadata = dict(dataset.scenario_metadata)
    assert metadata["dataset_type"].startswith("SYNTHETIC")
    assert metadata["reference_date"] == REFERENCE_DATE.isoformat()