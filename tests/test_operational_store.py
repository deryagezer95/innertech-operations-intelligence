import csv
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import pytest

from domain_models import Company, Customer, MappingProfile, Site
from mapping_profile_store import MappingProfileStore
from operational_store import (
    OperationalStore,
    OperationalStoreConflictError,
    OperationalStoreIntegrityError,
)
from master_resolution import (
    MasterResolutionChoice,
    MasterResolutionPlan,
    build_master_resolution_plan,
)
from sales_order_importer import import_sales_orders


COMPANY_ID = UUID(int=4101)
SITE_ID = UUID(int=4102)
OTHER_COMPANY_ID = UUID(int=4201)
OTHER_SITE_ID = UUID(int=4202)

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


def make_company(company_id=COMPANY_ID):
    return Company(
        id=company_id,
        name=f"Factory {company_id.int}",
        base_currency="TRY",
        default_timezone="Europe/Istanbul",
    )


def make_site(company_id=COMPANY_ID, site_id=SITE_ID, code="MAIN"):
    return Site(
        id=site_id,
        company_id=company_id,
        code=code,
        name=f"Site {code}",
        timezone="Europe/Istanbul",
    )


def make_profile(company_id=COMPANY_ID, profile_id=None, source_system_id=None):
    return MappingProfile(
        id=profile_id or UUID(int=4103),
        company_id=company_id,
        name="Factory Orders",
        version=1,
        source_system_id=source_system_id,
        mapping_definition=MAPPINGS,
    )


def write_source(tmp_path, *, quantity="10.5", customer_code="C-01",
                 customer_name="Adana Makine", sku="P-01", product_name="Pump",
                 order_number="SO-701", unused=None):
    path = tmp_path / f"orders-{len(list(tmp_path.iterdir()))}.csv"
    headers = list(HEADERS)
    row = [
        order_number,
        "2026-12-10",
        "2026-12-20",
        "Open",
        "TRY",
        customer_code,
        customer_name,
        sku,
        product_name,
        "finished_good",
        "EA",
        quantity,
        "EA",
        "1",
        "25.50",
    ]
    if unused is not None:
        headers.append("Unused")
        row.append(unused)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerow(row)
    return path


def make_import(tmp_path, *, site_id=SITE_ID, profile=None, **source_kwargs):
    path = write_source(tmp_path, **source_kwargs)
    return import_sales_orders(
        path,
        profile=profile or make_profile(),
        site_id=site_id,
        header_row=1,
        imported_at=datetime(2026, 12, 13, 10, tzinfo=timezone.utc),
    )


def prepare_store(store, *, company_id=COMPANY_ID, site_id=SITE_ID, code="MAIN"):
    store.save_company(make_company(company_id))
    store.save_site(make_site(company_id, site_id, code))




def save_with_default_plan(store, imported):
    """Test helper that records an explicit choice for every imported master."""
    preview = store.preview_master_resolution(imported)
    choices = []
    for item in (*preview.customers, *preview.products):
        code_candidate = next(
            (candidate for candidate in item.candidates if candidate.has_code_match),
            None,
        )
        if code_candidate is not None:
            choices.append(
                MasterResolutionChoice(
                    item.entity_type,
                    item.incoming_id,
                    "link_existing",
                    code_candidate.existing_id,
                )
            )
        else:
            choices.append(
                MasterResolutionChoice(
                    item.entity_type,
                    item.incoming_id,
                    "create_new",
                )
            )
    plan = build_master_resolution_plan(preview, tuple(choices))
    return store.save_import(imported, resolution_plan=plan)


def test_saves_company_and_site_and_reads_them_after_reopen(tmp_path):
    database = tmp_path / "operational.db"
    company = make_company()
    site = make_site()

    with OperationalStore(database) as store:
        assert store.save_company(company) is True
        assert store.save_company(company) is False
        assert store.save_site(site) is True
        assert store.save_site(site) is False

    with OperationalStore(database) as reopened:
        company_row = reopened._connection.execute(
            "SELECT id, name, base_currency FROM companies WHERE id = ?",
            (str(company.id),),
        ).fetchone()
        site_row = reopened._connection.execute(
            "SELECT company_id, code FROM sites WHERE id = ?",
            (str(site.id),),
        ).fetchone()

    assert company_row["name"] == company.name
    assert company_row["base_currency"] == "TRY"
    assert site_row["company_id"] == str(company.id)
    assert site_row["code"] == "MAIN"


def test_existing_version_one_database_is_migrated_to_alias_schema(tmp_path):
    database = tmp_path / "legacy-operational.db"
    with OperationalStore(database) as store:
        store.save_company(make_company())
        store._connection.execute("DROP TABLE import_master_resolutions")
        store._connection.execute("DROP TABLE product_sku_aliases")
        store._connection.execute("DROP TABLE customer_external_code_aliases")
        store._connection.execute(
            "UPDATE operational_schema_info SET version = 1 WHERE id = 1"
        )
        store._connection.commit()

    with OperationalStore(database) as migrated:
        version = migrated._connection.execute(
            "SELECT version FROM operational_schema_info WHERE id = 1"
        ).fetchone()["version"]
        tables = {
            row["name"]
            for row in migrated._connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }

    assert version == 2
    assert "customer_external_code_aliases" in tables
    assert "product_sku_aliases" in tables
    assert "import_master_resolutions" in tables


def test_site_cannot_be_saved_before_its_company(tmp_path):
    with OperationalStore(tmp_path / "operational.db") as store:
        with pytest.raises(OperationalStoreIntegrityError, match="company must be saved"):
            store.save_site(make_site())


def test_conflicting_site_code_is_not_silently_reassigned(tmp_path):
    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        conflicting = make_site(site_id=UUID(int=4104), code="main")

        with pytest.raises(OperationalStoreConflictError, match="sites"):
            store.save_site(conflicting)


def test_saves_all_import_records_and_preserves_decimal_and_source_rows(tmp_path):
    database = tmp_path / "operational.db"
    imported = make_import(tmp_path)

    with OperationalStore(database) as store:
        prepare_store(store)
        saved = save_with_default_plan(store, imported)

        assert saved.status == "saved"
        assert saved.inserted_customers == 1
        assert saved.inserted_products == 1
        assert saved.inserted_sales_orders == 1
        assert saved.inserted_sales_order_lines == 1
        assert saved.inserted_source_records == 1

    with OperationalStore(database) as reopened:
        customers = reopened.list_customers_for_company(COMPANY_ID)
        products = reopened.list_products_for_company(COMPANY_ID)
        orders = reopened.list_sales_orders_for_company(COMPANY_ID)
        lines = reopened.list_sales_order_lines_for_company(COMPANY_ID)
        batches = reopened.list_import_batches_for_company(COMPANY_ID)
        source_records = reopened.list_source_records_for_batch(
            imported.import_batch.id,
            company_id=COMPANY_ID,
        )

    assert customers[0].external_code == "C-01"
    assert products[0].sku == "P-01"
    assert orders[0].order_number == "SO-701"
    assert lines[0].ordered_qty == Decimal("10.5")
    assert lines[0].unit_price == Decimal("25.50")
    assert batches[0].checksum == imported.import_batch.checksum
    assert source_records[0].row_number == 2
    assert source_records[0].sheet_name == "Data"
    assert '"Order No":"SO-701"' in source_records[0].raw_payload


def test_identical_import_is_idempotent_even_with_a_later_import_timestamp(tmp_path):
    path = write_source(tmp_path)
    profile = make_profile()
    first = import_sales_orders(
        path,
        profile=profile,
        site_id=SITE_ID,
        header_row=1,
        imported_at=datetime(2026, 12, 13, 10, tzinfo=timezone.utc),
    )
    second = import_sales_orders(
        path,
        profile=profile,
        site_id=SITE_ID,
        header_row=1,
        imported_at=datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
    )

    assert first.import_batch.id == second.import_batch.id
    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        first_save = save_with_default_plan(store, first)
        second_save = save_with_default_plan(store, second)

        assert first_save.status == "saved"
        assert second_save.status == "already_imported"
        assert len(store.list_customers_for_company(COMPANY_ID)) == 1
        assert len(store.list_products_for_company(COMPANY_ID)) == 1
        assert len(store.list_sales_orders_for_company(COMPANY_ID)) == 1
        assert len(store.list_sales_order_lines_for_company(COMPANY_ID)) == 1
        assert len(store.list_import_batches_for_company(COMPANY_ID)) == 1


def test_same_source_can_be_imported_to_another_site_without_batch_id_collision(tmp_path):
    path = write_source(tmp_path)
    profile = make_profile()
    first = import_sales_orders(path, profile=profile, site_id=SITE_ID, header_row=1)
    second_site_id = UUID(int=4105)
    second = import_sales_orders(
        path,
        profile=profile,
        site_id=second_site_id,
        header_row=1,
    )

    assert first.import_batch.id != second.import_batch.id
    assert first.sales_orders[0].id != second.sales_orders[0].id

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        store.save_site(make_site(site_id=second_site_id, code="SECOND"))
        save_with_default_plan(store, first)
        second_save = save_with_default_plan(store, second)

        assert second_save.status == "saved"
        assert len(store.list_sales_orders_for_company(COMPANY_ID)) == 2
        assert len(store.list_import_batches_for_company(COMPANY_ID)) == 2


def test_changed_source_with_identical_business_values_adds_provenance_not_duplicates(tmp_path):
    original = make_import(tmp_path)
    changed_file = make_import(tmp_path, unused="additional source context")

    assert original.import_batch.checksum != changed_file.import_batch.checksum

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        save_with_default_plan(store, original)
        saved = save_with_default_plan(store, changed_file)

        assert saved.status == "saved"
        assert saved.inserted_customers == 0
        assert saved.inserted_products == 0
        assert saved.inserted_sales_orders == 0
        assert saved.inserted_sales_order_lines == 0
        assert saved.inserted_source_records == 1
        assert len(store.list_customers_for_company(COMPANY_ID)) == 1
        assert len(store.list_products_for_company(COMPANY_ID)) == 1
        assert len(store.list_sales_orders_for_company(COMPANY_ID)) == 1
        assert len(store.list_sales_order_lines_for_company(COMPANY_ID)) == 1
        assert len(store.list_import_batches_for_company(COMPANY_ID)) == 2


def test_changed_order_quantity_is_rejected_and_transaction_rolls_back(tmp_path):
    original = make_import(tmp_path, quantity="10.5")
    changed = make_import(tmp_path, quantity="12")

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        save_with_default_plan(store, original)

        with pytest.raises(OperationalStoreConflictError, match="sales_order_lines"):
            save_with_default_plan(store, changed)

        assert len(store.list_customers_for_company(COMPANY_ID)) == 1
        assert len(store.list_products_for_company(COMPANY_ID)) == 1
        assert len(store.list_sales_orders_for_company(COMPANY_ID)) == 1
        assert len(store.list_sales_order_lines_for_company(COMPANY_ID)) == 1
        assert len(store.list_import_batches_for_company(COMPANY_ID)) == 1
        assert store.list_sales_order_lines_for_company(COMPANY_ID)[0].ordered_qty == Decimal("10.5")


def test_failed_import_rolls_back_new_rows_inserted_before_later_conflict(tmp_path):
    original = make_import(tmp_path, quantity="10.5")
    changed_path = write_source(
        tmp_path,
        order_number="SO-702",
        sku="P-02",
        product_name="Valve",
    )
    with changed_path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "SO-701",
                "2026-12-10",
                "2026-12-20",
                "Open",
                "TRY",
                "C-01",
                "Adana Makine",
                "P-01",
                "Pump",
                "finished_good",
                "EA",
                "12",
                "EA",
                "1",
                "25.50",
            )
        )
    changed = import_sales_orders(
        changed_path,
        profile=make_profile(),
        site_id=SITE_ID,
        header_row=1,
        imported_at=datetime(2026, 12, 13, 10, tzinfo=timezone.utc),
    )

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        save_with_default_plan(store, original)

        with pytest.raises(OperationalStoreConflictError, match="sales_order_lines"):
            save_with_default_plan(store, changed)

        assert [product.sku for product in store.list_products_for_company(COMPANY_ID)] == ["P-01"]
        assert [order.order_number for order in store.list_sales_orders_for_company(COMPANY_ID)] == ["SO-701"]
        assert len(store.list_sales_order_lines_for_company(COMPANY_ID)) == 1
        assert len(store.list_import_batches_for_company(COMPANY_ID)) == 1


def test_explicit_customer_link_keeps_existing_master_data_unchanged(tmp_path):
    original = make_import(tmp_path, customer_name="Adana Makine")
    changed = make_import(tmp_path, customer_name="Different Customer")

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        save_with_default_plan(store, original)
        saved = save_with_default_plan(store, changed)

        assert saved.status == "saved"
        assert store.list_customers_for_company(COMPANY_ID)[0].name == "Adana Makine"
        assert len(store.list_import_batches_for_company(COMPANY_ID)) == 2


def test_explicit_product_link_keeps_existing_master_data_unchanged(tmp_path):
    original = make_import(tmp_path, product_name="Pump")
    changed = make_import(tmp_path, product_name="Valve")

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        save_with_default_plan(store, original)
        saved = save_with_default_plan(store, changed)

        assert saved.status == "saved"
        assert store.list_products_for_company(COMPANY_ID)[0].name == "Pump"
        assert len(store.list_import_batches_for_company(COMPANY_ID)) == 2


def test_import_requires_company_and_site_to_be_previously_saved(tmp_path):
    imported = make_import(tmp_path)

    with OperationalStore(tmp_path / "operational.db") as store:
        with pytest.raises(OperationalStoreIntegrityError, match="Save the company"):
            save_with_default_plan(store, imported)

        store.save_company(make_company())
        with pytest.raises(OperationalStoreIntegrityError, match="selected site"):
            save_with_default_plan(store, imported)

        assert store.list_import_batches_for_company(COMPANY_ID) == ()


def test_import_rejects_site_owned_by_another_company(tmp_path):
    imported = make_import(tmp_path)

    with OperationalStore(tmp_path / "operational.db") as store:
        store.save_company(make_company())
        store.save_company(make_company(OTHER_COMPANY_ID))
        store.save_site(make_site(OTHER_COMPANY_ID, OTHER_SITE_ID, "OTHER"))

        with pytest.raises(OperationalStoreIntegrityError, match="selected site"):
            save_with_default_plan(store, imported)

        assert store.list_import_batches_for_company(COMPANY_ID) == ()


def test_import_rejects_records_from_another_company_before_writing(tmp_path):
    imported = make_import(tmp_path)
    mismatched_customer = replace(
        imported.customers[0],
        company_id=OTHER_COMPANY_ID,
    )
    malformed = replace(imported, customers=(mismatched_customer,))

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        empty_plan = MasterResolutionPlan(COMPANY_ID, (), ())
        with pytest.raises(OperationalStoreIntegrityError, match="batch company"):
            store.save_import(malformed, resolution_plan=empty_plan)

        assert store.list_import_batches_for_company(COMPANY_ID) == ()
        assert store.list_customers_for_company(COMPANY_ID) == ()


def test_rejected_import_cannot_be_persisted(tmp_path):
    rejected = make_import(tmp_path, quantity="0")

    assert rejected.is_valid is False
    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        empty_plan = MasterResolutionPlan(COMPANY_ID, (), ())
        with pytest.raises(OperationalStoreIntegrityError, match="Only validated"):
            store.save_import(rejected, resolution_plan=empty_plan)

        assert store.list_import_batches_for_company(COMPANY_ID) == ()


def test_company_queries_do_not_expose_another_company_records(tmp_path):
    imported = make_import(tmp_path)

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        store.save_company(make_company(OTHER_COMPANY_ID))
        store.save_site(make_site(OTHER_COMPANY_ID, OTHER_SITE_ID, "OTHER"))
        save_with_default_plan(store, imported)

        assert len(store.list_customers_for_company(COMPANY_ID)) == 1
        assert store.list_customers_for_company(OTHER_COMPANY_ID) == ()
        assert store.list_sales_orders_for_company(OTHER_COMPANY_ID) == ()
        assert store.list_sales_order_lines_for_company(OTHER_COMPANY_ID) == ()


def test_mapping_profiles_and_operational_records_can_share_one_database(tmp_path):
    database = tmp_path / "innertech.db"
    profile = make_profile()

    with MappingProfileStore(database) as profile_store:
        profile_store.save(profile)

    with OperationalStore(database) as operational_store:
        prepare_store(operational_store)
        imported = make_import(tmp_path, profile=profile)
        save_with_default_plan(operational_store, imported)

    with MappingProfileStore(database) as reopened_profiles:
        restored = reopened_profiles.get_by_id(
            profile.id,
            company_id=COMPANY_ID,
        )

    assert restored == profile


def test_store_rejects_access_after_close(tmp_path):
    store = OperationalStore(tmp_path / "operational.db")
    store.close()

    with pytest.raises(RuntimeError, match="OperationalStore is closed"):
        store.list_customers_for_company(COMPANY_ID)


def test_context_manager_closes_the_store(tmp_path):
    with OperationalStore(tmp_path / "operational.db") as store:
        store.save_company(make_company())

    with pytest.raises(RuntimeError, match="OperationalStore is closed"):
        store.list_customers_for_company(COMPANY_ID)

def test_explicit_master_links_apply_to_orders_and_persist_aliases(tmp_path):
    initial = make_import(tmp_path)
    incoming = make_import(
        tmp_path,
        customer_code="C-ALT",
        sku="P-ALT",
        order_number="SO-702",
    )

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        save_with_default_plan(store, initial)

        preview = store.preview_master_resolution(incoming)
        customer_candidate = preview.customers[0].candidates[0]
        product_candidate = preview.products[0].candidates[0]
        plan = build_master_resolution_plan(
            preview,
            (
                MasterResolutionChoice(
                    "customer",
                    preview.customers[0].incoming_id,
                    "link_existing",
                    customer_candidate.existing_id,
                ),
                MasterResolutionChoice(
                    "product",
                    preview.products[0].incoming_id,
                    "link_existing",
                    product_candidate.existing_id,
                ),
            ),
        )

        saved = store.save_import(incoming, resolution_plan=plan)

        assert saved.status == "saved"
        assert saved.inserted_customers == 0
        assert saved.inserted_products == 0
        assert store.list_customers_for_company(COMPANY_ID) == initial.customers
        assert store.list_products_for_company(COMPANY_ID) == initial.products
        assert store.list_customer_aliases_for_company(COMPANY_ID) == {
            initial.customers[0].id: ("C-ALT",)
        }
        assert store.list_product_aliases_for_company(COMPANY_ID) == {
            initial.products[0].id: ("P-ALT",)
        }

        order_row = store._connection.execute(
            "SELECT customer_id FROM sales_orders WHERE order_number = 'SO-702'"
        ).fetchone()
        line_row = store._connection.execute(
            """
            SELECT line.product_id
            FROM sales_order_lines AS line
            JOIN sales_orders AS orders ON orders.id = line.sales_order_id
            WHERE orders.order_number = 'SO-702'
            """
        ).fetchone()
        decisions = store._connection.execute(
            """
            SELECT entity_type, resolution_action, resolved_entity_id
            FROM import_master_resolutions
            WHERE import_batch_id = ?
            ORDER BY entity_type
            """,
            (str(incoming.import_batch.id),),
        ).fetchall()

        assert order_row["customer_id"] == str(initial.customers[0].id)
        assert line_row["product_id"] == str(initial.products[0].id)
        assert [row["resolution_action"] for row in decisions] == [
            "link_existing",
            "link_existing",
        ]
        audit = store.list_master_resolutions_for_batch(
            incoming.import_batch.id,
            company_id=COMPANY_ID,
        )
        assert len(audit) == 2
        assert {item.resolved_entity_id for item in audit} == {
            initial.customers[0].id,
            initial.products[0].id,
        }


def test_persisted_aliases_are_suggested_on_later_imports(tmp_path):
    initial = make_import(tmp_path)
    aliased_import = make_import(
        tmp_path,
        customer_code="C-ALT",
        sku="P-ALT",
        order_number="SO-702",
    )
    later_import = make_import(
        tmp_path,
        customer_code="C-ALT",
        sku="P-ALT",
        order_number="SO-703",
    )

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        save_with_default_plan(store, initial)

        preview = store.preview_master_resolution(aliased_import)
        plan = build_master_resolution_plan(
            preview,
            (
                MasterResolutionChoice(
                    "customer",
                    preview.customers[0].incoming_id,
                    "link_existing",
                    initial.customers[0].id,
                ),
                MasterResolutionChoice(
                    "product",
                    preview.products[0].incoming_id,
                    "link_existing",
                    initial.products[0].id,
                ),
            ),
        )
        store.save_import(aliased_import, resolution_plan=plan)

        later_preview = store.preview_master_resolution(later_import)

        assert "external_code_alias_match" in later_preview.customers[0].candidates[0].match_reasons
        assert "sku_alias_match" in later_preview.products[0].candidates[0].match_reasons
        assert later_preview.customers[0].candidates[0].existing_id == initial.customers[0].id
        assert later_preview.products[0].candidates[0].existing_id == initial.products[0].id

        later_plan = build_master_resolution_plan(
            later_preview,
            (
                MasterResolutionChoice(
                    "customer",
                    later_preview.customers[0].incoming_id,
                    "link_existing",
                    initial.customers[0].id,
                ),
                MasterResolutionChoice(
                    "product",
                    later_preview.products[0].incoming_id,
                    "link_existing",
                    initial.products[0].id,
                ),
            ),
        )
        saved = store.save_import(later_import, resolution_plan=later_plan)

        assert saved.status == "saved"
        assert len(store.list_customers_for_company(COMPANY_ID)) == 1
        assert len(store.list_products_for_company(COMPANY_ID)) == 1
        assert len(store.list_sales_orders_for_company(COMPANY_ID)) == 3


def test_reimport_requires_the_same_resolved_master_targets(tmp_path):
    original = make_import(tmp_path)
    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        first_save = save_with_default_plan(store, original)
        assert first_save.status == "saved"

        preview = store.preview_master_resolution(original)
        different_customer = Customer(
            id=UUID(int=5199),
            company_id=COMPANY_ID,
            external_code="C-OTHER",
            name="Adana Makine",
        )
        with store._connection:
            store._insert_or_verify(
                "customers",
                {
                    "id": str(different_customer.id),
                    "company_id": str(different_customer.company_id),
                    "external_code": different_customer.external_code,
                    "external_code_key": store._key(different_customer.external_code),
                    "name": different_customer.name,
                    "active": int(different_customer.active),
                },
            )
        changed_preview = store.preview_master_resolution(original)
        customer_choice = MasterResolutionChoice(
            "customer",
            changed_preview.customers[0].incoming_id,
            "link_existing",
            different_customer.id,
        )
        product_choice = MasterResolutionChoice(
            "product",
            changed_preview.products[0].incoming_id,
            "link_existing",
            original.products[0].id,
        )
        changed_plan = build_master_resolution_plan(
            changed_preview,
            (customer_choice, product_choice),
        )

        with pytest.raises(OperationalStoreConflictError, match="different master-resolution targets"):
            store.save_import(original, resolution_plan=changed_plan)

def test_legacy_import_without_resolution_audit_is_verified_and_backfilled(tmp_path):
    imported = make_import(tmp_path)

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        first = save_with_default_plan(store, imported)
        assert first.status == "saved"

        with store._connection:
            store._connection.execute(
                "DELETE FROM import_master_resolutions WHERE import_batch_id = ?",
                (str(imported.import_batch.id),),
            )

        repeated = save_with_default_plan(store, imported)
        audit = store.list_master_resolutions_for_batch(
            imported.import_batch.id,
            company_id=COMPANY_ID,
        )

        assert repeated.status == "already_imported"
        assert len(audit) == 2
        assert {item.resolved_entity_id for item in audit} == {
            imported.customers[0].id,
            imported.products[0].id,
        }


def test_store_builds_read_only_master_resolution_preview_from_persisted_masters(tmp_path):
    existing_import = make_import(tmp_path)
    incoming_import = make_import(
        tmp_path,
        customer_code="C-ALIAS",
        sku="P-ALIAS",
    )

    with OperationalStore(tmp_path / "operational.db") as store:
        prepare_store(store)
        save_with_default_plan(store, existing_import)

        preview = store.preview_master_resolution(incoming_import)

        assert preview.company_id == COMPANY_ID
        assert preview.customers[0].status == "review_required"
        assert preview.customers[0].candidates[0].existing_id == existing_import.customers[0].id
        assert preview.customers[0].candidates[0].match_reasons == ("name_match",)
        assert preview.products[0].status == "review_required"
        assert preview.products[0].candidates[0].existing_id == existing_import.products[0].id
        assert preview.products[0].candidates[0].match_reasons == ("product_identity_match",)

        # A preview must not mutate canonical records or create an import batch.
        assert len(store.list_customers_for_company(COMPANY_ID)) == 1
        assert len(store.list_products_for_company(COMPANY_ID)) == 1
        assert len(store.list_import_batches_for_company(COMPANY_ID)) == 1

