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
from typing import Any, Callable
from uuid import uuid4

from domain.tally import export_reader, party_identifiers
from core import db_provider
from core.db_paging import fetch_all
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
# The parser recognises six kinds of Tally item and validates all of them, but
# _import_single_item WRITES exactly two: customer and vendor masters. Every
# other kind used to fall through to `return None, None` and was then marked
# `imported` and counted in `imported_items` — so a job of one plain ledger
# finished `completed · 1 imported` with nothing created anywhere, which a CA
# reads as "my ledger is in". It is counted as NOT WRITTEN now, and the job
# says so in words.
WRITTEN_ITEM_TYPES = frozenset({"customer", "vendor"})

# The job's import_types are plural and the items' item_type singular; these
# two are the per-CLIENT masters (client_id is NOT NULL on both tables).
_CLIENT_SCOPED_IMPORT_TYPES = {"customers": "customer", "vendors": "vendor"}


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
        f"{'was' if total == 1 else 'were'} not written: this importer creates "
        "customer and vendor masters only, and does not post Tally ledgers, "
        "journals or opening balances into the books. Record those through the "
        "chart of accounts, a journal or the opening-balance screens."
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
            "import_types": import_types or ["ledgers", "journals"],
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
        "import_types": import_types or ["ledgers", "journals"],
        "target_financial_year": target_financial_year,
        "is_dry_run": True,
        "created_by": created_by,
    }
    res = sb.table("tally_migration_jobs").insert(row).execute()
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
    """What a Tally XML export holds, by kind: ledgers, journals, customers, vendors, opening_balances, masters.

    Raises `export_reader.UnreadableExport`, whose text is a sentence for the CA, for a file that is not one. It used to log the parser's error and
    return empty lists, so a file nothing could be read from came back as nought rows and no error (POST-A-930)."""
    return vars_of(export_reader.read(xml_content))


def vars_of(export: "export_reader.TallyExport") -> dict[str, list[dict]]:
    return {kind: getattr(export, kind) for kind in ("ledgers", "journals", "customers", "vendors", "opening_balances", "masters")}


def reading_notes(export: "export_reader.TallyExport", import_types: list[str], items: list[dict]) -> list[str]:
    """What the CA is told about a file that was read: nothing in it is of the kinds they chose, and what in it was not read."""
    notes = []
    if not items:
        held = ", ".join(f"{len(rows)} {kind.replace('_', ' ')[:-1 if len(rows) == 1 else None]}" for kind, rows in vars_of(export).items() if rows)
        held = held or "none of the kinds that can be imported"
        chosen = " and ".join(t.replace("_", " ") for t in import_types) or "nothing"
        notes.append(f"Nothing in this file can be imported for this job. The job brings in {chosen}; the file holds {held}.")
    if export.unread_vouchers:
        n = len(export.unread_vouchers)
        shown = ", ".join(export.unread_vouchers[:10]) + (f" and {n - 10} more" if n > 10 else "")
        notes.append(f"{n} voucher{'' if n == 1 else 's'} in this file {'is' if n == 1 else 'are'} laid out in a way that is not read yet, so "
                     f"{'it is' if n == 1 else 'they are'} not in the counts here: {shown}.")
    return notes


# ── Validation ────────────────────────────────────────────────────────────────

def validate_migration_data(
    parsed: dict[str, list[dict]],
    import_types: list[str],
) -> tuple[list[dict], list[str]]:
    """
    Validate parsed Tally data before import.
    Returns (items, errors).
    """
    items: list[dict] = []
    errors: list[str] = []

    if "ledgers" in import_types or "masters" in import_types:
        for ledger in parsed.get("ledgers", []):
            item = {
                "item_type": "ledger",
                "tally_id": ledger.get("tally_id"),
                "tally_data": ledger,
                "status": "validated",
                "validation_errors": [],
            }
            if not ledger.get("name"):
                item["status"] = "failed"
                item["validation_errors"].append("Ledger name is required")
                errors.append(f"Ledger missing name: {ledger}")
            items.append(item)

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

    if "journals" in import_types:
        for j in parsed.get("journals", []):
            lines = j.get("lines", [])
            total_debit = sum(l["amount_paise"] for l in lines if l["is_debit"])
            total_credit = sum(l["amount_paise"] for l in lines if not l["is_debit"])
            item = {
                "item_type": "journal",
                "tally_id": j.get("tally_id"),
                "tally_data": j,
                "status": "validated",
                "validation_errors": [],
            }
            if abs(total_debit - total_credit) > 1:  # 1 paise tolerance
                item["status"] = "failed"
                item["validation_errors"].append(
                    f"Journal not balanced: Dr={rupee_text(total_debit)} Cr={rupee_text(total_credit)}"
                )
                errors.append(f"Unbalanced journal {j.get('tally_id')}")
            items.append(item)

    if "opening_balances" in import_types:
        for ob in parsed.get("opening_balances", []):
            items.append({
                "item_type": "opening_balance",
                "tally_id": ob.get("ledger_name"),
                "tally_data": ob,
                "status": "validated",
                "validation_errors": [],
            })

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
        sb.table("tally_migration_items").insert(rows[i:i + _INSERT_CHUNK]).execute()
    sb.table("tally_migration_jobs").update({
        "total_items": len(items),
        "status": "previewing",
        "updated_at": datetime.now(timezone.utc).isoformat(),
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
    for item in items:
        t = item["item_type"]
        by_type.setdefault(t, []).append(item)
        if item.get("status") == "failed":
            errors_count += 1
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
        "can_import": errors_count == 0,
        # NOT counted in error_count and deliberately not blocking: the party
        # is imported without the identifier, so there is nothing to fix before
        # importing — domain/tally/party_identifiers records why.
        "withheld_identifiers": withheld,
    }


def execute_import(
    firm_id: str,
    job_id: str,
    actor_id: str,
    is_dry_run: bool = True,
) -> dict:
    """
    Execute the import. If is_dry_run=True, validates but does not write.
    Returns import report.
    """
    if _USE_MOCK:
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

    sb = _supabase()
    # Firm-scoped job fetch: gives the importer the job's target client_id
    # (customers/vendors need it) and doubles as the ownership check.
    job_res = sb.table("tally_migration_jobs").select("id, client_id").eq(
        "id", job_id
    ).eq("firm_id", firm_id).execute().data
    if not job_res:
        raise ValueError("Migration job not found")
    job_client_id = job_res[0].get("client_id")

    items = _all_items(sb, job_id, firm_id)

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
        sb.table("tally_migration_jobs").update({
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

        try:
            created_id, created_type = _import_single_item(firm_id, job_client_id, item, sb)
            # created_record_type is what rollback_migration deletes from —
            # it was never written before, making every rollback a silent
            # no-op (R2.2 investigation finding).
            sb.table("tally_migration_items").update({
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
            sb.table("tally_migration_items").update({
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
            try:
                sb.table("tally_migration_jobs").update({
                    "imported_items": imported,
                    "failed_items": failed,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }).eq("id", job_id).eq("firm_id", firm_id).execute()
            except Exception as e:  # progress is not the job — never fail on it
                _logger.warning("Import progress update failed (job %s): %s", job_id, e)

    # What the CA is told about this run, in words. The counts alone cannot
    # say WHY, and "3 failed" with no reason sends somebody to the logs they
    # cannot read. Each part is a different fact with a different remedy.
    parts: list[str] = []
    if failed_now:
        parts.append(
            f"{failed_now} item{'' if failed_now == 1 else 's'} could not be "
            f"imported. The first — {first_failure}")
    invalid = failed - failed_now
    if invalid:
        parts.append(
            f"{invalid} item{'' if invalid == 1 else 's'} failed validation when "
            "the export was parsed and "
            f"{'was' if invalid == 1 else 'were'} not attempted.")
    if not_written:
        parts.append(_not_written_sentence(not_written))
    message = " ".join(parts) or None

    if is_dry_run:
        final_status = "previewing"
    else:
        # `error` only where the run achieved nothing and something went wrong
        # — a job with imported records is `completed` (and can be rolled
        # back) even if some items failed; the message names those.
        final_status = "error" if (failed_now and not imported) else "completed"

    # The payload stays a LITERAL: tests/test_backend_columns_exist_pg counts a
    # payload reached through a name as unreadable, against an exact budget.
    sb.table("tally_migration_jobs").update({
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


def run_import_detached(firm_id: str, job_id: str, actor_id: str) -> None:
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
                       is_dry_run=False)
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
        }).execute()
        return (res.data[0]["id"] if res.data else None), "vendors"

    # Not reached from execute_import for these: WRITTEN_ITEM_TYPES keeps every
    # other type out of this function and reports it as NOT WRITTEN, because a
    # (None, None) here used to be counted as a successful import.
    return None, None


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
                       recorded_against: Callable[[Any, str, list[str]], dict[str, list[str]]]) -> dict:
    """Delete the records this import job created, except one that something has been recorded against since.

    ⚠️ EVERY KEY THAT POINTS AT A PARTY IS `ON DELETE CASCADE` (POST-A-942). This used to delete every party the job created and ask nothing, so a
    customer invoiced after the import took its invoices, receipts and notes with it while their journal entries stayed posted, and the screen
    promised that they were not touched. `recorded_against(db, table, ids)` says which parties have something, in words (the router binds it to
    the two lists a permanent delete asks); one it cannot answer for raises, and nothing is deleted.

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
    job = sb.table("tally_migration_jobs").select("id").eq("id", job_id).eq(
        "firm_id", firm_id
    ).execute().data
    if not job:
        raise ValueError("Migration job not found")

    # Get all created records — firm-scoped and PAGED, matching every other item
    # read. Unpaged, a rollback stopped after 1000 deletions and reported done,
    # leaving the remainder of a bad import in the books permanently.
    created = _all_items(
        sb, job_id, firm_id,
        columns="id, tally_id, created_record_id, created_record_type", status="imported",
    )
    by_table = {t: [i for i in created if i.get("created_record_type") == t and i.get("created_record_id")] for t in _ROLLBACK_TABLES}
    # Asked of BOTH kinds before anything is deleted, so a table that cannot be read stops the whole rollback and not half of it.
    against = {t: recorded_against(sb, t, [i["created_record_id"] for i in rows]) if rows else {} for t, rows in by_table.items()}

    deleted = 0
    kept: list[tuple[str, list[str]]] = []
    for table, rows in by_table.items():
        held = against[table]
        gone, refused = _delete_parties(sb, firm_id, table, [i for i in rows if str(i["created_record_id"]) not in held])
        deleted += len(gone)
        kept += [(i.get("tally_id") or "one without a name", held[str(i["created_record_id"])]) for i in rows if str(i["created_record_id"]) in held]
        kept += [(i.get("tally_id") or "one without a name", ["another record that names it"]) for i in refused]
        for at in range(0, len(gone), _ROLLBACK_CHUNK):
            sb.table("tally_migration_items").update({
                "status": "validated", "created_record_id": None, "created_record_type": None,
            }).eq("firm_id", firm_id).in_("id", [i["id"] for i in gone[at:at + _ROLLBACK_CHUNK]]).execute()

    now = datetime.now(timezone.utc).isoformat()
    if kept:
        message = _kept_sentence(deleted, sorted(kept))
        sb.table("tally_migration_jobs").update({
            "imported_items": len(kept),
            "import_audit_log": _summary_entry("completed", message),
            "updated_at": now,
        }).eq("id", job_id).eq("firm_id", firm_id).execute()
        return {"rolled_back": False, "records_deleted": deleted, "records_kept": len(kept), "message": message}

    sb.table("tally_migration_jobs").update({
        "status": "rolled_back",
        "rolled_back_at": now,
        "rolled_back_by": actor_id,
    }).eq("id", job_id).eq("firm_id", firm_id).execute()

    return {"rolled_back": True, "records_deleted": deleted, "records_kept": 0}
