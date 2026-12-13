import sqlite3
from uuid import UUID, uuid4

import pytest

from domain_models import MappingProfile
from mapping_profile_builder import build_mapping_profile
from source_inspector import PreviewRow
from source_mapping_preview import SheetMappingPreview
from mapping_profile_store import (
    MappingProfileConflictError,
    MappingProfileStorageError,
    MappingProfileStore,
)


COMPANY_A = UUID(int=2001)
COMPANY_B = UUID(int=2002)


def make_profile(
    *,
    company_id=COMPANY_A,
    name="Factory Orders",
    version=1,
    source_system_id=None,
    profile_id=None,
):
    return MappingProfile(
        id=profile_id or uuid4(),
        company_id=company_id,
        name=name,
        version=version,
        source_system_id=source_system_id,
        mapping_definition=(
            ("Order No", "sales_order.order_number"),
            ("Customer", "customer.name"),
        ),
    )


def test_saves_and_reads_mapping_profile(tmp_path):
    database = tmp_path / "innertech" / "mapping_profiles.db"
    profile = make_profile()

    with MappingProfileStore(database) as store:
        saved = store.save(profile)
        loaded = store.get_by_id(profile.id, company_id=COMPANY_A)

    assert saved == profile
    assert loaded == profile
    assert database.exists()


def test_profile_survives_store_close_and_reopen(tmp_path):
    database = tmp_path / "profiles.db"
    profile = make_profile()

    with MappingProfileStore(database) as store:
        store.save(profile)

    with MappingProfileStore(database) as reopened:
        loaded = reopened.get_by_id(profile.id, company_id=COMPANY_A)

    assert loaded == profile


def test_reads_are_scoped_to_company(tmp_path):
    profile = make_profile()
    with MappingProfileStore(tmp_path / "profiles.db") as store:
        store.save(profile)

        assert store.get_by_id(profile.id, company_id=COMPANY_B) is None
        assert store.get_by_id(profile.id, company_id=COMPANY_A) == profile


def test_lists_only_profiles_for_requested_company(tmp_path):
    first = make_profile(name="Orders")
    second = make_profile(name="Orders", version=2)
    other_company = make_profile(company_id=COMPANY_B, name="Orders")

    with MappingProfileStore(tmp_path / "profiles.db") as store:
        for profile in (first, second, other_company):
            store.save(profile)

        results = store.list_for_company(COMPANY_A)

    assert results == (second, first)


def test_same_profile_name_and_version_are_allowed_for_different_companies(tmp_path):
    first = make_profile(company_id=COMPANY_A, name="Orders", version=1)
    second = make_profile(company_id=COMPANY_B, name="Orders", version=1)

    with MappingProfileStore(tmp_path / "profiles.db") as store:
        store.save(first)
        store.save(second)

        assert store.get_by_id(first.id, company_id=COMPANY_A) == first
        assert store.get_by_id(second.id, company_id=COMPANY_B) == second
        assert store.list_for_company(COMPANY_A) == (first,)
        assert store.list_for_company(COMPANY_B) == (second,)


def test_same_name_with_a_new_version_is_allowed(tmp_path):
    version_one = make_profile(name="Orders", version=1)
    version_two = make_profile(name="Orders", version=2)

    with MappingProfileStore(tmp_path / "profiles.db") as store:
        store.save(version_one)
        store.save(version_two)

        loaded = store.list_for_company(COMPANY_A)

    assert [profile.version for profile in loaded] == [2, 1]


def test_duplicate_company_name_version_is_rejected(tmp_path):
    first = make_profile(name="Orders", version=1)
    duplicate = make_profile(name="Orders", version=1)

    with MappingProfileStore(tmp_path / "profiles.db") as store:
        store.save(first)
        with pytest.raises(MappingProfileConflictError, match="company/name/version"):
            store.save(duplicate)


def test_duplicate_profile_id_is_rejected_even_across_companies(tmp_path):
    profile_id = uuid4()
    first = make_profile(company_id=COMPANY_A, profile_id=profile_id)
    second = make_profile(company_id=COMPANY_B, profile_id=profile_id)

    with MappingProfileStore(tmp_path / "profiles.db") as store:
        store.save(first)
        with pytest.raises(MappingProfileConflictError, match="ID"):
            store.save(second)


def test_mapping_unicode_is_preserved(tmp_path):
    profile = MappingProfile(
        company_id=COMPANY_A,
        name="Üretim Siparişleri",
        version=1,
        mapping_definition=(("Sipariş No", "sales_order.order_number"),),
    )

    with MappingProfileStore(tmp_path / "profiles.db") as store:
        store.save(profile)
        loaded = store.get_by_id(profile.id, company_id=COMPANY_A)

    assert loaded == profile
    assert loaded.mapping_definition[0][0] == "Sipariş No"


def test_optional_source_system_id_round_trips(tmp_path):
    source_system_id = UUID(int=2099)
    profile = make_profile(source_system_id=source_system_id)

    with MappingProfileStore(tmp_path / "profiles.db") as store:
        store.save(profile)
        loaded = store.get_by_id(profile.id, company_id=COMPANY_A)

    assert loaded.source_system_id == source_system_id


def test_list_returns_empty_tuple_for_company_without_profiles(tmp_path):
    with MappingProfileStore(tmp_path / "profiles.db") as store:
        assert store.list_for_company(COMPANY_A) == ()


def test_rejects_objects_that_are_not_mapping_profiles(tmp_path):
    with MappingProfileStore(tmp_path / "profiles.db") as store:
        with pytest.raises(TypeError, match="MappingProfile instance"):
            store.save({"name": "not a profile"})


def test_store_can_use_in_memory_database():
    profile = make_profile()

    with MappingProfileStore(":memory:") as store:
        store.save(profile)
        loaded = store.get_by_id(profile.id, company_id=COMPANY_A)

    assert loaded == profile


def test_operations_after_close_raise_clear_error(tmp_path):
    store = MappingProfileStore(tmp_path / "profiles.db")
    store.close()

    with pytest.raises(RuntimeError, match="MappingProfileStore is closed"):
        store.list_for_company(COMPANY_A)


def test_corrupt_stored_mapping_is_reported_as_storage_error(tmp_path):
    database = tmp_path / "profiles.db"
    profile = make_profile()

    with MappingProfileStore(database) as store:
        store.save(profile)

    connection = sqlite3.connect(database)
    connection.execute(
        "UPDATE mapping_profiles SET mapping_definition_json = ? WHERE id = ?",
        ("not-json", str(profile.id)),
    )
    connection.commit()
    connection.close()

    with MappingProfileStore(database) as store:
        with pytest.raises(MappingProfileStorageError, match="invalid or corrupted"):
            store.get_by_id(profile.id, company_id=COMPANY_A)



def test_store_remains_usable_after_duplicate_version_conflict(tmp_path):
    first = make_profile(name="Orders", version=1)
    duplicate = make_profile(name="Orders", version=1)
    next_version = make_profile(name="Orders", version=2)

    with MappingProfileStore(tmp_path / "profiles.db") as store:
        store.save(first)
        with pytest.raises(MappingProfileConflictError):
            store.save(duplicate)
        store.save(next_version)

        assert store.list_for_company(COMPANY_A) == (next_version, first)


def test_rejects_database_created_by_newer_schema_version(tmp_path):
    database = tmp_path / "future.db"
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA user_version = 999")
    connection.commit()
    connection.close()

    with pytest.raises(MappingProfileStorageError, match="newer than the supported version"):
        MappingProfileStore(database)


def test_rejects_blank_database_path():
    with pytest.raises(ValueError, match="database_path must not be blank"):
        MappingProfileStore("   ")



def test_persists_profile_created_from_explicit_column_confirmations(tmp_path):
    sheet = SheetMappingPreview(
        name="Orders",
        header_row=1,
        columns=("Sipariş No", "Müşteri"),
        preview_rows=(
            PreviewRow(row_number=1, values=("Sipariş No", "Müşteri")),
            PreviewRow(row_number=2, values=("SO-300", "Örnek Müşteri")),
        ),
        suggestions=(),
        hidden=False,
        warnings=(),
    )
    profile = build_mapping_profile(
        sheet,
        company_id=COMPANY_A,
        name="Turkish ERP Orders",
        version=1,
        confirmed_mappings=(
            ("Sipariş No", "sales_order.order_number"),
            ("Müşteri", "customer.name"),
        ),
    )
    database = tmp_path / "profiles.db"

    with MappingProfileStore(database) as store:
        store.save(profile)

    with MappingProfileStore(database) as reopened:
        restored = reopened.get_by_id(profile.id, company_id=COMPANY_A)

    assert restored == profile
