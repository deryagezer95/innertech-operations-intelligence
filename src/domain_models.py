"""Canonical manufacturing domain records.

These models are introduced alongside the legacy Order model. They define
validated in-memory domain records; persistence and cross-record relationship
validation are handled by later layers.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
import re
from uuid import UUID, uuid4


_CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")


def _require_non_negative(value: Decimal, field_name: str) -> None:
    if not isinstance(value, Decimal):
        raise TypeError(f"{field_name} must be a Decimal.")
    if value < 0:
        raise ValueError(f"{field_name} cannot be negative.")


def _require_positive(value: Decimal, field_name: str) -> None:
    if not isinstance(value, Decimal):
        raise TypeError(f"{field_name} must be a Decimal.")
    if value <= 0:
        raise ValueError(f"{field_name} must be greater than zero.")


@dataclass(frozen=True)
class Company:
    name: str
    base_currency: str
    default_timezone: str
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.name, "name")
        _require_text(self.default_timezone, "default_timezone")
        if not _CURRENCY_PATTERN.fullmatch(self.base_currency):
            raise ValueError("base_currency must be a 3-letter uppercase currency code.")


@dataclass(frozen=True)
class Site:
    company_id: UUID
    code: str
    name: str
    timezone: str
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.code, "code")
        _require_text(self.name, "name")
        _require_text(self.timezone, "timezone")


@dataclass(frozen=True)
class Customer:
    company_id: UUID
    external_code: str
    name: str
    active: bool = True
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.external_code, "external_code")
        _require_text(self.name, "name")


@dataclass(frozen=True)
class Product:
    company_id: UUID
    sku: str
    name: str
    product_type: str
    base_uom: str
    active: bool = True
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.sku, "sku")
        _require_text(self.name, "name")
        _require_text(self.product_type, "product_type")
        _require_text(self.base_uom, "base_uom")


@dataclass(frozen=True)
class SalesOrder:
    company_id: UUID
    site_id: UUID
    customer_id: UUID
    order_number: str
    order_date: date
    requested_delivery_date: date
    status: str
    currency: str
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.order_number, "order_number")
        _require_text(self.status, "status")
        if not _CURRENCY_PATTERN.fullmatch(self.currency):
            raise ValueError("currency must be a 3-letter uppercase currency code.")
        if self.requested_delivery_date < self.order_date:
            raise ValueError("requested_delivery_date cannot be before order_date.")


@dataclass(frozen=True)
class SalesOrderLine:
    sales_order_id: UUID
    line_number: int
    product_id: UUID
    ordered_qty: Decimal
    uom: str
    unit_price: Decimal | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if self.line_number <= 0:
            raise ValueError("line_number must be greater than zero.")
        _require_positive(self.ordered_qty, "ordered_qty")
        _require_text(self.uom, "uom")
        if self.unit_price is not None:
            _require_non_negative(self.unit_price, "unit_price")


@dataclass(frozen=True)
class ProductionOrder:
    company_id: UUID
    site_id: UUID
    production_number: str
    product_id: UUID
    planned_qty: Decimal
    completed_qty: Decimal
    status: str
    planned_start: datetime | None = None
    planned_finish: datetime | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.production_number, "production_number")
        _require_text(self.status, "status")
        _require_positive(self.planned_qty, "planned_qty")
        _require_non_negative(self.completed_qty, "completed_qty")
        if self.completed_qty > self.planned_qty:
            raise ValueError("completed_qty cannot exceed planned_qty.")
        if (
            self.planned_start is not None
            and self.planned_finish is not None
            and self.planned_finish < self.planned_start
        ):
            raise ValueError("planned_finish cannot be before planned_start.")


@dataclass(frozen=True)
class ProductionOrderDemand:
    production_order_id: UUID
    sales_order_line_id: UUID
    allocated_qty: Decimal
    uom: str
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_positive(self.allocated_qty, "allocated_qty")
        _require_text(self.uom, "uom")


@dataclass(frozen=True)
class WorkCenter:
    site_id: UUID
    code: str
    name: str
    capacity_uom: str
    active: bool = True
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.code, "code")
        _require_text(self.name, "name")
        _require_text(self.capacity_uom, "capacity_uom")


@dataclass(frozen=True)
class Machine:
    site_id: UUID
    work_center_id: UUID
    code: str
    name: str
    machine_type: str
    active: bool = True
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.code, "code")
        _require_text(self.name, "name")
        _require_text(self.machine_type, "machine_type")


@dataclass(frozen=True)
class Routing:
    product_id: UUID
    version: str
    status: str
    effective_from: date
    effective_to: date | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.version, "version")
        _require_text(self.status, "status")
        if (
            self.effective_to is not None
            and self.effective_to < self.effective_from
        ):
            raise ValueError("effective_to cannot be before effective_from.")


@dataclass(frozen=True)
class RoutingOperation:
    routing_id: UUID
    sequence: int
    operation_code: str
    work_center_id: UUID
    setup_time_seconds: Decimal
    cycle_time_seconds: Decimal
    output_uom: str
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if self.sequence <= 0:
            raise ValueError("sequence must be greater than zero.")
        _require_text(self.operation_code, "operation_code")
        _require_non_negative(self.setup_time_seconds, "setup_time_seconds")
        _require_non_negative(self.cycle_time_seconds, "cycle_time_seconds")
        _require_text(self.output_uom, "output_uom")


def _require_aware_datetime(value: datetime | None, field_name: str) -> None:
    if value is None:
        return
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include timezone information.")


@dataclass(frozen=True)
class WorkOrderOperation:
    production_order_id: UUID
    routing_operation_id: UUID
    sequence: int
    work_center_id: UUID
    planned_qty: Decimal
    completed_qty: Decimal
    status: str
    machine_id: UUID | None = None
    planned_start: datetime | None = None
    planned_finish: datetime | None = None
    actual_start: datetime | None = None
    actual_finish: datetime | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if self.sequence <= 0:
            raise ValueError("sequence must be greater than zero.")
        _require_positive(self.planned_qty, "planned_qty")
        _require_non_negative(self.completed_qty, "completed_qty")
        if self.completed_qty > self.planned_qty:
            raise ValueError("completed_qty cannot exceed planned_qty.")
        _require_text(self.status, "status")

        timestamps = (
            ("planned_start", self.planned_start),
            ("planned_finish", self.planned_finish),
            ("actual_start", self.actual_start),
            ("actual_finish", self.actual_finish),
        )
        for field_name, value in timestamps:
            _require_aware_datetime(value, field_name)

        if (
            self.planned_start is not None
            and self.planned_finish is not None
            and self.planned_finish < self.planned_start
        ):
            raise ValueError("planned_finish cannot be before planned_start.")
        if (
            self.actual_start is not None
            and self.actual_finish is not None
            and self.actual_finish < self.actual_start
        ):
            raise ValueError("actual_finish cannot be before actual_start.")


@dataclass(frozen=True)
class OperationEvent:
    work_order_operation_id: UUID
    event_type: str
    occurred_at: datetime
    quantity: Decimal | None = None
    reason_code: str | None = None
    notes: str | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.event_type, "event_type")
        _require_aware_datetime(self.occurred_at, "occurred_at")
        if self.quantity is not None:
            _require_non_negative(self.quantity, "quantity")
        if self.reason_code is not None:
            _require_text(self.reason_code, "reason_code")


@dataclass(frozen=True)
class WorkCalendar:
    site_id: UUID
    name: str
    timezone: str
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.name, "name")
        _require_text(self.timezone, "timezone")


@dataclass(frozen=True)
class Shift:
    work_calendar_id: UUID
    name: str
    weekday: int
    start_local_time: time
    end_local_time: time
    effective_from: date
    effective_to: date | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.name, "name")
        if not 0 <= self.weekday <= 6:
            raise ValueError("weekday must be between 0 (Monday) and 6 (Sunday).")
        if self.start_local_time == self.end_local_time:
            raise ValueError("A shift cannot have the same start and end time.")
        if (
            self.effective_to is not None
            and self.effective_to < self.effective_from
        ):
            raise ValueError("effective_to cannot be before effective_from.")

    @property
    def ends_next_day(self) -> bool:
        """Whether this shift ends on the calendar day after it starts."""
        return self.end_local_time < self.start_local_time


@dataclass(frozen=True)
class CalendarException:
    work_calendar_id: UUID
    start_at: datetime
    end_at: datetime
    exception_type: str
    reason: str | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_aware_datetime(self.start_at, "start_at")
        _require_aware_datetime(self.end_at, "end_at")
        _require_text(self.exception_type, "exception_type")
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at.")
        if self.reason is not None:
            _require_text(self.reason, "reason")


@dataclass(frozen=True)
class DowntimeEvent:
    site_id: UUID
    start_at: datetime
    downtime_type: str
    machine_id: UUID | None = None
    work_center_id: UUID | None = None
    end_at: datetime | None = None
    planned: bool = False
    reason_code: str | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_aware_datetime(self.start_at, "start_at")
        _require_aware_datetime(self.end_at, "end_at")
        _require_text(self.downtime_type, "downtime_type")
        if self.machine_id is None and self.work_center_id is None:
            raise ValueError("A downtime event must reference a machine or work center.")
        if self.end_at is not None and self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at.")
        if self.reason_code is not None:
            _require_text(self.reason_code, "reason_code")


@dataclass(frozen=True)
class Material:
    company_id: UUID
    material_code: str
    name: str
    base_uom: str
    active: bool = True
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.material_code, "material_code")
        _require_text(self.name, "name")
        _require_text(self.base_uom, "base_uom")


@dataclass(frozen=True)
class BillOfMaterial:
    product_id: UUID
    version: str
    status: str
    effective_from: date
    effective_to: date | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.version, "version")
        _require_text(self.status, "status")
        if (
            self.effective_to is not None
            and self.effective_to < self.effective_from
        ):
            raise ValueError("effective_to cannot be before effective_from.")


@dataclass(frozen=True)
class BillOfMaterialLine:
    bom_id: UUID
    line_number: int
    material_id: UUID
    quantity_per: Decimal
    uom: str
    scrap_factor: Decimal = Decimal("0")
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if self.line_number <= 0:
            raise ValueError("line_number must be greater than zero.")
        _require_positive(self.quantity_per, "quantity_per")
        _require_non_negative(self.scrap_factor, "scrap_factor")
        _require_text(self.uom, "uom")


@dataclass(frozen=True)
class MaterialRequirement:
    production_order_id: UUID
    material_id: UUID
    required_qty: Decimal
    allocated_qty: Decimal
    uom: str
    required_at: datetime | None = None
    work_order_operation_id: UUID | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_positive(self.required_qty, "required_qty")
        _require_non_negative(self.allocated_qty, "allocated_qty")
        if self.allocated_qty > self.required_qty:
            raise ValueError("allocated_qty cannot exceed required_qty.")
        _require_text(self.uom, "uom")
        _require_aware_datetime(self.required_at, "required_at")


@dataclass(frozen=True)
class InventoryLocation:
    site_id: UUID
    code: str
    name: str
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.code, "code")
        _require_text(self.name, "name")


@dataclass(frozen=True)
class InventoryBalance:
    material_id: UUID
    inventory_location_id: UUID
    on_hand_qty: Decimal
    reserved_qty: Decimal
    uom: str
    as_of_at: datetime
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_non_negative(self.on_hand_qty, "on_hand_qty")
        _require_non_negative(self.reserved_qty, "reserved_qty")
        if self.reserved_qty > self.on_hand_qty:
            raise ValueError("reserved_qty cannot exceed on_hand_qty.")
        _require_text(self.uom, "uom")
        _require_aware_datetime(self.as_of_at, "as_of_at")
        if self.as_of_at is None:
            raise ValueError("as_of_at is required.")

    @property
    def available_qty(self) -> Decimal:
        """Return stock available after existing reservations."""
        return self.on_hand_qty - self.reserved_qty


@dataclass(frozen=True)
class Supplier:
    company_id: UUID
    supplier_code: str
    name: str
    active: bool = True
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.supplier_code, "supplier_code")
        _require_text(self.name, "name")


@dataclass(frozen=True)
class PurchaseOrder:
    company_id: UUID
    site_id: UUID
    supplier_id: UUID
    po_number: str
    order_date: date
    status: str
    currency: str
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.po_number, "po_number")
        _require_text(self.status, "status")
        if not _CURRENCY_PATTERN.fullmatch(self.currency):
            raise ValueError("currency must be a 3-letter uppercase currency code.")


@dataclass(frozen=True)
class PurchaseOrderLine:
    purchase_order_id: UUID
    line_number: int
    material_id: UUID
    ordered_qty: Decimal
    uom: str
    promised_date: date | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if self.line_number <= 0:
            raise ValueError("line_number must be greater than zero.")
        _require_positive(self.ordered_qty, "ordered_qty")
        _require_text(self.uom, "uom")


@dataclass(frozen=True)
class GoodsReceipt:
    purchase_order_id: UUID
    received_at: datetime
    supplier_document_number: str | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_aware_datetime(self.received_at, "received_at")
        if self.supplier_document_number is not None:
            _require_text(self.supplier_document_number, "supplier_document_number")


@dataclass(frozen=True)
class GoodsReceiptLine:
    goods_receipt_id: UUID
    purchase_order_line_id: UUID
    inventory_location_id: UUID
    received_qty: Decimal
    uom: str
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_positive(self.received_qty, "received_qty")
        _require_text(self.uom, "uom")


@dataclass(frozen=True)
class SourceSystem:
    company_id: UUID
    name: str
    system_type: str
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.name, "name")
        _require_text(self.system_type, "system_type")


@dataclass(frozen=True)
class MappingProfile:
    company_id: UUID
    name: str
    version: int
    mapping_definition: tuple[tuple[str, str], ...]
    source_system_id: UUID | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.name, "name")
        if self.version <= 0:
            raise ValueError("version must be greater than zero.")
        if not self.mapping_definition:
            raise ValueError("mapping_definition cannot be empty.")

        source_fields: set[str] = set()
        for source_field, canonical_field in self.mapping_definition:
            _require_text(source_field, "source_field")
            _require_text(canonical_field, "canonical_field")
            normalized_source = source_field.strip().casefold()
            if normalized_source in source_fields:
                raise ValueError("mapping_definition contains duplicate source fields.")
            source_fields.add(normalized_source)


@dataclass(frozen=True)
class ImportBatch:
    company_id: UUID
    source_file_name: str
    checksum: str
    status: str
    imported_at: datetime
    source_system_id: UUID | None = None
    mapping_profile_id: UUID | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        _require_text(self.source_file_name, "source_file_name")
        _require_text(self.checksum, "checksum")
        _require_text(self.status, "status")
        _require_aware_datetime(self.imported_at, "imported_at")


@dataclass(frozen=True)
class SourceRecord:
    import_batch_id: UUID
    row_number: int
    raw_payload: str
    sheet_name: str | None = None
    source_record_key: str | None = None
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if self.row_number <= 0:
            raise ValueError("row_number must be greater than zero.")
        _require_text(self.raw_payload, "raw_payload")
        if self.sheet_name is not None:
            _require_text(self.sheet_name, "sheet_name")
        if self.source_record_key is not None:
            _require_text(self.source_record_key, "source_record_key")
