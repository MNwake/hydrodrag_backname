"""IHRA membership number generation and migration helpers."""

from __future__ import annotations

import re
from typing import Any

from mongoengine.connection import get_db
from pymongo import ReturnDocument
from pymongo.collection import Collection

PREFIX = "IHRA"
COUNTER_ID = "ihra_membership_number"
START = 500101

LEGACY_PATTERN = re.compile(r"^IHRA-[a-f0-9]{24}$")
SEQUENTIAL_PATTERN = re.compile(r"^IHRA-\d{6}$")

_COUNTERS_COLLECTION = "counters"
_RACERS_COLLECTION = "racers"


def is_legacy_objectid_membership(value: str | None) -> bool:
    if not value or not str(value).strip():
        return False
    return bool(LEGACY_PATTERN.match(str(value).strip()))


def is_sequential_ihra_number(value: str | None) -> bool:
    if not value or not str(value).strip():
        return False
    return bool(SEQUENTIAL_PATTERN.match(str(value).strip()))


def format_membership_number(seq: int) -> str:
    return f"{PREFIX}-{seq:06d}"


def parse_sequential_number(value: str | None) -> int | None:
    if not value or not is_sequential_ihra_number(value):
        return None
    return int(str(value).strip().split("-", 1)[1])


def _counters_collection(db: Any | None = None) -> Collection:
    database = db if db is not None else get_db()
    return database[_COUNTERS_COLLECTION]


def _racers_collection(db: Any | None = None) -> Collection:
    database = db if db is not None else get_db()
    return database[_RACERS_COLLECTION]


def next_number(*, db: Any | None = None) -> str:
    """Atomically assign the next sequential IHRA membership number."""
    coll = _counters_collection(db)
    doc = coll.find_one_and_update(
        {"_id": COUNTER_ID},
        {"$inc": {"next": 1}},
        upsert=True,
        return_document=ReturnDocument.BEFORE,
    )
    seq = START if doc is None else int(doc.get("next", START))
    return format_membership_number(seq)


def sync_counter(next_value: int, *, db: Any | None = None) -> None:
    """Set counter to next_value only if greater than the stored value."""
    coll = _counters_collection(db)
    coll.update_one(
        {"_id": COUNTER_ID},
        [
            {
                "$set": {
                    "next": {
                        "$max": [
                            {"$ifNull": ["$next", START]},
                            next_value,
                        ]
                    }
                }
            }
        ],
        upsert=True,
    )


def compute_counter_resume_value(
    racers_coll: Collection | None = None,
    *,
    db: Any | None = None,
    pending_membership_numbers: list[str] | None = None,
) -> int:
    """Return the next counter value after the highest IHRA-###### in use."""
    coll = racers_coll if racers_coll is not None else _racers_collection(db)
    max_seq = START - 1
    for doc in coll.find(
        {"membership_number": {"$regex": r"^IHRA-\d{6}$"}},
        projection={"membership_number": 1},
    ):
        parsed = parse_sequential_number(doc.get("membership_number"))
        if parsed is not None:
            max_seq = max(max_seq, parsed)

    for number in pending_membership_numbers or []:
        parsed = parse_sequential_number(number)
        if parsed is not None:
            max_seq = max(max_seq, parsed)

    return max(max_seq + 1, START)


def ensure_membership_number(racer: Any) -> str:
    """Assign a membership number if missing; never overwrite an existing one."""
    existing = getattr(racer, "membership_number", None)
    if existing and str(existing).strip():
        return str(existing).strip()

    number = next_number()
    racer.membership_number = number
    racer.save()
    return number


def plan_migration_updates(
    racers: list[dict[str, Any]],
    *,
    used_numbers: set[str] | None = None,
) -> list[tuple[Any, str, str]]:
    """
    Plan legacy-to-sequential conversions in created_at order.

    Returns list of (racer_id, old_number, new_number) for racers that need conversion.
    """
    if used_numbers is None:
        used_numbers = set()
        for racer in racers:
            number = racer.get("membership_number")
            if number and is_sequential_ihra_number(str(number)):
                used_numbers.add(str(number).strip())

    updates: list[tuple[Any, str, str]] = []
    next_candidate = START

    for racer in racers:
        membership_number = racer.get("membership_number")
        if not membership_number or not str(membership_number).strip():
            continue
        membership_number = str(membership_number).strip()
        if not is_legacy_objectid_membership(membership_number):
            continue

        while format_membership_number(next_candidate) in used_numbers:
            next_candidate += 1

        new_number = format_membership_number(next_candidate)
        updates.append((racer["_id"], membership_number, new_number))
        used_numbers.add(new_number)
        next_candidate += 1

    return updates
