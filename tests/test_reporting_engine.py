from datetime import date, timedelta

from order_model import Order
from reporting_engine import build_operational_report, format_operational_report


TODAY = date(2026, 12, 13)


def make_order(
    order_id,
    delivery_offset,
    status="In Progress",
    estimated_offset=None,
):
    return Order(
        order_id=order_id,
        customer=f"Customer {order_id}",
        product="Test Product",
        quantity=10,
        delivery_date=TODAY + timedelta(days=delivery_offset),
        status=status,
        estimated_completion_date=(
            TODAY + timedelta(days=estimated_offset)
            if estimated_offset is not None
            else None
        ),
    )


def create_sample_orders():
    return [
        make_order("DONE", -12, status="Completed"),
        make_order("OVERDUE", -9, estimated_offset=-7),
        make_order("FORECAST", 5, estimated_offset=8),
        make_order("BUFFER", 6, estimated_offset=6),
        make_order("ON_TRACK", 14, estimated_offset=10),
        make_order("MISSING", 4),
        make_order("DUE_SOON", 2, estimated_offset=1),
    ]


def test_report_counts_order_health_categories_without_overlap():
    report = build_operational_report(create_sample_orders(), today=TODAY)

    assert report.total_orders == 7
    assert report.active_orders == 6
    assert report.completed_orders == 1
    assert report.overdue_orders == 1
    assert report.forecast_delay_risks == 1
    assert report.low_buffer_orders == 1
    assert report.insufficient_data_orders == 1
    assert report.confirmed_on_track_orders == 2


def test_report_health_categories_reconcile_to_active_orders():
    report = build_operational_report(create_sample_orders(), today=TODAY)

    classified_active_orders = (
        report.overdue_orders
        + report.forecast_delay_risks
        + report.low_buffer_orders
        + report.insufficient_data_orders
        + report.confirmed_on_track_orders
    )

    assert classified_active_orders == report.active_orders


def test_report_counts_upcoming_deliveries_and_high_priority():
    report = build_operational_report(create_sample_orders(), today=TODAY)

    assert report.upcoming_deliveries == 1
    assert report.high_priority_orders == 1


def test_report_explains_forecast_delay_and_missing_data():
    report = build_operational_report(create_sample_orders(), today=TODAY)
    insight_by_id = {item.order_id: item for item in report.insights}

    assert "after the delivery deadline" in insight_by_id["FORECAST"].action_reason
    assert "missing" in insight_by_id["MISSING"].action_reason


def test_completed_order_has_no_delivery_countdown():
    report = build_operational_report(create_sample_orders(), today=TODAY)
    completed = next(item for item in report.insights if item.order_id == "DONE")

    assert completed.days_until_delivery is None
    assert completed.decision == "No Action Required"


def test_formatted_report_contains_manager_summary_and_action_reasons():
    report = build_operational_report(create_sample_orders(), today=TODAY)

    output = format_operational_report(report)

    assert "INNERTECH — OPERATIONAL REPORT" in output
    assert "DELIVERY HEALTH" in output
    assert "RECOMMENDED ACTIONS" in output
    assert "FORECAST" in output
    assert "Reason:" in output


def test_empty_order_list_produces_zero_summary():
    report = build_operational_report([], today=TODAY)

    assert report.total_orders == 0
    assert report.active_orders == 0
    assert report.completed_orders == 0
    assert report.confirmed_on_track_orders == 0
