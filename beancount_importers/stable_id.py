"""Shared helpers for deterministic stable import IDs (issue #17).

Every importer stamps a ``stable_id`` metadata key on each extracted entry.
These helpers normalize the value components so re-exports of the same rows
always produce the same identity, regardless of description wording or
export-format drift.

Known limits
------------
Mintos summary ids assume closed-period exports: a cumulative re-export
would keep accumulating rows into the trailing member group and change its
digest. :func:`compose_ids` is ambiguous for member ids that themselves
contain ``+`` (not the case for the numeric Flex/Mintos ids in scope).
Importer header validation does not trigger on zero-data-row files — a
pre-existing test pins that empty/garbage files return ``[]``.
"""

import hashlib
import re
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable
from decimal import Decimal, InvalidOperation

__all__ = [
    "compose_ids",
    "hash_ids",
    "normalize_amount",
    "normalize_timestamp",
    "occurrence_counter",
]

_TIMESTAMP_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")


def normalize_amount(value: str | Decimal) -> str:
    """Render an amount as a signed string with exactly two decimals.

    No thousands separators; excess trailing decimals are rounded away
    (exports in scope never carry sub-cent cash values). Negative zero folds
    to ``0.00``. An unparsable or non-finite value (NaN, Infinity) raises
    ``ValueError`` — identities must never be built from garbage.
    """
    try:
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"Unparsable amount for stable id: {value!r}") from exc
    if not parsed.is_finite():
        raise ValueError(f"Non-finite amount for stable id: {value!r}")
    quantized = parsed.quantize(Decimal("0.01"))
    if quantized == 0:
        # Fold -0.00 to 0.00 so the sign of a zero cannot split identities.
        quantized = abs(quantized)
    return f"{quantized:f}"


def normalize_timestamp(value: str) -> str:
    """Render a ``YYYY-MM-DD H:MM:SS`` timestamp with a zero-padded hour.

    Any input that does not normalize to exactly ``YYYY-MM-DD HH:MM:SS``
    raises ``ValueError`` — an unknown format generation must be loud, never
    pass through into an identity.
    """
    date_part, _, time_part = value.strip().partition(" ")
    try:
        hour, minute, second = time_part.split(":")
        normalized = f"{date_part} {int(hour):02d}:{minute}:{second}"
    except ValueError as exc:
        raise ValueError(f"Unparsable timestamp for stable id: {value!r}") from exc
    if _TIMESTAMP_RE.fullmatch(normalized) is None:
        raise ValueError(f"Unparsable timestamp for stable id: {value!r}")
    return normalized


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
    """Join member ids with ``+`` after sorting, so input order cannot leak.

    An empty iterable or an empty/whitespace-only member raises
    ``ValueError``: a merged identity built on missing members would be a
    constant, colliding across unrelated entries.
    """
    members = sorted(ids)
    if not members:
        raise ValueError("compose_ids: no member ids")
    for member in members:
        if not member.strip():
            raise ValueError(
                f"compose_ids: empty or whitespace-only member id in {members!r}"
            )
    return "+".join(members)


def hash_ids(ids: Iterable[str]) -> str:
    """First 12 hex chars of the SHA-1 of :func:`compose_ids`.

    Inherits :func:`compose_ids`' ``ValueError`` on empty input or empty
    members.
    """
    return hashlib.sha1(compose_ids(ids).encode("utf-8")).hexdigest()[:12]
