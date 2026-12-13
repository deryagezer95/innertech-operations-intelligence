from datetime import date

import pytest

from data_loader import OrderDataValidationError, load_orders


HEADER = (
    "order_id,customer,product,quantity,delivery_date,status,"
    "estimated_completion_date\n"
)


def write_csv(tmp_path, content, *, encoding="utf-8"):
    path = tmp_path / "orders.csv"
    path.write_text(content, encoding=encoding)
    return path


def test_loads_valid_orders_and_converts_field_types(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER
        + "ORD-001,ABC Plastik,Ürün X,25,2026-12-20,In Progress,2026-12-18\n",
    )

    orders = load_orders(path)

    assert len(orders) == 1
    assert orders[0].order_id == "ORD-001"
    assert orders[0].customer == "ABC Plastik"
    assert orders[0].product == "Ürün X"
    assert orders[0].quantity == 25
    assert orders[0].delivery_date == date(2026, 12, 20)
    assert orders[0].estimated_completion_date == date(2026, 12, 18)


def test_accepts_utf8_bom_and_turkish_characters(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER + "ORD-002,Gamma Dış Ticaret,Ürün Ş,5,2026-12-20,New,\n",
        encoding="utf-8-sig",
    )

    orders = load_orders(path)

    assert orders[0].customer == "Gamma Dış Ticaret"
    assert orders[0].product == "Ürün Ş"


def test_blank_estimated_date_becomes_none(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER + "ORD-003,ABC Plastik,Ürün X,10,2026-12-20,New,\n",
    )

    orders = load_orders(path)

    assert orders[0].estimated_completion_date is None


def test_missing_required_column_is_reported(tmp_path):
    content = (
        "order_id,customer,product,quantity,delivery_date,"
        "estimated_completion_date\n"
    )
    path = write_csv(tmp_path, content)

    with pytest.raises(OrderDataValidationError, match="Missing required column"):
        load_orders(path)


def test_blank_required_field_is_reported_with_line_number(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER + "ORD-004,,Ürün X,10,2026-12-20,New,\n",
    )

    with pytest.raises(OrderDataValidationError, match="Line 2: 'customer' is required"):
        load_orders(path)


def test_non_integer_quantity_is_rejected(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER + "ORD-005,ABC Plastik,Ürün X,yirmi,2026-12-20,New,\n",
    )

    with pytest.raises(OrderDataValidationError, match="quantity' must be a whole number"):
        load_orders(path)


@pytest.mark.parametrize("quantity", ["0", "-4"])
def test_non_positive_quantity_is_rejected(tmp_path, quantity):
    path = write_csv(
        tmp_path,
        HEADER + f"ORD-006,ABC Plastik,Ürün X,{quantity},2026-12-20,New,\n",
    )

    with pytest.raises(OrderDataValidationError, match="quantity' must be greater than zero"):
        load_orders(path)


def test_invalid_delivery_date_is_rejected(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER + "ORD-007,ABC Plastik,Ürün X,10,20-12-2026,New,\n",
    )

    with pytest.raises(OrderDataValidationError, match="delivery_date' must be a valid ISO date"):
        load_orders(path)


def test_invalid_estimated_date_is_rejected(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER + "ORD-008,ABC Plastik,Ürün X,10,2026-12-20,New,not-a-date\n",
    )

    with pytest.raises(OrderDataValidationError, match="estimated_completion_date' must be a valid ISO date"):
        load_orders(path)


def test_duplicate_order_id_is_rejected_case_insensitively(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER
        + "ORD-009,ABC Plastik,Ürün X,10,2026-12-20,New,\n"
        + "ord-009,XYZ Makine,Ürün Y,5,2026-12-22,New,\n",
    )

    with pytest.raises(OrderDataValidationError, match="duplicate 'order_id'"):
        load_orders(path)


def test_blank_lines_are_ignored(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER
        + "ORD-010,ABC Plastik,Ürün X,10,2026-12-20,New,\n"
        + "\n",
    )

    orders = load_orders(path)

    assert len(orders) == 1


def test_invalid_row_prevents_partial_import(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER
        + "ORD-011,ABC Plastik,Ürün X,10,2026-12-20,New,\n"
        + "ORD-012,XYZ Makine,Ürün Y,invalid,2026-12-22,New,\n",
    )

    with pytest.raises(OrderDataValidationError) as exc_info:
        load_orders(path)

    assert "Line 3" in str(exc_info.value)
    assert "ORD-011" not in str(exc_info.value)


def test_empty_csv_records_are_rejected(tmp_path):
    path = write_csv(tmp_path, HEADER)

    with pytest.raises(OrderDataValidationError, match="contains no order records"):
        load_orders(path)

def test_reports_multiple_errors_in_same_row(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER + "ORD-013,ABC Plastik,Ürün X,wrong,not-a-date,New,\n",
    )

    with pytest.raises(OrderDataValidationError) as exc_info:
        load_orders(path)

    message = str(exc_info.value)
    assert "quantity' must be a whole number" in message
    assert "delivery_date' must be a valid ISO date" in message


def test_extra_values_in_row_are_rejected(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER + "ORD-014,ABC Plastik,Ürün X,10,2026-12-20,New,,EXTRA\n",
    )

    with pytest.raises(OrderDataValidationError, match="more values than the header defines"):
        load_orders(path)


def test_malformed_csv_is_reported_clearly(tmp_path):
    path = write_csv(
        tmp_path,
        HEADER + '"ORD-015,ABC Plastik,Ürün X,10,2026-12-20,New,2026-12-18\n',
    )

    with pytest.raises(OrderDataValidationError, match="CSV format error"):
        load_orders(path)
