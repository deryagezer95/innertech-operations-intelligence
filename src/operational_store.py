from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from domain_models import (
    Company,
    Customer,
    ImportBatch,
    Product,
    SalesOrder,
    SalesOrderLine,
    Site,
    SourceRecord,
)
from sales_order_importer import SalesOrderImportResult

if TYPE_CHECKING:
    from master_resolution import MasterResolutionPlan, MasterResolutionPreview


SCHEMA_VERSION = 2


class OperationalStoreError(RuntimeError):
    """Raised when operational records cannot be stored or read safely."""


class OperationalStoreConflictError(OperationalStoreError):
    """Raised when stored business data conflicts with an incoming import."""


@dataclass(frozen=True)
class ImportMasterResolution:
    import_batch_id: UUID
    entity_type: str
    incoming_entity_id: UUID
    incoming_code: str
    resolution_action: str
    resolved_entity_id: UUID


@dataclass(frozen=True)
class ImportSaveResult:
    import_batch_id: UUID
    status: str
    inserted_customers: int = 0
    inserted_products: int = 0
    inserted_sales_orders: int = 0
    inserted_sales_order_lines: int = 0
    inserted_source_records: int = 0

    @property
    def already_imported(self) -> bool:
        return self.status == "already_imported"


class OperationalStore:
    """SQLite persistence for the first canonical order-import slice.

    Company and site records must exist before an import can be saved. Every
    import requires an explicit master-resolution plan. Approved links are
    applied to order/customer and line/product relationships; alternate codes
    are retained as company-scoped aliases. Import rows, alias changes and
    resolution audit records commit atomically. Existing canonical masters are
    never silently overwritten, and changed stored order/line values raise a
    conflict.

    The operational schema uses its own version table instead of SQLite's
    PRAGMA user_version, so this database can also contain mapping-profile
    tables managed by MappingProfileStore.
    """

    def __init__(
        self,
        database_path: str | Path,
        *,
        timeout_seconds: float = 5.0,
    ) -> None:
        raw_path = str(database_path).strip()
        if not raw_path:
            raise ValueError("database_path must not be blank.")

        if raw_path == ":memory:":
            self.database_path = raw_path
        else:
            path = Path(raw_path).expanduser().resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            self.database_path = str(path)

        self._connection = sqlite3.connect(
            self.database_path,
            timeout=timeout_seconds,
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._closed = False
        try:
            self._initialize_schema()
        except Exception:
            self._connection.close()
            self._closed = True
            raise

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("OperationalStore is closed.")

    def _initialize_schema(self) -> None:
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS operational_schema_info (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                version INTEGER NOT NULL CHECK (version > 0)
            )
            """
        )
        version_row = self._connection.execute(
            "SELECT version FROM operational_schema_info WHERE id = 1"
        ).fetchone()
        if version_row is not None and version_row["version"] > SCHEMA_VERSION:
            raise OperationalStoreError(
                "Operational database schema is newer than the supported version."
            )

        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS companies (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL CHECK (length(trim(name)) > 0),
                base_currency TEXT NOT NULL CHECK (length(base_currency) = 3),
                default_timezone TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sites (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                code TEXT NOT NULL,
                code_key TEXT NOT NULL,
                name TEXT NOT NULL,
                timezone TEXT NOT NULL,
                UNIQUE (company_id, code_key)
            );

            CREATE TABLE IF NOT EXISTS customers (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                external_code TEXT NOT NULL,
                external_code_key TEXT NOT NULL,
                name TEXT NOT NULL,
                active INTEGER NOT NULL CHECK (active IN (0, 1)),
                UNIQUE (company_id, external_code_key)
            );

            CREATE TABLE IF NOT EXISTS products (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                sku TEXT NOT NULL,
                sku_key TEXT NOT NULL,
                name TEXT NOT NULL,
                product_type TEXT NOT NULL,
                base_uom TEXT NOT NULL,
                active INTEGER NOT NULL CHECK (active IN (0, 1)),
                UNIQUE (company_id, sku_key)
            );

            CREATE TABLE IF NOT EXISTS sales_orders (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                site_id TEXT NOT NULL REFERENCES sites(id) ON DELETE RESTRICT,
                customer_id TEXT NOT NULL REFERENCES customers(id) ON DELETE RESTRICT,
                order_number TEXT NOT NULL,
                order_number_key TEXT NOT NULL,
                order_date TEXT NOT NULL,
                requested_delivery_date TEXT NOT NULL,
                status TEXT NOT NULL,
                currency TEXT NOT NULL,
                UNIQUE (company_id, site_id, order_number_key)
            );

            CREATE TABLE IF NOT EXISTS sales_order_lines (
                id TEXT PRIMARY KEY,
                sales_order_id TEXT NOT NULL REFERENCES sales_orders(id) ON DELETE RESTRICT,
                line_number INTEGER NOT NULL CHECK (line_number > 0),
                product_id TEXT NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
                ordered_qty TEXT NOT NULL,
                uom TEXT NOT NULL,
                unit_price TEXT,
                UNIQUE (sales_order_id, line_number)
            );

            CREATE TABLE IF NOT EXISTS import_batches (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                source_file_name TEXT NOT NULL,
                checksum TEXT NOT NULL,
                status TEXT NOT NULL,
                imported_at TEXT NOT NULL,
                source_system_id TEXT,
                mapping_profile_id TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_import_batches_company_checksum
                ON import_batches (company_id, checksum);

            CREATE TABLE IF NOT EXISTS source_records (
                id TEXT PRIMARY KEY,
                import_batch_id TEXT NOT NULL
                    REFERENCES import_batches(id) ON DELETE RESTRICT,
                row_number INTEGER NOT NULL CHECK (row_number > 0),
                raw_payload TEXT NOT NULL,
                sheet_name TEXT,
                source_record_key TEXT,
                UNIQUE (import_batch_id, sheet_name, row_number)
            );

            CREATE INDEX IF NOT EXISTS idx_source_records_batch
                ON source_records (import_batch_id, row_number);

            CREATE TABLE IF NOT EXISTS customer_external_code_aliases (
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                customer_id TEXT NOT NULL REFERENCES customers(id) ON DELETE RESTRICT,
                external_code TEXT NOT NULL,
                external_code_key TEXT NOT NULL,
                source_system_id TEXT,
                import_batch_id TEXT NOT NULL REFERENCES import_batches(id) ON DELETE RESTRICT,
                created_at TEXT NOT NULL,
                PRIMARY KEY (company_id, external_code_key)
            );

            CREATE INDEX IF NOT EXISTS idx_customer_alias_customer
                ON customer_external_code_aliases (customer_id);

            CREATE TABLE IF NOT EXISTS product_sku_aliases (
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE RESTRICT,
                product_id TEXT NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
                sku TEXT NOT NULL,
                sku_key TEXT NOT NULL,
                source_system_id TEXT,
                import_batch_id TEXT NOT NULL REFERENCES import_batches(id) ON DELETE RESTRICT,
                created_at TEXT NOT NULL,
                PRIMARY KEY (company_id, sku_key)
            );

            CREATE INDEX IF NOT EXISTS idx_product_alias_product
                ON product_sku_aliases (product_id);

            CREATE TABLE IF NOT EXISTS import_master_resolutions (
                import_batch_id TEXT NOT NULL REFERENCES import_batches(id) ON DELETE RESTRICT,
                entity_type TEXT NOT NULL CHECK (entity_type IN ('customer', 'product')),
                incoming_entity_id TEXT NOT NULL,
                incoming_code TEXT NOT NULL,
                resolution_action TEXT NOT NULL CHECK (resolution_action IN ('link_existing', 'create_new')),
                resolved_entity_id TEXT NOT NULL,
                PRIMARY KEY (import_batch_id, entity_type, incoming_entity_id)
            );
            """
        )

        with self._connection:
            if version_row is None:
                self._connection.execute(
                    "INSERT INTO operational_schema_info (id, version) VALUES (1, ?)",
                    (SCHEMA_VERSION,),
                )
            elif version_row["version"] < SCHEMA_VERSION:
                self._connection.execute(
                    "UPDATE operational_schema_info SET version = ? WHERE id = 1",
                    (SCHEMA_VERSION,),
                )

    @staticmethod
    def _key(value: str) -> str:
        return value.strip().casefold()

    def _insert_or_verify(self, table: str, values: dict[str, object]) -> bool:
        """Insert by immutable ID, or verify an existing row is identical."""
        record_id = values["id"]
        existing = self._connection.execute(
            f"SELECT * FROM {table} WHERE id = ?",
            (record_id,),
        ).fetchone()

        if existing is not None:
            changed = [
                key for key, value in values.items()
                if existing[key] != value
            ]
            if changed:
                raise OperationalStoreConflictError(
                    f"Stored {table} record {record_id} differs in: "
                    + ", ".join(changed)
                )
            return False

        columns = tuple(values)
        placeholders = ", ".join("?" for _ in columns)
        column_sql = ", ".join(columns)
        try:
            self._connection.execute(
                f"INSERT INTO {table} ({column_sql}) VALUES ({placeholders})",
                tuple(values[column] for column in columns),
            )
        except sqlite3.IntegrityError as exc:
            raise OperationalStoreConflictError(
                f"Incoming {table} data conflicts with an existing record: {exc}"
            ) from exc
        return True

    def save_company(self, company: Company) -> bool:
        self._ensure_open()
        if not isinstance(company, Company):
            raise TypeError("company must be a Company instance.")
        try:
            with self._connection:
                return self._insert_or_verify(
                    "companies",
                    {
                        "id": str(company.id),
                        "name": company.name,
                        "base_currency": company.base_currency,
                        "default_timezone": company.default_timezone,
                    },
                )
        except OperationalStoreConflictError:
            raise
        except sqlite3.Error as exc:
            raise OperationalStoreError(f"Unable to save company: {exc}") from exc

    def save_site(self, site: Site) -> bool:
        self._ensure_open()
        if not isinstance(site, Site):
            raise TypeError("site must be a Site instance.")
        try:
            with self._connection:
                # Acquire the SQLite write reservation before rebuilding the preview,
                # so no other writer can change master candidates before commit.
                self._connection.execute("BEGIN IMMEDIATE")
                company = self._connection.execute(
                    "SELECT id FROM companies WHERE id = ?",
                    (str(site.company_id),),
                ).fetchone()
                if company is None:
                    raise OperationalStoreIntegrityError(
                        "The site's company must be saved before the site."
                    )
                return self._insert_or_verify(
                    "sites",
                    {
                        "id": str(site.id),
                        "company_id": str(site.company_id),
                        "code": site.code,
                        "code_key": self._key(site.code),
                        "name": site.name,
                        "timezone": site.timezone,
                    },
                )
        except (OperationalStoreConflictError, OperationalStoreIntegrityError):
            raise
        except sqlite3.Error as exc:
            raise OperationalStoreError(f"Unable to save site: {exc}") from exc

    def preview_master_resolution(
        self,
        result: SalesOrderImportResult,
    ) -> "MasterResolutionPreview":
        """Build a non-mutating review against this company's stored masters."""
        self._ensure_open()
        if not isinstance(result, SalesOrderImportResult):
            raise TypeError("result must be a SalesOrderImportResult instance.")

        from master_resolution import build_master_resolution_preview

        company_id = result.import_batch.company_id
        return build_master_resolution_preview(
            result,
            existing_customers=self.list_customers_for_company(company_id),
            existing_products=self.list_products_for_company(company_id),
            customer_aliases=self.list_customer_aliases_for_company(company_id),
            product_aliases=self.list_product_aliases_for_company(company_id),
        )

    def list_customer_aliases_for_company(
        self,
        company_id: UUID,
    ) -> dict[UUID, tuple[str, ...]]:
        """Return non-primary customer codes grouped by canonical customer."""
        self._ensure_open()
        try:
            rows = self._connection.execute(
                """
                SELECT customer_id, external_code
                FROM customer_external_code_aliases
                WHERE company_id = ?
                ORDER BY external_code_key
                """,
                (str(company_id),),
            ).fetchall()
            aliases: dict[UUID, list[str]] = {}
            for row in rows:
                aliases.setdefault(UUID(row["customer_id"]), []).append(
                    row["external_code"]
                )
            return {entity_id: tuple(values) for entity_id, values in aliases.items()}
        except sqlite3.Error as exc:
            raise OperationalStoreError(
                f"Unable to list customer aliases: {exc}"
            ) from exc

    def list_product_aliases_for_company(
        self,
        company_id: UUID,
    ) -> dict[UUID, tuple[str, ...]]:
        """Return non-primary product SKUs grouped by canonical product."""
        self._ensure_open()
        try:
            rows = self._connection.execute(
                """
                SELECT product_id, sku
                FROM product_sku_aliases
                WHERE company_id = ?
                ORDER BY sku_key
                """,
                (str(company_id),),
            ).fetchall()
            aliases: dict[UUID, list[str]] = {}
            for row in rows:
                aliases.setdefault(UUID(row["product_id"]), []).append(row["sku"])
            return {entity_id: tuple(values) for entity_id, values in aliases.items()}
        except sqlite3.Error as exc:
            raise OperationalStoreError(
                f"Unable to list product aliases: {exc}"
            ) from exc

    def _save_customer_alias(
        self,
        *,
        company_id: UUID,
        customer_id: UUID,
        code: str,
        source_system_id: UUID | None,
        import_batch_id: UUID,
        created_at: datetime,
    ) -> None:
        code_key = self._key(code)
        primary = self._connection.execute(
            """
            SELECT id FROM customers
            WHERE company_id = ? AND external_code_key = ?
            """,
            (str(company_id), code_key),
        ).fetchone()
        if primary is not None:
            if primary["id"] != str(customer_id):
                raise OperationalStoreConflictError(
                    f"Customer code '{code}' is already assigned to another master."
                )
            return

        existing = self._connection.execute(
            """
            SELECT customer_id FROM customer_external_code_aliases
            WHERE company_id = ? AND external_code_key = ?
            """,
            (str(company_id), code_key),
        ).fetchone()
        if existing is not None:
            if existing["customer_id"] != str(customer_id):
                raise OperationalStoreConflictError(
                    f"Customer alias '{code}' is already assigned to another master."
                )
            return

        self._connection.execute(
            """
            INSERT INTO customer_external_code_aliases (
                company_id, customer_id, external_code, external_code_key,
                source_system_id, import_batch_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(company_id), str(customer_id), code, code_key,
                str(source_system_id) if source_system_id else None,
                str(import_batch_id), created_at.isoformat(),
            ),
        )

    def _save_product_alias(
        self,
        *,
        company_id: UUID,
        product_id: UUID,
        sku: str,
        source_system_id: UUID | None,
        import_batch_id: UUID,
        created_at: datetime,
    ) -> None:
        sku_key = self._key(sku)
        primary = self._connection.execute(
            """
            SELECT id FROM products
            WHERE company_id = ? AND sku_key = ?
            """,
            (str(company_id), sku_key),
        ).fetchone()
        if primary is not None:
            if primary["id"] != str(product_id):
                raise OperationalStoreConflictError(
                    f"Product SKU '{sku}' is already assigned to another master."
                )
            return

        existing = self._connection.execute(
            """
            SELECT product_id FROM product_sku_aliases
            WHERE company_id = ? AND sku_key = ?
            """,
            (str(company_id), sku_key),
        ).fetchone()
        if existing is not None:
            if existing["product_id"] != str(product_id):
                raise OperationalStoreConflictError(
                    f"Product SKU alias '{sku}' is already assigned to another master."
                )
            return

        self._connection.execute(
            """
            INSERT INTO product_sku_aliases (
                company_id, product_id, sku, sku_key,
                source_system_id, import_batch_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(company_id), str(product_id), sku, sku_key,
                str(source_system_id) if source_system_id else None,
                str(import_batch_id), created_at.isoformat(),
            ),
        )

    def save_import(
        self,
        result: SalesOrderImportResult,
        *,
        resolution_plan: "MasterResolutionPlan",
    ) -> ImportSaveResult:
        """Atomically persist a validated import using explicit master choices."""
        self._ensure_open()
        if not isinstance(result, SalesOrderImportResult):
            raise TypeError("result must be a SalesOrderImportResult instance.")
        if not result.is_valid:
            raise OperationalStoreIntegrityError(
                "Only validated sales-order imports can be persisted."
            )

        from master_resolution import (
            MasterResolutionPlan,
            build_master_resolution_plan,
        )

        if not isinstance(resolution_plan, MasterResolutionPlan):
            raise TypeError("resolution_plan must be a MasterResolutionPlan instance.")

        batch = result.import_batch
        company_id = batch.company_id
        if resolution_plan.company_id != company_id:
            raise OperationalStoreIntegrityError(
                "The master-resolution plan must belong to the import company."
            )
        if not result.sales_orders:
            raise OperationalStoreIntegrityError(
                "A validated import must contain at least one sales order."
            )

        site_ids = {order.site_id for order in result.sales_orders}
        if len(site_ids) != 1:
            raise OperationalStoreIntegrityError(
                "One import batch must target exactly one site."
            )
        site_id = next(iter(site_ids))

        customer_ids = {customer.id for customer in result.customers}
        product_ids = {product.id for product in result.products}
        order_ids = {order.id for order in result.sales_orders}
        if len(customer_ids) != len(result.customers):
            raise OperationalStoreIntegrityError("Import contains duplicate customer IDs.")
        if len(product_ids) != len(result.products):
            raise OperationalStoreIntegrityError("Import contains duplicate product IDs.")
        if len(order_ids) != len(result.sales_orders):
            raise OperationalStoreIntegrityError("Import contains duplicate sales-order IDs.")

        for customer in result.customers:
            if customer.company_id != company_id:
                raise OperationalStoreIntegrityError(
                    "Every imported customer must belong to the batch company."
                )
        for product in result.products:
            if product.company_id != company_id:
                raise OperationalStoreIntegrityError(
                    "Every imported product must belong to the batch company."
                )
        for order in result.sales_orders:
            if order.company_id != company_id or order.site_id != site_id:
                raise OperationalStoreIntegrityError(
                    "Every sales order must belong to the batch company and site."
                )
            if order.customer_id not in customer_ids:
                raise OperationalStoreIntegrityError(
                    "Every sales order must reference a customer in this import."
                )
        for line in result.sales_order_lines:
            if line.sales_order_id not in order_ids:
                raise OperationalStoreIntegrityError(
                    "Every sales-order line must reference an order in this import."
                )
            if line.product_id not in product_ids:
                raise OperationalStoreIntegrityError(
                    "Every sales-order line must reference a product in this import."
                )
        for source_record in result.source_records:
            if source_record.import_batch_id != batch.id:
                raise OperationalStoreIntegrityError(
                    "Every source record must reference this import batch."
                )

        try:
            with self._connection:
                company = self._connection.execute(
                    "SELECT id FROM companies WHERE id = ?",
                    (str(company_id),),
                ).fetchone()
                if company is None:
                    raise OperationalStoreIntegrityError(
                        "Save the company before persisting its imports."
                    )
                site = self._connection.execute(
                    "SELECT company_id FROM sites WHERE id = ?",
                    (str(site_id),),
                ).fetchone()
                if site is None or site["company_id"] != str(company_id):
                    raise OperationalStoreIntegrityError(
                        "The selected site must exist and belong to the batch company."
                    )

                # Rebuild the preview inside the write transaction. This rejects
                # stale plans whose selected records or candidates have changed.
                current_preview = self.preview_master_resolution(result)
                validated_plan = build_master_resolution_plan(
                    current_preview,
                    (
                        *resolution_plan.customer_choices,
                        *resolution_plan.product_choices,
                    ),
                )

                customer_choices = {
                    choice.incoming_id: choice
                    for choice in validated_plan.customer_choices
                }
                product_choices = {
                    choice.incoming_id: choice
                    for choice in validated_plan.product_choices
                }
                resolved_customer_ids = {
                    incoming_id: (
                        choice.existing_id
                        if choice.action == "link_existing"
                        else incoming_id
                    )
                    for incoming_id, choice in customer_choices.items()
                }
                resolved_product_ids = {
                    incoming_id: (
                        choice.existing_id
                        if choice.action == "link_existing"
                        else incoming_id
                    )
                    for incoming_id, choice in product_choices.items()
                }

                expected_resolutions = {
                    ("customer", str(customer.id)): {
                        "incoming_code": customer.external_code,
                        "resolution_action": customer_choices[customer.id].action,
                        "resolved_entity_id": str(resolved_customer_ids[customer.id]),
                    }
                    for customer in result.customers
                }
                expected_resolutions.update(
                    {
                        ("product", str(product.id)): {
                            "incoming_code": product.sku,
                            "resolution_action": product_choices[product.id].action,
                            "resolved_entity_id": str(resolved_product_ids[product.id]),
                        }
                        for product in result.products
                    }
                )

                existing_batch = self._connection.execute(
                    "SELECT * FROM import_batches WHERE id = ?",
                    (str(batch.id),),
                ).fetchone()
                if existing_batch is not None:
                    stable_fields = {
                        "company_id": str(batch.company_id),
                        "checksum": batch.checksum,
                        "status": batch.status,
                        "source_system_id": (
                            str(batch.source_system_id)
                            if batch.source_system_id is not None else None
                        ),
                        "mapping_profile_id": (
                            str(batch.mapping_profile_id)
                            if batch.mapping_profile_id is not None else None
                        ),
                    }
                    changed = [
                        key for key, value in stable_fields.items()
                        if existing_batch[key] != value
                    ]
                    if changed:
                        raise OperationalStoreConflictError(
                            "Import batch ID already exists with different "
                            "identity fields: " + ", ".join(changed)
                        )
                    existing_source_ids = {
                        row["id"] for row in self._connection.execute(
                            "SELECT id FROM source_records WHERE import_batch_id = ?",
                            (str(batch.id),),
                        ).fetchall()
                    }
                    expected_source_ids = {
                        str(record.id) for record in result.source_records
                    }
                    if existing_source_ids != expected_source_ids:
                        raise OperationalStoreError(
                            "Stored duplicate import has incomplete or unexpected source rows."
                        )

                    existing_resolutions = {
                        (row["entity_type"], row["incoming_entity_id"]): {
                            "incoming_code": row["incoming_code"],
                            "resolved_entity_id": row["resolved_entity_id"],
                        }
                        for row in self._connection.execute(
                            """
                            SELECT entity_type, incoming_entity_id, incoming_code,
                                   resolved_entity_id
                            FROM import_master_resolutions
                            WHERE import_batch_id = ?
                            """,
                            (str(batch.id),),
                        ).fetchall()
                    }
                    expected_resolution_targets = {
                        key: {
                            "incoming_code": value["incoming_code"],
                            "resolved_entity_id": value["resolved_entity_id"],
                        }
                        for key, value in expected_resolutions.items()
                    }
                    if existing_resolutions:
                        if existing_resolutions != expected_resolution_targets:
                            raise OperationalStoreConflictError(
                                "The duplicate import was previously saved with different master-resolution targets."
                            )
                    else:
                        # Version-one imports predate the resolution audit table.
                        # Verify their persisted foreign keys before backfilling the
                        # explicit decisions for this exact already-saved import.
                        order_placeholders = ", ".join("?" for _ in result.sales_orders)
                        stored_orders = {
                            row["id"]: row["customer_id"]
                            for row in self._connection.execute(
                                f"SELECT id, customer_id FROM sales_orders WHERE id IN ({order_placeholders})",
                                tuple(str(order.id) for order in result.sales_orders),
                            ).fetchall()
                        }
                        expected_order_targets = {
                            str(order.id): str(resolved_customer_ids[order.customer_id])
                            for order in result.sales_orders
                        }
                        if stored_orders != expected_order_targets:
                            raise OperationalStoreConflictError(
                                "Legacy import order/customer links do not match the selected master-resolution targets."
                            )

                        if result.sales_order_lines:
                            line_placeholders = ", ".join(
                                "?" for _ in result.sales_order_lines
                            )
                            stored_lines = {
                                row["id"]: row["product_id"]
                                for row in self._connection.execute(
                                    f"SELECT id, product_id FROM sales_order_lines WHERE id IN ({line_placeholders})",
                                    tuple(str(line.id) for line in result.sales_order_lines),
                                ).fetchall()
                            }
                        else:
                            stored_lines = {}
                        expected_line_targets = {
                            str(line.id): str(resolved_product_ids[line.product_id])
                            for line in result.sales_order_lines
                        }
                        if stored_lines != expected_line_targets:
                            raise OperationalStoreConflictError(
                                "Legacy import line/product links do not match the selected master-resolution targets."
                            )

                        for customer in result.customers:
                            choice = customer_choices[customer.id]
                            if choice.action == "link_existing":
                                self._save_customer_alias(
                                    company_id=company_id,
                                    customer_id=resolved_customer_ids[customer.id],
                                    code=customer.external_code,
                                    source_system_id=batch.source_system_id,
                                    import_batch_id=batch.id,
                                    created_at=batch.imported_at,
                                )
                        for product in result.products:
                            choice = product_choices[product.id]
                            if choice.action == "link_existing":
                                self._save_product_alias(
                                    company_id=company_id,
                                    product_id=resolved_product_ids[product.id],
                                    sku=product.sku,
                                    source_system_id=batch.source_system_id,
                                    import_batch_id=batch.id,
                                    created_at=batch.imported_at,
                                )

                        for (entity_type, incoming_entity_id), decision in expected_resolutions.items():
                            self._connection.execute(
                                """
                                INSERT INTO import_master_resolutions (
                                    import_batch_id, entity_type, incoming_entity_id,
                                    incoming_code, resolution_action, resolved_entity_id
                                ) VALUES (?, ?, ?, ?, ?, ?)
                                """,
                                (
                                    str(batch.id),
                                    entity_type,
                                    incoming_entity_id,
                                    decision["incoming_code"],
                                    decision["resolution_action"],
                                    decision["resolved_entity_id"],
                                ),
                            )

                    return ImportSaveResult(
                        import_batch_id=batch.id,
                        status="already_imported",
                    )

                inserted_customers = 0
                inserted_products = 0
                inserted_orders = 0
                inserted_lines = 0
                inserted_source_records = 0

                self._insert_or_verify(
                    "import_batches",
                    {
                        "id": str(batch.id),
                        "company_id": str(batch.company_id),
                        "source_file_name": batch.source_file_name,
                        "checksum": batch.checksum,
                        "status": batch.status,
                        "imported_at": batch.imported_at.isoformat(),
                        "source_system_id": (
                            str(batch.source_system_id)
                            if batch.source_system_id is not None else None
                        ),
                        "mapping_profile_id": (
                            str(batch.mapping_profile_id)
                            if batch.mapping_profile_id is not None else None
                        ),
                    },
                )

                for customer in result.customers:
                    choice = customer_choices[customer.id]
                    resolved_id = resolved_customer_ids[customer.id]
                    if choice.action == "create_new":
                        inserted_customers += self._insert_or_verify(
                            "customers",
                            {
                                "id": str(customer.id),
                                "company_id": str(customer.company_id),
                                "external_code": customer.external_code,
                                "external_code_key": self._key(customer.external_code),
                                "name": customer.name,
                                "active": int(customer.active),
                            },
                        )
                    else:
                        existing = self._connection.execute(
                            """
                            SELECT id FROM customers
                            WHERE id = ? AND company_id = ?
                            """,
                            (str(resolved_id), str(company_id)),
                        ).fetchone()
                        if existing is None:
                            raise OperationalStoreIntegrityError(
                                "The selected existing customer no longer belongs to the import company."
                            )
                        self._save_customer_alias(
                            company_id=company_id,
                            customer_id=resolved_id,
                            code=customer.external_code,
                            source_system_id=batch.source_system_id,
                            import_batch_id=batch.id,
                            created_at=batch.imported_at,
                        )

                for product in result.products:
                    choice = product_choices[product.id]
                    resolved_id = resolved_product_ids[product.id]
                    if choice.action == "create_new":
                        inserted_products += self._insert_or_verify(
                            "products",
                            {
                                "id": str(product.id),
                                "company_id": str(product.company_id),
                                "sku": product.sku,
                                "sku_key": self._key(product.sku),
                                "name": product.name,
                                "product_type": product.product_type,
                                "base_uom": product.base_uom,
                                "active": int(product.active),
                            },
                        )
                    else:
                        existing = self._connection.execute(
                            """
                            SELECT id FROM products
                            WHERE id = ? AND company_id = ?
                            """,
                            (str(resolved_id), str(company_id)),
                        ).fetchone()
                        if existing is None:
                            raise OperationalStoreIntegrityError(
                                "The selected existing product no longer belongs to the import company."
                            )
                        self._save_product_alias(
                            company_id=company_id,
                            product_id=resolved_id,
                            sku=product.sku,
                            source_system_id=batch.source_system_id,
                            import_batch_id=batch.id,
                            created_at=batch.imported_at,
                        )

                for order in result.sales_orders:
                    resolved_customer_id = resolved_customer_ids[order.customer_id]
                    inserted_orders += self._insert_or_verify(
                        "sales_orders",
                        {
                            "id": str(order.id),
                            "company_id": str(order.company_id),
                            "site_id": str(order.site_id),
                            "customer_id": str(resolved_customer_id),
                            "order_number": order.order_number,
                            "order_number_key": self._key(order.order_number),
                            "order_date": order.order_date.isoformat(),
                            "requested_delivery_date": (
                                order.requested_delivery_date.isoformat()
                            ),
                            "status": order.status,
                            "currency": order.currency,
                        },
                    )

                for line in result.sales_order_lines:
                    resolved_product_id = resolved_product_ids[line.product_id]
                    inserted_lines += self._insert_or_verify(
                        "sales_order_lines",
                        {
                            "id": str(line.id),
                            "sales_order_id": str(line.sales_order_id),
                            "line_number": line.line_number,
                            "product_id": str(resolved_product_id),
                            "ordered_qty": str(line.ordered_qty),
                            "uom": line.uom,
                            "unit_price": (
                                str(line.unit_price)
                                if line.unit_price is not None else None
                            ),
                        },
                    )

                for record in result.source_records:
                    inserted_source_records += self._insert_or_verify(
                        "source_records",
                        {
                            "id": str(record.id),
                            "import_batch_id": str(record.import_batch_id),
                            "row_number": record.row_number,
                            "raw_payload": record.raw_payload,
                            "sheet_name": record.sheet_name,
                            "source_record_key": record.source_record_key,
                        },
                    )

                for (entity_type, incoming_entity_id), decision in expected_resolutions.items():
                    self._connection.execute(
                        """
                        INSERT INTO import_master_resolutions (
                            import_batch_id, entity_type, incoming_entity_id,
                            incoming_code, resolution_action, resolved_entity_id
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(batch.id),
                            entity_type,
                            incoming_entity_id,
                            decision["incoming_code"],
                            decision["resolution_action"],
                            decision["resolved_entity_id"],
                        ),
                    )

                return ImportSaveResult(
                    import_batch_id=batch.id,
                    status="saved",
                    inserted_customers=inserted_customers,
                    inserted_products=inserted_products,
                    inserted_sales_orders=inserted_orders,
                    inserted_sales_order_lines=inserted_lines,
                    inserted_source_records=inserted_source_records,
                )
        except (
            OperationalStoreConflictError,
            OperationalStoreIntegrityError,
            OperationalStoreError,
        ):
            raise
        except sqlite3.IntegrityError as exc:
            raise OperationalStoreConflictError(
                f"Import conflicts with persisted operational data: {exc}"
            ) from exc
        except sqlite3.Error as exc:
            raise OperationalStoreError(
                f"Unable to persist sales-order import: {exc}"
            ) from exc

    def list_master_resolutions_for_batch(
        self,
        import_batch_id: UUID,
        *,
        company_id: UUID,
    ) -> tuple[ImportMasterResolution, ...]:
        """Read the saved customer/product decisions for one company's import."""
        self._ensure_open()
        try:
            rows = self._connection.execute(
                """
                SELECT resolution.import_batch_id, resolution.entity_type,
                       resolution.incoming_entity_id, resolution.incoming_code,
                       resolution.resolution_action, resolution.resolved_entity_id
                FROM import_master_resolutions AS resolution
                JOIN import_batches AS batch
                    ON batch.id = resolution.import_batch_id
                WHERE resolution.import_batch_id = ? AND batch.company_id = ?
                ORDER BY resolution.entity_type, resolution.incoming_code
                """,
                (str(import_batch_id), str(company_id)),
            ).fetchall()
            return tuple(
                ImportMasterResolution(
                    import_batch_id=UUID(row["import_batch_id"]),
                    entity_type=row["entity_type"],
                    incoming_entity_id=UUID(row["incoming_entity_id"]),
                    incoming_code=row["incoming_code"],
                    resolution_action=row["resolution_action"],
                    resolved_entity_id=UUID(row["resolved_entity_id"]),
                )
                for row in rows
            )
        except (sqlite3.Error, ValueError) as exc:
            raise OperationalStoreError(
                f"Unable to list import master resolutions: {exc}"
            ) from exc

    def list_customers_for_company(
        self,
        company_id: UUID,
    ) -> tuple[Customer, ...]:
        self._ensure_open()
        try:
            rows = self._connection.execute(
                """
                SELECT id, company_id, external_code, name, active
                FROM customers WHERE company_id = ?
                ORDER BY external_code_key
                """,
                (str(company_id),),
            ).fetchall()
            return tuple(
                Customer(
                    id=UUID(row["id"]),
                    company_id=UUID(row["company_id"]),
                    external_code=row["external_code"],
                    name=row["name"],
                    active=bool(row["active"]),
                )
                for row in rows
            )
        except sqlite3.Error as exc:
            raise OperationalStoreError(f"Unable to list customers: {exc}") from exc

    def list_products_for_company(
        self,
        company_id: UUID,
    ) -> tuple[Product, ...]:
        self._ensure_open()
        try:
            rows = self._connection.execute(
                """
                SELECT id, company_id, sku, name, product_type, base_uom, active
                FROM products WHERE company_id = ?
                ORDER BY sku_key
                """,
                (str(company_id),),
            ).fetchall()
            return tuple(
                Product(
                    id=UUID(row["id"]),
                    company_id=UUID(row["company_id"]),
                    sku=row["sku"],
                    name=row["name"],
                    product_type=row["product_type"],
                    base_uom=row["base_uom"],
                    active=bool(row["active"]),
                )
                for row in rows
            )
        except sqlite3.Error as exc:
            raise OperationalStoreError(f"Unable to list products: {exc}") from exc

    def list_sales_orders_for_company(
        self,
        company_id: UUID,
    ) -> tuple[SalesOrder, ...]:
        self._ensure_open()
        try:
            rows = self._connection.execute(
                """
                SELECT id, company_id, site_id, customer_id, order_number,
                       order_date, requested_delivery_date, status, currency
                FROM sales_orders WHERE company_id = ?
                ORDER BY order_date, order_number_key
                """,
                (str(company_id),),
            ).fetchall()
            return tuple(
                SalesOrder(
                    id=UUID(row["id"]),
                    company_id=UUID(row["company_id"]),
                    site_id=UUID(row["site_id"]),
                    customer_id=UUID(row["customer_id"]),
                    order_number=row["order_number"],
                    order_date=date.fromisoformat(row["order_date"]),
                    requested_delivery_date=date.fromisoformat(
                        row["requested_delivery_date"]
                    ),
                    status=row["status"],
                    currency=row["currency"],
                )
                for row in rows
            )
        except (sqlite3.Error, ValueError) as exc:
            raise OperationalStoreError(
                f"Unable to list sales orders: {exc}"
            ) from exc

    def list_sales_order_lines_for_company(
        self,
        company_id: UUID,
    ) -> tuple[SalesOrderLine, ...]:
        self._ensure_open()
        try:
            rows = self._connection.execute(
                """
                SELECT line.id, line.sales_order_id, line.line_number,
                       line.product_id, line.ordered_qty, line.uom, line.unit_price
                FROM sales_order_lines AS line
                JOIN sales_orders AS orders ON orders.id = line.sales_order_id
                WHERE orders.company_id = ?
                ORDER BY orders.order_number_key, line.line_number
                """,
                (str(company_id),),
            ).fetchall()
            return tuple(
                SalesOrderLine(
                    id=UUID(row["id"]),
                    sales_order_id=UUID(row["sales_order_id"]),
                    line_number=row["line_number"],
                    product_id=UUID(row["product_id"]),
                    ordered_qty=Decimal(row["ordered_qty"]),
                    uom=row["uom"],
                    unit_price=(
                        Decimal(row["unit_price"])
                        if row["unit_price"] is not None else None
                    ),
                )
                for row in rows
            )
        except (sqlite3.Error, ValueError) as exc:
            raise OperationalStoreError(
                f"Unable to list sales-order lines: {exc}"
            ) from exc

    def list_import_batches_for_company(
        self,
        company_id: UUID,
    ) -> tuple[ImportBatch, ...]:
        self._ensure_open()
        try:
            rows = self._connection.execute(
                """
                SELECT id, company_id, source_file_name, checksum, status,
                       imported_at, source_system_id, mapping_profile_id
                FROM import_batches WHERE company_id = ?
                ORDER BY imported_at, id
                """,
                (str(company_id),),
            ).fetchall()
            return tuple(
                ImportBatch(
                    id=UUID(row["id"]),
                    company_id=UUID(row["company_id"]),
                    source_file_name=row["source_file_name"],
                    checksum=row["checksum"],
                    status=row["status"],
                    imported_at=datetime.fromisoformat(row["imported_at"]),
                    source_system_id=(
                        UUID(row["source_system_id"])
                        if row["source_system_id"] else None
                    ),
                    mapping_profile_id=(
                        UUID(row["mapping_profile_id"])
                        if row["mapping_profile_id"] else None
                    ),
                )
                for row in rows
            )
        except (sqlite3.Error, ValueError) as exc:
            raise OperationalStoreError(
                f"Unable to list import batches: {exc}"
            ) from exc

    def list_source_records_for_batch(
        self,
        import_batch_id: UUID,
        *,
        company_id: UUID,
    ) -> tuple[SourceRecord, ...]:
        self._ensure_open()
        try:
            rows = self._connection.execute(
                """
                SELECT source.id, source.import_batch_id, source.row_number,
                       source.raw_payload, source.sheet_name, source.source_record_key
                FROM source_records AS source
                JOIN import_batches AS batch ON batch.id = source.import_batch_id
                WHERE source.import_batch_id = ? AND batch.company_id = ?
                ORDER BY source.row_number, source.id
                """,
                (str(import_batch_id), str(company_id)),
            ).fetchall()
            return tuple(
                SourceRecord(
                    id=UUID(row["id"]),
                    import_batch_id=UUID(row["import_batch_id"]),
                    row_number=row["row_number"],
                    raw_payload=row["raw_payload"],
                    sheet_name=row["sheet_name"],
                    source_record_key=row["source_record_key"],
                )
                for row in rows
            )
        except (sqlite3.Error, ValueError) as exc:
            raise OperationalStoreError(
                f"Unable to list source records: {exc}"
            ) from exc

    def close(self) -> None:
        if not self._closed:
            self._connection.close()
            self._closed = True

    def __enter__(self) -> OperationalStore:
        self._ensure_open()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.close()
        return False


class OperationalStoreIntegrityError(OperationalStoreError):
    """Raised when import relationships or company boundaries are invalid."""


__all__ = [
    "ImportMasterResolution",
    "ImportSaveResult",
    "OperationalStore",
    "OperationalStoreConflictError",
    "OperationalStoreError",
    "OperationalStoreIntegrityError",
]
