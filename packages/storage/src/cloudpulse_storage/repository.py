"""The repository interface every storage backend implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping

from pydantic import BaseModel

from cloudpulse_storage.pagination import Page, PageRequest
from cloudpulse_storage.specs import EntitySpec


class Repository[T: BaseModel](ABC):
    """CRUD + paginated listing for one entity type.

    Lists are ordered newest first. ``filters`` match exact values of the
    attributes declared in the entity's spec; unknown filter names are rejected
    so a typo never silently returns everything.
    """

    def __init__(self, spec: EntitySpec[T]) -> None:
        self.spec = spec

    @abstractmethod
    def create(self, entity: T) -> T:
        """Insert a new entity. Raises AlreadyExistsError if the ID is taken."""

    @abstractmethod
    def get(self, entity_id: str) -> T:
        """Fetch by ID. Raises NotFoundError."""

    @abstractmethod
    def update(self, entity: T) -> T:
        """Replace an existing entity.

        For versioned entities, ``entity.version`` must equal the stored version;
        the copy is written with ``version + 1`` and returned. Raises
        NotFoundError or VersionConflictError.
        """

    @abstractmethod
    def list(
        self, page: PageRequest | None = None, filters: Mapping[str, str] | None = None
    ) -> Page[T]:
        """All entities of this type, newest first."""

    @abstractmethod
    def list_by_parent(
        self,
        parent_id: str,
        page: PageRequest | None = None,
        filters: Mapping[str, str] | None = None,
    ) -> Page[T]:
        """Entities belonging to ``parent_id`` (e.g. an incident's timeline), newest first."""

    @abstractmethod
    def ping(self) -> None:
        """Raise StorageUnavailableError if the backend is not usable."""

    def _check_filters(self, filters: Mapping[str, str] | None) -> dict[str, str]:
        if not filters:
            return {}
        unknown = set(filters) - set(self.spec.filter_names)
        if unknown:
            raise ValueError(f"unsupported filter(s) for {self.spec.name}: {sorted(unknown)}")
        return dict(filters)

    def _bumped(self, entity: T) -> T:
        if not self.spec.versioned:
            return entity
        return entity.model_copy(update={"version": self.spec.version(entity) + 1})
