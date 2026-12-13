from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from uuid import UUID

from domain_models import MappingProfile


SCHEMA_VERSION = 1


class MappingProfileConflictError(ValueError):
    """Raised when a profile ID or company/name/version already exists."""


class MappingProfileStorageError(RuntimeError):
    """Raised when stored mapping-profile data cannot be read safely."""


class MappingProfileStore:
    """Small SQLite-backed store for confirmed mapping profiles.

    The store owns one SQLite connection. Use it as a context manager or call
    close() when finished. Reads by ID always include company_id to avoid
    returning another company's mapping profile.
    """

    def __init__(
        self,
        database_path: str | Path,
        *,
        timeout_seconds: float = 5.0,
    ) -> None:
        raw_database_path = str(database_path).strip()
        if not raw_database_path:
            raise ValueError("database_path must not be blank.")

        if raw_database_path == ":memory:":
            self.database_path = raw_database_path
        else:
            resolved_path = Path(raw_database_path).expanduser().resolve()
            resolved_path.parent.mkdir(parents=True, exist_ok=True)
            self.database_path = str(resolved_path)

        self._connection = sqlite3.connect(
            self.database_path,
            timeout=timeout_seconds,
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._initialize_schema()
        self._closed = False

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("MappingProfileStore is closed.")

    def _initialize_schema(self) -> None:
        current_version = self._connection.execute(
            "PRAGMA user_version"
        ).fetchone()[0]

        if current_version > SCHEMA_VERSION:
            self._connection.close()
            raise MappingProfileStorageError(
                f"Database schema version {current_version} is newer than "
                f"the supported version {SCHEMA_VERSION}."
            )

        if current_version == 0:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS mapping_profiles (
                    id TEXT PRIMARY KEY,
                    company_id TEXT NOT NULL,
                    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
                    version INTEGER NOT NULL CHECK (version > 0),
                    source_system_id TEXT,
                    mapping_definition_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (company_id, name, version)
                );

                CREATE INDEX IF NOT EXISTS idx_mapping_profiles_company
                    ON mapping_profiles (company_id, name, version);

                PRAGMA user_version = 1;
                """
            )

    def save(self, profile: MappingProfile) -> MappingProfile:
        """Persist a confirmed profile; duplicate IDs/versions are rejected."""
        self._ensure_open()
        if not isinstance(profile, MappingProfile):
            raise TypeError("profile must be a MappingProfile instance.")

        mapping_json = json.dumps(
            [
                {"source_field": source_field, "canonical_field": canonical_field}
                for source_field, canonical_field in profile.mapping_definition
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )

        try:
            with self._connection:
                self._connection.execute(
                    """
                    INSERT INTO mapping_profiles (
                        id,
                        company_id,
                        name,
                        version,
                        source_system_id,
                        mapping_definition_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(profile.id),
                        str(profile.company_id),
                        profile.name,
                        profile.version,
                        (
                            str(profile.source_system_id)
                            if profile.source_system_id is not None
                            else None
                        ),
                        mapping_json,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            message = str(exc)
            if "UNIQUE constraint failed" in message or "PRIMARY KEY" in message:
                raise MappingProfileConflictError(
                    "A mapping profile with this ID or company/name/version "
                    "already exists."
                ) from exc
            raise MappingProfileStorageError(
                f"Unable to save mapping profile: {message}"
            ) from exc
        except sqlite3.Error as exc:
            raise MappingProfileStorageError(
                f"Unable to save mapping profile: {exc}"
            ) from exc

        return profile

    def get_by_id(
        self,
        profile_id: UUID,
        *,
        company_id: UUID,
    ) -> MappingProfile | None:
        """Return a profile only when it belongs to the requested company."""
        self._ensure_open()
        try:
            row = self._connection.execute(
                """
                SELECT id, company_id, name, version, source_system_id,
                       mapping_definition_json
                FROM mapping_profiles
                WHERE id = ? AND company_id = ?
                """,
                (str(profile_id), str(company_id)),
            ).fetchone()
        except sqlite3.Error as exc:
            raise MappingProfileStorageError(
                f"Unable to read mapping profile: {exc}"
            ) from exc

        return self._row_to_profile(row) if row is not None else None

    def list_for_company(
        self,
        company_id: UUID,
    ) -> tuple[MappingProfile, ...]:
        """List one company's profiles in stable name/version order."""
        self._ensure_open()
        try:
            rows = self._connection.execute(
                """
                SELECT id, company_id, name, version, source_system_id,
                       mapping_definition_json
                FROM mapping_profiles
                WHERE company_id = ?
                ORDER BY name COLLATE NOCASE, version DESC, id
                """,
                (str(company_id),),
            ).fetchall()
        except sqlite3.Error as exc:
            raise MappingProfileStorageError(
                f"Unable to list mapping profiles: {exc}"
            ) from exc

        return tuple(self._row_to_profile(row) for row in rows)

    @staticmethod
    def _row_to_profile(row: sqlite3.Row) -> MappingProfile:
        try:
            raw_mapping = json.loads(row["mapping_definition_json"])
            if not isinstance(raw_mapping, list):
                raise ValueError("mapping definition must be a JSON list.")

            mapping_definition: list[tuple[str, str]] = []
            for entry in raw_mapping:
                if not isinstance(entry, dict):
                    raise ValueError("mapping entry must be an object.")
                source_field = entry.get("source_field")
                canonical_field = entry.get("canonical_field")
                if not isinstance(source_field, str) or not isinstance(
                    canonical_field, str
                ):
                    raise ValueError("mapping entry fields must be strings.")
                mapping_definition.append((source_field, canonical_field))

            source_system_raw = row["source_system_id"]
            return MappingProfile(
                id=UUID(row["id"]),
                company_id=UUID(row["company_id"]),
                name=row["name"],
                version=row["version"],
                source_system_id=(
                    UUID(source_system_raw) if source_system_raw else None
                ),
                mapping_definition=tuple(mapping_definition),
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise MappingProfileStorageError(
                "Stored mapping profile is invalid or corrupted."
            ) from exc

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        if not self._closed:
            self._connection.close()
            self._closed = True

    def __enter__(self) -> MappingProfileStore:
        self._ensure_open()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.close()
        return False


__all__ = [
    "MappingProfileConflictError",
    "MappingProfileStorageError",
    "MappingProfileStore",
]
