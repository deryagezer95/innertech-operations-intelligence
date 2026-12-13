from datetime import date

from openpyxl import load_workbook
import pytest

from factory_workbook_reader import (
    FactoryWorkbookError,
    inspect_factory_workbook,
)
from scripts.generate_demo_factory import generate_demo_factory


REFERENCE_DATE = date(2026, 12, 13)


def _copy_reference_workbook(tmp_path, name="factory.xlsx"):
    path = generate_demo_factory(tmp_path / name, REFERENCE_DATE)
    return load_workbook(path)


def test_reads_all_reference_factory_worksheets_and_validates_relationships(tmp_path):
    path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)

    result = inspect_factory_workbook(path)

    assert result.is_valid
    assert len(result.sheet_names) == 31
    assert result.reference_date == REFERENCE_DATE
    assert result.record_count == 154
    assert len(result.get_worksheet("SalesOrders").records) == 5
    assert len(result.get_worksheet("WorkOrderOperations").records) == 19


def test_preserves_source_row_numbers_and_original_values(tmp_path):
    path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)

    result = inspect_factory_workbook(path)
    first_order = result.get_worksheet("SalesOrders").records[0]

    assert first_order.row_number == 2
    assert first_order.get("order_number") == "ORD-26001"
    assert first_order.get("requested_delivery_date") == "2026-12-20"


def test_rejects_workbook_missing_a_required_worksheet(tmp_path):
    workbook = _copy_reference_workbook(tmp_path)
    del workbook["WorkCenters"]
    path = tmp_path / "missing-sheet.xlsx"
    workbook.save(path)
    workbook.close()

    with pytest.raises(FactoryWorkbookError, match="WorkCenters"):
        inspect_factory_workbook(path)


def test_rejects_required_header_missing_from_a_worksheet(tmp_path):
    workbook = _copy_reference_workbook(tmp_path)
    workbook["Company"]["B1"] = "company"
    path = tmp_path / "missing-header.xlsx"
    workbook.save(path)
    workbook.close()

    with pytest.raises(FactoryWorkbookError, match="company_name"):
        inspect_factory_workbook(path)


def test_rejects_duplicate_headers_before_reading_records(tmp_path):
    workbook = _copy_reference_workbook(tmp_path)
    workbook["SalesOrderLines"]["B1"] = "sales_order_line_id"
    path = tmp_path / "duplicate-header.xlsx"
    workbook.save(path)
    workbook.close()

    with pytest.raises(FactoryWorkbookError, match="duplicate column headers"):
        inspect_factory_workbook(path)


def test_reports_duplicate_primary_keys_with_source_row_location(tmp_path):
    workbook = _copy_reference_workbook(tmp_path)
    workbook["Customers"]["A3"] = workbook["Customers"]["A2"].value
    path = tmp_path / "duplicate-key.xlsx"
    workbook.save(path)
    workbook.close()

    result = inspect_factory_workbook(path)

    assert not result.is_valid
    assert any(
        issue.worksheet == "Customers"
        and issue.row_number == 3
        and issue.field == "customer_id"
        and "Duplicate primary key" in issue.message
        for issue in result.issues
    )


def test_reports_missing_foreign_keys_with_source_row_location(tmp_path):
    workbook = _copy_reference_workbook(tmp_path)
    workbook["SalesOrders"]["D2"] = "CUS-DOES-NOT-EXIST"
    path = tmp_path / "broken-reference.xlsx"
    workbook.save(path)
    workbook.close()

    result = inspect_factory_workbook(path)

    assert not result.is_valid
    assert any(
        issue.worksheet == "SalesOrders"
        and issue.row_number == 2
        and issue.field == "customer_id"
        and "Customers" in issue.message
        for issue in result.issues
    )


def test_allows_null_optional_machine_reference_when_work_center_exists(tmp_path):
    workbook = _copy_reference_workbook(tmp_path)
    workbook["DowntimeEvents"]["C2"] = None
    path = tmp_path / "optional-machine.xlsx"
    workbook.save(path)
    workbook.close()

    result = inspect_factory_workbook(path)

    assert result.is_valid


def test_requires_downtime_event_to_reference_machine_or_work_center(tmp_path):
    workbook = _copy_reference_workbook(tmp_path)
    workbook["DowntimeEvents"]["C2"] = None
    workbook["DowntimeEvents"]["D2"] = None
    path = tmp_path / "unassigned-downtime.xlsx"
    workbook.save(path)
    workbook.close()

    result = inspect_factory_workbook(path)

    assert not result.is_valid
    assert any(
        issue.worksheet == "DowntimeEvents"
        and issue.row_number == 2
        and issue.field == "machine_id/work_center_id"
        for issue in result.issues
    )


def test_reports_invalid_reference_date_as_a_data_issue(tmp_path):
    workbook = _copy_reference_workbook(tmp_path)
    workbook["ScenarioGuide"]["B3"] = "not-a-date"
    path = tmp_path / "invalid-reference-date.xlsx"
    workbook.save(path)
    workbook.close()

    result = inspect_factory_workbook(path)

    assert not result.is_valid
    assert result.reference_date is None
    assert any(
        issue.worksheet == "ScenarioGuide"
        and issue.row_number == 3
        and issue.field == "value"
        and "valid ISO date" in issue.message
        for issue in result.issues
    )
