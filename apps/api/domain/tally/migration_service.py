"""
Tally Migration System — Import Tally XML data into CAflow AI.
Supports: Masters, Ledger Accounts, Opening Balances, Customers, Vendors,
          Journal Entries, Trial Balance.

Workflow: Upload → Parse → Mapping → Validation → Preview → Import

Dry-run mode: validates without importing. Rollback: deletes created records.
Never imports directly without preview step.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Callable, Iterator
from uuid import uuid4

from domain.tally import documents, export_reader, party_identifiers
from core import db_provider
from core.db_provider import privileged_for
from core.db_paging import fetch_all
from core.ist_clock import fy_bounds
from domain.day_text import day_text
from domain.money_sentence import rupee_text

_logger = logging.getLogger("caflow.tally.migration")
_USE_MOCK = not os.environ.get("SUPABASE_URL")

_MOCK_JOBS: dict[str, dict] = {}
_MOCK_ITEMS: dict[str, list] = {}


_supabase = db_provider.request_db


# The SERVICE-ROLE client, for the one write that must land whoever the
# caller was: marking a detached import `error`. See run_import_detached.
_service_supabase = db_provider.service_db


# ── What this importer actually writes ───────────────────────────────────────
#
# The parser recognises more kinds of Tally item than are written, and validates
# all of them. A kind that is not written used to fall through to
# `return None, None` and was then marked `imported` and counted in
# `imported_items` — so a job of one plain ledger finished `completed · 1
# imported` with nothing created anywhere, which a CA reads as "my ledger is
# in". It is counted as NOT WRITTEN now, and the job says so in words.
#
# The two masters are written one at a time by `_import_single_item`. The rest
# are written together, once every party exists, by the function the
# caller hands in (`services/tally_import_writer.write`: this layer may not
# import that one).
#: What stands on the item of a receipt or a payment that waits for the invoices and bills it is against (`services/tally_settlements_service`).
WAITING = "waiting"
DOCUMENT_ITEM_TYPES = frozenset({"sales_invoice", "purchase_bill"})
OPENING_ITEM_TYPES = frozenset({"ledger", "opening_balance", "party_balance", "unpaid_bill", "stock_item", "journal"}) | DOCUMENT_ITEM_TYPES
WRITTEN_ITEM_TYPES = frozenset({"customer", "vendor"}) | OPENING_ITEM_TYPES

# The job's import_types are plural and the items' item_type singular; every
# kind written is a CLIENT's own (client_id is NOT NULL on each table).
_CLIENT_SCOPED_IMPORT_TYPES = {"customers": "customer", "vendors": "vendor", "party_balances": "party_balance", "unpaid_bills": "unpaid_bill",
                                "stock_items": "stock_item", "ledgers": "ledger", "opening_balances": "opening_balance", "journals": "journal",
                                "sales_invoices": "sales_invoice", "purchase_bills": "purchase_bill"}


def client_required_for(import_types: list[str] | None) -> list[str]:
    """The import types in this list that cannot be imported without a target
    client, in the order given. Empty means a firm-level job is fine."""
    return [t for t in (import_types or []) if t in _CLIENT_SCOPED_IMPORT_TYPES]


def _summary_entry(status: str, message: str | None) -> list[dict]:
    """The run's sentence, as the LAST entry of the job's audit log.

    ⚠️ WHY NOT `tally_migration_jobs.error_message`. Production has that column
    and nothing ever wrote it — but the migrations do not declare it (156
    creates the table without it), so a query naming it fails
    tests/test_backend_columns_exist_pg on the migration-built schema, and a
    database rebuilt from the migrations would refuse the write. Declaring the
    production columns (`error_message`, `started_at`) in a migration is the
    right end state; until then the sentence rides in `import_audit_log`, a
    LIST both sides declare, and `run_message` reads it back."""
    return [{"run_summary": message, "status": status}] if message else []


def run_message(job: dict | None) -> str | None:
    """What the job's last run said about itself, or None. The summary is the
    audit log's LAST entry, so this reads one element whatever the log's size."""
    log = (job or {}).get("import_audit_log")
    if isinstance(log, list) and log:
        last = log[-1]
        if isinstance(last, dict) and isinstance(last.get("run_summary"), str):
            return last["run_summary"]
    return None


def _with_run_message(job: dict | None) -> dict | None:
    if job is not None:
        job["run_message"] = run_message(job)
    return job


def _not_written_sentence(by_type: dict[str, int]) -> str:
    total = sum(by_type.values())
    kinds = ", ".join(f"{n} {t.replace('_', ' ')}{'' if n == 1 else 's'}"
                      for t, n in sorted(by_type.items()))
    return (
        f"{total} item{'' if total == 1 else 's'} ({kinds}) "
        f"{'was' if total == 1 else 'were'} not written: this importer brings in "
        "customers, vendors, the other ledgers, every opening balance, the unpaid "
        "bills, the stock items, the year's sales and purchases and the vouchers."
    )


# PostgREST caps a response at ~1000 rows and says nothing about it. Every read
# of tally_migration_items below goes through _all_items (and so core.db_paging.fetch_all)
# for that reason — see its docstring for what the unpaged versions were doing.

# Rows per insert when saving parsed items. A single insert of a whole Tally
# export is one enormous request body; chunking keeps each round trip bounded
# and gives a failure a much smaller blast radius.
_INSERT_CHUNK = 500

# How often a running import writes its progress back to the job row. Small
# enough that the UI moves, large enough that the heartbeat is a rounding error
# against the work itself.
_PROGRESS_EVERY = 25
#: Vouchers brought in between two looks at the progress, and invoices and bills, each of which takes several writes of its own.
_VOUCHERS_AT_ONCE = 300
_DOCUMENTS_AT_ONCE = 50


def _all_items(sb, job_id: str, firm_id: str, columns: str = "*",
               status: str | None = None) -> list[dict]:
    """EVERY item on a job, via keyset paging over `id`.

    THE BUG THIS EXISTS TO FIX
        All three reads of tally_migration_items were a plain
        `.select(...).eq("job_id", ...).execute()` with no paging, so PostgREST's
        ~1000-row cap truncated each of them in silence. This is audit C6, the
        same class that truncated the ledger for reporting and the column list
        for the schema guard — the third and fourth time it has appeared in this
        codebase.

        On this path it was not a slow report, it was wrong books:

          * execute_import      imported the first 1000 items and wrote
                                status='completed'. Item 1001 onward were never
                                touched, and nothing anywhere said so — the job
                                row claimed success.
          * rollback_migration  deleted the first 1000 created records, so a
                                rollback could not fully undo an import it was
                                the designated remedy for.
          * get_migration_preview  showed the CA the first 1000 items to review
                                and approve, presenting a partial list as whole.

        A CA importing several years of a real practice is well past 1000 items,
        so all three would have fired on first contact with real data.

    Keyset rather than OFFSET for the reason documented at length in
    domain/reporting/sources.py::_fetch_all: OFFSET re-scans every preceding row
    on each page. End of data is a SHORT page, never an assumed row count.
    """
    # `id` must be in the projection or the next cursor cannot be read.
    select = columns if columns == "*" or "id" in columns else f"id, {columns}"

    def query():
        q = (sb.table("tally_migration_items").select(select)
             .eq("job_id", job_id).eq("firm_id", firm_id))
        return q.eq("status", status) if status is not None else q

    return fetch_all(query, label="tally_migration_items")


# ── Job Management ────────────────────────────────────────────────────────────

def create_migration_job(
    firm_id: str,
    name: str,
    source_file_name: str,
    target_financial_year: str,
    created_by: str,
    import_types: list[str] | None = None,
    description: str | None = None,
    source_file_size_bytes: int | None = None,
    client_id: str | None = None,
) -> dict:
    if _USE_MOCK:
        job = {
            "id": str(uuid4()),
            "firm_id": firm_id,
            "client_id": client_id,
            "name": name,
            "description": description,
            "source_file_name": source_file_name,
            "source_file_size_bytes": source_file_size_bytes,
            "import_types": import_types or [],
            "target_financial_year": target_financial_year,
            "status": "uploaded",
            "total_items": 0,
            "imported_items": 0,
            "failed_items": 0,
            "validation_errors": [],
            "import_audit_log": [],
            "is_dry_run": True,
            "dry_run_report": None,
            "rollback_data": None,
            "created_by": created_by,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        _MOCK_JOBS[job["id"]] = job
        _MOCK_ITEMS[job["id"]] = []
        return job

    sb = _supabase()
    row = {
        "firm_id": firm_id,
        "client_id": client_id,
        "name": name,
        "description": description,
        "source_file_name": source_file_name,
        "source_file_size_bytes": source_file_size_bytes,
        "import_types": import_types or [],
        "target_financial_year": target_financial_year,
        "is_dry_run": True,
        "created_by": created_by,
    }
    res = privileged_for(sb).table("tally_migration_jobs").insert(row).execute()
    return res.data[0] if res.data else row


def list_migration_jobs(firm_id: str) -> list[dict]:
    if _USE_MOCK:
        return [_with_run_message(j) for j in _MOCK_JOBS.values() if j["firm_id"] == firm_id]
    sb = _supabase()
    res = sb.table("tally_migration_jobs").select("*").eq("firm_id", firm_id).order(
        "created_at", desc=True
    ).execute()
    return [_with_run_message(j) for j in (res.data or [])]


def get_migration_job(firm_id: str, job_id: str) -> dict | None:
    if _USE_MOCK:
        j = _MOCK_JOBS.get(job_id)
        return _with_run_message(j) if j and j["firm_id"] == firm_id else None
    sb = _supabase()
    res = sb.table("tally_migration_jobs").select("*").eq("id", job_id).eq(
        "firm_id", firm_id
    ).maybe_single().execute()
    return _with_run_message(res.data)


# ── Tally XML Parsing ─────────────────────────────────────────────────────────

def parse_tally_xml(xml_content: str) -> dict[str, list[dict]]:
    """What a Tally XML export holds, by kind: ledgers, journals, customers, vendors, their balances and bills, the stock items.

    Raises `export_reader.UnreadableExport`, whose text is a sentence for the CA, for a file that is not one. It used to log the parser's error and
    return empty lists, so a file nothing could be read from came back as nought rows and no error (POST-A-930)."""
    return vars_of(export_reader.read(xml_content))


def vars_of(export: "export_reader.TallyExport") -> dict[str, list[dict]]:
    return {**{kind: getattr(export, kind)
               for kind in ("ledgers", "customers", "vendors", "party_balances", "unpaid_bills", "stock_items", "opening_balances")},
            "sales_invoices": export.vouchers.invoices, "purchase_bills": export.vouchers.bills, "journals": export.vouchers.taken}


#: The kind a CA chooses -> Tally's own type of the vouchers it turns into documents.
_DOCUMENTS_OF = {"sales_invoices": documents.SALES, "purchase_bills": documents.PURCHASE}


def make_documents_ready(export: "export_reader.TallyExport", import_types: list[str], known: dict[str, str], *, charges_tax: bool) -> None:
    """Take the file's sales and purchases out of its vouchers and make them ready as invoices and bills, where the job is to (POST-B-175). `known` is
    what the client's masters files said of the tax ledgers; this file's own word comes before it."""
    kinds = tuple(base for kind, base in _DOCUMENTS_OF.items() if kind in import_types)
    if kinds:
        read = export.vouchers
        read.invoices, read.bills, read.taken, read.not_documents = documents.make_ready(
            read.taken, kinds, {**known, **export.tax_ledgers}, charges_tax=charges_tax, due_day=export_reader.due_day)


#: What a kind is called where "journals" would be read as Tally's own Journal type.
_CALLED = {"journals": "vouchers"}


def _voucher_notes(export: "export_reader.TallyExport") -> list[str]:
    """Every voucher of the file that will not come in, and why, so that what comes in and what does not add up to the day book."""
    read, notes = export.vouchers, []
    if read.taken:
        this_year = read.invoices or read.bills or read.not_documents
        one = len(read.taken) == 1
        notes.append(f"{len(read.taken)} {'other ' if this_year else ''}voucher{' comes' if one else 's come'} in as {'an entry' if one else 'entries'} in the books "
                     f"and {'goes' if one else 'go'} on no return prepared here{'' if this_year else ', for months whose returns were made from the old books'}."
                     + (" What was received and paid goes in against the invoices and bills." if any(v.get("sets_off") for v in read.taken) else ""))
    if read.left_out:
        total = sum(read.left_out.values())
        kinds = ", ".join(f"{n} {why}" for why, n in sorted(read.left_out.items()))
        notes.append(f"{total} voucher{'' if total == 1 else 's'} in this file {'is' if total == 1 else 'are'} not brought in: {kinds}. Orders, deliveries, "
                     f"stock movements and attendance move no account in Tally either.")
    if read.unknown_types:
        n = sum(read.unknown_types.values())
        kinds = ", ".join(f"{count} of type {name}" for name, count in sorted(read.unknown_types.items()))
        notes.append(f"{n} voucher{'' if n == 1 else 's'} {'is' if n == 1 else 'are'} of a type your firm made in Tally, and nothing read so far says what kind "
                     f"it is, so {'it is' if n == 1 else 'they are'} not brought in: {kinds}. Read the All Masters file for this client first, then this one.")
    if read.unbalanced:
        n = len(read.unbalanced)
        notes.append(f"{n} voucher{'' if n == 1 else 's'} {'does' if n == 1 else 'do'} not balance in the file, so {'it is' if n == 1 else 'they are'} not brought "
                     f"in: {_some(read.unbalanced)}. Put {'it' if n == 1 else 'them'} right in Tally and export again.")
    return notes


def _document_notes(export: "export_reader.TallyExport") -> list[str]:
    """What becomes of this year's sales and purchases, and every one that cannot be an invoice or a bill, by why."""
    read, notes = export.vouchers, []
    for rows, one, many in ((read.invoices, "sale", "sales"), (read.bills, "purchase", "purchases")):
        if rows:
            total = sum(r["printed"]["total_paise"] for r in rows)
            tax = sum(r["printed"][head] for r in rows for head in ("cgst_paise", "sgst_paise", "igst_paise"))
            notes.append(f"{len(rows)} {one if len(rows) == 1 else many} of {rupee_text(total)}, with GST of {rupee_text(tax)}, "
                         f"{'comes' if len(rows) == 1 else 'come'} in as {'a draft' if len(rows) == 1 else 'drafts'} to look at before "
                         f"{'it goes' if len(rows) == 1 else 'they go'} in the books and on the returns.")
    for why, which in read.not_documents.items():
        n = len(which)
        notes.append(f"{n} voucher{'' if n == 1 else 's'} {'is' if n == 1 else 'are'} left out, {'' if n == 1 else 'each '}because {why}: {_some(which)}. Record {'it' if n == 1 else 'them'} "
                     f"here, or put {'it' if n == 1 else 'them'} right in Tally and export again.")
    return notes


def _some(names: list[str], show: int = 20) -> str:
    return ", ".join(names[:show]) + (f" and {len(names) - show} more" if len(names) > show else "")


def _bill_notes(export: "export_reader.TallyExport") -> list[str]:
    """What the CA has to know about the bills before they come in: the ones that cannot, and the ones that come in without a due date."""
    notes = []
    if export.advances:
        n = len(export.advances)
        notes.append(f"{n} bill{' is an advance or a credit' if n == 1 else 's are advances or credits'} and not an amount still owed, so "
                     f"{'it is' if n == 1 else 'they are'} not carried in as {'a bill' if n == 1 else 'bills'}. "
                     f"{'It stays' if n == 1 else 'Each stays'} in the party's opening balance: {_some(export.advances)}.")
    if export.undated_bills:
        n = len(export.undated_bills)
        notes.append(f"{n} bill{' has' if n == 1 else 's have'} no number or no date in the file, so {'it is' if n == 1 else 'they are'} not carried in "
                     f"one by one: {_some(export.undated_bills)}.")
    if export.unread_credit_periods:
        n = len(export.unread_credit_periods)
        notes.append(f"The credit period of {n} bill{'' if n == 1 else 's'} is written in a way that is not read, so {'it comes' if n == 1 else 'they come'} "
                     f"in with no due date and {'ages' if n == 1 else 'age'} from the bill's own date: {_some(export.unread_credit_periods)}.")
    return notes


def _ledger_notes(export: "export_reader.TallyExport") -> list[str]:
    """What the CA has to know about the other ledgers' opening balances before they come in."""
    notes = []
    if export.stock_ledgers:
        notes.append(f"The value of the stock is on the stock items in this file, so the opening balance of {_some(export.stock_ledgers)} is not brought in as "
                     f"well: it would count the stock twice. Choose the stock items to bring the stock in.")
    if export.opened_income:
        n = len(export.opened_income)
        notes.append(f"{_some(export.opened_income)} {'is an income or expense ledger' if n == 1 else 'are income or expense ledgers'} with an opening "
                     f"balance. It comes in as it is, and counts in the profit of the year the books open in.")
    if export.difference_paise:
        side = "more in credits than in debits" if export.difference_paise > 0 else "more in debits than in credits"
        notes.append(f"The opening balances in this file come to {rupee_text(abs(export.difference_paise))} {side}. Tally shows it as Difference in opening "
                     f"balances, and stock that cannot be brought in is part of it. It stays in Opening Balance Equity until it is put right.")
    return notes


def reading_notes(export: "export_reader.TallyExport", import_types: list[str], items: list[dict]) -> list[str]:
    """What the CA is told about a file that was read: nothing in it is of the kinds they chose, and what in it was not read."""
    notes = []
    if not items:
        held = ", ".join(f"{len(rows)} {_CALLED.get(kind, kind).replace('_', ' ')[:-1 if len(rows) == 1 else None]}" for kind, rows in vars_of(export).items() if rows)
        held = held or "none of the kinds that can be imported"
        chosen = " and ".join(_CALLED.get(t, t).replace("_", " ") for t in import_types) or "nothing"
        notes.append(f"Nothing in this file can be imported for this job. The job brings in {chosen}; the file holds {held}.")
    if "unpaid_bills" in import_types:
        notes.extend(_bill_notes(export))
    if "opening_balances" in import_types:
        notes.extend(_ledger_notes(export))
    notes.extend(_document_notes(export))
    if "journals" in import_types:
        notes.extend(_voucher_notes(export))
    if export.vouchers.unread:
        n = len(export.vouchers.unread)
        notes.append(f"{n} voucher{'' if n == 1 else 's'} in this file {'is' if n == 1 else 'are'} laid out in a way that is not read yet, so "
                     f"{'it is' if n == 1 else 'they are'} not in the counts here: {_some(export.vouchers.unread, 10)}.")
    return notes


# ── Validation ────────────────────────────────────────────────────────────────

def _ledger_items(parsed: dict[str, list[dict]], import_types: list[str]) -> tuple[list[dict], list[str]]:
    """The ledgers that are no customer or supplier, and their opening balances. One whose kind of account cannot be told stops the import, because the
    opening position is either whole or wrong, and exporting every master puts it right."""
    items: list[dict] = []
    errors: list[str] = []
    for item_type, key in (("ledger", "ledgers"), ("opening_balance", "opening_balances")):
        for row in parsed.get(key, []) if key in import_types else []:
            why = []
            if not row.get("name"):
                why.append("This ledger has no name in the file.")
            elif not row.get("account_type"):
                why.append(f"Its group, {row.get('group') or 'none'}, is not in this file and is not one of Tally's own, so what kind of account it is "
                           f"cannot be told. Export again with Type of Masters set to All Masters.")
            items.append({"item_type": item_type, "tally_id": row.get("tally_id"), "tally_data": row, "status": "failed" if why else "validated",
                          "validation_errors": why})
            errors.extend(f"{row.get('name') or 'A ledger'}: {w}" for w in why)
    return items, errors


def _opening_items(parsed: dict[str, list[dict]], import_types: list[str], financial_year: str | None) -> tuple[list[dict], list[str]]:
    """The parties' balances, their unpaid bills and the stock items. A bill dated on or after the day the books open cannot be part of what was owed on that day: the
    job names the wrong year, or the file is of another one, so it stops the import where it can still be put right."""
    opens = fy_bounds(financial_year)[0] if financial_year else None
    items: list[dict] = []
    errors: list[str] = []
    for item_type, key in (("party_balance", "party_balances"), ("unpaid_bill", "unpaid_bills"), ("stock_item", "stock_items")):
        for row in parsed.get(key, []) if key in import_types else []:
            late = item_type == "unpaid_bill" and opens is not None and row["document_date"] >= opens
            why = [f"This bill is dated {day_text(row['document_date'])} and the books of this job open on {day_text(opens)}. Choose the year that begins "
                   f"after the last of these bills, or export the balances of the year before."] if late else []
            items.append({"item_type": item_type, "tally_id": row.get("tally_id"), "tally_data": row, "status": "failed" if late else "validated",
                          "validation_errors": why})
            errors.extend(f"{row['name']}: {w}" for w in why)
    return items, errors


def validate_migration_data(
    parsed: dict[str, list[dict]],
    import_types: list[str],
    financial_year: str | None = None,
) -> tuple[list[dict], list[str]]:
    """
    Validate parsed Tally data before import.
    Returns (items, errors).
    """
    items: list[dict] = []
    errors: list[str] = []

    # A party's GSTIN and PAN are judged by the one authority and WITHHELD
    # where they are wrong, rather than recorded as an error that moves
    # nothing — see domain/tally/party_identifiers for why the party is still
    # imported and why the job is not blocked. Asked identically for customers
    # and vendors: the vendor side is where a wrong GSTIN costs the input tax
    # credit, and it used not to be asked at all.
    for kind, key in (("customer", "customers"), ("vendor", "vendors")):
        if key not in import_types:
            continue
        for party in parsed.get(key, []):
            item = {
                "item_type": kind,
                "tally_id": party.get("tally_id"),
                "tally_data": party,
                "status": "validated",
                "validation_errors": [],
            }
            resolved = party_identifiers.resolve(
                party.get("gstin"), party.get("pan")
            )
            _code, left_out = party_identifiers.state_code_for(party.get("state"), resolved.gstin, party.get("country"))
            item["validation_errors"].extend([*resolved.withheld, *([left_out] if left_out else [])])
            items.append(item)

    # The reader has judged each already: of a type that moves accounts, of the job's year, and its two sides agree to the paisa.
    items.extend({"item_type": "journal", "tally_id": v["tally_id"], "tally_data": v, "status": "validated", "validation_errors": []}
                 for v in (parsed.get("journals", []) if "journals" in import_types else []))

    items.extend({"item_type": item_type, "tally_id": row["tally_id"], "tally_data": row, "status": "validated", "validation_errors": []}
                 for kind, item_type in (("sales_invoices", "sales_invoice"), ("purchase_bills", "purchase_bill"))
                 for row in (parsed.get(kind, []) if kind in import_types else []))

    for read in (_ledger_items(parsed, import_types), _opening_items(parsed, import_types, financial_year)):
        items.extend(read[0])
        errors.extend(read[1])

    return items, errors


def save_migration_items(
    firm_id: str,
    job_id: str,
    items: list[dict],
) -> None:
    if _USE_MOCK:
        rows = [{"id": str(uuid4()), "firm_id": firm_id, "job_id": job_id, **item}
                for item in items]
        _MOCK_ITEMS[job_id] = rows
        if job_id in _MOCK_JOBS:
            _MOCK_JOBS[job_id]["total_items"] = len(items)
        return

    sb = _supabase()
    rows = [{"firm_id": firm_id, "job_id": job_id, **item} for item in items]
    # Chunked: one insert carrying a whole Tally export is a single very large
    # request body, and a failure anywhere in it loses the lot.
    for i in range(0, len(rows), _INSERT_CHUNK):
        privileged_for(sb).table("tally_migration_items").insert(rows[i:i + _INSERT_CHUNK]).execute()
    privileged_for(sb).table("tally_migration_jobs").update({
        "total_items": len(items),
        "status": "previewing",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", job_id).eq("firm_id", firm_id).execute()


def known_from_masters(firm_id: str, client_id: str | None) -> tuple[dict[str, str], dict[str, str]]:
    """What the client's masters files said of the voucher types the firm made in Tally and of its tax ledgers, the latest file's word last. A day book
    says neither itself."""
    if _USE_MOCK or not client_id:
        return {}, {}
    rows = fetch_all(lambda: _supabase().table("tally_migration_jobs").select("id, created_at, voucher_types, tax_ledgers").eq("firm_id", firm_id)
                     .eq("client_id", client_id), label="tally.known_from_masters")
    types: dict[str, str] = {}
    taxes: dict[str, str] = {}
    for row in sorted(rows, key=lambda r: str(r.get("created_at"))):
        types.update(row.get("voucher_types") or {})
        taxes.update(row.get("tax_ledgers") or {})
    return types, taxes


def keep_for_a_day_book(firm_id: str, job_id: str, export: "export_reader.TallyExport") -> None:
    """Hold what this file defines on its job, for the day book that is read after it."""
    if (export.voucher_types or export.tax_ledgers) and not _USE_MOCK:
        privileged_for(_supabase()).table("tally_migration_jobs").update({
            "voucher_types": export.voucher_types or None, "tax_ledgers": export.tax_ledgers or None,
        }).eq("id", job_id).eq("firm_id", firm_id).execute()


def get_migration_preview(firm_id: str, job_id: str) -> dict:
    """Return preview of all items to be imported, grouped by type."""
    if _USE_MOCK:
        items = _MOCK_ITEMS.get(job_id, [])
    else:
        sb = _supabase()
        # Paged: the CA approves what this returns, so a truncated preview is
        # consent given to a list that was never shown in full.
        items = _all_items(sb, job_id, firm_id)

    by_type: dict[str, list] = {}
    errors_count = 0
    withheld: list[dict] = []
    problems: list[dict] = []
    for item in items:
        t = item["item_type"]
        by_type.setdefault(t, []).append(item)
        if item.get("status") == "failed":
            errors_count += 1
            problems.append({
                "item_type": t,
                "name": (item.get("tally_data") or {}).get("name") or item.get("tally_id"),
                "reasons": list(item.get("validation_errors") or ([item["error_message"]] if item.get("error_message") else [])),
            })
        # Every party whose GSTIN or PAN will not be imported, IN FULL and not
        # sliced to ten like `by_type`: the list is proportional to the answer
        # (the identifiers that are wrong) rather than to the export, and each
        # row is one the CA has to go and re-key. A truncated list of things to
        # act on reads as the whole of them.
        reasons = item.get("validation_errors") or []
        if reasons and item.get("item_type") in ("customer", "vendor"):
            withheld.append({
                "item_type": item["item_type"],
                "name": (item.get("tally_data") or {}).get("name")
                        or item.get("tally_id"),
                "reasons": list(reasons),
            })

    return {
        "total": len(items),
        "by_type": {k: {"count": len(v), "items": v[:10]} for k, v in by_type.items()},
        "error_count": errors_count,
        # What stops the import, by name. "3 items have errors, fix before importing" said nothing about which or why.
        "problems": problems,
        "can_import": errors_count == 0,
        # NOT counted in error_count and deliberately not blocking: the party
        # is imported without the identifier, so there is nothing to fix before
        # importing — domain/tally/party_identifiers records why.
        "withheld_identifiers": withheld,
    }


#: `openings(db, client_id, financial_year, items)` -> ({item id: its outcome}, the sentences the run ends with). An outcome has `record_id`,
#: `record_type` and `problem` (`services/tally_openings_service.Outcome`, which `services/tally_import_writer` answers with).
ImportOpenings = Callable[[Any, "str | None", "str | None", list[dict]], "tuple[dict[str, Any], list[str]]"]


def _mark_outcomes(sb: Any, firm_id: str, items: list[dict], outcomes: dict[str, Any], audit_log: list[dict]) -> tuple[int, list[str]]:
    """Record on each item what became of it: (how many were brought in, why each of the others was not)."""
    wrote, problems = 0, []
    for item in items:
        outcome = outcomes[item["id"]]
        name = (item.get("tally_data") or {}).get("name") or item.get("tally_id")
        if outcome.marked:
            wrote += 1
            continue
        if outcome.problem is not None:
            privileged_for(sb).table("tally_migration_items").update({"status": "failed", "error_message": outcome.problem}).eq("id", item["id"]).eq("firm_id", firm_id).execute()
            problems.append(f"{name}: {outcome.problem}")
            audit_log.append({"item_id": item["id"], "status": "failed", "error": outcome.problem})
            continue
        privileged_for(sb).table("tally_migration_items").update({
            "status": "imported", "created_record_id": outcome.record_id, "created_record_type": outcome.record_type,
        }).eq("id", item["id"]).eq("firm_id", firm_id).execute()
        wrote += 1
        audit_log.append({"item_id": item["id"], "status": "imported", "record_id": outcome.record_id})
    return wrote, problems


def _heartbeat(sb: Any, firm_id: str, job_id: str, imported: int, failed: int) -> None:
    try:
        privileged_for(sb).table("tally_migration_jobs").update({
            "imported_items": imported,
            "failed_items": failed,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", job_id).eq("firm_id", firm_id).execute()
    except Exception as e:  # progress is not the job — never fail on it
        _logger.warning("Import progress update failed (job %s): %s", job_id, e)


def _in_turns(waiting: list[dict]) -> Iterator[list[dict]]:
    """What waits for the parties, a part at a time: everything the books open with, then the invoices and bills, then the vouchers, which name all of it."""
    def by_day(kinds: frozenset[str]) -> list[dict]:
        return sorted((i for i in waiting if i["item_type"] in kinds), key=lambda i: (i["tally_data"]["date"], str(i["tally_id"])))

    later = frozenset({"journal"})
    opening = [i for i in waiting if i["item_type"] not in later | DOCUMENT_ITEM_TYPES]
    if opening:
        yield opening
    for rows, size in ((by_day(DOCUMENT_ITEM_TYPES), _DOCUMENTS_AT_ONCE), (by_day(later), _VOUCHERS_AT_ONCE)):
        for at in range(0, len(rows), size):
            yield rows[at:at + size]


def _when_all_is_in(sb: Any, client_id: str | None, year: str | None, waiting: list[dict], openings: "ImportOpenings | None") -> list[str]:
    """The last call of a run, with no items: what is worked out once everything of the file is in the books (POST-A-946)."""
    return openings(sb, client_id, year, [])[1] if waiting and openings is not None else []


def _mock_import(job_id: str, is_dry_run: bool) -> dict:
    job = _MOCK_JOBS.get(job_id, {})
    items = _MOCK_ITEMS.get(job_id, [])
    total = len(items)
    # The same WRITTEN_ITEM_TYPES rule as the real branch, so a dev run of
    # a ledger-only job does not claim to have imported it either.
    failed = sum(1 for i in items if i.get("status") == "failed")
    not_written: dict[str, int] = {}
    for i in items:
        if i.get("status") != "failed" and i.get("item_type") not in WRITTEN_ITEM_TYPES:
            t = i.get("item_type") or "item"
            not_written[t] = not_written.get(t, 0) + 1
    writable = total - failed - sum(not_written.values())
    message = _not_written_sentence(not_written) if not_written else None
    report = {
        "total": total,
        "imported": writable if not is_dry_run else 0,
        "failed": failed,
        "skipped": (total - failed) if is_dry_run else sum(not_written.values()),
        "not_written": sum(not_written.values()),
        "is_dry_run": is_dry_run,
        "message": message,
    }
    job["status"] = "completed" if not is_dry_run else "previewing"
    job["imported_items"] = report["imported"]
    job["failed_items"] = failed
    job["is_dry_run"] = is_dry_run
    job["import_audit_log"] = _summary_entry(job["status"], message)
    job["dry_run_report"] = report if is_dry_run else None
    return report


def _run_sentence(failed_now: int, first_failure: str | None, invalid: int, not_written: dict[str, int], said: list[str]) -> str | None:
    # What the CA is told about this run, in words. The counts alone cannot
    # say WHY, and "3 failed" with no reason sends somebody to the logs they
    # cannot read. Each part is a different fact with a different remedy.
    parts: list[str] = []
    if failed_now:
        parts.append(
            f"{failed_now} item{'' if failed_now == 1 else 's'} could not be "
            f"imported. The first — {first_failure}")
    if invalid:
        parts.append(
            f"{invalid} item{'' if invalid == 1 else 's'} failed validation when "
            "the export was parsed and "
            f"{'was' if invalid == 1 else 'were'} not attempted.")
    if not_written:
        parts.append(_not_written_sentence(not_written))
    parts.extend(said)
    return " ".join(parts) or None


def execute_import(
    firm_id: str,
    job_id: str,
    actor_id: str,
    is_dry_run: bool = True,
    openings: "ImportOpenings | None" = None,
) -> dict:
    """
    Execute the import. If is_dry_run=True, validates but does not write.
    Returns import report.

    `openings(db, client_id, financial_year, items)` brings in the parties' balances, unpaid bills and the stock once every party of the job exists, and answers
    what became of each item. A live job that holds one and is given no way to write it is refused, never reported as done.
    """
    if _USE_MOCK:
        return _mock_import(job_id, is_dry_run)

    sb = _supabase()
    # Firm-scoped job fetch: gives the importer the job's target client_id
    # (customers/vendors need it) and doubles as the ownership check.
    job_res = sb.table("tally_migration_jobs").select("id, client_id, target_financial_year").eq(
        "id", job_id
    ).eq("firm_id", firm_id).execute().data
    if not job_res:
        raise ValueError("Migration job not found")
    job_client_id = job_res[0].get("client_id")

    items = _all_items(sb, job_id, firm_id)
    waiting: list[dict] = []        # what is written once every party exists

    from core.exceptions import document_failure_detail

    imported = 0
    failed = 0
    skipped = 0
    # Failures THIS RUN, as opposed to items that failed validation at parse
    # time and were never attempted — the two are different sentences.
    failed_now = 0
    first_failure: str | None = None
    not_written: dict[str, int] = {}
    audit_log = []

    if not is_dry_run:
        # Mark the job running BEFORE the first write, so a caller polling the
        # job can tell "in progress" from "never started" — and so a crash
        # leaves evidence rather than a job stuck looking pending. The audit
        # log is a PER-RUN record (the final update replaces it), so it is
        # emptied here too: a re-run that is going fine must not keep showing
        # the sentence about why the last one did not. The items keep their
        # own statuses, which is what makes the run resumable.
        privileged_for(sb).table("tally_migration_jobs").update({
            "status": "importing",
            "import_audit_log": [],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", job_id).eq("firm_id", firm_id).execute()

    for processed, item in enumerate(items, start=1):
        if item["status"] == "failed":
            failed += 1
            continue

        # Counted in BOTH modes: the dry run is where the CA decides, so it is
        # where they most need to learn that part of the export goes nowhere.
        # No write for it — it is a fact about the importer, not the item.
        if item.get("item_type") not in WRITTEN_ITEM_TYPES:
            t = item.get("item_type") or "item"
            not_written[t] = not_written.get(t, 0) + 1
            skipped += 1
            continue

        if is_dry_run:
            skipped += 1
            continue

        # ALREADY DONE — this is what makes the import resumable. Each item is
        # marked the instant it lands, so a run killed by a deploy, an OOM or a
        # free-tier spin-down can simply be started again: the finished items
        # are skipped and the remainder proceeds. Without this, re-running after
        # a partial import would duplicate every record it had already created,
        # which on a CA's books is worse than the original failure.
        if item["status"] == "imported":
            imported += 1
            continue

        if item["item_type"] in OPENING_ITEM_TYPES:
            waiting.append(item)
            continue

        try:
            created_id, created_type = _import_single_item(firm_id, job_client_id, item, sb)
            # created_record_type is what rollback_migration deletes from —
            # it was never written before, making every rollback a silent
            # no-op (R2.2 investigation finding).
            privileged_for(sb).table("tally_migration_items").update({
                "status": "imported",
                "created_record_id": created_id,
                "created_record_type": created_type,
            }).eq("id", item["id"]).eq("firm_id", firm_id).execute()
            imported += 1
            audit_log.append({"item_id": item["id"], "status": "imported", "record_id": created_id})
        except Exception as e:
            # A sentence, not str(e): for a database refusal str() is the whole
            # APIError payload with the reason buried inside a dict repr.
            reason = document_failure_detail(
                e, action=f"import this {item.get('item_type') or 'item'}")
            privileged_for(sb).table("tally_migration_items").update({
                "status": "failed",
                "error_message": reason,
            }).eq("id", item["id"]).eq("firm_id", firm_id).execute()
            failed += 1
            failed_now += 1
            if first_failure is None:
                name = (item.get("tally_data") or {}).get("name") or item.get("tally_id")
                first_failure = f"{name}: {reason}" if name else reason
            audit_log.append({"item_id": item["id"], "status": "failed", "error": reason})

        # Heartbeat. A long import is otherwise indistinguishable from a hung
        # one — the CA watching the screen sees the same thing either way, and
        # so does anyone debugging it. Every _PROGRESS_EVERY items, not every
        # item, so progress reporting cannot itself double the round trips.
        if not is_dry_run and processed % _PROGRESS_EVERY == 0:
            _heartbeat(sb, firm_id, job_id, imported, failed)

    said: list[str] = []
    for part in _in_turns(waiting):
        if openings is None:
            raise ValueError("This job holds opening balances, unpaid bills, stock or vouchers and was run without a way to write them.")
        outcomes, more = openings(sb, job_client_id, job_res[0].get("target_financial_year"), part)
        said.extend(s for s in more if s not in said)
        wrote, went_wrong = _mark_outcomes(sb, firm_id, part, outcomes, audit_log)
        imported += wrote
        failed += len(went_wrong)
        failed_now += len(went_wrong)
        first_failure = first_failure or (went_wrong[0] if went_wrong else None)
        _heartbeat(sb, firm_id, job_id, imported, failed)

    said.extend(_when_all_is_in(sb, job_client_id, job_res[0].get("target_financial_year"), waiting, openings))
    message = _run_sentence(failed_now, first_failure, failed - failed_now, not_written, said)

    if is_dry_run:
        final_status = "previewing"
    else:
        # `error` only where the run achieved nothing and something went wrong
        # — a job with imported records is `completed` (and can be rolled
        # back) even if some items failed; the message names those.
        final_status = "error" if (failed_now and not imported) else "completed"

    # The payload stays a LITERAL: tests/test_backend_columns_exist_pg counts a
    # payload reached through a name as unreadable, against an exact budget.
    privileged_for(sb).table("tally_migration_jobs").update({
        "status": final_status,
        "imported_items": imported,
        "failed_items": failed,
        # The run's sentence goes LAST (see _summary_entry). Written on a dry
        # run too: it describes the job as it now stands (what a live run
        # would leave unwritten), and a stale sentence from an earlier run must
        # not outlive the run it was about.
        "import_audit_log": audit_log + _summary_entry(final_status, message),
        "is_dry_run": is_dry_run,
        "completed_at": datetime.now(timezone.utc).isoformat() if not is_dry_run else None,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", job_id).eq("firm_id", firm_id).execute()

    return {
        "total": len(items),
        "imported": imported,
        "failed": failed,
        "skipped": skipped,
        "not_written": sum(not_written.values()),
        "message": message,
        "is_dry_run": is_dry_run,
        "audit_log": audit_log,
    }


def run_import_detached(firm_id: str, job_id: str, actor_id: str, openings: "ImportOpenings | None" = None) -> None:
    """execute_import for a caller that is no longer waiting — the background
    entry point.

    WHY THE IMPORT CANNOT RUN IN THE REQUEST
        It used to. gunicorn runs with `--timeout 120`, and the import does two
        round trips per item (insert the record, mark the item). At the ~50 ms
        Singapore↔Mumbai round trip that is roughly 100 ms an item, so the
        worker was killed somewhere past ~1,200 items — mid-write, with no
        report and no explanation. A CA importing years of a real practice is
        well past that on the first attempt, which made this the single most
        likely thing to fail on first contact with a paying customer.

        It also held the ONLY worker for its whole duration, so the app was
        unresponsive to everyone else while one person imported.

    WHICH DATABASE ROLE THIS RUNS AS
        ⚠️ This used to say `service_role`, "because the caller's JWT is gone by
        the time this runs". It is NOT gone. A FastAPI background task is run
        by the response inside the request's own context, so the ContextVar
        core.supabase_client reads is still set — measured, not assumed — and
        under USE_USER_JWT the import runs as the CALLER (`authenticated`, RLS
        enforced). That is kept deliberately: customers and vendors carry
        RESTRICTIVE role policies (`client:write`) that the endpoint's own
        `accounting:approve` does not imply once per-person overrides exist, and
        service_role would skip them. All four tables grant `authenticated`
        the writes this needs.

        The one consequence to know: a JWT lives about an hour, and an import
        long enough to outlive it starts failing mid-run. Nothing is lost —
        every item is marked as it lands, so re-running resumes — and the
        failure mark below does not depend on that JWT.

        Authorization is not weakened either way. The endpoint has already run
        rbac("accounting", "approve") and _assert_job_scope, and every query
        below is still filtered by firm_id.

    FAILURE
        Any exception marks the job `error` with a SENTENCE (the audit log's
        summary entry — see _summary_entry for why not `error_message`),
        because the alternative is a job that sits at `importing` for ever and
        tells nobody why. That write goes through the SERVICE client on purpose:
        if the caller's client is what failed (an expired JWT, a refused grant),
        marking the failure through the same client fails the same way and the
        job is stuck again. It is one UPDATE of one job row, by id AND firm_id,
        after the endpoint's checks — nothing a caller can widen. The items
        already imported keep their own `imported` status, so re-running
        resumes rather than duplicating.
    """
    try:
        execute_import(firm_id=firm_id, job_id=job_id, actor_id=actor_id,
                       is_dry_run=False, openings=openings)
    except Exception as e:
        _logger.exception("Detached import failed (job %s)", job_id)
        from core.exceptions import document_failure_detail
        reason = document_failure_detail(e, action="finish the Tally import")
        now = datetime.now(timezone.utc).isoformat()
        if _USE_MOCK:
            job = _MOCK_JOBS.get(job_id)
            if job and job.get("firm_id") == firm_id:
                job.update({"status": "error", "updated_at": now,
                            "import_audit_log": _summary_entry("error", reason)})
            return
        try:
            _service_supabase().table("tally_migration_jobs").update({
                # 'error', not 'failed'. Production's status CHECK admits ten
                # values and 'failed' is not among them, so this UPDATE was
                # refused there and the refusal swallowed by the except below —
                # leaving a crashed import stuck at 'importing' for ever, which
                # is the one thing this handler exists to prevent. The frontend
                # (apps/web/app/migration/page.tsx) has no 'failed' branch
                # either; 'error' is the value both it and production speak.
                "status": "error",
                # A LIST with the sentence as its summary entry. It used to be
                # `{"error": str(e)}` — a DICT in a column that holds a per-run
                # list, carrying the raw exception, read by no screen. The
                # run's own per-item entries are not lost: every item records
                # its status on its own row, which is what a re-run resumes from.
                "import_audit_log": _summary_entry("error", reason),
                "updated_at": now,
            }).eq("id", job_id).eq("firm_id", firm_id).execute()
        except Exception:
            _logger.exception("Could not even mark job %s failed", job_id)


def _import_single_item(
    firm_id: str, client_id: str | None, item: dict, sb: Any
) -> tuple[str | None, str | None]:
    """Import a single Tally item into CAflow tables. Returns
    (created_record_id, created_record_table) — the table name is persisted on
    the item so rollback knows where to delete from.

    customers/vendors are PER-CLIENT masters (client_id NOT NULL, migration
    049), so those item types require the job to target a client — refused
    with a clear error instead of an opaque NOT NULL violation."""
    item_type = item["item_type"]
    data = item.get("tally_data", {})

    if item_type in ("customer", "vendor") and not client_id:
        raise ValueError(
            f"Cannot import {item_type}s: this migration job has no target "
            "client. Create the job with a client_id to import customer/"
            "vendor masters."
        )

    # Resolved AGAIN here rather than read off the stored item, so that
    # `tally_data` keeps what the export actually said and this insert writes
    # only what may be written. One rule asked twice — the same discipline
    # fx_revaluation's plan() and revalue() share, so what the preview names
    # withheld is what the import withholds.
    #
    # THE TWO BRANCHES ARE NOT COLLAPSED, and the payload is NOT bound to a
    # name, however much both invite it. `tests/test_backend_columns_exist_pg`
    # reads every reference in apps/api against the REAL SCHEMA as a string and
    # counts what it cannot read against an EXACT budget: a table reached
    # through a variable is unreadable, and so is an insert whose payload is a
    # name. Collapsing these two cost one, binding the dict cost two, and both
    # stop these writes being schema-checked at all. Same reason
    # domain/firm/identity's three projections are written out at their call
    # sites rather than shared through a constant.
    if item_type == "customer":
        resolved = party_identifiers.resolve(data.get("gstin"), data.get("pan"))
        res = db_provider.privileged_for(sb).table("customers").insert({
            "firm_id": firm_id,
            "client_id": client_id,
            "name": data.get("name", ""),
            "gstin": resolved.gstin,
            "pan": resolved.pan,
            "email": data.get("email"),
            "phone": data.get("phone") or None,
            "address": data.get("address"),
            "state": data.get("state") or None,
            "state_code": party_identifiers.state_code_for(data.get("state"), resolved.gstin, data.get("country"))[0],
            "pincode": data.get("pincode") or None,
            "credit_days": 30 if data.get("credit_days") is None else data["credit_days"],
        }).execute()
        return (res.data[0]["id"] if res.data else None), "customers"

    if item_type == "vendor":
        resolved = party_identifiers.resolve(data.get("gstin"), data.get("pan"))
        res = sb.table("vendors").insert({
            "firm_id": firm_id,
            "client_id": client_id,
            "name": data.get("name", ""),
            "gstin": resolved.gstin,
            "pan": resolved.pan,
            "email": data.get("email"),
            "phone": data.get("phone") or None,
            "address": data.get("address"),
            "state": data.get("state") or None,
            "state_code": party_identifiers.state_code_for(data.get("state"), resolved.gstin, data.get("country"))[0],
            "pincode": data.get("pincode") or None,
            "credit_days": data.get("credit_days"),
            "gst_registration_status": "unregistered" if data.get("unregistered") and not resolved.gstin else None,
        }).execute()
        return (res.data[0]["id"] if res.data else None), "vendors"

    # Not reached from execute_import for these: WRITTEN_ITEM_TYPES keeps every
    # other type out of this function and reports it as NOT WRITTEN, because a
    # (None, None) here used to be counted as a successful import.
    return None, None


def waiting_documents(firm_id: str, job_id: str, drafts: Callable[[Any, list[dict]], list[dict]]) -> list[dict]:
    """The invoices and bills this job made that are still drafts, in the order they go in the books (`drafts(db, items)` says which), then the receipts and
    payments that wait for them, in the order of their days."""
    if _USE_MOCK:
        return []
    sb = _supabase()
    items = _all_items(sb, job_id, firm_id, columns="id, item_type, tally_id, tally_data, created_record_id, created_record_type", status="imported")
    made = [i for i in items if i["item_type"] in DOCUMENT_ITEM_TYPES and i.get("created_record_id")]
    money = sorted((i for i in items if i.get("created_record_type") == WAITING), key=lambda i: (i["tally_data"]["date"], str(i["tally_id"])))
    return (drafts(sb, made) if made else []) + money


def post_documents_detached(firm_id: str, job_id: str, waiting: list[dict], post: Callable[[list[dict], Callable[[str], None]], str]) -> None:
    """Put these drafts in the books for a caller that is no longer waiting, and leave on the job what became of them. `post(waiting, told)` does it."""
    def say(status: str, sentence: str) -> None:
        # The service client, for the reason `run_import_detached` gives: the caller's own may be what failed.
        _service_supabase().table("tally_migration_jobs").update({
            "status": status, "import_audit_log": _summary_entry(status, sentence), "updated_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", job_id).eq("firm_id", firm_id).execute()

    say("importing", f"Putting {len(waiting)} in the books.")
    try:
        sentence = post(waiting, lambda so_far: say("importing", so_far))
    except Exception as e:
        _logger.exception("Putting the documents of job %s in the books stopped", job_id)
        from core.exceptions import document_failure_detail
        sentence = document_failure_detail(e, action="put these in the books")
    say("completed", sentence)


#: The tables the importer writes, and so the only ones a rollback deletes from — never a caller-influenced name (defence in depth around the
#: dynamic .table()).
_ROLLBACK_TABLES = ("customers", "vendors")
_ROLLBACK_CHUNK = 100


def _kept_sentence(deleted: int, kept: list[tuple[str, list[str]]]) -> str:
    total, n = deleted + len(kept), len(kept)
    shown = "; ".join(f"{name} ({', '.join(why)})" for name, why in kept[:20]) + (f"; and {n - 20} more" if n > 20 else "")
    return (f"{deleted} of the {total} records this import created {'was' if deleted == 1 else 'were'} deleted. "
            f"{n} {'was' if n == 1 else 'were'} kept, because something has been recorded against {'it' if n == 1 else 'them'} since and would have gone "
            f"with {'it' if n == 1 else 'them'}: {shown}.")


def _delete_parties(sb, firm_id: str, table: str, items: list[dict]) -> tuple[list[dict], list[dict]]:
    """(the items whose record is gone, the items whose record the database would not delete). A chunk at a time; a chunk that is refused is
    tried one record at a time, so one party something else points at does not hold back the other ninety-nine."""
    def delete(ids: list[str]) -> None:
        db = db_provider.privileged_for(sb)
        if table == "customers":
            db.table("customers").delete().eq("firm_id", firm_id).in_("id", ids).execute()
        elif table == "vendors":
            db.table("vendors").delete().eq("firm_id", firm_id).in_("id", ids).execute()
        else:
            raise ValueError(f"A rollback does not delete from {table}")

    gone: list[dict] = []
    refused: list[dict] = []
    for at in range(0, len(items), _ROLLBACK_CHUNK):
        chunk = items[at:at + _ROLLBACK_CHUNK]
        try:
            delete([i["created_record_id"] for i in chunk])
            gone.extend(chunk)
        except Exception as e:                                                      # noqa: BLE001 - each is tried alone below
            _logger.warning("Rollback of %d %s together was refused, trying each: %s", len(chunk), table, e)
            for item in chunk:
                try:
                    delete([item["created_record_id"]])
                    gone.append(item)
                except Exception as one:                                            # noqa: BLE001 - kept, and named to the CA
                    _logger.warning("Rollback kept %s %s: %s", table, item["created_record_id"], one)
                    refused.append(item)
    return gone, refused


def rollback_migration(firm_id: str, job_id: str, actor_id: str,
                       recorded_against: Callable[[Any, str, list[str]], dict[str, list[str]]],
                       take_back: Callable[[Any, "str | None", list[dict]], tuple[set[str], list[tuple[str, list[str]]]]] | None = None) -> dict:
    """Delete the records this import job created, except one that something has been recorded against since.

    ⚠️ EVERY KEY THAT POINTS AT A PARTY IS `ON DELETE CASCADE` (POST-A-942). This used to delete every party the job created and ask nothing, so a
    customer invoiced after the import took its invoices, receipts and notes with it while their journal entries stayed posted, and the screen
    promised that they were not touched. `recorded_against(db, table, ids)` says which parties have something, in words (the router binds it to
    the two lists a permanent delete asks); one it cannot answer for raises, and nothing is deleted.

    The opening balances, unpaid bills and stock the job brought in are taken back first (`take_back(db, client_id, items)`), or every party would be
    kept for the very records this job gave it. A bill something was settled against since is kept, with its balance and its party.

    What is deleted goes back to `validated` with no record named, so a second rollback asks only about what is left and a later import can
    create it again; the job stays `completed`, with the sentence, until nothing of it is left."""
    if _USE_MOCK:
        job = _MOCK_JOBS.get(job_id, {})
        job["status"] = "rolled_back"
        job["rolled_back_at"] = datetime.now(timezone.utc).isoformat()
        job["rolled_back_by"] = actor_id
        _MOCK_ITEMS[job_id] = []
        return {"rolled_back": True, "message": "Rollback completed"}

    sb = _supabase()
    # Ownership check FIRST: without it, any authenticated user who guessed a
    # job id could delete another firm's imported customers/vendors and flip
    # their job to rolled_back (R2.2 investigation finding — cross-tenant
    # destructive action; RLS is the backstop, this is the primary guard).
    job = sb.table("tally_migration_jobs").select("id, client_id").eq("id", job_id).eq(
        "firm_id", firm_id
    ).execute().data
    if not job:
        raise ValueError("Migration job not found")

    # Get all created records — firm-scoped and PAGED, matching every other item
    # read. Unpaged, a rollback stopped after 1000 deletions and reported done,
    # leaving the remainder of a bad import in the books permanently.
    created = _all_items(
        sb, job_id, firm_id,
        columns="id, item_type, tally_id, tally_data, created_record_id, created_record_type", status="imported",
    )
    by_table = {t: [i for i in created if i.get("created_record_type") == t and i.get("created_record_id")] for t in _ROLLBACK_TABLES}

    def ask() -> dict[str, dict[str, list[str]]]:
        return {t: recorded_against(sb, t, [i["created_record_id"] for i in rows]) if rows else {} for t, rows in by_table.items()}

    def give_back(items: list[dict]) -> None:
        for at in range(0, len(items), _ROLLBACK_CHUNK):
            privileged_for(sb).table("tally_migration_items").update({
                "status": "validated", "created_record_id": None, "created_record_type": None,
            }).eq("firm_id", firm_id).in_("id", [i["id"] for i in items[at:at + _ROLLBACK_CHUNK]]).execute()

    give_back([i for i in created if i.get("created_record_type") == WAITING])      # in nothing yet, so there is nothing to take off

    # Asked of BOTH kinds before anything is changed, so a table that cannot be read stops the whole rollback and not half of it.
    against = ask()
    deleted = 0
    kept: list[tuple[str, list[str]]] = []
    opened = [i for i in created if i["item_type"] in OPENING_ITEM_TYPES and i.get("created_record_id")]
    if opened:
        if take_back is None:
            raise ValueError("This import brought in opening balances, unpaid bills or stock, and no way to take them back was given.")
        undone, kept = take_back(sb, job[0].get("client_id"), opened)
        give_back([i for i in opened if i["id"] in undone])
        deleted = len(undone)
        against = ask()             # the bills and balances just taken back no longer hold their party
    for table, rows in by_table.items():
        held = against[table]
        gone, refused = _delete_parties(sb, firm_id, table, [i for i in rows if str(i["created_record_id"]) not in held])
        deleted += len(gone)
        kept += [(i.get("tally_id") or "one without a name", held[str(i["created_record_id"])]) for i in rows if str(i["created_record_id"]) in held]
        kept += [(i.get("tally_id") or "one without a name", ["another record that names it"]) for i in refused]
        give_back(gone)

    now = datetime.now(timezone.utc).isoformat()
    if kept:
        message = _kept_sentence(deleted, sorted(kept))
        privileged_for(sb).table("tally_migration_jobs").update({
            "imported_items": len(kept),
            "import_audit_log": _summary_entry("completed", message),
            "updated_at": now,
        }).eq("id", job_id).eq("firm_id", firm_id).execute()
        return {"rolled_back": False, "records_deleted": deleted, "records_kept": len(kept), "message": message}

    privileged_for(sb).table("tally_migration_jobs").update({
        "status": "rolled_back",
        "rolled_back_at": now,
        "rolled_back_by": actor_id,
    }).eq("id", job_id).eq("firm_id", firm_id).execute()

    return {"rolled_back": True, "records_deleted": deleted, "records_kept": 0}
