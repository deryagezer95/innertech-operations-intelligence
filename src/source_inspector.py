from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PreviewRow:
    """A small, display-safe sample from the original source file."""

    row_number: int
    values: tuple[str | None, ...]


@dataclass(frozen=True)
class SheetPreview:
    """A worksheet or delimited-file preview without importing business records."""

    name: str
    header_row: int | None
    columns: tuple[str | None, ...]
    preview_rows: tuple[PreviewRow, ...]
    hidden: bool = False
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceInspection:
    """Structural information discovered in one supported source file."""

    file_name: str
    file_format: str
    sheets: tuple[SheetPreview, ...]


class SourceInspectionError(ValueError):
    """Raised when a source file cannot be inspected safely."""


def _validate_limits(preview_rows: int, max_header_scan_rows: int) -> None:
    if isinstance(preview_rows, bool) or not isinstance(preview_rows, int):
        raise ValueError("preview_rows must be a positive integer.")
    if preview_rows <= 0:
        raise ValueError("preview_rows must be a positive integer.")

    if isinstance(max_header_scan_rows, bool) or not isinstance(
        max_header_scan_rows, int
    ):
        raise ValueError("max_header_scan_rows must be a positive integer.")
    if max_header_scan_rows <= 0:
        raise ValueError("max_header_scan_rows must be a positive integer.")


def _is_blank_row(values: tuple[Any, ...] | list[Any]) -> bool:
    return all(value is None or not str(value).strip() for value in values)


def _display_value(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat") and not isinstance(value, (str, bytes)):
        return value.isoformat()
    text = str(value)
    return text if text.strip() else None


def _display_row(values: tuple[Any, ...] | list[Any]) -> tuple[str | None, ...]:
    return tuple(_display_value(value) for value in values)


def _header_columns(values: tuple[Any, ...] | list[Any]) -> tuple[str | None, ...]:
    return tuple(
        str(value).strip() if value is not None and str(value).strip() else None
        for value in values
    )


def _header_warnings(columns: tuple[str | None, ...]) -> tuple[str, ...]:
    warnings: list[str] = []
    seen: set[str] = set()

    for position, column in enumerate(columns, start=1):
        if column is None:
            warnings.append(f"Column {position} has a blank header.")
            continue

        normalized = column.casefold()
        if normalized in seen:
            warnings.append(f"Duplicate column header: '{column}'.")
        else:
            seen.add(normalized)

    return tuple(warnings)


def _inspect_delimited_file(
    path: Path,
    *,
    delimiter: str | None,
    preview_limit: int,
    header_scan_limit: int,
) -> SheetPreview:
    preview: list[PreviewRow] = []
    header_row: int | None = None
    columns: tuple[str | None, ...] = ()
    warnings: list[str] = []

    try:
        with path.open("r", newline="", encoding="utf-8-sig") as source_file:
            sample = source_file.read(8192)
            source_file.seek(0)

            if delimiter is None:
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                except csv.Error:
                    dialect = csv.excel
            else:
                dialect = csv.excel_tab
                dialect.delimiter = delimiter

            reader = csv.reader(source_file, dialect=dialect, strict=True)
            previous_line_end = 0

            for values in reader:
                row_number = previous_line_end + 1
                previous_line_end = reader.line_num

                if _is_blank_row(values):
                    continue

                if header_row is None:
                    if row_number > header_scan_limit:
                        break
                    header_row = row_number
                    columns = _header_columns(values)
                    warnings.extend(_header_warnings(columns))

                if len(preview) < preview_limit:
                    preview.append(
                        PreviewRow(row_number=row_number, values=_display_row(values))
                    )

                if len(preview) >= preview_limit:
                    break

    except UnicodeDecodeError as exc:
        raise SourceInspectionError(
            "The file must use UTF-8 encoding (with or without a UTF-8 BOM)."
        ) from exc
    except csv.Error as exc:
        raise SourceInspectionError(f"Malformed delimited file: {exc}") from exc
    except OSError as exc:
        raise SourceInspectionError(f"Unable to read '{path.name}': {exc}") from exc

    if header_row is None:
        raise SourceInspectionError(
            "No non-empty header candidate was found within the allowed scan range."
        )

    if len(preview) == 1:
        warnings.append("No non-empty data rows were found after the candidate header.")

    return SheetPreview(
        name="Data",
        header_row=header_row,
        columns=columns,
        preview_rows=tuple(preview),
        warnings=tuple(warnings),
    )


def _inspect_workbook(
    path: Path,
    *,
    preview_limit: int,
    header_scan_limit: int,
) -> tuple[SheetPreview, ...]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise SourceInspectionError(
            "Excel inspection requires openpyxl. Install it with "
            "'python -m pip install -r requirements.txt'."
        ) from exc

    try:
        workbook = load_workbook(
            filename=path,
            read_only=True,
            data_only=True,
        )
    except Exception as exc:
        raise SourceInspectionError(
            f"Unable to read Excel workbook '{path.name}': {exc}"
        ) from exc

    previews: list[SheetPreview] = []
    try:
        for worksheet in workbook.worksheets:
            preview: list[PreviewRow] = []
            header_row: int | None = None
            columns: tuple[str | None, ...] = ()
            warnings: list[str] = []

            for row_number, values in enumerate(
                worksheet.iter_rows(values_only=True), start=1
            ):
                if _is_blank_row(values):
                    continue

                if header_row is None:
                    if row_number > header_scan_limit:
                        break
                    header_row = row_number
                    columns = _header_columns(values)
                    warnings.extend(_header_warnings(columns))

                if len(preview) < preview_limit:
                    preview.append(
                        PreviewRow(row_number=row_number, values=_display_row(values))
                    )

                if len(preview) >= preview_limit:
                    break

            if header_row is None:
                warnings.append("No non-empty header candidate was found.")
            elif len(preview) == 1:
                warnings.append(
                    "No non-empty data rows were found after the candidate header."
                )

            previews.append(
                SheetPreview(
                    name=worksheet.title,
                    header_row=header_row,
                    columns=columns,
                    preview_rows=tuple(preview),
                    hidden=worksheet.sheet_state != "visible",
                    warnings=tuple(warnings),
                )
            )
    finally:
        workbook.close()

    return tuple(previews)


def inspect_source_file(
    source_path: str | Path,
    *,
    preview_rows: int = 5,
    max_header_scan_rows: int = 100,
) -> SourceInspection:
    """Inspect CSV, TSV or XLSX structure without importing canonical records.

    The first non-empty row within the scan limit is returned as a *candidate*
    header. It is a suggestion only: users must be able to confirm or change
    the header row before a future import/mapping step.
    """
    _validate_limits(preview_rows, max_header_scan_rows)
    path = Path(source_path)

    if not path.exists():
        raise SourceInspectionError(f"Source file does not exist: '{path}'.")
    if not path.is_file():
        raise SourceInspectionError(f"Source path is not a file: '{path}'.")

    extension = path.suffix.casefold()
    if extension not in {".csv", ".tsv", ".xlsx"}:
        raise SourceInspectionError(
            "Unsupported file type. Supported formats are .csv, .tsv and .xlsx."
        )

    if extension == ".xlsx":
        sheets = _inspect_workbook(
            path,
            preview_limit=preview_rows,
            header_scan_limit=max_header_scan_rows,
        )
        return SourceInspection(
            file_name=path.name,
            file_format="xlsx",
            sheets=sheets,
        )

    sheet = _inspect_delimited_file(
        path,
        delimiter="\t" if extension == ".tsv" else None,
        preview_limit=preview_rows,
        header_scan_limit=max_header_scan_rows,
    )
    return SourceInspection(
        file_name=path.name,
        file_format=extension[1:],
        sheets=(sheet,),
    )
