from __future__ import annotations

from dataclasses import dataclass
import hashlib
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid5

import sqlite3

from domain_models import ImportBatch, SourceRecord
from factory_dataset_adapter import FactoryDataset, FactorySourceRow
from domain_models import (
    CalendarException,
    DowntimeEvent,
    GoodsReceipt,
    GoodsReceiptLine,
    InventoryBalance,
    Machine,
    Material,
    MaterialRequirement,
    ProductionOrder,
    ProductionOrderDemand,
    PurchaseOrder,
    PurchaseOrderLine,
    Routing,
    RoutingOperation,
    Shift,
    Supplier,
    WorkCalendar,
    WorkCenter,
    WorkOrderOperation,
)
from operational_store import (
    OperationalStore,
    OperationalStoreConflictError,
    OperationalStoreError,
    OperationalStoreIntegrityError,
)


@dataclass(frozen=True)
class FactorySourceLink:
    source_record_id: UUID
    entity_type: str
    entity_id: UUID


@dataclass(frozen=True)
class FactoryDatasetSaveResult:
    import_batch_id: UUID
    status: str
    inserted_entities: int
    inserted_source_records: int
    total_entities: int
    total_source_records: int

    @property
    def already_imported(self) -> bool:
        return self.status == "already_imported"


class FactoryDatasetStore(OperationalStore):
    """Transactional persistence for the full synthetic/reference factory slice.

    It extends OperationalStore and reuses its company, site, customer, product,
    order, line, import-batch and source-record tables. Additional manufacturing,
    inventory and procurement tables are created in the same SQLite database.
    The complete import, including source lineage and row-to-entity links, is
    committed or rolled back as one transaction.
    """

    _ENTITY_TABLES = (
        "production_orders",
        "production_order_demands",
        "work_centers",
        "machines",
        "routings",
        "routing_operations",
        "work_order_operations",
        "operation_events",
        "work_calendars",
        "shifts",
        "calendar_exceptions",
        "downtime_events",
        "materials",
        "bills_of_materials",
        "bill_of_material_lines",
        "material_requirements",
        "inventory_locations",
        "inventory_balances",
        "suppliers",
        "purchase_orders",
        "purchase_order_lines",
        "goods_receipts",
        "goods_receipt_lines",
    )

    def __init__(
        self,
        database_path: str | Path,
        *,
        timeout_seconds: float = 5.0,
    ) -> None:
        super().__init__(database_path, timeout_seconds=timeout_seconds)
        try:
            self._initialize_factory_schema()
        except Exception:
            self.close()
            raise

    def _initialize_factory_schema(self) -> None:
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS factory_import_manifests (
                import_batch_id TEXT PRIMARY KEY
                    REFERENCES import_batches(id) ON DELETE RESTRICT,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                source_checksum TEXT NOT NULL,
                source_file_name TEXT NOT NULL,
                entity_count INTEGER NOT NULL CHECK (entity_count >= 0),
                source_row_count INTEGER NOT NULL CHECK (source_row_count >= 0),
                UNIQUE (company_id, source_checksum)
            );

            CREATE TABLE IF NOT EXISTS source_record_entity_links (
                source_record_id TEXT PRIMARY KEY
                    REFERENCES source_records(id) ON DELETE RESTRICT,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS production_orders (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                site_id TEXT NOT NULL REFERENCES sites(id) ON DELETE RESTRICT,
                production_number TEXT NOT NULL,
                product_id TEXT NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
                planned_qty TEXT NOT NULL,
                completed_qty TEXT NOT NULL,
                status TEXT NOT NULL,
                planned_start TEXT,
                planned_finish TEXT,
                UNIQUE (company_id, site_id, production_number)
            );

            CREATE TABLE IF NOT EXISTS production_order_demands (
                id TEXT PRIMARY KEY,
                production_order_id TEXT NOT NULL REFERENCES production_orders(id) ON DELETE RESTRICT,
                sales_order_line_id TEXT NOT NULL REFERENCES sales_order_lines(id) ON DELETE RESTRICT,
                allocated_qty TEXT NOT NULL,
                uom TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS work_centers (
                id TEXT PRIMARY KEY,
                site_id TEXT NOT NULL REFERENCES sites(id) ON DELETE RESTRICT,
                code TEXT NOT NULL,
                code_key TEXT NOT NULL,
                name TEXT NOT NULL,
                capacity_uom TEXT NOT NULL,
                active INTEGER NOT NULL CHECK (active IN (0, 1)),
                UNIQUE (site_id, code_key)
            );

            CREATE TABLE IF NOT EXISTS machines (
                id TEXT PRIMARY KEY,
                site_id TEXT NOT NULL REFERENCES sites(id) ON DELETE RESTRICT,
                work_center_id TEXT NOT NULL REFERENCES work_centers(id) ON DELETE RESTRICT,
                code TEXT NOT NULL,
                code_key TEXT NOT NULL,
                name TEXT NOT NULL,
                machine_type TEXT NOT NULL,
                active INTEGER NOT NULL CHECK (active IN (0, 1)),
                UNIQUE (site_id, code_key)
            );

            CREATE TABLE IF NOT EXISTS routings (
                id TEXT PRIMARY KEY,
                product_id TEXT NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
                version TEXT NOT NULL,
                status TEXT NOT NULL,
                effective_from TEXT NOT NULL,
                effective_to TEXT,
                UNIQUE (product_id, version)
            );

            CREATE TABLE IF NOT EXISTS routing_operations (
                id TEXT PRIMARY KEY,
                routing_id TEXT NOT NULL REFERENCES routings(id) ON DELETE RESTRICT,
                sequence INTEGER NOT NULL CHECK (sequence > 0),
                operation_code TEXT NOT NULL,
                work_center_id TEXT NOT NULL REFERENCES work_centers(id) ON DELETE RESTRICT,
                setup_time_seconds TEXT NOT NULL,
                cycle_time_seconds TEXT NOT NULL,
                output_uom TEXT NOT NULL,
                UNIQUE (routing_id, sequence)
            );

            CREATE TABLE IF NOT EXISTS work_order_operations (
                id TEXT PRIMARY KEY,
                production_order_id TEXT NOT NULL REFERENCES production_orders(id) ON DELETE RESTRICT,
                routing_operation_id TEXT NOT NULL REFERENCES routing_operations(id) ON DELETE RESTRICT,
                sequence INTEGER NOT NULL CHECK (sequence > 0),
                work_center_id TEXT NOT NULL REFERENCES work_centers(id) ON DELETE RESTRICT,
                machine_id TEXT REFERENCES machines(id) ON DELETE RESTRICT,
                planned_qty TEXT NOT NULL,
                completed_qty TEXT NOT NULL,
                status TEXT NOT NULL,
                planned_start TEXT,
                planned_finish TEXT,
                actual_start TEXT,
                actual_finish TEXT,
                UNIQUE (production_order_id, sequence)
            );

            CREATE TABLE IF NOT EXISTS operation_events (
                id TEXT PRIMARY KEY,
                work_order_operation_id TEXT NOT NULL REFERENCES work_order_operations(id) ON DELETE RESTRICT,
                event_type TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                quantity TEXT,
                reason_code TEXT,
                notes TEXT
            );

            CREATE TABLE IF NOT EXISTS work_calendars (
                id TEXT PRIMARY KEY,
                site_id TEXT NOT NULL REFERENCES sites(id) ON DELETE RESTRICT,
                name TEXT NOT NULL,
                timezone TEXT NOT NULL,
                UNIQUE (site_id, name)
            );

            CREATE TABLE IF NOT EXISTS shifts (
                id TEXT PRIMARY KEY,
                work_calendar_id TEXT NOT NULL REFERENCES work_calendars(id) ON DELETE RESTRICT,
                name TEXT NOT NULL,
                weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
                start_local_time TEXT NOT NULL,
                end_local_time TEXT NOT NULL,
                effective_from TEXT NOT NULL,
                effective_to TEXT
            );

            CREATE TABLE IF NOT EXISTS calendar_exceptions (
                id TEXT PRIMARY KEY,
                work_calendar_id TEXT NOT NULL REFERENCES work_calendars(id) ON DELETE RESTRICT,
                start_at TEXT NOT NULL,
                end_at TEXT NOT NULL,
                exception_type TEXT NOT NULL,
                reason TEXT
            );

            CREATE TABLE IF NOT EXISTS downtime_events (
                id TEXT PRIMARY KEY,
                site_id TEXT NOT NULL REFERENCES sites(id) ON DELETE RESTRICT,
                machine_id TEXT REFERENCES machines(id) ON DELETE RESTRICT,
                work_center_id TEXT REFERENCES work_centers(id) ON DELETE RESTRICT,
                start_at TEXT NOT NULL,
                end_at TEXT,
                downtime_type TEXT NOT NULL,
                planned INTEGER NOT NULL CHECK (planned IN (0, 1)),
                reason_code TEXT,
                CHECK (machine_id IS NOT NULL OR work_center_id IS NOT NULL)
            );

            CREATE TABLE IF NOT EXISTS materials (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                material_code TEXT NOT NULL,
                material_code_key TEXT NOT NULL,
                name TEXT NOT NULL,
                base_uom TEXT NOT NULL,
                active INTEGER NOT NULL CHECK (active IN (0, 1)),
                UNIQUE (company_id, material_code_key)
            );

            CREATE TABLE IF NOT EXISTS bills_of_materials (
                id TEXT PRIMARY KEY,
                product_id TEXT NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
                version TEXT NOT NULL,
                status TEXT NOT NULL,
                effective_from TEXT NOT NULL,
                effective_to TEXT,
                UNIQUE (product_id, version)
            );

            CREATE TABLE IF NOT EXISTS bill_of_material_lines (
                id TEXT PRIMARY KEY,
                bom_id TEXT NOT NULL REFERENCES bills_of_materials(id) ON DELETE RESTRICT,
                line_number INTEGER NOT NULL CHECK (line_number > 0),
                material_id TEXT NOT NULL REFERENCES materials(id) ON DELETE RESTRICT,
                quantity_per TEXT NOT NULL,
                uom TEXT NOT NULL,
                scrap_factor TEXT NOT NULL,
                UNIQUE (bom_id, line_number)
            );

            CREATE TABLE IF NOT EXISTS material_requirements (
                id TEXT PRIMARY KEY,
                production_order_id TEXT NOT NULL REFERENCES production_orders(id) ON DELETE RESTRICT,
                material_id TEXT NOT NULL REFERENCES materials(id) ON DELETE RESTRICT,
                required_qty TEXT NOT NULL,
                allocated_qty TEXT NOT NULL,
                uom TEXT NOT NULL,
                required_at TEXT,
                work_order_operation_id TEXT REFERENCES work_order_operations(id) ON DELETE RESTRICT
            );

            CREATE TABLE IF NOT EXISTS inventory_locations (
                id TEXT PRIMARY KEY,
                site_id TEXT NOT NULL REFERENCES sites(id) ON DELETE RESTRICT,
                code TEXT NOT NULL,
                code_key TEXT NOT NULL,
                name TEXT NOT NULL,
                UNIQUE (site_id, code_key)
            );

            CREATE TABLE IF NOT EXISTS inventory_balances (
                id TEXT PRIMARY KEY,
                material_id TEXT NOT NULL REFERENCES materials(id) ON DELETE RESTRICT,
                inventory_location_id TEXT NOT NULL REFERENCES inventory_locations(id) ON DELETE RESTRICT,
                on_hand_qty TEXT NOT NULL,
                reserved_qty TEXT NOT NULL,
                uom TEXT NOT NULL,
                as_of_at TEXT NOT NULL,
                UNIQUE (material_id, inventory_location_id, as_of_at)
            );

            CREATE TABLE IF NOT EXISTS suppliers (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                supplier_code TEXT NOT NULL,
                supplier_code_key TEXT NOT NULL,
                name TEXT NOT NULL,
                active INTEGER NOT NULL CHECK (active IN (0, 1)),
                UNIQUE (company_id, supplier_code_key)
            );

            CREATE TABLE IF NOT EXISTS purchase_orders (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                site_id TEXT NOT NULL REFERENCES sites(id) ON DELETE RESTRICT,
                supplier_id TEXT NOT NULL REFERENCES suppliers(id) ON DELETE RESTRICT,
                po_number TEXT NOT NULL,
                po_number_key TEXT NOT NULL,
                order_date TEXT NOT NULL,
                status TEXT NOT NULL,
                currency TEXT NOT NULL,
                UNIQUE (company_id, site_id, po_number_key)
            );

            CREATE TABLE IF NOT EXISTS purchase_order_lines (
                id TEXT PRIMARY KEY,
                purchase_order_id TEXT NOT NULL REFERENCES purchase_orders(id) ON DELETE RESTRICT,
                line_number INTEGER NOT NULL CHECK (line_number > 0),
                material_id TEXT NOT NULL REFERENCES materials(id) ON DELETE RESTRICT,
                ordered_qty TEXT NOT NULL,
                uom TEXT NOT NULL,
                promised_date TEXT,
                UNIQUE (purchase_order_id, line_number)
            );

            CREATE TABLE IF NOT EXISTS goods_receipts (
                id TEXT PRIMARY KEY,
                purchase_order_id TEXT NOT NULL REFERENCES purchase_orders(id) ON DELETE RESTRICT,
                received_at TEXT NOT NULL,
                supplier_document_number TEXT
            );

            CREATE TABLE IF NOT EXISTS goods_receipt_lines (
                id TEXT PRIMARY KEY,
                goods_receipt_id TEXT NOT NULL REFERENCES goods_receipts(id) ON DELETE RESTRICT,
                purchase_order_line_id TEXT NOT NULL REFERENCES purchase_order_lines(id) ON DELETE RESTRICT,
                inventory_location_id TEXT NOT NULL REFERENCES inventory_locations(id) ON DELETE RESTRICT,
                received_qty TEXT NOT NULL,
                uom TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_production_orders_company_site
                ON production_orders(company_id, site_id);
            CREATE INDEX IF NOT EXISTS idx_work_order_operations_center
                ON work_order_operations(work_center_id, status);
            CREATE INDEX IF NOT EXISTS idx_material_requirements_material
                ON material_requirements(material_id, required_at);
            CREATE INDEX IF NOT EXISTS idx_purchase_orders_supplier
                ON purchase_orders(supplier_id, order_date);
            """
        )

    @staticmethod
    def _iso(value):
        return value.isoformat() if value is not None else None

    @staticmethod
    def _uuid_text(value):
        return str(value) if value is not None else None

    def _persist(self, table: str, values: dict[str, object]) -> bool:
        return self._insert_or_verify(table, values)

    def _persist_dataset_entities(self, dataset: FactoryDataset) -> int:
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

        inserted = 0
        for record in dataset.companies:
            inserted += self._persist("companies", {
                "id": str(record.id), "name": record.name,
                "base_currency": record.base_currency,
                "default_timezone": record.default_timezone,
            })
        for record in dataset.sites:
            inserted += self._persist("sites", {
                "id": str(record.id), "company_id": str(record.company_id),
                "code": record.code, "code_key": self._key(record.code),
                "name": record.name, "timezone": record.timezone,
            })
        for record in dataset.customers:
            inserted += self._persist("customers", {
                "id": str(record.id), "company_id": str(record.company_id),
                "external_code": record.external_code,
                "external_code_key": self._key(record.external_code),
                "name": record.name, "active": int(record.active),
            })
        for record in dataset.products:
            inserted += self._persist("products", {
                "id": str(record.id), "company_id": str(record.company_id),
                "sku": record.sku, "sku_key": self._key(record.sku),
                "name": record.name, "product_type": record.product_type,
                "base_uom": record.base_uom, "active": int(record.active),
            })
        for record in dataset.sales_orders:
            inserted += self._persist("sales_orders", {
                "id": str(record.id), "company_id": str(record.company_id),
                "site_id": str(record.site_id), "customer_id": str(record.customer_id),
                "order_number": record.order_number,
                "order_number_key": self._key(record.order_number),
                "order_date": record.order_date.isoformat(),
                "requested_delivery_date": record.requested_delivery_date.isoformat(),
                "status": record.status, "currency": record.currency,
            })
        for record in dataset.sales_order_lines:
            inserted += self._persist("sales_order_lines", {
                "id": str(record.id), "sales_order_id": str(record.sales_order_id),
                "line_number": record.line_number, "product_id": str(record.product_id),
                "ordered_qty": str(record.ordered_qty), "uom": record.uom,
                "unit_price": str(record.unit_price) if record.unit_price is not None else None,
            })

        for record in dataset.work_centers:
            inserted += self._persist("work_centers", {
                "id": str(record.id), "site_id": str(record.site_id),
                "code": record.code, "code_key": self._key(record.code),
                "name": record.name, "capacity_uom": record.capacity_uom,
                "active": int(record.active),
            })
        for record in dataset.machines:
            inserted += self._persist("machines", {
                "id": str(record.id), "site_id": str(record.site_id),
                "work_center_id": str(record.work_center_id),
                "code": record.code, "code_key": self._key(record.code),
                "name": record.name, "machine_type": record.machine_type,
                "active": int(record.active),
            })
        for record in dataset.routings:
            inserted += self._persist("routings", {
                "id": str(record.id), "product_id": str(record.product_id),
                "version": record.version, "status": record.status,
                "effective_from": record.effective_from.isoformat(),
                "effective_to": self._iso(record.effective_to),
            })
        for record in dataset.production_orders:
            inserted += self._persist("production_orders", {
                "id": str(record.id), "company_id": str(record.company_id),
                "site_id": str(record.site_id), "production_number": record.production_number,
                "product_id": str(record.product_id), "planned_qty": str(record.planned_qty),
                "completed_qty": str(record.completed_qty), "status": record.status,
                "planned_start": self._iso(record.planned_start),
                "planned_finish": self._iso(record.planned_finish),
            })
        for record in dataset.production_order_demands:
            inserted += self._persist("production_order_demands", {
                "id": str(record.id), "production_order_id": str(record.production_order_id),
                "sales_order_line_id": str(record.sales_order_line_id),
                "allocated_qty": str(record.allocated_qty), "uom": record.uom,
            })
        for record in dataset.routing_operations:
            inserted += self._persist("routing_operations", {
                "id": str(record.id), "routing_id": str(record.routing_id),
                "sequence": record.sequence, "operation_code": record.operation_code,
                "work_center_id": str(record.work_center_id),
                "setup_time_seconds": str(record.setup_time_seconds),
                "cycle_time_seconds": str(record.cycle_time_seconds),
                "output_uom": record.output_uom,
            })
        for record in dataset.work_order_operations:
            inserted += self._persist("work_order_operations", {
                "id": str(record.id), "production_order_id": str(record.production_order_id),
                "routing_operation_id": str(record.routing_operation_id),
                "sequence": record.sequence, "work_center_id": str(record.work_center_id),
                "machine_id": self._uuid_text(record.machine_id),
                "planned_qty": str(record.planned_qty), "completed_qty": str(record.completed_qty),
                "status": record.status, "planned_start": self._iso(record.planned_start),
                "planned_finish": self._iso(record.planned_finish),
                "actual_start": self._iso(record.actual_start),
                "actual_finish": self._iso(record.actual_finish),
            })
        for record in dataset.operation_events:
            inserted += self._persist("operation_events", {
                "id": str(record.id), "work_order_operation_id": str(record.work_order_operation_id),
                "event_type": record.event_type, "occurred_at": self._iso(record.occurred_at),
                "quantity": str(record.quantity) if record.quantity is not None else None,
                "reason_code": record.reason_code, "notes": record.notes,
            })
        for record in dataset.work_calendars:
            inserted += self._persist("work_calendars", {
                "id": str(record.id), "site_id": str(record.site_id),
                "name": record.name, "timezone": record.timezone,
            })
        for record in dataset.shifts:
            inserted += self._persist("shifts", {
                "id": str(record.id), "work_calendar_id": str(record.work_calendar_id),
                "name": record.name, "weekday": record.weekday,
                "start_local_time": record.start_local_time.isoformat(),
                "end_local_time": record.end_local_time.isoformat(),
                "effective_from": record.effective_from.isoformat(),
                "effective_to": self._iso(record.effective_to),
            })
        for record in dataset.calendar_exceptions:
            inserted += self._persist("calendar_exceptions", {
                "id": str(record.id), "work_calendar_id": str(record.work_calendar_id),
                "start_at": self._iso(record.start_at), "end_at": self._iso(record.end_at),
                "exception_type": record.exception_type, "reason": record.reason,
            })
        for record in dataset.downtime_events:
            inserted += self._persist("downtime_events", {
                "id": str(record.id), "site_id": str(record.site_id),
                "machine_id": self._uuid_text(record.machine_id),
                "work_center_id": self._uuid_text(record.work_center_id),
                "start_at": self._iso(record.start_at), "end_at": self._iso(record.end_at),
                "downtime_type": record.downtime_type, "planned": int(record.planned),
                "reason_code": record.reason_code,
            })
        for record in dataset.materials:
            inserted += self._persist("materials", {
                "id": str(record.id), "company_id": str(record.company_id),
                "material_code": record.material_code,
                "material_code_key": self._key(record.material_code),
                "name": record.name, "base_uom": record.base_uom,
                "active": int(record.active),
            })
        for record in dataset.bills_of_materials:
            inserted += self._persist("bills_of_materials", {
                "id": str(record.id), "product_id": str(record.product_id),
                "version": record.version, "status": record.status,
                "effective_from": record.effective_from.isoformat(),
                "effective_to": self._iso(record.effective_to),
            })
        for record in dataset.bill_of_material_lines:
            inserted += self._persist("bill_of_material_lines", {
                "id": str(record.id), "bom_id": str(record.bom_id),
                "line_number": record.line_number, "material_id": str(record.material_id),
                "quantity_per": str(record.quantity_per), "uom": record.uom,
                "scrap_factor": str(record.scrap_factor),
            })
        for record in dataset.material_requirements:
            inserted += self._persist("material_requirements", {
                "id": str(record.id), "production_order_id": str(record.production_order_id),
                "material_id": str(record.material_id), "required_qty": str(record.required_qty),
                "allocated_qty": str(record.allocated_qty), "uom": record.uom,
                "required_at": self._iso(record.required_at),
                "work_order_operation_id": self._uuid_text(record.work_order_operation_id),
            })
        for record in dataset.inventory_locations:
            inserted += self._persist("inventory_locations", {
                "id": str(record.id), "site_id": str(record.site_id),
                "code": record.code, "code_key": self._key(record.code), "name": record.name,
            })
        for record in dataset.inventory_balances:
            inserted += self._persist("inventory_balances", {
                "id": str(record.id), "material_id": str(record.material_id),
                "inventory_location_id": str(record.inventory_location_id),
                "on_hand_qty": str(record.on_hand_qty), "reserved_qty": str(record.reserved_qty),
                "uom": record.uom, "as_of_at": self._iso(record.as_of_at),
            })
        for record in dataset.suppliers:
            inserted += self._persist("suppliers", {
                "id": str(record.id), "company_id": str(record.company_id),
                "supplier_code": record.supplier_code,
                "supplier_code_key": self._key(record.supplier_code),
                "name": record.name, "active": int(record.active),
            })
        for record in dataset.purchase_orders:
            inserted += self._persist("purchase_orders", {
                "id": str(record.id), "company_id": str(record.company_id),
                "site_id": str(record.site_id), "supplier_id": str(record.supplier_id),
                "po_number": record.po_number, "po_number_key": self._key(record.po_number),
                "order_date": record.order_date.isoformat(), "status": record.status,
                "currency": record.currency,
            })
        for record in dataset.purchase_order_lines:
            inserted += self._persist("purchase_order_lines", {
                "id": str(record.id), "purchase_order_id": str(record.purchase_order_id),
                "line_number": record.line_number, "material_id": str(record.material_id),
                "ordered_qty": str(record.ordered_qty), "uom": record.uom,
                "promised_date": self._iso(record.promised_date),
            })
        for record in dataset.goods_receipts:
            inserted += self._persist("goods_receipts", {
                "id": str(record.id), "purchase_order_id": str(record.purchase_order_id),
                "received_at": self._iso(record.received_at),
                "supplier_document_number": record.supplier_document_number,
            })
        for record in dataset.goods_receipt_lines:
            inserted += self._persist("goods_receipt_lines", {
                "id": str(record.id), "goods_receipt_id": str(record.goods_receipt_id),
                "purchase_order_line_id": str(record.purchase_order_line_id),
                "inventory_location_id": str(record.inventory_location_id),
                "received_qty": str(record.received_qty), "uom": record.uom,
            })
        return inserted

    def save_factory_workbook(
        self,
        source_path: str | Path,
        *,
        imported_at: datetime | None = None,
    ) -> FactoryDatasetSaveResult:
        """Hash, validate, convert and transactionally persist one factory workbook."""
        path = Path(source_path)
        digest = hashlib.sha256()
        try:
            with path.open("rb") as source_file:
                for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
                    digest.update(chunk)
        except OSError as exc:
            raise OperationalStoreError(
                f"Unable to read factory workbook '{path}': {exc}"
            ) from exc

        from factory_dataset_adapter import load_factory_dataset

        dataset = load_factory_dataset(str(path))
        return self.save_factory_dataset(
            dataset,
            source_checksum=f"sha256:{digest.hexdigest()}",
            imported_at=imported_at,
        )

    def save_factory_dataset(
        self,
        dataset: FactoryDataset,
        *,
        source_checksum: str,
        imported_at: datetime | None = None,
    ) -> FactoryDatasetSaveResult:
        """Persist a complete typed factory dataset in one transaction."""
        self._ensure_open()
        if not isinstance(dataset, FactoryDataset):
            raise TypeError("dataset must be a FactoryDataset instance.")
        if not isinstance(source_checksum, str) or not source_checksum.strip():
            raise ValueError("source_checksum must be a non-empty string.")
        if not dataset.companies:
            raise OperationalStoreIntegrityError("A factory dataset needs one company.")
        if len(dataset.companies) != 1:
            raise OperationalStoreIntegrityError(
                "A factory workbook import must target exactly one company."
            )
        if dataset.reference_date is None:
            raise OperationalStoreIntegrityError("A factory dataset needs a reference date.")

        company = dataset.companies[0]
        timestamp = imported_at or datetime.now(timezone.utc)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("imported_at must include timezone information.")

        batch_id = uuid5(company.id, f"innertech-factory-import:{source_checksum}")
        batch = ImportBatch(
            id=batch_id,
            company_id=company.id,
            source_file_name=dataset.source_file_name,
            checksum=source_checksum,
            status="validated",
            imported_at=timestamp,
        )

        try:
            with self._connection:
                self._connection.execute("BEGIN IMMEDIATE")
                existing_manifest = self._connection.execute(
                    """
                    SELECT import_batch_id, entity_count, source_row_count
                    FROM factory_import_manifests
                    WHERE company_id = ? AND source_checksum = ?
                    """,
                    (str(company.id), source_checksum),
                ).fetchone()
                if existing_manifest is not None:
                    return FactoryDatasetSaveResult(
                        import_batch_id=UUID(existing_manifest["import_batch_id"]),
                        status="already_imported",
                        inserted_entities=0,
                        inserted_source_records=0,
                        total_entities=existing_manifest["entity_count"],
                        total_source_records=existing_manifest["source_row_count"],
                    )

                inserted_company_count = 0
                for record in dataset.companies:
                    inserted_company_count += self._persist("companies", {
                        "id": str(record.id), "name": record.name,
                        "base_currency": record.base_currency,
                        "default_timezone": record.default_timezone,
                    })

                self._persist("import_batches", {
                    "id": str(batch.id), "company_id": str(batch.company_id),
                    "source_file_name": batch.source_file_name,
                    "checksum": batch.checksum, "status": batch.status,
                    "imported_at": batch.imported_at.isoformat(),
                    "source_system_id": None, "mapping_profile_id": None,
                })

                inserted_entities = (
                    inserted_company_count + self._persist_dataset_entities(dataset)
                )
                inserted_source_records = 0
                for source_row in dataset.source_rows:
                    source_record_id = uuid5(
                        batch.id,
                        f"source:{source_row.worksheet}:{source_row.row_number}",
                    )
                    source_record = SourceRecord(
                        id=source_record_id,
                        import_batch_id=batch.id,
                        row_number=source_row.row_number,
                        raw_payload=source_row.raw_payload,
                        sheet_name=source_row.worksheet,
                        source_record_key=source_row.source_record_key,
                    )
                    inserted_source_records += self._persist("source_records", {
                        "id": str(source_record.id),
                        "import_batch_id": str(source_record.import_batch_id),
                        "row_number": source_record.row_number,
                        "raw_payload": source_record.raw_payload,
                        "sheet_name": source_record.sheet_name,
                        "source_record_key": source_record.source_record_key,
                    })
                    if source_row.entity_type is not None and source_row.entity_id is not None:
                        self._connection.execute(
                            """
                            INSERT INTO source_record_entity_links (
                                source_record_id, entity_type, entity_id
                            ) VALUES (?, ?, ?)
                            """,
                            (
                                str(source_record_id),
                                source_row.entity_type,
                                str(source_row.entity_id),
                            ),
                        )

                self._connection.execute(
                    """
                    INSERT INTO factory_import_manifests (
                        import_batch_id, company_id, source_checksum,
                        source_file_name, entity_count, source_row_count
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(batch.id), str(company.id), source_checksum,
                        dataset.source_file_name, dataset.entity_count,
                        len(dataset.source_rows),
                    ),
                )

                return FactoryDatasetSaveResult(
                    import_batch_id=batch.id,
                    status="saved",
                    inserted_entities=inserted_entities,
                    inserted_source_records=inserted_source_records,
                    total_entities=dataset.entity_count,
                    total_source_records=len(dataset.source_rows),
                )
        except (
            OperationalStoreConflictError,
            OperationalStoreIntegrityError,
            OperationalStoreError,
        ):
            raise
        except sqlite3.IntegrityError as exc:
            raise OperationalStoreConflictError(
                f"Factory dataset conflicts with persisted operational data: {exc}"
            ) from exc
        except sqlite3.Error as exc:
            raise OperationalStoreError(
                f"Unable to persist factory dataset: {exc}"
            ) from exc

    def count_factory_records(self, company_id: UUID) -> dict[str, int]:
        """Return company-scoped entity and lineage counts for verification."""
        self._ensure_open()
        queries = {
            "companies": ("companies t", "t.id = ?"),
            "sites": ("sites t", "t.company_id = ?"),
            "customers": ("customers t", "t.company_id = ?"),
            "products": ("products t", "t.company_id = ?"),
            "sales_orders": ("sales_orders t", "t.company_id = ?"),
            "sales_order_lines": (
                "sales_order_lines t JOIN sales_orders p ON p.id = t.sales_order_id",
                "p.company_id = ?",
            ),
            "production_orders": ("production_orders t", "t.company_id = ?"),
            "production_order_demands": (
                "production_order_demands t JOIN production_orders p ON p.id = t.production_order_id",
                "p.company_id = ?",
            ),
            "work_centers": ("work_centers t JOIN sites p ON p.id = t.site_id", "p.company_id = ?"),
            "machines": ("machines t JOIN sites p ON p.id = t.site_id", "p.company_id = ?"),
            "routings": ("routings t JOIN products p ON p.id = t.product_id", "p.company_id = ?"),
            "routing_operations": (
                "routing_operations t JOIN routings r ON r.id = t.routing_id JOIN products p ON p.id = r.product_id",
                "p.company_id = ?",
            ),
            "work_order_operations": (
                "work_order_operations t JOIN production_orders p ON p.id = t.production_order_id",
                "p.company_id = ?",
            ),
            "operation_events": (
                "operation_events t JOIN work_order_operations w ON w.id = t.work_order_operation_id JOIN production_orders p ON p.id = w.production_order_id",
                "p.company_id = ?",
            ),
            "work_calendars": ("work_calendars t JOIN sites p ON p.id = t.site_id", "p.company_id = ?"),
            "shifts": (
                "shifts t JOIN work_calendars w ON w.id = t.work_calendar_id JOIN sites p ON p.id = w.site_id",
                "p.company_id = ?",
            ),
            "calendar_exceptions": (
                "calendar_exceptions t JOIN work_calendars w ON w.id = t.work_calendar_id JOIN sites p ON p.id = w.site_id",
                "p.company_id = ?",
            ),
            "downtime_events": ("downtime_events t JOIN sites p ON p.id = t.site_id", "p.company_id = ?"),
            "materials": ("materials t", "t.company_id = ?"),
            "bills_of_materials": (
                "bills_of_materials t JOIN products p ON p.id = t.product_id",
                "p.company_id = ?",
            ),
            "bill_of_material_lines": (
                "bill_of_material_lines t JOIN bills_of_materials b ON b.id = t.bom_id JOIN products p ON p.id = b.product_id",
                "p.company_id = ?",
            ),
            "material_requirements": (
                "material_requirements t JOIN production_orders p ON p.id = t.production_order_id",
                "p.company_id = ?",
            ),
            "inventory_locations": ("inventory_locations t JOIN sites p ON p.id = t.site_id", "p.company_id = ?"),
            "inventory_balances": (
                "inventory_balances t JOIN materials p ON p.id = t.material_id",
                "p.company_id = ?",
            ),
            "suppliers": ("suppliers t", "t.company_id = ?"),
            "purchase_orders": ("purchase_orders t", "t.company_id = ?"),
            "purchase_order_lines": (
                "purchase_order_lines t JOIN purchase_orders p ON p.id = t.purchase_order_id",
                "p.company_id = ?",
            ),
            "goods_receipts": (
                "goods_receipts t JOIN purchase_orders p ON p.id = t.purchase_order_id",
                "p.company_id = ?",
            ),
            "goods_receipt_lines": (
                "goods_receipt_lines t JOIN goods_receipts g ON g.id = t.goods_receipt_id JOIN purchase_orders p ON p.id = g.purchase_order_id",
                "p.company_id = ?",
            ),
        }
        result: dict[str, int] = {}
        for label, (from_clause, where_clause) in queries.items():
            result[label] = self._connection.execute(
                f"SELECT COUNT(*) FROM {from_clause} WHERE {where_clause}",
                (str(company_id),),
            ).fetchone()[0]
        result["source_records"] = self._connection.execute(
            """
            SELECT COUNT(*) FROM source_records s
            JOIN import_batches b ON b.id = s.import_batch_id
            WHERE b.company_id = ? AND b.id IN (
                SELECT import_batch_id FROM factory_import_manifests
            )
            """,
            (str(company_id),),
        ).fetchone()[0]
        result["source_record_entity_links"] = self._connection.execute(
            """
            SELECT COUNT(*) FROM source_record_entity_links l
            JOIN source_records s ON s.id = l.source_record_id
            JOIN import_batches b ON b.id = s.import_batch_id
            WHERE b.company_id = ? AND b.id IN (
                SELECT import_batch_id FROM factory_import_manifests
            )
            """,
            (str(company_id),),
        ).fetchone()[0]
        return result

    def list_production_orders_for_company(
        self, company_id: UUID
    ) -> tuple[ProductionOrder, ...]:
        """Read production orders through a company-scoped query."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT id, company_id, site_id, production_number, product_id,
                   planned_qty, completed_qty, status, planned_start, planned_finish
            FROM production_orders WHERE company_id = ?
            ORDER BY production_number
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            ProductionOrder(
                id=UUID(row["id"]), company_id=UUID(row["company_id"]),
                site_id=UUID(row["site_id"]), production_number=row["production_number"],
                product_id=UUID(row["product_id"]), planned_qty=Decimal(row["planned_qty"]),
                completed_qty=Decimal(row["completed_qty"]), status=row["status"],
                planned_start=datetime.fromisoformat(row["planned_start"]) if row["planned_start"] else None,
                planned_finish=datetime.fromisoformat(row["planned_finish"]) if row["planned_finish"] else None,
            )
            for row in rows
        )

    def list_work_centers_for_company(
        self, company_id: UUID
    ) -> tuple[WorkCenter, ...]:
        """Read a company's work centers, excluding other companies' sites."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT w.id, w.site_id, w.code, w.name, w.capacity_uom, w.active
            FROM work_centers w JOIN sites s ON s.id = w.site_id
            WHERE s.company_id = ? ORDER BY s.code_key, w.code_key
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            WorkCenter(
                id=UUID(row["id"]), site_id=UUID(row["site_id"]),
                code=row["code"], name=row["name"], capacity_uom=row["capacity_uom"],
                active=bool(row["active"]),
            )
            for row in rows
        )

    def list_machines_for_company(
        self, company_id: UUID
    ) -> tuple[Machine, ...]:
        """Read a company's machines and their work-center assignments."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT m.id, m.site_id, m.work_center_id, m.code, m.name,
                   m.machine_type, m.active
            FROM machines m JOIN sites s ON s.id = m.site_id
            WHERE s.company_id = ? ORDER BY s.code_key, m.code_key
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            Machine(
                id=UUID(row["id"]), site_id=UUID(row["site_id"]),
                work_center_id=UUID(row["work_center_id"]), code=row["code"],
                name=row["name"], machine_type=row["machine_type"],
                active=bool(row["active"]),
            )
            for row in rows
        )

    def list_routings_for_company(
        self, company_id: UUID
    ) -> tuple[Routing, ...]:
        """Read product routings within one company boundary."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT r.id, r.product_id, r.version, r.status,
                   r.effective_from, r.effective_to
            FROM routings r JOIN products p ON p.id = r.product_id
            WHERE p.company_id = ? ORDER BY p.sku_key, r.version
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            Routing(
                id=UUID(row["id"]), product_id=UUID(row["product_id"]),
                version=row["version"], status=row["status"],
                effective_from=date.fromisoformat(row["effective_from"]),
                effective_to=date.fromisoformat(row["effective_to"]) if row["effective_to"] else None,
            )
            for row in rows
        )

    def list_routing_operations_for_company(
        self, company_id: UUID
    ) -> tuple[RoutingOperation, ...]:
        """Read routing steps constrained by the owning product company."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT o.id, o.routing_id, o.sequence, o.operation_code,
                   o.work_center_id, o.setup_time_seconds, o.cycle_time_seconds,
                   o.output_uom
            FROM routing_operations o
            JOIN routings r ON r.id = o.routing_id
            JOIN products p ON p.id = r.product_id
            WHERE p.company_id = ?
            ORDER BY r.id, o.sequence
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            RoutingOperation(
                id=UUID(row["id"]), routing_id=UUID(row["routing_id"]),
                sequence=row["sequence"], operation_code=row["operation_code"],
                work_center_id=UUID(row["work_center_id"]),
                setup_time_seconds=Decimal(row["setup_time_seconds"]),
                cycle_time_seconds=Decimal(row["cycle_time_seconds"]),
                output_uom=row["output_uom"],
            )
            for row in rows
        )

    def list_work_order_operations_for_company(
        self, company_id: UUID
    ) -> tuple[WorkOrderOperation, ...]:
        """Read shop-floor operations through their production-order ownership."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT w.id, w.production_order_id, w.routing_operation_id,
                   w.sequence, w.work_center_id, w.machine_id, w.planned_qty,
                   w.completed_qty, w.status, w.planned_start, w.planned_finish,
                   w.actual_start, w.actual_finish
            FROM work_order_operations w
            JOIN production_orders p ON p.id = w.production_order_id
            WHERE p.company_id = ?
            ORDER BY p.production_number, w.sequence
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            WorkOrderOperation(
                id=UUID(row["id"]), production_order_id=UUID(row["production_order_id"]),
                routing_operation_id=UUID(row["routing_operation_id"]),
                sequence=row["sequence"], work_center_id=UUID(row["work_center_id"]),
                machine_id=UUID(row["machine_id"]) if row["machine_id"] else None,
                planned_qty=Decimal(row["planned_qty"]),
                completed_qty=Decimal(row["completed_qty"]), status=row["status"],
                planned_start=datetime.fromisoformat(row["planned_start"]) if row["planned_start"] else None,
                planned_finish=datetime.fromisoformat(row["planned_finish"]) if row["planned_finish"] else None,
                actual_start=datetime.fromisoformat(row["actual_start"]) if row["actual_start"] else None,
                actual_finish=datetime.fromisoformat(row["actual_finish"]) if row["actual_finish"] else None,
            )
            for row in rows
        )

    def list_work_calendars_for_company(
        self, company_id: UUID
    ) -> tuple[WorkCalendar, ...]:
        """Read work calendars through their owning company's sites."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT c.id, c.site_id, c.name, c.timezone
            FROM work_calendars c
            JOIN sites s ON s.id = c.site_id
            WHERE s.company_id = ?
            ORDER BY s.code_key, c.name
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            WorkCalendar(
                id=UUID(row["id"]), site_id=UUID(row["site_id"]),
                name=row["name"], timezone=row["timezone"],
            )
            for row in rows
        )

    def list_shifts_for_company(
        self, company_id: UUID
    ) -> tuple[Shift, ...]:
        """Read recurring shifts through their owning company's calendars."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT sh.id, sh.work_calendar_id, sh.name, sh.weekday,
                   sh.start_local_time, sh.end_local_time,
                   sh.effective_from, sh.effective_to
            FROM shifts sh
            JOIN work_calendars c ON c.id = sh.work_calendar_id
            JOIN sites s ON s.id = c.site_id
            WHERE s.company_id = ?
            ORDER BY sh.weekday, sh.start_local_time, sh.id
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            Shift(
                id=UUID(row["id"]),
                work_calendar_id=UUID(row["work_calendar_id"]),
                name=row["name"], weekday=row["weekday"],
                start_local_time=time.fromisoformat(row["start_local_time"]),
                end_local_time=time.fromisoformat(row["end_local_time"]),
                effective_from=date.fromisoformat(row["effective_from"]),
                effective_to=date.fromisoformat(row["effective_to"])
                if row["effective_to"] else None,
            )
            for row in rows
        )

    def list_calendar_exceptions_for_company(
        self, company_id: UUID
    ) -> tuple[CalendarException, ...]:
        """Read calendar exceptions through their owning company's calendars."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT e.id, e.work_calendar_id, e.start_at, e.end_at,
                   e.exception_type, e.reason
            FROM calendar_exceptions e
            JOIN work_calendars c ON c.id = e.work_calendar_id
            JOIN sites s ON s.id = c.site_id
            WHERE s.company_id = ?
            ORDER BY e.start_at, e.id
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            CalendarException(
                id=UUID(row["id"]),
                work_calendar_id=UUID(row["work_calendar_id"]),
                start_at=datetime.fromisoformat(row["start_at"]),
                end_at=datetime.fromisoformat(row["end_at"]),
                exception_type=row["exception_type"], reason=row["reason"],
            )
            for row in rows
        )

    def list_downtime_events_for_company(
        self, company_id: UUID
    ) -> tuple[DowntimeEvent, ...]:
        """Read downtime by site and preserve optional machine/work-center scope."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT d.id, d.site_id, d.machine_id, d.work_center_id,
                   d.start_at, d.end_at, d.downtime_type, d.planned, d.reason_code
            FROM downtime_events d JOIN sites s ON s.id = d.site_id
            WHERE s.company_id = ? ORDER BY d.start_at, d.id
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            DowntimeEvent(
                id=UUID(row["id"]), site_id=UUID(row["site_id"]),
                machine_id=UUID(row["machine_id"]) if row["machine_id"] else None,
                work_center_id=UUID(row["work_center_id"]) if row["work_center_id"] else None,
                start_at=datetime.fromisoformat(row["start_at"]),
                end_at=datetime.fromisoformat(row["end_at"]) if row["end_at"] else None,
                downtime_type=row["downtime_type"], planned=bool(row["planned"]),
                reason_code=row["reason_code"],
            )
            for row in rows
        )

    def list_materials_for_company(
        self, company_id: UUID
    ) -> tuple[Material, ...]:
        """Read material masters within one company boundary."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT id, company_id, material_code, name, base_uom, active
            FROM materials WHERE company_id = ? ORDER BY material_code_key
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            Material(
                id=UUID(row["id"]), company_id=UUID(row["company_id"]),
                material_code=row["material_code"], name=row["name"],
                base_uom=row["base_uom"], active=bool(row["active"]),
            )
            for row in rows
        )

    def list_material_requirements_for_company(
        self, company_id: UUID
    ) -> tuple[MaterialRequirement, ...]:
        """Read production material demand without crossing company boundaries."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT r.id, r.production_order_id, r.material_id, r.required_qty,
                   r.allocated_qty, r.uom, r.required_at, r.work_order_operation_id
            FROM material_requirements r
            JOIN production_orders p ON p.id = r.production_order_id
            WHERE p.company_id = ? ORDER BY r.required_at, r.id
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            MaterialRequirement(
                id=UUID(row["id"]), production_order_id=UUID(row["production_order_id"]),
                material_id=UUID(row["material_id"]),
                required_qty=Decimal(row["required_qty"]),
                allocated_qty=Decimal(row["allocated_qty"]), uom=row["uom"],
                required_at=datetime.fromisoformat(row["required_at"]) if row["required_at"] else None,
                work_order_operation_id=UUID(row["work_order_operation_id"]) if row["work_order_operation_id"] else None,
            )
            for row in rows
        )

    def list_inventory_balances_for_company(
        self, company_id: UUID
    ) -> tuple[InventoryBalance, ...]:
        """Read stock snapshots scoped to materials owned by one company."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT b.id, b.material_id, b.inventory_location_id, b.on_hand_qty,
                   b.reserved_qty, b.uom, b.as_of_at
            FROM inventory_balances b
            JOIN materials m ON m.id = b.material_id
            WHERE m.company_id = ? ORDER BY b.as_of_at, b.id
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            InventoryBalance(
                id=UUID(row["id"]), material_id=UUID(row["material_id"]),
                inventory_location_id=UUID(row["inventory_location_id"]),
                on_hand_qty=Decimal(row["on_hand_qty"]),
                reserved_qty=Decimal(row["reserved_qty"]), uom=row["uom"],
                as_of_at=datetime.fromisoformat(row["as_of_at"]),
            )
            for row in rows
        )

    def list_suppliers_for_company(
        self, company_id: UUID
    ) -> tuple[Supplier, ...]:
        """Read supplier masters within one company boundary."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT id, company_id, supplier_code, name, active
            FROM suppliers WHERE company_id = ? ORDER BY supplier_code_key
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            Supplier(
                id=UUID(row["id"]), company_id=UUID(row["company_id"]),
                supplier_code=row["supplier_code"], name=row["name"],
                active=bool(row["active"]),
            )
            for row in rows
        )

    def list_purchase_orders_for_company(
        self, company_id: UUID
    ) -> tuple[PurchaseOrder, ...]:
        """Read supplier purchase orders within one company boundary."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT id, company_id, site_id, supplier_id, po_number,
                   order_date, status, currency
            FROM purchase_orders WHERE company_id = ? ORDER BY order_date, po_number_key
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            PurchaseOrder(
                id=UUID(row["id"]), company_id=UUID(row["company_id"]),
                site_id=UUID(row["site_id"]), supplier_id=UUID(row["supplier_id"]),
                po_number=row["po_number"], order_date=date.fromisoformat(row["order_date"]),
                status=row["status"], currency=row["currency"],
            )
            for row in rows
        )

    def list_purchase_order_lines_for_company(
        self, company_id: UUID
    ) -> tuple[PurchaseOrderLine, ...]:
        """Read purchase-order lines through their company-owned header."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT l.id, l.purchase_order_id, l.line_number, l.material_id,
                   l.ordered_qty, l.uom, l.promised_date
            FROM purchase_order_lines l
            JOIN purchase_orders p ON p.id = l.purchase_order_id
            WHERE p.company_id = ? ORDER BY p.po_number_key, l.line_number
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            PurchaseOrderLine(
                id=UUID(row["id"]), purchase_order_id=UUID(row["purchase_order_id"]),
                line_number=row["line_number"], material_id=UUID(row["material_id"]),
                ordered_qty=Decimal(row["ordered_qty"]), uom=row["uom"],
                promised_date=date.fromisoformat(row["promised_date"]) if row["promised_date"] else None,
            )
            for row in rows
        )

    def list_production_order_demands_for_company(
        self, company_id: UUID
    ) -> tuple[ProductionOrderDemand, ...]:
        """Read production allocations through company-owned production orders."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT d.id, d.production_order_id, d.sales_order_line_id,
                   d.allocated_qty, d.uom
            FROM production_order_demands d
            JOIN production_orders p ON p.id = d.production_order_id
            WHERE p.company_id = ?
            ORDER BY p.production_number, d.id
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            ProductionOrderDemand(
                id=UUID(row["id"]),
                production_order_id=UUID(row["production_order_id"]),
                sales_order_line_id=UUID(row["sales_order_line_id"]),
                allocated_qty=Decimal(row["allocated_qty"]),
                uom=row["uom"],
            )
            for row in rows
        )

    def list_goods_receipts_for_company(
        self, company_id: UUID
    ) -> tuple[GoodsReceipt, ...]:
        """Read supplier receipts through company-owned purchase orders."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT g.id, g.purchase_order_id, g.received_at,
                   g.supplier_document_number
            FROM goods_receipts g
            JOIN purchase_orders p ON p.id = g.purchase_order_id
            WHERE p.company_id = ?
            ORDER BY g.received_at, g.id
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            GoodsReceipt(
                id=UUID(row["id"]),
                purchase_order_id=UUID(row["purchase_order_id"]),
                received_at=datetime.fromisoformat(row["received_at"]),
                supplier_document_number=row["supplier_document_number"],
            )
            for row in rows
        )

    def list_goods_receipt_lines_for_company(
        self, company_id: UUID
    ) -> tuple[GoodsReceiptLine, ...]:
        """Read receipt quantities through both receipt and PO ownership."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT l.id, l.goods_receipt_id, l.purchase_order_line_id,
                   l.inventory_location_id, l.received_qty, l.uom
            FROM goods_receipt_lines l
            JOIN goods_receipts g ON g.id = l.goods_receipt_id
            JOIN purchase_orders p ON p.id = g.purchase_order_id
            WHERE p.company_id = ?
            ORDER BY g.received_at, l.id
            """,
            (str(company_id),),
        ).fetchall()
        return tuple(
            GoodsReceiptLine(
                id=UUID(row["id"]),
                goods_receipt_id=UUID(row["goods_receipt_id"]),
                purchase_order_line_id=UUID(row["purchase_order_line_id"]),
                inventory_location_id=UUID(row["inventory_location_id"]),
                received_qty=Decimal(row["received_qty"]),
                uom=row["uom"],
            )
            for row in rows
        )

    def list_factory_source_links(
        self,
        import_batch_id: UUID,
        *,
        company_id: UUID,
    ) -> tuple[FactorySourceLink, ...]:
        """List row-to-entity lineage links for a company's workbook import."""
        self._ensure_open()
        rows = self._connection.execute(
            """
            SELECT links.source_record_id, links.entity_type, links.entity_id
            FROM source_record_entity_links AS links
            JOIN source_records AS source ON source.id = links.source_record_id
            JOIN import_batches AS batch ON batch.id = source.import_batch_id
            WHERE batch.id = ? AND batch.company_id = ?
            ORDER BY source.sheet_name, source.row_number
            """,
            (str(import_batch_id), str(company_id)),
        ).fetchall()
        return tuple(
            FactorySourceLink(
                source_record_id=UUID(row["source_record_id"]),
                entity_type=row["entity_type"],
                entity_id=UUID(row["entity_id"]),
            )
            for row in rows
        )


__all__ = [
    "FactoryDatasetSaveResult",
    "FactoryDatasetStore",
    "FactorySourceLink",
]