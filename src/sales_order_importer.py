from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

from domain_models import (
    Customer,
    ImportBatch,
    MappingProfile,
    Product,
    SalesOrder,
    SalesOrderLine,
    SourceRecord,
)
from field_mapper import normalize_column_label
from source_row_reader import SourceRow, SourceRowReaderError, read_source_rows


REQUIRED_IMPORT_FIELDS = frozenset(
    {
        "sales_order.order_number",
        "sales_order.order_date",
        "sales_order.requested_delivery_date",
        "sales_order.status",
        "sales_order.currency",
        "customer.external_code",
        "customer.name",
        "product.sku",
        "product.name",
        "product.product_type",
        "product.base_uom",
        "sales_order_line.quantity",
        "sales_order_line.uom",
    }
)
OPTIONAL_IMPORT_FIELDS = frozenset(
    {
        "sales_order_line.line_number",
        "sales_order_line.unit_price",
    }
)
SUPPORTED_IMPORT_FIELDS = REQUIRED_IMPORT_FIELDS | OPTIONAL_IMPORT_FIELDS
_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")


@dataclass(frozen=True)
class ImportIssue:
    row_number: int
    field: str
    message: str


@dataclass(frozen=True)
class SalesOrderImportResult:
    import_batch: ImportBatch
    customers: tuple[Customer, ...]
    products: tuple[Product, ...]
    sales_orders: tuple[SalesOrder, ...]
    sales_order_lines: tuple[SalesOrderLine, ...]
    source_records: tuple[SourceRecord, ...]
    issues: tuple[ImportIssue, ...]

    @property
    def is_valid(self) -> bool:
        return self.import_batch.status == "validated" and not self.issues


class SalesOrderImportError(ValueError):
    """Raised when a sales-order source cannot be mapped or read."""


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as source_file:
            for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise SalesOrderImportError(
            f"Unable to calculate source file checksum: {exc}"
        ) from exc
    return f"sha256:{digest.hexdigest()}"


def _text(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return value.strip()


def _parse_date(
    value: str | None,
    *,
    row_number: int,
    field_name: str,
    issues: list[ImportIssue],
) -> date | None:
    normalized = _text(value)
    if normalized is None:
        issues.append(
            ImportIssue(row_number, field_name, "A value is required.")
        )
        return None

    try:
        return date.fromisoformat(normalized)
    except ValueError:
        try:
            return datetime.fromisoformat(normalized).date()
        except ValueError:
            issues.append(
                ImportIssue(
                    row_number,
                    field_name,
                    "Expected an ISO date (YYYY-MM-DD) or ISO datetime.",
                )
            )
            return None


def _parse_decimal(
    value: str | None,
    *,
    row_number: int,
    field_name: str,
    issues: list[ImportIssue],
    required: bool,
    positive: bool,
) -> Decimal | None:
    normalized = _text(value)
    if normalized is None:
        if required:
            issues.append(
                ImportIssue(row_number, field_name, "A value is required.")
            )
        return None

    try:
        number = Decimal(normalized)
    except InvalidOperation:
        issues.append(
            ImportIssue(row_number, field_name, "Expected a decimal number using '.' as decimal separator.")
        )
        return None

    if not number.is_finite():
        issues.append(
            ImportIssue(row_number, field_name, "The value must be a finite number.")
        )
        return None

    if positive and number <= 0:
        issues.append(
            ImportIssue(row_number, field_name, "The value must be greater than zero.")
        )
        return None

    if not positive and number < 0:
        issues.append(
            ImportIssue(row_number, field_name, "The value cannot be negative.")
        )
        return None

    return number


def _mapped_fields(
    profile: MappingProfile,
    columns: tuple[str, ...],
) -> dict[str, int]:
    if not isinstance(profile, MappingProfile):
        raise TypeError("profile must be a MappingProfile instance.")

    missing_fields = REQUIRED_IMPORT_FIELDS - {
        canonical for _, canonical in profile.mapping_definition
    }
    if missing_fields:
        missing = ", ".join(sorted(missing_fields))
        raise SalesOrderImportError(
            f"Mapping profile is missing required canonical field(s): {missing}."
        )

    column_indices: dict[str, int] = {}
    for index, column in enumerate(columns):
        normalized = normalize_column_label(column)
        if normalized in column_indices:
            raise SalesOrderImportError(
                f"Source file has duplicate normalized column '{column}'."
            )
        column_indices[normalized] = index

    field_indices: dict[str, int] = {}
    used_source_columns: set[str] = set()

    for source_column, canonical_field in profile.mapping_definition:
        if canonical_field not in SUPPORTED_IMPORT_FIELDS:
            raise SalesOrderImportError(
                f"Mapping profile contains unsupported canonical field '{canonical_field}'."
            )
        if canonical_field in field_indices:
            raise SalesOrderImportError(
                f"Mapping profile maps more than one source column to '{canonical_field}'."
            )

        normalized_source = normalize_column_label(source_column)
        if normalized_source in used_source_columns:
            raise SalesOrderImportError(
                f"Mapping profile selects source column '{source_column}' more than once."
            )
        if normalized_source not in column_indices:
            raise SalesOrderImportError(
                f"Mapped source column '{source_column}' was not found in the selected worksheet."
            )

        used_source_columns.add(normalized_source)
        field_indices[canonical_field] = column_indices[normalized_source]

    return field_indices


def _row_value(
    row: SourceRow,
    field_indices: dict[str, int],
    field_name: str,
) -> str | None:
    index = field_indices.get(field_name)
    if index is None:
        return None
    return row.values[index]


def _raw_payload(columns: tuple[str, ...], row: SourceRow) -> str:
    payload: dict[str, str | None] = {}
    for index, column in enumerate(columns):
        payload[column] = row.values[index] if index < len(row.values) else None
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def import_sales_orders(
    source_path: str | Path,
    *,
    profile: MappingProfile,
    site_id: UUID,
    header_row: int,
    sheet_name: str | None = None,
    imported_at: datetime | None = None,
) -> SalesOrderImportResult:
    """Validate and convert one mapped sheet into canonical sales-order records.

    The import is all-or-nothing: any row-level issue rejects the batch and
    returns no canonical business records. SourceRecord entries are retained
    in the result for every non-empty source row. Customer, product, order and
    line IDs are deterministic within their company/order keys, allowing a
    later persistence layer to recognize repeated imports.
    """
    if not isinstance(site_id, UUID):
        raise TypeError("site_id must be a UUID.")
    if not isinstance(profile, MappingProfile):
        raise TypeError("profile must be a MappingProfile instance.")

    timestamp = imported_at or datetime.now(timezone.utc)
    path = Path(source_path)

    try:
        source_batch = read_source_rows(
            path,
            header_row=header_row,
            sheet_name=sheet_name,
        )
    except (SourceRowReaderError, ValueError) as exc:
        raise SalesOrderImportError(str(exc)) from exc

    field_indices = _mapped_fields(profile, source_batch.columns)
    checksum = _file_sha256(path)
    import_batch_id = UUID(bytes=hashlib.sha256(
        (checksum + str(profile.id) + str(site_id) + source_batch.sheet_name).encode("utf-8")
    ).digest()[:16], version=4)

    issues: list[ImportIssue] = []
    source_records: list[SourceRecord] = []
    customers_by_code: dict[str, Customer] = {}
    products_by_sku: dict[str, Product] = {}
    orders_by_number: dict[str, SalesOrder] = {}
    lines: list[SalesOrderLine] = []
    line_numbers_by_order: dict[str, set[int]] = {}
    next_line_number_by_order: dict[str, int] = {}
    order_headers: dict[str, tuple[Any, ...]] = {}

    if not source_batch.rows:
        issues.append(
            ImportIssue(
                source_batch.header_row + 1,
                "source",
                "At least one non-empty data row is required.",
            )
        )

    for row in source_batch.rows:
        source_records.append(
            SourceRecord(
                id=uuid5(
                    import_batch_id,
                    f"source:{source_batch.sheet_name}:{row.row_number}",
                ),
                import_batch_id=import_batch_id,
                row_number=row.row_number,
                raw_payload=_raw_payload(source_batch.columns, row),
                sheet_name=source_batch.sheet_name,
            )
        )

        row_issue_count = len(issues)

        order_number = _text(_row_value(row, field_indices, "sales_order.order_number"))
        customer_code = _text(_row_value(row, field_indices, "customer.external_code"))
        customer_name = _text(_row_value(row, field_indices, "customer.name"))
        sku = _text(_row_value(row, field_indices, "product.sku"))
        product_name = _text(_row_value(row, field_indices, "product.name"))
        product_type = _text(_row_value(row, field_indices, "product.product_type"))
        product_uom = _text(_row_value(row, field_indices, "product.base_uom"))
        status = _text(_row_value(row, field_indices, "sales_order.status"))
        currency = _text(_row_value(row, field_indices, "sales_order.currency"))
        line_uom = _text(_row_value(row, field_indices, "sales_order_line.uom"))

        required_text_fields = (
            ("sales_order.order_number", order_number),
            ("customer.external_code", customer_code),
            ("customer.name", customer_name),
            ("product.sku", sku),
            ("product.name", product_name),
            ("product.product_type", product_type),
            ("product.base_uom", product_uom),
            ("sales_order.status", status),
            ("sales_order.currency", currency),
            ("sales_order_line.uom", line_uom),
        )
        for field_name, value in required_text_fields:
            if value is None:
                issues.append(
                    ImportIssue(row.row_number, field_name, "A value is required.")
                )

        order_date = _parse_date(
            _row_value(row, field_indices, "sales_order.order_date"),
            row_number=row.row_number,
            field_name="sales_order.order_date",
            issues=issues,
        )
        requested_delivery_date = _parse_date(
            _row_value(row, field_indices, "sales_order.requested_delivery_date"),
            row_number=row.row_number,
            field_name="sales_order.requested_delivery_date",
            issues=issues,
        )
        quantity = _parse_decimal(
            _row_value(row, field_indices, "sales_order_line.quantity"),
            row_number=row.row_number,
            field_name="sales_order_line.quantity",
            issues=issues,
            required=True,
            positive=True,
        )
        unit_price = _parse_decimal(
            _row_value(row, field_indices, "sales_order_line.unit_price"),
            row_number=row.row_number,
            field_name="sales_order_line.unit_price",
            issues=issues,
            required=False,
            positive=False,
        )

        if (
            order_date is not None
            and requested_delivery_date is not None
            and requested_delivery_date < order_date
        ):
            issues.append(
                ImportIssue(
                    row.row_number,
                    "sales_order.requested_delivery_date",
                    "Requested delivery date cannot be before order date.",
                )
            )

        if currency is not None:
            currency = currency.upper()
            if not _CURRENCY_PATTERN.fullmatch(currency):
                issues.append(
                    ImportIssue(
                        row.row_number,
                        "sales_order.currency",
                        "Currency must be a 3-letter code such as TRY or EUR.",
                    )
                )

        line_number_raw = _row_value(
            row, field_indices, "sales_order_line.line_number"
        )
        if line_number_raw is not None and line_number_raw.strip():
            try:
                line_number = int(line_number_raw.strip())
                if line_number <= 0:
                    raise ValueError
            except ValueError:
                issues.append(
                    ImportIssue(
                        row.row_number,
                        "sales_order_line.line_number",
                        "Line number must be a positive whole number.",
                    )
                )
                line_number = None
        else:
            order_key_for_sequence = (
                order_number.casefold() if order_number is not None else ""
            )
            line_number = next_line_number_by_order.get(
                order_key_for_sequence, 0
            ) + 1
            if order_number is not None:
                next_line_number_by_order[order_key_for_sequence] = line_number

        if len(issues) != row_issue_count:
            continue

        assert order_number is not None
        assert customer_code is not None
        assert customer_name is not None
        assert sku is not None
        assert product_name is not None
        assert product_type is not None
        assert product_uom is not None
        assert status is not None
        assert currency is not None
        assert line_uom is not None
        assert order_date is not None
        assert requested_delivery_date is not None
        assert quantity is not None
        assert line_number is not None

        customer_key = customer_code.casefold()
        customer = Customer(
            id=uuid5(profile.company_id, f"customer:{customer_key}"),
            company_id=profile.company_id,
            external_code=customer_code,
            name=customer_name,
        )
        existing_customer = customers_by_code.get(customer_key)
        if (
            existing_customer is not None
            and existing_customer.name.casefold() != customer.name.casefold()
        ):
            issues.append(
                ImportIssue(
                    row.row_number,
                    "customer.name",
                    f"Customer code '{customer_code}' has conflicting names in this file.",
                )
            )
        else:
            customers_by_code[customer_key] = customer

        product_key = sku.casefold()
        product = Product(
            id=uuid5(profile.company_id, f"product:{product_key}"),
            company_id=profile.company_id,
            sku=sku,
            name=product_name,
            product_type=product_type,
            base_uom=product_uom,
        )
        existing_product = products_by_sku.get(product_key)
        if existing_product is not None and (
            existing_product.name.casefold() != product.name.casefold()
            or existing_product.product_type.casefold() != product.product_type.casefold()
            or existing_product.base_uom.casefold() != product.base_uom.casefold()
        ):
            issues.append(
                ImportIssue(
                    row.row_number,
                    "product",
                    f"Product SKU '{sku}' has conflicting master data in this file.",
                )
            )
        else:
            products_by_sku[product_key] = product

        order_key = order_number.casefold()
        order_id = uuid5(profile.company_id, f"sales-order:{site_id}:{order_key}")
        header_signature = (
            customer.id,
            order_date,
            requested_delivery_date,
            status.casefold(),
            currency,
            site_id,
        )
        existing_header = order_headers.get(order_key)
        if existing_header is not None and existing_header != header_signature:
            issues.append(
                ImportIssue(
                    row.row_number,
                    "sales_order",
                    f"Order '{order_number}' has inconsistent header values across its lines.",
                )
            )
        else:
            order_headers[order_key] = header_signature
            orders_by_number[order_key] = SalesOrder(
                id=order_id,
                company_id=profile.company_id,
                site_id=site_id,
                customer_id=customer.id,
                order_number=order_number,
                order_date=order_date,
                requested_delivery_date=requested_delivery_date,
                status=status,
                currency=currency,
            )

        used_lines = line_numbers_by_order.setdefault(order_key, set())
        if line_number in used_lines:
            issues.append(
                ImportIssue(
                    row.row_number,
                    "sales_order_line.line_number",
                    f"Order '{order_number}' contains duplicate line number {line_number}.",
                )
            )
        else:
            used_lines.add(line_number)
            line_id = uuid5(order_id, f"sales-order-line:{line_number}")
            lines.append(
                SalesOrderLine(
                    id=line_id,
                    sales_order_id=order_id,
                    line_number=line_number,
                    product_id=product.id,
                    ordered_qty=quantity,
                    uom=line_uom,
                    unit_price=unit_price,
                )
            )

    valid = not issues
    import_batch = ImportBatch(
        id=import_batch_id,
        company_id=profile.company_id,
        source_file_name=source_batch.file_name,
        checksum=checksum,
        status="validated" if valid else "rejected",
        imported_at=timestamp,
        source_system_id=profile.source_system_id,
        mapping_profile_id=profile.id,
    )

    if not valid:
        return SalesOrderImportResult(
            import_batch=import_batch,
            customers=(),
            products=(),
            sales_orders=(),
            sales_order_lines=(),
            source_records=tuple(source_records),
            issues=tuple(issues),
        )

    return SalesOrderImportResult(
        import_batch=import_batch,
        customers=tuple(customers_by_code.values()),
        products=tuple(products_by_sku.values()),
        sales_orders=tuple(orders_by_number.values()),
        sales_order_lines=tuple(lines),
        source_records=tuple(source_records),
        issues=(),
    )


__all__ = [
    "ImportIssue",
    "SalesOrderImportError",
    "SalesOrderImportResult",
    "REQUIRED_IMPORT_FIELDS",
    "OPTIONAL_IMPORT_FIELDS",
    "import_sales_orders",
]
