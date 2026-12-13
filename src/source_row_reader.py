from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from field_mapper import normalize_column_label


@dataclass(frozen=True)
class SourceRow:
    """One non-empty source row with its original physical row number."""

    row_number: int
    values: tuple[str | None, ...]


@dataclass(frozen=True)
class SourceRowBatch:
    """Selected worksheet rows aligned to one validated header definition."""

    file_name: str
    file_format: str
    sheet_name: str
    header_row: int
    columns: tuple[str, ...]
    rows: tuple[SourceRow, ...]


class SourceRowReaderError(ValueError):
    """Raised when a selected source sheet cannot be read unambiguously."""


def _cell_to_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.time().replace(tzinfo=None) == datetime.min.time():
            return value.date().isoformat()
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()

    # Normalize platform-dependent line endings inside quoted cell values.
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return text if text.strip() else None


def _validate_header(values: tuple[Any, ...] | list[Any]) -> tuple[str, ...]:
    headers = [
        str(value).strip() if value is not None and str(value).strip() else ""
        for value in values
    ]

    while headers and not headers[-1]:
        headers.pop()

    if not headers:
        raise SourceRowReaderError("The selected header row is empty.")
    if any(not header for header in headers):
        raise SourceRowReaderError("The selected header row contains a blank column name.")

    normalized: set[str] = set()
    for header in headers:
        key = normalize_column_label(header)
        if not key:
            raise SourceRowReaderError(
                "The selected header row contains a column name that cannot be normalized."
            )
        if key in normalized:
            raise SourceRowReaderError(
                f"The selected header row contains duplicate column '{header}'."
            )
        normalized.add(key)

    return tuple(headers)


def _is_empty(values: tuple[Any, ...] | list[Any]) -> bool:
    return all(value is None or not str(value).strip() for value in values)


def _make_batch(
    *,
    path: Path,
    sheet_name: str,
    header_row: int,
    columns: tuple[str, ...],
    rows: list[SourceRow],
) -> SourceRowBatch:
    return SourceRowBatch(
        file_name=path.name,
        file_format=path.suffix.casefold()[1:],
        sheet_name=sheet_name,
        header_row=header_row,
        columns=columns,
        rows=tuple(rows),
    )


def _read_delimited(
    path: Path,
    *,
    header_row: int,
    delimiter: str | None,
) -> SourceRowBatch:
    try:
        with path.open("r", newline="", encoding="utf-8-sig") as source_file:
            if delimiter is None:
                # Detect the delimiter from the user-selected header row,
                # not from a title or report-description row above it.
                for _ in range(header_row - 1):
                    if source_file.readline() == "":
                        break
                header_sample = source_file.readline()
                source_file.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(
                        header_sample,
                        delimiters=",;\\t|",
                    )
                except csv.Error:
                    dialect = csv.excel
            else:
                dialect = csv.excel_tab

            reader = csv.reader(source_file, dialect=dialect, strict=True)
            previous_line_end = 0
            columns: tuple[str, ...] | None = None
            rows: list[SourceRow] = []

            for values in reader:
                row_start = previous_line_end + 1
                previous_line_end = reader.line_num

                if row_start < header_row:
                    continue
                if row_start == header_row:
                    columns = _validate_header(values)
                    continue
                if columns is None:
                    raise SourceRowReaderError(
                        f"Header row {header_row} was not found."
                    )
                if _is_empty(values):
                    continue
                if len(values) > len(columns):
                    raise SourceRowReaderError(
                        f"Row {row_start} contains more values than the header defines."
                    )

                padded = list(values) + [None] * (len(columns) - len(values))
                rows.append(
                    SourceRow(
                        row_number=row_start,
                        values=tuple(_cell_to_text(value) for value in padded),
                    )
                )

            if columns is None:
                raise SourceRowReaderError(
                    f"Header row {header_row} was not found."
                )

            return _make_batch(
                path=path,
                sheet_name="Data",
                header_row=header_row,
                columns=columns,
                rows=rows,
            )
    except UnicodeDecodeError as exc:
        raise SourceRowReaderError(
            "The file must use UTF-8 encoding (with or without a UTF-8 BOM)."
        ) from exc
    except csv.Error as exc:
        raise SourceRowReaderError(f"Malformed delimited file: {exc}") from exc
    except OSError as exc:
        raise SourceRowReaderError(f"Unable to read '{path.name}': {exc}") from exc


def _read_workbook(
    path: Path,
    *,
    header_row: int,
    sheet_name: str | None,
) -> SourceRowBatch:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise SourceRowReaderError(
            "Excel reading requires openpyxl. Install it with "
            "'python -m pip install -r requirements.txt'."
        ) from exc

    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise SourceRowReaderError(
            f"Unable to read Excel workbook '{path.name}': {exc}"
        ) from exc

    try:
        if sheet_name is None:
            if len(workbook.sheetnames) != 1:
                raise SourceRowReaderError(
                    "An Excel worksheet must be selected when the workbook "
                    "contains multiple worksheets."
                )
            selected_sheet_name = workbook.sheetnames[0]
        else:
            selected_sheet_name = sheet_name

        if selected_sheet_name not in workbook.sheetnames:
            raise SourceRowReaderError(
                f"Worksheet '{selected_sheet_name}' was not found in '{path.name}'."
            )

        worksheet = workbook[selected_sheet_name]
        if worksheet.max_row is not None and header_row > worksheet.max_row:
            raise SourceRowReaderError(
                f"Header row {header_row} is outside worksheet '{selected_sheet_name}'."
            )

        raw_header = next(
            worksheet.iter_rows(
                min_row=header_row,
                max_row=header_row,
                values_only=True,
            ),
            None,
        )
        if raw_header is None or _is_empty(raw_header):
            raise SourceRowReaderError(
                f"Header row {header_row} was not found in worksheet '{selected_sheet_name}'."
            )

        columns = _validate_header(raw_header)
        rows: list[SourceRow] = []

        worksheet_max_column = worksheet.max_column or len(columns)
        for row_number, values in enumerate(
            worksheet.iter_rows(
                min_row=header_row + 1,
                max_col=worksheet_max_column,
                values_only=True,
            ),
            start=header_row + 1,
        ):
            if _is_empty(values):
                continue
            if any(value is not None and str(value).strip() for value in values[len(columns):]):
                raise SourceRowReaderError(
                    f"Row {row_number} contains values beyond the selected header columns."
                )

            aligned_values = values[: len(columns)]
            rows.append(
                SourceRow(
                    row_number=row_number,
                    values=tuple(_cell_to_text(value) for value in aligned_values),
                )
            )

        return _make_batch(
            path=path,
            sheet_name=selected_sheet_name,
            header_row=header_row,
            columns=columns,
            rows=rows,
        )
    finally:
        workbook.close()


def read_source_rows(
    source_path: str | Path,
    *,
    header_row: int,
    sheet_name: str | None = None,
) -> SourceRowBatch:
    """Read every non-empty row from one explicitly selected source sheet.

    The caller must supply the confirmed header row. CSV and TSV use the
    logical record's starting physical line number; XLSX uses worksheet row
    numbers. For a workbook with exactly one worksheet, its name is inferred
    when sheet_name is omitted. Multi-sheet workbooks require an explicit
    worksheet selection. Short delimited rows are padded with empty values,
    while extra values and duplicate/blank headers are rejected.
    """
    if isinstance(header_row, bool) or not isinstance(header_row, int) or header_row <= 0:
        raise ValueError("header_row must be a positive integer.")
    if sheet_name is not None and (
        not isinstance(sheet_name, str) or not sheet_name.strip()
    ):
        raise ValueError("sheet_name must be a non-empty string.")

    path = Path(source_path)
    if not path.exists():
        raise SourceRowReaderError(f"Source file does not exist: '{path}'.")
    if not path.is_file():
        raise SourceRowReaderError(f"Source path is not a file: '{path}'.")

    extension = path.suffix.casefold()
    if extension not in {".csv", ".tsv", ".xlsx"}:
        raise SourceRowReaderError(
            "Unsupported file type. Supported formats are .csv, .tsv and .xlsx."
        )

    if extension == ".xlsx":
        return _read_workbook(
            path,
            header_row=header_row,
            sheet_name=sheet_name,
        )

    if sheet_name is not None and sheet_name != "Data":
        raise SourceRowReaderError(
            "Delimited files expose one worksheet named 'Data'."
        )

    return _read_delimited(
        path,
        header_row=header_row,
        delimiter="\\t" if extension == ".tsv" else None,
    )


__all__ = [
    "SourceRow",
    "SourceRowBatch",
    "SourceRowReaderError",
    "read_source_rows",
]
