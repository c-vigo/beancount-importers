import csv
import logging
import re
from datetime import date, datetime
from typing import Any

import beangulp
from beancount.core import amount, data
from beancount.core.number import D
from dateutil.parser import parse

from beancount_importers.stable_id import (
    normalize_amount,
    normalize_timestamp,
    occurrence_counter,
)


class Importer(beangulp.Importer):
    """An importer for Revolut CSV files."""

    CSV_FIELDS = (
        "Type",
        "Product",
        "Started Date",
        "Completed Date",
        "Description",
        "Amount",
        "Fee",
        "Currency",
        "State",
        "Balance",
    )

    def __init__(
        self,
        filepattern: str,
        account: str,
        fee_account: str,
        currency: str,
        stable_token: str | None = None,
    ):
        self._filepattern = filepattern
        self._account = account
        self._fee_account = fee_account
        self._currency = currency
        # Account token for stable ids; falls back to the currency, which is
        # unique per Revolut pocket in this setup (never the consumer's
        # beancount account name).
        self._stable_token = stable_token or currency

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
        """Extract transactions from a Revolut CSV file."""
        # Handle both string filepaths and _FileMemo objects from beancount-import
        path = (
            getattr(filepath, "filepath", None)
            or getattr(filepath, "name", None)
            or getattr(filepath, "filename", None)
            or str(filepath)
        )

        entries: data.Entries = []

        # Handle None existing_entries
        if existing_entries is None:
            existing_entries = []

        with open(path, encoding="utf-8") as csvfile:
            reader = csv.DictReader(
                csvfile,
                list(self.CSV_FIELDS),
                delimiter=",",
                skipinitialspace=True,
            )
            all_rows = list(reader)

        if not all_rows:
            return entries

        # Validate the header row: the parser is positional, so a column
        # reorder, removal, or a file starting straight with data would
        # misparse silently. Fail loudly instead.
        header_values = [all_rows[0][field] for field in self.CSV_FIELDS]
        if header_values != list(self.CSV_FIELDS):
            raise ValueError(
                f"Unexpected Revolut CSV header in {path}: "
                f"got {header_values}, expected {list(self.CSV_FIELDS)}"
            )
        rows = all_rows[1:]

        # Stable import identity (issue #17): 0-based occurrence index among
        # rows sharing (normalized Started ts, normalized amount, currency),
        # counted in file order, so same-second same-amount rows stay unique.
        occurrence = occurrence_counter()

        for index, row in enumerate(rows):
            try:
                meta = data.new_metadata(path, index)
                parsed_date = parse(row["Started Date"].strip())
                if isinstance(parsed_date, datetime):
                    book_date = parsed_date.date()
                elif isinstance(parsed_date, date):
                    book_date = parsed_date
                else:
                    book_date = date.today()
                description = row["Type"].strip() + " " + row["Description"].strip()
                cash_flow = amount.Amount(
                    D(row["Amount"]) - D(row["Fee"]), row["Currency"]
                )
            except Exception as e:
                logging.warning(f"Error processing row {index + 1}: {e}")
                continue

            # Skip zero amounts
            if cash_flow.number == D("0"):
                continue

            # Skip non-completed transactions. The comparison is
            # case-insensitive: a format generation recasing the State
            # column must not silently extract zero rows.
            if row["State"].strip().upper() != "COMPLETED":
                continue

            # Stable import identity (issue #17): a pure content key — row
            # position is unstable across downloads. Uses the raw Amount
            # column (not net of fee), normalized across the observed export
            # format generations. Normalization failures propagate loudly:
            # an unknown format must never silently drop rows.
            norm_ts = normalize_timestamp(row["Started Date"])
            norm_amount = normalize_amount(row["Amount"])
            currency = row["Currency"].strip()
            occ = occurrence((norm_ts, norm_amount, currency))
            meta["stable_id"] = (
                f"rev:{self._stable_token}:{norm_ts}:{norm_amount}{currency}:{occ}"
            )
            meta["raw_desc"] = row["Description"]

            # Process entry
            entry = data.Transaction(
                meta,
                book_date,
                "*",
                "",
                description,
                data.EMPTY_SET,
                data.EMPTY_SET,
                [data.Posting(self._account, cash_flow, None, None, None, None)],
            )
            entries.append(entry)

        return entries
