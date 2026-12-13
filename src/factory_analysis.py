from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from domain_models import (
    CalendarException,
    DowntimeEvent,
    GoodsReceipt,
    GoodsReceiptLine,
    InventoryBalance,
    Machine,
    Material,
    MaterialRequirement,
    ProductionOrder,
    ProductionOrderDemand,
    PurchaseOrder,
    PurchaseOrderLine,
    RoutingOperation,
    SalesOrder,
    SalesOrderLine,
    Shift,
    Supplier,
    WorkCalendar,
    WorkCenter,
    WorkOrderOperation,
)

Severity = Literal["high", "medium", "low"]
OrderRiskLevel = Literal["high", "medium", "low", "insufficient_data"]
MaterialStatus = Literal["shortage", "covered", "insufficient_data"]
CapacityStatus = Literal["overloaded", "within_capacity", "no_scheduled_capacity", "insufficient_data"]

_COMPLETED_STATUSES = {"complete", "completed", "closed", "done"}
_BLOCKED_STATUSES = {"blocked", "on_hold", "hold", "waiting_material", "waiting_machine"}
_QUEUED_STATUSES = {"queued", "queue", "waiting", "ready"}


@dataclass(frozen=True)
class FactoryAnalysisInput:
    """Company-scoped records loaded from the operational database."""

    company_id: UUID
    reference_date: date
    production_orders: tuple[ProductionOrder, ...]
    production_order_demands: tuple[ProductionOrderDemand, ...]
    sales_orders: tuple[SalesOrder, ...]
    sales_order_lines: tuple[SalesOrderLine, ...]
    work_order_operations: tuple[WorkOrderOperation, ...]
    routing_operations: tuple[RoutingOperation, ...]
    work_centers: tuple[WorkCenter, ...]
    machines: tuple[Machine, ...]
    work_calendars: tuple[WorkCalendar, ...]
    shifts: tuple[Shift, ...]
    calendar_exceptions: tuple[CalendarException, ...]
    downtime_events: tuple[DowntimeEvent, ...]
    materials: tuple[Material, ...]
    material_requirements: tuple[MaterialRequirement, ...]
    inventory_balances: tuple[InventoryBalance, ...]
    suppliers: tuple[Supplier, ...]
    purchase_orders: tuple[PurchaseOrder, ...]
    purchase_order_lines: tuple[PurchaseOrderLine, ...]
    goods_receipts: tuple[GoodsReceipt, ...]
    goods_receipt_lines: tuple[GoodsReceiptLine, ...]


@dataclass(frozen=True)
class ProductionFlowFinding:
    finding_type: str
    severity: Severity
    production_order_id: UUID
    production_number: str
    work_order_operation_id: UUID
    sequence: int
    operation_code: str
    status: str
    work_center_code: str
    machine_code: str | None
    linked_order_numbers: tuple[str, ...]
    blocking_operation_id: UUID | None
    remaining_qty: Decimal
    planned_finish: date | None
    evidence_record_ids: tuple[UUID, ...]
    explanation: str


@dataclass(frozen=True)
class MaterialInboundEvidence:
    purchase_order_id: UUID
    purchase_order_number: str
    supplier_name: str
    promised_date: date | None
    ordered_qty: Decimal
    received_qty: Decimal
    open_qty: Decimal
    late_for_earliest_need: bool | None
    evidence_record_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class MaterialAvailabilityFinding:
    material_id: UUID
    material_code: str
    material_name: str
    uom: str
    status: MaterialStatus
    required_qty: Decimal
    allocated_qty: Decimal
    unallocated_qty: Decimal
    available_qty: Decimal | None
    shortage_qty: Decimal | None
    earliest_required_date: date | None
    inbound: tuple[MaterialInboundEvidence, ...]
    evidence_record_ids: tuple[UUID, ...]
    explanation: str


@dataclass(frozen=True)
class AnalysisCoverageWarning:
    code: str
    message: str
    entity_id: UUID | None = None


@dataclass(frozen=True)
class CapacityDayFinding:
    day: date
    work_center_id: UUID
    work_center_code: str
    work_center_name: str
    capacity_uom: str
    status: CapacityStatus
    active_machine_count: int
    scheduled_minutes: Decimal | None
    closure_minutes: Decimal | None
    downtime_minutes: Decimal | None
    available_minutes: Decimal | None
    planned_load_minutes: Decimal
    utilization_percent: Decimal | None
    evidence_operation_ids: tuple[UUID, ...]
    evidence_downtime_ids: tuple[UUID, ...]
    explanation: str


@dataclass(frozen=True)
class OrderRiskFinding:
    """Rule-based, explainable delivery-risk view for one customer order."""

    sales_order_id: UUID
    order_number: str
    requested_delivery_date: date
    risk_level: OrderRiskLevel
    linked_production_numbers: tuple[str, ...]
    overdue_operation_count: int
    blocked_operation_count: int
    queued_dependency_count: int
    material_shortage_exposures: tuple[str, ...]
    material_data_gaps: tuple[str, ...]
    overloaded_capacity_days: tuple[date, ...]
    risk_reasons: tuple[str, ...]
    recommended_actions: tuple[str, ...]
    evidence_record_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class FactoryAnalysisReport:
    company_id: UUID
    reference_date: date
    production_findings: tuple[ProductionFlowFinding, ...]
    material_findings: tuple[MaterialAvailabilityFinding, ...]
    capacity_findings: tuple[CapacityDayFinding, ...]
    order_risk_findings: tuple[OrderRiskFinding, ...]
    coverage_warnings: tuple[AnalysisCoverageWarning, ...]

    @property
    def high_risk_order_count(self) -> int:
        return sum(item.risk_level == "high" for item in self.order_risk_findings)

    @property
    def blocked_operation_count(self) -> int:
        return sum(
            item.finding_type == "blocked_operation"
            for item in self.production_findings
        )

    @property
    def overdue_operation_count(self) -> int:
        return sum(
            item.finding_type == "overdue_incomplete_operation"
            for item in self.production_findings
        )

    @property
    def material_shortage_count(self) -> int:
        return sum(item.status == "shortage" for item in self.material_findings)

    @property
    def overloaded_capacity_day_count(self) -> int:
        """Count report days where estimated load exceeds available capacity."""
        return sum(item.status == "overloaded" for item in self.capacity_findings)


class FactoryAnalysisError(ValueError):
    """Raised when the analysis input is incomplete or crosses company scope."""


def load_factory_analysis_input(
    store,
    company_id: UUID,
    reference_date: date,
) -> FactoryAnalysisInput:
    """Load the minimum evidence set from a persisted FactoryDatasetStore."""
    if not isinstance(company_id, UUID):
        raise TypeError("company_id must be a UUID.")
    if not isinstance(reference_date, date):
        raise TypeError("reference_date must be a date.")

    required_methods = (
        "list_production_orders_for_company",
        "list_production_order_demands_for_company",
        "list_sales_orders_for_company",
        "list_sales_order_lines_for_company",
        "list_work_order_operations_for_company",
        "list_routing_operations_for_company",
        "list_work_centers_for_company",
        "list_machines_for_company",
        "list_work_calendars_for_company",
        "list_shifts_for_company",
        "list_calendar_exceptions_for_company",
        "list_downtime_events_for_company",
        "list_materials_for_company",
        "list_material_requirements_for_company",
        "list_inventory_balances_for_company",
        "list_suppliers_for_company",
        "list_purchase_orders_for_company",
        "list_purchase_order_lines_for_company",
        "list_goods_receipts_for_company",
        "list_goods_receipt_lines_for_company",
    )
    missing_methods = [name for name in required_methods if not callable(getattr(store, name, None))]
    if missing_methods:
        raise TypeError(
            "store does not provide the factory analysis readback API: "
            + ", ".join(missing_methods)
        )

    result = FactoryAnalysisInput(
        company_id=company_id,
        reference_date=reference_date,
        production_orders=store.list_production_orders_for_company(company_id),
        production_order_demands=store.list_production_order_demands_for_company(company_id),
        sales_orders=store.list_sales_orders_for_company(company_id),
        sales_order_lines=store.list_sales_order_lines_for_company(company_id),
        work_order_operations=store.list_work_order_operations_for_company(company_id),
        routing_operations=store.list_routing_operations_for_company(company_id),
        work_centers=store.list_work_centers_for_company(company_id),
        machines=store.list_machines_for_company(company_id),
        work_calendars=store.list_work_calendars_for_company(company_id),
        shifts=store.list_shifts_for_company(company_id),
        calendar_exceptions=store.list_calendar_exceptions_for_company(company_id),
        downtime_events=store.list_downtime_events_for_company(company_id),
        materials=store.list_materials_for_company(company_id),
        material_requirements=store.list_material_requirements_for_company(company_id),
        inventory_balances=store.list_inventory_balances_for_company(company_id),
        suppliers=store.list_suppliers_for_company(company_id),
        purchase_orders=store.list_purchase_orders_for_company(company_id),
        purchase_order_lines=store.list_purchase_order_lines_for_company(company_id),
        goods_receipts=store.list_goods_receipts_for_company(company_id),
        goods_receipt_lines=store.list_goods_receipt_lines_for_company(company_id),
    )
    _validate_company_scope(result)
    return result


def _validate_company_scope(data: FactoryAnalysisInput) -> None:
    """Defensively verify that all company-owned records respect the requested scope."""
    if any(item.company_id != data.company_id for item in data.production_orders):
        raise FactoryAnalysisError("Production-order data crossed the requested company scope.")
    if any(item.company_id != data.company_id for item in data.sales_orders):
        raise FactoryAnalysisError("Sales-order data crossed the requested company scope.")
    if any(item.company_id != data.company_id for item in data.materials):
        raise FactoryAnalysisError("Material data crossed the requested company scope.")
    if any(item.company_id != data.company_id for item in data.suppliers):
        raise FactoryAnalysisError("Supplier data crossed the requested company scope.")
    if any(item.company_id != data.company_id for item in data.purchase_orders):
        raise FactoryAnalysisError("Purchase-order data crossed the requested company scope.")


def _is_complete(operation: WorkOrderOperation) -> bool:
    status = operation.status.strip().casefold()
    return status in _COMPLETED_STATUSES or operation.completed_qty >= operation.planned_qty


def analyze_production_flow(
    data: FactoryAnalysisInput,
) -> tuple[ProductionFlowFinding, ...]:
    """Identify explicit blockers, overdue incomplete steps and queued successors.

    This is a status/sequence analysis. It does not infer a capacity bottleneck or
    diagnose the root cause of a blocked operation.
    """
    production_by_id = {item.id: item for item in data.production_orders}
    routing_by_id = {item.id: item for item in data.routing_operations}
    center_by_id = {item.id: item for item in data.work_centers}
    machine_by_id = {item.id: item for item in data.machines}
    line_by_id = {item.id: item for item in data.sales_order_lines}
    order_by_id = {item.id: item for item in data.sales_orders}

    order_numbers_by_production: dict[UUID, set[str]] = {}
    for demand in data.production_order_demands:
        line = line_by_id.get(demand.sales_order_line_id)
        if line is None:
            continue
        sales_order = order_by_id.get(line.sales_order_id)
        if sales_order is not None:
            order_numbers_by_production.setdefault(demand.production_order_id, set()).add(
                sales_order.order_number
            )

    grouped: dict[UUID, list[WorkOrderOperation]] = {}
    for operation in data.work_order_operations:
        grouped.setdefault(operation.production_order_id, []).append(operation)

    findings: list[ProductionFlowFinding] = []
    for production_id, operations in grouped.items():
        production = production_by_id.get(production_id)
        if production is None:
            continue
        operations.sort(key=lambda item: (item.sequence, str(item.id)))
        for index, operation in enumerate(operations):
            status = operation.status.strip().casefold()
            is_complete = _is_complete(operation)
            remaining = max(operation.planned_qty - operation.completed_qty, Decimal("0"))
            route = routing_by_id.get(operation.routing_operation_id)
            center = center_by_id.get(operation.work_center_id)
            machine = machine_by_id.get(operation.machine_id) if operation.machine_id else None
            operation_code = route.operation_code if route else f"SEQUENCE-{operation.sequence}"
            center_code = center.code if center else "UNKNOWN"
            machine_code = machine.code if machine else None
            linked_orders = tuple(sorted(order_numbers_by_production.get(production_id, set())))

            if status in _BLOCKED_STATUSES and not is_complete:
                findings.append(
                    ProductionFlowFinding(
                        finding_type="blocked_operation",
                        severity="high",
                        production_order_id=production.id,
                        production_number=production.production_number,
                        work_order_operation_id=operation.id,
                        sequence=operation.sequence,
                        operation_code=operation_code,
                        status=operation.status,
                        work_center_code=center_code,
                        machine_code=machine_code,
                        linked_order_numbers=linked_orders,
                        blocking_operation_id=operation.id,
                        remaining_qty=remaining,
                        planned_finish=operation.planned_finish.date() if operation.planned_finish else None,
                        evidence_record_ids=(operation.id, production.id),
                        explanation=(
                            f"Production order {production.production_number} has an explicitly "
                            f"blocked {operation_code} operation at work center {center_code}. "
                            "The recorded status establishes a blocker; it does not establish "
                            "the underlying root cause."
                        ),
                    )
                )

            if (
                not is_complete
                and operation.planned_finish is not None
                and operation.planned_finish.date() < data.reference_date
            ):
                findings.append(
                    ProductionFlowFinding(
                        finding_type="overdue_incomplete_operation",
                        severity="high",
                        production_order_id=production.id,
                        production_number=production.production_number,
                        work_order_operation_id=operation.id,
                        sequence=operation.sequence,
                        operation_code=operation_code,
                        status=operation.status,
                        work_center_code=center_code,
                        machine_code=machine_code,
                        linked_order_numbers=linked_orders,
                        blocking_operation_id=None,
                        remaining_qty=remaining,
                        planned_finish=operation.planned_finish.date(),
                        evidence_record_ids=(operation.id, production.id),
                        explanation=(
                            f"{operation_code} on production order {production.production_number} "
                            f"has {remaining} units remaining, "
                            f"and its planned finish {operation.planned_finish.date().isoformat()} "
                            f"is before the analysis date {data.reference_date.isoformat()}."
                        ),
                    )
                )

            if status in _QUEUED_STATUSES and not is_complete:
                predecessor = next(
                    (
                        prior for prior in reversed(operations[:index])
                        if not _is_complete(prior)
                    ),
                    None,
                )
                if predecessor is not None:
                    predecessor_route = routing_by_id.get(predecessor.routing_operation_id)
                    predecessor_code = (
                        predecessor_route.operation_code if predecessor_route else "prior operation"
                    )
                    findings.append(
                        ProductionFlowFinding(
                            finding_type="queued_behind_incomplete_predecessor",
                            severity="medium",
                            production_order_id=production.id,
                            production_number=production.production_number,
                            work_order_operation_id=operation.id,
                            sequence=operation.sequence,
                            operation_code=operation_code,
                            status=operation.status,
                            work_center_code=center_code,
                            machine_code=machine_code,
                            linked_order_numbers=linked_orders,
                            blocking_operation_id=predecessor.id,
                            remaining_qty=remaining,
                            planned_finish=operation.planned_finish.date() if operation.planned_finish else None,
                            evidence_record_ids=(operation.id, predecessor.id, production.id),
                            explanation=(
                                f"{operation_code} is queued behind incomplete sequence "
                                f"{predecessor.sequence} ({predecessor_code}) in production order "
                                f"{production.production_number}."
                            ),
                        )
                    )

    severity_rank = {"high": 0, "medium": 1, "low": 2}
    return tuple(
        sorted(
            findings,
            key=lambda item: (
                severity_rank[item.severity],
                item.production_number,
                item.sequence,
                item.finding_type,
            ),
        )
    )


def _latest_balances(
    balances: tuple[InventoryBalance, ...],
    reference_date: date,
) -> tuple[InventoryBalance, ...]:
    latest: dict[tuple[UUID, UUID], InventoryBalance] = {}
    for balance in balances:
        if balance.as_of_at.date() > reference_date:
            continue
        key = (balance.material_id, balance.inventory_location_id)
        existing = latest.get(key)
        if existing is None or balance.as_of_at > existing.as_of_at:
            latest[key] = balance
    return tuple(latest.values())


def analyze_material_availability(
    data: FactoryAnalysisInput,
) -> tuple[tuple[MaterialAvailabilityFinding, ...], tuple[AnalysisCoverageWarning, ...]]:
    """Compare unallocated production material demand with current unreserved stock.

    Open purchase orders are reported as inbound context, but are not added to
    on-hand inventory. A promised delivery is not treated as received stock.
    """
    material_by_id = {item.id: item for item in data.materials}
    production_by_id = {item.id: item for item in data.production_orders}
    supplier_by_id = {item.id: item for item in data.suppliers}
    purchase_by_id = {item.id: item for item in data.purchase_orders}
    purchase_line_by_id = {item.id: item for item in data.purchase_order_lines}
    receipt_by_id = {item.id: item for item in data.goods_receipts}

    received_by_line: dict[UUID, Decimal] = {}
    receipt_line_ids_by_po_line: dict[UUID, list[UUID]] = {}
    for receipt_line in data.goods_receipt_lines:
        receipt = receipt_by_id.get(receipt_line.goods_receipt_id)
        po_line = purchase_line_by_id.get(receipt_line.purchase_order_line_id)
        if receipt is None or po_line is None or receipt.purchase_order_id != po_line.purchase_order_id:
            continue
        received_by_line[po_line.id] = (
            received_by_line.get(po_line.id, Decimal("0")) + receipt_line.received_qty
        )
        receipt_line_ids_by_po_line.setdefault(po_line.id, []).append(receipt_line.id)

    lines_by_material: dict[UUID, list[PurchaseOrderLine]] = {}
    for line in data.purchase_order_lines:
        lines_by_material.setdefault(line.material_id, []).append(line)

    requirements_by_material: dict[UUID, list[MaterialRequirement]] = {}
    for requirement in data.material_requirements:
        requirements_by_material.setdefault(requirement.material_id, []).append(requirement)

    snapshots = _latest_balances(data.inventory_balances, data.reference_date)
    balances_by_material: dict[UUID, list[InventoryBalance]] = {}
    for balance in snapshots:
        balances_by_material.setdefault(balance.material_id, []).append(balance)

    findings: list[MaterialAvailabilityFinding] = []
    warnings: list[AnalysisCoverageWarning] = []

    for material_id, requirements in requirements_by_material.items():
        material = material_by_id.get(material_id)
        if material is None:
            warnings.append(
                AnalysisCoverageWarning(
                    "missing_material_master",
                    f"Material requirements refer to unknown material {material_id}.",
                    material_id,
                )
            )
            continue

        incompatible_units = sorted({
            requirement.uom for requirement in requirements
            if requirement.uom.strip().casefold() != material.base_uom.strip().casefold()
        })
        material_balances = balances_by_material.get(material_id, [])
        incompatible_units.extend(sorted({
            balance.uom for balance in material_balances
            if balance.uom.strip().casefold() != material.base_uom.strip().casefold()
        }))
        material_po_lines = lines_by_material.get(material_id, [])
        incompatible_units.extend(sorted({
            line.uom for line in material_po_lines
            if line.uom.strip().casefold() != material.base_uom.strip().casefold()
        }))
        if incompatible_units:
            warnings.append(
                AnalysisCoverageWarning(
                    "unit_mismatch",
                    f"{material.material_code} mixes units that cannot be safely compared "
                    f"with base unit {material.base_uom}: {', '.join(sorted(set(incompatible_units)))}.",
                    material_id,
                )
            )
            findings.append(
                MaterialAvailabilityFinding(
                    material_id=material.id,
                    material_code=material.material_code,
                    material_name=material.name,
                    uom=material.base_uom,
                    status="insufficient_data",
                    required_qty=sum((item.required_qty for item in requirements), Decimal("0")),
                    allocated_qty=sum((item.allocated_qty for item in requirements), Decimal("0")),
                    unallocated_qty=sum(
                        (max(item.required_qty - item.allocated_qty, Decimal("0")) for item in requirements),
                        Decimal("0"),
                    ),
                    available_qty=None,
                    shortage_qty=None,
                    earliest_required_date=min(
                        (item.required_at.date() for item in requirements if item.required_at),
                        default=None,
                    ),
                    inbound=(),
                    evidence_record_ids=tuple(item.id for item in requirements),
                    explanation="A unit mismatch prevents a reliable material availability comparison.",
                )
            )
            continue

        current_balances = material_balances
        if not current_balances:
            warnings.append(
                AnalysisCoverageWarning(
                    "missing_inventory_snapshot",
                    f"No inventory snapshot at or before {data.reference_date.isoformat()} exists for {material.material_code}.",
                    material_id,
                )
            )
            available: Decimal | None = None
        else:
            available = sum(
                (balance.available_qty for balance in current_balances),
                Decimal("0"),
            )

        required = sum((item.required_qty for item in requirements), Decimal("0"))
        allocated = sum((item.allocated_qty for item in requirements), Decimal("0"))
        unallocated = sum(
            (max(item.required_qty - item.allocated_qty, Decimal("0")) for item in requirements),
            Decimal("0"),
        )
        earliest_need = min(
            (item.required_at.date() for item in requirements if item.required_at),
            default=None,
        )

        inbound: list[MaterialInboundEvidence] = []
        for line in material_po_lines:
            purchase = purchase_by_id.get(line.purchase_order_id)
            if purchase is None:
                continue
            received = received_by_line.get(line.id, Decimal("0"))
            open_qty = max(line.ordered_qty - received, Decimal("0"))
            if open_qty <= 0:
                continue
            supplier = supplier_by_id.get(purchase.supplier_id)
            late = (
                line.promised_date > earliest_need
                if line.promised_date is not None and earliest_need is not None
                else None
            )
            ids = [purchase.id, line.id]
            ids.extend(receipt_line_ids_by_po_line.get(line.id, []))
            inbound.append(
                MaterialInboundEvidence(
                    purchase_order_id=purchase.id,
                    purchase_order_number=purchase.po_number,
                    supplier_name=supplier.name if supplier else "Unknown supplier",
                    promised_date=line.promised_date,
                    ordered_qty=line.ordered_qty,
                    received_qty=received,
                    open_qty=open_qty,
                    late_for_earliest_need=late,
                    evidence_record_ids=tuple(ids),
                )
            )

        if available is None:
            status: MaterialStatus = "insufficient_data"
            shortage = None
            explanation = (
                f"{material.material_code} has {unallocated} {material.base_uom} of "
                "unallocated production demand, but no current inventory snapshot is available."
            )
        else:
            shortage = max(unallocated - available, Decimal("0"))
            status = "shortage" if shortage > 0 else "covered"
            if shortage > 0:
                explanation = (
                    f"{material.material_code} has {unallocated} {material.base_uom} "
                    f"of unallocated production demand and {available} {material.base_uom} "
                    f"of unreserved on-hand stock; the current-stock gap is {shortage} "
                    f"{material.base_uom}."
                )
            else:
                explanation = (
                    f"{material.material_code} has {unallocated} {material.base_uom} "
                    f"of unallocated production demand and {available} {material.base_uom} "
                    "of unreserved on-hand stock in the latest available snapshots."
                )

        if inbound:
            if any(item.late_for_earliest_need is True for item in inbound):
                explanation += " At least one open purchase-order line is promised after the earliest recorded material need."
            elif any(item.late_for_earliest_need is False for item in inbound):
                explanation += " Open purchase-order quantities are shown separately and are not counted as on-hand stock."

        evidence_ids = [item.id for item in requirements]
        evidence_ids.extend(balance.id for balance in current_balances)
        for item in inbound:
            evidence_ids.extend(item.evidence_record_ids)

        findings.append(
            MaterialAvailabilityFinding(
                material_id=material.id,
                material_code=material.material_code,
                material_name=material.name,
                uom=material.base_uom,
                status=status,
                required_qty=required,
                allocated_qty=allocated,
                unallocated_qty=unallocated,
                available_qty=available,
                shortage_qty=shortage,
                earliest_required_date=earliest_need,
                inbound=tuple(sorted(
                    inbound,
                    key=lambda item: (
                        item.promised_date or date.max,
                        item.purchase_order_number,
                    ),
                )),
                evidence_record_ids=tuple(dict.fromkeys(evidence_ids)),
                explanation=explanation,
            )
        )

    status_rank = {"shortage": 0, "insufficient_data": 1, "covered": 2}
    findings.sort(key=lambda item: (status_rank[item.status], item.material_code))
    return tuple(findings), tuple(warnings)


def analyze_factory(
    data: FactoryAnalysisInput,
    *,
    planning_start: date | None = None,
    horizon_days: int = 7,
) -> FactoryAnalysisReport:
    """Run production-flow, material-availability and initial capacity analysis."""
    _validate_company_scope(data)
    from factory_capacity_engine import analyze_capacity

    production = analyze_production_flow(data)
    materials, material_warnings = analyze_material_availability(data)
    capacity, capacity_warnings = analyze_capacity(
        data, planning_start=planning_start, horizon_days=horizon_days
    )
    from order_risk_engine import analyze_order_risk

    order_risks = analyze_order_risk(
        data,
        production_findings=production,
        material_findings=materials,
        capacity_findings=capacity,
    )
    return FactoryAnalysisReport(
        company_id=data.company_id,
        reference_date=data.reference_date,
        production_findings=production,
        material_findings=materials,
        capacity_findings=capacity,
        order_risk_findings=order_risks,
        coverage_warnings=(*material_warnings, *capacity_warnings),
    )


__all__ = [
    "AnalysisCoverageWarning",
    "CapacityDayFinding",
    "FactoryAnalysisError",
    "FactoryAnalysisInput",
    "FactoryAnalysisReport",
    "MaterialAvailabilityFinding",
    "MaterialInboundEvidence",
    "OrderRiskFinding",
    "ProductionFlowFinding",
    "analyze_factory",
    "analyze_material_availability",
    "analyze_production_flow",
    "load_factory_analysis_input",
]