from datetime import date, timedelta

from decision_engine import calculate_decision
from order_model import Order


def make_order(delivery_date, status="In Progress", estimated_date=None):
    return Order(
        order_id="TEST-001",
        customer="Test Customer",
        product="Test Product",
        quantity=10,
        delivery_date=delivery_date,
        status=status,
        estimated_completion_date=estimated_date,
    )


def test_high_priority_is_immediate_action():
    today = date(2026, 12, 13)
    order = make_order(today - timedelta(days=7))
    assert calculate_decision(order, today=today) == "Immediate Action"


def test_medium_priority_is_review():
    today = date(2026, 12, 13)
    order = make_order(today - timedelta(days=3))
    assert calculate_decision(order, today=today) == "Review"


def test_completed_order_is_no_action_required():
    today = date(2026, 12, 13)
    order = make_order(today, status="Completed")
    assert calculate_decision(order, today=today) == "No Action Required"


def test_completed_status_is_case_and_space_insensitive():
    today = date(2026, 12, 13)
    order = make_order(today, status=" completed ")
    assert calculate_decision(order, today=today) == "No Action Required"


def test_six_days_late_is_review():
    today = date(2026, 12, 13)
    order = make_order(today - timedelta(days=6))
    assert calculate_decision(order, today=today) == "Review"


def test_low_priority_is_monitor_when_on_track():
    today = date(2026, 12, 13)
    order = make_order(
        today + timedelta(days=5),
        estimated_date=today + timedelta(days=3),
    )
    assert calculate_decision(order, today=today) == "Monitor"


def test_predicted_delay_triggers_immediate_action():
    today = date(2026, 12, 13)
    order = make_order(
        today + timedelta(days=5),
        estimated_date=today + timedelta(days=8),
    )
    assert calculate_decision(order, today=today) == "Immediate Action"


def test_zero_buffer_triggers_review():
    today = date(2026, 12, 13)
    delivery = today + timedelta(days=5)
    order = make_order(delivery, estimated_date=delivery)
    assert calculate_decision(order, today=today) == "Review"


def test_missing_estimate_requires_data_check():
    today = date(2026, 12, 13)
    order = make_order(today + timedelta(days=5), estimated_date=None)
    assert calculate_decision(order, today=today) == "Data Check Required"
