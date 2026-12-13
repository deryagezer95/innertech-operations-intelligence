from pathlib import Path

from data_loader import OrderDataValidationError, load_orders
from reporting_engine import build_operational_report, format_operational_report


def main(orders_path: str | Path | None = None) -> int:
    """Load orders, build the management report, and return a process exit code."""
    try:
        orders = load_orders(orders_path)
    except OrderDataValidationError as error:
        print("ORDER DATA VALIDATION FAILED")
        print(error)
        return 1
    except OSError as error:
        print(f"ORDER DATA FILE COULD NOT BE READ: {error}")
        return 2

    report = build_operational_report(orders)
    print(format_operational_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
