from datetime import date, timedelta

from order_model import Order
from priority_engine import calculate_priority


def make_order(delivery_date, status="In Progress"):
    return Order(
        order_id="TEST-001",
        customer="Test Customer",
        product="Test Product",
        quantity=10,
        delivery_date=delivery_date,
        status=status,
    )


def test_completed_order_is_low():
    order = make_order(date(2026, 12, 13), status="Completed")
    assert calculate_priority(order, today=date(2026, 12, 13)) == "LOW"


def test_completed_status_is_case_and_space_insensitive():
    order = make_order(date(2026, 12, 1), status=" completed ")
    assert calculate_priority(order, today=date(2026, 12, 13)) == "LOW"


def test_seven_days_late_is_high():
    today = date(2026, 12, 13)
    order = make_order(today - timedelta(days=7))
    assert calculate_priority(order, today=today).startswith("HIGH")


def test_three_days_late_is_medium():
    today = date(2026, 12, 13)
    order = make_order(today - timedelta(days=3))
    assert calculate_priority(order, today=today).startswith("MEDIUM")


def test_six_days_late_is_medium():
    today = date(2026, 12, 13)
    order = make_order(today - timedelta(days=6))
    assert calculate_priority(order, today=today).startswith("MEDIUM")


def test_due_today_is_low_priority():
    today = date(2026, 12, 13)
    order = make_order(today)
    assert calculate_priority(order, today=today) == "LOW — 0 days until delivery"
