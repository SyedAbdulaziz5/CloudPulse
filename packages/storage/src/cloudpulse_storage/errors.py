"""Persistence errors, independent of the storage backend."""

from __future__ import annotations


class StorageError(Exception):
    """Base class for persistence failures."""


class NotFoundError(StorageError):
    def __init__(self, entity: str, entity_id: str) -> None:
        super().__init__(f"{entity} '{entity_id}' was not found")
        self.entity = entity
        self.entity_id = entity_id


class AlreadyExistsError(StorageError):
    def __init__(self, entity: str, entity_id: str) -> None:
        super().__init__(f"{entity} '{entity_id}' already exists")
        self.entity = entity
        self.entity_id = entity_id


class VersionConflictError(StorageError):
    """Optimistic-concurrency failure: someone else updated the entity first."""

    def __init__(self, entity: str, entity_id: str, expected_version: int) -> None:
        super().__init__(
            f"{entity} '{entity_id}' was modified concurrently "
            f"(expected version {expected_version})"
        )
        self.entity = entity
        self.entity_id = entity_id
        self.expected_version = expected_version


class InvalidCursorError(StorageError):
    def __init__(self) -> None:
        super().__init__("pagination cursor is invalid or expired")


class StorageUnavailableError(StorageError):
    """The backend could not be reached or returned an unexpected error."""
