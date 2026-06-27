"""MongoEngine query helpers."""

from __future__ import annotations

from typing import Any, TypeVar

T = TypeVar("T")


def first_with_related(queryset: Any) -> T | None:
    """MongoEngine select_related() returns a list, not a QuerySet."""
    rows = queryset.select_related()
    if not rows:
        return None
    return rows[0]
