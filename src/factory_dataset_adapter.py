from __future__ import annotations

from dataclasses import dataclass
import json
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, TypeVar
from uuid import UUID, uuid5

from domain_models import (
    BillOfMaterial,
    BillOfMaterialLine,
    CalendarException,
    Company,
    Customer,
    DowntimeEvent,
    GoodsReceipt,
    GoodsReceiptLine,
    InventoryBalance,
    InventoryLocation,
    Machine,
    Material,
    MaterialRequirement,
    OperationEvent,
    Product,
    ProductionOrder,
    ProductionOrderDemand,
    PurchaseOrder,
    PurchaseOrderLine,
    Routing,
    RoutingOperation,
    SalesOrder,
    SalesOrderLine,
    Shift,
    Site,
    Supplier,
    WorkCalendar,
    WorkCenter,
    WorkOrderOperation,
)
from factory_workbook_reader import FactoryWorkbookPreview, WorkbookRecord, inspect_factory_workbook


_ID_NAMESPACE = UUID("d26de8c8-7d9c-4c3e-9914-920b1e5a6c4c")
T = TypeVar("T")


@dataclass(frozen=True)
class FactoryScenarioCase:
    name: str
    description: str
    evidence_sheets: tuple[str, ...]


@dataclass(frozen=True)
class FactorySourceRow:
    """One original worksheet row retained for import lineage and audit."""

    worksheet: str
    row_number: int
    source_record_key: str | None
    entity_type: str | None
    entity_id: UUID | None
    raw_payload: str


@dataclass(frozen=True)
class FactoryDataset:
    """Typed, in-memory representation of the validated reference workbook.

    All source identifiers are converted to stable UUIDs using a fixed namespace.
    Re-loading the same workbook therefore produces the same entity IDs and
    preserves foreign-key relationships. No database writes are performed.
    """

    source_file_name: str
    reference_date: date
    source_rows: tuple[FactorySourceRow, ...]
    scenario_metadata: tuple[tuple[str, str], ...]
    scenario_cases: tuple[FactoryScenarioCase, ...]
    companies: tuple[Company, ...]
    sites: tuple[Site, ...]
    customers: tuple[Customer, ...]
    products: tuple[Product, ...]
    sales_orders: tuple[SalesOrder, ...]
    sales_order_lines: tuple[SalesOrderLine, ...]
    production_orders: tuple[ProductionOrder, ...]
    production_order_demands: tuple[ProductionOrderDemand, ...]
    work_centers: tuple[WorkCenter, ...]
    machines: tuple[Machine, ...]
    routings: tuple[Routing, ...]
    routing_operations: tuple[RoutingOperation, ...]
    work_order_operations: tuple[WorkOrderOperation, ...]
    operation_events: tuple[OperationEvent, ...]
    work_calendars: tuple[WorkCalendar, ...]
    shifts: tuple[Shift, ...]
    calendar_exceptions: tuple[CalendarException, ...]
    downtime_events: tuple[DowntimeEvent, ...]
    materials: tuple[Material, ...]
    bills_of_materials: tuple[BillOfMaterial, ...]
    bill_of_material_lines: tuple[BillOfMaterialLine, ...]
    material_requirements: tuple[MaterialRequirement, ...]
    inventory_locations: tuple[InventoryLocation, ...]
    inventory_balances: tuple[InventoryBalance, ...]
    suppliers: tuple[Supplier, ...]
    purchase_orders: tuple[PurchaseOrder, ...]
    purchase_order_lines: tuple[PurchaseOrderLine, ...]
    goods_receipts: tuple[GoodsReceipt, ...]
    goods_receipt_lines: tuple[GoodsReceiptLine, ...]

    @property
    def entity_count(self) -> int:
        return sum(
            len(getattr(self, field_name))
            for field_name in (
                "companies", "sites", "customers", "products",
                "sales_orders", "sales_order_lines", "production_orders",
                "production_order_demands", "work_centers", "machines",
                "routings", "routing_operations", "work_order_operations",
                "operation_events", "work_calendars", "shifts",
                "calendar_exceptions", "downtime_events", "materials",
                "bills_of_materials", "bill_of_material_lines",
                "material_requirements", "inventory_locations",
                "inventory_balances", "suppliers", "purchase_orders",
                "purchase_order_lines", "goods_receipts", "goods_receipt_lines",
            )
        )


class FactoryDatasetConversionError(ValueError):
    """Raised when a validated workbook value cannot become a domain record."""


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _text(record: WorkbookRecord, field_name: str, *, optional: bool = False) -> str | None:
    value = record.get(field_name)
    if _blank(value):
        if optional:
            return None
        raise ValueError(f"{field_name} is required.")
    return str(value).strip()


def _decimal(record: WorkbookRecord, field_name: str, *, optional: bool = False) -> Decimal | None:
    value = record.get(field_name)
    if _blank(value):
        if optional:
            return None
        raise ValueError(f"{field_name} is required.")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field_name} must be a decimal number.") from exc
    if not result.is_finite():
        raise ValueError(f"{field_name} must be finite.")
    return result


def _integer(record: WorkbookRecord, field_name: str) -> int:
    value = record.get(field_name)
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer.")
    try:
        decimal_value = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field_name} must be an integer.") from exc
    if not decimal_value.is_finite() or decimal_value != decimal_value.to_integral_value():
        raise ValueError(f"{field_name} must be an integer.")
    return int(decimal_value)


def _boolean(record: WorkbookRecord, field_name: str) -> bool:
    value = record.get(field_name)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"true", "yes", "1"}:
            return True
        if normalized in {"false", "no", "0"}:
            return False
    raise ValueError(f"{field_name} must be a boolean value.")


def _date(record: WorkbookRecord, field_name: str, *, optional: bool = False) -> date | None:
    value = record.get(field_name)
    if _blank(value):
        if optional:
            return None
        raise ValueError(f"{field_name} is required.")
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be an ISO date (YYYY-MM-DD).") from exc


def _datetime(record: WorkbookRecord, field_name: str, *, optional: bool = False) -> datetime | None:
    value = record.get(field_name)
    if _blank(value):
        if optional:
            return None
        raise ValueError(f"{field_name} is required.")
    if isinstance(value, datetime):
        result = value
    else:
        try:
            result = datetime.fromisoformat(str(value).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field_name} must be an ISO datetime.") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError(f"{field_name} must include a timezone offset.")
    return result


def _time(record: WorkbookRecord, field_name: str) -> time:
    value = record.get(field_name)
    if isinstance(value, time):
        return value
    try:
        return time.fromisoformat(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be an ISO local time.") from exc


def _uuid(sheet_name: str, source_id: str) -> UUID:
    return uuid5(_ID_NAMESPACE, f"innertech-moi:{sheet_name}:{source_id}")


def _construct(
    sheet_name: str,
    record: WorkbookRecord,
    factory: Callable[..., T],
    **kwargs: Any,
) -> T:
    try:
        return factory(**kwargs)
    except (TypeError, ValueError) as exc:
        raise FactoryDatasetConversionError(
            f"Worksheet '{sheet_name}', row {record.row_number}: {exc}"
        ) from exc


def _records(preview: FactoryWorkbookPreview, sheet_name: str) -> tuple[WorkbookRecord, ...]:
    return preview.get_worksheet(sheet_name).records


def _id(record: WorkbookRecord, sheet_name: str, id_field: str) -> UUID:
    return _uuid(sheet_name, str(_text(record, id_field)))


def _ref(record: WorkbookRecord, field_name: str, target_sheet: str, target_key: str) -> UUID:
    raw = _text(record, field_name)
    return _uuid(target_sheet, raw)


def _optional_ref(record: WorkbookRecord, field_name: str, target_sheet: str) -> UUID | None:
    raw = _text(record, field_name, optional=True)
    return _uuid(target_sheet, raw) if raw is not None else None


def build_factory_dataset(preview: FactoryWorkbookPreview) -> FactoryDataset:
    """Convert a valid reference-workbook preview into typed domain objects.

    This conversion is deterministic and in-memory only. The preview must have
    passed workbook structure, key and foreign-key validation before conversion.
    """
    if not isinstance(preview, FactoryWorkbookPreview):
        raise TypeError("preview must be a FactoryWorkbookPreview instance.")
    if not preview.is_valid:
        raise FactoryDatasetConversionError(
            "Cannot convert a workbook preview that contains validation issues."
        )
    if preview.reference_date is None:
        raise FactoryDatasetConversionError("A validated reference date is required.")

    metadata = tuple(
        (str(row.get("field")), str(row.get("value")))
        for row in _records(preview, "ScenarioGuide")
        if not _blank(row.get("field"))
    )
    scenario_cases = tuple(
        FactoryScenarioCase(
            name=str(row.get("scenario")),
            description=str(row.get("description")),
            evidence_sheets=tuple(
                part.strip()
                for part in str(row.get("evidence_sheets") or "").split(";")
                if part.strip()
            ),
        )
        for row in _records(preview, "ScenarioCases")
    )

    source_entity_types = {
        "Company": "company",
        "Sites": "site",
        "Customers": "customer",
        "Products": "product",
        "SalesOrders": "sales_order",
        "SalesOrderLines": "sales_order_line",
        "ProductionOrders": "production_order",
        "ProductionOrderDemand": "production_order_demand",
        "WorkCenters": "work_center",
        "Machines": "machine",
        "Routings": "routing",
        "RoutingOperations": "routing_operation",
        "WorkOrderOperations": "work_order_operation",
        "OperationEvents": "operation_event",
        "WorkCalendars": "work_calendar",
        "Shifts": "shift",
        "CalendarExceptions": "calendar_exception",
        "DowntimeEvents": "downtime_event",
        "Materials": "material",
        "BOMs": "bill_of_materials",
        "BOMLines": "bill_of_material_line",
        "MaterialRequirements": "material_requirement",
        "InventoryLocations": "inventory_location",
        "InventoryBalances": "inventory_balance",
        "Suppliers": "supplier",
        "PurchaseOrders": "purchase_order",
        "PurchaseOrderLines": "purchase_order_line",
        "GoodsReceipts": "goods_receipt",
        "GoodsReceiptLines": "goods_receipt_line",
    }
    source_rows: list[FactorySourceRow] = []
    from factory_workbook_reader import PRIMARY_KEYS

    for sheet in preview.worksheets:
        key_field = PRIMARY_KEYS.get(sheet.name)
        entity_type = source_entity_types.get(sheet.name)
        for row in sheet.records:
            source_key = (
                str(row.get(key_field)).strip()
                if key_field and not _blank(row.get(key_field))
                else None
            )
            entity_id = (
                _uuid(sheet.name, source_key)
                if entity_type is not None and source_key is not None
                else None
            )
            raw_payload = json.dumps(
                dict(row.values),
                ensure_ascii=False,
                sort_keys=True,
                default=lambda value: value.isoformat()
                if hasattr(value, "isoformat") else str(value),
            )
            source_rows.append(
                FactorySourceRow(
                    worksheet=sheet.name,
                    row_number=row.row_number,
                    source_record_key=source_key,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    raw_payload=raw_payload,
                )
            )

    companies = tuple(
        _construct("Company", row, Company,
            id=_id(row, "Company", "company_id"),
            name=_text(row, "company_name"),
            base_currency=_text(row, "base_currency"),
            default_timezone=_text(row, "default_timezone"),
        )
        for row in _records(preview, "Company")
    )
    sites = tuple(
        _construct("Sites", row, Site,
            id=_id(row, "Sites", "site_id"),
            company_id=_ref(row, "company_id", "Company", "company_id"),
            code=_text(row, "site_code"),
            name=_text(row, "site_name"),
            timezone=_text(row, "timezone"),
        )
        for row in _records(preview, "Sites")
    )
    customers = tuple(
        _construct("Customers", row, Customer,
            id=_id(row, "Customers", "customer_id"),
            company_id=_ref(row, "company_id", "Company", "company_id"),
            external_code=_text(row, "external_code"),
            name=_text(row, "customer_name"),
            active=_boolean(row, "active"),
        )
        for row in _records(preview, "Customers")
    )
    products = tuple(
        _construct("Products", row, Product,
            id=_id(row, "Products", "product_id"),
            company_id=_ref(row, "company_id", "Company", "company_id"),
            sku=_text(row, "sku"),
            name=_text(row, "product_name"),
            product_type=_text(row, "product_type"),
            base_uom=_text(row, "base_uom"),
            active=_boolean(row, "active"),
        )
        for row in _records(preview, "Products")
    )
    sales_orders = tuple(
        _construct("SalesOrders", row, SalesOrder,
            id=_id(row, "SalesOrders", "sales_order_id"),
            company_id=_ref(row, "company_id", "Company", "company_id"),
            site_id=_ref(row, "site_id", "Sites", "site_id"),
            customer_id=_ref(row, "customer_id", "Customers", "customer_id"),
            order_number=_text(row, "order_number"),
            order_date=_date(row, "order_date"),
            requested_delivery_date=_date(row, "requested_delivery_date"),
            status=_text(row, "status"),
            currency=_text(row, "currency"),
        )
        for row in _records(preview, "SalesOrders")
    )
    sales_order_lines = tuple(
        _construct("SalesOrderLines", row, SalesOrderLine,
            id=_id(row, "SalesOrderLines", "sales_order_line_id"),
            sales_order_id=_ref(row, "sales_order_id", "SalesOrders", "sales_order_id"),
            line_number=_integer(row, "line_number"),
            product_id=_ref(row, "product_id", "Products", "product_id"),
            ordered_qty=_decimal(row, "ordered_qty"),
            uom=_text(row, "uom"),
            unit_price=_decimal(row, "unit_price", optional=True),
        )
        for row in _records(preview, "SalesOrderLines")
    )
    production_orders = tuple(
        _construct("ProductionOrders", row, ProductionOrder,
            id=_id(row, "ProductionOrders", "production_order_id"),
            company_id=_ref(row, "company_id", "Company", "company_id"),
            site_id=_ref(row, "site_id", "Sites", "site_id"),
            production_number=_text(row, "production_number"),
            product_id=_ref(row, "product_id", "Products", "product_id"),
            planned_qty=_decimal(row, "planned_qty"),
            completed_qty=_decimal(row, "completed_qty"),
            status=_text(row, "status"),
            planned_start=_datetime(row, "planned_start", optional=True),
            planned_finish=_datetime(row, "planned_finish", optional=True),
        )
        for row in _records(preview, "ProductionOrders")
    )
    production_order_demands = tuple(
        _construct("ProductionOrderDemand", row, ProductionOrderDemand,
            id=_id(row, "ProductionOrderDemand", "demand_id"),
            production_order_id=_ref(row, "production_order_id", "ProductionOrders", "production_order_id"),
            sales_order_line_id=_ref(row, "sales_order_line_id", "SalesOrderLines", "sales_order_line_id"),
            allocated_qty=_decimal(row, "allocated_qty"),
            uom=_text(row, "uom"),
        )
        for row in _records(preview, "ProductionOrderDemand")
    )
    work_centers = tuple(
        _construct("WorkCenters", row, WorkCenter,
            id=_id(row, "WorkCenters", "work_center_id"),
            site_id=_ref(row, "site_id", "Sites", "site_id"),
            code=_text(row, "work_center_code"),
            name=_text(row, "work_center_name"),
            capacity_uom=_text(row, "capacity_uom"),
            active=_boolean(row, "active"),
        )
        for row in _records(preview, "WorkCenters")
    )
    machines = tuple(
        _construct("Machines", row, Machine,
            id=_id(row, "Machines", "machine_id"),
            site_id=_ref(row, "site_id", "Sites", "site_id"),
            work_center_id=_ref(row, "work_center_id", "WorkCenters", "work_center_id"),
            code=_text(row, "machine_code"),
            name=_text(row, "machine_name"),
            machine_type=_text(row, "machine_type"),
            active=_boolean(row, "active"),
        )
        for row in _records(preview, "Machines")
    )
    routings = tuple(
        _construct("Routings", row, Routing,
            id=_id(row, "Routings", "routing_id"),
            product_id=_ref(row, "product_id", "Products", "product_id"),
            version=_text(row, "version"),
            status=_text(row, "status"),
            effective_from=_date(row, "effective_from"),
            effective_to=_date(row, "effective_to", optional=True),
        )
        for row in _records(preview, "Routings")
    )
    routing_operations = tuple(
        _construct("RoutingOperations", row, RoutingOperation,
            id=_id(row, "RoutingOperations", "routing_operation_id"),
            routing_id=_ref(row, "routing_id", "Routings", "routing_id"),
            sequence=_integer(row, "sequence"),
            operation_code=_text(row, "operation_code"),
            work_center_id=_ref(row, "work_center_id", "WorkCenters", "work_center_id"),
            setup_time_seconds=_decimal(row, "setup_time_seconds"),
            cycle_time_seconds=_decimal(row, "cycle_time_seconds"),
            output_uom=_text(row, "output_uom"),
        )
        for row in _records(preview, "RoutingOperations")
    )
    work_order_operations = tuple(
        _construct("WorkOrderOperations", row, WorkOrderOperation,
            id=_id(row, "WorkOrderOperations", "work_order_operation_id"),
            production_order_id=_ref(row, "production_order_id", "ProductionOrders", "production_order_id"),
            routing_operation_id=_ref(row, "routing_operation_id", "RoutingOperations", "routing_operation_id"),
            sequence=_integer(row, "sequence"),
            work_center_id=_ref(row, "work_center_id", "WorkCenters", "work_center_id"),
            machine_id=_optional_ref(row, "machine_id", "Machines"),
            planned_qty=_decimal(row, "planned_qty"),
            completed_qty=_decimal(row, "completed_qty"),
            status=_text(row, "status"),
            planned_start=_datetime(row, "planned_start", optional=True),
            planned_finish=_datetime(row, "planned_finish", optional=True),
            actual_start=_datetime(row, "actual_start", optional=True),
            actual_finish=_datetime(row, "actual_finish", optional=True),
        )
        for row in _records(preview, "WorkOrderOperations")
    )
    operation_events = tuple(
        _construct("OperationEvents", row, OperationEvent,
            id=_id(row, "OperationEvents", "operation_event_id"),
            work_order_operation_id=_ref(row, "work_order_operation_id", "WorkOrderOperations", "work_order_operation_id"),
            event_type=_text(row, "event_type"),
            occurred_at=_datetime(row, "occurred_at"),
            quantity=_decimal(row, "quantity", optional=True),
            reason_code=_text(row, "reason_code", optional=True),
            notes=_text(row, "notes", optional=True),
        )
        for row in _records(preview, "OperationEvents")
    )
    work_calendars = tuple(
        _construct("WorkCalendars", row, WorkCalendar,
            id=_id(row, "WorkCalendars", "work_calendar_id"),
            site_id=_ref(row, "site_id", "Sites", "site_id"),
            name=_text(row, "calendar_name"),
            timezone=_text(row, "timezone"),
        )
        for row in _records(preview, "WorkCalendars")
    )
    shifts = tuple(
        _construct("Shifts", row, Shift,
            id=_id(row, "Shifts", "shift_id"),
            work_calendar_id=_ref(row, "work_calendar_id", "WorkCalendars", "work_calendar_id"),
            name=_text(row, "shift_name"),
            weekday=_integer(row, "weekday"),
            start_local_time=_time(row, "start_local_time"),
            end_local_time=_time(row, "end_local_time"),
            effective_from=_date(row, "effective_from"),
            effective_to=_date(row, "effective_to", optional=True),
        )
        for row in _records(preview, "Shifts")
    )
    calendar_exceptions = tuple(
        _construct("CalendarExceptions", row, CalendarException,
            id=_id(row, "CalendarExceptions", "calendar_exception_id"),
            work_calendar_id=_ref(row, "work_calendar_id", "WorkCalendars", "work_calendar_id"),
            start_at=_datetime(row, "start_at"),
            end_at=_datetime(row, "end_at"),
            exception_type=_text(row, "exception_type"),
            reason=_text(row, "reason", optional=True),
        )
        for row in _records(preview, "CalendarExceptions")
    )
    downtime_events = tuple(
        _construct("DowntimeEvents", row, DowntimeEvent,
            id=_id(row, "DowntimeEvents", "downtime_event_id"),
            site_id=_ref(row, "site_id", "Sites", "site_id"),
            machine_id=_optional_ref(row, "machine_id", "Machines"),
            work_center_id=_optional_ref(row, "work_center_id", "WorkCenters"),
            start_at=_datetime(row, "start_at"),
            end_at=_datetime(row, "end_at", optional=True),
            downtime_type=_text(row, "downtime_type"),
            planned=_boolean(row, "planned"),
            reason_code=_text(row, "reason_code", optional=True),
        )
        for row in _records(preview, "DowntimeEvents")
    )
    materials = tuple(
        _construct("Materials", row, Material,
            id=_id(row, "Materials", "material_id"),
            company_id=_ref(row, "company_id", "Company", "company_id"),
            material_code=_text(row, "material_code"),
            name=_text(row, "material_name"),
            base_uom=_text(row, "base_uom"),
            active=_boolean(row, "active"),
        )
        for row in _records(preview, "Materials")
    )
    bills_of_materials = tuple(
        _construct("BOMs", row, BillOfMaterial,
            id=_id(row, "BOMs", "bom_id"),
            product_id=_ref(row, "product_id", "Products", "product_id"),
            version=_text(row, "version"),
            status=_text(row, "status"),
            effective_from=_date(row, "effective_from"),
            effective_to=_date(row, "effective_to", optional=True),
        )
        for row in _records(preview, "BOMs")
    )
    bill_of_material_lines = tuple(
        _construct("BOMLines", row, BillOfMaterialLine,
            id=_id(row, "BOMLines", "bom_line_id"),
            bom_id=_ref(row, "bom_id", "BOMs", "bom_id"),
            line_number=_integer(row, "line_number"),
            material_id=_ref(row, "material_id", "Materials", "material_id"),
            quantity_per=_decimal(row, "quantity_per"),
            uom=_text(row, "uom"),
            scrap_factor=_decimal(row, "scrap_factor"),
        )
        for row in _records(preview, "BOMLines")
    )
    material_requirements = tuple(
        _construct("MaterialRequirements", row, MaterialRequirement,
            id=_id(row, "MaterialRequirements", "material_requirement_id"),
            production_order_id=_ref(row, "production_order_id", "ProductionOrders", "production_order_id"),
            material_id=_ref(row, "material_id", "Materials", "material_id"),
            required_qty=_decimal(row, "required_qty"),
            allocated_qty=_decimal(row, "allocated_qty"),
            uom=_text(row, "uom"),
            required_at=_datetime(row, "required_at", optional=True),
            work_order_operation_id=_optional_ref(row, "work_order_operation_id", "WorkOrderOperations"),
        )
        for row in _records(preview, "MaterialRequirements")
    )
    inventory_locations = tuple(
        _construct("InventoryLocations", row, InventoryLocation,
            id=_id(row, "InventoryLocations", "inventory_location_id"),
            site_id=_ref(row, "site_id", "Sites", "site_id"),
            code=_text(row, "location_code"),
            name=_text(row, "location_name"),
        )
        for row in _records(preview, "InventoryLocations")
    )
    inventory_balances = tuple(
        _construct("InventoryBalances", row, InventoryBalance,
            id=_id(row, "InventoryBalances", "inventory_balance_id"),
            material_id=_ref(row, "material_id", "Materials", "material_id"),
            inventory_location_id=_ref(row, "inventory_location_id", "InventoryLocations", "inventory_location_id"),
            on_hand_qty=_decimal(row, "on_hand_qty"),
            reserved_qty=_decimal(row, "reserved_qty"),
            uom=_text(row, "uom"),
            as_of_at=_datetime(row, "as_of_at"),
        )
        for row in _records(preview, "InventoryBalances")
    )
    suppliers = tuple(
        _construct("Suppliers", row, Supplier,
            id=_id(row, "Suppliers", "supplier_id"),
            company_id=_ref(row, "company_id", "Company", "company_id"),
            supplier_code=_text(row, "supplier_code"),
            name=_text(row, "supplier_name"),
            active=_boolean(row, "active"),
        )
        for row in _records(preview, "Suppliers")
    )
    purchase_orders = tuple(
        _construct("PurchaseOrders", row, PurchaseOrder,
            id=_id(row, "PurchaseOrders", "purchase_order_id"),
            company_id=_ref(row, "company_id", "Company", "company_id"),
            site_id=_ref(row, "site_id", "Sites", "site_id"),
            supplier_id=_ref(row, "supplier_id", "Suppliers", "supplier_id"),
            po_number=_text(row, "po_number"),
            order_date=_date(row, "order_date"),
            status=_text(row, "status"),
            currency=_text(row, "currency"),
        )
        for row in _records(preview, "PurchaseOrders")
    )
    purchase_order_lines = tuple(
        _construct("PurchaseOrderLines", row, PurchaseOrderLine,
            id=_id(row, "PurchaseOrderLines", "purchase_order_line_id"),
            purchase_order_id=_ref(row, "purchase_order_id", "PurchaseOrders", "purchase_order_id"),
            line_number=_integer(row, "line_number"),
            material_id=_ref(row, "material_id", "Materials", "material_id"),
            ordered_qty=_decimal(row, "ordered_qty"),
            uom=_text(row, "uom"),
            promised_date=_date(row, "promised_date", optional=True),
        )
        for row in _records(preview, "PurchaseOrderLines")
    )
    goods_receipts = tuple(
        _construct("GoodsReceipts", row, GoodsReceipt,
            id=_id(row, "GoodsReceipts", "goods_receipt_id"),
            purchase_order_id=_ref(row, "purchase_order_id", "PurchaseOrders", "purchase_order_id"),
            received_at=_datetime(row, "received_at"),
            supplier_document_number=_text(row, "supplier_document_number", optional=True),
        )
        for row in _records(preview, "GoodsReceipts")
    )
    goods_receipt_lines = tuple(
        _construct("GoodsReceiptLines", row, GoodsReceiptLine,
            id=_id(row, "GoodsReceiptLines", "goods_receipt_line_id"),
            goods_receipt_id=_ref(row, "goods_receipt_id", "GoodsReceipts", "goods_receipt_id"),
            purchase_order_line_id=_ref(row, "purchase_order_line_id", "PurchaseOrderLines", "purchase_order_line_id"),
            inventory_location_id=_ref(row, "inventory_location_id", "InventoryLocations", "inventory_location_id"),
            received_qty=_decimal(row, "received_qty"),
            uom=_text(row, "uom"),
        )
        for row in _records(preview, "GoodsReceiptLines")
    )

    return FactoryDataset(
        source_file_name=preview.file_name,
        reference_date=preview.reference_date,
        source_rows=tuple(source_rows),
        scenario_metadata=metadata,
        scenario_cases=scenario_cases,
        companies=companies,
        sites=sites,
        customers=customers,
        products=products,
        sales_orders=sales_orders,
        sales_order_lines=sales_order_lines,
        production_orders=production_orders,
        production_order_demands=production_order_demands,
        work_centers=work_centers,
        machines=machines,
        routings=routings,
        routing_operations=routing_operations,
        work_order_operations=work_order_operations,
        operation_events=operation_events,
        work_calendars=work_calendars,
        shifts=shifts,
        calendar_exceptions=calendar_exceptions,
        downtime_events=downtime_events,
        materials=materials,
        bills_of_materials=bills_of_materials,
        bill_of_material_lines=bill_of_material_lines,
        material_requirements=material_requirements,
        inventory_locations=inventory_locations,
        inventory_balances=inventory_balances,
        suppliers=suppliers,
        purchase_orders=purchase_orders,
        purchase_order_lines=purchase_order_lines,
        goods_receipts=goods_receipts,
        goods_receipt_lines=goods_receipt_lines,
    )


def load_factory_dataset(source_path: str) -> FactoryDataset:
    """Inspect and convert a reference workbook in one read-only operation."""
    preview = inspect_factory_workbook(source_path)
    if not preview.is_valid:
        details = "; ".join(
            f"{issue.worksheet}!{issue.field} row {issue.row_number}: {issue.message}"
            for issue in preview.issues
        )
        raise FactoryDatasetConversionError(
            f"Factory workbook validation failed: {details}"
        )
    return build_factory_dataset(preview)


__all__ = [
    "FactoryDataset",
    "FactoryDatasetConversionError",
    "FactoryScenarioCase",
    "FactorySourceRow",
    "build_factory_dataset",
    "load_factory_dataset",
]