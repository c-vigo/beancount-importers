"""Importer for imaginBank (Spanish CaixaBank brand) CSV statements.

The export is a semicolon-separated CSV with two stacked header blocks:

.. code-block:: text

    IBAN;Available balance;Period
    ES9121000418450200051332;2.643,27;01/01/2025 - 30/06/2025
    Concept;Date;Amount;Available balance
    FARMACIA EJEMPLO;02/06/2025;-4,06EUR;2.643,27EUR

Dates are ``DD/MM/YYYY``; amounts use Spanish formatting (``.`` thousands,
``,`` decimals) with the currency code suffixed. Rows are newest-first: new
rows are prepended at the top, so the bottom (oldest) end of the file is the
stable one. The account line's available balance equals the newest row's
running balance and drives a ``balance`` assertion dated the day after the
period end.
"""

import csv
import re
import warnings
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import beangulp
from beancount.core import amount, data

from beancount_importers.stable_id import normalize_amount, occurrence_counter

_ACCOUNT_HEADER = ["IBAN", "Available balance", "Period"]
_TRANSACTIONS_HEADER = ["Concept", "Date", "Amount", "Available balance"]

_AMOUNT_RE = re.compile(r"^(-?[\d.]*\d,\d{2})([A-Z]{3})$")


def _parse_spanish_number(value: str) -> Decimal:
    """Parse a Spanish-formatted number (``.`` thousands, ``,`` decimals)."""
    try:
        return Decimal(value.replace(".", "").replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError(f"Unparsable Spanish-formatted number: {value!r}") from exc


def _parse_suffixed_amount(value: str) -> tuple[Decimal, str]:
    """Split ``-1.234,56EUR`` into a signed Decimal and its currency code."""
    match = _AMOUNT_RE.fullmatch(value.strip())
    if match is None:
        raise ValueError(f"Unparsable suffixed amount: {value!r}")
    return _parse_spanish_number(match.group(1)), match.group(2)


class Importer(beangulp.Importer):
    """An importer for imaginBank CSV statement files."""

    def __init__(
        self,
        filepattern: str,
        account: str,
        narration_map: dict[str, tuple[str, str]] | None = None,
        stable_token: str | None = None,
    ):
        self._filepattern = filepattern
        self._account = account
        self.narration_map: dict[str, tuple[str, str]] = narration_map or {}
        self._stable_token = stable_token

    def identify(self, filepath: str | Any) -> bool:
        """Identify if the file matches the pattern."""
        # Handle both string filepaths and _FileMemo objects from beancount-import
        path = (
            getattr(filepath, "filepath", None)
            or getattr(filepath, "name", None)
            or getattr(filepath, "filename", None)
            or str(filepath)
        )
        return re.search(self._filepattern, path) is not None

    def name(self) -> str:
        """Return the name of the importer."""
        return str(super().name + self.account())

    def account(self, _: str | None = None) -> str:
        """Return the account for this importer."""
        return self._account

    def extract(
        self, filepath: str | Any, existing_entries: data.Entries | None = None
    ) -> data.Entries:
        """Extract transactions and a balance from an imaginBank CSV file."""
        # Handle both string filepaths and _FileMemo objects from beancount-import
        path = (
            getattr(filepath, "filepath", None)
            or getattr(filepath, "name", None)
            or getattr(filepath, "filename", None)
            or str(filepath)
        )

        entries: list[data.Directive] = []

        # Handle None existing_entries
        if existing_entries is None:
            existing_entries = []

        with open(path, encoding="utf-8-sig") as csvfile:
            rows = [row for row in csv.reader(csvfile, delimiter=";") if row]

        if not rows:
            return entries

        # Validate both pinned header lines: a drifted or reordered export
        # must fail loudly instead of booking the wrong column.
        if rows[0] != _ACCOUNT_HEADER:
            raise ValueError(
                f"Unexpected imaginBank account header in {path}: "
                f"got {rows[0]}, expected {_ACCOUNT_HEADER}"
            )
        if len(rows) < 3 or rows[2] != _TRANSACTIONS_HEADER:
            got = rows[2] if len(rows) > 2 else None
            raise ValueError(
                f"Unexpected imaginBank transactions header in {path}: "
                f"got {got}, expected {_TRANSACTIONS_HEADER}"
            )
        if len(rows[1]) != len(_ACCOUNT_HEADER):
            raise ValueError(f"Unexpected imaginBank account line in {path}: {rows[1]}")

        iban, available_str, period = (field.strip() for field in rows[1])

        # Stable import identity (issue #17): the export carries no bank
        # reference column, so identities need an account token from the
        # export itself (or the constructor) — never a beancount account name.
        token = self._stable_token or iban[-4:]
        if not token:
            raise ValueError(
                f"No usable stable-id token for {path}: the account line "
                f"carries no IBAN and no stable_token was configured"
            )

        period_end = datetime.strptime(period.split("-")[-1].strip(), "%d/%m/%Y").date()
        available_balance = _parse_spanish_number(available_str)

        # Rows are newest-first; iterate from the bottom (oldest, stable) end
        # so both the emitted order and the occurrence index are chronological
        # and unaffected by newer rows prepended in a later re-export.
        occurrence = occurrence_counter()
        currency = "EUR"

        for index, row in enumerate(reversed(rows[3:])):
            try:
                concept = row[0].strip()
                date_str = row[1].strip()
                amount_str = row[2].strip()

                # Check narration map
                payee = ""
                narration = concept
                for pattern, (p, n) in self.narration_map.items():
                    if re.search(pattern, concept):
                        payee = p
                        narration = n
                        break

                meta = data.new_metadata(path, index)

                # Provenance freezes the pre-map concept (issue #17); the
                # export has no payee column, so there is no raw_payee.
                meta["raw_desc"] = concept

                book_date = datetime.strptime(date_str, "%d/%m/%Y").date()
                signed_amount, currency = _parse_suffixed_amount(amount_str)
                cash_flow = amount.Amount(signed_amount, currency)

                # Stable import identity (issue #17): positional content
                # recipe over (token, date, signed amount, currency) plus the
                # occurrence index counted from the file's stable end.
                iso_date = book_date.isoformat()
                norm_amount = normalize_amount(signed_amount)
                occ = occurrence((iso_date, norm_amount, currency))
                meta["stable_id"] = (
                    f"imagin:{token}:{iso_date}:{norm_amount}{currency}:{occ}"
                )

                entries.append(
                    data.Transaction(
                        meta,
                        book_date,
                        "*",
                        payee,
                        narration,
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        [
                            data.Posting(
                                self._account, cash_flow, None, None, None, None
                            ),
                        ],
                    )
                )

            except Exception as e:
                # Log warning and continue
                warnings.warn(
                    f"Error parsing line {row}\n{e} from file {path}", stacklevel=2
                )
                continue

        # The header's available balance is the balance at EXPORT time, not
        # at period end, so a retroactive export must anchor on the newest
        # data row's running balance instead, asserted the day after that
        # row (beancount balances apply at the beginning of their date).
        # Files without data rows keep the header fallback at period end.
        balance_date = period_end + timedelta(days=1)
        balance_amount = amount.Amount(available_balance, currency)
        if rows[3:]:
            try:
                newest = rows[3]
                newest_date = datetime.strptime(newest[1].strip(), "%d/%m/%Y").date()
                newest_balance, newest_ccy = _parse_suffixed_amount(newest[3].strip())
                balance_date = newest_date + timedelta(days=1)
                balance_amount = amount.Amount(newest_balance, newest_ccy)
            except Exception as e:
                warnings.warn(
                    f"Cannot anchor the balance on the newest row of {path} "
                    f"({e}); falling back to the header balance",
                    stacklevel=2,
                )
        entries.append(
            data.Balance(
                data.new_metadata(path, 0),
                balance_date,
                self._account,
                balance_amount,
                None,
                None,
            )
        )

        return entries
