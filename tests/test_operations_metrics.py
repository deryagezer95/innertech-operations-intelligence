from datetime import date, timedelta

from operations_metrics import (
    calculate_confirmed_on_track_orders,
    calculate_high_priority_orders,
    calculate_total_orders,
    calculate_upcoming_deliveries,
)
from order_model import Order


TODAY = date(2026, 12, 13)


def make_order(order_id, delivery_date, status="In Progress", estimated_date=None):
    return Order(
        order_id=order_id,
        customer="Test Customer",
        product="Test Product",
        quantity=10,
        delivery_date=delivery_date,
        status=status,
        estimated_completion_date=estimated_date,
    )


def test_confirmed_on_track_counts_only_active_on_track_orders():
    completed = make_order("TEST-001", TODAY, status="Completed")
    overdue = make_order("TEST-002", TODAY - timedelta(days=2))
    forecast_risk = make_order(
        "TEST-003",
        TODAY + timedelta(days=5),
        estimated_date=TODAY + timedelta(days=7),
    )
    on_track = make_order(
        "TEST-004",
        TODAY + timedelta(days=5),
        estimated_date=TODAY + timedelta(days=3),
    )
    missing_estimate = make_order("TEST-005", TODAY + timedelta(days=5))

    orders = [completed, overdue, forecast_risk, on_track, missing_estimate]

    assert calculate_confirmed_on_track_orders(orders, today=TODAY) == 1


def test_total_orders_counts_all_orders():
    orders = [
        make_order("TEST-001", TODAY),
        make_order("TEST-002", TODAY, status="Completed"),
    ]
    assert calculate_total_orders(orders) == 2


def test_upcoming_deliveries_excludes_completed_orders():
    active = make_order(
        "TEST-001",
        TODAY + timedelta(days=2),
        estimated_date=TODAY + timedelta(days=1),
    )
    completed = make_order(
        "TEST-002",
        TODAY + timedelta(days=1),
        status="Completed",
    )

    assert calculate_upcoming_deliveries([active, completed], today=TODAY) == 1


def test_high_priority_counts_orders_at_least_seven_days_late():
    high = make_order("TEST-001", TODAY - timedelta(days=7))
    medium = make_order("TEST-002", TODAY - timedelta(days=6))

    assert calculate_high_priority_orders([high, medium], today=TODAY) == 1
