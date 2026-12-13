from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal, Sequence


MappingStatus = Literal[
    "suggested",
    "ambiguous",
    "unmatched",
    "collision",
    "duplicate_source",
]


@dataclass(frozen=True)
class FieldDefinition:
    """A canonical field and the source labels known to represent it."""

    name: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class ColumnMappingSuggestion:
    """A deterministic suggestion; it is not a user-confirmed mapping."""

    source_column: str | None
    canonical_field: str | None
    status: MappingStatus
    matched_alias: str | None
    reason: str


DEFAULT_FIELD_DEFINITIONS: tuple[FieldDefinition, ...] = (
    FieldDefinition(
        "sales_order.order_number",
        (
            "order no",
            "order number",
            "order id",
            "sales order no",
            "sales order number",
            "siparis no",
            "siparis numarasi",
            "siparis num",
        ),
    ),
    FieldDefinition(
        "sales_order.order_date",
        ("order date", "sales order date", "siparis tarihi", "siparis tarih"),
    ),
    FieldDefinition(
        "sales_order.requested_delivery_date",
        (
            "requested delivery date",
            "delivery date",
            "due date",
            "required date",
            "teslim tarihi",
            "termin tarihi",
            "istenen teslim tarihi",
        ),
    ),
    FieldDefinition(
        "sales_order.status",
        ("order status", "sales order status", "status", "durum", "siparis durumu"),
    ),
    FieldDefinition(
        "sales_order.currency",
        ("currency", "order currency", "para birimi", "doviz", "doviz cinsi"),
    ),
    FieldDefinition(
        "customer.name",
        ("customer", "customer name", "client", "buyer", "musteri", "cari", "cari unvan"),
    ),
    FieldDefinition(
        "product.sku",
        (
            "sku",
            "product code",
            "item code",
            "stock code",
            "urun kodu",
            "stok kodu",
            "malzeme kodu",
        ),
    ),
    FieldDefinition(
        "product.name",
        ("product", "product name", "item", "item name", "urun", "urun adi"),
    ),
    FieldDefinition(
        "sales_order_line.quantity",
        (
            "order quantity",
            "quantity",
            "qty",
            "miktar",
            "siparis miktari",
            "adet",
        ),
    ),
    FieldDefinition(
        "sales_order_line.uom",
        ("unit of measure", "uom", "unit", "birim", "olcu birimi"),
    ),
    FieldDefinition(
        "sales_order_line.unit_price",
        ("unit price", "price per unit", "birim fiyat", "birim tutar"),
    ),
    FieldDefinition(
        "customer.external_code",
        (
            "customer code",
            "client code",
            "account code",
            "customer no",
            "musteri kodu",
            "cari kod",
            "cari kodu",
        ),
    ),
    FieldDefinition(
        "product.product_type",
        ("product type", "item type", "product category", "urun tipi", "malzeme tipi"),
    ),
    FieldDefinition(
        "product.base_uom",
        (
            "base unit",
            "base uom",
            "stock unit",
            "default unit",
            "temel birim",
            "stok birimi",
            "ana birim",
        ),
    ),
    FieldDefinition(
        "sales_order_line.line_number",
        (
            "line no",
            "line number",
            "line item no",
            "item line",
            "satir no",
            "kalem no",
        ),
    ),
)


def normalize_column_label(value: str) -> str:
    """Normalize a label for conservative, accent-insensitive alias matching."""
    if not isinstance(value, str):
        raise TypeError("Column labels must be strings.")

    translated = value.casefold().translate(str.maketrans({"ı": "i"}))
    decomposed = unicodedata.normalize("NFKD", translated)
    ascii_label = decomposed.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_label).strip()


def _build_alias_index(
    definitions: Sequence[FieldDefinition],
) -> dict[str, set[str]]:
    alias_index: dict[str, set[str]] = {}

    for definition in definitions:
        if not definition.name.strip():
            raise ValueError("Canonical field names cannot be blank.")
        for alias in definition.aliases:
            normalized_alias = normalize_column_label(alias)
            if not normalized_alias:
                raise ValueError(
                    f"Field '{definition.name}' contains a blank alias."
                )
            alias_index.setdefault(normalized_alias, set()).add(definition.name)

    return alias_index


def suggest_column_mappings(
    columns: Sequence[str | None],
    *,
    definitions: Sequence[FieldDefinition] = DEFAULT_FIELD_DEFINITIONS,
) -> tuple[ColumnMappingSuggestion, ...]:
    """Suggest mappings for source headers using an explicit alias catalogue.

    No fuzzy matching is performed. Unknown or ambiguous headers remain
    unresolved. When multiple source columns suggest the same canonical field,
    every conflicting suggestion is marked as a collision so the caller can
    ask the user to choose.
    """
    alias_index = _build_alias_index(definitions)

    normalized_columns: list[str | None] = []
    for column in columns:
        if column is not None and not isinstance(column, str):
            raise TypeError("Source column names must be strings or None.")
        normalized_columns.append(
            normalize_column_label(column) if column is not None else None
        )

    counts: dict[str, int] = {}
    for normalized in normalized_columns:
        if normalized:
            counts[normalized] = counts.get(normalized, 0) + 1

    provisional: list[ColumnMappingSuggestion] = []
    for source_column, normalized in zip(columns, normalized_columns):
        if normalized is None or not normalized:
            provisional.append(
                ColumnMappingSuggestion(
                    source_column=source_column,
                    canonical_field=None,
                    status="unmatched",
                    matched_alias=None,
                    reason="The source column has a blank name.",
                )
            )
            continue

        if counts[normalized] > 1:
            provisional.append(
                ColumnMappingSuggestion(
                    source_column=source_column,
                    canonical_field=None,
                    status="duplicate_source",
                    matched_alias=None,
                    reason="Multiple source columns have the same normalized name.",
                )
            )
            continue

        candidates = alias_index.get(normalized, set())
        if not candidates:
            provisional.append(
                ColumnMappingSuggestion(
                    source_column=source_column,
                    canonical_field=None,
                    status="unmatched",
                    matched_alias=None,
                    reason="No known alias matches this source column.",
                )
            )
        elif len(candidates) > 1:
            provisional.append(
                ColumnMappingSuggestion(
                    source_column=source_column,
                    canonical_field=None,
                    status="ambiguous",
                    matched_alias=normalized,
                    reason="This alias is assigned to more than one canonical field.",
                )
            )
        else:
            canonical_field = next(iter(candidates))
            provisional.append(
                ColumnMappingSuggestion(
                    source_column=source_column,
                    canonical_field=canonical_field,
                    status="suggested",
                    matched_alias=normalized,
                    reason="Matched a known alias; user confirmation is still required.",
                )
            )

    target_counts: dict[str, int] = {}
    for suggestion in provisional:
        if suggestion.status == "suggested" and suggestion.canonical_field:
            field_name = suggestion.canonical_field
            target_counts[field_name] = target_counts.get(field_name, 0) + 1

    results: list[ColumnMappingSuggestion] = []
    for suggestion in provisional:
        field_name = suggestion.canonical_field
        if (
            suggestion.status == "suggested"
            and field_name is not None
            and target_counts.get(field_name, 0) > 1
        ):
            results.append(
                ColumnMappingSuggestion(
                    source_column=suggestion.source_column,
                    canonical_field=field_name,
                    status="collision",
                    matched_alias=suggestion.matched_alias,
                    reason=(
                        "More than one source column maps to this canonical field; "
                        "user selection is required."
                    ),
                )
            )
        else:
            results.append(suggestion)

    return tuple(results)
