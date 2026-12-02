"""API-level pagination: query parameters in, a typed page envelope out."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Query
from pydantic import BaseModel

from cloudpulse_storage import MAX_PAGE_SIZE, Page, PageRequest


def page_params(
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE, description="Items per page.")] = 25,
    cursor: Annotated[
        str | None, Query(max_length=512, description="Opaque cursor from a previous page.")
    ] = None,
) -> PageRequest:
    return PageRequest(limit=limit, cursor=cursor)


PageDep = Annotated[PageRequest, Depends(page_params)]
"""Use as a route parameter type: ``def list_items(page: PageDep): ...``"""


class PageResponse[T](BaseModel):
    items: list[T]
    next_cursor: str | None = None

    @classmethod
    def from_page(cls, page: Page[T]) -> PageResponse[T]:
        return cls(items=page.items, next_cursor=page.next_cursor)
