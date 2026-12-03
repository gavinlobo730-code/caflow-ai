"""A scheduled report is prepared on its due day, as PDF and Excel, and waits for a person to send it (PRE-B-002, the sender's second
part: `services/scheduled_report_service.py`, `jobs/scheduled_reports_job.py`, step 10d of the daily run).

THE RULES UNDER TEST
    * The latest slot a schedule owes is prepared once: one run row, two files (PDF and spreadsheet) stored under the client's own
      scheduled-report folder at a key fixed by the schedule and the period. Running again the same day writes nothing and stores
      nothing.
    * The older slots that fell due with nothing prepared are written down as missed, each with the rule's sentence.
    * A schedule the rule blocks, and a client that is the practice's own, deleted or archived, are counted with the reason and write
      nothing.
    * A report the server refuses to make, one that fails, one too large to mail and one that could not be stored are each written down
      as prepare_failed with a sentence a person can read, never left as silence and never a half-prepared run.
    * The two files come from ONE reading of the books (`report_export_service.export_for_schedule`).
    * Nothing in the preparing half can send mail: it imports no mail module.
    * The run statuses are migration 791's CHECK, in its order; the daily run knows the job.

The database double refuses a column the schema does not have (`tests/_schema_checked_db.py`), so the run rows written here are
checked against migration 791's own columns.
"""
from __future__ import annotations

import ast
import re
from datetime import date
from pathlib import Path

import pytest

from domain.reporting import report_schedule as R
from services import report_export_service as exports
from services import scheduled_report_service as S
from tests._schema_checked_db import SchemaCheckedDB

API = Path(__file__).resolve().parents[1]
MIGRATION_791 = next(p for p in API.glob("migrations/791_*.sql") if not p.name.endswith("_rollback.sql"))

FIRM, CLIENT, SCHEDULE = "firm-1", "client-1", "sched-1"
TODAY = date(2026, 10, 5)
NOW = "2026-10-05T00:40:00+00:00"


def _client(**over) -> dict:
    return {"id": CLIENT, "firm_id": FIRM, "is_internal": False, "is_deleted": False, "is_archived": False,
            "deleted_at": None, "archived_at": None, **over}


def _schedule(**over) -> dict:
    return {"id": SCHEDULE, "firm_id": FIRM, "client_id": CLIENT, "report_type": "trial_balance", "frequency": "monthly",
            "day_of_month": 5, "is_active": True, "created_at": "2026-01-10T05:00:00+00:00",
            "counting_since": "2026-09-20T05:00:00+00:00", **over}


class _Store:
    def __init__(self, fail: bool = False):
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.fail = fail

    def upload(self, path, content, content_type, *, upsert=False):
        if self.fail:
            raise RuntimeError("storage is down")
        assert upsert, "a prepared file is written over its own key, never beside it"
        self.objects[path] = (content, content_type)


class _Made:
    def __init__(self, content: bytes, filename: str, media_type: str):
        self.content, self.filename, self.media_type = content, filename, media_type


@pytest.fixture()
def made(monkeypatch):
    """Stand in for the report itself: what was asked, and the two files it answers with."""
    calls = []

    def fake(report, formats, *, svc, db, firm_id, client_id, params=None, generated_on=None):
        calls.append({"report": report, "formats": formats, "firm_id": firm_id, "client_id": client_id, "params": params})
        return [_Made(b"%PDF-1.4 tb", "Trial Balance.pdf", "application/pdf"),
                _Made(b"PK\x03\x04 tb", "Trial Balance.xlsx", exports.XLSX_MEDIA_TYPE)][: len(formats)]
    monkeypatch.setattr(exports, "export_for_schedule", fake)
    return calls


def _db(*schedules, clients=None, runs=()) -> SchemaCheckedDB:
    return SchemaCheckedDB({"scheduled_reports": [dict(s) for s in schedules],
                            "clients": [dict(c) for c in (clients if clients is not None else [_client()])],
                            "scheduled_report_runs": [dict(r) for r in runs]})


def _prepare(db, store=None, today=TODAY):
    store = store if store is not None else _Store()
    return S.prepare_due_for_firm(db, FIRM, today=today, svc=object(), now_iso=NOW, store_for=lambda f, c: store), store


def _runs(db) -> list[dict]:
    return db.rows.get("scheduled_report_runs", [])


# ═══ The due slot is prepared once ═══════════════════════════════════════════════════════════════════════════════

def test_the_due_report_is_prepared_as_pdf_and_excel_under_the_clients_own_folder(made):
    db = _db(_schedule())
    summary, store = _prepare(db)
    assert summary["prepared"] == 1 and summary["missed"] == 0 and summary["failed"] == 0
    (run,) = _runs(db)
    assert run["status"] == S.PREPARED and run["period_key"] == "2026-09" and run["due_on"] == "2026-10-05"
    assert run["prepared_at"] == NOW and run["client_id"] == CLIENT and run["report_type"] == "trial_balance"
    assert [f["format"] for f in run["files"]] == ["pdf", "xlsx"]
    for f in run["files"]:
        assert f["path"].startswith(f"{FIRM}/{CLIENT}/{S.FOLDER}/{SCHEDULE}/2026-09/")
        assert store.objects[f["path"]][0] and f["bytes"] == len(store.objects[f["path"]][0])
    assert made == [{"report": "trial-balance", "formats": R.ATTACHMENT_FORMATS, "firm_id": FIRM, "client_id": CLIENT,
                     "params": {"as_of_date": "2026-09-30"}}]


def test_preparing_again_the_same_day_writes_nothing_and_stores_nothing(made):
    db = _db(_schedule())
    _prepare(db)
    summary, store = _prepare(db)
    assert len(_runs(db)) == 1 and store.objects == {} and len(made) == 1
    assert summary["prepared"] == 0


def test_a_run_another_worker_recorded_first_is_left_as_it_is(made):
    """The insert ignores a (schedule, period) already recorded, so the read-then-write window cannot store two."""
    db = _db(_schedule())
    other = {"firm_id": FIRM, "schedule_id": SCHEDULE, "client_id": CLIENT, "report_type": "trial_balance",
             "period_key": "2026-09", "period_label": "September 2026", "period_start": "2026-09-01",
             "period_end": "2026-09-30", "due_on": "2026-10-05", "status": S.SENT, "files": [{"format": "pdf"}],
             "prepared_at": NOW, "sent_to": ["a@t.in"], "sent_at": NOW}
    db.rows["scheduled_report_runs"] = [dict(other)]
    S._record(db, [S._run_row(FIRM, _schedule(), R.plan_for(_schedule(), today=TODAY).prepare, S.PREPARED)])
    assert _runs(db) == [other], "the sent run was overwritten by a prepared one"


def test_a_day_with_nothing_due_prepares_nothing(made):
    db = _db(_schedule())
    summary, store = _prepare(db, today=date(2026, 10, 4))
    assert summary["prepared"] == 0 and _runs(db) == [] and made == []


# ═══ What fell due while nothing ran is written down ═════════════════════════════════════════════════════════════

def test_the_older_owed_slots_are_written_down_as_missed_and_only_the_latest_is_prepared(made):
    db = _db(_schedule(counting_since="2026-06-20T05:00:00+00:00"))
    summary, _ = _prepare(db)
    by_status = {}
    for r in _runs(db):
        by_status.setdefault(r["status"], []).append(r["period_key"])
    assert by_status == {S.MISSED: ["2026-06", "2026-07", "2026-08"], S.PREPARED: ["2026-09"]}
    assert summary["missed"] == 3 and summary["prepared"] == 1
    for r in _runs(db):
        if r["status"] == S.MISSED:
            assert r["problem"].startswith("Not prepared:") and "files" not in r


# ═══ Blocked schedules and clients write nothing ═════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("schedule, client, code", [
    (_schedule(client_id=None), _client(), "no_client"),
    (_schedule(report_type="balance_sheet"), _client(), "report_unavailable"),
    (_schedule(day_of_month=31), _client(), "day_not_schedulable"),
    (_schedule(), _client(is_internal=True), "client_internal"),
    (_schedule(), _client(is_archived=True), "client_archived"),
    (_schedule(), _client(deleted_at="2026-09-01T00:00:00+00:00"), "client_deleted"),
    (_schedule(client_id="someone-else"), _client(), "client_missing"),
])
def test_a_blocked_schedule_is_counted_with_its_reason_and_writes_nothing(schedule, client, code, made):
    db = _db(schedule, clients=[client])
    summary, store = _prepare(db)
    assert summary["blocked"] == 1 and summary["blocked_reasons"] == {code: 1}
    assert _runs(db) == [] and store.objects == {} and made == []


def test_a_schedule_that_is_switched_off_is_not_read():
    db = _db(_schedule(is_active=False))
    summary, _ = _prepare(db)
    assert summary == {"schedules": 0, "prepared": 0, "missed": 0, "failed": 0, "blocked": 0, "blocked_reasons": {}}


def test_another_firms_schedule_is_not_read(made):
    db = _db(_schedule(firm_id="firm-2"))
    summary, _ = _prepare(db)
    assert summary["schedules"] == 0 and _runs(db) == []


# ═══ A report that could not be prepared says why ════════════════════════════════════════════════════════════════

def _failed_with(monkeypatch, exc: Exception) -> dict:
    def boom(*a, **k):
        raise exc
    monkeypatch.setattr(exports, "export_for_schedule", boom)
    db = _db(_schedule())
    summary, store = _prepare(db)
    (run,) = _runs(db)
    assert summary["failed"] == 1 and run["status"] == S.PREPARE_FAILED and store.objects == {}
    assert run.get("files") in (None, []) and run.get("prepared_at") is None
    return run


def test_a_report_the_server_refuses_says_the_refusal(monkeypatch):
    run = _failed_with(monkeypatch, exports.ExportRefused("This document has a row taller than one page."))
    assert run["problem"] == "This document has a row taller than one page."


def test_a_report_that_failed_says_so_in_words_and_names_where_it_can_still_be_had(monkeypatch):
    run = _failed_with(monkeypatch, RuntimeError("connection reset by peer"))
    assert "connection reset" not in run["problem"] and "Reports tab" in run["problem"]


def test_a_report_too_large_to_mail_is_not_prepared(monkeypatch):
    big = b"x" * (R.MAX_ATTACHMENT_BYTES + 1)
    monkeypatch.setattr(exports, "export_for_schedule", lambda *a, **k: [_Made(b"%PDF", "a.pdf", "application/pdf"),
                                                                          _Made(big, "a.xlsx", exports.XLSX_MEDIA_TYPE)])
    db = _db(_schedule())
    _, store = _prepare(db)
    (run,) = _runs(db)
    assert run["status"] == S.PREPARE_FAILED and "XLSX" in run["problem"] and "MB" in run["problem"]
    assert store.objects == {}


def test_a_report_that_could_not_be_stored_is_not_a_prepared_one(made):
    db = _db(_schedule())
    _prepare(db, store=_Store(fail=True))
    (run,) = _runs(db)
    assert run["status"] == S.PREPARE_FAILED and "could not be stored" in run["problem"]


# ═══ One reading of the books, two files ═════════════════════════════════════════════════════════════════════════

def test_the_pdf_and_the_spreadsheet_are_drawn_from_one_reading_of_the_books(monkeypatch):
    from domain.reporting import Account, InMemoryLedgerSource, JournalEntry, JournalLine, ReportingService
    accounts = [Account("ar", "1100", "Trade Receivables", "Asset", "Receivable", system_key="ar"),
                Account("rev", "4000", "Sales", "Revenue")]
    entries = [JournalEntry(id="e1", entry_date="2026-09-10", client_id="C", firm_id="F", entry_type="x",
                            lines=(JournalLine("ar", 1000, 0), JournalLine("rev", 0, 1000)),
                            created_at="2026-09-10T00:00:00", reference_no="INV/1", narration="Sale")]
    svc = ReportingService(InMemoryLedgerSource(accounts=accounts, entries=entries))
    reads = []
    original = svc.trial_balance

    def counting(*a, **k):
        reads.append(1)
        return original(*a, **k)
    svc.trial_balance = counting
    monkeypatch.setattr(exports, "load_holder", lambda db, f, c: {"client_name": "Client C"})
    monkeypatch.setattr(exports, "load_firm", lambda db, f: {"name": "Firm F"})
    files = exports.export_for_schedule("trial-balance", R.ATTACHMENT_FORMATS, svc=svc, db=None, firm_id="F",
                                        client_id="C", params=R.export_params("trial_balance", R._month_period(2026, 9)))
    assert len(reads) == 1
    assert [f.media_type for f in files] == [exports.PDF_MEDIA_TYPE, exports.XLSX_MEDIA_TYPE]
    assert files[0].content.startswith(b"%PDF") and files[1].content.startswith(b"PK")
    with pytest.raises(exports.ExportRefused):
        exports.export_for_schedule("trial-balance", ("csv",), svc=svc, db=None, firm_id="F", client_id="C")
    with pytest.raises(exports.ExportRefused):
        exports.export_for_schedule("nonsense", ("pdf",), svc=svc, db=None, firm_id="F", client_id="C")


# ═══ What the preparing half is not ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("module", ["services/scheduled_report_service.py", "jobs/scheduled_reports_job.py"])
def test_the_preparing_half_cannot_send_mail(module):
    tree = ast.parse((API / module).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    mail = {m for m in imported if re.search(r"mail|outbox|resend|smtp|notification", m)}
    assert not mail, f"{module} imports {mail}: the preparing half must not be able to send"


def test_the_run_statuses_are_the_migrations_and_the_daily_run_knows_the_job():
    sql = MIGRATION_791.read_text(encoding="utf-8")
    check = re.search(r"scheduled_report_runs_status_is_known\s+CHECK \(status IN \(([^)]*)\)\)", sql)
    assert tuple(re.findall(r"'([a-z_]+)'", check.group(1))) == S.RUN_STATUSES
    from jobs import scheduler
    assert "scheduled_reports" in scheduler.KNOWN_JOBS


def test_the_job_skips_without_a_database_and_for_an_inactive_firm(monkeypatch):
    import jobs.memory_job as memory
    import jobs.scheduled_reports_job as job
    monkeypatch.setattr(job, "_USE_MOCK", True)
    assert job.run_scheduled_reports_for_firm(FIRM) == {"skipped": "no database"}
    monkeypatch.setattr(job, "_USE_MOCK", False)
    monkeypatch.setattr(memory, "is_firm_active", lambda f: False)
    assert job.run_scheduled_reports_for_firm(FIRM) == {"skipped": "firm inactive"}
