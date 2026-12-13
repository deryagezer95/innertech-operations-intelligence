"""Run the persisted reference-factory analysis from the command line."""
from __future__ import annotations

import argparse
import hashlib
import sqlite3
import sys
from datetime import date
from pathlib import Path
from typing import Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRECTORY = PROJECT_ROOT / "src"
if str(SOURCE_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(SOURCE_DIRECTORY))

from factory_analysis import analyze_factory, load_factory_analysis_input
from factory_dataset_adapter import load_factory_dataset
from factory_dataset_store import FactoryDatasetStore
from operational_store import OperationalStoreError
from factory_report_formatter import format_factory_analysis_report


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Date must use ISO format YYYY-MM-DD."
        ) from error


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Validate, persist and analyze a reference-factory workbook. "
            "The default workbook is synthetic demo data."
        )
    )
    parser.add_argument(
        "--workbook",
        type=Path,
        default=PROJECT_ROOT / "data" / "demo_factory.xlsx",
        help="Reference-factory XLSX workbook (default: data/demo_factory.xlsx).",
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=PROJECT_ROOT / "data" / "innertech.db",
        help="Local SQLite database (default: data/innertech.db).",
    )
    parser.add_argument(
        "--analysis-date",
        type=_iso_date,
        default=None,
        help="Analysis reference date in YYYY-MM-DD format (default: workbook date).",
    )
    parser.add_argument(
        "--planning-start",
        type=_iso_date,
        default=None,
        help="First capacity-planning date (default: analysis date).",
    )
    parser.add_argument(
        "--horizon-days",
        type=int,
        default=7,
        help="Capacity horizon from 1 to 90 days (default: 7).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Execute one end-to-end validate, persist and analyze workflow."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if not 1 <= args.horizon_days <= 90:
        parser.error("--horizon-days must be between 1 and 90.")

    if not args.workbook.is_file():
        print(f"FACTORY WORKBOOK NOT FOUND: {args.workbook}")
        return 2

    try:
        dataset = load_factory_dataset(str(args.workbook))
        if not dataset.companies or dataset.reference_date is None:
            print("FACTORY DATASET IS MISSING ITS COMPANY OR REFERENCE DATE.")
            return 1

        company = dataset.companies[0]
        analysis_date = args.analysis_date or dataset.reference_date
        planning_start = args.planning_start or analysis_date
        checksum = _sha256(args.workbook)

        args.database.parent.mkdir(parents=True, exist_ok=True)
        with FactoryDatasetStore(args.database) as store:
            saved = store.save_factory_dataset(
                dataset,
                source_checksum=checksum,
            )
            analysis_input = load_factory_analysis_input(
                store,
                company.id,
                analysis_date,
            )
            report = analyze_factory(
                analysis_input,
                planning_start=planning_start,
                horizon_days=args.horizon_days,
            )

        print(
            format_factory_analysis_report(
                report,
                company_name=company.name,
                import_status=saved.status,
                total_entities=saved.total_entities,
                total_source_records=saved.total_source_records,
            )
        )
        return 0
    except (OSError, ValueError, TypeError, sqlite3.Error, OperationalStoreError) as error:
        print(f"FACTORY ANALYSIS FAILED: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
