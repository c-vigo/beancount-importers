"""Tests for the shared stable-ID helpers (issue #17).

The helpers are expected in ``beancount_importers.stable_id``. They are
imported inside each test, not at module level, so that a missing module
fails the tests themselves instead of breaking collection of the suite.

Proposed public API:

- ``normalize_amount(value: str | Decimal) -> str`` — signed, exactly two
  decimals, no thousands separators.
- ``normalize_timestamp(value: str) -> str`` — ``YYYY-MM-DD HH:MM:SS`` with a
  zero-padded hour.
- ``occurrence_counter() -> Callable[[Hashable], int]`` — per-key running
  0-based occurrence index.
- ``compose_ids(ids: Iterable[str]) -> str`` — ``+``-joined sorted ids.
- ``hash_ids(ids: Iterable[str]) -> str`` — first 12 hex chars of the SHA-1
  of ``compose_ids(ids)``.
"""

import hashlib
from decimal import Decimal

import pytest


class TestNormalizeAmount:
    """Amounts are rendered as signed two-decimal strings."""

    def test_pads_short_decimals(self) -> None:
        """A bare one-decimal export value gains its second decimal."""
        from beancount_importers.stable_id import normalize_amount

        assert normalize_amount("-19.5") == "-19.50"
        assert normalize_amount("19.5") == "19.50"

    def test_keeps_two_decimal_values(self) -> None:
        """An already-normalized value passes through unchanged."""
        from beancount_importers.stable_id import normalize_amount

        assert normalize_amount("-19.50") == "-19.50"

    def test_pads_integers(self) -> None:
        """Whole numbers gain the two decimals."""
        from beancount_importers.stable_id import normalize_amount

        assert normalize_amount("4000") == "4000.00"
        assert normalize_amount("0") == "0.00"

    def test_trims_excess_trailing_zeros(self) -> None:
        """FinPension writes six decimals for plain cash amounts."""
        from beancount_importers.stable_id import normalize_amount

        assert normalize_amount("10.000000") == "10.00"
        assert normalize_amount("-460.000000") == "-460.00"

    def test_accepts_decimal_input(self) -> None:
        """Importers already hold Decimal values for most amounts."""
        from beancount_importers.stable_id import normalize_amount

        assert normalize_amount(Decimal("-19.5")) == "-19.50"

    def test_negative_zero_folds_to_positive_zero(self) -> None:
        """The sign of a zero must not split identities."""
        from beancount_importers.stable_id import normalize_amount

        assert normalize_amount("-0") == "0.00"
        assert normalize_amount("-0.00") == "0.00"
        assert normalize_amount(Decimal("-0.001")) == "0.00"

    def test_non_finite_values_raise(self) -> None:
        """NaN and Infinity parse as Decimal but are not amounts."""
        from beancount_importers.stable_id import normalize_amount

        for value in ("nan", "NaN", "Infinity", "-Infinity", "inf"):
            with pytest.raises(ValueError):
                normalize_amount(value)

    def test_unparsable_values_raise_value_error(self) -> None:
        """Garbage must be loud: no identity is built from it."""
        from beancount_importers.stable_id import normalize_amount

        for value in ("1,000.50", "1'000.50", "", "abc"):
            with pytest.raises(ValueError):
                normalize_amount(value)


class TestNormalizeTimestamp:
    """Timestamps are rendered as ``YYYY-MM-DD HH:MM:SS``."""

    def test_zero_pads_the_hour(self) -> None:
        """Older Revolut exports write single-digit hours."""
        from beancount_importers.stable_id import normalize_timestamp

        assert normalize_timestamp("2024-05-03 7:39:36") == "2024-05-03 07:39:36"

    def test_keeps_padded_timestamps(self) -> None:
        """A normalized timestamp passes through unchanged."""
        from beancount_importers.stable_id import normalize_timestamp

        assert normalize_timestamp("2024-05-03 07:39:36") == "2024-05-03 07:39:36"

    def test_unknown_formats_raise_value_error(self) -> None:
        """An unrecognized format generation must be loud, never pass through."""
        from beancount_importers.stable_id import normalize_timestamp

        for value in (
            "2024-05-03",
            "2024-05-03T07:39:36",
            "2024-05-03 07:39:36 +0200",
            "03/05/2024 07:39:36",
            "2024-05-03 07:39",
            "",
        ):
            with pytest.raises(ValueError):
                normalize_timestamp(value)


class TestOccurrenceCounter:
    """The counter hands out 0-based per-key occurrence indexes."""

    def test_counts_per_key_from_zero(self) -> None:
        """Repeats of the same key count up; other keys start at zero."""
        from beancount_importers.stable_id import occurrence_counter

        counter = occurrence_counter()
        key = ("2024-01-15", "-10.00", "EUR")
        other = ("2024-01-16", "-10.00", "EUR")

        assert counter(key) == 0
        assert counter(key) == 1
        assert counter(other) == 0
        assert counter(key) == 2

    def test_counters_are_independent(self) -> None:
        """A fresh counter — a fresh extract() run — starts from scratch."""
        from beancount_importers.stable_id import occurrence_counter

        first = occurrence_counter()
        second = occurrence_counter()

        assert first("key") == 0
        assert second("key") == 0


class TestComposeIds:
    """Merged entries compose their member row ids deterministically."""

    def test_joins_sorted_with_plus(self) -> None:
        """Ids are sorted before joining so input order cannot leak in."""
        from beancount_importers.stable_id import compose_ids

        composed = compose_ids(["10000000008", "10000000007"])
        assert composed == "10000000007+10000000008"

    def test_single_id_stays_bare(self) -> None:
        """A one-member composition is the id itself."""
        from beancount_importers.stable_id import compose_ids

        assert compose_ids(["42"]) == "42"

    def test_empty_iterable_raises(self) -> None:
        """A composition over nothing would be a colliding constant."""
        from beancount_importers.stable_id import compose_ids

        with pytest.raises(ValueError):
            compose_ids([])

    def test_empty_or_whitespace_member_raises(self) -> None:
        """A missing member id must not silently weaken the identity."""
        from beancount_importers.stable_id import compose_ids

        with pytest.raises(ValueError):
            compose_ids(["9001", ""])
        with pytest.raises(ValueError):
            compose_ids(["9001", "   "])


class TestHashIds:
    """Mintos summaries hash their member ids into a short digest."""

    def test_sha1_of_composed_ids_first_12_hex(self) -> None:
        """The digest is SHA-1 of the '+'-joined sorted ids, 12 hex chars."""
        from beancount_importers.stable_id import hash_ids

        expected = hashlib.sha1(b"9002+9003").hexdigest()[:12]
        assert hash_ids(["9003", "9002"]) == expected
        assert len(hash_ids(["9003", "9002"])) == 12

    def test_order_insensitive(self) -> None:
        """Member order in the file must not change the digest."""
        from beancount_importers.stable_id import hash_ids

        assert hash_ids(["b", "a"]) == hash_ids(["a", "b"])

    def test_empty_input_raises(self) -> None:
        """hash_ids inherits compose_ids' refusal of missing members."""
        from beancount_importers.stable_id import hash_ids

        with pytest.raises(ValueError):
            hash_ids([])
        with pytest.raises(ValueError):
            hash_ids(["9001", ""])
