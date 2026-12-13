from datetime import date, timedelta

from action_queue import build_action_queue
from data_loader import load_orders
from operations_metrics import (
    calculate_confirmed_on_track_orders,
    calculate_high_priority_orders,
    calculate_total_orders,
    calculate_upcoming_deliveries,
)
from scripts.generate_demo_orders import generate_demo_orders


TODAY = date(2026, 12, 13)


def test_generator_creates_ten_valid_orders_with_relative_dates(tmp_path):
    output_path = tmp_path / "orders.csv"

    generated_path = generate_demo_orders(output_path, today=TODAY)
    orders = load_orders(generated_path)

    assert generated_path == output_path
    assert len(orders) == 10

    order_by_id = {order.order_id: order for order in orders}

    assert order_by_id["DEMO-001"].delivery_date == TODAY - timedelta(days=12)
    assert order_by_id["DEMO-004"].delivery_date == TODAY + timedelta(days=5)
    assert order_by_id["DEMO-008"].estimated_completion_date is None


def test_generated_orders_cover_all_action_queue_groups(tmp_path):
    output_path = tmp_path / "orders.csv"
    generate_demo_orders(output_path, today=TODAY)
    orders = load_orders(output_path)

    immediate, reviews, monitors, no_actions, data_checks = build_action_queue(
        orders,
        today=TODAY,
    )

    assert [len(queue) for queue in (immediate, reviews, monitors, no_actions, data_checks)] == [
        2, 3, 3, 1, 1
    ]


def test_generated_orders_produce_balanced_operational_metrics(tmp_path):
    output_path = tmp_path / "orders.csv"
    generate_demo_orders(output_path, today=TODAY)
    orders = load_orders(output_path)

    assert calculate_total_orders(orders) == 10
    assert calculate_confirmed_on_track_orders(orders, today=TODAY) == 3
    assert calculate_upcoming_deliveries(orders, today=TODAY) == 3
    assert calculate_high_priority_orders(orders, today=TODAY) == 1


def test_generator_can_regenerate_for_a_different_date(tmp_path):
    output_path = tmp_path / "orders.csv"
    generate_demo_orders(output_path, today=TODAY)

    next_month = date(2027, 1, 13)
    generate_demo_orders(output_path, today=next_month)
    orders = load_orders(output_path)

    order_by_id = {order.order_id: order for order in orders}
    assert order_by_id["DEMO-004"].delivery_date == next_month + timedelta(days=5)
