from __future__ import annotations

from typing import Sequence
from uuid import UUID

from domain_models import MappingProfile
from field_mapper import DEFAULT_FIELD_DEFINITIONS, FieldDefinition, normalize_column_label
from source_mapping_preview import SheetMappingPreview


def build_mapping_profile(
    sheet: SheetMappingPreview,
    *,
    company_id: UUID,
    name: str,
    version: int,
    confirmed_mappings: Sequence[tuple[str, str]],
    source_system_id: UUID | None = None,
    definitions: Sequence[FieldDefinition] = DEFAULT_FIELD_DEFINITIONS,
) -> MappingProfile:
    """Create a reusable profile only from explicitly confirmed user choices.

    Each pair is (source column label, canonical field name). Suggestions are
    never auto-accepted. Source labels must exist exactly once on the selected
    worksheet, and each canonical field can be selected only once.
    """
    if sheet.header_row is None:
        raise ValueError("Cannot build a mapping profile without a confirmed header row.")

    if not confirmed_mappings:
        raise ValueError("At least one confirmed column mapping is required.")

    known_fields = {definition.name for definition in definitions}
    normalized_columns: dict[str, list[str]] = {}
    for column in sheet.columns:
        if column is not None and column.strip():
            normalized_columns.setdefault(normalize_column_label(column), []).append(column.strip())

    selected_sources: set[str] = set()
    selected_targets: set[str] = set()
    profile_entries: list[tuple[str, str]] = []

    for entry in confirmed_mappings:
        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            raise ValueError(
                "Each confirmed mapping must contain a source column and canonical field."
            )

        source_column, canonical_field = entry
        if not isinstance(source_column, str) or not source_column.strip():
            raise ValueError("Confirmed source column names must be non-empty strings.")
        if not isinstance(canonical_field, str) or not canonical_field.strip():
            raise ValueError("Confirmed canonical field names must be non-empty strings.")

        normalized_source = normalize_column_label(source_column)
        matches = normalized_columns.get(normalized_source, [])
        if not matches:
            raise ValueError(
                f"Source column '{source_column}' does not exist on worksheet '{sheet.name}'."
            )
        if len(matches) != 1:
            raise ValueError(
                f"Source column '{source_column}' is duplicated or ambiguous on worksheet '{sheet.name}'."
            )

        actual_source = matches[0]
        source_key = actual_source.strip().casefold()
        if source_key in selected_sources:
            raise ValueError(f"Source column '{actual_source}' was selected more than once.")

        if canonical_field not in known_fields:
            raise ValueError(f"Unknown canonical field '{canonical_field}'.")

        if canonical_field in selected_targets:
            raise ValueError(
                f"Canonical field '{canonical_field}' was selected more than once."
            )

        selected_sources.add(source_key)
        selected_targets.add(canonical_field)
        profile_entries.append((actual_source, canonical_field))

    return MappingProfile(
        company_id=company_id,
        name=name,
        version=version,
        source_system_id=source_system_id,
        mapping_definition=tuple(profile_entries),
    )


__all__ = ["build_mapping_profile"]
