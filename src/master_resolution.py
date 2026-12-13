from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from domain_models import Customer, Product
from sales_order_importer import SalesOrderImportResult


EntityType = Literal["customer", "product"]
ResolutionAction = Literal["link_existing", "create_new"]


class MasterResolutionError(ValueError):
    """Raised when a master-data review or explicit choice is invalid."""


@dataclass(frozen=True)
class MasterMatchCandidate:
    existing_id: UUID
    existing_code: str
    existing_name: str
    match_reasons: tuple[str, ...]

    @property
    def has_code_match(self) -> bool:
        return any(
            reason in {
                "external_code_match",
                "external_code_alias_match",
                "sku_match",
                "sku_alias_match",
            }
            for reason in self.match_reasons
        )


@dataclass(frozen=True)
class MasterResolutionItem:
    entity_type: EntityType
    incoming_id: UUID
    incoming_code: str
    incoming_name: str
    candidates: tuple[MasterMatchCandidate, ...]

    @property
    def status(self) -> str:
        if not self.candidates:
            return "no_match"
        if len(self.candidates) == 1:
            return "review_required"
        return "ambiguous"

    @property
    def requires_user_choice(self) -> bool:
        return True

    @property
    def suggested_candidate_id(self) -> UUID | None:
        """Return a display hint only; this is never an accepted decision."""
        if len(self.candidates) == 1:
            return self.candidates[0].existing_id
        return None


@dataclass(frozen=True)
class MasterResolutionPreview:
    company_id: UUID
    customers: tuple[MasterResolutionItem, ...]
    products: tuple[MasterResolutionItem, ...]

    @property
    def item_count(self) -> int:
        return len(self.customers) + len(self.products)

    @property
    def items_requiring_review(self) -> int:
        return sum(
            item.status != "no_match"
            for item in (*self.customers, *self.products)
        )


@dataclass(frozen=True)
class MasterResolutionChoice:
    entity_type: EntityType
    incoming_id: UUID
    action: ResolutionAction
    existing_id: UUID | None = None


@dataclass(frozen=True)
class MasterResolutionPlan:
    company_id: UUID
    customer_choices: tuple[MasterResolutionChoice, ...]
    product_choices: tuple[MasterResolutionChoice, ...]

    @property
    def linked_existing_count(self) -> int:
        return sum(
            choice.action == "link_existing"
            for choice in (*self.customer_choices, *self.product_choices)
        )

    @property
    def create_new_count(self) -> int:
        return sum(
            choice.action == "create_new"
            for choice in (*self.customer_choices, *self.product_choices)
        )


def _normalize(value: str) -> str:
    return " ".join(value.strip().casefold().split())


def _candidate(
    existing_id: UUID,
    existing_code: str,
    existing_name: str,
    reasons: set[str],
) -> MasterMatchCandidate:
    ordered_reasons = tuple(
        reason
        for reason in (
            "external_code_match",
            "external_code_alias_match",
            "sku_match",
            "sku_alias_match",
            "name_match",
            "product_identity_match",
            "name_conflict",
        )
        if reason in reasons
    )
    return MasterMatchCandidate(
        existing_id=existing_id,
        existing_code=existing_code,
        existing_name=existing_name,
        match_reasons=ordered_reasons,
    )


def _build_customer_item(
    incoming: Customer,
    existing_customers: tuple[Customer, ...],
    customer_aliases: dict[UUID, tuple[str, ...]],
) -> MasterResolutionItem:
    candidates: dict[UUID, set[str]] = {}
    incoming_code = _normalize(incoming.external_code)
    incoming_name = _normalize(incoming.name)

    for existing in existing_customers:
        reasons: set[str] = set()
        code_match = _normalize(existing.external_code) == incoming_code
        alias_match = any(
            _normalize(alias) == incoming_code
            for alias in customer_aliases.get(existing.id, ())
        )
        name_match = _normalize(existing.name) == incoming_name
        if code_match:
            reasons.add("external_code_match")
            if not name_match:
                reasons.add("name_conflict")
        elif alias_match:
            reasons.add("external_code_alias_match")
            if not name_match:
                reasons.add("name_conflict")
        if name_match:
            reasons.add("name_match")
        if reasons:
            candidates[existing.id] = reasons

    ranked = sorted(
        existing_customers,
        key=lambda entity: (
            0 if candidates.get(entity.id, set()) & {
                "external_code_match", "external_code_alias_match"
            } else 1,
            _normalize(entity.external_code),
            str(entity.id),
        ),
    )
    match_candidates = tuple(
        _candidate(
            entity.id,
            entity.external_code,
            entity.name,
            candidates[entity.id],
        )
        for entity in ranked
        if entity.id in candidates
    )
    return MasterResolutionItem(
        entity_type="customer",
        incoming_id=incoming.id,
        incoming_code=incoming.external_code,
        incoming_name=incoming.name,
        candidates=match_candidates,
    )


def _build_product_item(
    incoming: Product,
    existing_products: tuple[Product, ...],
    product_aliases: dict[UUID, tuple[str, ...]],
) -> MasterResolutionItem:
    candidates: dict[UUID, set[str]] = {}
    incoming_sku = _normalize(incoming.sku)
    incoming_identity = (
        _normalize(incoming.name),
        _normalize(incoming.product_type),
        _normalize(incoming.base_uom),
    )

    for existing in existing_products:
        reasons: set[str] = set()
        sku_match = _normalize(existing.sku) == incoming_sku
        alias_match = any(
            _normalize(alias) == incoming_sku
            for alias in product_aliases.get(existing.id, ())
        )
        existing_identity = (
            _normalize(existing.name),
            _normalize(existing.product_type),
            _normalize(existing.base_uom),
        )
        identity_match = existing_identity == incoming_identity

        if sku_match:
            reasons.add("sku_match")
            if not identity_match:
                reasons.add("name_conflict")
        elif alias_match:
            reasons.add("sku_alias_match")
            if not identity_match:
                reasons.add("name_conflict")
        if identity_match:
            reasons.add("product_identity_match")
        if reasons:
            candidates[existing.id] = reasons

    ranked = sorted(
        existing_products,
        key=lambda entity: (
            0 if candidates.get(entity.id, set()) & {
                "sku_match", "sku_alias_match"
            } else 1,
            _normalize(entity.sku),
            str(entity.id),
        ),
    )
    match_candidates = tuple(
        _candidate(
            entity.id,
            entity.sku,
            entity.name,
            candidates[entity.id],
        )
        for entity in ranked
        if entity.id in candidates
    )
    return MasterResolutionItem(
        entity_type="product",
        incoming_id=incoming.id,
        incoming_code=incoming.sku,
        incoming_name=incoming.name,
        candidates=match_candidates,
    )


def build_master_resolution_preview(
    import_result: SalesOrderImportResult,
    *,
    existing_customers: tuple[Customer, ...],
    existing_products: tuple[Product, ...],
    customer_aliases: dict[UUID, tuple[str, ...]] | None = None,
    product_aliases: dict[UUID, tuple[str, ...]] | None = None,
) -> MasterResolutionPreview:
    """Compare imported masters with one company's persisted master records.

    Matching is deterministic and intentionally conservative: exact normalized
    customer primary code, approved customer-code alias or name; exact normalized
    product primary SKU, approved SKU alias or exact product name/type/base-unit
    combination. No fuzzy matching or automatic linking occurs. Every imported
    master still requires an explicit choice.
    """
    if not isinstance(import_result, SalesOrderImportResult):
        raise TypeError("import_result must be a SalesOrderImportResult instance.")
    if not import_result.is_valid:
        raise MasterResolutionError("Only a validated import can be reviewed.")

    company_id = import_result.import_batch.company_id

    if any(not isinstance(item, Customer) for item in existing_customers):
        raise TypeError("existing_customers must contain Customer instances.")
    if any(not isinstance(item, Product) for item in existing_products):
        raise TypeError("existing_products must contain Product instances.")

    if any(item.company_id != company_id for item in existing_customers):
        raise MasterResolutionError(
            "Existing customers must belong to the import company."
        )
    if any(item.company_id != company_id for item in existing_products):
        raise MasterResolutionError(
            "Existing products must belong to the import company."
        )

    if len({item.id for item in existing_customers}) != len(existing_customers):
        raise MasterResolutionError("Existing customer IDs must be unique.")
    if len({item.id for item in existing_products}) != len(existing_products):
        raise MasterResolutionError("Existing product IDs must be unique.")
    if len({item.id for item in import_result.customers}) != len(import_result.customers):
        raise MasterResolutionError("Imported customer IDs must be unique.")
    if len({item.id for item in import_result.products}) != len(import_result.products):
        raise MasterResolutionError("Imported product IDs must be unique.")

    if any(item.company_id != company_id for item in import_result.customers):
        raise MasterResolutionError("Imported customers must belong to the import company.")
    if any(item.company_id != company_id for item in import_result.products):
        raise MasterResolutionError("Imported products must belong to the import company.")

    customer_aliases = customer_aliases or {}
    product_aliases = product_aliases or {}

    customer_items = tuple(
        _build_customer_item(incoming, existing_customers, customer_aliases)
        for incoming in import_result.customers
    )
    product_items = tuple(
        _build_product_item(incoming, existing_products, product_aliases)
        for incoming in import_result.products
    )
    return MasterResolutionPreview(
        company_id=company_id,
        customers=customer_items,
        products=product_items,
    )


def build_master_resolution_plan(
    preview: MasterResolutionPreview,
    choices: tuple[MasterResolutionChoice, ...],
) -> MasterResolutionPlan:
    """Validate explicit user choices against the preview; never infer choices."""
    if not isinstance(preview, MasterResolutionPreview):
        raise TypeError("preview must be a MasterResolutionPreview instance.")

    expected: dict[tuple[EntityType, UUID], MasterResolutionItem] = {}
    for item in (*preview.customers, *preview.products):
        key = (item.entity_type, item.incoming_id)
        if key in expected:
            raise MasterResolutionError("Preview contains duplicate incoming entity IDs.")
        expected[key] = item

    provided: dict[tuple[EntityType, UUID], MasterResolutionChoice] = {}
    for choice in choices:
        if not isinstance(choice, MasterResolutionChoice):
            raise TypeError("choices must contain MasterResolutionChoice instances.")
        key = (choice.entity_type, choice.incoming_id)
        if key in provided:
            raise MasterResolutionError("An incoming entity has more than one resolution choice.")
        if key not in expected:
            raise MasterResolutionError("A resolution choice references an entity outside the preview.")
        if choice.action not in {"link_existing", "create_new"}:
            raise MasterResolutionError("Resolution action must be link_existing or create_new.")

        item = expected[key]
        candidate_ids = {candidate.existing_id for candidate in item.candidates}

        if choice.action == "link_existing":
            if choice.existing_id is None:
                raise MasterResolutionError("link_existing requires an existing_id.")
            if choice.existing_id not in candidate_ids:
                raise MasterResolutionError(
                    "The selected existing record was not presented as a match candidate."
                )
        else:
            if choice.existing_id is not None:
                raise MasterResolutionError("create_new must not include an existing_id.")
            if any(candidate.has_code_match for candidate in item.candidates):
                raise MasterResolutionError(
                    "An exact external-code/SKU match exists; it must be reviewed before creating a separate master."
                )

        provided[key] = choice

    missing = set(expected) - set(provided)
    if missing:
        raise MasterResolutionError(
            f"Every imported customer/product needs an explicit choice; {len(missing)} choice(s) missing."
        )

    ordered_customer_choices = tuple(
        provided[("customer", item.incoming_id)]
        for item in preview.customers
    )
    ordered_product_choices = tuple(
        provided[("product", item.incoming_id)]
        for item in preview.products
    )
    return MasterResolutionPlan(
        company_id=preview.company_id,
        customer_choices=ordered_customer_choices,
        product_choices=ordered_product_choices,
    )


__all__ = [
    "MasterMatchCandidate",
    "MasterResolutionChoice",
    "MasterResolutionError",
    "MasterResolutionItem",
    "MasterResolutionPlan",
    "MasterResolutionPreview",
    "build_master_resolution_plan",
    "build_master_resolution_preview",
]
