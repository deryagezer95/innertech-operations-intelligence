import pytest

from field_mapper import (
    FieldDefinition,
    suggest_column_mappings,
)


def test_maps_common_english_order_headers():
    results = suggest_column_mappings(
        ["Order ID", "Customer Name", "Delivery Date", "Quantity"]
    )

    assert [item.canonical_field for item in results] == [
        "sales_order.order_number",
        "customer.name",
        "sales_order.requested_delivery_date",
        "sales_order_line.quantity",
    ]
    assert all(item.status == "suggested" for item in results)


def test_maps_turkish_headers_with_diacritics():
    results = suggest_column_mappings(
        ["Sipariş No", "Müşteri", "Teslim Tarihi", "Miktar"]
    )

    assert [item.canonical_field for item in results] == [
        "sales_order.order_number",
        "customer.name",
        "sales_order.requested_delivery_date",
        "sales_order_line.quantity",
    ]


def test_unknown_headers_are_left_unmatched():
    results = suggest_column_mappings(["Internal Note", "Special Flag"])

    assert all(item.status == "unmatched" for item in results)
    assert all(item.canonical_field is None for item in results)


def test_multiple_source_aliases_for_same_field_are_marked_collision():
    results = suggest_column_mappings(["Order No", "Order ID"])

    assert [item.status for item in results] == ["collision", "collision"]
    assert all(item.canonical_field == "sales_order.order_number" for item in results)


def test_duplicate_normalized_source_headers_are_not_mapped():
    results = suggest_column_mappings(["Order No", " order-no "])

    assert [item.status for item in results] == [
        "duplicate_source",
        "duplicate_source",
    ]
    assert all(item.canonical_field is None for item in results)


def test_blank_headers_remain_unmatched():
    results = suggest_column_mappings([None, "", "   "])

    assert all(item.status == "unmatched" for item in results)
    assert all(item.canonical_field is None for item in results)


def test_alias_shared_by_two_canonical_fields_is_ambiguous():
    definitions = (
        FieldDefinition("field.one", ("record id",)),
        FieldDefinition("field.two", ("record id",)),
    )

    result = suggest_column_mappings(["Record ID"], definitions=definitions)[0]

    assert result.status == "ambiguous"
    assert result.canonical_field is None


def test_case_and_punctuation_are_normalized():
    results = suggest_column_mappings(["  ORDER__NUMBER!! ", "UNIT-of-MEASURE"])

    assert results[0].canonical_field == "sales_order.order_number"
    assert results[1].canonical_field == "sales_order_line.uom"


def test_suggestion_explicitly_requires_user_confirmation():
    result = suggest_column_mappings(["Order No"])[0]

    assert result.status == "suggested"
    assert "confirmation" in result.reason


def test_custom_field_catalog_can_be_supplied():
    definitions = (FieldDefinition("machine.machine_code", ("machine tag", "asset id")),)

    results = suggest_column_mappings(["Asset ID"], definitions=definitions)

    assert results[0].canonical_field == "machine.machine_code"
    assert results[0].status == "suggested"


def test_rejects_non_string_source_header():
    with pytest.raises(TypeError, match="Source column names must be strings"):
        suggest_column_mappings(["Order No", 123])


def test_rejects_non_string_alias():
    definitions = (FieldDefinition("field.one", (123,)),)

    with pytest.raises(TypeError, match="Column labels must be strings"):
        suggest_column_mappings(["Order No"], definitions=definitions)


def test_rejects_blank_canonical_field_name():
    definitions = (FieldDefinition(" ", ("order no",)),)

    with pytest.raises(ValueError, match="Canonical field names cannot be blank"):
        suggest_column_mappings(["Order No"], definitions=definitions)


def test_rejects_blank_alias():
    definitions = (FieldDefinition("field.one", ("   ",)),)

    with pytest.raises(ValueError, match="contains a blank alias"):
        suggest_column_mappings(["Order No"], definitions=definitions)


def test_empty_column_list_returns_empty_tuple():
    assert suggest_column_mappings([]) == ()



def test_maps_customer_external_code_aliases():
    results = suggest_column_mappings(["Customer Code", "Cari Kodu"])

    assert [item.canonical_field for item in results] == [
        "customer.external_code",
        "customer.external_code",
    ]
    assert all(item.status == "collision" for item in results)


def test_maps_product_type_and_base_unit_aliases():
    results = suggest_column_mappings(["Ürün Tipi", "Temel Birim"])

    assert [item.canonical_field for item in results] == [
        "product.product_type",
        "product.base_uom",
    ]


def test_maps_explicit_sales_order_line_number():
    result = suggest_column_mappings(["Kalem No"])[0]

    assert result.canonical_field == "sales_order_line.line_number"
    assert result.status == "suggested"
