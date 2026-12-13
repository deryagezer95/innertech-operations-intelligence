from datetime import datetime

import pytest
from openpyxl import Workbook

from source_inspector import SourceInspectionError, inspect_source_file


def test_inspects_semicolon_csv_with_utf8_bom_and_turkish_text(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        "Sipariş No;Müşteri;Miktar\nSO-001;Çukurova Dış Ticaret;12\n",
        encoding="utf-8-sig",
    )

    result = inspect_source_file(path)

    assert result.file_name == "orders.csv"
    assert result.file_format == "csv"
    assert len(result.sheets) == 1
    assert result.sheets[0].header_row == 1
    assert result.sheets[0].columns == ("Sipariş No", "Müşteri", "Miktar")
    assert result.sheets[0].preview_rows[1].values == (
        "SO-001",
        "Çukurova Dış Ticaret",
        "12",
    )


def test_inspects_tsv_and_keeps_physical_row_numbers(tmp_path):
    path = tmp_path / "orders.tsv"
    path.write_text(
        "Order No\tQuantity\n\nSO-002\t5\n",
        encoding="utf-8",
    )

    result = inspect_source_file(path)

    assert result.file_format == "tsv"
    assert result.sheets[0].columns == ("Order No", "Quantity")
    assert result.sheets[0].preview_rows[0].row_number == 1
    assert result.sheets[0].preview_rows[1].row_number == 3


def test_first_non_empty_row_is_only_a_candidate_header(tmp_path):
    path = tmp_path / "report.csv"
    path.write_text(
        "\nMonthly Production Report\nOrder No,Quantity\nSO-003,7\n",
        encoding="utf-8",
    )

    result = inspect_source_file(path)

    assert result.sheets[0].header_row == 2
    assert result.sheets[0].columns == ("Monthly Production Report",)
    assert result.sheets[0].preview_rows[1].row_number == 3


def test_reports_blank_and_duplicate_header_names(tmp_path):
    path = tmp_path / "ambiguous.csv"
    path.write_text("Order No,,order no\nSO-004,Widget,3\n", encoding="utf-8")

    result = inspect_source_file(path)
    warnings = result.sheets[0].warnings

    assert result.sheets[0].columns == ("Order No", None, "order no")
    assert any("blank header" in warning for warning in warnings)
    assert any("Duplicate column header" in warning for warning in warnings)


def test_limits_preview_rows(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        "Order No,Quantity\nSO-1,1\nSO-2,2\nSO-3,3\n",
        encoding="utf-8",
    )

    result = inspect_source_file(path, preview_rows=2)

    assert len(result.sheets[0].preview_rows) == 2


def test_warns_when_file_has_header_but_no_data_rows(tmp_path):
    path = tmp_path / "empty_orders.csv"
    path.write_text("Order No,Quantity\n", encoding="utf-8")

    result = inspect_source_file(path)

    assert result.sheets[0].header_row == 1
    assert any("No non-empty data rows" in warning for warning in result.sheets[0].warnings)


def test_rejects_empty_csv_without_header_candidate(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("\n\n", encoding="utf-8")

    with pytest.raises(SourceInspectionError, match="No non-empty header candidate"):
        inspect_source_file(path)


def test_rejects_missing_file(tmp_path):
    with pytest.raises(SourceInspectionError, match="does not exist"):
        inspect_source_file(tmp_path / "missing.csv")


def test_rejects_unsupported_file_type(tmp_path):
    path = tmp_path / "legacy.xls"
    path.write_bytes(b"not an excel file")

    with pytest.raises(SourceInspectionError, match="Unsupported file type"):
        inspect_source_file(path)


def test_rejects_non_utf8_delimited_file(tmp_path):
    path = tmp_path / "legacy.csv"
    path.write_bytes(b"Name,City\n\xff,Adana\n")

    with pytest.raises(SourceInspectionError, match="must use UTF-8 encoding"):
        inspect_source_file(path)


def test_validates_preview_limits(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text("Order No\nSO-1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="preview_rows must be a positive integer"):
        inspect_source_file(path, preview_rows=0)


def test_inspects_multiple_excel_worksheets_and_hidden_state(tmp_path):
    path = tmp_path / "factory.xlsx"
    workbook = Workbook()
    orders = workbook.active
    orders.title = "Orders"
    orders.append(["Order No", "Quantity"])
    orders.append(["SO-101", 15])
    products = workbook.create_sheet("Products")
    products.append(["SKU", "Product"])
    products.append(["P-1", "Pump"])
    hidden = workbook.create_sheet("Archive")
    hidden.sheet_state = "hidden"
    hidden.append(["Legacy ID"])
    workbook.save(path)
    workbook.close()

    result = inspect_source_file(path, preview_rows=2)

    assert result.file_format == "xlsx"
    assert [sheet.name for sheet in result.sheets] == [
        "Orders",
        "Products",
        "Archive",
    ]
    assert result.sheets[0].columns == ("Order No", "Quantity")
    assert result.sheets[0].preview_rows[1].values == ("SO-101", "15")
    assert result.sheets[2].hidden is True


def test_excel_preview_formats_dates_as_iso_strings(tmp_path):
    path = tmp_path / "dates.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Order Date"])
    sheet.append([datetime(2026, 12, 14, 9, 30)])
    workbook.save(path)
    workbook.close()

    result = inspect_source_file(path)

    assert result.sheets[0].preview_rows[1].values == ("2026-12-14T09:30:00",)


def test_inspects_empty_excel_worksheet_with_warning(tmp_path):
    path = tmp_path / "blank.xlsx"
    workbook = Workbook()
    workbook.save(path)
    workbook.close()

    result = inspect_source_file(path)

    assert result.sheets[0].header_row is None
    assert result.sheets[0].columns == ()
    assert any("No non-empty header candidate" in warning for warning in result.sheets[0].warnings)


def test_rejects_non_positive_header_scan_limit(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text("Order No\nSO-1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="max_header_scan_rows must be a positive integer"):
        inspect_source_file(path, max_header_scan_rows=0)
