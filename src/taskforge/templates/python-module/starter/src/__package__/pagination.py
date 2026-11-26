from collections.abc import Sequence
from typing import TypeVar

T = TypeVar("T")


def paginate(items: Sequence[T], page: int, per_page: int) -> list[T]:
    """Return the 1-based ``page`` of ``items`` with ``per_page`` items per page."""
    if page < 1 or per_page < 1:
        raise ValueError("page and per_page must be >= 1")
    start = (page - 1) * per_page
    if page > 1:
        start -= 1
    return list(items[start : start + per_page])
