"""Tests for the Revolut importer."""

import os
import tempfile
from datetime import date

import pytest
from beancount.core import amount, data
from beancount.core.number import D

from beancount_importers.importers.revolut import Importer


class TestRevolutImporter:
    """Tests for the Revolut importer covering all transaction types."""

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create an importer instance."""
        return Importer(
            r"Revolut.*\.csv$",
            "Assets:Revolut:CHF",
            "Expenses:Revolut:Fees",
            "CHF",
        )

    @pytest.fixture  # type: ignore[misc]
    def chf_csv_file(self) -> str:
        """Get the path to the CHF sample CSV file."""
        csv_path = "tests/revolut/Revolut_CHF_Sample.csv"
        if not os.path.exists(csv_path):
            pytest.skip(f"CHF CSV file not found: {csv_path}")
        return csv_path

    @pytest.fixture  # type: ignore[misc]
    def eur_importer(self) -> Importer:
        """Create an EUR importer instance."""
        return Importer(
            r"Revolut.*\.csv$",
            "Assets:Revolut:EUR",
            "Expenses:Revolut:Fees",
            "EUR",
        )

    @pytest.fixture  # type: ignore[misc]
    def eur_csv_file(self) -> str:
        """Get the path to the EUR sample CSV file."""
        csv_path = "tests/revolut/Revolut_EUR_Sample.csv"
        if not os.path.exists(csv_path):
            pytest.skip(f"EUR CSV file not found: {csv_path}")
        return csv_path

    def test_importer_initialization(self, importer: Importer) -> None:
        """Test importer initialization."""
        assert importer._filepattern == r"Revolut.*\.csv$"
        assert importer._account == "Assets:Revolut:CHF"
        assert importer._fee_account == "Expenses:Revolut:Fees"
        assert importer._currency == "CHF"

    def test_identify_file_pattern(self, importer: Importer) -> None:
        """Test file identification."""
        assert importer.identify("Revolut_CHF_Transactions.csv") is True
        assert importer.identify("2024-12-31-Revolut_CHF_Transactions.csv") is True
        assert importer.identify("revolut_transactions.csv") is False
        assert importer.identify("other_bank.csv") is False
        assert importer.identify("Revolut.txt") is False

    def test_name(self, importer: Importer) -> None:
        """Test importer name."""
        assert "Assets:Revolut:CHF" in importer.name()

    def test_account(self, importer: Importer) -> None:
        """Test account method."""
        assert importer.account("any_file.csv") == "Assets:Revolut:CHF"

    def test_extract_all_transaction_types_chf(
        self, importer: Importer, chf_csv_file: str
    ) -> None:
        """Test that all transaction types are extracted correctly from CHF file."""
        entries = importer.extract(chf_csv_file, [])

        # Should extract 7 transactions (all types)
        assert len(entries) == 7

        # Verify we have all transaction types
        narrations = {
            entry.narration
            for entry in entries
            if isinstance(entry, data.Transaction) and entry.narration is not None
        }

        assert any("TOPUP" in n for n in narrations)
        assert any("CARD_PAYMENT" in n for n in narrations)
        assert any("EXCHANGE" in n for n in narrations)
        assert any("ATM" in n for n in narrations)
        assert any("TRANSFER" in n for n in narrations)

    def test_extract_all_transaction_types_eur(
        self, eur_importer: Importer, eur_csv_file: str
    ) -> None:
        """Test that all transaction types are extracted correctly from EUR file."""
        entries = eur_importer.extract(eur_csv_file, [])

        # Should extract 7 transactions (all types)
        assert len(entries) == 7

        # Verify we have all transaction types
        narrations = {
            entry.narration
            for entry in entries
            if isinstance(entry, data.Transaction) and entry.narration is not None
        }

        assert any("TOPUP" in n for n in narrations)
        assert any("CARD_PAYMENT" in n for n in narrations)
        assert any("EXCHANGE" in n for n in narrations)
        assert any("ATM" in n for n in narrations)
        assert any("TRANSFER" in n for n in narrations)

    def test_extract_eur_currency(
        self, eur_importer: Importer, eur_csv_file: str
    ) -> None:
        """Test that EUR currency is correctly extracted."""
        entries = eur_importer.extract(eur_csv_file, [])

        # Check that all entries use EUR currency
        for entry in entries:
            if isinstance(entry, data.Transaction):
                for posting in entry.postings:
                    assert posting.units is not None
                    assert posting.units.currency == "EUR"

    def test_extract_topup(self, importer: Importer, chf_csv_file: str) -> None:
        """Test TOPUP transaction."""
        entries = importer.extract(chf_csv_file, [])

        topup_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and "TOPUP" in entry.narration
            ):
                topup_entry = entry
                break

        assert topup_entry is not None
        assert topup_entry.date == date(2024, 1, 1)
        assert topup_entry.payee == ""
        assert topup_entry.flag == "*"
        assert len(topup_entry.postings) == 1
        assert topup_entry.postings[0].account == "Assets:Revolut:CHF"
        assert topup_entry.postings[0].units == amount.Amount(D("500.00"), "CHF")

    def test_extract_card_payment(self, importer: Importer, chf_csv_file: str) -> None:
        """Test CARD_PAYMENT transaction."""
        entries = importer.extract(chf_csv_file, [])

        card_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and "CARD_PAYMENT" in entry.narration
                and "Test Merchant" in entry.narration
            ):
                card_entry = entry
                break

        assert card_entry is not None
        assert card_entry.date == date(2024, 1, 15)
        assert len(card_entry.postings) == 1
        assert card_entry.postings[0].account == "Assets:Revolut:CHF"
        assert card_entry.postings[0].units == amount.Amount(D("-25.50"), "CHF")

    def test_extract_card_payment_with_fee(
        self, importer: Importer, chf_csv_file: str
    ) -> None:
        """Test CARD_PAYMENT transaction with fee."""
        entries = importer.extract(chf_csv_file, [])

        card_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and "CARD_PAYMENT" in entry.narration
                and "Online Store" in entry.narration
            ):
                card_entry = entry
                break

        assert card_entry is not None
        assert card_entry.date == date(2024, 3, 1)
        # Amount should be Amount - Fee = -42.18 - 0.42 = -42.60
        assert card_entry.postings[0].units == amount.Amount(D("-42.60"), "CHF")

    def test_extract_exchange(self, importer: Importer, chf_csv_file: str) -> None:
        """Test EXCHANGE transaction."""
        entries = importer.extract(chf_csv_file, [])

        exchange_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and "EXCHANGE" in entry.narration
            ):
                exchange_entry = entry
                break

        assert exchange_entry is not None
        assert exchange_entry.date == date(2024, 2, 1)
        assert exchange_entry.postings[0].units == amount.Amount(D("-100.00"), "CHF")

    def test_extract_atm(self, importer: Importer, chf_csv_file: str) -> None:
        """Test ATM transaction."""
        entries = importer.extract(chf_csv_file, [])

        atm_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and "ATM" in entry.narration
            ):
                atm_entry = entry
                break

        assert atm_entry is not None
        assert atm_entry.date == date(2024, 2, 15)
        assert atm_entry.postings[0].units == amount.Amount(D("-50.00"), "CHF")

    def test_extract_transfer(self, importer: Importer, chf_csv_file: str) -> None:
        """Test TRANSFER transaction."""
        entries = importer.extract(chf_csv_file, [])

        transfer_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and "TRANSFER" in entry.narration
            ):
                transfer_entry = entry
                break

        assert transfer_entry is not None
        assert transfer_entry.date == date(2024, 3, 15)
        assert transfer_entry.postings[0].units == amount.Amount(D("-75.00"), "CHF")

    def test_extract_metadata_chf(self, importer: Importer, chf_csv_file: str) -> None:
        """Test that metadata is properly set for CHF file."""
        entries = importer.extract(chf_csv_file, [])

        for entry in entries:
            assert entry.meta["filename"] == chf_csv_file
            assert "lineno" in entry.meta

    def test_extract_metadata_eur(
        self, eur_importer: Importer, eur_csv_file: str
    ) -> None:
        """Test that metadata is properly set for EUR file."""
        entries = eur_importer.extract(eur_csv_file, [])

        for entry in entries:
            assert entry.meta["filename"] == eur_csv_file
            assert "lineno" in entry.meta

    def test_extract_with_existing_entries(
        self, importer: Importer, chf_csv_file: str
    ) -> None:
        """Test extraction with existing entries."""
        existing_entries: data.Entries = [
            data.Transaction(
                data.new_metadata("existing.beancount", 1),
                date(2024, 1, 1),
                "*",
                "Existing Payee",
                "Existing transaction",
                data.EMPTY_SET,
                data.EMPTY_SET,
                [],
            )
        ]

        entries = importer.extract(chf_csv_file, existing_entries)

        # Should return only new entries, not existing ones
        assert len(entries) > 0
        assert all(
            not isinstance(entry, data.Transaction)
            or entry.narration is None
            or entry.narration != "Existing transaction"
            for entry in entries
        )

    def test_extract_nonexistent_file(self, importer: Importer) -> None:
        """Test extraction from nonexistent file."""
        with pytest.raises(FileNotFoundError):
            importer.extract("nonexistent.csv", [])

    def test_extract_empty_csv_file(self, importer: Importer) -> None:
        """Test extraction from empty CSV file."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                "Type,Product,Started Date,Completed Date,Description,Amount,"
                "Fee,Currency,State,Balance\n"
            )
            temp_file = f.name

        try:
            entries = importer.extract(temp_file, [])
            # Should return empty list for file with only header
            assert len(entries) == 0
        finally:
            os.unlink(temp_file)

    def test_extract_skip_non_completed(self, importer: Importer) -> None:
        """Test that non-completed transactions are skipped."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                "Type,Product,Started Date,Completed Date,Description,Amount,"
                "Fee,Currency,State,Balance\n"
            )
            f.write(
                "CARD_PAYMENT,Current,2024-01-01 10:00:00,2024-01-01 10:00:01,"
                "Test Merchant,-25.50,0.00,CHF,PENDING,474.50\n"
            )
            f.write(
                "CARD_PAYMENT,Current,2024-01-02 10:00:00,2024-01-02 10:00:01,"
                "Test Merchant,-25.50,0.00,CHF,COMPLETED,449.00\n"
            )
            temp_file = f.name

        try:
            entries = importer.extract(temp_file, [])
            # Should only extract the COMPLETED transaction
            assert len(entries) == 1
            assert isinstance(entries[0], data.Transaction)
            assert entries[0].narration == "CARD_PAYMENT Test Merchant"
            assert entries[0].date == date(2024, 1, 2)
        finally:
            os.unlink(temp_file)

    def test_extract_skip_zero_amount(self, importer: Importer) -> None:
        """Test that zero amount transactions are skipped."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                "Type,Product,Started Date,Completed Date,Description,Amount,"
                "Fee,Currency,State,Balance\n"
            )
            f.write(
                "CARD_PAYMENT,Current,2024-01-01 10:00:00,2024-01-01 10:00:01,"
                "Test Merchant,0.00,0.00,CHF,COMPLETED,500.00\n"
            )
            f.write(
                "CARD_PAYMENT,Current,2024-01-02 10:00:00,2024-01-02 10:00:01,"
                "Test Merchant,-25.50,0.00,CHF,COMPLETED,474.50\n"
            )
            temp_file = f.name

        try:
            entries = importer.extract(temp_file, [])
            # Should only extract the non-zero transaction
            assert len(entries) == 1
            assert isinstance(entries[0], data.Transaction)
            assert entries[0].narration == "CARD_PAYMENT Test Merchant"
            assert entries[0].date == date(2024, 1, 2)
        finally:
            os.unlink(temp_file)

    def test_extract_invalid_date(self, importer: Importer) -> None:
        """Test extraction with invalid date."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                "Type,Product,Started Date,Completed Date,Description,Amount,"
                "Fee,Currency,State,Balance\n"
            )
            f.write(
                "CARD_PAYMENT,Current,invalid-date,2024-01-01 10:00:01,"
                "Test Merchant,-25.50,0.00,CHF,COMPLETED,474.50\n"
            )
            temp_file = f.name

        try:
            # Should handle invalid date gracefully (logging warning)
            entries = importer.extract(temp_file, [])
            # Should return empty list or handle error
            assert isinstance(entries, list)
        finally:
            os.unlink(temp_file)


class TestRevolutStableId:
    """Stable import IDs and raw provenance on Revolut entries (issue #17).

    Recipe: content key ``rev:<token>:<normalized Started ts>:<signed 2dp
    amount><ccy>:<occ>``. Row position is unstable (files sort by Completed
    date and pending rows re-slot between downloads), so the id is built
    purely from row content: the Started timestamp normalized to
    ``YYYY-MM-DD HH:MM:SS`` with a zero-padded hour, the row's Amount column
    normalized to two decimals, and a 0-based occurrence index among rows
    sharing (timestamp, amount, currency) in file order. The token comes
    from a new optional ``stable_token`` ctor argument.
    """

    HEADER = (
        "Type,Product,Started Date,Completed Date,Description,"
        "Amount,Fee,Currency,State,Balance\n"
    )

    # The same semantic row as written by two observed format generations:
    # SCREAMING_CASE type, unpadded hour and bare decimals versus Title Case
    # type and full two-decimal padding.
    GEN_OLD = HEADER + (
        "CARD_PAYMENT,Current,2024-05-03 7:39:36,2024-05-04 10:00:00,"
        "Coffee Place,-19.5,0,CHF,COMPLETED,480.5\n"
    )
    GEN_NEW = HEADER + (
        "Card Payment,Current,2024-05-03 07:39:36,2024-05-04 10:00:00,"
        "Coffee Place,-19.50,0.00,CHF,COMPLETED,480.50\n"
    )

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create an importer carrying the proposed stable token."""
        return Importer(
            r"Revolut.*\.csv$",
            "Assets:Revolut:CHF",
            "Expenses:Revolut:Fees",
            "CHF",
            stable_token="chf-main",
        )

    def _extract(self, importer: Importer, content: str) -> data.Entries:
        """Extract entries from inline CSV content via a temporary file."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(content)
            temp_path = f.name
        try:
            return importer.extract(temp_path, [])
        finally:
            os.unlink(temp_path)

    def test_stable_id_recipe(self, importer: Importer) -> None:
        """rev:<token>:<normalized ts>:<signed 2dp amount><ccy>:<occ>."""
        entries = self._extract(importer, self.GEN_NEW)

        assert len(entries) == 1
        assert entries[0].meta["stable_id"] == (
            "rev:chf-main:2024-05-03 07:39:36:-19.50CHF:0"
        )

    def test_format_generations_yield_the_same_stable_id(
        self, importer: Importer
    ) -> None:
        """Type casing, hour padding and decimal padding must not leak in."""
        old = self._extract(importer, self.GEN_OLD)
        new = self._extract(importer, self.GEN_NEW)

        assert len(old) == 1
        assert len(new) == 1
        assert old[0].meta["stable_id"] == new[0].meta["stable_id"]

    def test_stable_id_uses_the_row_amount_not_net_of_fee(
        self, importer: Importer
    ) -> None:
        """The booked posting nets out the fee; the identity must not."""
        content = self.HEADER + (
            "CARD_PAYMENT,Current,2024-03-01 16:45:00,2024-03-02 10:30:00,"
            "Web Shop,-42.18,0.42,CHF,COMPLETED,100.00\n"
        )
        entries = self._extract(importer, content)

        assert len(entries) == 1
        assert entries[0].meta["stable_id"] == (
            "rev:chf-main:2024-03-01 16:45:00:-42.18CHF:0"
        )

    def test_raw_desc_is_the_description_column(self, importer: Importer) -> None:
        """raw_desc freezes the Description column, not the built narration."""
        entries = self._extract(importer, self.GEN_NEW)

        assert len(entries) == 1
        assert entries[0].meta["raw_desc"] == "Coffee Place"

    def test_default_token_still_yields_unique_stable_ids(self) -> None:
        """Without a stable_token every entry still gets a unique id."""
        importer = Importer(
            r"Revolut.*\.csv$",
            "Assets:Revolut:CHF",
            "Expenses:Revolut:Fees",
            "CHF",
        )
        csv_path = "tests/revolut/Revolut_CHF_Sample.csv"
        if not os.path.exists(csv_path):
            pytest.skip(f"CHF CSV file not found: {csv_path}")

        entries = importer.extract(csv_path, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert len(transactions) > 0

        ids = [t.meta["stable_id"] for t in transactions]
        assert all(isinstance(i, str) and i.startswith("rev:") for i in ids)
        assert len(ids) == len(set(ids))
        assert all("raw_desc" in t.meta for t in transactions)

    def test_wrong_column_count_raises(self, importer: Importer) -> None:
        """A column reorder or removal must not misparse silently."""
        content = (
            "Type,Product,Started Date,Completed Date,Description,"
            "Amount,Fee,Currency,State\n"
            "CARD_PAYMENT,Current,2024-05-03 7:39:36,2024-05-04 10:00:00,"
            "Coffee Place,-19.5,0,CHF,COMPLETED\n"
        )
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(content)
            temp_path = f.name
        try:
            with pytest.raises(ValueError):
                importer.extract(temp_path, [])
        finally:
            os.unlink(temp_path)

    def test_missing_header_row_raises(self, importer: Importer) -> None:
        """A file starting with data must not silently drop its first row."""
        content = (
            "CARD_PAYMENT,Current,2024-05-03 7:39:36,2024-05-04 10:00:00,"
            "Coffee Place,-19.5,0,CHF,COMPLETED,480.5\n"
            "CARD_PAYMENT,Current,2024-05-05 8:00:00,2024-05-06 10:00:00,"
            "Bakery,-3.5,0,CHF,COMPLETED,477.0\n"
        )
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(content)
            temp_path = f.name
        try:
            with pytest.raises(ValueError):
                importer.extract(temp_path, [])
        finally:
            os.unlink(temp_path)

    def test_same_second_same_amount_rows_get_distinct_ids(
        self, importer: Importer
    ) -> None:
        """An occurrence index separates otherwise identical content keys."""
        content = self.HEADER + (
            "CARD_PAYMENT,Current,2024-01-15 12:30:00,2024-01-15 12:30:02,"
            "Coffee A,-4.50,0.00,CHF,COMPLETED,495.50\n"
            "CARD_PAYMENT,Current,2024-01-15 12:30:00,2024-01-15 12:30:03,"
            "Coffee B,-4.50,0.00,CHF,COMPLETED,491.00\n"
        )
        entries = self._extract(importer, content)

        assert [e.meta["stable_id"] for e in entries] == [
            "rev:chf-main:2024-01-15 12:30:00:-4.50CHF:0",
            "rev:chf-main:2024-01-15 12:30:00:-4.50CHF:1",
        ]

    def test_unnormalizable_amount_raises_instead_of_dropping_the_row(
        self, importer: Importer
    ) -> None:
        """A thousands-separator amount must fail loudly, not vanish.

        The id normalization sits outside the per-row warn-and-continue
        net: silently dropping the row would silently drop money.
        """
        content = self.HEADER + (
            "CARD_PAYMENT,Current,2024-01-15 12:30:00,2024-01-15 12:30:02,"
            'Big Purchase,"-1,000.50",0.00,CHF,COMPLETED,495.50\n'
        )
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(content)
            temp_path = f.name
        try:
            with pytest.raises(ValueError):
                importer.extract(temp_path, [])
        finally:
            os.unlink(temp_path)

    def test_state_comparison_is_case_insensitive(self, importer: Importer) -> None:
        """A generation recasing State must not extract zero rows."""
        content = self.HEADER + (
            "Card Payment,Current,2024-05-03 07:39:36,2024-05-04 10:00:00,"
            "Coffee Place,-19.50,0.00,CHF,Completed,480.50\n"
            "Card Payment,Current,2024-05-05 08:00:00,2024-05-06 10:00:00,"
            "Bakery,-3.50,0.00,CHF,Pending,477.00\n"
        )
        entries = self._extract(importer, content)

        assert len(entries) == 1
        assert entries[0].meta["stable_id"] == (
            "rev:chf-main:2024-05-03 07:39:36:-19.50CHF:0"
        )
