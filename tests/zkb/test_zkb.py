"""Tests for the ZKB importer."""

import os
import tempfile
import warnings
from datetime import date

import pytest
from beancount.core import amount, data
from beancount.core.number import D

from beancount_importers.importers.zkb import ZkbCSVImporter


class TestZkbCSVImporter:
    """Tests for the ZKB CSV importer covering all transaction types."""

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> ZkbCSVImporter:
        """Create an importer instance."""
        return ZkbCSVImporter(r"ZKB.*\.csv$", "Assets:ZKB:Checking")

    @pytest.fixture  # type: ignore[misc]
    def sample_csv_file(self) -> str:
        """Get the path to the simplified sample CSV file."""
        csv_path = "tests/zkb/ZKB_Sample.csv"
        if not os.path.exists(csv_path):
            pytest.skip(f"Sample CSV file not found: {csv_path}")
        return csv_path

    def test_importer_initialization(self, importer: ZkbCSVImporter) -> None:
        """Test importer initialization."""
        assert importer._filepattern == r"ZKB.*\.csv$"
        assert importer._account == "Assets:ZKB:Checking"

    def test_identify_file_pattern(self, importer: ZkbCSVImporter) -> None:
        """Test file identification."""
        assert importer.identify("ZKB_Transactions.csv") is True
        assert importer.identify("2024-12-31-ZKB_Transactions.csv") is True
        assert importer.identify("zkb_transactions.csv") is False
        assert importer.identify("other_bank.csv") is False
        assert importer.identify("ZKB.txt") is False

    def test_name(self, importer: ZkbCSVImporter) -> None:
        """Test importer name."""
        assert "Assets:ZKB:Checking" in importer.name()

    def test_account(self, importer: ZkbCSVImporter) -> None:
        """Test account method."""
        assert importer.account("any_file.csv") == "Assets:ZKB:Checking"

    def test_extract_all_transaction_types(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """Test that all transaction types are extracted correctly."""
        entries = importer.extract(sample_csv_file, [])

        # Should extract 7 transactions
        assert len(entries) == 7

        # All entries should be transactions
        assert all(isinstance(entry, data.Transaction) for entry in entries)

    def test_extract_credit_transaction(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """Test credit (deposit) transaction."""
        entries = importer.extract(sample_csv_file, [])

        credit_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and "Credit salary" in entry.narration
            ):
                credit_entry = entry
                break

        assert credit_entry is not None
        assert credit_entry.date == date(2024, 1, 1)
        assert credit_entry.payee == ""
        assert credit_entry.narration is not None
        assert "Credit salary" in credit_entry.narration
        assert credit_entry.flag == "*"
        assert len(credit_entry.postings) == 1
        assert credit_entry.postings[0].account == "Assets:ZKB:Checking"
        assert credit_entry.postings[0].units == amount.Amount(D("5000.00"), "CHF")

    def test_extract_debit_transaction(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """Test debit (withdrawal) transaction."""
        entries = importer.extract(sample_csv_file, [])

        debit_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.date == date(2024, 1, 5)
                and entry.narration is not None
                and "Debit TWINT" in entry.narration
            ):
                debit_entry = entry
                break

        assert debit_entry is not None
        assert debit_entry.date == date(2024, 1, 5)
        assert debit_entry.payee == ""
        assert debit_entry.narration is not None
        assert "Debit TWINT" in debit_entry.narration
        assert len(debit_entry.postings) == 1
        assert debit_entry.postings[0].account == "Assets:ZKB:Checking"
        assert debit_entry.postings[0].units == amount.Amount(D("-25.50"), "CHF")

    def test_extract_transaction_types(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """Test various transaction types."""
        entries = importer.extract(sample_csv_file, [])

        narrations = {
            entry.narration
            for entry in entries
            if isinstance(entry, data.Transaction) and entry.narration is not None
        }

        # Check for different transaction types in narration (booking_text)
        # Note: With narration_map, booking_text becomes narration
        # for unmatched transactions, payee defaults to ""
        assert any("Credit salary" in n for n in narrations)
        assert any("Debit TWINT" in n for n in narrations)
        assert any("Debit eBill" in n for n in narrations)
        assert any("Debit Mobile Banking" in n for n in narrations)
        assert any("Purchase ZKB Visa" in n for n in narrations)
        assert any("Debit Standing order" in n for n in narrations)
        assert any("Credit TWINT" in n for n in narrations)

    def test_extract_zkb_reference_metadata(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """Test that ZKB reference is stored in metadata."""
        entries = importer.extract(sample_csv_file, [])

        # Find an entry with ZKB reference in posting metadata
        # In beancount, Posting is a namedtuple with metadata as the 6th field
        for entry in entries:
            if isinstance(entry, data.Transaction):
                for posting in entry.postings:
                    # Access metadata - 6th field of Posting
                    posting_meta = posting.meta if hasattr(posting, "meta") else None
                    if posting_meta and isinstance(posting_meta, dict):
                        if "zkb_reference" in posting_meta:
                            assert posting_meta["zkb_reference"] in [
                                "Z001",
                                "L001",
                                "Z002",
                                "Z003",
                                "L002",
                                "Z004",
                                "L003",
                            ]
                            return
        pytest.fail("No entry found with zkb_reference metadata")

    def test_extract_metadata(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """Test that metadata is properly set."""
        entries = importer.extract(sample_csv_file, [])

        for entry in entries:
            assert entry.meta["filename"] == sample_csv_file
            assert "lineno" in entry.meta

    def test_extract_with_existing_entries(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """Test extraction with existing entries."""
        existing_entries: data.Entries = [
            data.Transaction(
                data.new_metadata("existing.beancount", 1),
                date(2024, 1, 1),
                "",
                "Existing Payee",
                "Existing transaction",
                data.EMPTY_SET,
                data.EMPTY_SET,
                [],
            )
        ]

        entries = importer.extract(sample_csv_file, existing_entries)

        # Should return only new entries, not existing ones
        assert len(entries) > 0
        assert all(
            not isinstance(entry, data.Transaction)
            or entry.narration != "Existing transaction"
            for entry in entries
        )

    def test_extract_nonexistent_file(self, importer: ZkbCSVImporter) -> None:
        """Test extraction from nonexistent file."""
        with pytest.raises(FileNotFoundError):
            importer.extract("nonexistent.csv", [])

    def test_extract_empty_csv_file(self, importer: ZkbCSVImporter) -> None:
        """Test extraction from empty CSV file."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                '"Date";"Booking text";"ZKB reference";"Reference number";'
                '"Debit CHF";"Credit CHF";"Value date";"Balance CHF"\n'
            )
            temp_file = f.name

        try:
            entries = importer.extract(temp_file, [])
            # Should return empty list for file with only header
            assert len(entries) == 0
        finally:
            os.unlink(temp_file)

    def test_extract_skip_rows_without_amount(self, importer: ZkbCSVImporter) -> None:
        """Test that rows without Debit or Credit are skipped."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                '"Date";"Booking text";"ZKB reference";"Reference number";'
                '"Debit CHF";"Credit CHF";"Value date";"Balance CHF"\n'
            )
            f.write('"01.01.2024";"Test";"Z001";"";"";"";"01.01.2024";"1000.00"\n')
            f.write('"02.01.2024";"Test";"Z002";"";"100.00";"";"02.01.2024";"900.00"\n')
            temp_file = f.name

        try:
            entries = importer.extract(temp_file, [])
            # Should only extract the row with amount
            assert len(entries) == 1
            assert entries[0].date == date(2024, 1, 2)
        finally:
            os.unlink(temp_file)

    def test_extract_invalid_date(self, importer: ZkbCSVImporter) -> None:
        """Test extraction with invalid date."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                '"Date";"Booking text";"ZKB reference";"Reference number";'
                '"Debit CHF";"Credit CHF";"Value date";"Balance CHF"\n'
            )
            f.write(
                '"invalid-date";"Test";"Z001";"";"100.00";"";"01.01.2024";"1000.00"\n'
            )
            temp_file = f.name

        try:
            with warnings.catch_warnings(record=True):
                warnings.simplefilter("always")
                entries = importer.extract(temp_file, [])
                # Should handle invalid date gracefully
                assert isinstance(entries, list)
        finally:
            os.unlink(temp_file)

    def test_extract_date_format(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """Test that dates are parsed correctly from DD.MM.YYYY format."""
        entries = importer.extract(sample_csv_file, [])

        # Check all dates are parsed correctly
        for entry in entries:
            assert isinstance(entry, data.Transaction)
            assert entry.date.year == 2024
            assert entry.date.month in [1]  # All in January
            assert entry.date.day in [1, 5, 10, 15, 20, 25, 30]

    def test_narration_map_functionality(self, sample_csv_file: str) -> None:
        """Test narration_map functionality with pattern matching."""
        narration_map = {
            "TWINT": ("TWINT", "Mobile Payment"),
            "eBill": ("Utility Company", "Utilities"),
            "Purchase ZKB Visa": ("Store", "Shopping"),
        }
        importer = ZkbCSVImporter(
            r"ZKB.*\.csv$", "Assets:ZKB:Checking", narration_map=narration_map
        )

        entries = importer.extract(sample_csv_file, [])

        # Filter to transactions only
        transactions = [
            entry for entry in entries if isinstance(entry, data.Transaction)
        ]

        # Count transactions matching each pattern
        twint_transactions = [
            t
            for t in transactions
            if t.payee == "TWINT" and t.narration == "Mobile Payment"
        ]
        ebill_transactions = [
            t
            for t in transactions
            if t.payee == "Utility Company" and t.narration == "Utilities"
        ]
        purchase_transactions = [
            t for t in transactions if t.payee == "Store" and t.narration == "Shopping"
        ]

        # Verify expected counts
        # TWINT appears twice: "Debit TWINT" and "Credit TWINT"
        assert len(twint_transactions) == 2, (
            f"Expected 2 TWINT transactions, got {len(twint_transactions)}"
        )
        # eBill appears once: "Debit eBill"
        assert len(ebill_transactions) == 1, (
            f"Expected 1 eBill transaction, got {len(ebill_transactions)}"
        )
        # Purchase ZKB Visa appears once
        assert len(purchase_transactions) == 1, (
            f"Expected 1 Purchase transaction, got {len(purchase_transactions)}"
        )

        # Verify that all matched transactions have correct payee and narration
        for transaction in twint_transactions:
            assert transaction.payee == "TWINT"
            assert transaction.narration == "Mobile Payment"

        for transaction in ebill_transactions:
            assert transaction.payee == "Utility Company"
            assert transaction.narration == "Utilities"

        for transaction in purchase_transactions:
            assert transaction.payee == "Store"
            assert transaction.narration == "Shopping"

        # Verify that unmatched transactions use "" as payee
        # and booking_text as narration
        unmatched_transactions = [
            t
            for t in transactions
            if t.payee not in ["TWINT", "Utility Company", "Store"]
        ]
        assert len(unmatched_transactions) > 0
        # Check that unmatched transactions use "" as payee
        # and booking_text in narration (default behavior when no pattern matches)
        for transaction in unmatched_transactions:
            assert transaction.payee == ""
            assert transaction.narration is not None
            # Should contain the booking text in narration
            # (e.g., "Credit salary", "Debit Mobile Banking", etc.)
            assert any(
                keyword in transaction.narration
                for keyword in ["salary", "Mobile Banking", "Standing order"]
            )


class TestZkbStableId:
    """Stable import IDs and raw provenance on ZKB entries (issue #17).

    Recipe: ``zkb:<ZKB reference>`` — the bank's own row reference, never
    the booking text. An amount-carrying row whose reference is empty falls
    back to ``zkb:<date>:<signed amount>:<occ>`` instead of colliding on a
    bare ``zkb:``. Detail sub-rows (empty reference, no amount) produce no
    transaction and no warning.
    """

    ZKB_HEADER = (
        '"Date";"Booking text";"Curr";"Amount details";"ZKB reference";'
        '"Reference number";"Debit CHF";"Credit CHF";"Value date";'
        '"Balance CHF";"Payment purpose";"Details"\n'
    )

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> ZkbCSVImporter:
        """Create an importer with a narration map that rewrites the text."""
        return ZkbCSVImporter(
            r"ZKB.*\.csv$",
            "Assets:ZKB:Checking",
            narration_map={"Credit salary": ("Test Employer", "Salary")},
        )

    @pytest.fixture  # type: ignore[misc]
    def sample_csv_file(self) -> str:
        """Get the path to the sample CSV file."""
        csv_path = "tests/zkb/ZKB_Sample.csv"
        if not os.path.exists(csv_path):
            pytest.skip(f"Sample CSV file not found: {csv_path}")
        return csv_path

    def test_stable_id_is_the_zkb_reference(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """zkb:<ZKB reference>."""
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        salary = next(t for t in transactions if t.narration == "Salary")
        assert salary.meta["stable_id"] == "zkb:Z001"

    def test_raw_desc_is_the_pre_map_booking_text(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """The narration map rewrites narration, never the provenance."""
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        salary = next(t for t in transactions if t.narration == "Salary")
        assert salary.payee == "Test Employer"
        assert salary.meta["raw_desc"] == (
            "Credit salary: Test Employer, Address, City"
        )

    def test_posting_keeps_zkb_reference_metadata(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """The existing zkb_reference posting metadata must remain."""
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        salary = next(t for t in transactions if t.narration == "Salary")
        posting_meta = salary.postings[0].meta
        assert posting_meta is not None
        assert posting_meta["zkb_reference"] == "Z001"

    def test_stable_ids_unique_and_nonempty(
        self, importer: ZkbCSVImporter, sample_csv_file: str
    ) -> None:
        """Every transaction carries a unique, non-empty stable_id."""
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert len(transactions) > 0

        ids = [t.meta["stable_id"] for t in transactions]
        assert all(isinstance(i, str) and i for i in ids)
        assert len(ids) == len(set(ids))
        assert all("raw_desc" in t.meta for t in transactions)

    def test_detail_sub_rows_are_skipped_silently(
        self, importer: ZkbCSVImporter
    ) -> None:
        """Empty-reference, no-amount detail rows yield nothing — quietly."""
        content = self.ZKB_HEADER + (
            '"02.03.2025";"Debit TWINT: Beispiel Laden";"";"";"Z900";"";'
            '"12.00";"";"02.03.2025";"988.00";"";""\n'
            '"";"";"";"";"";"";"";"";"";"";"Detail text of the payment";'
            '"More detail text"\n'
        )
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(content)
            temp_path = f.name
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                entries = importer.extract(temp_path, [])
        finally:
            os.unlink(temp_path)

        assert caught == []
        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert len(transactions) == 1
        assert transactions[0].date == date(2025, 3, 2)

    def test_empty_reference_rows_get_distinct_content_fallback_ids(
        self, importer: ZkbCSVImporter
    ) -> None:
        """Two amount-carrying rows without a reference must not collide."""
        content = self.ZKB_HEADER + (
            '"02.03.2025";"Debit TWINT: Beispiel Laden";"";"";"";"";'
            '"12.00";"";"02.03.2025";"988.00";"";""\n'
            '"02.03.2025";"Debit TWINT: Anderer Laden";"";"";"";"";'
            '"12.00";"";"02.03.2025";"976.00";"";""\n'
        )
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(content)
            temp_path = f.name
        try:
            entries = importer.extract(temp_path, [])
        finally:
            os.unlink(temp_path)

        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert [t.meta["stable_id"] for t in transactions] == [
            "zkb:2025-03-02:-12.00:0",
            "zkb:2025-03-02:-12.00:1",
        ]
