from openpyxl import Workbook
import pytest

from field_mapper import FieldDefinition
from source_mapping_preview import (
    SourceInspectionError,
    inspect_and_suggest_mappings,
)


def test_integrates_csv_inspection_with_english_and_turkish_mappings(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        "Sipariş No;Müşteri;Delivery Date;Qty;Internal Note\n"
        "SO-201;Adana Makine;2026-12-20;12;priority customer\n",
        encoding="utf-8-sig",
    )

    result = inspect_and_suggest_mappings(path)

    assert result.file_name == "orders.csv"
    assert result.file_format == "csv"
    sheet = result.sheets[0]
    assert sheet.name == "Data"
    assert sheet.header_row == 1
    assert [item.canonical_field for item in sheet.suggestions] == [
        "sales_order.order_number",
        "customer.name",
        "sales_order.requested_delivery_date",
        "sales_order_line.quantity",
        None,
    ]
    assert [item.status for item in sheet.suggestions] == [
        "suggested",
        "suggested",
        "suggested",
        "suggested",
        "unmatched",
    ]
    assert sheet.preview_rows[1].values[0] == "SO-201"


def test_integrates_tsv_header_detection_and_mapping(tmp_path):
    path = tmp_path / "orders.tsv"
    path.write_text(
        "Order ID\tCustomer\tQuantity\nSO-202\tBeta\t5\n",
        encoding="utf-8",
    )

    result = inspect_and_suggest_mappings(path)

    assert result.file_format == "tsv"
    assert [item.canonical_field for item in result.sheets[0].suggestions] == [
        "sales_order.order_number",
        "customer.name",
        "sales_order_line.quantity",
    ]


def test_maps_each_excel_worksheet_and_preserves_hidden_state(tmp_path):
    path = tmp_path / "factory.xlsx"
    workbook = Workbook()
    orders = workbook.active
    orders.title = "Orders"
    orders.append(["Order No", "Customer", "Due Date"])
    orders.append(["SO-203", "Gamma", "2026-12-22"])

    materials = workbook.create_sheet("Materials")
    materials.append(["Material Code", "Description"])
    materials.append(["MAT-1", "Steel"])

    archive = workbook.create_sheet("Archive")
    archive.sheet_state = "hidden"
    archive.append(["Order ID", "Qty"])
    archive.append(["SO-100", 3])

    workbook.save(path)
    workbook.close()

    result = inspect_and_suggest_mappings(path)

    assert [sheet.name for sheet in result.sheets] == [
        "Orders",
        "Materials",
        "Archive",
    ]
    assert result.sheets[0].suggestions[0].canonical_field == "sales_order.order_number"
    assert result.sheets[1].suggestions[0].status == "unmatched"
    assert result.sheets[2].hidden is True
    assert result.sheets[2].suggestions[0].canonical_field == "sales_order.order_number"


def test_preserves_ambiguity_and_mapping_collisions(tmp_path):
    path = tmp_path / "ambiguous.csv"
    path.write_text(
        "Order No,Order ID,Customer\nSO-204,SO-204,Delta\n",
        encoding="utf-8",
    )

    result = inspect_and_suggest_mappings(path)
    suggestions = result.sheets[0].suggestions

    assert [item.status for item in suggestions] == [
        "collision",
        "collision",
        "suggested",
    ]


def test_keeps_duplicate_source_columns_unresolved(tmp_path):
    path = tmp_path / "duplicates.csv"
    path.write_text(
        "Order No, order-no ,Customer\nSO-205,SO-205,Epsilon\n",
        encoding="utf-8",
    )

    result = inspect_and_suggest_mappings(path)
    suggestions = result.sheets[0].suggestions

    assert [item.status for item in suggestions] == [
        "duplicate_source",
        "duplicate_source",
        "suggested",
    ]


def test_does_not_suggest_mappings_when_excel_sheet_has_no_header(tmp_path):
    path = tmp_path / "blank.xlsx"
    workbook = Workbook()
    workbook.save(path)
    workbook.close()

    result = inspect_and_suggest_mappings(path)

    assert result.sheets[0].header_row is None
    assert result.sheets[0].suggestions == ()


def test_accepts_a_custom_canonical_field_catalogue(tmp_path):
    path = tmp_path / "machines.csv"
    path.write_text("Asset Tag,Machine Name\nM-01,Lathe\n", encoding="utf-8")
    definitions = (
        FieldDefinition("machine.machine_code", ("asset tag",)),
        FieldDefinition("machine.name", ("machine name",)),
    )

    result = inspect_and_suggest_mappings(path, definitions=definitions)

    assert [item.canonical_field for item in result.sheets[0].suggestions] == [
        "machine.machine_code",
        "machine.name",
    ]


def test_passes_preview_limit_through_to_inspector(tmp_path):
    path = tmp_path / "many_rows.csv"
    path.write_text(
        "Order No,Quantity\nSO-1,1\nSO-2,2\nSO-3,3\n",
        encoding="utf-8",
    )

    result = inspect_and_suggest_mappings(path, preview_rows=2)

    assert len(result.sheets[0].preview_rows) == 2


def test_propagates_clear_source_inspection_errors(tmp_path):
    with pytest.raises(SourceInspectionError, match="does not exist"):
        inspect_and_suggest_mappings(tmp_path / "missing.csv")
