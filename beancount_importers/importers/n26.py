import csv
import io
import re
from datetime import date, datetime
from typing import Any

import beangulp
from beancount.core import amount, data
from beancount.core.number import D
from dateutil.parser import parse

from beancount_importers.stable_id import normalize_amount, occurrence_counter


class Importer(beangulp.Importer):
    """An importer for N26 CSV files."""

    CSV_HEADER = (
        '"Booking Date","Value Date","Partner Name","Partner Iban",Type,'
        '"Payment Reference","Account Name","Amount (EUR)","Original Amount",'
        '"Original Currency","Exchange Rate"\n'
    )

    def __init__(self, filepattern: str, account: data.Account):
        self._filepattern = filepattern
        self._account = account

    def identify(self, filepath: str | Any) -> bool:
        # Handle both string filepaths and _FileMemo objects from beancount-import
        path = (
            getattr(filepath, "filepath", None)
            or getattr(filepath, "name", None)
            or getattr(filepath, "filename", None)
            or str(filepath)
        )
        return re.search(self._filepattern, path) is not None

    def name(self) -> str:
        return str(super().name + self.account())

    def account(self, _: str | None = None) -> data.Account:
        return self._account

    def extract(
        self, filepath: str | Any, existing_entries: data.Entries | None = None
    ) -> data.Entries:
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

        with open(path, encoding="utf8") as csvfile:
            reader = csv.DictReader(csvfile)
            rows = list(reader)
            fieldnames = reader.fieldnames

        # Validate the header against the pinned one: DictReader silently
        # survives a column reorder, so fail loudly instead.
        expected_fields = next(csv.reader(io.StringIO(self.CSV_HEADER)))
        if rows and fieldnames is not None and list(fieldnames) != expected_fields:
            raise ValueError(
                f"Unexpected N26 CSV header in {path}: "
                f"got {list(fieldnames)}, expected {expected_fields}"
            )

        occurrence = occurrence_counter()

        for index, row in enumerate(rows):
            try:
                # Parse transaction
                meta = data.new_metadata(path, index)
                parsed_date = parse(row["Booking Date"].strip())
                if isinstance(parsed_date, datetime):
                    book_date = parsed_date.date()
                elif isinstance(parsed_date, date):
                    book_date = parsed_date
                else:
                    book_date = date.today()
                payee = row["Partner Name"].strip()
                description = (
                    row["Payment Reference"].strip() if row["Payment Reference"] else ""
                )
                units = amount.Amount(D(row["Amount (EUR)"]), "EUR")
                cost = None

                # Stable import identity (issue #17): account token from the
                # export itself, date, signed normalized amount, and the
                # 0-based occurrence index among same-key rows from file top.
                token = row["Account Name"].strip()
                iso_date = book_date.isoformat()
                norm_amount = normalize_amount(row["Amount (EUR)"])
                occ = occurrence((iso_date, norm_amount, "EUR"))
                meta["stable_id"] = f"n26:{token}:{iso_date}:{norm_amount}EUR:{occ}"
                # Provenance: the raw description and the raw partner name
                # (the payee drift source), both stripped like the booked
                # payee/narration so whitespace drift cannot split them.
                meta["raw_desc"] = (row["Payment Reference"] or "").strip()
                meta["raw_payee"] = payee

                entries.append(
                    data.Transaction(
                        meta,
                        book_date,
                        "*",
                        payee,
                        description,
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        [data.Posting(self._account, units, cost, None, None, None)],
                    )
                )

            except (ValueError, KeyError) as e:
                # More specific error handling
                raise ValueError(f"Error parsing line {index + 1}: {row}\n") from e
            except Exception as e:
                # Catch other unexpected errors
                raise RuntimeError(
                    f"Unexpected error parsing line {index + 1}: {row}"
                ) from e

        return entries
