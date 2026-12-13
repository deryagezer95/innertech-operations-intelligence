"""Plain-text management report for persisted factory analysis findings."""
from __future__ import annotations

from decimal import Decimal

from factory_analysis import FactoryAnalysisReport


def _quantity(value: Decimal | None, places: str = "0.01") -> str:
    if value is None:
        return "n/a"
    return str(value.quantize(Decimal(places)))


def _minutes(value: Decimal | None) -> str:
    return "n/a" if value is None else f"{_quantity(value)} min"


def format_factory_analysis_report(
    report: FactoryAnalysisReport,
    *,
    company_name: str,
    import_status: str,
    total_entities: int,
    total_source_records: int,
) -> str:
    """Format report summaries, underlying findings and data-coverage caveats."""
    lines = [
        "INNERTECH — MANUFACTURING OPERATIONS INTELLIGENCE",
        f"Company: {company_name}",
        f"Analysis date: {report.reference_date.isoformat()}",
        "",
        "DATASET",
        f"Import status: {import_status}",
        f"Canonical entities: {total_entities}",
        f"Source worksheet rows: {total_source_records}",
        "",
        "MANAGEMENT SNAPSHOT",
        f"Explicitly blocked operations: {report.blocked_operation_count}",
        f"Overdue incomplete operations: {report.overdue_operation_count}",
        f"Materials with current-stock shortages: {report.material_shortage_count}",
        f"Overloaded work-center days (estimate): {report.overloaded_capacity_day_count}",
        f"High-risk customer orders: {report.high_risk_order_count}",
        "",
        "PRODUCTION FLOW",
    ]

    if not report.production_findings:
        lines.append("No production-flow findings.")
    else:
        for item in report.production_findings:
            order_text = (
                ", ".join(item.linked_order_numbers)
                if item.linked_order_numbers
                else "No linked customer order"
            )
            lines.append(
                f"- [{item.severity.upper()}] {item.finding_type}: "
                f"{item.production_number} / {item.operation_code} "
                f"(sequence {item.sequence}, WC {item.work_center_code}, "
                f"machine {item.machine_code or 'unassigned'})"
            )
            lines.append(
                f"  Status: {item.status}; remaining quantity: "
                f"{_quantity(item.remaining_qty)}; linked order(s): {order_text}"
            )
            lines.append(f"  Evidence records: {len(item.evidence_record_ids)}")
            lines.append(f"  {item.explanation}")

    lines.extend(["", "MATERIAL AVAILABILITY"])
    if not report.material_findings:
        lines.append("No material requirements were available for analysis.")
    else:
        for item in report.material_findings:
            lines.append(
                f"- {item.material_code} — {item.status.upper()}: "
                f"unallocated demand {_quantity(item.unallocated_qty)} {item.uom}; "
                f"available stock {_quantity(item.available_qty)} {item.uom}; "
                f"current-stock gap {_quantity(item.shortage_qty)} {item.uom}"
            )
            if item.earliest_required_date is not None:
                lines.append(
                    f"  Earliest recorded need: {item.earliest_required_date.isoformat()}"
                )
            for inbound in item.inbound:
                promised = (
                    inbound.promised_date.isoformat()
                    if inbound.promised_date is not None
                    else "date unavailable"
                )
                timing = (
                    "late for earliest need"
                    if inbound.late_for_earliest_need is True
                    else "not recorded as late"
                    if inbound.late_for_earliest_need is False
                    else "timing unknown"
                )
                lines.append(
                    f"  Inbound {inbound.purchase_order_number} from "
                    f"{inbound.supplier_name}: open {_quantity(inbound.open_qty)} "
                    f"{item.uom}, promised {promised} ({timing}); not counted as stock."
                )
            lines.append(f"  {item.explanation}")

    lines.extend(["", "ORDER DELIVERY RISK"])
    if not report.order_risk_findings:
        lines.append("No customer orders were available for delivery-risk analysis.")
    else:
        for item in report.order_risk_findings:
            delivery = item.requested_delivery_date.isoformat()
            production = (
                ", ".join(item.linked_production_numbers)
                if item.linked_production_numbers
                else "No linked production order"
            )
            lines.append(
                f"- [{item.risk_level.upper()}] {item.order_number}: "
                f"requested delivery {delivery}; production: {production}"
            )
            lines.append(
                f"  Blocked operations: {item.blocked_operation_count}; "
                f"overdue operations: {item.overdue_operation_count}; "
                f"queued dependencies: {item.queued_dependency_count}"
            )
            if item.material_shortage_exposures:
                lines.append(
                    "  Shared material shortage exposure: "
                    + ", ".join(item.material_shortage_exposures)
                )
            if item.material_data_gaps:
                lines.append(
                    "  Material data gaps: " + ", ".join(item.material_data_gaps)
                )
            if item.overloaded_capacity_days:
                lines.append(
                    "  Overloaded capacity days: "
                    + ", ".join(day.isoformat() for day in item.overloaded_capacity_days)
                )
            for reason in item.risk_reasons:
                lines.append(f"  Reason: {reason}")
            for action in item.recommended_actions:
                lines.append(f"  Recommended action: {action}")

    lines.extend(["", "WORK-CENTER CAPACITY — ESTIMATE"])
    if not report.capacity_findings:
        lines.append("No capacity findings were available.")
    else:
        current_day = None
        for item in report.capacity_findings:
            if item.day != current_day:
                current_day = item.day
                lines.append(f"{current_day.isoformat()}")
            utilization = (
                f"{_quantity(item.utilization_percent)}%"
                if item.utilization_percent is not None
                else "n/a"
            )
            lines.append(
                f"  WC {item.work_center_code} {item.work_center_name}: "
                f"{item.status.upper()}, load {_minutes(item.planned_load_minutes)}, "
                f"available {_minutes(item.available_minutes)}, utilization {utilization}; "
                f"{item.active_machine_count} active machine(s)"
            )
            lines.append(
                f"    Shift {_minutes(item.scheduled_minutes)}; "
                f"closure {_minutes(item.closure_minutes)}; "
                f"downtime {_minutes(item.downtime_minutes)}; "
                f"operation evidence {len(item.evidence_operation_ids)}; "
                f"downtime evidence {len(item.evidence_downtime_ids)}"
            )

    lines.extend(["", "DATA COVERAGE AND LIMITATIONS"])
    if not report.coverage_warnings:
        lines.append("No coverage warnings were raised.")
    else:
        for warning in report.coverage_warnings:
            lines.append(f"- {warning.code}: {warning.message}")

    lines.extend(
        [
            "",
            "Interpretation: future-dated operation load follows its planned "
            "working-shift window. Overdue incomplete operations are distributed "
            "proportionally across effective working shifts in the analysis horizon "
            "as a backlog estimate, not a committed reschedule. This is not finite "
            "machine scheduling or confirmation of a bottleneck. Open purchase "
            "orders are inbound evidence, not on-hand inventory.",
        ]
    )
    return "\n".join(lines)


__all__ = ["format_factory_analysis_report"]
