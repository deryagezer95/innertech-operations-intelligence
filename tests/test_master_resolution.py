import csv
from datetime import datetime, timezone
from uuid import UUID

import pytest

from domain_models import Customer, MappingProfile, Product
from master_resolution import (
    MasterResolutionChoice,
    MasterResolutionError,
    build_master_resolution_plan,
    build_master_resolution_preview,
)
from sales_order_importer import import_sales_orders


COMPANY_ID = UUID(int=5101)
SITE_ID = UUID(int=5102)

HEADERS = (
    "Order No",
    "Order Date",
    "Due Date",
    "Status",
    "Currency",
    "Customer Code",
    "Customer Name",
    "SKU",
    "Product Name",
    "Product Type",
    "Base UOM",
    "Quantity",
    "UOM",
    "Line No",
    "Unit Price",
)
MAPPINGS = (
    ("Order No", "sales_order.order_number"),
    ("Order Date", "sales_order.order_date"),
    ("Due Date", "sales_order.requested_delivery_date"),
    ("Status", "sales_order.status"),
    ("Currency", "sales_order.currency"),
    ("Customer Code", "customer.external_code"),
    ("Customer Name", "customer.name"),
    ("SKU", "product.sku"),
    ("Product Name", "product.name"),
    ("Product Type", "product.product_type"),
    ("Base UOM", "product.base_uom"),
    ("Quantity", "sales_order_line.quantity"),
    ("UOM", "sales_order_line.uom"),
    ("Line No", "sales_order_line.line_number"),
    ("Unit Price", "sales_order_line.unit_price"),
)


def make_profile():
    return MappingProfile(
        company_id=COMPANY_ID,
        name="Factory Orders",
        version=1,
        mapping_definition=MAPPINGS,
    )


def make_import(tmp_path, *, customer_code="C-NEW", customer_name="Adana Makine",
                sku="P-NEW", product_name="Pump", product_type="finished_good",
                base_uom="EA", quantity="10"):
    path = tmp_path / "orders.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(HEADERS)
        writer.writerow(
            (
                "SO-801",
                "2026-12-10",
                "2026-12-20",
                "Open",
                "TRY",
                customer_code,
                customer_name,
                sku,
                product_name,
                product_type,
                base_uom,
                quantity,
                "EA",
                "1",
                "25.50",
            )
        )
    return import_sales_orders(
        path,
        profile=make_profile(),
        site_id=SITE_ID,
        header_row=1,
        imported_at=datetime(2026, 12, 13, 10, tzinfo=timezone.utc),
    )


def make_preview(tmp_path, *, existing_customers=(), existing_products=(), **kwargs):
    imported = make_import(tmp_path, **kwargs)
    preview = build_master_resolution_preview(
        imported,
        existing_customers=tuple(existing_customers),
        existing_products=tuple(existing_products),
    )
    return imported, preview


def test_customer_matches_by_exact_code_even_when_name_differs(tmp_path):
    existing = Customer(
        id=UUID(int=5110),
        company_id=COMPANY_ID,
        external_code="C-NEW",
        name="Adana Makine Sanayi",
    )
    _, preview = make_preview(
        tmp_path,
        existing_customers=(existing,),
    )

    item = preview.customers[0]
    assert item.status == "review_required"
    assert item.requires_user_choice is True
    assert item.suggested_candidate_id == existing.id
    assert item.candidates[0].match_reasons == (
        "external_code_match",
        "name_conflict",
    )


def test_customer_code_and_name_matching_is_case_and_whitespace_insensitive(tmp_path):
    existing = Customer(
        id=UUID(int=5111),
        company_id=COMPANY_ID,
        external_code="  c-new ",
        name="  ADANA   MAKINE ",
    )
    _, preview = make_preview(
        tmp_path,
        existing_customers=(existing,),
    )

    reasons = preview.customers[0].candidates[0].match_reasons
    assert reasons == ("external_code_match", "name_match")


def test_customer_can_be_suggested_by_exact_name_with_different_code(tmp_path):
    existing = Customer(
        id=UUID(int=5112),
        company_id=COMPANY_ID,
        external_code="C-OLD",
        name="Adana Makine",
    )
    _, preview = make_preview(
        tmp_path,
        existing_customers=(existing,),
    )

    candidate = preview.customers[0].candidates[0]
    assert candidate.existing_id == existing.id
    assert candidate.match_reasons == ("name_match",)


def test_multiple_customer_name_matches_are_marked_ambiguous(tmp_path):
    first = Customer(id=UUID(int=5113), company_id=COMPANY_ID, external_code="C-OLD-1", name="Adana Makine")
    second = Customer(id=UUID(int=5114), company_id=COMPANY_ID, external_code="C-OLD-2", name="Adana Makine")
    _, preview = make_preview(
        tmp_path,
        existing_customers=(second, first),
    )

    item = preview.customers[0]
    assert item.status == "ambiguous"
    assert item.suggested_candidate_id is None
    assert {candidate.existing_id for candidate in item.candidates} == {
        first.id,
        second.id,
    }


def test_exact_customer_code_candidate_is_ranked_before_name_only_candidate(tmp_path):
    code_match = Customer(id=UUID(int=5115), company_id=COMPANY_ID, external_code="C-NEW", name="Old Name")
    name_match = Customer(id=UUID(int=5116), company_id=COMPANY_ID, external_code="C-OTHER", name="Adana Makine")
    _, preview = make_preview(
        tmp_path,
        existing_customers=(name_match, code_match),
    )

    assert preview.customers[0].candidates[0].existing_id == code_match.id


def test_existing_customer_and_product_aliases_are_recognized_as_code_matches(tmp_path):
    existing_customer = Customer(
        id=UUID(int=5180),
        company_id=COMPANY_ID,
        external_code="C-MAIN",
        name="Adana Makine",
    )
    existing_product = Product(
        id=UUID(int=5181),
        company_id=COMPANY_ID,
        sku="P-MAIN",
        name="Pump",
        product_type="finished_good",
        base_uom="EA",
    )
    imported = make_import(
        tmp_path,
        customer_code="C-ALIAS",
        sku="P-ALIAS",
    )

    preview = build_master_resolution_preview(
        imported,
        existing_customers=(existing_customer,),
        existing_products=(existing_product,),
        customer_aliases={existing_customer.id: ("C-ALIAS",)},
        product_aliases={existing_product.id: ("P-ALIAS",)},
    )

    customer_candidate = preview.customers[0].candidates[0]
    product_candidate = preview.products[0].candidates[0]
    assert customer_candidate.match_reasons == (
        "external_code_alias_match",
        "name_match",
    )
    assert product_candidate.match_reasons == (
        "sku_alias_match",
        "product_identity_match",
    )
    assert customer_candidate.has_code_match is True
    assert product_candidate.has_code_match is True


def test_product_matches_by_exact_sku_and_reports_name_conflict(tmp_path):
    existing = Product(
        id=UUID(int=5120),
        company_id=COMPANY_ID,
        sku="P-NEW",
        name="Pump Assembly",
        product_type="finished_good",
        base_uom="EA",
    )
    _, preview = make_preview(
        tmp_path,
        existing_products=(existing,),
    )

    item = preview.products[0]
    assert item.status == "review_required"
    assert item.candidates[0].existing_id == existing.id
    assert item.candidates[0].match_reasons == ("sku_match", "name_conflict")


def test_product_matches_by_exact_normalized_identity_with_different_sku(tmp_path):
    existing = Product(
        id=UUID(int=5121),
        company_id=COMPANY_ID,
        sku="OLD-PUMP",
        name="  PUMP ",
        product_type="FINISHED_GOOD",
        base_uom=" ea ",
    )
    _, preview = make_preview(
        tmp_path,
        existing_products=(existing,),
    )

    candidate = preview.products[0].candidates[0]
    assert candidate.existing_id == existing.id
    assert candidate.match_reasons == ("product_identity_match",)


@pytest.mark.parametrize(
    "existing",
    [
        Product(id=UUID(int=5122), company_id=COMPANY_ID, sku="OLD-1", name="Pump", product_type="raw_material", base_uom="EA"),
        Product(id=UUID(int=5123), company_id=COMPANY_ID, sku="OLD-2", name="Pump", product_type="finished_good", base_uom="KG"),
    ],
)
def test_product_name_alone_does_not_create_a_candidate(tmp_path, existing):
    _, preview = make_preview(
        tmp_path,
        existing_products=(existing,),
    )

    assert preview.products[0].status == "no_match"
    assert preview.products[0].candidates == ()


def test_unmatched_records_are_not_auto_created_or_auto_linked(tmp_path):
    imported, preview = make_preview(tmp_path)

    assert preview.item_count == 2
    assert preview.items_requiring_review == 0
    assert preview.customers[0].status == "no_match"
    assert preview.products[0].status == "no_match"

    with pytest.raises(MasterResolutionError, match="explicit choice"):
        build_master_resolution_plan(preview, ())


def test_preview_rejects_existing_records_from_another_company(tmp_path):
    imported = make_import(tmp_path)
    other_company_customer = Customer(
        id=UUID(int=5190),
        company_id=UUID(int=5191),
        external_code="C-NEW",
        name="Adana Makine",
    )

    with pytest.raises(MasterResolutionError, match="belong to the import company"):
        build_master_resolution_preview(
            imported,
            existing_customers=(other_company_customer,),
            existing_products=(),
        )


def test_preview_rejects_a_rejected_import(tmp_path):
    imported = make_import(tmp_path, quantity="0")
    assert imported.is_valid is False

    with pytest.raises(MasterResolutionError, match="validated import"):
        build_master_resolution_preview(
            imported,
            existing_customers=(),
            existing_products=(),
        )


def test_explicit_choices_can_link_customer_and_product(tmp_path):
    existing_customer = Customer(
        id=UUID(int=5130), company_id=COMPANY_ID,
        external_code="C-OLD", name="Adana Makine"
    )
    existing_product = Product(
        id=UUID(int=5131), company_id=COMPANY_ID, sku="P-OLD",
        name="Pump", product_type="finished_good", base_uom="EA"
    )
    _, preview = make_preview(
        tmp_path,
        existing_customers=(existing_customer,),
        existing_products=(existing_product,),
    )

    plan = build_master_resolution_plan(
        preview,
        (
            MasterResolutionChoice(
                "customer",
                preview.customers[0].incoming_id,
                "link_existing",
                existing_customer.id,
            ),
            MasterResolutionChoice(
                "product",
                preview.products[0].incoming_id,
                "link_existing",
                existing_product.id,
            ),
        ),
    )

    assert plan.linked_existing_count == 2
    assert plan.create_new_count == 0
    assert plan.customer_choices[0].existing_id == existing_customer.id
    assert plan.product_choices[0].existing_id == existing_product.id


def test_explicit_create_new_choices_are_valid_when_there_are_no_code_conflicts(tmp_path):
    _, preview = make_preview(tmp_path)

    plan = build_master_resolution_plan(
        preview,
        (
            MasterResolutionChoice("customer", preview.customers[0].incoming_id, "create_new"),
            MasterResolutionChoice("product", preview.products[0].incoming_id, "create_new"),
        ),
    )

    assert plan.create_new_count == 2
    assert plan.linked_existing_count == 0


def test_every_imported_master_requires_one_explicit_choice(tmp_path):
    existing_customer = Customer(
        id=UUID(int=5140), company_id=COMPANY_ID,
        external_code="C-NEW", name="Adana Makine"
    )
    _, preview = make_preview(
        tmp_path,
        existing_customers=(existing_customer,),
    )

    with pytest.raises(MasterResolutionError, match="choice\\(s\\) missing"):
        build_master_resolution_plan(
            preview,
            (
                MasterResolutionChoice(
                    "customer",
                    preview.customers[0].incoming_id,
                    "link_existing",
                    existing_customer.id,
                ),
            ),
        )


def test_cannot_link_to_a_record_that_was_not_a_candidate(tmp_path):
    _, preview = make_preview(tmp_path)
    arbitrary_id = UUID(int=5150)

    with pytest.raises(MasterResolutionError, match="not presented as a match candidate"):
        build_master_resolution_plan(
            preview,
            (
                MasterResolutionChoice(
                    "customer",
                    preview.customers[0].incoming_id,
                    "link_existing",
                    arbitrary_id,
                ),
                MasterResolutionChoice(
                    "product",
                    preview.products[0].incoming_id,
                    "create_new",
                ),
            ),
        )


def test_exact_code_match_cannot_be_ignored_by_creating_a_duplicate_master(tmp_path):
    existing = Customer(
        id=UUID(int=5160), company_id=COMPANY_ID,
        external_code="C-NEW", name="Adana Makine"
    )
    _, preview = make_preview(
        tmp_path,
        existing_customers=(existing,),
    )

    with pytest.raises(MasterResolutionError, match="exact external-code/SKU match"):
        build_master_resolution_plan(
            preview,
            (
                MasterResolutionChoice("customer", preview.customers[0].incoming_id, "create_new"),
                MasterResolutionChoice("product", preview.products[0].incoming_id, "create_new"),
            ),
        )


def test_duplicate_choices_for_one_incoming_record_are_rejected(tmp_path):
    _, preview = make_preview(tmp_path)
    customer_id = preview.customers[0].incoming_id

    with pytest.raises(MasterResolutionError, match="more than one resolution choice"):
        build_master_resolution_plan(
            preview,
            (
                MasterResolutionChoice("customer", customer_id, "create_new"),
                MasterResolutionChoice("customer", customer_id, "create_new"),
                MasterResolutionChoice("product", preview.products[0].incoming_id, "create_new"),
            ),
        )


def test_resolution_choices_for_unknown_incoming_records_are_rejected(tmp_path):
    _, preview = make_preview(tmp_path)

    with pytest.raises(MasterResolutionError, match="outside the preview"):
        build_master_resolution_plan(
            preview,
            (
                MasterResolutionChoice("customer", UUID(int=5195), "create_new"),
                MasterResolutionChoice("product", preview.products[0].incoming_id, "create_new"),
            ),
        )


def test_candidate_preview_never_counts_as_an_accepted_resolution(tmp_path):
    existing = Customer(
        id=UUID(int=5170), company_id=COMPANY_ID,
        external_code="C-NEW", name="Adana Makine"
    )
    _, preview = make_preview(
        tmp_path,
        existing_customers=(existing,),
    )

    item = preview.customers[0]
    assert item.suggested_candidate_id == existing.id
    with pytest.raises(MasterResolutionError, match="explicit choice"):
        build_master_resolution_plan(
            preview,
            (
                MasterResolutionChoice(
                    "product",
                    preview.products[0].incoming_id,
                    "create_new",
                ),
            ),
        )
