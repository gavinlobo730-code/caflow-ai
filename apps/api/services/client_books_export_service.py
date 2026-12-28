"""A Partner's export of ONE client's records as a ZIP of CSV files with a manifest (POST-A-205).

WHAT IT IS, AND WHAT IT IS NOT
    "What happens if you shut down?" is the question a firm asks before it moves its practice here, and the honest answer used to be "take the per-report PDFs".
    This is the first part of a real answer: the client's chart of accounts, customers and vendors, every journal entry and line, the sales and purchase
    documents with their lines, the receipts and vendor payments with their allocations and the TDS register, as plain CSV, with a manifest that names every
    file, its row count and its SHA-256, and a trial balance computed FROM THE FILES so the person who receives them can check the books add up without us.
    Slice 2 (17-11-2026) added the registers beside the ledger: fixed assets with their movements, physical verifications and capital work in progress; the
    item master (the service catalogue), godowns, batches, the stock ledger, transfers between registrations that owe a tax invoice, stock counts, landed costs and hand settlements, with a stock position computed from
    the stock ledger file; and the bank's accounts, imported statements and lines, splits, matches, reconciliations and matching rules.
    Slice 3 (18-11-2026) added the records beside the books (cost centres, advances and credits, loans, deposits and related-party loans, FX revaluations, price
    lists, recurring templates, quotations and orders with their lines, delivery and job-work challans with the lots returned, goods receipts, bills of entry and
    post-dated cheques) and, under the GST permission, the registrations, the returns with their JSON, GST challans, GSTR-2B lines and reconciliations, the ITC
    reversal register, reverse-charge documents and the e-invoice and e-way bill records.
    Slice 4 (5-12-2026) added, under the income-tax permission, the returns of income with their saved versions, the tax computations, advance-tax and
    self-assessment challans, capital gains and reinvestments, carried-forward losses, the AIS and Form 26AS uploads, lines and reconciliations, the tax audits
    with their checklists, the income-tax notices and the tax-planning records.
    Slice 6 (28-12-2026) made what is copied a `Plan` (which tables, under whose permissions, and what is said to be missing), so that the same build makes the
    payroll export, the practice's own records and the firm's, and added the records the first five slices had left out. Which tables, is `services/export_sections`.
    One file is never the whole client: `manifest.json` and `README.txt` say in words what is not in it, because an export that looks complete and is not is worse
    than none.

WHY THE SHAPE
    * ONE PAGE IN MEMORY. A ledger of 12,836 entries and 32,936 lines is the largest client measured. Every table is read through `core.db_paging.iter_pages`
      (keyset pages of one request) and written to the ZIP as it comes; the ZIP is a spooled temporary file. A table is never held whole. The children of a document
      (its lines, a receipt's allocations) are read in a second pass over the parent ids, 150 parents at a time and page by page, because a ZIP can have only one
      member open for writing at a time. The deadline is checked between requests, so one slow request can run past it by its own length.
    * NOT A SNAPSHOT. The reads are many requests, not one transaction. Each file's rows are counted before it is read and compared with the rows written, and a
      difference is named in the manifest and in the response, never smoothed over: it means either that a row was added or removed while the export ran or that a
      read was cut short, and the person can tell which only by running it again.
    * BOUNDED, IN WORDS. A client with more entries than `MAX_JOURNAL_ENTRIES` (or more rows in all than `MAX_ROWS`) is REFUSED before anything is read, and a build
      still running at `DEADLINE_SECONDS` is stopped: the gunicorn timeout is 120 seconds on one worker, and a request killed there is silence, which is the one
      thing an export may not be. Both are 422/503 with a sentence and nothing is downloaded. An asynchronous job is the next slice.
    * EVERY ROW, WHATEVER ITS STATE. Drafts, reversed and soft-deleted rows are exported with the columns that say so (`is_posted`, `deleted_at`, `status`), so
      the trial balance can be recomputed by the recipient's own rule. The derived trial balance counts posted, non-deleted entries only, as the report does.
    * PAISE, FAITHFULLY. Money columns are the integers the database holds. A TEXT cell that begins with `=`, `+`, `-` or `@` (a narration is typed by a stranger)
      gets a leading apostrophe so a spreadsheet does not run it as a formula; numbers are never touched, and the manifest counts the cells it prefixed.

Pure with respect to the request: it takes a database client, a firm and a client, and returns bytes and a manifest, so the asynchronous job can wrap it.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import re
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable, Iterable, Optional

from core.db_paging import IN_CHUNK, iter_pages
from core.ist_clock import ist_now
from domain.money_sentence import rupee_text
from domain.reporting.export_document import ExportRefused
from services import export_sections
from services.export_sections import Child, Section

_logger = logging.getLogger("caflow.data_export")

SCHEMA = "practicesync-books-export/5"

#: Refused above this many journal entries (the largest client measured has 12,836) or this many rows in all.
MAX_JOURNAL_ENTRIES = 25_000
MAX_ROWS = 400_000
#: Stopped here: the web server's own timeout is 120 seconds on one worker, and a request killed by it says nothing.
DEADLINE_SECONDS = 90
#: The same two for a build in the background, which has no request to keep and fifteen minutes to run (`services/data_export_job_service`).
BACKGROUND_JOURNAL_ENTRIES = 150_000
BACKGROUND_ROWS = 2_000_000
_IN_THE_BACKGROUND = " Prepare it in the background instead: that build reads more."



class ExportStopped(ExportRefused):
    """The build ran out of time. A 503: nothing is wrong with the request, and the person can try again."""



#: The tiers the sections belong to, and what a person blocked from one is not handed, in words.
_SECTIONS = export_sections.BOOKS
TIERS: tuple[str, ...] = ("accounting", "tds", "banking", "gst", "income_tax", "mca")
_TIER_WORDS = {
    "accounting": "the books, fixed assets and stock (the chart, parties, journal, documents, receipts and payments, the asset and stock registers, the "
                  "records beside the books, and the trial balance and stock position made from them)",
    "tds": "the TDS register, challans and statements",
    "banking": "the bank (accounts, imported statements and lines, splits, matches, reconciliations and matching rules)",
    "gst": "GST (registrations, returns with their JSON, GST challans, GSTR-2B lines and reconciliations, the ITC reversal register, reverse-charge "
           "documents, and e-invoice and e-way bill records)",
    "income_tax": "income tax (returns of income and their saved versions, computations, advance-tax and self-assessment challans, capital gains and "
                  "reinvestments, carried-forward losses, AIS and Form 26AS, tax audits, notices and tax planning)",
    "mca": "company law (the company, its directors and the forms recorded as filed)",
}

#: What this export does not hold, said in the manifest and the README. Kept as data so a test can hold the list against the claim in the screen.
NOT_INCLUDED: tuple[str, ...] = (
    "Only the files listed in manifest.json are here. Any other record in the product is not, whether or not it is named below.",
    "Payroll: runs, slips, employees, statutory remittances and returns. It is the most sensitive data in the product, so it is an export of its own. "
    "The body of a saved TDS statement (tds_returns.fvu_json) is left out for the same reason: on a 24Q it names every employee with PAN and gross pay. "
    "A TDS register row under section 192 (salary), if one exists, is in tds_deductions.csv as it was recorded.",
    "Uploaded documents themselves (the files): an export of its own, with an index.",
    "The edit log (who changed what, and when): an export of its own.",
    "A bank statement as the file it came in: the product reads a statement and does not keep the file (its lines are in bank_transactions.csv). The column layouts "
    "the importer learned are not here.",
    "GST and income tax: anything filed on a portal. A return here is the one the product prepared and the CA recorded; what was filed is the portal's.",
    "The depreciation schedule as a report (the depreciation postings are journal entries, and each asset's accumulated depreciation and written-down value are "
    "columns of fixed_assets.csv).",
    "Statements as PDF and Excel: an export of its own.",
    "Other clients, the practice's own notes, hours and fee letters about this client, and the firm's own settings: those are in the whole firm's export.",
)
#: Ids in the exported files that lead to a table that is not here, named so a recipient is not left with a dangling link and no explanation.
REFERENCES_NOT_EXPORTED: tuple[str, ...] = (
    "inventory_stock_ledger.source_id where source_type names a document that is not a file here",
    "any column naming a payroll run, a payslip or an employee (payroll is not in this export)",
)


@dataclass(frozen=True)
class Plan:
    """What one export copies, under whose permissions, and what it says about itself."""
    title: str
    schema: str
    sections: tuple[Section, ...]
    tiers: dict[str, str]
    scope: str
    not_included: tuple[str, ...]
    references: tuple[str, ...] = ()
    how_to_check: str = ""
    #: The trial balance and the stock position made from the files: only where the ledger is one of them.
    derived: bool = False
    #: Said when the person is blocked from every part of it.
    nothing_for_them: str = ""


_EVERY_ROW = ("Drafts, reversed and soft-deleted rows are included; their own columns (is_posted, deleted_at, status) say which they are. "
              "Money columns are integer paise.")

BOOKS = Plan(
    title="BOOKS EXPORT", schema=SCHEMA, sections=_SECTIONS, tiers=_TIER_WORDS, scope=f"One client's books, every period. {_EVERY_ROW}",
    not_included=NOT_INCLUDED, references=REFERENCES_NOT_EXPORTED, derived=True,
    how_to_check=("Add debit_paise and credit_paise of journal_lines.csv per account_id for the lines whose journal_entry_id belongs to an entry in "
                  "journal_entries.csv with is_posted = true and an empty deleted_at: that is trial_balance_from_the_ledger_files.csv. "
                  "Add quantity_delta and value_delta_paise of inventory_stock_ledger.csv per service_catalogue_id: that is "
                  "stock_position_from_the_stock_ledger_file.csv (every movement on every date; it is not compared with the Inventory account here)."),
    nothing_for_them="You are blocked from the books, TDS, the bank and GST for this firm, so there is nothing of this client's that this export may hand you.")

_PLAIN_NUMBER = re.compile(r"[-+]?[0-9]+(\.[0-9]+)?", re.ASCII)
_RISKY_FIRST = ("=", "+", "-", "@", "\t", "\r")


class _Counting(io.RawIOBase):
    """A writable that hashes and counts what passes through to a ZIP member, so the manifest's SHA-256 is of exactly the bytes in the file."""

    def __init__(self, member):
        super().__init__()
        self._member = member
        self.sha = hashlib.sha256()
        self.bytes = 0

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:           # type: ignore[override]
        view = bytes(data)
        self.sha.update(view)
        self.bytes += len(view)
        self._member.write(view)
        return len(view)


class _CsvMember:
    """One CSV file inside the ZIP, written row by row. Its header is the first row's columns, and a later row with a column the header does not have is counted."""

    def __init__(self, zf: zipfile.ZipFile, name: str):
        self.name = name
        self._zip_member = zf.open(name, "w", force_zip64=True)
        self._count = _Counting(self._zip_member)
        self._text = io.TextIOWrapper(self._count, encoding="utf-8-sig", newline="", write_through=False)
        self._writer: Optional[csv.writer] = None
        self.columns: list[str] = []
        self.rows = 0
        self.prefixed = 0
        self.stray_columns = 0
        self.sha256 = ""
        self.size = 0
        self._closed = False

    def _cell(self, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float, Decimal)):
            return str(value)
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        text = str(value)
        if text.startswith(_RISKY_FIRST) and not _PLAIN_NUMBER.fullmatch(text):
            self.prefixed += 1
            return "'" + text
        return text

    def write_rows(self, rows: Iterable[dict]) -> None:
        for row in rows:
            if self._writer is None:
                self.columns = list(row.keys())
                self._writer = csv.writer(self._text, lineterminator="\r\n")
                self._writer.writerow(self.columns)
            elif set(row.keys()) - set(self.columns):
                self.stray_columns += 1
            self._writer.writerow([self._cell(row.get(c)) for c in self.columns])
            self.rows += 1

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._text.flush()
        self._text.detach()                  # the text layer must not close the ZIP member under us
        self._zip_member.close()
        self.sha256 = self._count.sha.hexdigest()
        self.size = self._count.bytes


@dataclass
class ExportResult:
    content: bytes
    filename: str
    manifest: dict
    problems: list[str] = field(default_factory=list)


class _Clock:
    """The deadline, with the clock a test can replace."""

    def __init__(self, seconds: float, now: Callable[[], float]):
        self._now = now
        self._until = now() + seconds
        self.seconds = seconds

    def check(self, where: str) -> None:
        if self._now() > self._until:
            raise ExportStopped(
                f"The export could not finish within {int(self.seconds)} seconds, so nothing was downloaded (it stopped while reading {where}). "
                "Prepare it in the background instead: that build has the time a client this large needs.")


def _empty_tables(db, firm_id: str, client_id: Optional[str]) -> frozenset:
    """The tables that hold nothing for this client, asked in one request, so an export does not ask each of some 170 tables whether it is empty."""
    if not client_id:
        return frozenset()
    return frozenset(db.rpc("tables_empty_for_client", {"p_firm_id": firm_id, "p_client_id": client_id}).execute().data or ())


def _known_empty(section: Section, empty: frozenset) -> bool:
    """Every table the section reads is one of `empty`. A read's table is the name written in it; one that reaches its table some other way is asked as before."""
    return bool(empty) and all(empty.intersection(c for c in read.__code__.co_consts if isinstance(c, str)) for read in section.reads)


def _count(db, section: Section, firm_id: str, client_id: Optional[str]) -> Optional[int]:
    """How many rows the section will read, asked of the database before it is read, or None when the database does not say."""
    total = 0
    for read in section.reads:
        # One row and the count: the projection stays the literal `*` in every chain, so the column checks can read each chain, and a limit of one keeps the row cheap.
        res = read(db, firm_id, client_id, count="exact").limit(1).execute()
        n = getattr(res, "count", None)
        if n is None:
            return None
        total += int(n)
    return total


def _quantity(value: Any) -> Decimal:
    """A NUMERIC(10,3) quantity as PostgREST sends it (a number or a string), exactly; a blank is nothing moved."""
    if value is None or value == "":
        return Decimal(0)
    return Decimal(str(value))


def _quantity_text(value: Decimal) -> str:
    """At most three decimals, as the column holds them, with no exponent and no trailing zeros."""
    text = format(value.quantize(Decimal("0.001")), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return out[:40] or "client"


def _chunks(items: list, size: int) -> Iterable[list]:
    for i in range(0, len(items), size):
        yield items[i:i + size]


class _Run:
    """One export in progress: the archive, the files written so far, what has been found wrong, and the figures the derived trial balance is made of."""

    def __init__(self, db, firm_id: str, client_id: Optional[str], clock: _Clock, spool, plan: Plan = BOOKS):
        self.db, self.firm_id, self.client_id, self.clock, self.plan = db, firm_id, client_id, clock, plan
        self.zf = zipfile.ZipFile(spool, "w", zipfile.ZIP_DEFLATED)
        self.members: list[_CsvMember] = []
        self.files: list[dict] = []
        self.problems: list[str] = []
        self.expected: dict[str, Optional[int]] = {}
        self.accounts: dict[str, dict] = {}
        self.live_entries: set[str] = set()
        self.entries_with_lines: set[str] = set()
        self.tally: dict[str, list[int]] = {}
        self.dropped: dict[str, list[str]] = {}
        self.items: dict[str, dict] = {}
        self.stock: dict[str, list] = {}   # item id -> [quantity, value in paise, movements]

    # ── one file ────────────────────────────────────────────────────────────────────────────────────────────
    def _open(self, name: str) -> _CsvMember:
        self.clock.check(name)
        member = _CsvMember(self.zf, name)
        self.members.append(member)
        return member

    def _finish(self, member: _CsvMember, *, expected_rows: Optional[int], kind: str, parent: Optional[str] = None) -> None:
        member.close()
        entry = {"name": member.name, "kind": kind, "rows": member.rows, "bytes": member.size, "sha256": member.sha256,
                 "columns": member.columns, "database_rows_at_start": expected_rows, "text_cells_prefixed": member.prefixed}
        if parent:
            entry["rows_of"] = parent
        if self.dropped.get(member.name):
            entry["columns_not_exported"] = self.dropped[member.name]
        if expected_rows is not None:
            entry["matches_database_count"] = expected_rows == member.rows
            if expected_rows != member.rows:
                self.problems.append(
                    f"{member.name}: {member.rows:,} rows were written but the database counted {expected_rows:,} when the export began. A row may have been "
                    "added or removed while the export ran, or a read was cut short; run the export again before relying on this file.")
        if member.stray_columns:
            entry["columns_consistent"] = False
            self.problems.append(f"{member.name}: {member.stray_columns:,} rows carried a column the file's header does not have, so that column is missing from them.")
        self.files.append(entry)

    # ── the parents, then their children ────────────────────────────────────────────────────────────────────
    def write_section(self, section: Section) -> None:
        member = self._open(section.file)
        if section.drop:
            self.dropped[section.file] = sorted(section.drop)
        parent_ids: list[str] = []
        # A table the database has just counted as empty is not read: most clients use a third of the tables.
        for read in (section.reads if self.expected.get(section.file) != 0 else ()):
            for page in iter_pages(lambda read=read: read(self.db, self.firm_id, self.client_id), "id", label=section.file):
                self.clock.check(section.file)
                parent_ids.extend(str(r["id"]) for r in page)
                self._remember(section.file, page)
                member.write_rows([{k: v for k, v in r.items() if k not in section.drop} for r in page] if section.drop else page)
        self._finish(member, expected_rows=self.expected.get(section.file), kind="rows")
        for child in section.children:
            self._write_child(child, section.file, parent_ids)

    def _remember(self, file: str, page: list[dict]) -> None:
        """What the derived trial balance needs from the parents: the chart (for names) and which entries count."""
        if file == "chart_of_accounts.csv":
            for r in page:
                self.accounts[str(r["id"])] = r
        elif file == "journal_entries.csv":
            for r in page:
                if r.get("is_posted") and not r.get("deleted_at"):
                    self.live_entries.add(str(r["id"]))
        elif file == "service_catalogue.csv":
            for r in page:
                self.items[str(r["id"])] = r
        elif file == "inventory_stock_ledger.csv":
            for r in page:
                item = r.get("service_catalogue_id")
                pos = self.stock.setdefault("" if item is None else str(item), [Decimal(0), 0, 0])
                pos[0] += _quantity(r.get("quantity_delta"))
                pos[1] += int(r.get("value_delta_paise") or 0)
                pos[2] += 1

    def _write_child(self, child: Child, parent_file: str, parent_ids: list[str]) -> None:
        member = self._open(child.file)
        for chunk in _chunks(parent_ids, IN_CHUNK):
            for page in iter_pages(lambda chunk=chunk: child.read(self.db, self.firm_id).in_(child.fk, chunk), "id", label=child.file):
                self.clock.check(child.file)
                member.write_rows(page)
                if child.file == "journal_lines.csv":
                    self._tally(page)
        self._finish(member, expected_rows=None, kind="child rows", parent=parent_file)

    def _tally(self, lines: list[dict]) -> None:
        for r in lines:
            self.entries_with_lines.add(str(r.get("journal_entry_id")))
            if str(r.get("journal_entry_id")) in self.live_entries:
                acc = self.tally.setdefault(str(r.get("account_id")), [0, 0])
                acc[0] += int(r.get("debit_paise") or 0)
                acc[1] += int(r.get("credit_paise") or 0)

    # ── what is derived, and what is said ───────────────────────────────────────────────────────────────────
    def write_trial_balance(self) -> tuple[int, int]:
        """The trial balance the recipient can recompute: posted, non-deleted entries' lines summed per account. Returns the posted debit and credit totals."""
        tb = self._open("trial_balance_from_the_ledger_files.csv")
        rows = []
        for account_id in sorted(self.tally, key=lambda a: (str(self.accounts.get(a, {}).get("account_code") or "~"), a)):
            dr, cr = self.tally[account_id]
            acc = self.accounts.get(account_id, {})
            rows.append({"account_id": account_id, "account_code": acc.get("account_code"), "account_name": acc.get("account_name"),
                         "account_type": acc.get("account_type"), "debit_paise": dr, "credit_paise": cr, "net_debit_paise": dr - cr})
        tb.write_rows(rows)
        self._finish(tb, expected_rows=None, kind="derived")
        bare = self.live_entries - self.entries_with_lines
        if bare:
            self.problems.append(f"{len(bare):,} posted entries have no line in journal_lines.csv. A posted entry always has lines, so either the books are damaged or a "
                                 "read of the lines was cut short; the trial balance made from these files is not to be relied on until that is explained.")
        unknown = [a for a in self.tally if a not in self.accounts]
        if unknown:
            self.problems.append(f"{len(unknown)} accounts used by the entries are not in chart_of_accounts.csv, so their code and name are blank in the trial balance "
                                 "(their ids are there).")
        return sum(v[0] for v in self.tally.values()), sum(v[1] for v in self.tally.values())

    def write_stock_position(self) -> None:
        """Each item's quantity and value as the stock ledger's own rows add them up, every row, every date: what a recipient gets by summing
        quantity_delta and value_delta_paise of inventory_stock_ledger.csv per service_catalogue_id. It is arithmetic on the file and asserts nothing else."""
        sp = self._open("stock_position_from_the_stock_ledger_file.csv")
        rows = []
        for item_id in sorted(self.stock, key=lambda i: (str(self.items.get(i, {}).get("name") or "~"), i)):
            qty, value, n = self.stock[item_id]
            item = self.items.get(item_id, {})
            rows.append({"service_catalogue_id": item_id, "name": item.get("name"), "unit": item.get("unit"),
                         "quantity": _quantity_text(qty), "value_paise": value, "movements": n})
        sp.write_rows(rows)
        self._finish(sp, expected_rows=None, kind="derived")
        unknown = [i for i in self.stock if i not in self.items]
        if unknown:
            self.problems.append(f"{len(unknown)} items moved in inventory_stock_ledger.csv are not in service_catalogue.csv, so their name is blank in the stock "
                                 "position (their ids are there).")

    def manifest(self, *, client: dict, firm_id: str, exported_by: Optional[str], started_at, debit: Optional[int], credit: Optional[int],
                 left_out: Optional[list[str]] = None) -> dict:
        counted = sum(1 for n in self.expected.values() if n is not None)
        if counted < len(self.expected):
            self.problems.append(f"The database did not report a row count for {len(self.expected) - counted} of the {len(self.expected)} main files, so those were not "
                                 "checked against it.")
        if debit is not None and debit != credit:
            self.problems.append(f"The posted lines do not balance: debits {rupee_text(debit)}, credits {rupee_text(credit)}. The books themselves are out of balance, "
                                 "or the lines were not all read; the export has not hidden it.")
        return {
            "schema": self.plan.schema,
            "generated_at_ist": started_at.isoformat(timespec="seconds"),
            "firm_id": firm_id,
            "client": ({"id": self.client_id, "name": client.get("legal_name") or client.get("client_name"), "pan": client.get("pan"), "gstin": client.get("gstin")}
                       if self.client_id else None),
            "exported_by": exported_by,
            "scope": self.plan.scope,
            "not_a_snapshot": ("The files were read one request at a time, not in one transaction. Each file's rows were counted before it was read; "
                               "matches_database_count says whether the same number was written."),
            "files": self.files,
            "checks": {
                "posted_lines_debit_paise": debit,
                "posted_lines_credit_paise": credit,
                # None when the ledger was not read (the person is blocked from the books): not read is not balanced.
                "posted_lines_balance": None if debit is None else debit == credit,
                "main_files_counted_by_the_database": f"{counted} of {len(self.expected)}",
                "every_counted_file_matches_the_database": all(f.get("matches_database_count", True) for f in self.files),
                "posted_entries_without_a_line": None if debit is None else len(self.live_entries - self.entries_with_lines),
                "every_file_has_one_set_of_columns": all(f.get("columns_consistent", True) for f in self.files),
            },
            "problems": self.problems,
            "left_out_for_the_persons_access": list(left_out or []),
            "not_included": list(self.plan.not_included),
            "ids_that_lead_to_tables_not_in_the_export": list(self.plan.references),
            "how_to_check": self.plan.how_to_check,
        }

    def abort(self) -> None:
        """Close whatever is open so the archive can close without raising over the real error."""
        for m in self.members:
            try:
                m.close()
            except Exception:                         # noqa: BLE001
                _logger.warning("books export: closing %s while stopping failed", m.name, exc_info=True)
        try:
            self.zf.close()
        except Exception:                             # noqa: BLE001
            _logger.warning("books export: closing the archive while stopping failed", exc_info=True)


def _refuse_if_too_large(expected: dict[str, Optional[int]], max_entries: int, max_rows: int) -> None:
    entries = expected.get("journal_entries.csv")
    if entries is not None and entries > max_entries:
        raise ExportRefused(
            f"This client has {entries:,} journal entries, more than the {max_entries:,} one export reads, so nothing was read."
            + (_IN_THE_BACKGROUND if max_entries < BACKGROUND_JOURNAL_ENTRIES else ""))
    known = sum(n for n in expected.values() if n is not None)
    if known > max_rows:
        raise ExportRefused(
            f"This export would hold {known:,} rows across the exported tables, more than the {max_rows:,} one export reads, so nothing was read."
            + (_IN_THE_BACKGROUND if max_rows < BACKGROUND_ROWS else ""))


def build(db, firm_id: str, client_id: Optional[str], *, exported_by: Optional[str] = None,
          now: Callable[[], float] = time.monotonic, deadline_seconds: float = DEADLINE_SECONDS,
          max_entries: int = MAX_JOURNAL_ENTRIES, max_rows: int = MAX_ROWS,
          readable_tiers: Optional[frozenset] = None, plan: Plan = BOOKS) -> ExportResult:
    """The ZIP a plan makes for one client (or, with no client, for the firm's own records). Raises `ExportRefused` (422) for a client over the ceilings and `ExportStopped` (503) when it runs out of time.

    `db` is the privileged client; every request here names the firm and the client (the line and allocation tables have neither, and are read by the ids of
    parents that did). The caller has already established who may ask (`rbac`, the client scope, MFA) and written the audit row.

    `readable_tiers` is the set of the plan's tiers whose `read` the person holds after their own overrides (None: all). A section of another tier is neither counted nor
    read, and the manifest and README say what was left out and why; the derived trial balance and stock position need the books, so they go with `accounting`."""
    readable = frozenset(plan.tiers) if readable_tiers is None else frozenset(readable_tiers) & frozenset(plan.tiers)
    if not readable:
        raise ExportRefused(plan.nothing_for_them)
    sections = tuple(sec for sec in plan.sections if sec.tier in readable)
    left_out = [f"Left out because the person who took this export is blocked from it: {words}." for t, words in plan.tiers.items() if t not in readable]
    clock = _Clock(deadline_seconds, now)
    started_at = ist_now()
    client: dict = {}
    if client_id:
        client_rows = (db.table("clients").select("id, client_name, legal_name, pan, gstin")
                       .eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data) or []
        if not client_rows:
            raise ExportRefused("That client was not found for this firm.")
        client = client_rows[0]

    expected: dict[str, Optional[int]] = {}
    empty = _empty_tables(db, firm_id, client_id)
    for section in sections:
        expected[section.file] = 0 if _known_empty(section, empty) else _count(db, section, firm_id, client_id)
        clock.check("the row counts")
    _refuse_if_too_large(expected, max_entries, max_rows)

    spool = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
    run = _Run(db, firm_id, client_id, clock, spool, plan)
    run.expected = expected
    try:
        for section in sections:
            run.write_section(section)
        debit: Optional[int] = None
        credit: Optional[int] = None
        if plan.derived and "accounting" in readable:
            debit, credit = run.write_trial_balance()
            run.write_stock_position()
        clock.check("the manifest")
        manifest = run.manifest(client=client, firm_id=firm_id, exported_by=exported_by, started_at=started_at, debit=debit, credit=credit,
                                left_out=left_out)
        run.zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        run.zf.writestr("README.txt", _readme(manifest, plan).encode("utf-8"))
        run.zf.close()
    except BaseException:
        run.abort()
        spool.close()
        raise
    spool.seek(0)
    content = spool.read()
    spool.close()
    filename = f"books-{_slug(client.get('client_name') or client.get('legal_name') or '')}-{started_at.date().isoformat()}.zip"
    return ExportResult(content=content, filename=filename, manifest=manifest, problems=run.problems)


def _readme(manifest: dict, plan: Plan = BOOKS) -> str:
    whose = [f"Client: {manifest['client'].get('name')}"] if manifest["client"] else []
    lines = [
        f"PRACTICESYNC - {plan.title} (CSV)",
        "",
        *whose,
        f"Made: {manifest['generated_at_ist']} (India time)",
        "",
        "WHAT THIS IS",
        plan.scope,
        "The files are plain CSV. manifest.json lists every one with its row count and SHA-256.",
        "Money columns are whole paise (1 rupee = 100 paise), except the payload_json column of the GST return files, which is the return exactly as the portal reads it: rupees to two decimals for GSTR-1, whole rupees for GSTR-3B. Dates are ISO (YYYY-MM-DD). Text is UTF-8 with a byte-order mark so a spreadsheet reads the rupee sign and Indian-language names.",
        "Drafts, reversed and deleted rows are included; read is_posted, deleted_at and status before adding anything up.",
        "A text cell that begins with = + - or @ has a leading apostrophe so a spreadsheet does not run it; remove it if you need the original.",
        "",
        *(["HOW TO CHECK THE BOOKS ADD UP", manifest["how_to_check"], ""] if plan.how_to_check else []),
        "WHAT IS NOT HERE",
    ]
    lines += [f"- {item}" for item in manifest["left_out_for_the_persons_access"]]
    lines += [f"- {item}" for item in manifest["not_included"]]
    if plan.references:
        lines += ["", "IDS IN THESE FILES THAT LEAD TO TABLES THAT ARE NOT HERE"] + [f"- {item}" for item in manifest["ids_that_lead_to_tables_not_in_the_export"]]
    if manifest["problems"]:
        lines += ["", "PROBLEMS THE EXPORT FOUND IN ITSELF"] + [f"- {p}" for p in manifest["problems"]]
    lines += ["", "The files were read one request at a time, not in one transaction (see not_a_snapshot in manifest.json)."]
    return "\r\n".join(lines) + "\r\n"
