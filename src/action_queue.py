from datetime import date

from delivery_engine import calculate_days_until_delivery
from decision_engine import calculate_decision
from order_model import Order


def build_action_queue(
    orders: list[Order],
    today: date | None = None,
) -> tuple[list[Order], list[Order], list[Order], list[Order], list[Order]]:
    """Group orders by decision and sort each active queue by delivery urgency."""
    immediate_actions = []
    reviews = []
    monitors = []
    no_actions = []
    data_checks = []

    for order in orders:
        decision = calculate_decision(order, today)

        if decision == "Immediate Action":
            immediate_actions.append(order)
        elif decision == "Review":
            reviews.append(order)
        elif decision == "Monitor":
            monitors.append(order)
        elif decision == "Data Check Required":
            data_checks.append(order)
        else:
            no_actions.append(order)

    # Earlier delivery dates come first; overdue dates are negative.
    sort_by_urgency = lambda order: calculate_days_until_delivery(order, today)

    immediate_actions.sort(key=sort_by_urgency)
    reviews.sort(key=sort_by_urgency)
    monitors.sort(key=sort_by_urgency)
    data_checks.sort(key=sort_by_urgency)

    return immediate_actions, reviews, monitors, no_actions, data_checks
