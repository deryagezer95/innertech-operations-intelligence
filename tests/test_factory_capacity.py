from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest

from factory_analysis import analyze_factory, load_factory_analysis_input
from factory_dataset_adapter import load_factory_dataset
from factory_dataset_store import FactoryDatasetStore
from scripts.generate_demo_factory import generate_demo_factory


REFERENCE_DATE = date(2026, 12, 13)
CHECKSUM = "sha256:factory-capacity-test-v1"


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


def _finding(report, code, day):
    return next(
        item for item in report.capacity_findings
        if item.work_center_code == code and item.day == day
    )


def test_capacity_subtracts_machine_downtime_without_stopping_the_whole_center(tmp_path):
    dataset, data = _analysis_input(tmp_path)
    monday = date(2026, 12, 14)

    report = analyze_factory(data, planning_start=monday, horizon_days=1)
    cnc = _finding(report, "020", monday)

    assert cnc.active_machine_count == 2
    assert cnc.scheduled_minutes == Decimal("1080")
    assert cnc.closure_minutes == Decimal("0")
    assert cnc.downtime_minutes == Decimal("360")
    assert cnc.available_minutes == Decimal("720")
    downtime_id = next(
        event.id for event in data.downtime_events
        if event.machine_id is not None
    )
    assert downtime_id in cnc.evidence_downtime_ids
    assert "not a confirmed bottleneck" in cnc.explanation
    assert dataset.companies[0].id == data.company_id


def test_overdue_incomplete_operations_are_reallocated_to_forward_capacity(tmp_path):
    _dataset, data = _analysis_input(tmp_path)
    monday = date(2026, 12, 14)

    report = analyze_factory(data, planning_start=monday, horizon_days=1)
    cnc = _finding(report, "020", monday)
    routes = {route.id: route for route in data.routing_operations}
    overdue = [
        operation
        for operation in data.work_order_operations
        if operation.work_center_id == cnc.work_center_id
        and operation.planned_finish is not None
        and operation.planned_finish.date() < monday
        and operation.planned_qty > operation.completed_qty
        and operation.status.casefold() not in {"completed", "done", "closed"}
    ]
    expected_minutes = sum(
        (
            routes[operation.routing_operation_id].cycle_time_seconds
            * (operation.planned_qty - operation.completed_qty)
            + (
                routes[operation.routing_operation_id].setup_time_seconds
                if operation.actual_start is None
                else Decimal("0")
            )
        )
        / Decimal("60")
        for operation in overdue
    )

    assert overdue
    assert cnc.planned_load_minutes == expected_minutes
    assert {item.id for item in overdue}.issubset(set(cnc.evidence_operation_ids))
    assert any(
        warning.code == "overdue_operation_backlog_estimated"
        for warning in report.coverage_warnings
    )


def test_calendar_closure_removes_the_full_shift_capacity(tmp_path):
    _dataset, data = _analysis_input(tmp_path)
    friday = date(2026, 12, 18)

    report = analyze_factory(data, planning_start=friday, horizon_days=1)
    laser = _finding(report, "010", friday)

    assert laser.scheduled_minutes == Decimal("540")
    assert laser.closure_minutes == Decimal("540")
    assert laser.downtime_minutes == Decimal("0")
    assert laser.available_minutes == Decimal("0")
    assert laser.status == "no_scheduled_capacity"


def test_remaining_quantity_and_routing_standard_create_daily_load(tmp_path):
    _dataset, data = _analysis_input(tmp_path)
    tuesday = date(2026, 12, 15)

    report = analyze_factory(data, planning_start=tuesday, horizon_days=1)
    cnc = _finding(report, "020", tuesday)
    expected_minutes = Decimal("4360") / Decimal("60")
    routes = {route.id: route for route in data.routing_operations}
    overdue_cnc = [
        operation
        for operation in data.work_order_operations
        if operation.work_center_id == cnc.work_center_id
        and operation.planned_finish is not None
        and operation.planned_finish.date() < tuesday
        and operation.planned_qty > operation.completed_qty
        and operation.status.casefold() not in {"completed", "done", "closed"}
    ]
    backlog_minutes = sum(
        (
            routes[operation.routing_operation_id].cycle_time_seconds
            * (operation.planned_qty - operation.completed_qty)
            + (
                routes[operation.routing_operation_id].setup_time_seconds
                if operation.actual_start is None
                else Decimal("0")
            )
        )
        / Decimal("60")
        for operation in overdue_cnc
    )
    expected_minutes += backlog_minutes

    assert abs(cnc.planned_load_minutes - expected_minutes) < Decimal("0.0001")
    assert {item.id for item in overdue_cnc}.issubset(set(cnc.evidence_operation_ids))
    assert cnc.evidence_operation_ids
    assert cnc.utilization_percent is not None
    assert cnc.status == "within_capacity"


def test_started_operation_does_not_count_setup_time_again(tmp_path):
    _dataset, data = _analysis_input(tmp_path)
    target = next(
        item for item in data.work_order_operations
        if item.sequence == 20
        and item.planned_start is not None
        and item.planned_start.date() == date(2026, 12, 15)
    )
    started = replace(target, actual_start=target.planned_start)
    operations = tuple(
        started if item.id == target.id else item
        for item in data.work_order_operations
    )
    started_data = replace(data, work_order_operations=operations)

    report = analyze_factory(
        started_data,
        planning_start=date(2026, 12, 15),
        horizon_days=1,
    )
    cnc = _finding(report, "020", date(2026, 12, 15))
    routes = {route.id: route for route in started_data.routing_operations}
    overdue_cnc = [
        operation
        for operation in started_data.work_order_operations
        if operation.work_center_id == cnc.work_center_id
        and operation.planned_finish is not None
        and operation.planned_finish.date() < date(2026, 12, 15)
        and operation.planned_qty > operation.completed_qty
        and operation.status.casefold() not in {"completed", "done", "closed"}
    ]
    backlog_minutes = sum(
        (
            routes[operation.routing_operation_id].cycle_time_seconds
            * (operation.planned_qty - operation.completed_qty)
            + (
                routes[operation.routing_operation_id].setup_time_seconds
                if operation.actual_start is None
                else Decimal("0")
            )
        )
        / Decimal("60")
        for operation in overdue_cnc
    )

    assert cnc.planned_load_minutes == backlog_minutes + Decimal("3360") / Decimal("60")


def test_duplicate_overlapping_downtime_for_one_machine_is_not_double_counted(tmp_path):
    _dataset, data = _analysis_input(tmp_path)
    original = next(event for event in data.downtime_events if event.machine_id is not None)
    duplicate = replace(original, id=UUID(int=99112233))
    duplicated_data = replace(
        data, downtime_events=(*data.downtime_events, duplicate)
    )

    report = analyze_factory(
        duplicated_data,
        planning_start=date(2026, 12, 14),
        horizon_days=1,
    )
    cnc = _finding(report, "020", date(2026, 12, 14))

    assert cnc.downtime_minutes == Decimal("360")
    assert len(cnc.evidence_downtime_ids) == 2


def test_missing_operation_schedule_is_reported_and_not_assigned_to_a_day(tmp_path):
    _dataset, data = _analysis_input(tmp_path)
    target = next(
        item for item in data.work_order_operations
        if item.sequence == 20
        and item.planned_start is not None
        and item.planned_start.date() == date(2026, 12, 15)
    )
    unscheduled = replace(target, planned_finish=None)
    operations = tuple(
        unscheduled if item.id == target.id else item
        for item in data.work_order_operations
    )
    report = analyze_factory(
        replace(data, work_order_operations=operations),
        planning_start=date(2026, 12, 15),
        horizon_days=1,
    )

    assert any(
        warning.code == "missing_operation_schedule"
        and warning.entity_id == target.id
        for warning in report.coverage_warnings
    )
    cnc = _finding(report, "020", date(2026, 12, 15))
    assert target.id not in cnc.evidence_operation_ids


def test_missing_calendar_returns_insufficient_data_instead_of_zero_capacity(tmp_path):
    _dataset, data = _analysis_input(tmp_path)
    report = analyze_factory(
        replace(data, work_calendars=()),
        planning_start=REFERENCE_DATE,
        horizon_days=1,
    )

    assert any(
        warning.code == "missing_work_calendar"
        for warning in report.coverage_warnings
    )
    assert report.capacity_findings
    assert all(
        item.status == "insufficient_data"
        and item.available_minutes is None
        for item in report.capacity_findings
    )


def test_weekend_without_a_shift_is_not_reported_as_free_capacity(tmp_path):
    _dataset, data = _analysis_input(tmp_path)
    saturday = date(2026, 12, 19)

    report = analyze_factory(data, planning_start=saturday, horizon_days=1)
    laser = _finding(report, "010", saturday)

    assert laser.scheduled_minutes == Decimal("0")
    assert laser.available_minutes == Decimal("0")
    assert laser.status == "no_scheduled_capacity"
    assert laser.utilization_percent is None


def test_capacity_horizon_is_bounded_and_validated(tmp_path):
    _dataset, data = _analysis_input(tmp_path)

    with pytest.raises(ValueError, match="between 1 and 90"):
        analyze_factory(data, horizon_days=0)
    with pytest.raises(ValueError, match="between 1 and 90"):
        analyze_factory(data, horizon_days=91)
