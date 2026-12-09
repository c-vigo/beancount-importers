"""Shared helpers for deterministic stable import IDs (issue #17).

Every importer stamps a ``stable_id`` metadata key on each extracted entry.
These helpers normalize the value components so re-exports of the same rows
always produce the same identity, regardless of description wording or
export-format drift.
"""

import hashlib
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable
from decimal import Decimal

__all__ = [
    "compose_ids",
    "hash_ids",
    "normalize_amount",
    "normalize_timestamp",
    "occurrence_counter",
]


def normalize_amount(value: str | Decimal) -> str:
    """Render an amount as a signed string with exactly two decimals.

    No thousands separators; excess trailing decimals are rounded away
    (exports in scope never carry sub-cent cash values).
    """
    quantized = Decimal(str(value)).quantize(Decimal("0.01"))
    return f"{quantized:f}"


def normalize_timestamp(value: str) -> str:
    """Render a ``YYYY-MM-DD H:MM:SS`` timestamp with a zero-padded hour."""
    date_part, _, time_part = value.strip().partition(" ")
    hour, minute, second = time_part.split(":")
    return f"{date_part} {int(hour):02d}:{minute}:{second}"


def occurrence_counter() -> Callable[[Hashable], int]:
    """Return a fresh per-key 0-based running occurrence counter.

    Each call to the returned function hands out the next occurrence index
    for its key: the first sighting of a key yields 0, the second 1, etc.
    Create one counter per ``extract()`` run.
    """
    seen: defaultdict[Hashable, int] = defaultdict(int)

    def count(key: Hashable) -> int:
        index = seen[key]
        seen[key] = index + 1
        return index

    return count


def compose_ids(ids: Iterable[str]) -> str:
    """Join member ids with ``+`` after sorting, so input order cannot leak."""
    return "+".join(sorted(ids))


def hash_ids(ids: Iterable[str]) -> str:
    """First 12 hex chars of the SHA-1 of :func:`compose_ids`."""
    return hashlib.sha1(compose_ids(ids).encode("utf-8")).hexdigest()[:12]
