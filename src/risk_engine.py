from datetime import date

from delivery_engine import calculate_days_until_delivery
from early_warning_engine import evaluate_early_warning
from order_model import Order


RISK_WARNING_STATUSES = frozenset({"DELAY_RISK", "LOW_BUFFER"})


def is_order_at_risk(order: Order, today: date | None = None) -> bool:
    """Return True for active orders that are overdue or have a forecast warning."""
    if order.is_completed:
        return False

    if calculate_days_until_delivery(order, today) < 0:
        return True

    return evaluate_early_warning(order) in RISK_WARNING_STATUSES


def is_order_on_track(order: Order, today: date | None = None) -> bool:
    """Return True only when an active order has enough data and is on track."""
    if order.is_completed:
        return False

    if calculate_days_until_delivery(order, today) < 0:
        return False

    return evaluate_early_warning(order) == "ON_TRACK"


def find_delay_risks(
    orders: list[Order],
    today: date | None = None,
) -> list[Order]:
    """Find overdue orders and orders with forecast delay or low-buffer warnings."""
    return [order for order in orders if is_order_at_risk(order, today)]
