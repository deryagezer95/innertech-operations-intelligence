"""Evidence-based work-center capacity analysis.

This module estimates load from routing standards and remaining operation quantity,
then compares it with calendar-adjusted capacity. It does not perform finite
scheduling, dispatch sequencing, or confirmed bottleneck diagnosis.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from domain_models import CalendarException, DowntimeEvent, Machine, Shift, WorkCalendar, WorkCenter
from factory_analysis import AnalysisCoverageWarning, CapacityDayFinding, _is_complete

if TYPE_CHECKING:
    from factory_analysis import FactoryAnalysisInput


_CLOSURE_TYPES = {
    "closed",
    "closure",
    "holiday",
    "non_working",
    "planned_closure",
    "plant_closure",
    "shutdown",
}


def _merge(
    intervals: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    valid = sorted((start, end) for start, end in intervals if end > start)
    merged: list[tuple[datetime, datetime]] = []
    for start, end in valid:
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    return merged


def _minutes(start: datetime, end: datetime) -> Decimal:
    delta = end - start
    seconds = (
        Decimal(delta.days * 86400 + delta.seconds)
        + Decimal(delta.microseconds) / Decimal("1000000")
    )
    return seconds / Decimal("60")


def _total_minutes(intervals: list[tuple[datetime, datetime]]) -> Decimal:
    return sum((_minutes(a, b) for a, b in _merge(intervals)), Decimal("0"))


def _subtract(
    base: list[tuple[datetime, datetime]],
    excluded: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    exclusions = _merge(excluded)
    result: list[tuple[datetime, datetime]] = []
    for start, end in _merge(base):
        cursor = start
        for blocked_start, blocked_end in exclusions:
            if blocked_end <= cursor:
                continue
            if blocked_start >= end:
                break
            if blocked_start > cursor:
                result.append((cursor, min(blocked_start, end)))
            cursor = max(cursor, blocked_end)
            if cursor >= end:
                break
        if cursor < end:
            result.append((cursor, end))
    return result


def _overlap_minutes(
    working: list[tuple[datetime, datetime]],
    events: list[tuple[datetime, datetime]],
) -> Decimal:
    return _total_minutes(working) - _total_minutes(_subtract(working, events))


def _split_by_day(
    start: datetime,
    end: datetime,
    timezone: ZoneInfo,
) -> dict[date, list[tuple[datetime, datetime]]]:
    parts: dict[date, list[tuple[datetime, datetime]]] = {}
    cursor = start.astimezone(timezone)
    finish = end.astimezone(timezone)
    while cursor < finish:
        midnight = datetime.combine(
            cursor.date() + timedelta(days=1), time.min, tzinfo=timezone
        )
        boundary = min(finish, midnight)
        parts.setdefault(cursor.date(), []).append((cursor, boundary))
        cursor = boundary
    return parts


def _shift_intervals(
    calendar: WorkCalendar,
    shifts: tuple[Shift, ...],
    first_day: date,
    last_day: date,
) -> dict[date, list[tuple[datetime, datetime]]]:
    timezone = ZoneInfo(calendar.timezone)
    result: dict[date, list[tuple[datetime, datetime]]] = {}
    shift_day = first_day - timedelta(days=1)
    while shift_day <= last_day:
        for shift in shifts:
            if shift.weekday != shift_day.weekday():
                continue
            if shift_day < shift.effective_from:
                continue
            if shift.effective_to is not None and shift_day > shift.effective_to:
                continue
            start = datetime.combine(shift_day, shift.start_local_time, tzinfo=timezone)
            finish_day = shift_day + (
                timedelta(days=1) if shift.ends_next_day else timedelta(days=0)
            )
            finish = datetime.combine(finish_day, shift.end_local_time, tzinfo=timezone)
            for day, intervals in _split_by_day(start, finish, timezone).items():
                if first_day <= day <= last_day:
                    result.setdefault(day, []).extend(intervals)
        shift_day += timedelta(days=1)
    return {day: _merge(intervals) for day, intervals in result.items()}


def _closure_intervals(
    calendar: WorkCalendar,
    exceptions: tuple[CalendarException, ...],
    warnings: list[AnalysisCoverageWarning],
) -> list[tuple[datetime, datetime]]:
    closures: list[tuple[datetime, datetime]] = []
    for exception in exceptions:
        if exception.work_calendar_id != calendar.id:
            continue
        kind = exception.exception_type.strip().casefold()
        if kind in _CLOSURE_TYPES:
            closures.append((exception.start_at, exception.end_at))
        else:
            warnings.append(
                AnalysisCoverageWarning(
                    code="unsupported_calendar_exception",
                    message=(
                        f"Calendar exception type '{exception.exception_type}' is not "
                        "treated as a full closure and was not applied."
                    ),
                    entity_id=exception.id,
                )
            )
    return _merge(closures)


def _scheduled_operation_load(
    data: FactoryAnalysisInput,
    center: WorkCenter,
    calendar: WorkCalendar,
    shifts: tuple[Shift, ...],
    closures: list[tuple[datetime, datetime]],
    horizon_start: date,
    horizon_end: date,
    warnings: list[AnalysisCoverageWarning],
) -> tuple[dict[date, Decimal], dict[date, list[UUID]]]:
    routes = {route.id: route for route in data.routing_operations}
    production_orders = {order.id: order for order in data.production_orders}
    timezone = ZoneInfo(calendar.timezone)
    loads: dict[date, Decimal] = {}
    evidence: dict[date, list[UUID]] = {}

    for operation in data.work_order_operations:
        if operation.work_center_id != center.id or _is_complete(operation):
            continue
        remaining = max(
            operation.planned_qty - operation.completed_qty, Decimal("0")
        )
        if remaining <= 0:
            continue
        route = routes.get(operation.routing_operation_id)
        if operation.production_order_id not in production_orders or route is None:
            warnings.append(
                AnalysisCoverageWarning(
                    code="missing_operation_route_or_order",
                    message=(
                        "An incomplete operation has no matching production order or "
                        "routing standard; its capacity load was omitted."
                    ),
                    entity_id=operation.id,
                )
            )
            continue
        if route.work_center_id != center.id:
            warnings.append(
                AnalysisCoverageWarning(
                    code="routing_work_center_mismatch",
                    message=(
                        f"Operation {operation.id} and its routing standard refer to "
                        "different work centers; its capacity load was omitted."
                    ),
                    entity_id=operation.id,
                )
            )
            continue
        if operation.planned_start is None or operation.planned_finish is None:
            warnings.append(
                AnalysisCoverageWarning(
                    code="missing_operation_schedule",
                    message=(
                        f"Operation {operation.id} has no complete planned time window; "
                        "its load cannot be assigned to dates."
                    ),
                    entity_id=operation.id,
                )
            )
            continue
        if operation.planned_finish < operation.planned_start:
            warnings.append(
                AnalysisCoverageWarning(
                    code="invalid_operation_schedule",
                    message=f"Operation {operation.id} has an invalid planned time window.",
                    entity_id=operation.id,
                )
            )
            continue
        if (
            operation.planned_finish.date() - operation.planned_start.date()
        ).days > 366:
            warnings.append(
                AnalysisCoverageWarning(
                    code="operation_schedule_too_wide",
                    message=(
                        f"Operation {operation.id} spans more than 366 days and was "
                        "omitted from capacity allocation."
                    ),
                    entity_id=operation.id,
                )
            )
            continue

        standard_seconds = route.cycle_time_seconds * remaining
        # Started operations may already have consumed setup; do not count it twice.
        if operation.actual_start is None:
            standard_seconds += route.setup_time_seconds
        if standard_seconds <= 0:
            continue

        total_load_minutes = standard_seconds / Decimal("60")
        operation_start = operation.planned_start.astimezone(timezone)
        operation_finish = operation.planned_finish.astimezone(timezone)

        # An overdue but incomplete operation is backlog, not zero future load.
        # Spread its remaining standard-time estimate across effective shifts in
        # the requested planning horizon. This is not a finite reschedule.
        if operation_finish.date() < horizon_start:
            horizon_shifts = _shift_intervals(
                calendar,
                shifts,
                horizon_start - timedelta(days=1),
                horizon_end,
            )
            backlog_minutes_by_day = {
                day: _total_minutes(_subtract(intervals, closures))
                for day, intervals in horizon_shifts.items()
                if horizon_start <= day <= horizon_end
            }
            backlog_minutes_by_day = {
                day: minutes
                for day, minutes in backlog_minutes_by_day.items()
                if minutes > 0
            }
            total_backlog_window = sum(
                backlog_minutes_by_day.values(), Decimal("0")
            )
            if total_backlog_window <= 0:
                warnings.append(
                    AnalysisCoverageWarning(
                        code="overdue_operation_no_future_working_window",
                        message=(
                            f"Overdue incomplete operation {operation.id} has no "
                            "effective working shift in the analysis horizon; its "
                            "remaining load was not assigned to a day."
                        ),
                        entity_id=operation.id,
                    )
                )
                continue

            for day, scheduled_minutes in backlog_minutes_by_day.items():
                loads[day] = loads.get(day, Decimal("0")) + (
                    total_load_minutes * scheduled_minutes / total_backlog_window
                )
                evidence.setdefault(day, []).append(operation.id)

            warnings.append(
                AnalysisCoverageWarning(
                    code="overdue_operation_backlog_estimated",
                    message=(
                        f"Overdue incomplete operation {operation.id} has "
                        f"{remaining} units remaining. Its remaining routing-standard "
                        "load was distributed proportionally across effective working "
                        "shifts in the analysis horizon as a backlog estimate, not a "
                        "committed reschedule."
                    ),
                    entity_id=operation.id,
                )
            )
            continue

        shift_by_day = _shift_intervals(
            calendar,
            shifts,
            operation_start.date() - timedelta(days=1),
            operation_finish.date() + timedelta(days=1),
        )
        minutes_by_day: dict[date, Decimal] = {}
        for day, intervals in shift_by_day.items():
            clipped = [
                (max(start, operation_start), min(end, operation_finish))
                for start, end in intervals
                if min(end, operation_finish) > max(start, operation_start)
            ]
            open_intervals = _subtract(clipped, closures)
            scheduled = _total_minutes(open_intervals)
            if scheduled > 0:
                minutes_by_day[day] = scheduled

        total_window_minutes = sum(minutes_by_day.values(), Decimal("0"))
        if total_window_minutes <= 0:
            warnings.append(
                AnalysisCoverageWarning(
                    code="operation_outside_working_calendar",
                    message=(
                        f"Operation {operation.id} does not overlap an effective shift "
                        "after calendar closures; its load was omitted."
                    ),
                    entity_id=operation.id,
                )
            )
            continue

        for day, scheduled_minutes in minutes_by_day.items():
            if horizon_start <= day <= horizon_end:
                loads[day] = loads.get(day, Decimal("0")) + (
                    total_load_minutes * scheduled_minutes / total_window_minutes
                )
                evidence.setdefault(day, []).append(operation.id)

    return loads, evidence


def _event_intervals(
    events: list[DowntimeEvent],
    timezone: ZoneInfo,
    horizon_end: date,
) -> list[tuple[datetime, datetime]]:
    horizon_finish = datetime.combine(
        horizon_end + timedelta(days=1), time.min, tzinfo=timezone
    )
    intervals = []
    for event in events:
        start = event.start_at.astimezone(timezone)
        end = (
            event.end_at.astimezone(timezone)
            if event.end_at is not None
            else horizon_finish
        )
        if end > start:
            intervals.append((start, end))
    return _merge(intervals)


def _insufficient_day(
    day: date,
    center: WorkCenter,
    machine_count: int,
    reason: str,
) -> CapacityDayFinding:
    return CapacityDayFinding(
        day=day,
        work_center_id=center.id,
        work_center_code=center.code,
        work_center_name=center.name,
        capacity_uom=center.capacity_uom,
        status="insufficient_data",
        active_machine_count=machine_count,
        scheduled_minutes=None,
        closure_minutes=None,
        downtime_minutes=None,
        available_minutes=None,
        planned_load_minutes=Decimal("0"),
        utilization_percent=None,
        evidence_operation_ids=(),
        evidence_downtime_ids=(),
        explanation=reason,
    )


def analyze_capacity(
    data: FactoryAnalysisInput,
    *,
    planning_start: date | None = None,
    horizon_days: int = 7,
) -> tuple[tuple[CapacityDayFinding, ...], tuple[AnalysisCoverageWarning, ...]]:
    """Estimate daily work-center load versus calendar- and downtime-adjusted capacity."""
    if not isinstance(horizon_days, int) or isinstance(horizon_days, bool):
        raise TypeError("horizon_days must be an integer.")
    if not 1 <= horizon_days <= 90:
        raise ValueError("horizon_days must be between 1 and 90.")
    start_day = data.reference_date if planning_start is None else planning_start
    if not isinstance(start_day, date):
        raise TypeError("planning_start must be a date.")
    end_day = start_day + timedelta(days=horizon_days - 1)

    warnings: list[AnalysisCoverageWarning] = []
    findings: list[CapacityDayFinding] = []
    calendars_by_site: dict[UUID, list[WorkCalendar]] = {}
    for calendar in data.work_calendars:
        calendars_by_site.setdefault(calendar.site_id, []).append(calendar)

    shifts_by_calendar: dict[UUID, tuple[Shift, ...]] = {}
    for shift in data.shifts:
        shifts_by_calendar.setdefault(shift.work_calendar_id, tuple())
        shifts_by_calendar[shift.work_calendar_id] += (shift,)

    exceptions_by_calendar: dict[UUID, tuple[CalendarException, ...]] = {}
    for exception in data.calendar_exceptions:
        exceptions_by_calendar.setdefault(exception.work_calendar_id, tuple())
        exceptions_by_calendar[exception.work_calendar_id] += (exception,)

    machines_by_center: dict[UUID, list[Machine]] = {}
    machines_by_id = {machine.id: machine for machine in data.machines}
    for machine in data.machines:
        if machine.active:
            machines_by_center.setdefault(machine.work_center_id, []).append(machine)

    for center in data.work_centers:
        if not center.active:
            continue
        center_machines = machines_by_center.get(center.id, [])
        calendars = calendars_by_site.get(center.site_id, [])
        if len(calendars) != 1:
            code = "missing_work_calendar" if not calendars else "ambiguous_work_calendar"
            message = (
                f"Work center {center.code} has no work calendar for its site."
                if not calendars
                else f"Work center {center.code} has multiple site calendars; selection is ambiguous."
            )
            warnings.append(
                AnalysisCoverageWarning(code=code, message=message, entity_id=center.id)
            )
            findings.extend(
                _insufficient_day(
                    start_day + timedelta(days=offset),
                    center,
                    len(center_machines),
                    message,
                )
                for offset in range(horizon_days)
            )
            continue

        calendar = calendars[0]
        shifts = shifts_by_calendar.get(calendar.id, ())
        warnings.append(
            AnalysisCoverageWarning(
                code="routing_time_basis_assumed",
                message=(
                    f"Routing setup/cycle seconds for work center {center.code} are "
                    "assumed to share the work center's capacity basis; the model has "
                    "no separate time-basis field."
                ),
                entity_id=center.id,
            )
        )
        if center.capacity_uom.strip().casefold() == "machine_hours" and any(
            operation.work_center_id == center.id and operation.machine_id is not None
            for operation in data.work_order_operations
        ):
            warnings.append(
                AnalysisCoverageWarning(
                    code="machine_assignments_not_finite_scheduled",
                    message=(
                        f"Work center {center.code} load is compared with pooled "
                        "work-center capacity; explicit machine assignments are not "
                        "treated as fixed machine-level schedules."
                    ),
                    entity_id=center.id,
                )
            )
        if not shifts:
            message = f"Work calendar '{calendar.name}' has no shift records."
            warnings.append(
                AnalysisCoverageWarning(
                    code="missing_work_shifts", message=message, entity_id=calendar.id
                )
            )
            findings.extend(
                _insufficient_day(
                    start_day + timedelta(days=offset),
                    center,
                    len(center_machines),
                    message,
                )
                for offset in range(horizon_days)
            )
            continue

        warnings.append(
            AnalysisCoverageWarning(
                code="shift_breaks_not_modelled",
                message=(
                    f"Work calendar '{calendar.name}' contains shift intervals but no "
                    "break schedule; gross shift time is used."
                ),
                entity_id=calendar.id,
            )
        )
        basis = center.capacity_uom.strip().casefold()
        if basis == "machine_hours":
            capacity_units = len(center_machines)
            if capacity_units == 0:
                warnings.append(
                    AnalysisCoverageWarning(
                        code="missing_active_machine_capacity",
                        message=(
                            f"Work center {center.code} is measured in machine hours "
                            "but has no active machine records."
                        ),
                        entity_id=center.id,
                    )
                )
        elif basis == "labor_hours":
            capacity_units = 1
            warnings.append(
                AnalysisCoverageWarning(
                    code="labor_capacity_headcount_unknown",
                    message=(
                        f"Work center {center.code} uses labor hours, but no crew "
                        "headcount is recorded; one work-center crew is assumed."
                    ),
                    entity_id=center.id,
                )
            )
        else:
            capacity_units = 0
            warnings.append(
                AnalysisCoverageWarning(
                    code="unsupported_capacity_unit",
                    message=(
                        f"Work center {center.code} uses unsupported capacity unit "
                        f"'{center.capacity_uom}'."
                    ),
                    entity_id=center.id,
                )
            )

        try:
            timezone = ZoneInfo(calendar.timezone)
        except ZoneInfoNotFoundError:
            message = (
                f"Work calendar '{calendar.name}' has unknown timezone "
                f"'{calendar.timezone}'."
            )
            warnings.append(
                AnalysisCoverageWarning(
                    code="invalid_work_calendar_timezone",
                    message=message,
                    entity_id=calendar.id,
                )
            )
            findings.extend(
                _insufficient_day(
                    start_day + timedelta(days=offset),
                    center,
                    len(center_machines),
                    message,
                )
                for offset in range(horizon_days)
            )
            continue

        closures = _closure_intervals(
            calendar,
            exceptions_by_calendar.get(calendar.id, ()),
            warnings,
        )
        shifts_by_day = _shift_intervals(calendar, shifts, start_day, end_day)
        load_by_day, operation_evidence = _scheduled_operation_load(
            data,
            center,
            calendar,
            shifts,
            closures,
            start_day,
            end_day,
            warnings,
        )

        center_downtime: list[DowntimeEvent] = []
        machine_downtime: dict[UUID, list[DowntimeEvent]] = {}
        for event in data.downtime_events:
            machine = machines_by_id.get(event.machine_id) if event.machine_id else None
            target_center_id = event.work_center_id or (
                machine.work_center_id if machine is not None else None
            )
            if target_center_id != center.id:
                continue
            if event.machine_id is None:
                center_downtime.append(event)
            elif machine is None or machine.work_center_id != center.id:
                warnings.append(
                    AnalysisCoverageWarning(
                        code="downtime_machine_scope_mismatch",
                        message=(
                            f"Downtime event {event.id} references a machine outside "
                            f"work center {center.code}; it was not applied."
                        ),
                        entity_id=event.id,
                    )
                )
            elif not machine.active:
                warnings.append(
                    AnalysisCoverageWarning(
                        code="downtime_on_inactive_machine",
                        message=(
                            f"Downtime event {event.id} references inactive machine "
                            f"{machine.code}; it was not subtracted from active capacity."
                        ),
                        entity_id=event.id,
                    )
                )
            else:
                machine_downtime.setdefault(event.machine_id, []).append(event)

        full_intervals = _event_intervals(center_downtime, timezone, end_day)
        machine_intervals = {
            machine_id: _event_intervals(events, timezone, end_day)
            for machine_id, events in machine_downtime.items()
        }

        if basis == "labor_hours" and machine_downtime:
            warnings.append(
                AnalysisCoverageWarning(
                    code="machine_downtime_not_comparable_to_labor_capacity",
                    message=(
                        f"Machine-specific downtime at labor-hour work center "
                        f"{center.code} was not converted into lost labor capacity."
                    ),
                    entity_id=center.id,
                )
            )

        for offset in range(horizon_days):
            day = start_day + timedelta(days=offset)
            raw_intervals = shifts_by_day.get(day, [])
            open_intervals = _subtract(raw_intervals, closures)
            raw_minutes = _total_minutes(raw_intervals)
            open_minutes = _total_minutes(open_intervals)
            closure_loss = raw_minutes - open_minutes

            full_loss = _overlap_minutes(open_intervals, full_intervals)
            day_downtime_ids: list[UUID] = [
                event.id
                for event in center_downtime
                if _overlap_minutes(
                    open_intervals,
                    _event_intervals([event], timezone, end_day),
                ) > 0
            ]

            if basis == "machine_hours":
                machine_loss = Decimal("0")
                for machine_id, intervals in machine_intervals.items():
                    residual = _subtract(intervals, full_intervals)
                    machine_loss += _overlap_minutes(open_intervals, residual)
                    day_events = machine_downtime[machine_id]
                    for event in day_events:
                        if _overlap_minutes(
                            open_intervals,
                            _event_intervals([event], timezone, end_day),
                        ) > 0:
                            day_downtime_ids.append(event.id)
                downtime_loss = full_loss * capacity_units + machine_loss
            else:
                downtime_loss = full_loss

            scheduled_capacity = raw_minutes * capacity_units
            closure_capacity = closure_loss * capacity_units
            available_capacity = max(
                scheduled_capacity - closure_capacity - downtime_loss,
                Decimal("0"),
            )
            planned_load = load_by_day.get(day, Decimal("0"))
            operation_ids = tuple(sorted(set(operation_evidence.get(day, [])), key=str))
            downtime_ids = tuple(sorted(set(day_downtime_ids), key=str))

            if capacity_units <= 0:
                status = "insufficient_data"
                utilization = None
                scheduled_value = closure_value = downtime_value = available_value = None
                explanation = (
                    "Capacity could not be quantified because the capacity unit or "
                    "active resource count is unavailable."
                )
            elif available_capacity == 0 and planned_load == 0:
                status = "no_scheduled_capacity"
                utilization = None
                scheduled_value = scheduled_capacity
                closure_value = closure_capacity
                downtime_value = downtime_loss
                available_value = available_capacity
                explanation = "No effective working shift is scheduled for this date."
            else:
                utilization = (
                    (planned_load / available_capacity * Decimal("100")).quantize(
                        Decimal("0.01")
                    )
                    if available_capacity > 0
                    else None
                )
                status = (
                    "overloaded"
                    if planned_load > available_capacity
                    else "within_capacity"
                )
                scheduled_value = scheduled_capacity
                closure_value = closure_capacity
                downtime_value = downtime_loss
                available_value = available_capacity
                explanation = (
                    f"{center.code} has {planned_load.quantize(Decimal('0.01'))} "
                    f"planned load minutes against {available_capacity.quantize(Decimal('0.01'))} "
                    "available capacity minutes. Future-dated work follows its "
                    "planned shift window; overdue open work is spread across effective "
                    "shifts in the analysis horizon as a backlog estimate. This is "
                    "not a confirmed bottleneck or a finite reschedule."
                )
                if basis == "labor_hours":
                    explanation += (
                        " Capacity assumes one work-center crew because headcount "
                        "is not present in the source data."
                    )

            findings.append(
                CapacityDayFinding(
                    day=day,
                    work_center_id=center.id,
                    work_center_code=center.code,
                    work_center_name=center.name,
                    capacity_uom=center.capacity_uom,
                    status=status,
                    active_machine_count=len(center_machines),
                    scheduled_minutes=scheduled_value,
                    closure_minutes=closure_value,
                    downtime_minutes=downtime_value,
                    available_minutes=available_value,
                    planned_load_minutes=planned_load,
                    utilization_percent=utilization,
                    evidence_operation_ids=operation_ids,
                    evidence_downtime_ids=downtime_ids,
                    explanation=explanation,
                )
            )

    findings.sort(key=lambda item: (item.day, item.work_center_code))
    unique_warnings: dict[
        tuple[str, UUID | None, str], AnalysisCoverageWarning
    ] = {}
    for warning in warnings:
        unique_warnings[(warning.code, warning.entity_id, warning.message)] = warning
    return tuple(findings), tuple(unique_warnings.values())


__all__ = ["analyze_capacity"]
