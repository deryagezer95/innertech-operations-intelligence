import csv
from datetime import date
from pathlib import Path

from order_model import Order


DEFAULT_ORDERS_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "orders.csv"
)

REQUIRED_COLUMNS = (
    "order_id",
    "customer",
    "product",
    "quantity",
    "delivery_date",
    "status",
)


class OrderDataValidationError(ValueError):
    """Raised when an orders CSV contains invalid or incomplete records."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = tuple(errors)
        details = "\n".join(f"- {error}" for error in errors)
        super().__init__(f"Order data validation failed:\n{details}")


def _required_text(
    row: dict,
    field: str,
    line_number: int,
    errors: list[str],
) -> str | None:
    value = row.get(field)

    if value is None or not str(value).strip():
        errors.append(f"Line {line_number}: '{field}' is required.")
        return None

    return str(value).strip()


def _parse_date(
    value: str | None,
    field: str,
    line_number: int,
    errors: list[str],
    *,
    required: bool,
) -> date | None:
    if value is None or not value.strip():
        if required:
            errors.append(f"Line {line_number}: '{field}' is required.")
        return None

    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        errors.append(
            f"Line {line_number}: '{field}' must be a valid ISO date "
            "(YYYY-MM-DD)."
        )
        return None


def load_orders(source_path: str | Path | None = None) -> list[Order]:
    """Load and validate all orders from a UTF-8 CSV file.

    The import is all-or-nothing: if any row is invalid, no partial order
    list is returned. The exception reports every detected row-level error.
    """
    path = Path(source_path) if source_path is not None else DEFAULT_ORDERS_PATH
    orders: list[Order] = []
    errors: list[str] = []
    seen_order_ids: set[str] = set()
    reader = None

    try:
        with path.open(mode="r", newline="", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file, strict=True)

            if reader.fieldnames is None:
                raise OrderDataValidationError(
                    ["The CSV file is empty or has no header row."]
                )

            headers = [
                header.strip() if header is not None else ""
                for header in reader.fieldnames
            ]

            if any(not header for header in headers):
                raise OrderDataValidationError(
                    ["The CSV header contains an empty column name."]
                )

            if len(headers) != len(set(headers)):
                raise OrderDataValidationError(
                    ["The CSV header contains duplicate column names."]
                )

            reader.fieldnames = headers
            missing_columns = [
                column for column in REQUIRED_COLUMNS if column not in headers
            ]

            if missing_columns:
                missing = ", ".join(missing_columns)
                raise OrderDataValidationError(
                    [f"Missing required column(s): {missing}."]
                )

            for row in reader:
                line_number = reader.line_num

                if not row or all(
                    value is None or not str(value).strip()
                    for value in row.values()
                ):
                    continue

                error_count_before_row = len(errors)

                if None in row:
                    errors.append(
                        f"Line {line_number}: the row contains more values "
                        "than the header defines."
                    )

                order_id = _required_text(row, "order_id", line_number, errors)
                customer = _required_text(row, "customer", line_number, errors)
                product = _required_text(row, "product", line_number, errors)
                quantity_raw = _required_text(row, "quantity", line_number, errors)
                delivery_date_raw = _required_text(
                    row, "delivery_date", line_number, errors
                )
                status = _required_text(row, "status", line_number, errors)

                quantity: int | None = None
                if quantity_raw is not None:
                    try:
                        quantity = int(quantity_raw)
                        if quantity <= 0:
                            errors.append(
                                f"Line {line_number}: 'quantity' must be greater than zero."
                            )
                    except ValueError:
                        errors.append(
                            f"Line {line_number}: 'quantity' must be a whole number."
                        )

                delivery_date = _parse_date(
                    delivery_date_raw,
                    "delivery_date",
                    line_number,
                    errors,
                    required=True,
                )

                estimated_date_raw = row.get("estimated_completion_date")
                estimated_date_raw = (
                    estimated_date_raw.strip()
                    if isinstance(estimated_date_raw, str)
                    else None
                )
                estimated_date = _parse_date(
                    estimated_date_raw,
                    "estimated_completion_date",
                    line_number,
                    errors,
                    required=False,
                )

                if order_id:
                    normalized_order_id = order_id.casefold()
                    if normalized_order_id in seen_order_ids:
                        errors.append(
                            f"Line {line_number}: duplicate 'order_id' '{order_id}'."
                        )
                    else:
                        seen_order_ids.add(normalized_order_id)

                if len(errors) == error_count_before_row:
                    orders.append(
                        Order(
                            order_id=order_id,
                            customer=customer,
                            product=product,
                            quantity=quantity,
                            delivery_date=delivery_date,
                            status=status,
                            estimated_completion_date=estimated_date,
                        )
                    )

    except csv.Error as exc:
        line_number = reader.line_num if reader is not None else 1
        raise OrderDataValidationError(
            [f"CSV format error near line {line_number}: {exc}"]
        ) from exc

    if not orders and not errors:
        errors.append("The CSV file contains no order records.")

    if errors:
        raise OrderDataValidationError(errors)

    return orders
