from pathlib import Path

from action_queue import build_action_queue
from data_loader import OrderDataValidationError, load_orders
from decision_engine import calculate_decision
from delivery_engine import calculate_days_until_delivery
from operations_metrics import (
    calculate_confirmed_on_track_orders,
    calculate_high_priority_orders,
    calculate_total_orders,
    calculate_upcoming_deliveries,
)
from priority_engine import calculate_priority


def describe_delivery_timing(order) -> str:
    if order.is_completed:
        return "Completed"

    days = calculate_days_until_delivery(order)

    if days < 0:
        return f"Days Late: {-days}"
    if days == 0:
        return "Due Today"
    return f"Days Until Delivery: {days}"


def main(orders_path: str | Path | None = None) -> int:
    """Run the order intelligence CLI and return a process exit code."""
    try:
        orders = load_orders(orders_path)
    except OrderDataValidationError as error:
        print("ORDER DATA VALIDATION FAILED")
        print(error)
        return 1
    except OSError as error:
        print(f"ORDER DATA FILE COULD NOT BE READ: {error}")
        return 2

    (
        immediate_actions,
        reviews,
        monitors,
        no_actions,
        data_checks,
    ) = build_action_queue(orders)

    total_orders = calculate_total_orders(orders)
    confirmed_on_track = calculate_confirmed_on_track_orders(orders)
    upcoming_deliveries = calculate_upcoming_deliveries(orders)
    high_priority = calculate_high_priority_orders(orders)

    print("Total Orders:", total_orders)
    print("Confirmed On Track:", confirmed_on_track)
    print("Upcoming Deliveries (next 3 days):", upcoming_deliveries)
    print("High Priority (7+ days late):", high_priority)

    print("\nOPERATIONS")

    for order in orders:
        print(
            order.order_id,
            "-",
            order.customer,
            "| Priority:",
            calculate_priority(order),
            "|",
            describe_delivery_timing(order),
            "| Decision:",
            calculate_decision(order),
        )

    print("\nACTION QUEUE")

    for title, queue in (
        ("IMMEDIATE ACTION", immediate_actions),
        ("REVIEW", reviews),
        ("MONITOR", monitors),
        ("NO ACTION REQUIRED", no_actions),
        ("DATA CHECK REQUIRED", data_checks),
    ):
        print(f"\n{title}")
        for order in queue:
            print(
                order.order_id,
                "-",
                order.customer,
                "|",
                describe_delivery_timing(order),
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
