from datetime import date

from openpyxl import load_workbook

from scripts.run_factory_analysis import main
from scripts.generate_demo_factory import generate_demo_factory


REFERENCE_DATE = date(2026, 12, 13)


def test_cli_validates_persists_and_prints_factory_analysis(tmp_path, capsys):
    workbook = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)
    database = tmp_path / "operations.db"

    result = main([
        "--workbook", str(workbook),
        "--database", str(database),
    ])

    output = capsys.readouterr().out
    assert result == 0
    assert "INNERTECH — MANUFACTURING OPERATIONS INTELLIGENCE" in output
    assert "Import status: saved" in output
    assert "Canonical entities: 143" in output
    assert "Explicitly blocked operations: 1" in output
    assert "Materials with current-stock shortages: 2" in output
    assert "High-risk customer orders:" in output
    assert "ORDER DELIVERY RISK" in output
    assert "[HIGH] ORD-26004" in output
    assert "WORK-CENTER CAPACITY — ESTIMATE" in output
    assert "DATA COVERAGE AND LIMITATIONS" in output
    assert database.exists()


def test_cli_repeat_run_uses_idempotent_import_and_renders_again(tmp_path, capsys):
    workbook = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)
    database = tmp_path / "operations.db"
    args = ["--workbook", str(workbook), "--database", str(database)]

    first_result = main(args)
    first_output = capsys.readouterr().out
    second_result = main(args)
    second_output = capsys.readouterr().out

    assert first_result == 0
    assert second_result == 0
    assert "Import status: saved" in first_output
    assert "Import status: already_imported" in second_output
    assert "WORK-CENTER CAPACITY — ESTIMATE" in second_output


def test_cli_reports_missing_workbook_without_creating_database(tmp_path, capsys):
    workbook = tmp_path / "missing.xlsx"
    database = tmp_path / "operations.db"

    result = main([
        "--workbook", str(workbook),
        "--database", str(database),
    ])

    assert result == 2
    assert "FACTORY WORKBOOK NOT FOUND" in capsys.readouterr().out
    assert not database.exists()


def test_cli_rejects_invalid_reference_factory_workbook(tmp_path, capsys):
    workbook = generate_demo_factory(tmp_path / "factory.xlsx", REFERENCE_DATE)
    loaded = load_workbook(workbook)
    del loaded["WorkCenters"]
    loaded.save(workbook)
    loaded.close()

    result = main([
        "--workbook", str(workbook),
        "--database", str(tmp_path / "operations.db"),
    ])

    output = capsys.readouterr().out
    assert result == 1
    assert "FACTORY ANALYSIS FAILED" in output
    assert "WorkCenters" in output


def test_cli_rejects_capacity_horizon_outside_supported_range(tmp_path):
    workbook = tmp_path / "not-needed.xlsx"

    try:
        main(["--workbook", str(workbook), "--horizon-days", "91"])
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError("Expected argparse to reject a horizon above 90 days.")
