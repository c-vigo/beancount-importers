"""Tests for the Mintos importer."""

import hashlib
import os
import tempfile
import warnings
from datetime import date

import pytest
from beancount.core import amount, data
from beancount.core.number import D

from beancount_importers.importers.mintos import Importer


class TestMintosImporter:
    """Tests for the Mintos importer covering all transaction types."""

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create an importer instance."""
        return Importer(
            r"Mintos.*\.csv$",
            "Assets:Mintos:Cash",
            "Assets:Mintos:Loans",
            "Expenses:Mintos:Fees",
            "Income:Mintos:Interest",
            None,
        )

    @pytest.fixture  # type: ignore[misc]
    def importer_with_external(self) -> Importer:
        """Create an importer instance with external account."""
        return Importer(
            r"Mintos.*\.csv$",
            "Assets:Mintos:Cash",
            "Assets:Mintos:Loans",
            "Expenses:Mintos:Fees",
            "Income:Mintos:Interest",
            "Assets:Bank:Checking",
        )

    @pytest.fixture  # type: ignore[misc]
    def sample_csv_file(self) -> str:
        """Get the path to the simplified sample CSV file."""
        csv_path = "tests/mintos/Mintos_Sample.csv"
        if not os.path.exists(csv_path):
            pytest.skip(f"Sample CSV file not found: {csv_path}")
        return csv_path

    def test_importer_initialization(self, importer: Importer) -> None:
        """Test importer initialization."""
        assert importer._filepattern == r"Mintos.*\.csv$"
        assert importer._cash_account == "Assets:Mintos:Cash"
        assert importer._loan_account == "Assets:Mintos:Loans"
        assert importer._fees_account == "Expenses:Mintos:Fees"
        assert importer._pnl_account == "Income:Mintos:Interest"
        assert importer._external_account is None

    def test_importer_with_external_account(
        self, importer_with_external: Importer
    ) -> None:
        """Test importer initialization with external account."""
        assert importer_with_external._external_account == "Assets:Bank:Checking"

    def test_identify_file_pattern(self, importer: Importer) -> None:
        """Test file identification."""
        assert importer.identify("Mintos_Transactions.csv") is True
        assert importer.identify("2024-12-31-Mintos_Transactions.csv") is True
        assert importer.identify("mintos_transactions.csv") is False
        assert importer.identify("other_platform.csv") is False
        assert importer.identify("Mintos.txt") is False

    def test_name(self, importer: Importer) -> None:
        """Test importer name."""
        assert "Assets:Mintos:Cash" in importer.name()

    def test_account(self, importer: Importer) -> None:
        """Test account method."""
        assert importer.account("any_file.csv") == "Assets:Mintos:Cash"

    def test_extract_all_transaction_types(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test that all transaction types are extracted correctly."""
        entries = importer.extract(sample_csv_file, [])

        # Should have entries (deposits create summary entries)
        assert len(entries) > 0

        # Verify we have different transaction types
        narrations = {
            entry.narration for entry in entries if isinstance(entry, data.Transaction)
        }

        assert "Deposit" in narrations
        assert "Withdrawal" in narrations
        assert "Summary" in narrations

    def test_extract_deposit(self, importer: Importer, sample_csv_file: str) -> None:
        """Test deposit transaction."""
        entries = importer.extract(sample_csv_file, [])

        deposit_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and entry.narration == "Deposit"
            ):
                deposit_entry = entry
                break

        assert deposit_entry is not None
        assert deposit_entry.date == date(2024, 1, 1)
        assert deposit_entry.payee == "Mintos"
        assert deposit_entry.flag == "*"
        assert len(deposit_entry.postings) == 1
        assert deposit_entry.postings[0].account == "Assets:Mintos:Cash"
        assert deposit_entry.postings[0].units == amount.Amount(D("500.00"), "EUR")

    def test_extract_deposit_with_external_account(
        self, importer_with_external: Importer, sample_csv_file: str
    ) -> None:
        """Test deposit transaction with external account."""
        entries = importer_with_external.extract(sample_csv_file, [])

        deposit_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and entry.narration == "Deposit"
            ):
                deposit_entry = entry
                break

        assert deposit_entry is not None
        assert len(deposit_entry.postings) == 2
        assert deposit_entry.postings[0].account == "Assets:Mintos:Cash"
        assert deposit_entry.postings[1].account == "Assets:Bank:Checking"
        assert deposit_entry.postings[1].units == amount.Amount(D("-500.00"), "EUR")

    def test_extract_withdrawal(self, importer: Importer, sample_csv_file: str) -> None:
        """Test withdrawal transaction."""
        entries = importer.extract(sample_csv_file, [])

        withdrawal_entry = None
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and entry.narration == "Withdrawal"
            ):
                withdrawal_entry = entry
                break

        assert withdrawal_entry is not None
        assert withdrawal_entry.date == date(2024, 8, 1)
        assert withdrawal_entry.postings[0].account == "Assets:Mintos:Cash"
        assert withdrawal_entry.postings[0].units == amount.Amount(D("-200.00"), "EUR")

    def test_extract_summary_entries(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test that summary entries are created correctly."""
        entries = importer.extract(sample_csv_file, [])

        summary_entries = [
            e
            for e in entries
            if (
                isinstance(e, data.Transaction)
                and e.narration is not None
                and e.narration == "Summary"
            )
        ]

        # Should have summary entries (before deposits/withdrawals)
        assert len(summary_entries) > 0

        # Check that summary entries have multiple postings
        for summary in summary_entries:
            assert len(summary.postings) > 0
            # Should have cash account posting
            assert any(p.account == "Assets:Mintos:Cash" for p in summary.postings)

            # Check metadata
            assert "date" in summary.meta
            assert "document" in summary.meta
            assert summary.meta["source_desc"] == "Summary"

            # Check loans posting has MNTS with price annotation
            loans_posting = next(
                (p for p in summary.postings if p.account == "Assets:Mintos:Loans"),
                None,
            )
            if loans_posting is not None:
                assert loans_posting.units is not None
                assert loans_posting.units.currency == "MNTS"
                assert loans_posting.price is not None
                assert loans_posting.price == amount.Amount(D("1"), "EUR")

    def test_extract_accumulates_interests_and_fees(
        self, importer: Importer, sample_csv_file: str
    ) -> None:
        """Test that interests, dividends, and fees are accumulated."""
        entries = importer.extract(sample_csv_file, [])

        # Find the first summary entry after the deposit
        deposit_found = False
        for entry in entries:
            if (
                isinstance(entry, data.Transaction)
                and entry.narration is not None
                and entry.narration == "Deposit"
            ):
                deposit_found = True
                continue
            if deposit_found and isinstance(entry, data.Transaction):
                if entry.narration == "Summary":
                    # Should have accumulated some interest/dividend
                    # Check that summary entry has postings
                    assert len(entry.postings) > 0
                    break

    def test_extract_metadata(self, importer: Importer, sample_csv_file: str) -> None:
        """Test that metadata is properly set."""
        entries = importer.extract(sample_csv_file, [])

        for entry in entries:
            assert entry.meta["filename"] == sample_csv_file
            assert "lineno" in entry.meta

    def test_extract_with_existing_entries(
        self, importer: Importer, sample_csv_file: str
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

        entries = importer.extract(sample_csv_file, existing_entries)

        # Should return only new entries, not existing ones
        assert len(entries) > 0
        assert all(
            not isinstance(entry, data.Transaction)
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
                "TransactionID,DateInput,Details,Turnover,Balance,Date,Value,Type,Note\n"
            )
            temp_file = f.name

        try:
            entries = importer.extract(temp_file, [])
            # Should return empty list for file with only header
            assert len(entries) == 0
        finally:
            os.unlink(temp_file)

    def test_extract_invalid_description(self, importer: Importer) -> None:
        """Test extraction with invalid transaction description."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                "TransactionID,DateInput,Details,Turnover,Balance,Date,Value,Type,Note\n"
            )
            f.write(
                "1,2024-01-01,invalid transaction type,100.00,100.00,"
                "2024-01-01,100.00,Unknown,Test\n"
            )
            temp_file = f.name

        try:
            with warnings.catch_warnings(record=True) as w:
                warnings.simplefilter("always")
                entries = importer.extract(temp_file, [])
                # Should log warning and skip invalid transaction
                assert len(w) > 0
                # Should return empty list (no valid transactions)
                assert len(entries) == 0
        finally:
            os.unlink(temp_file)

    def test_extract_invalid_date(self, importer: Importer) -> None:
        """Test extraction with invalid date."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                "TransactionID,DateInput,Details,Turnover,Balance,Date,Value,Type,Note\n"
            )
            f.write(
                "1,2024-01-01,deposits,100.00,100.00,invalid-date,100.00,Deposit,Test\n"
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

    def test_build_postings(self, importer: Importer) -> None:
        """Test build_postings method directly."""
        postings = importer.build_postings(D("5.00"), D("10.00"), D("-50.00"))

        assert len(postings) == 4

        # Check accounts
        accounts = {p.account for p in postings}
        assert "Assets:Mintos:Cash" in accounts
        assert "Assets:Mintos:Loans" in accounts
        assert "Expenses:Mintos:Fees" in accounts
        assert "Income:Mintos:Interest" in accounts

        # Check loans posting has MNTS currency and price annotation
        loans_posting = next(
            (p for p in postings if p.account == "Assets:Mintos:Loans"), None
        )
        assert loans_posting is not None
        assert loans_posting.units is not None
        assert loans_posting.units.currency == "MNTS"
        # accumulated_cashflow is -50.00 (investments), so loans should be -50.00 MNTS
        assert loans_posting.units.number is not None
        assert loans_posting.units.number == D("-50.00")
        assert loans_posting.price is not None
        assert loans_posting.price == amount.Amount(D("1"), "EUR")

    def test_build_postings_zero_values(self, importer: Importer) -> None:
        """Test build_postings with zero values."""
        postings = importer.build_postings(D("0"), D("0"), D("0"))

        # Should return empty list when all values are zero
        assert len(postings) == 0

    def test_extract_repurchase_booked_as_principal(self, importer: Importer) -> None:
        """Repurchase-of-small-loan-parts rows reduce the loans leg, not income."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8"
        ) as f:
            f.write(
                "TransactionID,DateInput,Details,Turnover,Balance,Date,Value,Type,Note\n"
            )
            f.write(
                "1,2024-01-01,deposits,300.00,300.00,2024-01-01,300.00,Deposit,Funding\n"
            )
            f.write(
                "2,2024-02-01,loan - interest received,4.00,304.00,"
                "2024-02-01,4.00,Dividend,Interest\n"
            )
            f.write(
                "3,2024-02-10,loan - principal received,20.00,324.00,"
                "2024-02-10,20.00,Sell,Principal\n"
            )
            # Repurchase rows can carry an empty Date field
            f.write(
                "4,2024-02-20,principal received from repurchase of small loan parts,"
                "15.00,339.00,,15.00,Repurchase,Repurchase\n"
            )
            f.write(
                "5,2024-03-01,withdrawal,-100.00,239.00,"
                "2024-03-01,-100.00,Removal,Payout\n"
            )
            temp_file = f.name

        try:
            entries = importer.extract(temp_file, [])
            summaries = [
                e
                for e in entries
                if isinstance(e, data.Transaction) and e.narration == "Summary"
            ]
            assert len(summaries) == 1
            summary = summaries[0]

            income = next(
                (p for p in summary.postings if p.account == "Income:Mintos:Interest"),
                None,
            )
            loans = next(
                p for p in summary.postings if p.account == "Assets:Mintos:Loans"
            )
            cash = next(
                p for p in summary.postings if p.account == "Assets:Mintos:Cash"
            )

            # Income reflects only the interest row, not the repurchase principal
            assert income is not None
            assert income.units == amount.Amount(D("-4.00"), "EUR")

            # Loans leg carries ordinary and repurchase principal alike
            assert loans.units is not None
            assert loans.units.number == D("35.00")
            assert loans.units.currency == "MNTS"

            # Cash total of the summary is unchanged by the reclassification
            assert cash.units == amount.Amount(D("39.00"), "EUR")
        finally:
            os.unlink(temp_file)


class TestMintosStableId:
    """Stable import IDs and raw provenance on Mintos entries (issue #17).

    Deposit/Withdrawal entries carry ``mintos:<their own Transaction ID>``.
    Summary entries aggregate many rows, so they carry ``mintos:<digest>``
    where the digest is the first 12 hex chars of the SHA-1 of the
    ``+``-joined sorted member Transaction IDs.
    """

    # The 2020 export generation spells the id column "Transaction ID"; the
    # 2021+ generations write "TransactionID". Both must parse and both must
    # feed the member ids into the summary digest.
    HEADER_2020 = (
        "Transaction ID,Date Input,Details,Turnover,Balance,Date,Value,Type,Note\n"
    )
    HEADER_2021 = (
        "TransactionID,DateInput,Details,Turnover,Balance,Date,Value,Type,Note\n"
    )

    ROWS = (
        "9001,2025-01-01,Deposits,1000.00,1000.00,2025-01-01,1000.00,"
        "Deposit,Deposit\n"
        "9002,2025-01-10,interest received,7.77,1007.77,2025-01-10,7.77,"
        "Dividend,Interest\n"
        "9003,2025-01-15,loan - investment in loan,-400.00,607.77,2025-01-15,"
        "-400.00,Buy,Investment\n"
        "9004,2025-02-01,withdrawal to bank account,-100.00,507.77,2025-02-01,"
        "-100.00,Removal,Withdrawal\n"
        "9005,2025-02-10,interest received,3.33,511.10,2025-02-10,3.33,"
        "Dividend,Interest\n"
    )

    @pytest.fixture  # type: ignore[misc]
    def importer(self) -> Importer:
        """Create an importer instance."""
        return Importer(
            r"Mintos.*\.csv$",
            "Assets:Mintos:Cash",
            "Assets:Mintos:Loans",
            "Expenses:Mintos:Fees",
            "Income:Mintos:Interest",
            None,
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

    @staticmethod
    def _summary_id(member_ids: list[str]) -> str:
        """Compute the expected summary digest from member Transaction IDs."""
        joined = "+".join(sorted(member_ids)).encode()
        return "mintos:" + hashlib.sha1(joined).hexdigest()[:12]

    def test_deposit_and_withdrawal_carry_their_own_transaction_id(
        self, importer: Importer
    ) -> None:
        """mintos:<Transaction ID> for Deposit and Withdrawal entries."""
        entries = self._extract(importer, self.HEADER_2021 + self.ROWS)
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        deposit = next(t for t in transactions if t.narration == "Deposit")
        withdrawal = next(t for t in transactions if t.narration == "Withdrawal")
        assert deposit.meta["stable_id"] == "mintos:9001"
        assert withdrawal.meta["stable_id"] == "mintos:9004"

    def test_summary_hashes_the_member_transaction_ids(
        self, importer: Importer
    ) -> None:
        """Each summary digests exactly the rows it accumulated."""
        entries = self._extract(importer, self.HEADER_2021 + self.ROWS)
        summaries = [
            e
            for e in entries
            if isinstance(e, data.Transaction) and e.narration == "Summary"
        ]

        assert [s.meta["stable_id"] for s in summaries] == [
            self._summary_id(["9002", "9003"]),
            self._summary_id(["9005"]),
        ]

    def test_both_header_generations_yield_the_same_stable_ids(
        self, importer: Importer
    ) -> None:
        """The id column feeds the digest under either spelling."""
        ids_2020 = [
            e.meta["stable_id"]
            for e in self._extract(importer, self.HEADER_2020 + self.ROWS)
            if isinstance(e, data.Transaction)
        ]
        ids_2021 = [
            e.meta["stable_id"]
            for e in self._extract(importer, self.HEADER_2021 + self.ROWS)
            if isinstance(e, data.Transaction)
        ]

        assert len(ids_2020) == 4
        assert ids_2020 == ids_2021

    def test_raw_desc_provenance(self, importer: Importer) -> None:
        """Deposit/Withdrawal freeze their Details text; summaries say so."""
        entries = self._extract(importer, self.HEADER_2021 + self.ROWS)
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        deposit = next(t for t in transactions if t.narration == "Deposit")
        withdrawal = next(t for t in transactions if t.narration == "Withdrawal")
        summaries = [t for t in transactions if t.narration == "Summary"]

        assert deposit.meta["raw_desc"] == "Deposits"
        assert withdrawal.meta["raw_desc"] == "withdrawal to bank account"
        assert all(s.meta["raw_desc"] == "Summary" for s in summaries)

    def test_empty_id_deposit_rows_get_distinct_content_fallback_ids(
        self, importer: Importer
    ) -> None:
        """Real 2020 exports carry empty Transaction IDs; rows must not
        collide on a bare "mintos:"."""
        content = self.HEADER_2020 + (
            ",2020-03-01,Deposits,100.00,100.00,2020-03-01,100.00,"
            "Deposit,Deposit\n"
            ",2020-03-01,Deposits,100.00,200.00,2020-03-01,100.00,"
            "Deposit,Deposit\n"
        )
        entries = self._extract(importer, content)
        transactions = [e for e in entries if isinstance(e, data.Transaction)]

        assert [t.meta["stable_id"] for t in transactions] == [
            "mintos:2020-03-01:100.00:0",
            "mintos:2020-03-01:100.00:1",
        ]

    def test_summaries_of_all_empty_id_members_do_not_collide(
        self, importer: Importer
    ) -> None:
        """Two summaries whose members all lack ids must stay distinct.

        Without a fallback both would digest the same empty member list
        (or hash_ids would now reject it); the per-row content fallback
        feeds distinct member tokens into each digest.
        """
        content = self.HEADER_2020 + (
            ",2020-03-10,interest received,5.00,105.00,2020-03-10,5.00,"
            "Dividend,Interest\n"
            "9101,2020-04-01,withdrawal to bank account,-50.00,55.00,"
            "2020-04-01,-50.00,Removal,Withdrawal\n"
            ",2020-05-10,interest received,5.00,60.00,2020-05-10,5.00,"
            "Dividend,Interest\n"
            "9102,2020-06-01,withdrawal to bank account,-50.00,10.00,"
            "2020-06-01,-50.00,Removal,Withdrawal\n"
        )
        entries = self._extract(importer, content)
        summaries = [
            e
            for e in entries
            if isinstance(e, data.Transaction) and e.narration == "Summary"
        ]

        assert len(summaries) == 2
        assert [s.meta["stable_id"] for s in summaries] == [
            self._summary_id(["2020-03-10:5.00:0"]),
            self._summary_id(["2020-05-10:5.00:0"]),
        ]
        assert summaries[0].meta["stable_id"] != summaries[1].meta["stable_id"]

    def test_stable_ids_unique_and_nonempty(self, importer: Importer) -> None:
        """Every transaction carries a unique, non-empty stable_id."""
        entries = self._extract(importer, self.HEADER_2021 + self.ROWS)
        transactions = [e for e in entries if isinstance(e, data.Transaction)]
        assert len(transactions) == 4

        ids = [t.meta["stable_id"] for t in transactions]
        assert all(isinstance(i, str) and i.startswith("mintos:") for i in ids)
        assert len(ids) == len(set(ids))
