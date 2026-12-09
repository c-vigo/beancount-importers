import csv
import logging
import re
from datetime import date, datetime
from typing import Any

import beangulp
from beancount.core import amount, data
from beancount.core.number import D
from dateutil.parser import parse

from beancount_importers.stable_id import normalize_amount, normalize_timestamp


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

                # Skip zero amounts
                if cash_flow.number == D("0"):
                    continue

                # Skip non-completed transactions
                if row["State"].strip() != "COMPLETED":
                    continue

                # Stable import identity (issue #17): a pure content key —
                # row position is unstable across downloads. Uses the raw
                # Amount column (not net of fee), normalized across the
                # observed export format generations.
                meta["stable_id"] = (
                    f"rev:{self._stable_token}:"
                    f"{normalize_timestamp(row['Started Date'])}:"
                    f"{normalize_amount(row['Amount'])}{row['Currency'].strip()}"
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

                # Note: Balance entries are commented out in original code
                # If needed, they can be added here:
                # balance = data.Balance(
                #     meta,
                #     book_date + timedelta(days=1),
                #     self._account,
                #     amount.Amount(D(row["Balance"]), self._currency),
                #     None,
                #     None,
                # )
                # entries.append(balance)

            except Exception as e:
                logging.warning(f"Error processing row {index + 1}: {e}")
                continue

        return entries
