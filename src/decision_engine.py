from datetime import date

from early_warning_engine import evaluate_early_warning
from order_model import Order
from priority_engine import calculate_priority


def calculate_decision(order: Order, today: date | None = None) -> str:
    """Choose the next operational action for an order."""
    if order.is_completed:
        return "No Action Required"

    # Actual lateness takes precedence over forecast warnings.
    priority = calculate_priority(order, today)

    if priority.startswith("HIGH"):
        return "Immediate Action"

    if priority.startswith("MEDIUM"):
        return "Review"

    # For orders not yet overdue, check the forecast and data availability.
    warning = evaluate_early_warning(order)

    if warning == "DELAY_RISK":
        return "Immediate Action"

    if warning == "LOW_BUFFER":
        return "Review"

    if warning == "INSUFFICIENT_DATA":
        return "Data Check Required"

    return "Monitor"
