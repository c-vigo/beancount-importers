# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

### Fixed

- **imagin balance assertions anchor on the newest row** — retroactive-period
  exports carry the export-time balance in their header, which produced wrong
  period-end assertions; the importer now asserts the newest data row's
  running balance the day after that row
  ([#24](https://github.com/c-vigo/beancount-importers/issues/24)).

- **BOM-prefixed finpension exports parse again** — the new header validation
  rejected the real files' UTF-8 BOM; the importer now opens with `utf-8-sig`
  ([#20](https://github.com/c-vigo/beancount-importers/issues/20)).
- **certo_one identifies its parse-cache CSVs** — `identify()` now matches the
  cache variant of a `.pdf` pattern, so statement history remains importable
  once only the caches remain
  ([#20](https://github.com/c-vigo/beancount-importers/issues/20)).

### Added

- **imaginBank CSV importer**
  ([#22](https://github.com/c-vigo/beancount-importers/issues/22)) — parses
  the semicolon-separated statement export (two stacked header lines, both
  validated exactly; `DD/MM/YYYY` dates; Spanish-formatted amounts with a
  currency suffix), emits the newest-first rows chronologically, derives a
  balance assertion from the account line's available balance dated the day
  after the period end, and stamps day-one stable ids
  (`imagin:<token>:<date>:<signed amount><ccy>:<occ>`, occurrence counted
  from the file's stable oldest end, token from the export's IBAN or a
  `stable_token` argument) plus `raw_desc` provenance.

- **Stable import-ID provenance on every extracted entry**
  ([#17](https://github.com/c-vigo/beancount-importers/issues/17)) — each
  transaction now carries a deterministic, description-free `stable_id`
  metadata key (per-importer recipes built from the export's own identifiers,
  timestamps, and amounts, plus an occurrence index where content keys can
  repeat; merged entries compose or hash their member row ids, and rows whose
  export id is empty fall back to a content token instead of colliding) plus
  a `raw_desc` key freezing the pre-rewrite bank text (n26 also freezes
  `raw_payee`), backed by a shared `beancount_importers.stable_id` helper
  module whose normalizers reject unparsable amounts and unknown timestamp
  formats loudly. New optional constructor arguments: `stable_token`
  (revolut) and `expected_first_row`, `min_rows` (finpension).
- **Parser hardening**
  ([#17](https://github.com/c-vigo/beancount-importers/issues/17)) — n26
  validates its pinned header, revolut rejects wrong column counts and
  missing header rows, pads single-digit hours and bare decimals before
  values enter an id and matches the State column case-insensitively, mintos
  accepts both id-column spellings (`Transaction ID` / `TransactionID`),
  finpension gains header-name and column-count validation plus
  first-row/row-count sanity anchors for its cumulative,
  overwritten-in-place export, ibkr validates the structure of its
  headerless Flex CSV on the first data row, certo_one refuses a parse
  cache missing its BALANCE row, and sbb rejects bookable rows with an
  empty order number.
- **`opencv-python-headless` as an explicit runtime dependency** — `camelot`
  imports `cv2` at module load, but `camelot-py` declares opencv only under its
  `cv`/`base` extras, so it had only ever been present in `uv.lock`
  transitively.

### Changed

- **BREAKING: the FinPension importer requires a `portfolio` token**
  ([#17](https://github.com/c-vigo/beancount-importers/issues/17)) — the
  export carries no portfolio column, so without a token every portfolio's
  rows would mint identical stable ids; `extract()` now raises `ValueError`
  unless the importer is constructed with a non-empty `portfolio=` argument.
- **Development environment migrated to vigOS devkit 1.11.1** — a Nix flake +
  `direnv` dev-shell replaces the devcontainer, with flake-generated pre-commit
  hooks, `just` recipes, and GitHub Actions CI (lint, test, commit checks).
- **Dev tooling moved to a PEP 735 dependency group** — `ruff` and `pre-commit`
  are now provided by the dev-shell rather than pinned in the project.
- **CertoOne statement pages are selected by content** — the pages handed to
  `camelot` are those carrying the transaction header or the closing balance,
  instead of a page range derived from the total page count. An unreadable
  layout is now reported: a PDF with no such page raises `ValueError` where it
  used to write a CSV the importer could not read, and a dated row with no
  amount in either column is skipped instead of booked as a zero.

### Removed

- **`.devcontainer/`** — superseded by the flake dev-shell; enter it with
  `direnv allow` or `nix develop`.

### Fixed

- **Mintos repurchase-of-small-loan-parts rows booked as principal** — the
  Summary entry used to credit these rows to the income account; they are
  principal receipts and now reduce the loans leg like other principal rows.
  The cash total of the Summary is unchanged.
- **`import beancount_importers` failing with `ModuleNotFoundError: No module
  named 'cv2'`** — a dependency re-resolution dropped the undeclared transitive
  `opencv-python-headless`, breaking every import of the package.
- **CertoOne statements with a quarterly cashback summary failing to parse**
  ([#11](https://github.com/c-vigo/beancount-importers/issues/11)) — the extra
  page shifted the scanned page range onto the cashback table, whose three
  columns were unpacked as the two-column balance table and raised
  `ValueError: too many values to unpack`. Since the exception escaped
  `extract()`, one such statement aborted the whole reconciler run, not just
  its own file.

### Security
