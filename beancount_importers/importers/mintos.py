import csv
import datetime
import os
import re
import warnings
from datetime import date as date_type
from decimal import Decimal
from enum import Enum
from typing import Any

import beangulp
from beancount.core import amount, data
from beancount.core.number import D
from dateutil.parser import parse

from beancount_importers.stable_id import (
    hash_ids,
    normalize_amount,
    occurrence_counter,
)


class TransactionType(Enum):
    Deposit = "A deposit into the account"
    Removal = "A withdrawal of capital"
    Buy = "An investment"
    Sell = "Payback of principal"
    Dividend = "Return on the principal"
    Interest = "Payment of interests (secondary market discounts, campaign bonus...)"
    Fees = "Various fees (e.g. secondary market transactions)"
    Repurchase = "Special: rincipal received from repurchase of small loan parts"

    @staticmethod
    def from_description(desc: str, value: Decimal) -> "TransactionType":
        if " - discount/premium for secondary market transaction" in desc:
            if value > 0:
                return TransactionType.Interest
            else:
                raise ValueError(f"Negative discount?: {desc}")
        elif "repurchase of small loan parts" in desc:
            return TransactionType.Repurchase
        elif " - secondary market fee" in desc:
            return TransactionType.Fees
        elif " - secondary market transaction" in desc:
            if value > 0:
                return TransactionType.Sell
            else:
                return TransactionType.Buy
        elif "deposits" in desc:
            return TransactionType.Deposit
        elif "withdrawal" in desc:
            return TransactionType.Removal
        elif " - investment in loan" in desc:
            return TransactionType.Buy
        elif (
            "interest received" in desc
            or "late fees received" in desc
            or "delayed interest income" in desc
        ):
            return TransactionType.Dividend
        elif "principal received" in desc:
            return TransactionType.Sell
        elif "refer a friend bonus" in desc or "cashback bonus" in desc:
            if value > 0:
                return TransactionType.Interest
            else:
                raise ValueError(f"Negative bonus?: {desc}")
        elif "deposit reversed" in desc:
            return TransactionType.Fees

        # Unknown
        raise ValueError(f"Invalid transaction details: {desc}")


class Transaction:
    """Represents a Mintos transaction."""

    type: TransactionType
    value: Decimal
    date: datetime.date
    transaction_id: str
    details: str

    def __init__(self, info: dict[str, str]) -> None:
        self.value = D(info["Turnover"])
        # The id column is spelled "Transaction ID" (2020 exports) or
        # "TransactionID" (2021+ exports) — accept both generations.
        self.transaction_id = (
            info.get("Transaction ID") or info.get("TransactionID") or ""
        ).strip()
        self.details = info["Details"].strip()
        self.type = TransactionType.from_description(
            info["Details"].strip().lower(), self.value
        )
        if self.type != TransactionType.Repurchase:
            parsed_date = parse(info["Date"].strip())
            if isinstance(parsed_date, datetime.datetime):
                self.date = parsed_date.date()
            elif isinstance(parsed_date, date_type):
                self.date = parsed_date
            else:
                self.date = date_type.today()


class Importer(beangulp.Importer):
    """An importer for Mintos CSV files."""

    def __init__(
        self,
        filepattern: str,
        cash_account: str,
        loan_account: str,
        fees_account: str,
        pnl_account: str,
        external_account: str | None = None,
        loan_currency: str = "MNTS",
    ):
        self._filepattern = filepattern
        self._cash_account = cash_account
        self._pnl_account = pnl_account
        self._loan_account = loan_account
        self._fees_account = fees_account
        self._external_account = external_account
        self._loan_currency = loan_currency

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
        return self._cash_account

    def build_postings(
        self,
        accumulated_fees: Decimal,
        accumulated_interest: Decimal,
        accumulated_cashflow: Decimal,
    ) -> list[data.Posting]:
        """Build postings for accumulated transactions."""
        postings: list[data.Posting] = []
        total = accumulated_cashflow + accumulated_fees + accumulated_interest

        # Price annotation: 1 MNTS = 1 EUR
        price = amount.Amount(D("1"), "EUR")

        if accumulated_interest != 0:
            postings.append(
                data.Posting(
                    self._pnl_account,
                    -amount.Amount(D(accumulated_interest), "EUR"),
                    None,
                    None,
                    None,
                    None,
                )
            )
        if accumulated_fees != 0:
            postings.append(
                data.Posting(
                    self._fees_account,
                    -amount.Amount(D(accumulated_fees), "EUR"),
                    None,
                    None,
                    None,
                    None,
                )
            )
        if accumulated_cashflow != 0:
            # Loans are tracked in MNTS (pegged currency, 1 MNTS = 1 EUR)
            # Negative cashflow (investments) = negative MNTS (loans increase)
            postings.append(
                data.Posting(
                    self._loan_account,
                    amount.Amount(D(accumulated_cashflow), "MNTS"),
                    None,
                    price,
                    None,
                    None,
                )
            )
        if total != 0:
            postings.append(
                data.Posting(
                    self._cash_account,
                    amount.Amount(D(total), "EUR"),
                    None,
                    None,
                    None,
                    None,
                )
            )

        return postings

    def extract(
        self, filepath: str | Any, existing_entries: data.Entries | None = None
    ) -> data.Entries:
        """Extract transactions from a Mintos CSV file."""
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

        # Summary of entries only
        accumulated_fees = D("0")
        accumulated_interest = D("0")
        accumulated_cashflow = D("0")
        member_ids: list[str] = []
        last_date: datetime.date | None = None
        last_index: int | None = None

        # Stable import identity (issue #17): real 2020 exports carry rows
        # with an empty Transaction ID. Those rows get a per-row fallback
        # token built from their own content — hash_ids would (rightly)
        # reject an empty member, and a bare "mintos:" id would collide.
        fallback_occurrence = occurrence_counter()

        def row_id(transaction: Transaction) -> str:
            if transaction.transaction_id:
                return transaction.transaction_id
            row_date = getattr(transaction, "date", None)
            date_token = row_date.isoformat() if row_date is not None else ""
            amount_token = normalize_amount(transaction.value)
            occ = fallback_occurrence((date_token, amount_token))
            return f"{date_token}:{amount_token}:{occ}"

        with open(path, encoding="utf-8") as csvfile:
            reader = csv.DictReader(
                csvfile,
                delimiter=",",
                skipinitialspace=False,
            )

            for last_index, row in enumerate(reader):
                # Parse transaction
                try:
                    transaction = Transaction(row)
                except Exception as e:
                    # Log warning and continue
                    warnings.warn(f"Error parsing line {row}\n{e}", stacklevel=2)
                    continue

                # Repurchase: principal received from repurchase of small
                # loan parts reduces the loans position, like a Sell. These
                # rows may carry no Date, so last_date is left untouched.
                if transaction.type == TransactionType.Repurchase:
                    accumulated_cashflow = accumulated_cashflow + transaction.value
                    member_ids.append(row_id(transaction))
                    continue

                # Accumulate?
                if transaction.type in [
                    TransactionType.Interest,
                    TransactionType.Dividend,
                ]:
                    accumulated_interest = accumulated_interest + transaction.value
                    member_ids.append(row_id(transaction))
                    last_date = transaction.date
                    continue
                if transaction.type == TransactionType.Fees:
                    accumulated_fees = accumulated_fees + transaction.value
                    member_ids.append(row_id(transaction))
                    last_date = transaction.date
                    continue
                if transaction.type in [TransactionType.Buy, TransactionType.Sell]:
                    accumulated_cashflow = accumulated_cashflow + transaction.value
                    member_ids.append(row_id(transaction))
                    last_date = transaction.date
                    continue

                # It's a deposit or removal, create entry with accumulated
                # transactions and reset
                postings = self.build_postings(
                    accumulated_fees, accumulated_interest, accumulated_cashflow
                )
                accumulated_cashflow = accumulated_fees = accumulated_interest = D("0")
                summary_member_ids = member_ids
                member_ids = []
                if postings:
                    # Create metadata with date, document, and source_desc
                    meta = data.new_metadata(path, last_index)
                    meta["date"] = transaction.date
                    meta["document"] = os.path.basename(path)
                    meta["source_desc"] = "Summary"
                    # Stable import identity (issue #17): digest of the
                    # accumulated member Transaction IDs.
                    meta["stable_id"] = f"mintos:{hash_ids(summary_member_ids)}"
                    meta["raw_desc"] = "Summary"

                    entries.append(
                        data.Transaction(
                            meta,
                            transaction.date,
                            "*",
                            "Mintos",
                            "Summary",
                            data.EMPTY_SET,
                            data.EMPTY_SET,
                            postings,
                        )
                    )

                # Now add entry for the deposit/removal
                postings = [
                    data.Posting(
                        self._cash_account,
                        amount.Amount(transaction.value, "EUR"),
                        None,
                        None,
                        None,
                        None,
                    )
                ]
                if self._external_account is not None:
                    postings.append(
                        data.Posting(
                            self._external_account,
                            -amount.Amount(transaction.value, "EUR"),
                            None,
                            None,
                            None,
                            None,
                        )
                    )

                # Stable import identity (issue #17): the row's own id, or
                # its content fallback when the export left the id empty.
                dw_meta = data.new_metadata(path, last_index)
                dw_meta["stable_id"] = f"mintos:{row_id(transaction)}"
                dw_meta["raw_desc"] = transaction.details
                entries.append(
                    data.Transaction(
                        dw_meta,
                        transaction.date,
                        "*",
                        "Mintos",
                        (
                            "Deposit"
                            if transaction.type == TransactionType.Deposit
                            else "Withdrawal"
                        ),
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        postings,
                    )
                )

        # Last entry
        if last_date is not None:
            postings = self.build_postings(
                accumulated_fees, accumulated_interest, accumulated_cashflow
            )
            if postings:
                # Create metadata with date, document, and source_desc
                meta = data.new_metadata(
                    path,
                    last_index if last_index is not None else 0,
                )
                meta["date"] = last_date
                meta["document"] = os.path.basename(path)
                meta["source_desc"] = "Summary"
                # Stable import identity (issue #17): digest of the
                # accumulated member Transaction IDs.
                meta["stable_id"] = f"mintos:{hash_ids(member_ids)}"
                meta["raw_desc"] = "Summary"

                entries.append(
                    data.Transaction(
                        meta,
                        last_date,
                        "*",
                        "Mintos",
                        "Summary",
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        postings,
                    )
                )

        return entries
