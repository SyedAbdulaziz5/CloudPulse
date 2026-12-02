"""In-memory repository: used by unit tests and as a zero-dependency fallback."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Mapping

from pydantic import BaseModel

from cloudpulse_storage.errors import AlreadyExistsError, NotFoundError, VersionConflictError
from cloudpulse_storage.pagination import Page, PageRequest, decode_cursor, encode_cursor
from cloudpulse_storage.repository import Repository
from cloudpulse_storage.specs import EntitySpec


class InMemoryRepository[T: BaseModel](Repository[T]):
    def __init__(self, spec: EntitySpec[T]) -> None:
        super().__init__(spec)
        self._items: dict[str, T] = {}
        self._lock = threading.Lock()

    def create(self, entity: T) -> T:
        entity_id = self.spec.entity_id(entity)
        with self._lock:
            if entity_id in self._items:
                raise AlreadyExistsError(self.spec.name, entity_id)
            self._items[entity_id] = entity.model_copy(deep=True)
        return entity

    def get(self, entity_id: str) -> T:
        with self._lock:
            item = self._items.get(entity_id)
        if item is None:
            raise NotFoundError(self.spec.name, entity_id)
        return item.model_copy(deep=True)

    def update(self, entity: T) -> T:
        entity_id = self.spec.entity_id(entity)
        with self._lock:
            current = self._items.get(entity_id)
            if current is None:
                raise NotFoundError(self.spec.name, entity_id)
            if self.spec.versioned and self.spec.version(current) != self.spec.version(entity):
                raise VersionConflictError(self.spec.name, entity_id, self.spec.version(entity))
            stored = self._bumped(entity)
            self._items[entity_id] = stored.model_copy(deep=True)
        return stored

    def list(
        self, page: PageRequest | None = None, filters: Mapping[str, str] | None = None
    ) -> Page[T]:
        return self._paginate(lambda _: True, page, filters)

    def list_by_parent(
        self,
        parent_id: str,
        page: PageRequest | None = None,
        filters: Mapping[str, str] | None = None,
    ) -> Page[T]:
        return self._paginate(lambda e: self.spec.parent(e) == parent_id, page, filters)

    def ping(self) -> None:
        return None

    def _paginate(
        self,
        predicate: Callable[[T], bool],
        page: PageRequest | None,
        filters: Mapping[str, str] | None,
    ) -> Page[T]:
        page = page or PageRequest()
        wanted = self._check_filters(filters)
        after = decode_cursor(page.cursor) if page.cursor else None
        with self._lock:
            snapshot: Iterable[T] = list(self._items.values())
        matches = sorted(
            (
                e
                for e in snapshot
                if predicate(e) and all(self.spec.filters(e).get(k) == v for k, v in wanted.items())
            ),
            key=self.spec.sort_key,
            reverse=True,
        )
        if after is not None:
            matches = [e for e in matches if self.spec.sort_key(e) < after]
        items = [e.model_copy(deep=True) for e in matches[: page.limit]]
        has_more = len(matches) > page.limit
        cursor = encode_cursor(self.spec.sort_key(items[-1])) if has_more and items else None
        return Page(items=items, next_cursor=cursor)
