from datetime import date, timedelta

from action_queue import build_action_queue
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


def test_most_delayed_immediate_action_comes_first():
    order_10_days_late = make_order("TEST-001", TODAY - timedelta(days=10))
    order_7_days_late = make_order("TEST-002", TODAY - timedelta(days=7))
    queues = build_action_queue([order_7_days_late, order_10_days_late], today=TODAY)
    assert queues[0][0].order_id == "TEST-001"


def test_most_delayed_review_order_comes_first():
    order_6_days_late = make_order("TEST-003", TODAY - timedelta(days=6))
    order_3_days_late = make_order("TEST-004", TODAY - timedelta(days=3))
    queues = build_action_queue([order_3_days_late, order_6_days_late], today=TODAY)
    assert queues[1][0].order_id == "TEST-003"


def test_nearest_monitor_order_comes_first():
    order_due_2_days = make_order(
        "TEST-005", TODAY + timedelta(days=2), estimated_date=TODAY
    )
    order_due_10_days = make_order(
        "TEST-006", TODAY + timedelta(days=10), estimated_date=TODAY + timedelta(days=8)
    )
    queues = build_action_queue([order_due_10_days, order_due_2_days], today=TODAY)
    assert queues[2][0].order_id == "TEST-005"


def test_completed_order_goes_to_no_action_required():
    completed = make_order("TEST-007", TODAY, status="Completed")
    queues = build_action_queue([completed], today=TODAY)
    assert queues[3][0].order_id == "TEST-007"


def test_missing_estimate_goes_to_data_check_queue():
    missing_estimate = make_order(
        "TEST-008",
        TODAY + timedelta(days=5),
        estimated_date=None,
    )
    queues = build_action_queue([missing_estimate], today=TODAY)
    assert queues[4][0].order_id == "TEST-008"
