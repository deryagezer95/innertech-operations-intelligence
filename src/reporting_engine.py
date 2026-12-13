from dataclasses import dataclass
from datetime import date

from decision_engine import calculate_decision
from delivery_engine import calculate_days_until_delivery
from early_warning_engine import evaluate_early_warning
from order_model import Order
from priority_engine import calculate_priority


@dataclass(frozen=True)
class OrderInsight:
    """Management-facing explanation of one order's current operational state."""

    order_id: str
    customer: str
    product: str
    days_until_delivery: int | None
    priority: str
    risk_status: str
    decision: str
    action_reason: str


@dataclass(frozen=True)
class OperationalReport:
    """A snapshot of order health and recommended operational actions."""

    report_date: date
    total_orders: int
    active_orders: int
    completed_orders: int
    overdue_orders: int
    forecast_delay_risks: int
    low_buffer_orders: int
    insufficient_data_orders: int
    confirmed_on_track_orders: int
    upcoming_deliveries: int
    high_priority_orders: int
    insights: tuple[OrderInsight, ...]


def _build_order_insight(order: Order, today: date) -> OrderInsight:
    days_until_delivery = (
        None
        if order.is_completed
        else calculate_days_until_delivery(order, today)
    )
    priority = calculate_priority(order, today)
    warning = evaluate_early_warning(order)
    decision = calculate_decision(order, today)

    if order.is_completed:
        risk_status = "COMPLETED"
        reason = "Order has been marked as completed."
    elif days_until_delivery is not None and days_until_delivery < 0:
        risk_status = "OVERDUE"
        reason = f"Delivery deadline passed by {-days_until_delivery} day(s)."
    elif warning == "DELAY_RISK":
        risk_status = "FORECAST_DELAY_RISK"
        delay_days = (
            order.estimated_completion_date - order.delivery_date
        ).days
        reason = (
            "Estimated completion is "
            f"{delay_days} day(s) after the delivery deadline."
        )
    elif warning == "LOW_BUFFER":
        risk_status = "LOW_BUFFER"
        reason = "Estimated completion is on the delivery deadline; no time buffer remains."
    elif warning == "INSUFFICIENT_DATA":
        risk_status = "INSUFFICIENT_DATA"
        reason = "Estimated completion date is missing; check the order data."
    else:
        risk_status = "ON_TRACK"
        reason = "Estimated completion is earlier than the delivery deadline."

    return OrderInsight(
        order_id=order.order_id,
        customer=order.customer,
        product=order.product,
        days_until_delivery=days_until_delivery,
        priority=priority,
        risk_status=risk_status,
        decision=decision,
        action_reason=reason,
    )


def build_operational_report(
    orders: list[Order],
    today: date | None = None,
) -> OperationalReport:
    """Build a consistent management snapshot from the current order portfolio."""
    report_date = date.today() if today is None else today
    insights = tuple(
        _build_order_insight(order, report_date)
        for order in orders
    )

    active_insights = [
        insight for insight in insights if insight.risk_status != "COMPLETED"
    ]

    return OperationalReport(
        report_date=report_date,
        total_orders=len(insights),
        active_orders=len(active_insights),
        completed_orders=sum(
            insight.risk_status == "COMPLETED" for insight in insights
        ),
        overdue_orders=sum(
            insight.risk_status == "OVERDUE" for insight in insights
        ),
        forecast_delay_risks=sum(
            insight.risk_status == "FORECAST_DELAY_RISK" for insight in insights
        ),
        low_buffer_orders=sum(
            insight.risk_status == "LOW_BUFFER" for insight in insights
        ),
        insufficient_data_orders=sum(
            insight.risk_status == "INSUFFICIENT_DATA" for insight in insights
        ),
        confirmed_on_track_orders=sum(
            insight.risk_status == "ON_TRACK" for insight in insights
        ),
        upcoming_deliveries=sum(
            insight.days_until_delivery is not None
            and 0 <= insight.days_until_delivery <= 3
            for insight in active_insights
        ),
        high_priority_orders=sum(
            insight.priority.startswith("HIGH") for insight in active_insights
        ),
        insights=insights,
    )


def _format_delivery_timing(insight: OrderInsight) -> str:
    if insight.risk_status == "COMPLETED":
        return "Completed"
    if insight.days_until_delivery is None:
        return "Delivery timing unavailable"
    if insight.days_until_delivery < 0:
        return f"{-insight.days_until_delivery} day(s) late"
    if insight.days_until_delivery == 0:
        return "Due today"
    return f"{insight.days_until_delivery} day(s) until delivery"


def format_operational_report(report: OperationalReport) -> str:
    """Render the operational snapshot as a concise manager-facing text report."""
    lines = [
        "INNERTECH — OPERATIONAL REPORT",
        f"Report date: {report.report_date.isoformat()}",
        "",
        "PORTFOLIO OVERVIEW",
        f"Total orders: {report.total_orders}",
        f"Active orders: {report.active_orders}",
        f"Completed orders: {report.completed_orders}",
        "",
        "DELIVERY HEALTH",
        f"Overdue orders: {report.overdue_orders}",
        f"Forecast delay risks: {report.forecast_delay_risks}",
        f"Low-buffer orders: {report.low_buffer_orders}",
        f"Missing completion estimates: {report.insufficient_data_orders}",
        f"Confirmed on-track orders: {report.confirmed_on_track_orders}",
        f"Deliveries due in the next 3 days: {report.upcoming_deliveries}",
        f"High priority orders (7+ days late): {report.high_priority_orders}",
        "",
        "RECOMMENDED ACTIONS",
    ]

    action_groups = (
        ("IMMEDIATE ACTION", "Immediate Action"),
        ("REVIEW", "Review"),
        ("MONITOR", "Monitor"),
        ("DATA CHECK REQUIRED", "Data Check Required"),
        ("NO ACTION REQUIRED", "No Action Required"),
    )

    for title, decision in action_groups:
        lines.append("")
        lines.append(title)
        group = [
            insight for insight in report.insights
            if insight.decision == decision
        ]
        group.sort(
            key=lambda insight: (
                insight.days_until_delivery is None,
                insight.days_until_delivery
                if insight.days_until_delivery is not None
                else 0,
            )
        )

        if not group:
            lines.append("None")
            continue

        for insight in group:
            lines.append(
                f"- {insight.order_id} — {insight.customer} — "
                f"{_format_delivery_timing(insight)}"
            )
            lines.append(f"  Reason: {insight.action_reason}")

    return "\n".join(lines)
