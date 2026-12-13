from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from field_mapper import (
    DEFAULT_FIELD_DEFINITIONS,
    ColumnMappingSuggestion,
    FieldDefinition,
    suggest_column_mappings,
)
from source_inspector import PreviewRow, SourceInspectionError, inspect_source_file


@dataclass(frozen=True)
class SheetMappingPreview:
    """One worksheet's structural preview and mapping suggestions."""

    name: str
    header_row: int | None
    columns: tuple[str | None, ...]
    preview_rows: tuple[PreviewRow, ...]
    suggestions: tuple[ColumnMappingSuggestion, ...]
    hidden: bool
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class SourceMappingPreview:
    """Combined file inspection and conservative field-mapping suggestions."""

    file_name: str
    file_format: str
    sheets: tuple[SheetMappingPreview, ...]


def inspect_and_suggest_mappings(
    source_path: str | Path,
    *,
    preview_rows: int = 5,
    max_header_scan_rows: int = 100,
    definitions: Sequence[FieldDefinition] = DEFAULT_FIELD_DEFINITIONS,
) -> SourceMappingPreview:
    """Inspect a supported source file and suggest mappings for each sheet.

    Suggestions are not confirmed mappings. A missing candidate header produces
    no suggestions, and ambiguous, duplicate or colliding columns remain
    unresolved for a future user-confirmation step.
    """
    inspection = inspect_source_file(
        source_path,
        preview_rows=preview_rows,
        max_header_scan_rows=max_header_scan_rows,
    )

    mapped_sheets: list[SheetMappingPreview] = []
    for sheet in inspection.sheets:
        suggestions: tuple[ColumnMappingSuggestion, ...] = ()
        if sheet.header_row is not None:
            suggestions = suggest_column_mappings(
                sheet.columns,
                definitions=definitions,
            )

        mapped_sheets.append(
            SheetMappingPreview(
                name=sheet.name,
                header_row=sheet.header_row,
                columns=sheet.columns,
                preview_rows=sheet.preview_rows,
                suggestions=suggestions,
                hidden=sheet.hidden,
                warnings=sheet.warnings,
            )
        )

    return SourceMappingPreview(
        file_name=inspection.file_name,
        file_format=inspection.file_format,
        sheets=tuple(mapped_sheets),
    )


__all__ = [
    "SheetMappingPreview",
    "SourceMappingPreview",
    "SourceInspectionError",
    "inspect_and_suggest_mappings",
]
