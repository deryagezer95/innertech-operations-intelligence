from datetime import date, datetime, time, timezone
from decimal import Decimal
from uuid import UUID

import pytest

from domain_models import (
    Company,
    Customer,
    Product,
    ProductionOrder,
    ProductionOrderDemand,
    SalesOrder,
    SalesOrderLine,
    Site,
    Machine,
    WorkCenter,
    Routing,
    RoutingOperation,
    WorkOrderOperation,
    OperationEvent,
    WorkCalendar,
    Shift,
    CalendarException,
    DowntimeEvent,
    Material,
    BillOfMaterial,
    BillOfMaterialLine,
    MaterialRequirement,
    InventoryLocation,
    InventoryBalance,
    Supplier,
    PurchaseOrder,
    PurchaseOrderLine,
    GoodsReceipt,
    GoodsReceiptLine,
    SourceSystem,
    MappingProfile,
    ImportBatch,
    SourceRecord,
)


def test_company_generates_uuid_and_keeps_configuration():
    company = Company(
        name="InnerTech Demo Factory",
        base_currency="TRY",
        default_timezone="Europe/Istanbul",
    )

    assert isinstance(company.id, UUID)
    assert company.name == "InnerTech Demo Factory"
    assert company.base_currency == "TRY"


def test_company_rejects_invalid_currency():
    with pytest.raises(ValueError, match="3-letter uppercase"):
        Company("Factory", "try", "Europe/Istanbul")


def test_site_requires_company_and_named_location():
    company = Company("Factory", "TRY", "Europe/Istanbul")
    site = Site(company.id, "MERSIN-01", "Mersin Plant", "Europe/Istanbul")

    assert site.company_id == company.id
    assert site.code == "MERSIN-01"


def test_customer_and_product_are_scoped_to_company():
    company = Company("Factory", "TRY", "Europe/Istanbul")
    customer = Customer(company.id, "CUST-001", "Demo Customer")
    product = Product(company.id, "SKU-001", "Steel Part", "finished_good", "piece")

    assert customer.company_id == company.id
    assert product.company_id == company.id
    assert customer.active is True
    assert product.base_uom == "piece"


def test_customer_rejects_blank_name():
    company = Company("Factory", "TRY", "Europe/Istanbul")

    with pytest.raises(ValueError, match="name"):
        Customer(company.id, "CUST-001", "  ")


def test_sales_order_preserves_header_relationships_and_dates():
    company = Company("Factory", "TRY", "Europe/Istanbul")
    site = Site(company.id, "S1", "Main Plant", "Europe/Istanbul")
    customer = Customer(company.id, "C1", "Customer One")
    order = SalesOrder(
        company_id=company.id,
        site_id=site.id,
        customer_id=customer.id,
        order_number="SO-100",
        order_date=date(2026, 12, 1),
        requested_delivery_date=date(2026, 12, 20),
        status="open",
        currency="TRY",
    )

    assert order.customer_id == customer.id
    assert order.site_id == site.id
    assert order.requested_delivery_date > order.order_date


def test_sales_order_rejects_delivery_before_order_date():
    company = Company("Factory", "TRY", "Europe/Istanbul")
    site = Site(company.id, "S1", "Main Plant", "Europe/Istanbul")
    customer = Customer(company.id, "C1", "Customer One")

    with pytest.raises(ValueError, match="cannot be before"):
        SalesOrder(
            company.id,
            site.id,
            customer.id,
            "SO-101",
            date(2026, 12, 10),
            date(2026, 12, 9),
            "open",
            "TRY",
        )


def test_sales_order_line_supports_fractional_quantities():
    order_id = UUID("00000000-0000-0000-0000-000000000001")
    product_id = UUID("00000000-0000-0000-0000-000000000002")
    line = SalesOrderLine(
        sales_order_id=order_id,
        line_number=1,
        product_id=product_id,
        ordered_qty=Decimal("125.750"),
        uom="kg",
        unit_price=Decimal("12.50"),
    )

    assert line.ordered_qty == Decimal("125.750")
    assert line.uom == "kg"


def test_sales_order_line_rejects_zero_quantity():
    with pytest.raises(ValueError, match="greater than zero"):
        SalesOrderLine(
            UUID(int=1), 1, UUID(int=2), Decimal("0"), "piece"
        )


def test_production_order_tracks_planned_and_completed_quantity():
    company = Company("Factory", "TRY", "Europe/Istanbul")
    site = Site(company.id, "S1", "Main Plant", "Europe/Istanbul")
    product = Product(company.id, "SKU-01", "Part", "finished_good", "piece")
    production = ProductionOrder(
        company_id=company.id,
        site_id=site.id,
        production_number="MO-100",
        product_id=product.id,
        planned_qty=Decimal("1000"),
        completed_qty=Decimal("250"),
        status="in_progress",
        planned_start=datetime(2026, 12, 14, 8, tzinfo=timezone.utc),
        planned_finish=datetime(2026, 12, 15, 16, tzinfo=timezone.utc),
    )

    assert production.completed_qty == Decimal("250")
    assert production.planned_qty == Decimal("1000")


def test_production_order_rejects_completed_quantity_above_plan():
    with pytest.raises(ValueError, match="cannot exceed"):
        ProductionOrder(
            UUID(int=1),
            UUID(int=2),
            "MO-101",
            UUID(int=3),
            Decimal("10"),
            Decimal("11"),
            "complete",
        )


def test_production_order_demand_links_production_to_customer_order_line():
    demand = ProductionOrderDemand(
        production_order_id=UUID(int=1),
        sales_order_line_id=UUID(int=2),
        allocated_qty=Decimal("40.5"),
        uom="kg",
    )

    assert demand.allocated_qty == Decimal("40.5")
    assert demand.production_order_id != demand.sales_order_line_id


def test_production_order_requires_planned_quantity_greater_than_zero():
    with pytest.raises(ValueError, match="greater than zero"):
        ProductionOrder(
            UUID(int=1),
            UUID(int=2),
            "MO-102",
            UUID(int=3),
            Decimal("0"),
            Decimal("0"),
            "planned",
        )


def test_work_center_belongs_to_site_and_has_capacity_unit():
    company = Company("Factory", "TRY", "Europe/Istanbul")
    site = Site(company.id, "S1", "Main Plant", "Europe/Istanbul")
    center = WorkCenter(site.id, "WC-CUT", "Cutting", "machine_hours")

    assert isinstance(center.id, UUID)
    assert center.site_id == site.id
    assert center.capacity_uom == "machine_hours"
    assert center.active is True


def test_work_center_rejects_blank_capacity_unit():
    with pytest.raises(ValueError, match="capacity_uom"):
        WorkCenter(UUID(int=1), "WC-01", "Cutting", "  ")


def test_machine_is_assigned_to_a_work_center():
    company = Company("Factory", "TRY", "Europe/Istanbul")
    site = Site(company.id, "S1", "Main Plant", "Europe/Istanbul")
    center = WorkCenter(site.id, "WC-CUT", "Cutting", "machine_hours")
    machine = Machine(
        site_id=site.id,
        work_center_id=center.id,
        code="CNC-01",
        name="CNC Cutter 1",
        machine_type="cnc",
    )

    assert machine.site_id == site.id
    assert machine.work_center_id == center.id
    assert machine.active is True


def test_machine_rejects_blank_machine_type():
    with pytest.raises(ValueError, match="machine_type"):
        Machine(
            UUID(int=1),
            UUID(int=2),
            "M-01",
            "Machine One",
            "  ",
        )


def test_inactive_machine_and_work_center_are_preserved():
    site_id = UUID(int=1)
    center = WorkCenter(
        site_id, "WC-OLD", "Retired Cell", "machine_hours", active=False
    )
    machine = Machine(
        site_id,
        center.id,
        "M-OLD",
        "Retired Machine",
        "lathe",
        active=False,
    )

    assert center.active is False
    assert machine.active is False


def test_routing_defines_effective_product_process():
    product_id = UUID(int=101)
    routing = Routing(
        product_id=product_id,
        version="1.0",
        status="active",
        effective_from=date(2026, 1, 1),
        effective_to=date(2026, 12, 31),
    )

    assert isinstance(routing.id, UUID)
    assert routing.product_id == product_id
    assert routing.version == "1.0"
    assert routing.effective_to == date(2026, 12, 31)


def test_routing_allows_open_ended_effectivity():
    routing = Routing(
        UUID(int=101),
        "2.0",
        "active",
        date(2026, 1, 1),
    )

    assert routing.effective_to is None


def test_routing_rejects_end_date_before_start_date():
    with pytest.raises(ValueError, match="effective_to cannot be before"):
        Routing(
            UUID(int=101),
            "1.0",
            "active",
            date(2026, 12, 31),
            date(2026, 1, 1),
        )


def test_routing_rejects_blank_version():
    with pytest.raises(ValueError, match="version"):
        Routing(UUID(int=101), "  ", "active", date(2026, 1, 1))


def test_routing_operation_defines_ordered_work_center_step():
    operation = RoutingOperation(
        routing_id=UUID(int=101),
        sequence=20,
        operation_code="CUT",
        work_center_id=UUID(int=202),
        setup_time_seconds=Decimal("300"),
        cycle_time_seconds=Decimal("12.5"),
        output_uom="piece",
    )

    assert isinstance(operation.id, UUID)
    assert operation.sequence == 20
    assert operation.setup_time_seconds == Decimal("300")
    assert operation.cycle_time_seconds == Decimal("12.5")


def test_routing_operation_allows_zero_setup_time():
    operation = RoutingOperation(
        UUID(int=101),
        10,
        "PACK",
        UUID(int=202),
        Decimal("0"),
        Decimal("4"),
        "box",
    )

    assert operation.setup_time_seconds == Decimal("0")


def test_routing_operation_rejects_zero_sequence():
    with pytest.raises(ValueError, match="sequence must be greater than zero"):
        RoutingOperation(
            UUID(int=101),
            0,
            "CUT",
            UUID(int=202),
            Decimal("0"),
            Decimal("5"),
            "piece",
        )


def test_routing_operation_rejects_negative_setup_time():
    with pytest.raises(ValueError, match="setup_time_seconds cannot be negative"):
        RoutingOperation(
            UUID(int=101),
            10,
            "CUT",
            UUID(int=202),
            Decimal("-1"),
            Decimal("5"),
            "piece",
        )


def test_routing_operation_rejects_negative_cycle_time():
    with pytest.raises(ValueError, match="cycle_time_seconds cannot be negative"):
        RoutingOperation(
            UUID(int=101),
            10,
            "CUT",
            UUID(int=202),
            Decimal("0"),
            Decimal("-5"),
            "piece",
        )


def test_routing_operation_requires_output_unit():
    with pytest.raises(ValueError, match="output_uom"):
        RoutingOperation(
            UUID(int=101),
            10,
            "CUT",
            UUID(int=202),
            Decimal("0"),
            Decimal("5"),
            " ",
        )


def test_work_order_operation_tracks_planned_and_actual_execution():
    operation = WorkOrderOperation(
        production_order_id=UUID(int=301),
        routing_operation_id=UUID(int=302),
        sequence=10,
        work_center_id=UUID(int=303),
        planned_qty=Decimal("250"),
        completed_qty=Decimal("125.5"),
        status="in_progress",
        machine_id=UUID(int=304),
        planned_start=datetime(2026, 12, 14, 8, tzinfo=timezone.utc),
        planned_finish=datetime(2026, 12, 14, 16, tzinfo=timezone.utc),
        actual_start=datetime(2026, 12, 14, 8, 30, tzinfo=timezone.utc),
    )

    assert isinstance(operation.id, UUID)
    assert operation.sequence == 10
    assert operation.completed_qty == Decimal("125.5")
    assert operation.machine_id == UUID(int=304)
    assert operation.actual_finish is None


def test_work_order_operation_allows_unassigned_machine():
    operation = WorkOrderOperation(
        UUID(int=301),
        UUID(int=302),
        10,
        UUID(int=303),
        Decimal("100"),
        Decimal("0"),
        "planned",
    )

    assert operation.machine_id is None


def test_work_order_operation_rejects_zero_sequence():
    with pytest.raises(ValueError, match="sequence must be greater than zero"):
        WorkOrderOperation(
            UUID(int=301),
            UUID(int=302),
            0,
            UUID(int=303),
            Decimal("10"),
            Decimal("0"),
            "planned",
        )


def test_work_order_operation_rejects_zero_planned_quantity():
    with pytest.raises(ValueError, match="greater than zero"):
        WorkOrderOperation(
            UUID(int=301),
            UUID(int=302),
            10,
            UUID(int=303),
            Decimal("0"),
            Decimal("0"),
            "planned",
        )


def test_work_order_operation_rejects_completed_quantity_above_plan():
    with pytest.raises(ValueError, match="cannot exceed"):
        WorkOrderOperation(
            UUID(int=301),
            UUID(int=302),
            10,
            UUID(int=303),
            Decimal("10"),
            Decimal("11"),
            "complete",
        )


def test_work_order_operation_rejects_planned_finish_before_start():
    with pytest.raises(ValueError, match="planned_finish cannot be before"):
        WorkOrderOperation(
            UUID(int=301),
            UUID(int=302),
            10,
            UUID(int=303),
            Decimal("10"),
            Decimal("0"),
            "planned",
            planned_start=datetime(2026, 12, 14, 16, tzinfo=timezone.utc),
            planned_finish=datetime(2026, 12, 14, 8, tzinfo=timezone.utc),
        )


def test_work_order_operation_rejects_actual_finish_before_start():
    with pytest.raises(ValueError, match="actual_finish cannot be before"):
        WorkOrderOperation(
            UUID(int=301),
            UUID(int=302),
            10,
            UUID(int=303),
            Decimal("10"),
            Decimal("10"),
            "complete",
            actual_start=datetime(2026, 12, 14, 16, tzinfo=timezone.utc),
            actual_finish=datetime(2026, 12, 14, 8, tzinfo=timezone.utc),
        )


def test_work_order_operation_requires_timezone_aware_timestamps():
    with pytest.raises(ValueError, match="planned_start must include timezone"):
        WorkOrderOperation(
            UUID(int=301),
            UUID(int=302),
            10,
            UUID(int=303),
            Decimal("10"),
            Decimal("0"),
            "planned",
            planned_start=datetime(2026, 12, 14, 8),
        )


def test_operation_event_records_quantity_and_reason():
    event = OperationEvent(
        work_order_operation_id=UUID(int=401),
        event_type="quantity_reported",
        occurred_at=datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
        quantity=Decimal("25.5"),
        reason_code="SHIFT_REPORT",
        notes="Morning shift output",
    )

    assert isinstance(event.id, UUID)
    assert event.quantity == Decimal("25.5")
    assert event.reason_code == "SHIFT_REPORT"


def test_operation_event_allows_event_without_quantity():
    event = OperationEvent(
        UUID(int=401),
        "paused",
        datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
        reason_code="MATERIAL_WAIT",
    )

    assert event.quantity is None
    assert event.reason_code == "MATERIAL_WAIT"


def test_operation_event_rejects_blank_event_type():
    with pytest.raises(ValueError, match="event_type"):
        OperationEvent(
            UUID(int=401),
            " ",
            datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
        )


def test_operation_event_requires_timezone_aware_timestamp():
    with pytest.raises(ValueError, match="occurred_at must include timezone"):
        OperationEvent(
            UUID(int=401),
            "started",
            datetime(2026, 12, 14, 10),
        )


def test_operation_event_rejects_negative_quantity():
    with pytest.raises(ValueError, match="quantity cannot be negative"):
        OperationEvent(
            UUID(int=401),
            "quantity_reported",
            datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
            quantity=Decimal("-1"),
        )


def test_operation_event_rejects_blank_reason_code():
    with pytest.raises(ValueError, match="reason_code"):
        OperationEvent(
            UUID(int=401),
            "paused",
            datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
            reason_code=" ",
        )


def test_work_calendar_belongs_to_site_and_has_timezone():
    calendar = WorkCalendar(UUID(int=501), "Main Plant Calendar", "Europe/Istanbul")

    assert isinstance(calendar.id, UUID)
    assert calendar.site_id == UUID(int=501)
    assert calendar.timezone == "Europe/Istanbul"


def test_work_calendar_rejects_blank_timezone():
    with pytest.raises(ValueError, match="timezone"):
        WorkCalendar(UUID(int=501), "Main Calendar", " ")


def test_shift_defines_local_weekday_and_time_window():
    shift = Shift(
        work_calendar_id=UUID(int=502),
        name="Day Shift",
        weekday=0,
        start_local_time=time(8, 0),
        end_local_time=time(17, 0),
        effective_from=date(2026, 1, 1),
    )

    assert shift.weekday == 0
    assert shift.ends_next_day is False
    assert shift.start_local_time == time(8, 0)


def test_shift_supports_overnight_work():
    shift = Shift(
        UUID(int=502),
        "Night Shift",
        4,
        time(22, 0),
        time(6, 0),
        date(2026, 1, 1),
    )

    assert shift.ends_next_day is True


def test_shift_rejects_weekday_outside_seven_day_range():
    with pytest.raises(ValueError, match="weekday must be between"):
        Shift(
            UUID(int=502),
            "Invalid Shift",
            7,
            time(8, 0),
            time(17, 0),
            date(2026, 1, 1),
        )


def test_shift_rejects_identical_start_and_end_times():
    with pytest.raises(ValueError, match="same start and end"):
        Shift(
            UUID(int=502),
            "Zero Shift",
            0,
            time(8, 0),
            time(8, 0),
            date(2026, 1, 1),
        )


def test_shift_rejects_invalid_effective_date_range():
    with pytest.raises(ValueError, match="effective_to cannot be before"):
        Shift(
            UUID(int=502),
            "Invalid Date Shift",
            0,
            time(8, 0),
            time(17, 0),
            date(2026, 12, 31),
            date(2026, 1, 1),
        )


def test_calendar_exception_records_timezone_aware_closure():
    exception = CalendarException(
        work_calendar_id=UUID(int=502),
        start_at=datetime(2026, 12, 25, 0, tzinfo=timezone.utc),
        end_at=datetime(2026, 12, 26, 0, tzinfo=timezone.utc),
        exception_type="holiday",
        reason="Public holiday",
    )

    assert isinstance(exception.id, UUID)
    assert exception.exception_type == "holiday"
    assert exception.end_at > exception.start_at


def test_calendar_exception_rejects_naive_timestamps():
    with pytest.raises(ValueError, match="start_at must include timezone"):
        CalendarException(
            UUID(int=502),
            datetime(2026, 12, 25, 0),
            datetime(2026, 12, 26, 0, tzinfo=timezone.utc),
            "holiday",
        )


def test_calendar_exception_rejects_end_before_start():
    with pytest.raises(ValueError, match="end_at must be after"):
        CalendarException(
            UUID(int=502),
            datetime(2026, 12, 26, 0, tzinfo=timezone.utc),
            datetime(2026, 12, 25, 0, tzinfo=timezone.utc),
            "closure",
        )


def test_calendar_exception_rejects_blank_reason():
    with pytest.raises(ValueError, match="reason"):
        CalendarException(
            UUID(int=502),
            datetime(2026, 12, 25, 0, tzinfo=timezone.utc),
            datetime(2026, 12, 26, 0, tzinfo=timezone.utc),
            "closure",
            " ",
        )


def test_downtime_event_can_reference_machine_and_work_center():
    event = DowntimeEvent(
        site_id=UUID(int=601),
        start_at=datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
        downtime_type="unplanned",
        machine_id=UUID(int=602),
        work_center_id=UUID(int=603),
        end_at=datetime(2026, 12, 14, 11, tzinfo=timezone.utc),
        planned=False,
        reason_code="MECHANICAL_FAILURE",
    )

    assert isinstance(event.id, UUID)
    assert event.machine_id == UUID(int=602)
    assert event.work_center_id == UUID(int=603)
    assert event.planned is False


def test_downtime_event_can_reference_only_a_work_center():
    event = DowntimeEvent(
        site_id=UUID(int=601),
        start_at=datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
        downtime_type="planned_maintenance",
        work_center_id=UUID(int=603),
    )

    assert event.machine_id is None
    assert event.end_at is None


def test_downtime_event_rejects_missing_machine_and_work_center():
    with pytest.raises(ValueError, match="must reference a machine or work center"):
        DowntimeEvent(
            UUID(int=601),
            datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
            "unplanned",
        )


def test_downtime_event_rejects_naive_timestamps():
    with pytest.raises(ValueError, match="start_at must include timezone"):
        DowntimeEvent(
            UUID(int=601),
            datetime(2026, 12, 14, 10),
            "unplanned",
            machine_id=UUID(int=602),
        )


def test_downtime_event_rejects_end_before_start():
    with pytest.raises(ValueError, match="end_at must be after"):
        DowntimeEvent(
            UUID(int=601),
            datetime(2026, 12, 14, 11, tzinfo=timezone.utc),
            "unplanned",
            machine_id=UUID(int=602),
            end_at=datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
        )


def test_downtime_event_preserves_open_downtime():
    event = DowntimeEvent(
        UUID(int=601),
        datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
        "unplanned",
        machine_id=UUID(int=602),
        planned=False,
    )

    assert event.end_at is None
    assert event.planned is False


def test_downtime_event_rejects_blank_reason_code():
    with pytest.raises(ValueError, match="reason_code"):
        DowntimeEvent(
            UUID(int=601),
            datetime(2026, 12, 14, 10, tzinfo=timezone.utc),
            "unplanned",
            machine_id=UUID(int=602),
            reason_code=" ",
        )


def test_material_stores_company_scoped_code_and_base_unit():
    material = Material(
        company_id=UUID(int=701),
        material_code="STEEL-001",
        name="Steel Sheet",
        base_uom="kg",
    )

    assert isinstance(material.id, UUID)
    assert material.material_code == "STEEL-001"
    assert material.base_uom == "kg"
    assert material.active is True


def test_material_rejects_blank_base_unit():
    with pytest.raises(ValueError, match="base_uom"):
        Material(UUID(int=701), "MAT-01", "Material", " ")


def test_bill_of_material_defines_product_version_and_validity():
    bom = BillOfMaterial(
        product_id=UUID(int=702),
        version="A",
        status="active",
        effective_from=date(2026, 1, 1),
        effective_to=date(2026, 12, 31),
    )

    assert isinstance(bom.id, UUID)
    assert bom.version == "A"
    assert bom.effective_to == date(2026, 12, 31)


def test_bill_of_material_rejects_invalid_validity_range():
    with pytest.raises(ValueError, match="effective_to cannot be before"):
        BillOfMaterial(
            UUID(int=702),
            "A",
            "active",
            date(2026, 12, 31),
            date(2026, 1, 1),
        )


def test_bill_of_material_line_supports_fractional_material_usage():
    line = BillOfMaterialLine(
        bom_id=UUID(int=703),
        line_number=1,
        material_id=UUID(int=701),
        quantity_per=Decimal("2.375"),
        uom="kg",
        scrap_factor=Decimal("0.05"),
    )

    assert line.quantity_per == Decimal("2.375")
    assert line.scrap_factor == Decimal("0.05")


def test_bill_of_material_line_rejects_zero_quantity_per():
    with pytest.raises(ValueError, match="greater than zero"):
        BillOfMaterialLine(
            UUID(int=703), 1, UUID(int=701), Decimal("0"), "kg"
        )


def test_bill_of_material_line_rejects_negative_scrap_factor():
    with pytest.raises(ValueError, match="scrap_factor cannot be negative"):
        BillOfMaterialLine(
            UUID(int=703),
            1,
            UUID(int=701),
            Decimal("2"),
            "kg",
            Decimal("-0.1"),
        )


def test_bill_of_material_line_rejects_invalid_line_number():
    with pytest.raises(ValueError, match="line_number must be greater than zero"):
        BillOfMaterialLine(
            UUID(int=703), 0, UUID(int=701), Decimal("2"), "kg"
        )


def test_material_requirement_tracks_required_and_allocated_quantities():
    requirement = MaterialRequirement(
        production_order_id=UUID(int=704),
        material_id=UUID(int=701),
        required_qty=Decimal("120.5"),
        allocated_qty=Decimal("80"),
        uom="kg",
        required_at=datetime(2026, 12, 15, 7, tzinfo=timezone.utc),
        work_order_operation_id=UUID(int=705),
    )

    assert isinstance(requirement.id, UUID)
    assert requirement.required_qty == Decimal("120.5")
    assert requirement.allocated_qty == Decimal("80")
    assert requirement.work_order_operation_id == UUID(int=705)


def test_material_requirement_allows_unallocated_demand_without_operation_link():
    requirement = MaterialRequirement(
        UUID(int=704),
        UUID(int=701),
        Decimal("50"),
        Decimal("0"),
        "piece",
    )

    assert requirement.allocated_qty == Decimal("0")
    assert requirement.work_order_operation_id is None


def test_material_requirement_rejects_allocation_above_requirement():
    with pytest.raises(ValueError, match="allocated_qty cannot exceed"):
        MaterialRequirement(
            UUID(int=704),
            UUID(int=701),
            Decimal("10"),
            Decimal("11"),
            "piece",
        )


def test_material_requirement_rejects_naive_required_timestamp():
    with pytest.raises(ValueError, match="required_at must include timezone"):
        MaterialRequirement(
            UUID(int=704),
            UUID(int=701),
            Decimal("10"),
            Decimal("0"),
            "piece",
            datetime(2026, 12, 15, 7),
        )


def test_inventory_location_belongs_to_site():
    location = InventoryLocation(
        site_id=UUID(int=801),
        code="RAW-MAT",
        name="Raw Materials Warehouse",
    )

    assert isinstance(location.id, UUID)
    assert location.site_id == UUID(int=801)
    assert location.code == "RAW-MAT"


def test_inventory_location_rejects_blank_name():
    with pytest.raises(ValueError, match="name"):
        InventoryLocation(UUID(int=801), "RAW-MAT", " ")


def test_inventory_balance_calculates_available_quantity():
    balance = InventoryBalance(
        material_id=UUID(int=802),
        inventory_location_id=UUID(int=803),
        on_hand_qty=Decimal("150.5"),
        reserved_qty=Decimal("35.25"),
        uom="kg",
        as_of_at=datetime(2026, 12, 14, 8, tzinfo=timezone.utc),
    )

    assert balance.available_qty == Decimal("115.25")


def test_inventory_balance_allows_zero_reservations():
    balance = InventoryBalance(
        UUID(int=802),
        UUID(int=803),
        Decimal("20"),
        Decimal("0"),
        "piece",
        datetime(2026, 12, 14, 8, tzinfo=timezone.utc),
    )

    assert balance.available_qty == Decimal("20")


def test_inventory_balance_rejects_negative_on_hand_quantity():
    with pytest.raises(ValueError, match="on_hand_qty cannot be negative"):
        InventoryBalance(
            UUID(int=802),
            UUID(int=803),
            Decimal("-1"),
            Decimal("0"),
            "kg",
            datetime(2026, 12, 14, 8, tzinfo=timezone.utc),
        )


def test_inventory_balance_rejects_reserved_quantity_above_on_hand():
    with pytest.raises(ValueError, match="reserved_qty cannot exceed"):
        InventoryBalance(
            UUID(int=802),
            UUID(int=803),
            Decimal("10"),
            Decimal("11"),
            "kg",
            datetime(2026, 12, 14, 8, tzinfo=timezone.utc),
        )


def test_inventory_balance_requires_timezone_aware_snapshot_time():
    with pytest.raises(ValueError, match="as_of_at must include timezone"):
        InventoryBalance(
            UUID(int=802),
            UUID(int=803),
            Decimal("10"),
            Decimal("2"),
            "kg",
            datetime(2026, 12, 14, 8),
        )


def test_supplier_stores_company_scoped_identity():
    supplier = Supplier(UUID(int=804), "SUP-001", "Steel Supplier")

    assert isinstance(supplier.id, UUID)
    assert supplier.company_id == UUID(int=804)
    assert supplier.active is True


def test_supplier_rejects_blank_supplier_code():
    with pytest.raises(ValueError, match="supplier_code"):
        Supplier(UUID(int=804), " ", "Supplier")


def test_supplier_rejects_blank_name():
    with pytest.raises(ValueError, match="name"):
        Supplier(UUID(int=804), "SUP-001", " ")


def test_purchase_order_records_supplier_site_and_currency():
    purchase_order = PurchaseOrder(
        company_id=UUID(int=805),
        site_id=UUID(int=806),
        supplier_id=UUID(int=804),
        po_number="PO-2026-001",
        order_date=date(2026, 12, 10),
        status="open",
        currency="EUR",
    )

    assert isinstance(purchase_order.id, UUID)
    assert purchase_order.supplier_id == UUID(int=804)
    assert purchase_order.currency == "EUR"


def test_purchase_order_rejects_invalid_currency():
    with pytest.raises(ValueError, match="3-letter uppercase"):
        PurchaseOrder(
            UUID(int=805),
            UUID(int=806),
            UUID(int=804),
            "PO-001",
            date(2026, 12, 10),
            "open",
            "eur",
        )


def test_purchase_order_rejects_blank_number():
    with pytest.raises(ValueError, match="po_number"):
        PurchaseOrder(
            UUID(int=805),
            UUID(int=806),
            UUID(int=804),
            " ",
            date(2026, 12, 10),
            "open",
            "TRY",
        )


def test_purchase_order_line_supports_fractional_order_quantity():
    line = PurchaseOrderLine(
        purchase_order_id=UUID(int=807),
        line_number=1,
        material_id=UUID(int=802),
        ordered_qty=Decimal("250.75"),
        uom="kg",
        promised_date=date(2026, 12, 20),
    )

    assert isinstance(line.id, UUID)
    assert line.ordered_qty == Decimal("250.75")
    assert line.promised_date == date(2026, 12, 20)


def test_purchase_order_line_rejects_zero_quantity():
    with pytest.raises(ValueError, match="greater than zero"):
        PurchaseOrderLine(
            UUID(int=807), 1, UUID(int=802), Decimal("0"), "kg"
        )


def test_purchase_order_line_rejects_invalid_line_number():
    with pytest.raises(ValueError, match="line_number must be greater than zero"):
        PurchaseOrderLine(
            UUID(int=807), 0, UUID(int=802), Decimal("10"), "kg"
        )


def test_goods_receipt_records_timezone_aware_receipt():
    receipt = GoodsReceipt(
        purchase_order_id=UUID(int=807),
        received_at=datetime(2026, 12, 19, 10, tzinfo=timezone.utc),
        supplier_document_number="DELIVERY-556",
    )

    assert isinstance(receipt.id, UUID)
    assert receipt.purchase_order_id == UUID(int=807)
    assert receipt.supplier_document_number == "DELIVERY-556"


def test_goods_receipt_rejects_naive_receipt_timestamp():
    with pytest.raises(ValueError, match="received_at must include timezone"):
        GoodsReceipt(
            UUID(int=807),
            datetime(2026, 12, 19, 10),
        )


def test_goods_receipt_line_records_partial_delivery():
    receipt_line = GoodsReceiptLine(
        goods_receipt_id=UUID(int=808),
        purchase_order_line_id=UUID(int=809),
        inventory_location_id=UUID(int=803),
        received_qty=Decimal("75.5"),
        uom="kg",
    )

    assert isinstance(receipt_line.id, UUID)
    assert receipt_line.received_qty == Decimal("75.5")
    assert receipt_line.inventory_location_id == UUID(int=803)


def test_goods_receipt_line_rejects_zero_received_quantity():
    with pytest.raises(ValueError, match="greater than zero"):
        GoodsReceiptLine(
            UUID(int=808),
            UUID(int=809),
            UUID(int=803),
            Decimal("0"),
            "kg",
        )


def test_goods_receipt_line_rejects_blank_unit():
    with pytest.raises(ValueError, match="uom"):
        GoodsReceiptLine(
            UUID(int=808),
            UUID(int=809),
            UUID(int=803),
            Decimal("10"),
            " ",
        )


def test_source_system_identifies_company_data_origin():
    source = SourceSystem(
        company_id=UUID(int=901),
        name="Factory ERP Export",
        system_type="erp",
    )

    assert isinstance(source.id, UUID)
    assert source.company_id == UUID(int=901)
    assert source.system_type == "erp"


def test_source_system_rejects_blank_name():
    with pytest.raises(ValueError, match="name"):
        SourceSystem(UUID(int=901), " ", "erp")


def test_mapping_profile_stores_column_mapping_and_version():
    profile = MappingProfile(
        company_id=UUID(int=901),
        name="ERP Orders v1",
        version=1,
        source_system_id=UUID(int=902),
        mapping_definition=(
            ("Order No", "order_number"),
            ("Requested Date", "requested_delivery_date"),
        ),
    )

    assert isinstance(profile.id, UUID)
    assert profile.version == 1
    assert profile.mapping_definition[0] == ("Order No", "order_number")


def test_mapping_profile_rejects_zero_version():
    with pytest.raises(ValueError, match="version must be greater than zero"):
        MappingProfile(
            UUID(int=901),
            "Invalid Mapping",
            0,
            (("Order", "order_number"),),
        )


def test_mapping_profile_rejects_empty_mapping():
    with pytest.raises(ValueError, match="mapping_definition cannot be empty"):
        MappingProfile(UUID(int=901), "Empty Mapping", 1, ())


def test_mapping_profile_rejects_duplicate_source_columns_case_insensitively():
    with pytest.raises(ValueError, match="duplicate source fields"):
        MappingProfile(
            UUID(int=901),
            "Duplicate Mapping",
            1,
            (
                ("Order No", "order_number"),
                (" order no ", "external_order_number"),
            ),
        )


def test_mapping_profile_rejects_blank_canonical_field():
    with pytest.raises(ValueError, match="canonical_field"):
        MappingProfile(
            UUID(int=901),
            "Invalid Mapping",
            1,
            (("Order No", " "),),
        )


def test_import_batch_records_source_checksum_and_import_time():
    batch = ImportBatch(
        company_id=UUID(int=901),
        source_file_name="orders.xlsx",
        checksum="sha256:abc123",
        status="validated",
        imported_at=datetime(2026, 12, 14, 9, tzinfo=timezone.utc),
        source_system_id=UUID(int=902),
    )

    assert isinstance(batch.id, UUID)
    assert batch.source_file_name == "orders.xlsx"
    assert batch.checksum == "sha256:abc123"
    assert batch.status == "validated"


def test_import_batch_rejects_blank_checksum():
    with pytest.raises(ValueError, match="checksum"):
        ImportBatch(
            UUID(int=901),
            "orders.xlsx",
            " ",
            "received",
            datetime(2026, 12, 14, 9, tzinfo=timezone.utc),
        )


def test_import_batch_requires_timezone_aware_import_time():
    with pytest.raises(ValueError, match="imported_at must include timezone"):
        ImportBatch(
            UUID(int=901),
            "orders.xlsx",
            "sha256:abc123",
            "received",
            datetime(2026, 12, 14, 9),
        )


def test_source_record_tracks_workbook_sheet_and_row():
    record = SourceRecord(
        import_batch_id=UUID(int=903),
        row_number=7,
        raw_payload='{"Order No":"SO-100","Qty":"25"}',
        sheet_name="Open Orders",
        source_record_key="SO-100",
    )

    assert isinstance(record.id, UUID)
    assert record.row_number == 7
    assert record.sheet_name == "Open Orders"
    assert record.source_record_key == "SO-100"


def test_source_record_rejects_zero_row_number():
    with pytest.raises(ValueError, match="row_number must be greater than zero"):
        SourceRecord(UUID(int=903), 0, '{"Order No":"SO-100"}')


def test_source_record_rejects_blank_raw_payload():
    with pytest.raises(ValueError, match="raw_payload"):
        SourceRecord(UUID(int=903), 1, " ")
