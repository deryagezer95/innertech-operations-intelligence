import json
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from openpyxl import Workbook
import pytest

from domain_models import MappingProfile
from sales_order_importer import SalesOrderImportError, import_sales_orders


COMPANY_ID = UUID(int=3001)
SITE_ID = UUID(int=3002)

HEADERS = (
    "Order No",
    "Order Date",
    "Due Date",
    "Status",
    "Currency",
    "Customer Code",
    "Customer Name",
    "SKU",
    "Product Name",
    "Product Type",
    "Base UOM",
    "Quantity",
    "UOM",
    "Line No",
    "Unit Price",
)

MAPPINGS = (
    ("Order No", "sales_order.order_number"),
    ("Order Date", "sales_order.order_date"),
    ("Due Date", "sales_order.requested_delivery_date"),
    ("Status", "sales_order.status"),
    ("Currency", "sales_order.currency"),
    ("Customer Code", "customer.external_code"),
    ("Customer Name", "customer.name"),
    ("SKU", "product.sku"),
    ("Product Name", "product.name"),
    ("Product Type", "product.product_type"),
    ("Base UOM", "product.base_uom"),
    ("Quantity", "sales_order_line.quantity"),
    ("UOM", "sales_order_line.uom"),
    ("Line No", "sales_order_line.line_number"),
    ("Unit Price", "sales_order_line.unit_price"),
)


def make_profile(*, mappings=MAPPINGS, company_id=COMPANY_ID):
    return MappingProfile(
        company_id=company_id,
        name="Factory Orders",
        version=1,
        mapping_definition=tuple(mappings),
    )


def write_csv(tmp_path, rows, *, headers=HEADERS):
    path = tmp_path / "orders.csv"
    lines = [",".join(headers)]
    lines.extend(",".join(str(value) for value in row) for row in rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def valid_row(
    order="SO-501",
    *,
    order_date="2026-12-10",
    due_date="2026-12-20",
    status="Open",
    currency="TRY",
    customer_code="C-01",
    customer_name="Adana Makine",
    sku="P-01",
    product_name="Pump",
    product_type="finished_good",
    base_uom="EA",
    quantity="10.5",
    uom="EA",
    line_no="1",
    unit_price="25.50",
):
    return (
        order,
        order_date,
        due_date,
        status,
        currency,
        customer_code,
        customer_name,
        sku,
        product_name,
        product_type,
        base_uom,
        quantity,
        uom,
        line_no,
        unit_price,
    )


def test_imports_rows_into_canonical_sales_order_records(tmp_path):
    path = write_csv(
        tmp_path,
        [
            valid_row(line_no="1", sku="P-01", quantity="10.5"),
            valid_row(line_no="2", sku="P-02", product_name="Valve", quantity="4"),
        ],
    )

    result = import_sales_orders(
        path,
        profile=make_profile(),
        site_id=SITE_ID,
        header_row=1,
    )

    assert result.is_valid is True
    assert result.import_batch.status == "validated"
    assert result.import_batch.company_id == COMPANY_ID
    assert len(result.customers) == 1
    assert len(result.products) == 2
    assert len(result.sales_orders) == 1
    assert len(result.sales_order_lines) == 2
    assert result.sales_orders[0].site_id == SITE_ID
    assert result.sales_orders[0].order_number == "SO-501"
    assert result.sales_order_lines[0].ordered_qty == Decimal("10.5")


def test_groups_repeated_order_numbers_into_one_order_header(tmp_path):
    path = write_csv(
        tmp_path,
        [
            valid_row(line_no="1", sku="P-01"),
            valid_row(line_no="2", sku="P-02", product_name="Valve"),
        ],
    )

    result = import_sales_orders(
        path,
        profile=make_profile(),
        site_id=SITE_ID,
        header_row=1,
    )

    assert len(result.sales_orders) == 1
    assert len(result.sales_order_lines) == 2
    assert {line.sales_order_id for line in result.sales_order_lines} == {
        result.sales_orders[0].id
    }


def test_creates_distinct_orders_for_distinct_order_numbers(tmp_path):
    path = write_csv(
        tmp_path,
        [
            valid_row(order="SO-502"),
            valid_row(order="SO-503", customer_code="C-02", customer_name="Beta"),
        ],
    )

    result = import_sales_orders(
        path,
        profile=make_profile(),
        site_id=SITE_ID,
        header_row=1,
    )

    assert len(result.sales_orders) == 2
    assert len(result.customers) == 2


def test_derives_line_numbers_when_source_does_not_map_them(tmp_path):
    path = write_csv(
        tmp_path,
        [
            valid_row(line_no="1", sku="P-01"),
            valid_row(line_no="2", sku="P-02", product_name="Valve"),
        ],
    )
    mappings = tuple(
        mapping for mapping in MAPPINGS if mapping[1] != "sales_order_line.line_number"
    )

    result = import_sales_orders(
        path,
        profile=make_profile(mappings=mappings),
        site_id=SITE_ID,
        header_row=1,
    )

    assert [line.line_number for line in result.sales_order_lines] == [1, 2]


def test_unit_price_is_optional_when_not_mapped(tmp_path):
    path = write_csv(tmp_path, [valid_row()])
    mappings = tuple(
        mapping for mapping in MAPPINGS if mapping[1] != "sales_order_line.unit_price"
    )

    result = import_sales_orders(
        path,
        profile=make_profile(mappings=mappings),
        site_id=SITE_ID,
        header_row=1,
    )

    assert result.is_valid is True
    assert result.sales_order_lines[0].unit_price is None


def test_preserves_source_rows_and_file_checksum(tmp_path):
    path = write_csv(tmp_path, [valid_row(), valid_row(order="SO-504")])

    result = import_sales_orders(
        path,
        profile=make_profile(),
        site_id=SITE_ID,
        header_row=1,
    )

    assert result.import_batch.checksum.startswith("sha256:")
    assert len(result.source_records) == 2
    assert result.source_records[0].row_number == 2
    assert result.source_records[0].sheet_name == "Data"
    payload = json.loads(result.source_records[0].raw_payload)
    assert payload["Order No"] == "SO-501"


def test_import_batch_links_mapping_profile_and_source_system(tmp_path):
    path = write_csv(tmp_path, [valid_row()])
    profile = MappingProfile(
        company_id=COMPANY_ID,
        name="ERP Orders",
        version=3,
        source_system_id=UUID(int=3003),
        mapping_definition=MAPPINGS,
    )

    result = import_sales_orders(
        path,
        profile=profile,
        site_id=SITE_ID,
        header_row=1,
    )

    assert result.import_batch.mapping_profile_id == profile.id
    assert result.import_batch.source_system_id == profile.source_system_id


def test_customer_product_order_and_batch_ids_are_stable_for_same_import(tmp_path):
    path = write_csv(tmp_path, [valid_row()])
    profile = make_profile()

    first = import_sales_orders(
        path, profile=profile, site_id=SITE_ID, header_row=1
    )
    second = import_sales_orders(
        path, profile=profile, site_id=SITE_ID, header_row=1
    )

    assert first.import_batch.id == second.import_batch.id
    assert first.customers[0].id == second.customers[0].id
    assert first.products[0].id == second.products[0].id
    assert first.sales_orders[0].id == second.sales_orders[0].id
    assert first.sales_order_lines[0].id == second.sales_order_lines[0].id
    assert first.source_records[0].id == second.source_records[0].id


def test_row_level_error_rejects_entire_batch_without_partial_business_records(tmp_path):
    valid = valid_row(order="SO-505")
    invalid = list(valid_row(order="SO-506"))
    invalid[11] = "not-a-number"
    path = write_csv(tmp_path, [valid, tuple(invalid)])

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.is_valid is False
    assert result.import_batch.status == "rejected"
    assert result.customers == ()
    assert result.products == ()
    assert result.sales_orders == ()
    assert result.sales_order_lines == ()
    assert len(result.source_records) == 2
    assert any(issue.field == "sales_order_line.quantity" for issue in result.issues)


def test_reports_missing_required_profile_mapping(tmp_path):
    path = write_csv(tmp_path, [valid_row()])
    mappings = tuple(mapping for mapping in MAPPINGS if mapping[1] != "customer.external_code")

    with pytest.raises(SalesOrderImportError, match="missing required canonical field"):
        import_sales_orders(
            path,
            profile=make_profile(mappings=mappings),
            site_id=SITE_ID,
            header_row=1,
        )


def test_reports_source_column_missing_from_selected_sheet(tmp_path):
    path = write_csv(tmp_path, [valid_row()])
    mappings = tuple(
        ("Wrong Customer Code" if source == "Customer Code" else source, field)
        for source, field in MAPPINGS
    )

    with pytest.raises(SalesOrderImportError, match="was not found in the selected worksheet"):
        import_sales_orders(
            path,
            profile=make_profile(mappings=mappings),
            site_id=SITE_ID,
            header_row=1,
        )


def test_rejects_invalid_date_and_zero_quantity(tmp_path):
    invalid = list(valid_row())
    invalid[1] = "31/12/2026"
    invalid[11] = "0"
    path = write_csv(tmp_path, [tuple(invalid)])

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.import_batch.status == "rejected"
    fields = {issue.field for issue in result.issues}
    assert "sales_order.order_date" in fields
    assert "sales_order_line.quantity" in fields


def test_rejects_delivery_date_before_order_date(tmp_path):
    path = write_csv(
        tmp_path,
        [valid_row(order_date="2026-12-20", due_date="2026-12-19")],
    )

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.import_batch.status == "rejected"
    assert any("cannot be before order date" in issue.message for issue in result.issues)


def test_rejects_invalid_currency_code(tmp_path):
    row = list(valid_row())
    row[4] = "Turkish Lira"
    path = write_csv(tmp_path, [tuple(row)])

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.import_batch.status == "rejected"
    assert any(issue.field == "sales_order.currency" for issue in result.issues)


def test_rejects_non_finite_quantity(tmp_path):
    row = list(valid_row())
    row[11] = "NaN"
    path = write_csv(tmp_path, [tuple(row)])

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.import_batch.status == "rejected"
    assert any("finite number" in issue.message for issue in result.issues)


def test_rejects_negative_unit_price(tmp_path):
    row = list(valid_row())
    row[14] = "-1"
    path = write_csv(tmp_path, [tuple(row)])

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.import_batch.status == "rejected"
    assert any(issue.field == "sales_order_line.unit_price" for issue in result.issues)


def test_rejects_duplicate_line_numbers_within_order(tmp_path):
    path = write_csv(
        tmp_path,
        [
            valid_row(line_no="1", sku="P-01"),
            valid_row(line_no="1", sku="P-02", product_name="Valve"),
        ],
    )

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.import_batch.status == "rejected"
    assert any("duplicate line number" in issue.message for issue in result.issues)


def test_rejects_conflicting_customer_master_data(tmp_path):
    first = valid_row(customer_code="C-03", customer_name="Customer One")
    second = valid_row(
        order="SO-507",
        customer_code="C-03",
        customer_name="Customer Two",
    )
    path = write_csv(tmp_path, [first, second])

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.import_batch.status == "rejected"
    assert any("conflicting names" in issue.message for issue in result.issues)


def test_rejects_conflicting_product_master_data(tmp_path):
    first = valid_row(sku="P-03", product_name="Product One")
    second = valid_row(
        order="SO-508",
        sku="P-03",
        product_name="Product Two",
    )
    path = write_csv(tmp_path, [first, second])

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.import_batch.status == "rejected"
    assert any("conflicting master data" in issue.message for issue in result.issues)


def test_rejects_inconsistent_order_header_values_across_lines(tmp_path):
    first = valid_row(order="SO-509", customer_code="C-04")
    second = valid_row(
        order="SO-509",
        customer_code="C-05",
        customer_name="Another Customer",
        line_no="2",
    )
    path = write_csv(tmp_path, [first, second])

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.import_batch.status == "rejected"
    assert any("inconsistent header values" in issue.message for issue in result.issues)


def test_rejects_empty_source_sheet(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text(",".join(HEADERS) + "\n", encoding="utf-8")

    result = import_sales_orders(
        path, profile=make_profile(), site_id=SITE_ID, header_row=1
    )

    assert result.import_batch.status == "rejected"
    assert any("At least one non-empty data row" in issue.message for issue in result.issues)


def test_imports_selected_excel_worksheet_and_excel_dates(tmp_path):
    path = tmp_path / "orders.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Orders"
    sheet.append(list(HEADERS))
    row = list(valid_row())
    row[1] = datetime(2026, 12, 10, 9, 30)
    row[2] = datetime(2026, 12, 20, 0, 0)
    sheet.append(row)
    workbook.save(path)
    workbook.close()

    result = import_sales_orders(
        path,
        profile=make_profile(),
        site_id=SITE_ID,
        header_row=1,
        sheet_name="Orders",
    )

    assert result.is_valid is True
    assert result.sales_orders[0].order_date.isoformat() == "2026-12-10"
    assert result.sales_orders[0].requested_delivery_date.isoformat() == "2026-12-20"
    assert result.source_records[0].sheet_name == "Orders"


def test_rejects_timezone_naive_import_timestamp(tmp_path):
    path = write_csv(tmp_path, [valid_row()])

    with pytest.raises(ValueError, match="imported_at must include timezone"):
        import_sales_orders(
            path,
            profile=make_profile(),
            site_id=SITE_ID,
            header_row=1,
            imported_at=datetime(2026, 12, 13, 12),
        )


def test_rejects_non_uuid_site_id(tmp_path):
    path = write_csv(tmp_path, [valid_row()])

    with pytest.raises(TypeError, match="site_id must be a UUID"):
        import_sales_orders(
            path,
            profile=make_profile(),
            site_id="not-a-uuid",
            header_row=1,
        )



def test_importer_infers_name_of_single_excel_worksheet_when_omitted(tmp_path):
    path = tmp_path / "single_sheet.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Orders"
    sheet.append(list(HEADERS))
    sheet.append(list(valid_row(order="SO-520")))
    workbook.save(path)
    workbook.close()

    result = import_sales_orders(
        path,
        profile=make_profile(),
        site_id=SITE_ID,
        header_row=1,
    )

    assert result.is_valid is True
    assert result.source_records[0].sheet_name == "Orders"
