from datetime import date, datetime, timezone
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
