from openpyxl import Workbook
import pytest

from source_row_reader import SourceRowReaderError, read_source_rows


def test_reads_all_semicolon_csv_rows_after_selected_header(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        "Monthly Orders Report\nSipariş No;Müşteri;Miktar\n"
        "SO-401;Adana Makine;12\nSO-402;Beta;7\n",
        encoding="utf-8-sig",
    )

    batch = read_source_rows(path, header_row=2)

    assert batch.file_name == "orders.csv"
    assert batch.file_format == "csv"
    assert batch.sheet_name == "Data"
    assert batch.columns == ("Sipariş No", "Müşteri", "Miktar")
    assert [row.row_number for row in batch.rows] == [3, 4]
    assert batch.rows[0].values == ("SO-401", "Adana Makine", "12")


def test_reads_tsv_rows_with_physical_line_numbers(tmp_path):
    path = tmp_path / "orders.tsv"
    path.write_text(
        "Order No\tCustomer\nSO-403\tGamma\n\nSO-404\tDelta\n",
        encoding="utf-8",
    )

    batch = read_source_rows(path, header_row=1)

    assert [row.row_number for row in batch.rows] == [2, 4]


def test_pads_short_delimited_rows_with_empty_values(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        "Order No,Customer,Notes\nSO-405,Alpha\n",
        encoding="utf-8",
    )

    batch = read_source_rows(path, header_row=1)

    assert batch.rows[0].values == ("SO-405", "Alpha", None)


def test_rejects_rows_with_more_values_than_header(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        "Order No,Customer\nSO-406,Alpha,EXTRA\n",
        encoding="utf-8",
    )

    with pytest.raises(SourceRowReaderError, match="Row 2 contains more values"):
        read_source_rows(path, header_row=1)


def test_rejects_duplicate_headers_after_normalization(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        "Order No, order-no \nSO-407,SO-407\n",
        encoding="utf-8",
    )

    with pytest.raises(SourceRowReaderError, match="duplicate column"):
        read_source_rows(path, header_row=1)


def test_rejects_blank_internal_header(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        "Order No,,Customer\nSO-408,unused,Alpha\n",
        encoding="utf-8",
    )

    with pytest.raises(SourceRowReaderError, match="blank column name"):
        read_source_rows(path, header_row=1)


def test_ignores_blank_rows_after_header(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        "Order No,Customer\nSO-409,Alpha\n\n,  \nSO-410,Beta\n",
        encoding="utf-8",
    )

    batch = read_source_rows(path, header_row=1)

    assert [row.row_number for row in batch.rows] == [2, 5]


def test_preserves_physical_start_line_for_multiline_csv_record(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(
        'Order No,Notes\nSO-411,"first line\nsecond line"\nSO-412,normal\n',
        encoding="utf-8",
    )

    batch = read_source_rows(path, header_row=1)

    assert [row.row_number for row in batch.rows] == [2, 4]
    assert batch.rows[0].values[1] == "first line\nsecond line"


def test_rejects_header_row_not_found_in_csv(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text("Order No,Customer\nSO-413,Alpha\n", encoding="utf-8")

    with pytest.raises(SourceRowReaderError, match="Header row 4 was not found"):
        read_source_rows(path, header_row=4)


def test_rejects_blank_delimited_header(tmp_path):
    path = tmp_path / "blank.csv"
    path.write_text("\n\n", encoding="utf-8")

    with pytest.raises(SourceRowReaderError, match="selected header row is empty"):
        read_source_rows(path, header_row=2)


def test_reads_selected_excel_worksheet_and_formats_dates(tmp_path):
    path = tmp_path / "orders.xlsx"
    workbook = Workbook()
    first = workbook.active
    first.title = "Cover"
    first["A1"] = "Monthly Orders"
    sheet = workbook.create_sheet("Orders")
    sheet.append(["Order No", "Order Date", "Quantity"])
    sheet.append(["SO-414", __import__("datetime").date(2026, 12, 14), 12])
    sheet.append(["SO-415", __import__("datetime").date(2026, 12, 15), 5])
    workbook.save(path)
    workbook.close()

    batch = read_source_rows(path, sheet_name="Orders", header_row=1)

    assert batch.file_format == "xlsx"
    assert batch.sheet_name == "Orders"
    assert batch.columns == ("Order No", "Order Date", "Quantity")
    assert [row.row_number for row in batch.rows] == [2, 3]
    assert batch.rows[0].values == ("SO-414", "2026-12-14", "12")


def test_reads_excel_header_below_title_rows(tmp_path):
    path = tmp_path / "report.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = "Orders Report"
    sheet["A3"] = "Order No"
    sheet["B3"] = "Customer"
    sheet["A4"] = "SO-416"
    sheet["B4"] = "Epsilon"
    workbook.save(path)
    workbook.close()

    batch = read_source_rows(path, header_row=3)

    assert batch.columns == ("Order No", "Customer")
    assert batch.rows[0].row_number == 4


def test_rejects_unknown_excel_worksheet(tmp_path):
    path = tmp_path / "orders.xlsx"
    workbook = Workbook()
    workbook.save(path)
    workbook.close()

    with pytest.raises(SourceRowReaderError, match="Worksheet 'Missing' was not found"):
        read_source_rows(path, sheet_name="Missing", header_row=1)


def test_rejects_header_row_outside_excel_sheet(tmp_path):
    path = tmp_path / "orders.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Order No"])
    workbook.save(path)
    workbook.close()

    with pytest.raises(SourceRowReaderError, match="outside worksheet"):
        read_source_rows(path, header_row=10)


def test_handles_empty_excel_worksheet_without_type_error(tmp_path):
    path = tmp_path / "empty.xlsx"
    workbook = Workbook()
    workbook.save(path)
    workbook.close()

    with pytest.raises(SourceRowReaderError, match="Header row 1 was not found"):
        read_source_rows(path, header_row=1)


def test_validates_header_row_and_sheet_name_arguments(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text("Order No\nSO-417\n", encoding="utf-8")

    with pytest.raises(ValueError, match="header_row must be a positive integer"):
        read_source_rows(path, header_row=0)

    with pytest.raises(ValueError, match="sheet_name must be a non-empty string"):
        read_source_rows(path, header_row=1, sheet_name=" ")


def test_delimited_files_use_the_single_data_sheet_name(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text("Order No\nSO-418\n", encoding="utf-8")

    with pytest.raises(SourceRowReaderError, match="one worksheet named 'Data'"):
        read_source_rows(path, header_row=1, sheet_name="Orders")


def test_rejects_non_utf8_delimited_file(tmp_path):
    path = tmp_path / "legacy.csv"
    path.write_bytes(b"Order No\n\xff\n")

    with pytest.raises(SourceRowReaderError, match="must use UTF-8 encoding"):
        read_source_rows(path, header_row=1)


def test_rejects_unsupported_file_type(tmp_path):
    path = tmp_path / "orders.xls"
    path.write_bytes(b"legacy")

    with pytest.raises(SourceRowReaderError, match="Unsupported file type"):
        read_source_rows(path, header_row=1)


def test_rejects_missing_source_file(tmp_path):
    with pytest.raises(SourceRowReaderError, match="does not exist"):
        read_source_rows(tmp_path / "missing.csv", header_row=1)



def test_rejects_excel_values_beyond_selected_header_columns(tmp_path):
    path = tmp_path / "extra.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Order No", "Customer"])
    sheet.append(["SO-419", "Alpha", "unexpected"])
    workbook.save(path)
    workbook.close()

    with pytest.raises(SourceRowReaderError, match="beyond the selected header columns"):
        read_source_rows(path, header_row=1)



def test_requires_explicit_sheet_for_multi_sheet_workbook(tmp_path):
    path = tmp_path / "multi.xlsx"
    workbook = Workbook()
    workbook.active.title = "Orders"
    workbook.create_sheet("Products")
    workbook.save(path)
    workbook.close()

    with pytest.raises(SourceRowReaderError, match="must be selected"):
        read_source_rows(path, header_row=1)
