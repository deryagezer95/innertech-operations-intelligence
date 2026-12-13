"""Explainable customer-order delivery-risk aggregation."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from uuid import UUID

from factory_analysis import (
    CapacityDayFinding,
    FactoryAnalysisInput,
    MaterialAvailabilityFinding,
    OrderRiskFinding,
    ProductionFlowFinding,
)


def analyze_order_risk(
    data: FactoryAnalysisInput,
    *,
    production_findings: tuple[ProductionFlowFinding, ...],
    material_findings: tuple[MaterialAvailabilityFinding, ...],
    capacity_findings: tuple[CapacityDayFinding, ...],
) -> tuple[OrderRiskFinding, ...]:
    """Aggregate order-linked operational evidence into deterministic risk bands.

    Risk levels are rule-based labels, not probabilities or predicted delivery dates.
    Material shortages are company-wide signals; an order is marked as exposed when
    one of its linked production orders has unallocated demand for that material.
    This does not claim the aggregate stock gap is allocated to that specific order.
    """
    orders_by_id = {order.id: order for order in data.sales_orders}
    lines_by_id = {line.id: line for line in data.sales_order_lines}
    production_by_id = {order.id: order for order in data.production_orders}

    line_ids_by_order: dict[UUID, set[UUID]] = defaultdict(set)
    demands_by_order: dict[UUID, list] = defaultdict(list)
    production_ids_by_order: dict[UUID, set[UUID]] = defaultdict(set)

    for demand in data.production_order_demands:
        line = lines_by_id.get(demand.sales_order_line_id)
        if line is None or line.sales_order_id not in orders_by_id:
            continue
        demands_by_order[line.sales_order_id].append(demand)
        line_ids_by_order[line.sales_order_id].add(line.id)
        if demand.production_order_id in production_by_id:
            production_ids_by_order[line.sales_order_id].add(demand.production_order_id)

    lines_for_orders: dict[UUID, list] = defaultdict(list)
    for line in data.sales_order_lines:
        if line.sales_order_id in orders_by_id:
            lines_for_orders[line.sales_order_id].append(line)

    operations_by_production: dict[UUID, list] = defaultdict(list)
    for operation in data.work_order_operations:
        operations_by_production[operation.production_order_id].append(operation)

    material_by_id = {item.material_id: item for item in material_findings}
    requirements_by_production: dict[UUID, list] = defaultdict(list)
    for requirement in data.material_requirements:
        requirements_by_production[requirement.production_order_id].append(requirement)

    findings: list[OrderRiskFinding] = []
    for order in sorted(
        data.sales_orders,
        key=lambda item: (item.requested_delivery_date, item.order_number),
    ):
        production_ids = production_ids_by_order.get(order.id, set())
        linked_production = [
            production_by_id[item]
            for item in production_ids
            if item in production_by_id
        ]
        linked_production.sort(key=lambda item: item.production_number)
        linked_operations = [
            operation
            for production_id in production_ids
            for operation in operations_by_production.get(production_id, [])
        ]
        linked_operation_ids = {item.id for item in linked_operations}

        order_production_findings = [
            item
            for item in production_findings
            if item.production_order_id in production_ids
        ]
        blocked_ids = {
            item.work_order_operation_id
            for item in order_production_findings
            if item.finding_type == "blocked_operation"
        }
        overdue_ids = {
            item.work_order_operation_id
            for item in order_production_findings
            if item.finding_type == "overdue_incomplete_operation"
        }
        queued_ids = {
            item.work_order_operation_id
            for item in order_production_findings
            if item.finding_type == "queued_behind_incomplete_predecessor"
        }

        shortage_codes: set[str] = set()
        data_gap_codes: set[str] = set()
        related_requirements = [
            requirement
            for production_id in production_ids
            for requirement in requirements_by_production.get(production_id, [])
            if requirement.required_qty > requirement.allocated_qty
        ]
        related_material_findings: dict[UUID, MaterialAvailabilityFinding] = {}
        for requirement in related_requirements:
            material_finding = material_by_id.get(requirement.material_id)
            if material_finding is None:
                continue
            related_material_findings[requirement.material_id] = material_finding
            if material_finding.status == "shortage":
                shortage_codes.add(material_finding.material_code)
            elif material_finding.status == "insufficient_data":
                data_gap_codes.add(material_finding.material_code)

        overloaded_days = sorted({
            item.day
            for item in capacity_findings
            if item.status == "overloaded"
            and linked_operation_ids.intersection(item.evidence_operation_ids)
        })

        delivery_overdue = order.requested_delivery_date < data.reference_date
        reasons: list[str] = []
        actions: list[str] = []

        if delivery_overdue:
            reasons.append(
                f"The requested delivery date {order.requested_delivery_date.isoformat()} "
                f"has passed as of {data.reference_date.isoformat()}."
            )
            actions.append(
                "Confirm the recovery plan and the current customer commitment for this missed date."
            )
        if blocked_ids:
            blocked_labels = sorted({
                f"{item.production_number}/{item.operation_code}"
                for item in order_production_findings
                if item.finding_type == "blocked_operation"
            })
            reasons.append(
                "Explicitly blocked production operation(s): "
                + ", ".join(blocked_labels)
                + "."
            )
            actions.append(
                "Investigate and resolve the recorded blocker before releasing downstream work."
            )
        if overdue_ids:
            reasons.append(
                f"{len(overdue_ids)} linked production operation(s) remain incomplete "
                "after their planned finish date."
            )
            actions.append(
                "Review overdue remaining quantities and confirm a feasible recovery sequence."
            )
        if queued_ids:
            reasons.append(
                f"{len(queued_ids)} downstream operation(s) are queued behind incomplete predecessors."
            )
            actions.append(
                "Confirm predecessor completion before releasing queued successor operations."
            )
        if shortage_codes:
            reasons.append(
                "Linked production demand is exposed to company-wide current-stock gap(s): "
                + ", ".join(sorted(shortage_codes))
                + ". This is shared exposure, not an order-level allocation verdict."
            )
            actions.append(
                "Review shared material allocation and supplier recovery; verify this order's impact before reprioritizing."
            )
        if data_gap_codes:
            reasons.append(
                "Material availability cannot be confirmed for: "
                + ", ".join(sorted(data_gap_codes))
                + "."
            )
            actions.append(
                "Refresh inventory snapshots and reconcile units before relying on material availability."
            )
        if overloaded_days:
            reasons.append(
                "Linked operation load appears in an overloaded work-center estimate on: "
                + ", ".join(day.isoformat() for day in overloaded_days)
                + "."
            )
            actions.append(
                "Review the affected work-center day, downtime and feasible alternative capacity."
            )
        if not production_ids:
            reasons.append(
                "No valid production-order demand link was found for this customer order."
            )
            actions.append(
                "Link the sales-order line to its production-order demand before drawing a production-based risk conclusion."
            )

        if (
            delivery_overdue
            or blocked_ids
            or overdue_ids
            or overloaded_days
        ):
            risk_level = "high"
        elif not production_ids:
            risk_level = "insufficient_data"
        elif queued_ids or shortage_codes or data_gap_codes:
            risk_level = "medium"
        else:
            risk_level = "low"
            reasons.append(
                "No high- or medium-risk signal was identified in the available linked records."
            )
            actions.append(
                "Continue monitoring against the requested delivery date and refresh operational data."
            )

        evidence_ids: set[UUID] = {order.id}
        evidence_ids.update(line.id for line in lines_for_orders.get(order.id, []))
        order_demands = demands_by_order.get(order.id, [])
        evidence_ids.update(item.id for item in order_demands)
        evidence_ids.update(production_ids)
        evidence_ids.update(linked_operation_ids)
        for item in order_production_findings:
            evidence_ids.update(item.evidence_record_ids)
        for item in related_requirements:
            evidence_ids.add(item.id)
        for item in related_material_findings.values():
            evidence_ids.update(item.evidence_record_ids)
        for capacity in capacity_findings:
            if (
                capacity.day in overloaded_days
                and linked_operation_ids.intersection(capacity.evidence_operation_ids)
            ):
                evidence_ids.update(capacity.evidence_operation_ids)
                evidence_ids.update(capacity.evidence_downtime_ids)

        findings.append(
            OrderRiskFinding(
                sales_order_id=order.id,
                order_number=order.order_number,
                requested_delivery_date=order.requested_delivery_date,
                risk_level=risk_level,
                linked_production_numbers=tuple(
                    item.production_number for item in linked_production
                ),
                overdue_operation_count=len(overdue_ids),
                blocked_operation_count=len(blocked_ids),
                queued_dependency_count=len(queued_ids),
                material_shortage_exposures=tuple(sorted(shortage_codes)),
                material_data_gaps=tuple(sorted(data_gap_codes)),
                overloaded_capacity_days=tuple(overloaded_days),
                risk_reasons=tuple(reasons),
                recommended_actions=tuple(dict.fromkeys(actions)),
                evidence_record_ids=tuple(sorted(evidence_ids, key=str)),
            )
        )

    risk_rank = {"high": 0, "medium": 1, "insufficient_data": 2, "low": 3}
    findings.sort(
        key=lambda item: (
            risk_rank[item.risk_level],
            item.requested_delivery_date,
            item.order_number,
        )
    )
    return tuple(findings)


__all__ = ["analyze_order_risk"]
