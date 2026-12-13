from datetime import date

from delivery_engine import calculate_days_until_delivery
from order_model import Order


def calculate_priority(order: Order, today: date | None = None) -> str:
    """Classify priority from actual lateness; forecast risks are handled separately."""
    if order.is_completed:
        return "LOW"

    days_until_delivery = calculate_days_until_delivery(order, today)

    if days_until_delivery <= -7:
        return "HIGH — 7+ days late"

    if days_until_delivery < 0:
        return "MEDIUM — 1–6 days late"

    return f"LOW — {days_until_delivery} days until delivery"
