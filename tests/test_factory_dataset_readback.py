from datetime import date
from uuid import UUID

from factory_dataset_store import FactoryDatasetStore
from scripts.generate_demo_factory import generate_demo_factory


REFERENCE_DATE = date(2026, 12, 13)
CHECKSUM = "sha256:factory-readback-v1"


def _database_with_factory(tmp_path):
    workbook = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)
    dataset_store_path = tmp_path / "operations.db"
    from factory_dataset_adapter import load_factory_dataset

    dataset = load_factory_dataset(str(workbook))
    with FactoryDatasetStore(dataset_store_path) as store:
        saved = store.save_factory_dataset(dataset, source_checksum=CHECKSUM)
    return dataset, dataset_store_path, saved


def test_reads_production_and_capacity_records_after_database_reopen(tmp_path):
    dataset, database, _saved = _database_with_factory(tmp_path)
    company_id = dataset.companies[0].id

    with FactoryDatasetStore(database) as store:
        production = store.list_production_orders_for_company(company_id)
        centers = store.list_work_centers_for_company(company_id)
        machines = store.list_machines_for_company(company_id)
        routings = store.list_routings_for_company(company_id)
        routing_ops = store.list_routing_operations_for_company(company_id)
        work_ops = store.list_work_order_operations_for_company(company_id)
        downtime = store.list_downtime_events_for_company(company_id)
        calendars = store.list_work_calendars_for_company(company_id)
        shifts = store.list_shifts_for_company(company_id)
        exceptions = store.list_calendar_exceptions_for_company(company_id)

    assert len(production) == 5
    assert len(centers) == 4
    assert len(machines) == 5
    assert len(routings) == 4
    assert len(routing_ops) == 15
    assert len(work_ops) == 19
    assert len(downtime) == 2
    assert len(calendars) == 1
    assert len(shifts) == 5
    assert len(exceptions) == 1
    assert calendars[0].timezone == "Europe/Istanbul"
    assert all(item.work_calendar_id == calendars[0].id for item in shifts)
    assert exceptions[0].exception_type == "planned_closure"
    assert all(item.company_id == company_id for item in production)
    assert all(item.site_id == centers[0].site_id for item in centers)
    assert any(item.status == "blocked" for item in work_ops)
    assert any(item.downtime_type == "unplanned_breakdown" for item in downtime)
    assert all(item.start_at.tzinfo is not None for item in downtime)


def test_reads_material_and_procurement_records_after_database_reopen(tmp_path):
    dataset, database, _saved = _database_with_factory(tmp_path)
    company_id = dataset.companies[0].id

    with FactoryDatasetStore(database) as store:
        materials = store.list_materials_for_company(company_id)
        requirements = store.list_material_requirements_for_company(company_id)
        balances = store.list_inventory_balances_for_company(company_id)
        suppliers = store.list_suppliers_for_company(company_id)
        purchase_orders = store.list_purchase_orders_for_company(company_id)
        purchase_lines = store.list_purchase_order_lines_for_company(company_id)

    assert len(materials) == 4
    assert len(requirements) == 13
    assert len(balances) == 4
    assert len(suppliers) == 3
    assert len(purchase_orders) == 4
    assert len(purchase_lines) == 4
    assert all(item.required_qty > 0 for item in requirements)
    assert all(item.available_qty == item.on_hand_qty - item.reserved_qty for item in balances)
    aluminium = next(item for item in materials if item.material_code == "RM-AL-6061")
    aluminium_balance = next(item for item in balances if item.material_id == aluminium.id)
    assert aluminium_balance.on_hand_qty > 0
    assert any(item.promised_date is not None for item in purchase_lines)


def test_readback_apis_return_no_rows_for_another_company_id(tmp_path):
    dataset, database, _saved = _database_with_factory(tmp_path)
    unknown_company = UUID(int=888888888)

    with FactoryDatasetStore(database) as store:
        assert store.list_production_orders_for_company(unknown_company) == ()
        assert store.list_work_centers_for_company(unknown_company) == ()
        assert store.list_machines_for_company(unknown_company) == ()
        assert store.list_work_order_operations_for_company(unknown_company) == ()
        assert store.list_work_calendars_for_company(unknown_company) == ()
        assert store.list_shifts_for_company(unknown_company) == ()
        assert store.list_calendar_exceptions_for_company(unknown_company) == ()
        assert store.list_materials_for_company(unknown_company) == ()
        assert store.list_material_requirements_for_company(unknown_company) == ()
        assert store.list_inventory_balances_for_company(unknown_company) == ()
        assert store.list_suppliers_for_company(unknown_company) == ()
        assert store.list_purchase_orders_for_company(unknown_company) == ()
        assert store.list_purchase_order_lines_for_company(unknown_company) == ()


def test_readback_preserves_stable_ids_and_decimal_values(tmp_path):
    dataset, database, _saved = _database_with_factory(tmp_path)
    company_id = dataset.companies[0].id
    expected_production = dataset.production_orders[0]
    expected_requirement = dataset.material_requirements[0]

    with FactoryDatasetStore(database) as store:
        production = next(
            item for item in store.list_production_orders_for_company(company_id)
            if item.id == expected_production.id
        )
        requirement = next(
            item for item in store.list_material_requirements_for_company(company_id)
            if item.id == expected_requirement.id
        )

    assert production == expected_production
    assert requirement == expected_requirement