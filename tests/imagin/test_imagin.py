"""Tests for the imaginBank importer."""

import os
import tempfile
import warnings
from datetime import date

import pytest
from beancount.core import amount, data
from beancount.core.number import D

from beancount_importers.importers.imagin import Importer

ACCOUNT_HEADER = "IBAN;Available balance;Period\n"
ACCOUNT_LINE = "ES9121000418450200051332;2.643,27;01/01/2025 - 30/06/2025\n"
TRANSACTIONS_HEADER = "Concept;Date;Amount;Available balance\n"


def write_csv(content: str) -> str:
    """Write CSV content to a temporary file and return its path."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".csv", delete=False, encoding="utf-8", prefix="Imagin_"
    ) as f:
        f.write(content)
        return f.name


class TestImaginImporter:
    """Tests for the imaginBank CSV importer."""

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create an importer instance."""
        return Importer(r"Imagin.*\.csv$", "Assets:Imagin:Checking")

    @pytest.fixture  # type: ignore[misc]
    def sample_csv_file(self) -> str:
        """Get the path to the synthetic sample CSV file."""
        csv_path = "tests/imagin/Imagin_Sample.csv"
        if not os.path.exists(csv_path):
            pytest.skip(f"Sample CSV file not found: {csv_path}")
        return csv_path

    def test_importer_initialization(self, importer: Importer) -> None:
        """Test importer initialization."""
        assert importer._filepattern == r"Imagin.*\.csv$"
        assert importer._account == "Assets:Imagin:Checking"

    def test_identify_file_pattern(self, importer: Importer) -> None:
        """Test file identification."""
        assert importer.identify("Imagin_Sample.csv") is True
        assert importer.identify("2026-11-25-ImaginBank_Transactions.csv") is True
        assert importer.identify("imagin_sample.csv") is False
        assert importer.identify("other_bank.csv") is False
        assert importer.identify("Imagin_Sample.txt") is False

    def test_name(self, importer: Importer) -> None:
        """Test importer name."""
        assert "Assets:Imagin:Checking" in importer.name()

    def test_account(self, importer: Importer) -> None:
        """Test account method."""
        assert importer.account("any_file.csv") == "Assets:Imagin:Checking"

    def test_extract_counts_and_order(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Six transactions plus one balance, emitted oldest-first."""
        entries = importer.extract(sample_csv_file, [])

        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        balances = [e for e in entries if isinstance(e, data.Balance)]
        assert len(transactions) == 6
        assert len(balances) == 1

        # The newest-first export is emitted in chronological order.
        dates = [t.date for t in transactions]
        assert dates == sorted(dates)
        assert dates[0] == date(2025, 1, 5)
        assert dates[-1] == date(2025, 6, 2)

    def test_extract_credit_transaction(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """A credit row parses the Spanish thousands separator."""
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        salary = next(t for t in transactions if "NOMINA" in (t.narration or ""))
        assert salary.date == date(2025, 1, 5)
        assert salary.payee == ""
        assert len(salary.postings) == 1
        assert salary.postings[0].account == "Assets:Imagin:Checking"
        assert salary.postings[0].units == amount.Amount(D("1500.00"), "EUR")

    def test_extract_debit_transaction(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """A debit row keeps its sign."""
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        grocery = next(t for t in transactions if "SUPERMERCADO" in (t.narration or ""))
        assert grocery.date == date(2025, 2, 10)
        assert grocery.postings[0].units == amount.Amount(D("-45.67"), "EUR")

    def test_extract_balance_assertion(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """The account line drives a balance the day after the period end."""
        entries = importer.extract(sample_csv_file, [])
        balances = [e for e in entries if isinstance(e, data.Balance)]

        assert len(balances) == 1
        balance = balances[0]
        assert balance.date == date(2025, 6, 3)
        assert balance.account == "Assets:Imagin:Checking"
        assert balance.amount == amount.Amount(D("2643.27"), "EUR")

    def test_narration_map_functionality(self, sample_csv_file: str) -> None:
        """The narration map rewrites payee and narration on regex match."""
        importer = Importer(
            r"Imagin.*\.csv$",
            "Assets:Imagin:Checking",
            narration_map={"NOMINA": ("Test Employer", "Salary")},
        )
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        salary = next(t for t in transactions if t.narration == "Salary")
        assert salary.payee == "Test Employer"

        unmatched = [t for t in transactions if t.payee == ""]
        assert len(unmatched) == 5
        for t in unmatched:
            assert t.narration in {
                "FARMACIA EJEMPLO",
                "TRANSFERENCIA RECIBIDA",
                "CAFETERIA EJEMPLO",
                "SUPERMERCADO EJEMPLO",
            }

    def test_extract_metadata(self, importer: Importer, sample_csv_file: str) -> None:
        """Filename and lineno metadata are present."""
        entries = importer.extract(sample_csv_file, [])
        for entry in entries:
            assert entry.meta["filename"] == sample_csv_file
            assert "lineno" in entry.meta

    def test_extract_nonexistent_file(self, importer: Importer) -> None:
        """Extraction from a nonexistent file raises."""
        with pytest.raises(FileNotFoundError):
            importer.extract("nonexistent.csv", [])

    def test_extract_empty_file(self, importer: Importer) -> None:
        """A fully empty file yields no entries."""
        path = write_csv("")
        try:
            assert importer.extract(path, []) == []
        finally:
            os.unlink(path)

    def test_extract_header_only_file(self, importer: Importer) -> None:
        """Headers plus account line but no rows still yield the balance."""
        path = write_csv(ACCOUNT_HEADER + ACCOUNT_LINE + TRANSACTIONS_HEADER)
        try:
            entries = importer.extract(path, [])
        finally:
            os.unlink(path)
        assert len(entries) == 1
        assert isinstance(entries[0], data.Balance)

    def test_extract_rejects_wrong_account_header(self, importer: Importer) -> None:
        """A drifted account header fails loudly."""
        path = write_csv(
            "IBAN;Saldo disponible;Periodo\n" + ACCOUNT_LINE + TRANSACTIONS_HEADER
        )
        try:
            with pytest.raises(ValueError, match="account header"):
                importer.extract(path, [])
        finally:
            os.unlink(path)

    def test_extract_rejects_wrong_transactions_header(
        self, importer: Importer
    ) -> None:
        """A drifted or reordered transactions header fails loudly."""
        path = write_csv(
            ACCOUNT_HEADER
            + ACCOUNT_LINE
            + "Date;Concept;Amount;Available balance\n"
            + "FARMACIA EJEMPLO;02/06/2025;-4,06EUR;2.643,27EUR\n"
        )
        try:
            with pytest.raises(ValueError, match="transactions header"):
                importer.extract(path, [])
        finally:
            os.unlink(path)

    def test_extract_invalid_row_warns_and_continues(self, importer: Importer) -> None:
        """A malformed row warns and is skipped; the rest still parse."""
        path = write_csv(
            ACCOUNT_HEADER
            + ACCOUNT_LINE
            + TRANSACTIONS_HEADER
            + "BROKEN ROW;not-a-date;-4,06EUR;2.643,27EUR\n"
            + "FARMACIA EJEMPLO;02/06/2025;-4,06EUR;2.643,27EUR\n"
        )
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                entries = importer.extract(path, [])
        finally:
            os.unlink(path)

        # Two warnings: the skipped row itself, and the balance anchor
        # falling back to the header because the newest row is unparsable.
        assert len(caught) == 2
        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert len(transactions) == 1
        balances = [e for e in entries if isinstance(e, data.Balance)]
        assert balances[0].date == date(2025, 7, 1)
        assert balances[0].amount == amount.Amount(D("2643.27"), "EUR")
        assert transactions[0].date == date(2025, 6, 2)


class TestImaginStableId:
    """Stable import IDs and raw provenance on imagin entries.

    The export carries no bank reference column, so the recipe is the
    positional content one: ``imagin:<token>:<date>:<signed amount><ccy>:<occ>``
    with the occurrence index counted from the file's stable end. The export
    is newest-first (rows are prepended at the top), so the stable end is the
    bottom (oldest) end. The token defaults to the last four characters of
    the export's own IBAN, never a beancount account name.
    """

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create an importer with a narration map that rewrites the text."""
        return Importer(
            r"Imagin.*\.csv$",
            "Assets:Imagin:Checking",
            narration_map={"NOMINA": ("Test Employer", "Salary")},
        )

    @pytest.fixture  # type: ignore[misc]
    def sample_csv_file(self) -> str:
        """Get the path to the synthetic sample CSV file."""
        csv_path = "tests/imagin/Imagin_Sample.csv"
        if not os.path.exists(csv_path):
            pytest.skip(f"Sample CSV file not found: {csv_path}")
        return csv_path

    def test_stable_id_content_recipe_with_iban_token(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """imagin:<token>:<date>:<signed amount><ccy>:<occ>."""
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        salary = next(t for t in transactions if t.narration == "Salary")
        assert salary.meta["stable_id"] == "imagin:1332:2025-01-05:1500.00EUR:0"

    def test_duplicate_rows_count_occurrence_from_stable_end(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Identical rows are disambiguated bottom-up (oldest gets 0)."""
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        cafeterias = [
            t for t in transactions if t.meta["raw_desc"] == "CAFETERIA EJEMPLO"
        ]
        assert len(cafeterias) == 2
        # Output is chronological; the older duplicate sits lower in the
        # newest-first file, i.e. closer to the stable end, so it gets 0.
        assert [t.meta["stable_id"] for t in cafeterias] == [
            "imagin:1332:2025-03-15:-3.50EUR:0",
            "imagin:1332:2025-03-15:-3.50EUR:1",
        ]

    def test_raw_desc_is_the_pre_map_concept(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """The narration map rewrites narration, never the provenance."""
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        salary = next(t for t in transactions if t.narration == "Salary")
        assert salary.meta["raw_desc"] == "NOMINA EMPRESA EJEMPLO"

    def test_stable_ids_unique_and_nonempty(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Every transaction carries a unique, non-empty stable_id."""
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert len(transactions) > 0

        ids = [t.meta["stable_id"] for t in transactions]
        assert all(isinstance(i, str) and i for i in ids)
        assert len(ids) == len(set(ids))
        assert all("raw_desc" in t.meta for t in transactions)

    def test_stable_token_constructor_override(self, sample_csv_file: str) -> None:
        """An explicit stable_token wins over the IBAN-derived default."""
        importer = Importer(
            r"Imagin.*\.csv$",
            "Assets:Imagin:Checking",
            stable_token="mytoken",
        )
        entries = importer.extract(sample_csv_file, [])
        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert all(
            str(t.meta["stable_id"]).startswith("imagin:mytoken:") for t in transactions
        )

    def test_degenerate_iban_without_token_is_refused(self) -> None:
        """No usable IBAN and no stable_token must fail, not collide."""
        importer = Importer(r"Imagin.*\.csv$", "Assets:Imagin:Checking")
        path = write_csv(
            ACCOUNT_HEADER
            + ";2.643,27;01/01/2025 - 30/06/2025\n"
            + TRANSACTIONS_HEADER
            + "FARMACIA EJEMPLO;02/06/2025;-4,06EUR;2.643,27EUR\n"
        )
        try:
            with pytest.raises(ValueError, match="stable"):
                importer.extract(path, [])
        finally:
            os.unlink(path)


class TestImaginRetroactiveBalance:
    """Retroactive exports must not assert the header balance (issue #24).

    The account header's Available balance is the balance at export time;
    for a past period the anchor is the newest data row's running balance,
    asserted the day after that row.
    """

    RETRO_CSV = (
        "IBAN;Available balance;Period\n"
        "ES9121000418450200051332;9.999,99;01/01/2024 - 31/12/2024\n"
        "Concept;Date;Amount;Available balance\n"
        "TRANSFERENCIA;27/12/2024;-100,00EUR;29,67EUR\n"
        "SUPERMERCADO EJEMPLO;04/01/2024;-35,45EUR;129,67EUR\n"
    )

    def test_retroactive_export_uses_newest_row_balance(self) -> None:
        """Balance comes from the newest row, dated the day after it."""
        importer = Importer(r"Imagin.*\.csv$", "Assets:Imagin:Checking")
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(self.RETRO_CSV)
            temp_file = f.name
        try:
            entries = importer.extract(temp_file, [])
            balances = [e for e in entries if isinstance(e, data.Balance)]
            assert len(balances) == 1
            assert balances[0].date == date(2024, 12, 28)
            assert balances[0].amount == amount.Amount(D("29.67"), "EUR")
        finally:
            os.unlink(temp_file)
