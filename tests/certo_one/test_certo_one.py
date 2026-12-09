"""Tests for the CertoOne importer."""

import os
import tempfile
from collections.abc import Generator
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from beancount.core import amount, data
from beancount.core.number import D

from beancount_importers.importers.certo_one import (
    Importer,
    parse_pdf_to_csv,
    parse_tables,
    statement_pages,
)


class TestCertoOneImporter:
    """Test cases for the CertoOne importer."""

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create a test importer instance."""
        return Importer(r"CertoOne.*\.pdf$", "Assets:CertoOne:Main")

    @pytest.fixture  # type: ignore[misc]
    def sample_pdf_file(self) -> str:
        """Get the path to the sample PDF file."""
        pdf_path = "tests/certo_one/CertoOne_Sample.pdf"
        if not os.path.exists(pdf_path):
            pytest.skip(f"Sample PDF file not found: {pdf_path}")
        return pdf_path

    @pytest.fixture  # type: ignore[misc]
    def csv_cleanup(self, sample_pdf_file: str) -> Generator[None, None, None]:
        """Cleanup fixture for CSV files created by tests."""
        csv_file = Path(sample_pdf_file).with_suffix(".csv")

        # Clean up any existing CSV file before test
        if csv_file.exists():
            csv_file.unlink()

        yield  # Run the test

        # Clean up CSV file after test
        if csv_file.exists():
            csv_file.unlink()

    def test_importer_initialization(self, importer: Importer) -> None:
        """Test importer initialization."""
        assert importer._filepattern == r"CertoOne.*\.pdf$"
        assert importer._account == "Assets:CertoOne:Main"
        assert importer.currency == "CHF"

    def test_identify_file_pattern(self, importer: Importer) -> None:
        """Test file identification."""
        assert importer.identify("CertoOne_Statement_2024.pdf") is True
        assert importer.identify("2024-12-31-CertoOne_Statement.pdf") is True
        assert importer.identify("certo_one_statement.pdf") is False
        assert importer.identify("other_bank.pdf") is False
        assert importer.identify("CertoOne.txt") is False
        assert importer.identify("statement.pdf") is False

    def test_identify_with_filememo_object(self, importer: Importer) -> None:
        """Test file identification with _FileMemo-like objects."""

        # Mock different types of _FileMemo-like objects
        class MockFileMemo1:
            def __init__(self, filepath: str):
                self.filepath = filepath

        class MockFileMemo2:
            def __init__(self, name: str):
                self.name = name

        class MockFileMemo3:
            def __init__(self, filename: str):
                self.filename = filename

        # Test with different _FileMemo-like objects
        assert importer.identify(MockFileMemo1("CertoOne_Statement_2024.pdf")) is True
        assert (
            importer.identify(MockFileMemo2("2024-12-31-CertoOne_Statement.pdf"))
            is True
        )
        assert importer.identify(MockFileMemo3("certo_one_statement.pdf")) is False
        assert importer.identify(MockFileMemo1("other_bank.pdf")) is False

    def test_extract_with_filememo_object(
        self, importer: Importer, sample_pdf_file: str, csv_cleanup: None
    ) -> None:
        """Test extraction with _FileMemo-like objects."""

        # Mock different types of _FileMemo-like objects
        class MockFileMemo1:
            def __init__(self, filepath: str):
                self.filepath = filepath

        class MockFileMemo2:
            def __init__(self, name: str):
                self.name = name

        class MockFileMemo3:
            def __init__(self, filename: str):
                self.filename = filename

        # Test extraction with different _FileMemo-like objects
        entries1 = importer.extract(MockFileMemo1(sample_pdf_file), [])
        entries2 = importer.extract(MockFileMemo2(sample_pdf_file), [])
        entries3 = importer.extract(MockFileMemo3(sample_pdf_file), [])

        # All should produce the same number of entries
        assert len(entries1) == len(entries2) == len(entries3)
        assert len(entries1) > 0  # Should have some entries

        # Test with existing_entries keyword argument
        entries4 = importer.extract(MockFileMemo1(sample_pdf_file), existing_entries=[])
        assert len(entries4) == len(entries1)

    def test_extract_with_none_existing_entries(
        self, importer: Importer, sample_pdf_file: str, csv_cleanup: None
    ) -> None:
        """Test extraction with None existing_entries."""
        # Test that None existing_entries is handled correctly
        entries = importer.extract(sample_pdf_file, existing_entries=None)
        assert len(entries) > 0

    def test_name(self, importer: Importer) -> None:
        """Test importer name."""
        assert "Assets:CertoOne:Main" in importer.name()

    def test_account(self, importer: Importer) -> None:
        """Test account method."""
        assert importer.account("any_file.pdf") == "Assets:CertoOne:Main"

    def test_extract_basic_transaction(
        self, importer: Importer, sample_pdf_file: str, csv_cleanup: None
    ) -> None:
        """Test extraction of a basic transaction."""
        entries = importer.extract(sample_pdf_file, [])

        assert len(entries) == 21  # 1 Balance + 20 transactions

        # Test first transaction (credit)
        first_transaction = entries[1]  # Skip balance entry
        assert isinstance(first_transaction, data.Transaction)
        assert first_transaction.date == date(2025, 10, 7)
        assert first_transaction.narration == "Ihre Zahlung"
        assert first_transaction.flag == "*"

        # Check posting
        assert len(first_transaction.postings) == 1
        posting = first_transaction.postings[0]
        assert posting.account == "Assets:CertoOne:Main"
        assert posting.units == amount.Amount(D("206.85"), "CHF")

    def test_extract_debit_transaction(
        self, importer: Importer, sample_pdf_file: str, csv_cleanup: None
    ) -> None:
        """Test extraction of a debit transaction."""
        entries = importer.extract(sample_pdf_file, [])

        # Find a debit transaction (negative amount)
        debit_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration == "Interflexio AG Zürich CHE"
            ):
                debit_entry = entry
                break

        assert debit_entry is not None
        assert debit_entry.date == date(2025, 9, 24)
        assert debit_entry.narration == "Interflexio AG Zürich CHE"

        # Check posting for debit transaction
        assert len(debit_entry.postings) == 1
        posting = debit_entry.postings[0]
        assert posting.account == "Assets:CertoOne:Main"
        assert posting.units == amount.Amount(D("-121.58"), "CHF")

    def test_extract_balance_entry(
        self, importer: Importer, sample_pdf_file: str, csv_cleanup: None
    ) -> None:
        """Test extraction of balance entry."""
        entries = importer.extract(sample_pdf_file, [])

        # Find the balance entry
        balance_entry = None
        for entry in entries:
            if isinstance(entry, data.Balance):
                balance_entry = entry
                break

        assert balance_entry is not None
        assert balance_entry.date == date(2025, 10, 24)
        assert balance_entry.account == "Assets:CertoOne:Main"
        assert balance_entry.amount == amount.Amount(D("-540.15"), "CHF")

    def test_extract_special_characters(
        self, importer: Importer, sample_pdf_file: str, csv_cleanup: None
    ) -> None:
        """Test extraction with special characters."""
        entries = importer.extract(sample_pdf_file, [])

        # Find an entry with special characters
        special_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and "ETH-Hö" in entry.narration
            ):
                special_entry = entry
                break

        assert special_entry is not None
        assert special_entry.narration is not None
        assert "ETH-Hö" in special_entry.narration

    def test_extract_foreign_currency(
        self, importer: Importer, sample_pdf_file: str, csv_cleanup: None
    ) -> None:
        """Test extraction of foreign currency transaction."""
        entries = importer.extract(sample_pdf_file, [])

        # Find the foreign currency entry (DNK)
        foreign_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and "DNK" in entry.narration
            ):
                foreign_entry = entry
                break

        assert foreign_entry is not None
        assert foreign_entry.date == date(2025, 10, 17)
        assert foreign_entry.narration is not None
        assert "DNK" in foreign_entry.narration

        # Check that amount is still in CHF
        posting = foreign_entry.postings[0]
        assert posting.units is not None
        assert posting.units.currency == "CHF"

    def test_extract_rounding_correction(
        self, importer: Importer, sample_pdf_file: str, csv_cleanup: None
    ) -> None:
        """Test extraction of rounding correction."""
        entries = importer.extract(sample_pdf_file, [])

        # Find the rounding correction entry
        rounding_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and "Rundungskorrektur" in entry.narration
            ):
                rounding_entry = entry
                break

        assert rounding_entry is not None
        assert rounding_entry.date == date(2025, 10, 23)
        assert rounding_entry.narration == "Rundungskorrektur"

        # Check posting for rounding correction
        posting = rounding_entry.postings[0]
        assert posting.units == amount.Amount(D("-0.02"), "CHF")

    def test_extract_metadata(
        self, importer: Importer, sample_pdf_file: str, csv_cleanup: None
    ) -> None:
        """Test that metadata is properly set."""
        entries = importer.extract(sample_pdf_file, [])

        for entry in entries:
            assert entry.meta["filename"] == sample_pdf_file
            assert entry.meta["lineno"] == 0  # All entries use lineno 0

    def test_extract_with_existing_entries(
        self, importer: Importer, sample_pdf_file: str, csv_cleanup: None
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

        entries = importer.extract(sample_pdf_file, existing_entries)

        # Should return only new entries, not existing ones
        assert len(entries) == 21
        assert all(
            not isinstance(entry, data.Transaction)
            or entry.narration != "Existing transaction"
            for entry in entries
        )

    def test_narration_map_functionality(
        self, sample_pdf_file: str, csv_cleanup: None
    ) -> None:
        """Test narration_map functionality with pattern matching."""
        narration_map = {
            "Coop": ("Coop", "Groceries"),
            "TooGoodToG": ("Too Good To Go", "Restaurant"),
            "Scolarest": ("ETH Mensa", "Lunch"),
        }
        importer = Importer(
            r"CertoOne.*\.pdf$", "Assets:CertoOne:Main", narration_map=narration_map
        )

        entries = importer.extract(sample_pdf_file, [])

        # Filter out balance entries
        transactions = [
            entry for entry in entries if isinstance(entry, data.Transaction)
        ]

        # Count transactions matching each pattern
        coop_transactions = [
            t for t in transactions if t.payee == "Coop" and t.narration == "Groceries"
        ]
        toogoodtog_transactions = [
            t
            for t in transactions
            if t.payee == "Too Good To Go" and t.narration == "Restaurant"
        ]
        scolarest_transactions = [
            t for t in transactions if t.payee == "ETH Mensa" and t.narration == "Lunch"
        ]

        # Verify expected counts
        assert len(coop_transactions) == 8, (
            f"Expected 8 Coop transactions, got {len(coop_transactions)}"
        )
        assert len(toogoodtog_transactions) == 1, (
            f"Expected 1 TooGoodToG transaction, got {len(toogoodtog_transactions)}"
        )
        assert len(scolarest_transactions) == 3, (
            f"Expected 3 Scolarest transactions, got {len(scolarest_transactions)}"
        )

        # Verify that all matched transactions have correct payee and narration
        for transaction in coop_transactions:
            assert transaction.payee == "Coop"
            assert transaction.narration == "Groceries"

        for transaction in toogoodtog_transactions:
            assert transaction.payee == "Too Good To Go"
            assert transaction.narration == "Restaurant"

        for transaction in scolarest_transactions:
            assert transaction.payee == "ETH Mensa"
            assert transaction.narration == "Lunch"


class TestCertoOnePDFParsing:
    """Test PDF parsing functionality."""

    def test_parse_pdf_to_csv(self) -> None:
        """Test PDF to CSV conversion."""
        pdf_file = "tests/certo_one/CertoOne_Sample.pdf"

        if not os.path.exists(pdf_file):
            pytest.skip(f"Sample PDF file not found: {pdf_file}")

        # Use temporary directory for CSV file
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_file = os.path.join(temp_dir, "CertoOne_Sample_Test.csv")

            # Parse PDF to CSV
            parse_pdf_to_csv(pdf_file, csv_file)

            # Check that CSV file was created
            assert os.path.exists(csv_file)

            # Read and validate CSV content
            with open(csv_file) as f:
                lines = f.readlines()

            # Should have header + balance + transactions
            assert len(lines) >= 3
            assert lines[0].strip() == "Date;Amount;Description"

            # Check balance line
            balance_line = lines[1].strip()
            assert "BALANCE" in balance_line
            assert "2025-10-24" in balance_line
            assert "540.15" in balance_line

            # Check transaction lines
            transaction_lines = lines[2:]
            assert len(transaction_lines) > 0

            # Validate format of transaction lines
            for line in transaction_lines:
                parts = line.strip().split(";")
                assert len(parts) == 3
                # Date should be in YYYY-MM-DD format
                assert len(parts[0]) == 10
                assert parts[0].count("-") == 2
                # Amount should be numeric
                try:
                    float(parts[1])
                except ValueError:
                    pytest.fail(f"Invalid amount: {parts[1]}")

    def test_parse_pdf_nonexistent_file(self) -> None:
        """Test PDF parsing with nonexistent file."""
        # Use temporary directory for CSV file
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_file = os.path.join(temp_dir, "Nonexistent_Test.csv")

            with pytest.raises(FileNotFoundError):
                parse_pdf_to_csv("nonexistent.pdf", csv_file)

    def test_parse_pdf_camelot_bbox_error(self) -> None:
        """Test PDF parsing with specific bbox unpacking TypeError."""
        # This test simulates the specific error:
        # "cannot unpack non-iterable NoneType object"
        # from camelot's bbox_from_textlines function

        pdf_path = "tests/certo_one/CertoOne_Sample.pdf"
        if not os.path.exists(pdf_path):
            pytest.skip(f"Sample PDF file not found: {pdf_path}")

        # Create a PDF that might cause the bbox unpacking error
        # by mocking camelot to raise the specific TypeError
        import unittest.mock

        # Patch camelot.read_pdf in the certo_one module
        # to ensure we catch the right location
        with unittest.mock.patch(
            "beancount_importers.importers.certo_one.camelot.read_pdf"
        ) as mock_camelot:
            # Simulate the specific TypeError that occurs in bbox_from_textlines
            mock_camelot.side_effect = TypeError(
                "cannot unpack non-iterable NoneType object"
            )

            # Use temporary directory for CSV file
            with tempfile.TemporaryDirectory() as temp_dir:
                csv_file = os.path.join(temp_dir, "BboxError_Test.csv")

                # A camelot failure is the caller's to see, not ours to retry
                # with a different page range
                with pytest.raises(
                    TypeError, match="cannot unpack non-iterable NoneType object"
                ):
                    parse_pdf_to_csv(pdf_path, csv_file)

    def test_parse_pdf_without_statement_page(self) -> None:
        """Test PDF parsing of a PDF that holds no statement page."""
        # A single blank page: no transaction header, no closing balance. Report
        # the layout rather than write a CSV the importer cannot read.
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_pdf = os.path.join(temp_dir, "temp.pdf")

            with open(temp_pdf, "wb") as f:
                # Create a minimal PDF that might trigger the error
                f.write(b"%PDF-1.4\n")
                f.write(b"1 0 obj\n")
                f.write(b"<<\n")
                f.write(b"/Type /Catalog\n")
                f.write(b"/Pages 2 0 R\n")
                f.write(b">>\n")
                f.write(b"endobj\n")
                f.write(b"2 0 obj\n")
                f.write(b"<<\n")
                f.write(b"/Type /Pages\n")
                f.write(b"/Kids [3 0 R]\n")
                f.write(b"/Count 1\n")
                f.write(b">>\n")
                f.write(b"endobj\n")
                f.write(b"3 0 obj\n")
                f.write(b"<<\n")
                f.write(b"/Type /Page\n")
                f.write(b"/Parent 2 0 R\n")
                f.write(b"/MediaBox [0 0 612 792]\n")
                f.write(b">>\n")
                f.write(b"endobj\n")
                f.write(b"xref\n")
                f.write(b"0 4\n")
                f.write(b"0000000000 65535 f \n")
                f.write(b"0000000009 00000 n \n")
                f.write(b"0000000058 00000 n \n")
                f.write(b"0000000115 00000 n \n")
                f.write(b"trailer\n")
                f.write(b"<<\n")
                f.write(b"/Size 4\n")
                f.write(b"/Root 1 0 R\n")
                f.write(b">>\n")
                f.write(b"startxref\n")
                f.write(b"174\n")
                f.write(b"%%EOF\n")

            csv_file = os.path.join(temp_dir, "NoStatementPage_Test.csv")

            with pytest.raises(ValueError, match="statement layout may have changed"):
                parse_pdf_to_csv(temp_pdf, csv_file)

            assert not os.path.exists(csv_file)

    def test_parse_pdf_invalid_file(self) -> None:
        """Test PDF parsing with invalid file."""
        # Use temporary directory for files
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_pdf = os.path.join(temp_dir, "invalid.pdf")
            csv_file = os.path.join(temp_dir, "Invalid_Test.csv")

            # Create a temporary invalid PDF file
            with open(temp_pdf, "wb") as f:
                f.write(b"Not a PDF file")

            with pytest.raises(
                (FileNotFoundError, ValueError, RuntimeError, Exception)
            ):
                parse_pdf_to_csv(temp_pdf, csv_file)


class TestCertoOneImporterIntegration:
    """Integration tests for the CertoOne importer with real PDF files."""

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create a test importer instance."""
        return Importer(r"CertoOne.*\.pdf$", "Assets:CertoOne:Main")

    def test_extract_from_real_pdf_file(self, importer: Importer) -> None:
        """Test extraction from a real PDF file in the test data."""
        pdf_file = "tests/certo_one/CertoOne_Sample.pdf"
        csv_file = Path(pdf_file).with_suffix(".csv")

        if not os.path.exists(pdf_file):
            pytest.skip(f"Test file {pdf_file} not found")

        # Clean up any existing CSV file first
        if csv_file.exists():
            csv_file.unlink()

        try:
            entries = importer.extract(pdf_file, [])

            # Should extract all transactions from the file
            assert len(entries) > 0

            # Should have one balance entry
            balance_entries = [e for e in entries if isinstance(e, data.Balance)]
            assert len(balance_entries) == 1

            # All other entries should be transactions
            transaction_entries = [
                e for e in entries if isinstance(e, data.Transaction)
            ]
            assert len(transaction_entries) == 20

            # All entries should have the correct account
            for entry in entries:
                if isinstance(entry, data.Balance):
                    assert entry.account == "Assets:CertoOne:Main"
                elif isinstance(entry, data.Transaction):
                    assert any(
                        posting.account == "Assets:CertoOne:Main"
                        for posting in entry.postings
                    )
        finally:
            # Clean up the CSV file after test
            if csv_file.exists():
                csv_file.unlink()

    def test_csv_file_reuse(self, importer: Importer) -> None:
        """Test that CSV file is reused if it already exists."""
        pdf_file = "tests/certo_one/CertoOne_Sample.pdf"

        if not os.path.exists(pdf_file):
            pytest.skip(f"Test file {pdf_file} not found")

        # The importer creates CSV file next to the PDF file
        csv_file = Path(pdf_file).with_suffix(".csv")

        # Clean up any existing CSV file first
        if csv_file.exists():
            csv_file.unlink()

        try:
            # First extraction
            entries1 = importer.extract(pdf_file, [])
            assert len(entries1) > 0

            # Check that CSV file was created
            assert csv_file.exists()

            # Get modification time
            mtime1 = csv_file.stat().st_mtime

            # Second extraction should reuse CSV file
            entries2 = importer.extract(pdf_file, [])
            assert len(entries2) == len(entries1)

            # CSV file should not have been modified
            mtime2 = csv_file.stat().st_mtime
            assert mtime1 == mtime2
        finally:
            # Clean up the CSV file after test
            if csv_file.exists():
                csv_file.unlink()

    def test_compare_with_expected_structure(self, importer: Importer) -> None:
        """Test that extracted entries match expected structure."""
        pdf_file = "tests/certo_one/CertoOne_Sample.pdf"
        csv_file = Path(pdf_file).with_suffix(".csv")

        if not os.path.exists(pdf_file):
            pytest.skip("Test file not found")

        # Clean up any existing CSV file first
        if csv_file.exists():
            csv_file.unlink()

        try:
            # Extract entries from PDF
            entries = importer.extract(pdf_file, [])
            assert len(entries) > 0

            # Basic validation that entries have expected structure
            for entry in entries:
                assert hasattr(entry, "date")
                assert hasattr(entry, "meta")
                assert entry.meta["filename"] == pdf_file

                if isinstance(entry, data.Balance):
                    assert hasattr(entry, "account")
                    assert hasattr(entry, "amount")
                elif isinstance(entry, data.Transaction):
                    assert hasattr(entry, "postings")
                    assert len(entry.postings) >= 1
        finally:
            # Clean up the CSV file after test
            if csv_file.exists():
                csv_file.unlink()


class TestCertoOneImporterEdgeCases:
    """Test edge cases and error handling for the CertoOne importer."""

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create a test importer instance."""
        return Importer(r"CertoOne.*\.pdf$", "Assets:CertoOne:Main")

    def test_extract_nonexistent_file(self, importer: Importer) -> None:
        """Test extraction from nonexistent file."""
        with pytest.raises(FileNotFoundError):
            importer.extract("nonexistent.pdf", [])

    def test_extract_invalid_pdf_file(self, importer: Importer) -> None:
        """Test extraction from invalid PDF file."""
        # Use temporary directory for invalid PDF file
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_pdf = os.path.join(temp_dir, "invalid.pdf")

            # Create a temporary invalid PDF file
            with open(temp_pdf, "wb") as f:
                f.write(b"Not a PDF file")

            with pytest.raises(
                (FileNotFoundError, ValueError, RuntimeError, Exception)
            ):
                importer.extract(temp_pdf, [])

    def test_extract_with_different_file_patterns(self, importer: Importer) -> None:
        """Test extraction with different file patterns."""
        pdf_file = "tests/certo_one/CertoOne_Sample.pdf"
        csv_file = Path(pdf_file).with_suffix(".csv")

        if not os.path.exists(pdf_file):
            pytest.skip(f"Test file {pdf_file} not found")

        # Clean up any existing CSV file first
        if csv_file.exists():
            csv_file.unlink()

        try:
            # Test with different importer patterns
            patterns = [
                r"CertoOne.*\.pdf$",
                r".*CertoOne.*\.pdf$",
                r"CertoOne.*",
            ]

            for pattern in patterns:
                test_importer = Importer(pattern, "Assets:CertoOne:Main")
                entries = test_importer.extract(pdf_file, [])
                assert len(entries) > 0
        finally:
            # Clean up the CSV file after test
            if csv_file.exists():
                csv_file.unlink()

    def test_extract_with_different_accounts(self, importer: Importer) -> None:
        """Test extraction with different account names."""
        pdf_file = "tests/certo_one/CertoOne_Sample.pdf"
        csv_file = Path(pdf_file).with_suffix(".csv")

        if not os.path.exists(pdf_file):
            pytest.skip(f"Test file {pdf_file} not found")

        # Clean up any existing CSV file first
        if csv_file.exists():
            csv_file.unlink()

        try:
            # Test with different account names
            accounts = [
                "Assets:CertoOne:Main",
                "Assets:CertoOne:Checking",
                "Assets:CertoOne",
            ]

            for account in accounts:
                test_importer = Importer(r"CertoOne.*\.pdf$", account)
                entries = test_importer.extract(pdf_file, [])

                # Check that all entries use the correct account
                for entry in entries:
                    if isinstance(entry, data.Balance):
                        assert entry.account == account
                    elif isinstance(entry, data.Transaction):
                        assert all(
                            posting.account == account for posting in entry.postings
                        )
        finally:
            # Clean up the CSV file after test
            if csv_file.exists():
                csv_file.unlink()


class TestCertoOneTableDispatch:
    """Test the table dispatch on hand-built, camelot-shaped frames.

    Cembra varies the statement trailer from month to month, so the shapes that
    reach ``parse_tables`` are not all transaction tables. Building the frames
    here instead of committing a statement PDF keeps real account data out of
    the repository and makes a layout easy to add.
    """

    @staticmethod
    def table(rows: list[list[str]]) -> Any:
        """Wrap rows in the only thing the parser reads off a camelot table."""

        class FakeTable:
            def __init__(self, df: pd.DataFrame) -> None:
                self.df = df

        return FakeTable(pd.DataFrame(rows, dtype=str))

    # Page 2: the transaction table, five columns because the purchase date of
    # a card transaction sits in its own column.
    TRANSACTION_ROWS = [
        ["", "", "Verbucht am Beschreibung", "Gutschrift CHF", "Belastung CHF"],
        ["", "30.07.2026", "Ihre Zahlung", "1'716.50", ""],
        ["06.08.2026", "07.08.2026", "Example Shop Zürich CHE", "", "27.15"],
        ["", "23.08.2026", "Rundungskorrektur", "", "0.02"],
    ]

    # The closing balance, which lands in a two-column table of its own
    # whenever the transaction table ends on the previous page.
    BALANCE_ROWS = [["Saldo per 23.08.2026 zu unseren Gunsten CHF", "1'234.50"]]

    # The quarterly "Certo! Cashback-Übersicht" page, three columns (#11).
    CASHBACK_ROWS = [
        ["Certo! Cashback-Übersicht", "", ""],
        ["Gesammelter Cashback im aktuellen Quartal:", "CHF 10.00", ""],
        ["Zeitraum:", "24.06.2026 - 23.08.2026", ""],
        ["Nächste Gutschrift am:", "23.10.2026", ""],
        ["Händler:in\nCashback %", "", "CHF"],
        ["Example Shop\n 1.00%", "", "2.50"],
        ["Partner-Angebote", "", "0.00"],
        ["Gesamtbetrag", "", "10.00"],
    ]

    def test_parse_tables_transactions_and_balance(self) -> None:
        """Transactions and the standalone balance table are both picked up."""
        transactions, balance_date, balance_amount = parse_tables(
            [self.table(self.TRANSACTION_ROWS), self.table(self.BALANCE_ROWS)]
        )

        assert transactions == [
            [date(2026, 7, 30), D("1716.50"), "Ihre Zahlung"],
            [date(2026, 8, 7), D("-27.15"), "Example Shop Zürich CHE"],
            [date(2026, 8, 23), D("-0.02"), "Rundungskorrektur"],
        ]
        # Cembra states the balance at end of day, beancount asserts it at the
        # start of the next one.
        assert balance_date == date(2026, 8, 24)
        assert balance_amount == D("1234.50")

    def test_parse_tables_ignores_cashback_summary(self) -> None:
        """A cashback summary page must not break the statement (#11)."""
        transactions, balance_date, balance_amount = parse_tables(
            [
                self.table(self.TRANSACTION_ROWS),
                self.table(self.BALANCE_ROWS),
                self.table(self.CASHBACK_ROWS),
            ]
        )

        assert len(transactions) == 3
        assert balance_date == date(2026, 8, 24)
        assert balance_amount == D("1234.50")

    def test_parse_tables_ignores_rows_without_an_amount(self) -> None:
        """A dated row with no amount at all is not a transaction."""
        transactions, _, _ = parse_tables(
            [self.table([["", "30.07.2026", "Ihre Zahlung", "", ""]])]
        )

        assert transactions == []

    def test_parse_tables_ignores_unknown_shapes(self) -> None:
        """Any other table shape is skipped rather than guessed at."""
        transactions, balance_date, balance_amount = parse_tables(
            [
                self.table([["Kontonummer: 0000000000"], ["Seite 4/6"]]),
                self.table([["a", "b", "c", "d", "e", "f"]]),
            ]
        )

        assert transactions == []
        assert balance_date is None
        assert balance_amount is None

    def test_parse_tables_balance_inside_transaction_table(self) -> None:
        """On shorter statements the balance is a row of the transaction table."""
        transactions, balance_date, balance_amount = parse_tables(
            [
                self.table(
                    [
                        *self.TRANSACTION_ROWS,
                        [
                            "",
                            "",
                            "Saldo per 23.08.2026 zu unseren Gunsten CHF",
                            "",
                            "1'234.50",
                        ],
                    ]
                )
            ]
        )

        assert len(transactions) == 3
        assert balance_date == date(2026, 8, 24)
        assert balance_amount == D("1234.50")


class TestCertoOneStatementPages:
    """Test which pages of a statement are handed to camelot."""

    @pytest.mark.parametrize(  # type: ignore[misc]
        "pdf_file",
        ["tests/certo_one/CertoOne_Sample.pdf", "tests/certo_one/CertoOne_Sample2.pdf"],
    )
    def test_statement_pages_selects_the_statement_only(self, pdf_file: str) -> None:
        """Page 1 and the trailer pages are left out.

        Page 1 repeats the balance line of the invoice summary, and the trailer
        (payment slip, cashback summary, terms) carries no statement marker at
        all; only pages holding the transaction header or the closing balance
        are scanned.
        """
        if not os.path.exists(pdf_file):
            pytest.skip(f"Sample PDF file not found: {pdf_file}")

        assert statement_pages(pdf_file) == [2]


class TestCertoOneStableId:
    """Stable import IDs and raw provenance on Certo One entries (issue #17).

    Recipe: ``certo:<statement-month>:<date>:<amount>:<occ>``. The statement
    month is derived from the balance date (the cached balance row holds the
    day AFTER the closing day, so the month is that of balance date minus one
    day); ``occ`` is counted within (date, amount) groups in statement order.
    The synthetic BALANCE pseudo-row is a ``data.Balance`` and gets no
    stable_id.

    Statements are parsed through a CSV cache; writing a hand-built synthetic
    cache next to a phantom PDF path keeps real statement data out of the
    repository.
    """

    CACHE_CSV = (
        "Date;Amount;Description\n"
        "2026-08-24;321.05;BALANCE\n"
        "2026-07-30;250.00;Ihre Zahlung\n"
        "2026-08-07;-27.15;Beispiel Laden Zürich CHE\n"
        "2026-08-07;-27.15;Beispiel Laden Zürich CHE\n"
        "2026-08-12;-5.0;Rundungskorrektur\n"
    )

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create an importer with a narration map that rewrites the text."""
        return Importer(
            r"CertoOne.*\.pdf$",
            "Assets:CertoOne:Main",
            narration_map={"Beispiel Laden": ("Beispiel Laden", "Groceries")},
        )

    def _extract(self, importer: Importer, cache_csv: str) -> data.Entries:
        """Extract entries off a hand-written parse cache."""
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_file = Path(temp_dir) / "CertoOne_Test.csv"
            csv_file.write_text(cache_csv, encoding="utf-8")
            pdf_file = Path(temp_dir) / "CertoOne_Test.pdf"
            return importer.extract(str(pdf_file), [])

    def test_stable_id_recipe_with_occurrence_index(self, importer: Importer) -> None:
        """Identical (date, amount) rows get 0-based ordinals in order."""
        entries = self._extract(importer, self.CACHE_CSV)
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        assert [t.meta["stable_id"] for t in transactions] == [
            "certo:2026-08:2026-07-30:250.00:0",
            "certo:2026-08:2026-08-07:-27.15:0",
            "certo:2026-08:2026-08-07:-27.15:1",
            "certo:2026-08:2026-08-12:-5.00:0",
        ]

    def test_cache_without_balance_row_raises(self, importer: Importer) -> None:
        """A cache missing the BALANCE row must not eat the first
        transaction by booking it as the balance."""
        cache_csv = (
            "Date;Amount;Description\n"
            "2026-07-30;250.00;Ihre Zahlung\n"
            "2026-08-07;-27.15;Beispiel Laden Zürich CHE\n"
        )
        with pytest.raises(ValueError, match="BALANCE"):
            self._extract(importer, cache_csv)

    def test_balance_pseudo_row_gets_no_stable_id(self, importer: Importer) -> None:
        """The synthetic BALANCE row is a Balance assertion, not a row."""
        entries = self._extract(importer, self.CACHE_CSV)
        balances = [e for e in entries if isinstance(e, data.Balance)]

        assert len(balances) == 1
        assert "stable_id" not in balances[0].meta

    def test_statement_month_is_the_closing_day_month(self, importer: Importer) -> None:
        """A statement closing on the 31st must not slip into next month.

        The cached balance date is the day AFTER the closing day, so a
        balance row dated on the 1st belongs to the previous month.
        """
        cache_csv = (
            "Date;Amount;Description\n"
            "2026-09-01;100.00;BALANCE\n"
            "2026-08-30;-10.00;Beispiel Laden Zürich CHE\n"
        )
        entries = self._extract(importer, cache_csv)
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        assert len(transactions) == 1
        assert transactions[0].meta["stable_id"] == (
            "certo:2026-08:2026-08-30:-10.00:0"
        )

    def test_raw_desc_is_the_pre_map_description(self, importer: Importer) -> None:
        """The narration map rewrites narration, never the provenance."""
        entries = self._extract(importer, self.CACHE_CSV)
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        groceries = next(t for t in transactions if t.narration == "Groceries")
        assert groceries.payee == "Beispiel Laden"
        assert groceries.meta["raw_desc"] == "Beispiel Laden Zürich CHE"

    def test_stable_ids_unique_and_nonempty(self, importer: Importer) -> None:
        """Every transaction carries a unique, non-empty stable_id."""
        entries = self._extract(importer, self.CACHE_CSV)
        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert len(transactions) == 4

        ids = [t.meta["stable_id"] for t in transactions]
        assert all(isinstance(i, str) and i.startswith("certo:") for i in ids)
        assert len(ids) == len(set(ids))
        assert all("raw_desc" in t.meta for t in transactions)


class TestCertoOneCacheCsvIdentify:
    """A directory of parse-cache CSVs must be identifiable (issue #20).

    Statement PDFs are filed elsewhere long-term; only the cache CSVs
    remain next to the transactions store, so identify() must accept the
    cache basename and extract() must consume the CSV path directly.
    """

    CACHE_CSV = (
        "Date;Amount;Description\n"
        "2026-09-24;100.00;BALANCE\n"
        "2026-09-07;-12.35;Alpha Cafe Zürich CHE\n"
    )

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create an importer with the consumer's PDF file pattern."""
        return Importer("CertoOne_Statement.pdf", "Assets:CertoOne:Main")

    def test_identify_accepts_cache_csv_basename(self, importer: Importer) -> None:
        """The dated cache-CSV naming must be identified."""
        assert importer.identify("2026-09-23-CertoOne_Statement.csv")

    def test_identify_still_accepts_the_pdf(self, importer: Importer) -> None:
        """The PDF pattern keeps matching."""
        assert importer.identify("2026-09-23-CertoOne_Statement.pdf")

    def test_identify_rejects_unrelated_files(self, importer: Importer) -> None:
        """Other CSVs in the tree must not match."""
        assert not importer.identify("2026-09-30-ZKB_Transactions.csv")

    def test_extract_directly_from_cache_csv(self, importer: Importer) -> None:
        """Extraction off the CSV path works without any PDF present."""
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_file = Path(temp_dir) / "2026-09-23-CertoOne_Statement.csv"
            csv_file.write_text(self.CACHE_CSV, encoding="utf-8")
            entries = importer.extract(str(csv_file), [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert len(transactions) == 1
        assert transactions[0].meta["stable_id"] == (
            "certo:2026-09:2026-09-07:-12.35:0"
        )
