from dataclasses import replace
from datetime import date

from factory_analysis import analyze_factory, load_factory_analysis_input
from factory_dataset_adapter import load_factory_dataset
from factory_dataset_store import FactoryDatasetStore
from order_risk_engine import analyze_order_risk
from scripts.generate_demo_factory import generate_demo_factory


REFERENCE_DATE = date(2026, 12, 13)
CHECKSUM = "sha256:order-risk-test-v1"


def _analysis_input(tmp_path):
    workbook = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)
    dataset = load_factory_dataset(str(workbook))
    database = tmp_path / "operations.db"
    with FactoryDatasetStore(database) as store:
        store.save_factory_dataset(dataset, source_checksum=CHECKSUM)
    with FactoryDatasetStore(database) as store:
        data = load_factory_analysis_input(
            store, dataset.companies[0].id, REFERENCE_DATE
        )
    return dataset, data


def _order(report, order_number):
    return next(
        item for item in report.order_risk_findings
        if item.order_number == order_number
    )


def test_order_risk_aggregates_blocked_overdue_and_missed_delivery_signals(tmp_path):
    _dataset, data = _analysis_input(tmp_path)

    report = analyze_factory(data)
    risk = _order(report, "ORD-26004")

    assert risk.risk_level == "high"
    assert risk.linked_production_numbers == ("MO-26004",)
    assert risk.blocked_operation_count == 1
    assert risk.overdue_operation_count == 3
    assert any("requested delivery date" in reason for reason in risk.risk_reasons)
    assert any("Explicitly blocked" in reason for reason in risk.risk_reasons)
    assert "Investigate and resolve the recorded blocker before releasing downstream work." in risk.recommended_actions
    assert risk.sales_order_id in risk.evidence_record_ids


def test_shared_material_shortage_is_reported_as_exposure_not_order_allocation(tmp_path):
    _dataset, data = _analysis_input(tmp_path)

    risk = _order(analyze_factory(data), "ORD-26005")

    assert risk.risk_level == "medium"
    assert risk.material_shortage_exposures == ("RM-AL-6061",)
    assert any("shared exposure" in reason for reason in risk.risk_reasons)
    assert any("verify this order's impact" in action for action in risk.recommended_actions)
    assert risk.overdue_operation_count == 0
    assert risk.blocked_operation_count == 0


def test_order_without_production_demand_link_is_insufficient_data(tmp_path):
    _dataset, data = _analysis_input(tmp_path)
    target_order = next(
        item for item in data.sales_orders if item.order_number == "ORD-26005"
    )
    target_line_ids = {
        item.id
        for item in data.sales_order_lines
        if item.sales_order_id == target_order.id
    }
    unlinked = replace(
        data,
        production_order_demands=tuple(
            item
            for item in data.production_order_demands
            if item.sales_order_line_id not in target_line_ids
        ),
    )

    risk = _order(analyze_factory(unlinked), "ORD-26005")

    assert risk.risk_level == "insufficient_data"
    assert risk.linked_production_numbers == ()
    assert any("No valid production-order demand link" in reason for reason in risk.risk_reasons)
    assert any("Link the sales-order line" in action for action in risk.recommended_actions)


def test_overloaded_capacity_signal_is_linked_to_the_impacted_order(tmp_path):
    _dataset, data = _analysis_input(tmp_path)
    base = analyze_factory(data)
    target_order = next(
        item for item in data.sales_orders if item.order_number == "ORD-26005"
    )
    target_line_ids = {
        item.id
        for item in data.sales_order_lines
        if item.sales_order_id == target_order.id
    }
    target_production_ids = {
        demand.production_order_id
        for demand in data.production_order_demands
        if demand.sales_order_line_id in target_line_ids
    }
    target_operation_ids = {
        item.id
        for item in data.work_order_operations
        if item.production_order_id in target_production_ids
    }
    chosen = next(
        item for item in base.capacity_findings
        if item.evidence_operation_ids
        and set(item.evidence_operation_ids).intersection(target_operation_ids)
    )
    overloaded = replace(
        chosen,
        status="overloaded",
        evidence_operation_ids=tuple(target_operation_ids),
    )
    capacity = tuple(
        overloaded if item is chosen else item
        for item in base.capacity_findings
    )

    risks = analyze_order_risk(
        data,
        production_findings=base.production_findings,
        material_findings=base.material_findings,
        capacity_findings=capacity,
    )
    risk = next(item for item in risks if item.order_number == "ORD-26005")

    assert risk.risk_level == "high"
    assert chosen.day in risk.overloaded_capacity_days
    assert any("overloaded work-center estimate" in reason for reason in risk.risk_reasons)
