from datetime import date, timedelta

from delivery_engine import calculate_days_late, calculate_days_until_delivery
from order_model import Order


TODAY = date(2026, 12, 13)


def make_order(delivery_date):
    return Order(
        order_id="TEST-001",
        customer="Test Customer",
        product="Test Product",
        quantity=1,
        delivery_date=delivery_date,
        status="In Progress",
    )


def test_days_until_delivery_is_positive_for_future_date():
    order = make_order(TODAY + timedelta(days=4))
    assert calculate_days_until_delivery(order, today=TODAY) == 4


def test_days_until_delivery_is_negative_for_overdue_date():
    order = make_order(TODAY - timedelta(days=3))
    assert calculate_days_until_delivery(order, today=TODAY) == -3


def test_days_late_is_zero_for_not_overdue_order():
    order = make_order(TODAY + timedelta(days=2))
    assert calculate_days_late(order, today=TODAY) == 0


def test_days_late_returns_positive_overdue_days():
    order = make_order(TODAY - timedelta(days=3))
    assert calculate_days_late(order, today=TODAY) == 3
