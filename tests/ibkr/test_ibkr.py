"""Tests for the IBKR importer."""

import os
import tempfile
from datetime import date

import pytest
from beancount.core import amount, data
from beancount.core.number import D

from beancount_importers.importers.ibkr import Importer


class TestIBKRImporter:
    """Tests for the IBKR CSV importer."""

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create an importer instance."""
        return Importer(
            r"IBKR.*\.csv$",
            "Assets:Investment:IBKR",
            "Income:Investment:IBKR",
            "Assets:Investment:IBKR:Tax",
            "Expenses:Investment:IBKR:Fees",
            "Main",
        )

    @pytest.fixture  # type: ignore[misc]
    def sample_csv_file(self) -> str:
        """Get the path to the sample CSV file."""
        csv_path = "tests/ibkr/IBKR_Sample.csv"
        if not os.path.exists(csv_path):
            pytest.skip(f"CSV file not found: {csv_path}")
        return csv_path

    def test_importer_initialization(self, importer: Importer) -> None:
        """Test that the importer initializes correctly."""
        assert importer._filepattern == r"IBKR.*\.csv$"
        assert importer._parent_account == "Assets:Investment:IBKR"
        assert importer._income_account == "Income:Investment:IBKR"
        assert importer.tax_account == "Assets:Investment:IBKR:Tax"
        assert importer.fees_account == "Expenses:Investment:IBKR:Fees"
        assert importer.cash_account == "Assets:Investment:IBKR:Cash"

    def test_identify_file_pattern(self, importer: Importer) -> None:
        """Test that the importer identifies files correctly."""
        assert importer.identify("IBKR_Sample.csv") is True
        assert importer.identify("2024-12-31-IBKR_Transactions.csv") is True
        assert importer.identify("other_file.txt") is False

    def test_name(self, importer: Importer) -> None:
        """Test that the importer name is correct."""
        name = importer.name()
        assert "ibkr" in name.lower()
        assert "Assets:Investment:IBKR" in name

    def test_account(self, importer: Importer) -> None:
        """Test that the account method returns the correct account."""
        assert importer.account() == "Assets:Investment:IBKR"

    def test_extract_buy_transactions(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test extracting BUY transactions."""
        entries = importer.extract(sample_csv_file)

        # Find a BUY transaction
        buy_entry = next(
            (
                e
                for e in entries
                if isinstance(e, data.Transaction)
                and e.narration is not None
                and "Buy" in e.narration
            ),
            None,
        )
        assert buy_entry is not None
        assert buy_entry.payee == "Interactive Brokers"
        assert buy_entry.narration is not None
        assert "Buy" in buy_entry.narration

    def test_extract_sell_transactions(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test extracting SELL transactions."""
        entries = importer.extract(sample_csv_file)

        # Find a SELL transaction
        sell_entry = next(
            (
                e
                for e in entries
                if isinstance(e, data.Transaction)
                and e.narration is not None
                and "Sell" in e.narration
            ),
            None,
        )
        assert sell_entry is not None
        assert sell_entry.payee == "Interactive Brokers"
        assert sell_entry.narration is not None
        assert "Sell" in sell_entry.narration

    def test_extract_dividends(self, importer: Importer, sample_csv_file: str) -> None:
        """Test extracting dividend transactions."""
        entries = importer.extract(sample_csv_file)

        # Find dividend transactions
        dividend_entries = [
            e
            for e in entries
            if isinstance(e, data.Transaction)
            and e.narration is not None
            and "Dividends" in e.narration
        ]
        assert len(dividend_entries) > 0

        # Check first dividend entry
        div_entry = dividend_entries[0]
        assert div_entry.payee == "Interactive Brokers"
        assert div_entry.narration is not None
        assert "Dividends" in div_entry.narration

    def test_extract_withholding_tax(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test that withholding taxes are matched with dividends.

        Also verify they use currency-specific accounts.
        """
        entries = importer.extract(sample_csv_file)

        # Find dividend entries that should have withholding tax
        dividend_entries = [
            e
            for e in entries
            if isinstance(e, data.Transaction)
            and e.narration is not None
            and "Dividends" in e.narration
            and "VEA" in e.narration
        ]

        # Check that at least one dividend has withholding tax posting
        if dividend_entries:
            div_entry = dividend_entries[0]
            # Should have at least 3 postings (cash, income, and tax)
            assert len(div_entry.postings) >= 3

            # Find the tax posting
            tax_posting = next(
                (p for p in div_entry.postings if importer.tax_account in p.account),
                None,
            )
            assert tax_posting is not None
            # Check that tax account ends with currency suffix
            assert tax_posting.account.endswith(":USD")
            assert tax_posting.account == importer.tax_account + ":USD"
            # Verify currency matches
            assert tax_posting.units is not None
            assert tax_posting.units.currency == "USD"

    def test_withholding_tax_multiple_securities(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test withholding taxes for different securities.

        Verify they use correct currency accounts.
        """
        entries = importer.extract(sample_csv_file)

        # Find dividend entries for different securities
        dividend_entries = [
            e
            for e in entries
            if isinstance(e, data.Transaction)
            and e.narration is not None
            and "Dividends" in e.narration
        ]

        # Check that all dividend entries with tax have currency-specific tax accounts
        for div_entry in dividend_entries:
            tax_postings = [
                p for p in div_entry.postings if importer.tax_account in p.account
            ]
            for tax_posting in tax_postings:
                # Extract currency from cash posting (should match tax currency)
                cash_posting = next(
                    (
                        p
                        for p in div_entry.postings
                        if p.account == importer.cash_account
                    ),
                    None,
                )
                if cash_posting and cash_posting.units is not None:
                    expected_currency = cash_posting.units.currency
                    assert tax_posting.account.endswith(f":{expected_currency}")
                    assert (
                        tax_posting.account
                        == importer.tax_account + f":{expected_currency}"
                    )

    def test_withholding_tax_recalculation(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test that withholding tax re-calculations use currency-specific accounts."""
        entries = importer.extract(sample_csv_file)

        # Find dividend re-calculation entries
        # (these are created from unmatched withholding taxes)
        # They have tax postings with currency suffix
        recalculation_entries = [
            e
            for e in entries
            if isinstance(e, data.Transaction)
            and e.narration is not None
            and "Dividends" in e.narration
            and any(
                importer.tax_account in p.account
                and ":" in p.account
                and len(p.account.split(":")[-1]) == 3
                for p in e.postings
            )
        ]

        # Check that re-calculation entries use currency-specific tax accounts
        for entry in recalculation_entries:
            tax_postings = [
                p for p in entry.postings if importer.tax_account in p.account
            ]
            for tax_posting in tax_postings:
                # Should end with currency suffix
                assert ":" in tax_posting.account
                currency_suffix = tax_posting.account.split(":")[-1]
                assert len(currency_suffix) == 3  # Currency codes are 3 letters
                assert currency_suffix.isupper()
                # Extract currency from cash posting to verify match
                cash_posting = next(
                    (p for p in entry.postings if p.account == importer.cash_account),
                    None,
                )
                if cash_posting and cash_posting.units is not None:
                    assert currency_suffix == cash_posting.units.currency

    def test_withholding_tax_chf_currency(self, importer: Importer) -> None:
        """Test withholding tax with CHF currency."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            # Dividend in CHF
            f.write(
                '"10000000001","2024-01-20","Dividends","CHF","100.00","TEST",'
                '"","","","",""\n'
            )
            # Matching withholding tax in CHF
            f.write(
                '"10000000002","2024-01-20","Withholding Tax","CHF","-15.00","TEST",'
                '"","","","",""\n'
            )
            temp_path = f.name

        try:
            entries = importer.extract(temp_path)

            # Find dividend entry
            div_entry = next(
                (
                    e
                    for e in entries
                    if (
                        isinstance(e, data.Transaction)
                        and e.narration is not None
                        and "Dividends" in e.narration
                    )
                ),
                None,
            )
            assert div_entry is not None

            # Find tax posting
            tax_posting = next(
                (p for p in div_entry.postings if importer.tax_account in p.account),
                None,
            )
            assert tax_posting is not None
            # Check that tax account ends with CHF currency suffix
            assert tax_posting.account == importer.tax_account + ":CHF"
            assert tax_posting.units is not None
            assert tax_posting.units.currency == "CHF"
        finally:
            os.unlink(temp_path)

    def test_extract_deposits_withdrawals(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test extracting deposits and withdrawals."""
        entries = importer.extract(sample_csv_file)

        # Find deposit/withdrawal transactions
        deposit_entries = [
            e
            for e in entries
            if isinstance(e, data.Transaction)
            and e.narration is not None
            and ("Deposit" in e.narration or "Withdrawal" in e.narration)
        ]
        assert len(deposit_entries) > 0

        # Check deposit entry
        deposit_entry = next(
            (
                e
                for e in deposit_entries
                if e.narration is not None and "Deposit" in e.narration
            ),
            None,
        )
        assert deposit_entry is not None
        assert deposit_entry.payee == "Interactive Brokers"
        assert deposit_entry.postings[0].account == importer.cash_account

    def test_extract_fx_exchange(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test extracting FX exchange transactions."""
        entries = importer.extract(sample_csv_file)

        # Find FX exchange transactions
        fx_entries = [
            e
            for e in entries
            if isinstance(e, data.Transaction)
            and e.narration is not None
            and "FX Exchange" in e.narration
        ]
        assert len(fx_entries) > 0

        # Check FX entry
        fx_entry = fx_entries[0]
        assert fx_entry.payee == "Interactive Brokers"
        assert fx_entry.narration is not None
        assert "FX Exchange" in fx_entry.narration
        assert len(fx_entry.postings) >= 2

    def test_extract_broker_interest(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test extracting broker interest transactions."""
        entries = importer.extract(sample_csv_file)

        # Find interest transactions
        interest_entries = [
            e
            for e in entries
            if isinstance(e, data.Transaction)
            and e.narration is not None
            and "Interests" in e.narration
        ]
        assert len(interest_entries) > 0

        # Check interest entry
        interest_entry = interest_entries[0]
        assert interest_entry.payee == "Interactive Brokers"
        assert interest_entry.narration == "Interests"

    def test_extract_other_fees(self, importer: Importer, sample_csv_file: str) -> None:
        """Test extracting other fees transactions."""
        entries = importer.extract(sample_csv_file)

        # Find other fees transactions
        other_entries = [
            e
            for e in entries
            if isinstance(e, data.Transaction) and e.narration == "Other"
        ]
        assert len(other_entries) > 0

        # Check other fees entry
        other_entry = other_entries[0]
        assert other_entry.payee == "Interactive Brokers"
        assert other_entry.narration == "Other"

    def test_extract_metadata(self, importer: Importer, sample_csv_file: str) -> None:
        """Test that transaction metadata is correctly set."""
        entries = importer.extract(sample_csv_file)

        # Find any transaction
        transaction = next(
            (e for e in entries if isinstance(e, data.Transaction)), None
        )
        assert transaction is not None
        assert "filename" in transaction.meta
        assert "trans_id" in transaction.meta
        assert "document" in transaction.meta

    def test_extract_with_existing_entries(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test that extract works with existing entries."""
        existing: data.Entries = [
            data.Transaction(
                data.new_metadata("test.beancount", 0),
                date(2024, 1, 1),
                "*",
                "",
                "Existing entry",
                data.EMPTY_SET,
                data.EMPTY_SET,
                [],
            )
        ]

        entries = importer.extract(sample_csv_file, existing_entries=existing)
        # Should extract transactions
        assert len(entries) > 0

    def test_extract_nonexistent_file(self, importer: Importer) -> None:
        """Test that extract handles nonexistent files gracefully."""
        with pytest.warns(UserWarning):
            entries = importer.extract("nonexistent_file.csv")
            assert entries == []

    def test_extract_empty_csv_file(self, importer: Importer) -> None:
        """Test that extract handles empty CSV files."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            # Empty file (no rows)
            pass
            temp_path = f.name

        try:
            entries = importer.extract(temp_path)
            assert entries == []
        finally:
            os.unlink(temp_path)

    def test_extract_invalid_row(self, importer: Importer) -> None:
        """Test that extract handles invalid rows gracefully."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            # Row with missing Security field (None) that would cause error
            f.write(
                '"10000000001","2024-01-03","BUY","USD","-563.10","",'
                '"12","563.45","46.925","-0.35","USD"\n'
            )
            temp_path = f.name

        try:
            entries = importer.extract(temp_path)
            # Should handle gracefully (may create entry or skip)
            assert isinstance(entries, list)
        finally:
            os.unlink(temp_path)

    def test_extract_invalid_date(self, importer: Importer) -> None:
        """An unparsable Date on the first data row is a structural error.

        The Flex CSV is headerless, so a bad first-row Date is
        indistinguishable from a reshaped export and must fail loudly
        (issue #17). Later rows keep the warn-and-skip behaviour.
        """
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                '"10000000001","invalid-date","BUY","USD","-563.10","VEA",'
                '"12","563.45","46.925","-0.35","USD"\n'
            )
            temp_path = f.name

        try:
            with pytest.raises(ValueError, match="Date"):
                importer.extract(temp_path)
        finally:
            os.unlink(temp_path)

    def test_invalid_date_beyond_the_first_row_still_warns_and_skips(
        self, importer: Importer
    ) -> None:
        """Row-level tolerance survives the first-row structural check."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                '"10000000005","2024-01-25","Deposits/Withdrawals","CHF",'
                '"4000","","","","","",""\n'
                '"10000000006","invalid-date","BUY","USD","-563.10","VEA",'
                '"12","563.45","46.925","-0.35","USD"\n'
            )
            temp_path = f.name

        try:
            with pytest.warns(UserWarning):
                entries = importer.extract(temp_path)
            assert len(entries) == 1
        finally:
            os.unlink(temp_path)

    def test_shuffled_columns_raise(self, importer: Importer) -> None:
        """A reshaped headerless Flex export must not misparse silently.

        With Date and Id leading instead of Id, the first cell is not
        numeric: structural validation fails loudly instead of booking
        garbage.
        """
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                '"2024-01-25","10000000005","Deposits/Withdrawals","CHF",'
                '"4000","","","","","",""\n'
            )
            temp_path = f.name

        try:
            with pytest.raises(ValueError, match="Id"):
                importer.extract(temp_path)
        finally:
            os.unlink(temp_path)

    def test_buy_transaction_postings(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test that BUY transactions have correct postings."""
        entries = importer.extract(sample_csv_file)

        # Find a BUY transaction
        buy_entry = next(
            (
                e
                for e in entries
                if isinstance(e, data.Transaction)
                and e.narration is not None
                and "Buy VEA" in e.narration
            ),
            None,
        )
        assert buy_entry is not None

        # Should have cash, security, and fees postings
        assert len(buy_entry.postings) >= 3
        cash_posting = next(
            (p for p in buy_entry.postings if p.account == importer.cash_account),
            None,
        )
        assert cash_posting is not None
        assert cash_posting.units is not None
        assert cash_posting.units.currency == "USD"
        assert cash_posting.units.number is not None
        assert cash_posting.units.number < 0  # Negative for buy

    def test_sell_transaction_fifo(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test that SELL transactions use FIFO logic."""
        entries = importer.extract(sample_csv_file)

        # Find a SELL transaction
        sell_entry = next(
            (
                e
                for e in entries
                if isinstance(e, data.Transaction)
                and e.narration is not None
                and "Sell VEA" in e.narration
            ),
            None,
        )
        assert sell_entry is not None

        # Should have cash and OnL postings at minimum
        assert len(sell_entry.postings) >= 2
        cash_posting = next(
            (p for p in sell_entry.postings if p.account == importer.cash_account),
            None,
        )
        assert cash_posting is not None

    def test_extract_all_rows_processed(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test that all rows in the CSV file are processed, including the first row.

        This test verifies that the first row (ID 10000000001) is not skipped.
        The sample CSV has 20 data rows with no header.
        """
        entries = importer.extract(sample_csv_file)

        # Count transaction entries
        transaction_entries = [e for e in entries if isinstance(e, data.Transaction)]

        # Verify the first transaction (ID 10000000001) is present
        first_transaction = next(
            (
                e
                for e in transaction_entries
                if isinstance(e, data.Transaction)
                and e.meta.get("trans_id") == "10000000001"
            ),
            None,
        )
        assert first_transaction is not None, (
            "First row (ID 10000000001) was not processed. "
            "This indicates the first row is being incorrectly skipped."
        )
        assert first_transaction.narration is not None
        assert "Buy" in first_transaction.narration

        # The sample CSV has 20 data rows. Some rows may not create transactions
        # (e.g., withholding taxes that get matched with dividends), but we should
        # have at least 15 transactions from the 20 rows.
        assert len(transaction_entries) >= 15, (
            f"Expected at least 15 transactions from 20 CSV rows, "
            f"but got {len(transaction_entries)}. "
            "This suggests rows are being skipped."
        )


class TestIbkrStableId:
    """Stable import IDs and raw provenance on IBKR entries (issue #17).

    Recipe: ``ibkr:<Flex Id>``. An entry merged from several Flex rows — a
    dividend that absorbed its withholding-tax row, or the synthesized
    reimbursement/re-calculation pair — composes ALL member row ids, sorted
    and ``+``-joined.
    """

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create an importer instance."""
        return Importer(
            r"IBKR.*\.csv$",
            "Assets:Investment:IBKR",
            "Income:Investment:IBKR",
            "Assets:Investment:IBKR:Tax",
            "Expenses:Investment:IBKR:Fees",
            "Main",
        )

    @pytest.fixture  # type: ignore[misc]
    def sample_csv_file(self) -> str:
        """Get the path to the sample CSV file."""
        csv_path = "tests/ibkr/IBKR_Sample.csv"
        if not os.path.exists(csv_path):
            pytest.skip(f"CSV file not found: {csv_path}")
        return csv_path

    def _extract(
        self,
        importer: Importer,
        content: str,
        existing_entries: data.Entries | None = None,
    ) -> data.Entries:
        """Extract entries from inline CSV content via a temporary file."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(content)
            temp_path = f.name
        try:
            return importer.extract(temp_path, existing_entries)
        finally:
            os.unlink(temp_path)

    def test_plain_row_stable_id_is_the_flex_id(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """ibkr:<Flex Id>, and the existing trans_id metadata remains."""
        entries = importer.extract(sample_csv_file)
        deposit = next(
            e
            for e in entries
            if isinstance(e, data.Transaction)
            and e.meta.get("trans_id") == "10000000005"
        )

        assert deposit.meta["stable_id"] == "ibkr:10000000005"
        assert deposit.meta["trans_id"] == "10000000005"

    def test_merged_dividend_composes_both_flex_ids(self, importer: Importer) -> None:
        """A dividend that absorbed its tax row keeps BOTH row ids.

        The merge loop reuses only the dividend's metadata today; the tax
        row's Flex Id must be threaded through into the composed id.
        """
        content = (
            '"20000000002","2024-06-10","Dividends","USD","50.00","AAA",'
            '"","","","",""\n'
            '"20000000001","2024-06-10","Withholding Tax","USD","-7.50","AAA",'
            '"","","","",""\n'
        )
        entries = self._extract(importer, content)
        dividend = next(
            e
            for e in entries
            if isinstance(e, data.Transaction) and e.narration == "Dividends AAA"
        )

        assert dividend.meta["stable_id"] == "ibkr:20000000001+20000000002"

    def test_synthesized_tax_pair_composes_both_flex_ids(
        self, importer: Importer
    ) -> None:
        """The two-unmatched-tax synthesis path composes both row ids."""
        content = (
            '"30000000005","2024-07-01","Withholding Tax","USD","7.50","AAA",'
            '"","","","",""\n'
            '"30000000002","2024-07-01","Withholding Tax","USD","-7.49","AAA",'
            '"","","","",""\n'
        )
        # The ledger already holds the original dividend whose tax posting
        # matches the reimbursement, as the synthesis path requires.
        existing: data.Entries = [
            data.Transaction(
                data.new_metadata("ledger.beancount", 0),
                date(2024, 6, 10),
                "*",
                "Interactive Brokers",
                "Dividends AAA",
                data.EMPTY_SET,
                data.EMPTY_SET,
                [
                    data.Posting(
                        importer.cash_account,
                        amount.Amount(D("42.50"), "USD"),
                        None,
                        None,
                        None,
                        None,
                    ),
                    data.Posting(
                        "Income:Investment:IBKR:AAA:Dividends",
                        amount.Amount(D("-50.00"), "USD"),
                        None,
                        None,
                        None,
                        None,
                    ),
                    data.Posting(
                        importer.tax_account,
                        amount.Amount(D("7.50"), "USD"),
                        None,
                        None,
                        None,
                        None,
                    ),
                ],
            )
        ]
        entries = self._extract(importer, content, existing)
        synthesized = next(
            e
            for e in entries
            if isinstance(e, data.Transaction) and e.narration == "Dividends AAA"
        )

        assert synthesized.meta["stable_id"] == "ibkr:30000000002+30000000005"

    def test_raw_desc_is_the_type_column(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """The Flex export has no free text; raw_desc pins the Type column."""
        entries = importer.extract(sample_csv_file)
        deposit = next(
            e
            for e in entries
            if isinstance(e, data.Transaction)
            and e.meta.get("trans_id") == "10000000005"
        )

        assert deposit.meta["raw_desc"] == "Deposits/Withdrawals"

    def test_stable_ids_unique_and_nonempty(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Every transaction carries a unique, non-empty stable_id."""
        entries = importer.extract(sample_csv_file)
        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert len(transactions) > 0

        ids = [t.meta["stable_id"] for t in transactions]
        assert all(isinstance(i, str) and i.startswith("ibkr:") for i in ids)
        assert len(ids) == len(set(ids))
        assert all("raw_desc" in t.meta for t in transactions)
