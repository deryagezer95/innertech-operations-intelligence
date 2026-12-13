from datetime import date, timedelta

from order_model import Order
from risk_engine import find_delay_risks, is_order_at_risk, is_order_on_track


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


def test_overdue_order_is_at_risk_even_without_estimate():
    order = make_order("TEST-001", TODAY - timedelta(days=2))
    assert is_order_at_risk(order, today=TODAY)


def test_forecast_delay_is_at_risk_before_delivery_date():
    order = make_order(
        "TEST-002",
        TODAY + timedelta(days=5),
        estimated_date=TODAY + timedelta(days=7),
    )
    assert is_order_at_risk(order, today=TODAY)


def test_low_buffer_is_at_risk():
    delivery = TODAY + timedelta(days=5)
    order = make_order("TEST-003", delivery, estimated_date=delivery)
    assert is_order_at_risk(order, today=TODAY)


def test_confirmed_on_track_order_is_not_at_risk():
    order = make_order(
        "TEST-004",
        TODAY + timedelta(days=5),
        estimated_date=TODAY + timedelta(days=3),
    )
    assert not is_order_at_risk(order, today=TODAY)
    assert is_order_on_track(order, today=TODAY)


def test_missing_estimate_is_unknown_not_confirmed_on_track():
    order = make_order("TEST-005", TODAY + timedelta(days=5))
    assert not is_order_at_risk(order, today=TODAY)
    assert not is_order_on_track(order, today=TODAY)


def test_completed_status_is_excluded_from_risk():
    order = make_order(
        "TEST-006",
        TODAY - timedelta(days=5),
        status=" completed ",
    )
    assert not is_order_at_risk(order, today=TODAY)


def test_find_delay_risks_includes_actual_and_forecast_risks():
    overdue = make_order("TEST-007", TODAY - timedelta(days=2))
    forecast = make_order(
        "TEST-008",
        TODAY + timedelta(days=5),
        estimated_date=TODAY + timedelta(days=6),
    )
    on_track = make_order(
        "TEST-009",
        TODAY + timedelta(days=5),
        estimated_date=TODAY + timedelta(days=3),
    )

    results = find_delay_risks([overdue, forecast, on_track], today=TODAY)

    assert [order.order_id for order in results] == ["TEST-007", "TEST-008"]
