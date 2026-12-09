import csv
import datetime
import re
from datetime import date as date_type
from typing import Any

import beangulp
from beancount.core import amount, data, position
from beancount.core.number import D
from dateutil.parser import parse

from beancount_importers.stable_id import normalize_amount, occurrence_counter


class Importer(beangulp.Importer):
    """An importer for FinPension CSV files."""

    # Internal field name -> header text written by the export.
    EXPECTED_HEADER = {
        "date": "Date",
        "category": "Category",
        "asset": "Asset Name",
        "ISIN": "ISIN",
        "shares": "Number of Shares",
        "currency": "Asset Currency",
        "fxRate": "Currency Rate",
        "priceCHF": "Asset Price in CHF",
        "cashFlow": "Cash Flow",
        "balance": "Balance",
    }

    def __init__(
        self,
        filepattern: str,
        parent_account: str,
        income_account: str,
        fees_account: str,
        securities: dict[str, list[str]],
        portfolio: str | None = None,
        expected_first_row: tuple[str, str] | None = None,
        min_rows: int | None = None,
    ):
        self._filepattern = filepattern
        self._parent_account = parent_account
        self._income_account = income_account
        self._fees_account = fees_account
        self._securities = securities
        # Stable-id portfolio token (the export carries no portfolio column).
        self._portfolio = portfolio or ""
        # Sanity anchors for the cumulative, overwritten-in-place export:
        # (date, category) of the first data row, and a lower bound on the
        # data row count.
        self._expected_first_row = expected_first_row
        self._min_rows = min_rows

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

    def account(self, _: str | None = None) -> str:
        return self._parent_account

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

        # The export carries no portfolio column, so without a token every
        # portfolio's rows would mint identical ids (issue #17).
        if not self._portfolio:
            raise ValueError(
                "portfolio token required: construct the FinPension importer "
                "with a non-empty portfolio= argument"
            )

        entries = []

        with open(path, encoding="utf-8-sig") as csvfile:
            reader = csv.DictReader(
                csvfile,
                [
                    "date",
                    "category",
                    "asset",
                    "ISIN",
                    "shares",
                    "currency",
                    "fxRate",
                    "priceCHF",
                    "cashFlow",
                    "balance",
                ],
                delimiter=";",
                skipinitialspace=False,
                restkey="_extra",
            )
            all_rows = list(reader)

        # The parser is positional: a column removal or reorder would
        # misparse silently. Fail loudly instead: the header row must carry
        # exactly the expected column names and no data row may fall short
        # of the column count.
        if all_rows and all_rows[0].get("_extra") is not None:
            raise ValueError(
                f"Unexpected FinPension CSV column count in {path}: {all_rows[0]}"
            )
        if all_rows:
            header = [
                (all_rows[0][field] or "").strip() for field in self.EXPECTED_HEADER
            ]
            if header != list(self.EXPECTED_HEADER.values()):
                raise ValueError(
                    f"Unexpected FinPension CSV header in {path}: got {header}, "
                    f"expected {list(self.EXPECTED_HEADER.values())}"
                )
        for raw_row in all_rows:
            if raw_row["balance"] is None:
                raise ValueError(
                    f"Unexpected FinPension CSV column count in {path}: {raw_row}"
                )
        rows = all_rows[1:]

        # Sanity anchors against a shrunken or rewritten cumulative export.
        if self._expected_first_row is not None and rows:
            first_row = (rows[0]["date"].strip(), rows[0]["category"].strip())
            if first_row != self._expected_first_row:
                raise ValueError(
                    f"Unexpected first data row in {path}: got {first_row}, "
                    f"expected {self._expected_first_row}"
                )
        if self._min_rows is not None and len(rows) < self._min_rows:
            raise ValueError(
                f"FinPension export {path} holds {len(rows)} data rows, "
                f"expected at least {self._min_rows}"
            )

        # Stable import identity (issue #17): 0-based occurrence index among
        # rows sharing (date, cashflow), counted in booking order.
        occurrence = occurrence_counter()

        for index, row in enumerate(reversed(rows)):
            # Parse
            parsed_date = parse(row["date"].strip())
            if isinstance(parsed_date, datetime.datetime):
                book_date: date_type = parsed_date.date()
            elif isinstance(parsed_date, date_type):
                book_date = parsed_date
            else:
                book_date = date_type.today()
            meta = data.new_metadata(path, index)
            cashFlow = amount.Amount(D(row["cashFlow"]), "CHF")
            category = row["category"].strip()

            # Stable import identity (issue #17): same-day equal-cashflow
            # rows are disambiguated by a 0-based occurrence index.
            iso_date = book_date.isoformat()
            norm_amount = normalize_amount(row["cashFlow"])
            occ = occurrence((iso_date, norm_amount))
            meta["stable_id"] = (
                f"fp:{self._portfolio}:{iso_date}:"
                f"{norm_amount}{cashFlow.currency}:{occ}"
            )
            meta["raw_desc"] = category

            # Fees, Deposits & Dividends
            if category == "Flat-rate administrative fee":
                entries.append(
                    data.Transaction(
                        meta,
                        book_date,
                        "*",
                        "FinPension",
                        category,
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        [
                            data.Posting(
                                self._parent_account + ":Cash",
                                cashFlow,
                                None,
                                None,
                                None,
                                None,
                            ),
                            data.Posting(
                                self._fees_account,
                                -cashFlow,
                                None,
                                None,
                                None,
                                None,
                            ),
                        ],
                    )
                )
            elif category == "Deposit":
                entries.append(
                    data.Transaction(
                        meta,
                        book_date,
                        "*",
                        "FinPension",
                        category,
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        [
                            data.Posting(
                                self._parent_account + ":Cash",
                                cashFlow,
                                None,
                                None,
                                None,
                                None,
                            ),
                        ],
                    )
                )
            elif category == "Interests":
                interests_account = f"{self._income_account}:Interests"
                entries.append(
                    data.Transaction(
                        meta,
                        book_date,
                        "*",
                        "FinPension",
                        category,
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        [
                            data.Posting(
                                self._parent_account + ":Cash",
                                cashFlow,
                                None,
                                None,
                                None,
                                None,
                            ),
                            data.Posting(
                                interests_account,
                                -cashFlow,
                                None,
                                None,
                                None,
                                None,
                            ),
                        ],
                    )
                )
            elif category == "Dividend":
                security = self._securities[row["ISIN"].strip()][0]
                pnl_account = f"{self._income_account}:{security}:Dividends"
                entries.append(
                    data.Transaction(
                        meta,
                        book_date,
                        "*",
                        "FinPension",
                        f"Dividends {security}",
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        [
                            data.Posting(
                                self._parent_account + ":Cash",
                                cashFlow,
                                None,
                                None,
                                None,
                                None,
                            ),
                            data.Posting(
                                pnl_account,
                                -cashFlow,
                                None,
                                None,
                                None,
                                None,
                            ),
                        ],
                    )
                )
            elif category == "Transfer":
                entries.append(
                    data.Transaction(
                        meta,
                        book_date,
                        "*",
                        "FinPension",
                        category,
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        [
                            data.Posting(
                                self._parent_account + ":Cash",
                                cashFlow,
                                None,
                                None,
                                None,
                                None,
                            ),
                        ],
                    )
                )
            elif category == "Buy":
                # This is a buy
                isin = row["ISIN"].strip()
                security = self._securities[isin][0]
                shares = amount.Amount(D(row["shares"].strip()), security)
                sec_account = self._parent_account + ":" + security

                # Calculate cost per share from cash flow
                # cashFlow is negative for buys
                if shares.number is None:
                    raise ValueError("Shares amount is missing")
                if cashFlow.number is None:
                    raise ValueError("Cash flow amount is missing")
                cost_per_share = -cashFlow.number / shares.number

                cost_spec = position.CostSpec(
                    cost_per_share, None, "CHF", None, None, None
                )

                entries.append(
                    data.Transaction(
                        meta,
                        book_date,
                        "*",
                        "FinPension",
                        f"{category} {security}",
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        [
                            data.Posting(
                                self._parent_account + ":Cash",
                                cashFlow,
                                None,
                                None,
                                None,
                                None,
                            ),
                            data.Posting(
                                sec_account, shares, cost_spec, None, None, None
                            ),
                        ],
                    )
                )
            elif category == "Sell":
                # This is a sell
                isin = row["ISIN"].strip()
                security = self._securities[isin][0]
                shares = amount.Amount(D(row["shares"].strip()), security)
                sec_account = self._parent_account + ":" + security
                pnl_account = f"{self._income_account}:{security}:PnL"

                # Calculate price per share from cash flow
                # cashFlow is positive for sells
                if shares.number is None:
                    raise ValueError("Shares amount is missing")
                if cashFlow.number is None:
                    raise ValueError("Cash flow amount is missing")
                share_price = amount.Amount(D(-cashFlow.number / shares.number), "CHF")

                cost_spec = position.CostSpec(
                    number_per=None,
                    number_total=None,
                    currency=None,
                    date=None,
                    label=None,
                    merge=None,
                )

                entries.append(
                    data.Transaction(
                        meta,
                        book_date,
                        "*",
                        "FinPension",
                        f"{category} {security}",
                        data.EMPTY_SET,
                        data.EMPTY_SET,
                        [
                            data.Posting(
                                self._parent_account + ":Cash",
                                cashFlow,
                                None,
                                None,
                                None,
                                None,
                            ),
                            data.Posting(
                                sec_account, shares, cost_spec, share_price, None, None
                            ),
                            data.Posting(
                                pnl_account,
                                None,
                                None,
                                None,
                                None,
                                None,
                            ),
                        ],
                    )
                )
            else:
                raise Warning(f"Unknown category {category}")
        return entries
