from datetime import date, timedelta

from app import main


HEADER = (
    "order_id,customer,product,quantity,delivery_date,status,"
    "estimated_completion_date\n"
)


def write_csv(tmp_path, content):
    path = tmp_path / "orders.csv"
    path.write_text(content, encoding="utf-8")
    return path


def test_app_reports_validation_errors_without_printing_operations(tmp_path, capsys):
    path = write_csv(
        tmp_path,
        HEADER + "ORD-001,,Ürün X,10,2026-12-20,New,\n",
    )

    exit_code = main(path)
    output = capsys.readouterr().out

    assert exit_code == 1
    assert "ORDER DATA VALIDATION FAILED" in output
    assert "Line 2: 'customer' is required" in output
    assert "OPERATIONS" not in output


def test_app_reports_missing_file_without_traceback(tmp_path, capsys):
    missing_path = tmp_path / "missing.csv"

    exit_code = main(missing_path)
    output = capsys.readouterr().out

    assert exit_code == 2
    assert "ORDER DATA FILE COULD NOT BE READ" in output


def test_app_generates_report_for_valid_csv(tmp_path, capsys):
    delivery_date = date.today() + timedelta(days=5)
    estimated_date = date.today() + timedelta(days=3)
    path = write_csv(
        tmp_path,
        HEADER
        + (
            "ORD-002,ABC Plastik,Ürün Y,20,"
            f"{delivery_date.isoformat()},In Progress,"
            f"{estimated_date.isoformat()}\n"
        ),
    )

    exit_code = main(path)
    output = capsys.readouterr().out

    assert exit_code == 0
    assert "Total orders: 1" in output
    assert "INNERTECH — OPERATIONAL REPORT" in output
    assert "PORTFOLIO OVERVIEW" in output
    assert "RECOMMENDED ACTIONS" in output
