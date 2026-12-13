from uuid import UUID

import pytest

from field_mapper import FieldDefinition
from mapping_profile_builder import build_mapping_profile
from source_inspector import PreviewRow
from source_mapping_preview import SheetMappingPreview


def make_sheet(columns, *, header_row=1):
    preview_header_row = header_row if header_row is not None else 1
    return SheetMappingPreview(
        name="Orders",
        header_row=header_row,
        columns=tuple(columns),
        preview_rows=(
            PreviewRow(row_number=preview_header_row, values=tuple(columns)),
            PreviewRow(
                row_number=preview_header_row + 1,
                values=tuple("sample" for _ in columns),
            ),
        ),
        suggestions=(),
        hidden=False,
        warnings=(),
    )


def test_builds_profile_from_explicit_confirmed_mappings():
    sheet = make_sheet(["Order No", "Customer", "Quantity"])
    profile = build_mapping_profile(
        sheet,
        company_id=UUID(int=1001),
        name="Factory Orders",
        version=1,
        confirmed_mappings=(
            ("Order No", "sales_order.order_number"),
            ("Customer", "customer.name"),
        ),
    )

    assert profile.company_id == UUID(int=1001)
    assert profile.name == "Factory Orders"
    assert profile.version == 1
    assert profile.mapping_definition == (
        ("Order No", "sales_order.order_number"),
        ("Customer", "customer.name"),
    )


def test_profile_does_not_auto_accept_mapping_suggestions():
    sheet = make_sheet(["Order No", "Customer"])

    with pytest.raises(ValueError, match="At least one confirmed column mapping"):
        build_mapping_profile(
            sheet,
            company_id=UUID(int=1001),
            name="Unconfirmed",
            version=1,
            confirmed_mappings=(),
        )


def test_rejects_mapping_for_column_not_in_selected_worksheet():
    sheet = make_sheet(["Order No", "Customer"])

    with pytest.raises(ValueError, match="does not exist on worksheet 'Orders'"):
        build_mapping_profile(
            sheet,
            company_id=UUID(int=1001),
            name="Invalid Source",
            version=1,
            confirmed_mappings=(("Product Code", "product.sku"),),
        )


def test_rejects_unknown_canonical_field():
    sheet = make_sheet(["Order No"])

    with pytest.raises(ValueError, match="Unknown canonical field"):
        build_mapping_profile(
            sheet,
            company_id=UUID(int=1001),
            name="Invalid Target",
            version=1,
            confirmed_mappings=(("Order No", "sales_order.unknown"),),
        )


def test_rejects_duplicate_or_ambiguous_source_headers():
    sheet = make_sheet(["Order No", " order-no "])

    with pytest.raises(ValueError, match="duplicated or ambiguous"):
        build_mapping_profile(
            sheet,
            company_id=UUID(int=1001),
            name="Duplicate Header",
            version=1,
            confirmed_mappings=(("Order No", "sales_order.order_number"),),
        )


def test_rejects_selecting_the_same_source_column_twice():
    sheet = make_sheet(["Order No", "Customer"])

    with pytest.raises(ValueError, match="selected more than once"):
        build_mapping_profile(
            sheet,
            company_id=UUID(int=1001),
            name="Repeated Source",
            version=1,
            confirmed_mappings=(
                ("Order No", "sales_order.order_number"),
                (" order no ", "sales_order.status"),
            ),
        )


def test_rejects_mapping_two_columns_to_same_canonical_field():
    sheet = make_sheet(["Order No", "Order ID"])

    with pytest.raises(ValueError, match="Canonical field .* selected more than once"):
        build_mapping_profile(
            sheet,
            company_id=UUID(int=1001),
            name="Target Collision",
            version=1,
            confirmed_mappings=(
                ("Order No", "sales_order.order_number"),
                ("Order ID", "sales_order.order_number"),
            ),
        )


def test_rejects_sheet_without_a_confirmed_header_row():
    sheet = make_sheet(["Order No"], header_row=None)

    with pytest.raises(ValueError, match="without a confirmed header row"):
        build_mapping_profile(
            sheet,
            company_id=UUID(int=1001),
            name="No Header",
            version=1,
            confirmed_mappings=(("Order No", "sales_order.order_number"),),
        )


def test_supports_custom_canonical_catalogue_and_source_system():
    sheet = make_sheet(["Asset Tag"])
    source_system_id = UUID(int=1002)
    definitions = (
        FieldDefinition("machine.machine_code", ("asset tag",)),
    )

    profile = build_mapping_profile(
        sheet,
        company_id=UUID(int=1001),
        name="Machine Import",
        version=2,
        source_system_id=source_system_id,
        confirmed_mappings=(("Asset Tag", "machine.machine_code"),),
        definitions=definitions,
    )

    assert profile.source_system_id == source_system_id
    assert profile.mapping_definition == (("Asset Tag", "machine.machine_code"),)


def test_normalized_column_label_resolves_to_actual_sheet_label():
    sheet = make_sheet([" Sipariş No ", "Müşteri"])

    profile = build_mapping_profile(
        sheet,
        company_id=UUID(int=1001),
        name="Turkish Orders",
        version=1,
        confirmed_mappings=(("siparis no", "sales_order.order_number"),),
    )

    assert profile.mapping_definition == (("Sipariş No", "sales_order.order_number"),)


def test_rejects_malformed_confirmation_entry():
    sheet = make_sheet(["Order No"])

    with pytest.raises(ValueError, match="Each confirmed mapping must contain"):
        build_mapping_profile(
            sheet,
            company_id=UUID(int=1001),
            name="Malformed",
            version=1,
            confirmed_mappings=(("Order No",),),
        )
