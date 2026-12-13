from dataclasses import replace
from datetime import date
from uuid import UUID

from openpyxl import load_workbook
import pytest

from factory_dataset_adapter import load_factory_dataset
from factory_dataset_store import FactoryDatasetStore
from operational_store import OperationalStoreConflictError
from scripts.generate_demo_factory import generate_demo_factory


REFERENCE_DATE = date(2026, 12, 13)
CHECKSUM = "sha256:reference-factory-test-v1"


def _dataset(tmp_path):
    path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)
    return load_factory_dataset(str(path))


def test_persists_full_factory_dataset_and_source_lineage_atomically(tmp_path):
    dataset = _dataset(tmp_path)
    database = tmp_path / "operations.db"

    with FactoryDatasetStore(database) as store:
        result = store.save_factory_dataset(dataset, source_checksum=CHECKSUM)

        assert result.status == "saved"
        assert result.total_entities == 143
        assert result.inserted_entities == 143
        assert result.total_source_records == 154
        assert result.inserted_source_records == 154

        counts = store.count_factory_records(dataset.companies[0].id)
        assert counts["companies"] == 1
        assert counts["customers"] == 5
        assert counts["sales_orders"] == 5
        assert counts["production_orders"] == 5
        assert counts["work_order_operations"] == 19
        assert counts["materials"] == 4
        assert counts["purchase_orders"] == 4
        assert counts["goods_receipt_lines"] == 2
        assert counts["source_records"] == 154
        assert counts["source_record_entity_links"] == 143


def test_repeat_of_same_company_and_checksum_is_idempotent(tmp_path):
    dataset = _dataset(tmp_path)

    with FactoryDatasetStore(tmp_path / "operations.db") as store:
        first = store.save_factory_dataset(dataset, source_checksum=CHECKSUM)
        second = store.save_factory_dataset(dataset, source_checksum=CHECKSUM)

        assert first.status == "saved"
        assert second.status == "already_imported"
        assert second.import_batch_id == first.import_batch_id
        assert store.count_factory_records(dataset.companies[0].id)["source_records"] == 154


def test_source_rows_are_linked_to_their_typed_domain_records(tmp_path):
    dataset = _dataset(tmp_path)

    with FactoryDatasetStore(tmp_path / "operations.db") as store:
        saved = store.save_factory_dataset(dataset, source_checksum=CHECKSUM)
        links = store.list_factory_source_links(
            saved.import_batch_id,
            company_id=dataset.companies[0].id,
        )

        assert len(links) == 143
        assert any(link.entity_type == "sales_order" for link in links)
        assert any(link.entity_type == "production_order" for link in links)
        assert any(link.entity_type == "material_requirement" for link in links)
        assert any(link.entity_type == "purchase_order_line" for link in links)


def test_factory_records_survive_database_reopen(tmp_path):
    dataset = _dataset(tmp_path)
    database = tmp_path / "operations.db"

    with FactoryDatasetStore(database) as store:
        saved = store.save_factory_dataset(dataset, source_checksum=CHECKSUM)

    with FactoryDatasetStore(database) as reopened:
        counts = reopened.count_factory_records(dataset.companies[0].id)
        assert counts["sales_orders"] == 5
        assert counts["production_orders"] == 5
        assert counts["routing_operations"] == 15
        assert counts["inventory_balances"] == 4
        assert counts["source_records"] == 154
        assert reopened.list_factory_source_links(
            saved.import_batch_id,
            company_id=dataset.companies[0].id,
        )


def test_unique_master_conflict_rolls_back_the_entire_factory_import(tmp_path):
    dataset = _dataset(tmp_path)
    conflicting_suppliers = (
        dataset.suppliers[0],
        replace(dataset.suppliers[1], supplier_code=dataset.suppliers[0].supplier_code),
        *dataset.suppliers[2:],
    )
    invalid_dataset = replace(dataset, suppliers=conflicting_suppliers)

    with FactoryDatasetStore(tmp_path / "operations.db") as store:
        with pytest.raises(OperationalStoreConflictError):
            store.save_factory_dataset(invalid_dataset, source_checksum=CHECKSUM)

        counts = store.count_factory_records(dataset.companies[0].id)
        assert all(value == 0 for value in counts.values())


def test_changed_record_with_same_stable_identity_is_rejected_without_partial_write(tmp_path):
    dataset = _dataset(tmp_path)
    database = tmp_path / "operations.db"

    with FactoryDatasetStore(database) as store:
        store.save_factory_dataset(dataset, source_checksum=CHECKSUM)

    changed_customer = replace(dataset.customers[0], name="Changed customer name")
    changed_dataset = replace(
        dataset,
        customers=(changed_customer, *dataset.customers[1:]),
    )

    with FactoryDatasetStore(database) as store:
        with pytest.raises(OperationalStoreConflictError):
            store.save_factory_dataset(
                changed_dataset,
                source_checksum="sha256:changed-source-content",
            )
        counts = store.count_factory_records(dataset.companies[0].id)
        assert counts["customers"] == 5
        assert counts["source_records"] == 154


def test_database_rejects_a_dataset_without_a_single_company(tmp_path):
    dataset = _dataset(tmp_path)
    multi_company = replace(dataset, companies=(*dataset.companies, replace(dataset.companies[0], id=UUID(int=999999))))

    with FactoryDatasetStore(tmp_path / "operations.db") as store:
        with pytest.raises(Exception, match="exactly one company"):
            store.save_factory_dataset(
                multi_company,
                source_checksum="sha256:multi-company",
            )


def test_store_can_hash_validate_and_import_the_workbook_in_one_call(tmp_path):
    workbook_path = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)

    with FactoryDatasetStore(tmp_path / "operations.db") as store:
        first = store.save_factory_workbook(workbook_path)
        second = store.save_factory_workbook(workbook_path)

        assert first.status == "saved"
        assert second.status == "already_imported"
        assert first.import_batch_id == second.import_batch_id
        assert first.total_entities == 143
        assert first.total_source_records == 154
