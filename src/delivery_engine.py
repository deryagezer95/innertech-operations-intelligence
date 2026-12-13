from datetime import date

from order_model import Order


def calculate_days_until_delivery(
    order: Order,
    today: date | None = None,
) -> int:
    """Return positive days remaining, zero if due today, or negative if late."""
    reference_date = date.today() if today is None else today
    return (order.delivery_date - reference_date).days


def calculate_days_late(order: Order, today: date | None = None) -> int:
    """Return the number of overdue days, or zero when the order is not late."""
    return max(-calculate_days_until_delivery(order, today), 0)
