from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID

from factory_analysis import (
    analyze_factory,
    analyze_material_availability,
    load_factory_analysis_input,
)
from factory_dataset_adapter import load_factory_dataset
from factory_dataset_store import FactoryDatasetStore
from scripts.generate_demo_factory import generate_demo_factory


REFERENCE_DATE = date(2026, 12, 13)
CHECKSUM = "sha256:factory-analysis-test-v1"


def _analysis_input(tmp_path):
    workbook = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)
    dataset = load_factory_dataset(str(workbook))
    database = tmp_path / "operations.db"
    with FactoryDatasetStore(database) as store:
        store.save_factory_dataset(dataset, source_checksum=CHECKSUM)
    with FactoryDatasetStore(database) as store:
        analysis_input = load_factory_analysis_input(
            store,
            dataset.companies[0].id,
            REFERENCE_DATE,
        )
    return dataset, analysis_input


def test_analysis_loads_persisted_records_and_finds_blocked_production_step(tmp_path):
    dataset, analysis_input = _analysis_input(tmp_path)

    report = analyze_factory(analysis_input)

    blocked = [
        item for item in report.production_findings
        if item.finding_type == "blocked_operation"
    ]
    assert len(blocked) == 1
    finding = blocked[0]
    assert finding.production_number == "MO-26004"
    assert finding.operation_code == "MILL"
    assert finding.work_center_code == "020"
    assert finding.machine_code == "CNC-01"
    assert finding.linked_order_numbers == ("ORD-26004",)
    assert finding.remaining_qty == Decimal("30")
    assert finding.production_order_id in {item.id for item in dataset.production_orders}
    assert "does not establish the underlying root cause" in finding.explanation


def test_production_flow_finds_overdue_operations_and_queued_successors(tmp_path):
    _dataset, analysis_input = _analysis_input(tmp_path)

    report = analyze_factory(analysis_input)

    overdue = [
        item for item in report.production_findings
        if item.finding_type == "overdue_incomplete_operation"
    ]
    queued = [
        item for item in report.production_findings
        if item.finding_type == "queued_behind_incomplete_predecessor"
    ]

    assert report.overdue_operation_count >= 3
    assert any(item.production_number == "MO-26004" for item in overdue)
    assert len(queued) >= 2
    blocked_ids = {
        item.work_order_operation_id
        for item in report.production_findings
        if item.finding_type == "blocked_operation"
    }
    assert any(item.blocking_operation_id in blocked_ids for item in queued)


def test_material_analysis_quantifies_current_unreserved_stock_gaps(tmp_path):
    _dataset, analysis_input = _analysis_input(tmp_path)

    report = analyze_factory(analysis_input)
    findings = {item.material_code: item for item in report.material_findings}

    aluminium = findings["RM-AL-6061"]
    steel = findings["RM-ST-304"]
    fasteners = findings["RM-FST-M8"]
    coating = findings["RM-COAT-BLK"]

    assert aluminium.status == "shortage"
    assert aluminium.required_qty == Decimal("270.3")
    assert aluminium.allocated_qty == Decimal("80")
    assert aluminium.unallocated_qty == Decimal("190.3")
    assert aluminium.available_qty == Decimal("20")
    assert aluminium.shortage_qty == Decimal("170.3")

    assert steel.status == "shortage"
    assert steel.unallocated_qty == Decimal("214")
    assert steel.available_qty == Decimal("100")
    assert steel.shortage_qty == Decimal("114")

    assert fasteners.status == "covered"
    assert fasteners.shortage_qty == Decimal("0")
    assert coating.status == "covered"
    assert coating.shortage_qty == Decimal("0")
    assert report.material_shortage_count == 2


def test_open_purchase_orders_are_shown_as_inbound_not_counted_as_stock(tmp_path):
    _dataset, analysis_input = _analysis_input(tmp_path)

    findings, warnings = analyze_material_availability(analysis_input)
    by_code = {item.material_code: item for item in findings}
    aluminium = by_code["RM-AL-6061"]
    steel = by_code["RM-ST-304"]

    assert aluminium.shortage_qty == Decimal("170.3")
    assert len(aluminium.inbound) == 1
    assert aluminium.inbound[0].purchase_order_number == "PUR-26001"
    assert aluminium.inbound[0].open_qty == Decimal("200")
    assert aluminium.inbound[0].late_for_earliest_need is True

    assert len(steel.inbound) == 1
    assert steel.inbound[0].purchase_order_number == "PUR-26002"
    assert steel.inbound[0].ordered_qty == Decimal("300")
    assert steel.inbound[0].received_qty == Decimal("100")
    assert steel.inbound[0].open_qty == Decimal("200")
    assert steel.inbound[0].late_for_earliest_need is True
    assert warnings == ()


def test_missing_inventory_snapshot_returns_insufficient_data_not_zero_stock(tmp_path):
    _dataset, analysis_input = _analysis_input(tmp_path)
    without_balances = replace(analysis_input, inventory_balances=())

    findings, warnings = analyze_material_availability(without_balances)
    aluminium = next(item for item in findings if item.material_code == "RM-AL-6061")

    assert aluminium.status == "insufficient_data"
    assert aluminium.available_qty is None
    assert aluminium.shortage_qty is None
    assert any(
        warning.code == "missing_inventory_snapshot"
        and warning.entity_id == aluminium.material_id
        for warning in warnings
    )


def test_mixed_material_units_block_shortage_calculation(tmp_path):
    _dataset, analysis_input = _analysis_input(tmp_path)
    target = next(
        item for item in analysis_input.material_requirements
        if item.material_id == next(
            material.id for material in analysis_input.materials
            if material.material_code == "RM-AL-6061"
        )
    )
    changed = replace(target, uom="piece")
    requirements = tuple(changed if item.id == target.id else item for item in analysis_input.material_requirements)
    mixed = replace(analysis_input, material_requirements=requirements)

    findings, warnings = analyze_material_availability(mixed)
    aluminium = next(item for item in findings if item.material_code == "RM-AL-6061")

    assert aluminium.status == "insufficient_data"
    assert aluminium.shortage_qty is None
    assert any(
        warning.code == "unit_mismatch"
        and warning.entity_id == aluminium.material_id
        for warning in warnings
    )


def test_analysis_scope_is_company_specific(tmp_path):
    _dataset, analysis_input = _analysis_input(tmp_path)
    unknown_company = UUID(int=123456789)
    empty_scope = replace(
        analysis_input,
        company_id=unknown_company,
        production_orders=(),
        production_order_demands=(),
        sales_orders=(),
        sales_order_lines=(),
        work_order_operations=(),
        routing_operations=(),
        work_centers=(),
        machines=(),
        downtime_events=(),
        materials=(),
        material_requirements=(),
        inventory_balances=(),
        suppliers=(),
        purchase_orders=(),
        purchase_order_lines=(),
        goods_receipts=(),
        goods_receipt_lines=(),
    )

    report = analyze_factory(empty_scope)

    assert report.company_id == unknown_company
    assert report.production_findings == ()
    assert report.material_findings == ()
    assert report.coverage_warnings == ()