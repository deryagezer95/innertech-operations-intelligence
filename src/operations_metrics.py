from datetime import date

from delivery_engine import calculate_days_until_delivery
from order_model import Order
from priority_engine import calculate_priority
from risk_engine import is_order_on_track


def calculate_total_orders(orders: list[Order]) -> int:
    return len(orders)


def calculate_confirmed_on_track_orders(
    orders: list[Order],
    today: date | None = None,
) -> int:
    """Count active orders confirmed as on track; exclude completed and unknown orders."""
    return sum(1 for order in orders if is_order_on_track(order, today))


def calculate_upcoming_deliveries(
    orders: list[Order],
    today: date | None = None,
) -> int:
    """Count active orders due between today and the next three days."""
    return sum(
        1
        for order in orders
        if not order.is_completed
        and 0 <= calculate_days_until_delivery(order, today) <= 3
    )


def calculate_high_priority_orders(
    orders: list[Order],
    today: date | None = None,
) -> int:
    """Count orders whose actual lateness gives them HIGH priority."""
    return sum(
        1
        for order in orders
        if calculate_priority(order, today).startswith("HIGH")
    )
