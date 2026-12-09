import csv
import re
import warnings
from datetime import datetime
from typing import Any

import beangulp
from beancount.core import amount, data
from beancount.core.number import D

from beancount_importers.stable_id import normalize_amount, occurrence_counter


class ZkbCSVImporter(beangulp.Importer):
    """An importer for ZKB CSV files."""

    def __init__(
        self,
        filepattern: str,
        account: str,
        narration_map: dict[str, tuple[str, str]] | None = None,
    ):
        self._filepattern = filepattern
        self._account = account
        self.narration_map: dict[str, tuple[str, str]] = narration_map or {}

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
        """Extract transactions from a ZKB CSV file."""
        # Handle both string filepaths and _FileMemo objects from beancount-import
        path = (
            getattr(filepath, "filepath", None)
            or getattr(filepath, "name", None)
            or getattr(filepath, "filename", None)
            or str(filepath)
        )

        entries = []

        # Handle None existing_entries
        if existing_entries is None:
            existing_entries = []

        with open(path, encoding="utf-8-sig") as csvfile:
            # Read the actual header to get column names
            reader = csv.DictReader(csvfile, delimiter=";")
            rows = list(reader)

        # Stable import identity (issue #17): fallback occurrence index for
        # amount-carrying rows whose ZKB reference is empty, so they cannot
        # all collide on a bare "zkb:".
        fallback_occurrence = occurrence_counter()

        for index, row in enumerate(rows):
            try:
                # Get field values - handle quoted and unquoted column names
                date_str = row.get("Date", "").strip()
                booking_text = row.get("Booking text", "").strip()
                zkb_ref = row.get("ZKB reference", "").strip()
                debit_chf = row.get("Debit CHF", "").strip()
                credit_chf = row.get("Credit CHF", "").strip()

                # Check narration map
                payee = ""
                narration = booking_text
                for pattern, (p, n) in self.narration_map.items():
                    if re.search(pattern, booking_text):
                        payee = p
                        narration = n
                        break

                # Skip if no date (empty date indicates continuation/detail rows)
                if not date_str:
                    continue

                # Parse transaction
                meta = data.new_metadata(path, index)
                meta_posting = meta.copy()

                # Add ZKB reference to metadata if available
                if zkb_ref:
                    meta_posting["zkb_reference"] = zkb_ref

                # Provenance freezes the pre-map booking text (issue #17).
                meta["raw_desc"] = booking_text

                # Parse date with format DD.MM.YYYY
                book_date = datetime.strptime(date_str, "%d.%m.%Y").date()

                # Determine currency (default to CHF)
                currency = "CHF"

                # Determine cash flow from Debit or Credit
                # Try to convert to Decimal - if it fails, skip this column
                debit_amount = None
                credit_amount = None

                if debit_chf:
                    try:
                        debit_amount = D(debit_chf)
                    except (ValueError, TypeError):
                        # If it's not a number, it might be a reference or other data
                        pass

                if credit_chf:
                    try:
                        credit_amount = D(credit_chf)
                    except (ValueError, TypeError):
                        # If it's not a number, it might be a reference or other data
                        pass

                if debit_amount is not None and debit_amount != 0:
                    signed_amount = -debit_amount
                elif credit_amount is not None and credit_amount != 0:
                    signed_amount = credit_amount
                else:
                    # Skip rows with no valid amount
                    continue
                cash_flow = amount.Amount(signed_amount, currency)

                # Stable import identity (issue #17): the bank's own row
                # reference; when the export leaves it empty, a content
                # fallback over (date, signed amount, occurrence) instead.
                if zkb_ref:
                    meta["stable_id"] = f"zkb:{zkb_ref}"
                else:
                    iso_date = book_date.isoformat()
                    norm_amount = normalize_amount(signed_amount)
                    occ = fallback_occurrence((iso_date, norm_amount))
                    meta["stable_id"] = f"zkb:{iso_date}:{norm_amount}:{occ}"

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
                                self._account, cash_flow, None, None, None, meta_posting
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

        return entries
