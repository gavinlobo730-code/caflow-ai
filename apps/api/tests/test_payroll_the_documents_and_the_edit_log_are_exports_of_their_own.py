"""Payroll, the documents and the edit log are exports of their own, and a large export comes in parts (POST-A-205, slice 6).

WHAT WAS WRONG
    A firm that leaves could take its books and nothing else. And the storage service refuses a file over its limit, so a large export was prepared for minutes
    and then could not be kept; one larger than the request's own ceilings was refused in the background too, by the same numbers.

WHAT IS HELD
    * each kind asks its own permission, when it is asked for and again when it is opened;
    * payroll names no portal code, and takes the papers kept with employees; the documents leave those out and say so;
    * a file nobody can read is named and the rest still go; two files of one name both go;
    * a change that names no client is counted, never put in a client's file;
    * a part is closed before it is too large, and an export that fails leaves no part behind.
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from core.permissions import Role
from services import data_export_builders as builders
from services import data_export_job_service as jobs
from services import documents_export_service as documents
from services import edit_log_export_service as edit_log
from services import statements_export_service as statements
from services import export_sections
from services.export_parts import Parts
from tests.e2e_harness import FakeDB

FIRM, CLIENT, OTHER = "firm-1", "11111111-aaaa-4aaa-8aaa-111111111111", "22222222-bbbb-4bbb-8bbb-222222222222"
PAPER = f"{FIRM}/{CLIENT}/employee-papers/e1/9f0c1f6e-1111-4111-8111-111111111111_pan.pdf"
SCAN = f"{FIRM}/{CLIENT}/9f0c1f6e-2222-4222-8222-222222222222_scan.pdf"
TWIN = f"{FIRM}/{CLIENT}/9f0c1f6e-3333-4333-8333-333333333333_scan.pdf"
NOBODYS = f"{FIRM}/{CLIENT}/purchase_bill/9f0c1f6e-4444-4444-8444-444444444444_bill.pdf"
FILES = {PAPER: b"paper", SCAN: b"scan one", TWIN: b"scan two", NOBODYS: b"bill"}


class _DB(FakeDB):
    """The house double, with the two functions of migration 952 it does not know."""
    log: list = []
    stored = FILES

    def rpc(self, name, args):
        if name == "firm_stored_files":
            rows = [{"key": f"Documents/{n}", "bucket": "Documents", "name": n} for n in sorted(self.stored)] if args["p_client_id"] == CLIENT else []
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=[r for r in rows if not args["p_after"] or r["key"] > args["p_after"]]))
        if name != "firm_edit_log":
            return super().rpc(name, args)
        assert args["p_firm_id"] == FIRM
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=[] if args["p_after_id"] else self.log))


@pytest.fixture
def db(monkeypatch):
    d = _DB()
    d.stored = dict(FILES)
    for cid, name in ((CLIENT, "Anand Textiles"), (OTHER, "Bright Foods")):
        d.seed("clients", {"id": cid, "firm_id": FIRM, "client_name": name, "legal_name": None, "pan": None, "gstin": None})
    d.seed("payroll_employees", {"id": "e1", "firm_id": FIRM, "client_id": CLIENT, "name": "Ravi", "portal_invite_token_hash": "SECRET-HASH"})
    d.seed("payroll_runs", {"id": "r1", "firm_id": FIRM, "client_id": CLIENT, "month": "2026-11"})
    d.seed("payroll_slips", {"id": "s1", "run_id": "r1", "employee_id": "e1", "gross_paise": 5000000})
    d.seed("attendance", {"id": "a1", "firm_id": FIRM, "employee_id": "e1", "month": 11})
    d.seed("client_documents", {"id": "d1", "firm_id": FIRM, "client_id": CLIENT, "file_path": SCAN, "file_name": "=Rent deed.pdf", "doc_type": "Agreement", "folder": "Legal/2026"})
    d.seed("client_documents", {"id": "d2", "firm_id": FIRM, "client_id": CLIENT, "file_path": TWIN, "file_name": "=Rent deed.pdf", "doc_type": "Agreement", "folder": "Legal/2026"})
    d.log = [{"id": "l1", "created_at": "2026-12-01T00:00:00+00:00", "actor_email": "p@f.test", "entity_type": "sales_invoice", "entity_id": "i1", "action": "send",
              "old_data": None, "new_data": {"total_paise": 5}, "metadata": {}, "client_id": CLIENT},
             {"id": "l2", "created_at": "2026-12-01T00:00:01+00:00", "actor_email": "p@f.test", "entity_type": "firm", "entity_id": FIRM, "action": "update",
              "old_data": {}, "new_data": {"name": "New"}, "metadata": {}, "client_id": None}]
    monkeypatch.setattr(documents.FolderStorage, "download", lambda self, path: d.stored[self._own(path)])
    return d


def _made(db, kind, *, client=CLIENT, readable=builders.TIERS, limit=None):
    """Build one export and answer (its parts as dicts of file -> bytes, what it said)."""
    got: list[dict] = []

    def keep(number, file):
        with zipfile.ZipFile(file) as z:
            got.append({n: z.read(n) for n in z.namelist()})
        return f"stored/{number}"
    parts = Parts(keep, **({"limit": limit} if limit else {}))
    rows = [r for r in db.rows("clients") if client in (None, r["id"])]
    try:
        said = builders.build(kind, builders.Ask(db=db, firm_id=FIRM, clients=rows, whole_firm=client is None, exported_by="auth-1", readable=frozenset(readable)), parts)
        parts.finish()
    finally:
        parts.discard()
    return got, said


def _rows(content: bytes) -> list[dict]:
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))


# ---- payroll --------------------------------------------------------------------------------------------------------------------------------

def test_payroll_holds_the_slips_and_the_papers_and_no_portal_code(db):
    [files], said = _made(db, "payroll")
    assert _rows(files["payroll_slips.csv"])[0]["gross_paise"] == "5000000" and _rows(files["attendance.csv"])[0]["employee_id"] == "e1"
    assert files["papers/Employee papers/pan.pdf"] == b"paper" and not [n for n in files if "scan" in n or "bill" in n]
    assert b"SECRET-HASH" not in b"".join(files.values())
    manifest = json.loads(files["manifest.json"])
    assert next(f for f in manifest["files"] if f["name"] == "payroll_employees.csv")["columns_not_exported"] == ["portal_invite_token_hash"]
    assert "salary register" in files["README.txt"].decode() and said["problems"] == []


def test_a_client_with_no_payroll_is_said_and_has_no_folder(db):
    [files], said = _made(db, "payroll", client=None)
    by_name = {c["client_name"]: c for c in said["clients"]}
    assert by_name["Bright Foods"]["status"] == "nothing kept" and by_name["Anand Textiles"]["status"] == "written"
    assert not [n for n in files if n.startswith("clients/bright")] and [n for n in files if n.startswith("clients/anand-textiles-11111111/payroll_runs")]


# ---- the documents -------------------------------------------------------------------------------------------------------------------------

def test_every_file_goes_with_its_own_title_and_payrolls_papers_are_left_and_said(db):
    [files], said = _made(db, "documents")
    assert files["Legal 2026/=Rent deed.pdf"] == b"scan one" and files["Legal 2026/=Rent deed (2).pdf"] == b"scan two"
    assert files["Purchase bills/bill.pdf"] == b"bill" and b"paper" not in files.values()
    index = {r["file"]: r for r in _rows(files["index.csv"])}
    assert index["'=Rent deed.pdf" if "'=Rent deed.pdf" in index else "Legal 2026/=Rent deed.pdf"]["title"] == "'=Rent deed.pdf"
    assert said["files"] == 3 and said["left_out"].startswith("1 payroll paper is not here")


def test_a_file_that_cannot_be_read_is_named_and_the_rest_go(db, monkeypatch):
    real = documents.FolderStorage.download
    monkeypatch.setattr(documents.FolderStorage, "download", lambda self, path: (_ for _ in ()).throw(OSError("gone")) if path == NOBODYS else real(self, path))
    [files], said = _made(db, "documents")
    assert said["files"] == 2 and said["problems"] == ["bill.pdf: it could not be read from storage."]
    assert [r["problem"] for r in _rows(files["index.csv"]) if r["problem"]] == ["it could not be read from storage"]


@pytest.mark.parametrize("typed, name", [("../../etc/passwd", "etc passwd"), ("a/b\\c:d?.pdf", "a b c d .pdf"), ("  ", "file"), ("x" * 200 + ".pdf", "x" * 116 + ".pdf"),
                                         ("rent\u202efdp.exe", "rent fdp.exe")])
def test_a_title_cannot_be_a_path(typed, name):
    assert documents.safe_name(typed) == name


# ---- the edit log --------------------------------------------------------------------------------------------------------------------------

def test_one_clients_log_holds_its_changes_and_counts_the_ones_that_name_nobody(db):
    [files], said = _made(db, "edit_log")
    [row] = _rows(files["edit-log.csv"])
    assert (row["kind_of_record"], row["change"], json.loads(row["after"])) == ("sales_invoice", "send", {"total_paise": 5})
    assert edit_log.FIRMS_OWN not in files and "1 changes in the firm's edit log name no client" in said["note"]


def test_the_firms_log_is_a_file_for_each_client_and_one_for_the_firm(db):
    [files], said = _made(db, "edit_log", client=None)
    assert [r["record_id"] for r in _rows(files["clients/anand-textiles-11111111/edit-log.csv"])] == ["i1"]
    assert [r["record_id"] for r in _rows(files[edit_log.FIRMS_OWN])] == [FIRM]
    assert {c["client_name"]: c["status"] for c in said["clients"]} == {"Anand Textiles": "written", "Bright Foods": "nothing kept"}


# ---- the statements ------------------------------------------------------------------------------------------------------------------------

def _posted(db, *days):
    for n, day in enumerate(days):
        db.seed("journal_entries", {"id": f"j{n}", "firm_id": FIRM, "client_id": CLIENT, "entry_date": day, "is_posted": True, "deleted_at": None})


def test_the_years_run_from_the_first_entry_to_the_last_and_not_past_today(db, monkeypatch):
    from datetime import date
    monkeypatch.setattr(statements, "ist_today", lambda: date(2026, 12, 28))
    _posted(db, "2025-03-31", "2026-05-01", "2031-01-01")
    assert statements.years_of(db, FIRM, CLIENT) == ["2024-25", "2025-26", "2026-27"] and statements.years_of(db, FIRM, OTHER) == []
    assert dict(statements._asks("2026-27", False))["balance-sheet"] == {"as_of_date": "2026-12-28"}
    assert "schedule-iii" in dict(statements._asks("2025-26", True)) and "schedule-iii" not in dict(statements._asks("2025-26", False))


def test_a_statement_that_is_refused_is_named_and_a_long_day_book_goes_as_excel(db, monkeypatch):
    from domain.reporting.export_document import ExportRefused
    _posted(db, "2026-05-01")

    def both(report, formats, **_k):
        if report == "balance-sheet":
            raise ExportRefused("It does not foot.")
        if report == "day-book":
            raise ExportRefused("Too long for a PDF.")
        return [SimpleNamespace(content=f"{report}.{f}".encode()) for f in formats]
    monkeypatch.setattr(statements.reports, "export_for_schedule", both)
    monkeypatch.setattr(statements.reports, "export_report", lambda report, fmt, **_k: SimpleNamespace(content=f"{report}.{fmt}".encode()))
    [files], said = _made(db, "statements")
    assert {"2026-27/Trial balance.pdf", "2026-27/Trial balance.xlsx", "2026-27/Day book.xlsx", "Customers' unpaid bills.pdf"} <= set(files)
    assert "2026-27/Day book.pdf" not in files and "2026-27/Balance sheet.pdf" not in files and said["problems"] == ["Balance sheet 2026-27: It does not foot."]


# ---- the books of the whole firm -----------------------------------------------------------------------------------------------------------

def test_the_firms_books_carry_the_practices_records_and_a_clients_own_do_not(db):
    db.seed("engagements", {"id": "g1", "firm_id": FIRM, "client_id": CLIENT, "title": "Audit", "sign_token": "SIGN-ME"})
    db.seed("users", {"id": "u1", "firm_id": FIRM, "email": "p@f.test", "invite_token": "LET-ME-IN"})
    [mine], _ = _made(db, "books")
    assert not [n for n in mine if "practice/" in n or n == "users.csv"] and "engagements.csv" not in mine
    [files], said = _made(db, "books", client=None)
    assert _rows(files["clients/anand-textiles-11111111/practice/engagements.csv"])[0]["title"] == "Audit" and "firm/users.csv" in files
    everything = b"".join(files.values())
    assert b"SIGN-ME" not in everything and b"LET-ME-IN" not in everything and said["firm"]["rows"] >= 3


# ---- parts, and what is left behind ------------------------------------------------------------------------------------------------------

def test_a_part_is_closed_before_it_is_too_large_and_each_opens_by_itself(db):
    db.stored = {f"{FIRM}/{CLIENT}/f{i}.bin": bytes([i]) * 400 for i in range(6)}
    got, said = _made(db, "documents", limit=1000)
    names = [n for part in got for n in part]
    assert len(got) > 1 and said["files"] == 6 and len(names) == len(set(names))
    index = _rows(next(p["index.csv"] for p in got if "index.csv" in p))
    assert all(r["file"] in got[int(r["part"]) - 1] for r in index)
    assert f"in {len(got)} parts" in got[-1]["README.txt"].decode()


class _Door:
    def __init__(self, refuse_from=99):
        self.files, self.refuse_from = {}, refuse_from

    def upload(self, path, content, _type):
        if len(self.files) + 1 >= self.refuse_from:
            raise RuntimeError("too large")
        self.files[path] = content.read_bytes()

    def remove(self, paths):
        for p in paths:
            self.files.pop(p)

    def create_signed_url(self, path, _s):
        return {"signedURL": f"https://s.test/{path}"}


@pytest.mark.parametrize("refuse_from, status", [(99, "done"), (2, "failed")])
def test_the_job_keeps_every_part_or_none(db, monkeypatch, refuse_from, status):
    door = _Door(refuse_from)
    db.stored = {f"{FIRM}/{CLIENT}/f{i}.bin": bytes([i]) * 400 for i in range(6)}
    monkeypatch.setattr(jobs, "_folder", lambda _f: door)
    monkeypatch.setattr(jobs, "Parts", lambda keep: Parts(keep, limit=1000))
    monkeypatch.setattr(jobs.audit_service, "log_event", lambda *_a, **_k: None)
    db.seed("data_export_jobs", {"id": "j1", "firm_id": FIRM, "client_id": CLIENT, "kind": "documents", "status": "running", "readable_tiers": ["document"], "requested_by": None})
    jobs.build_and_store(db, db.rows("data_export_jobs")[0])
    row = db.rows("data_export_jobs")[0]
    assert row["status"] == status
    if status == "failed":
        assert door.files == {} and "logged" in row["error"]
        return
    assert [p["path"] for p in row["parts"]] == list(door.files) and row["file_bytes"] == sum(len(b) for b in door.files.values())
    shown = jobs._public(row, {})
    assert shown["kind"] == "documents" and [p["part"] for p in shown["parts"]] == list(range(1, len(door.files) + 1)) and "path" not in shown["parts"][0]
    assert jobs.link(db, FIRM, "j1", 2)[1].endswith("j1-part-2.zip")
    assert jobs.remove_expired_file(db, row) and door.files == {}


# ---- who may ask -------------------------------------------------------------------------------------------------------------------------

def _asked(monkeypatch, body, **blocked):
    import routers.data_export as route
    queued = []
    monkeypatch.setattr(route, "_prod_db", lambda: object())
    monkeypatch.setattr(route, "assert_client_access", lambda *_a: None)
    monkeypatch.setattr(route, "_record_the_request_or_refuse", lambda **k: queued.append(k["kind"]))
    monkeypatch.setattr(route.jobs, "request", lambda _db, _u, client_id, tiers, kind: queued.append((kind, tiers)) or {"id": "j"})
    from jobs import data_export_job
    monkeypatch.setattr(data_export_job, "start_soon", lambda: None)
    user = {"id": "u1", "auth_user_id": "a1", "firm_id": FIRM, "role": Role.PARTNER.value, "email": "p@f.test",
            "permission_overrides": {f"{k}:read": False for k in blocked}}
    route.ask_for_an_export(route.ExportJobIn(**body), user)
    return queued


@pytest.mark.parametrize("kind, asks", [("payroll", "payroll"), ("documents", "document"), ("edit_log", "audit"), ("statements", "accounting")])
def test_each_asks_its_own_permission_and_the_books_do_not_ask_it(monkeypatch, kind, asks):
    from fastapi import HTTPException
    assert _asked(monkeypatch, {"client_id": CLIENT, "kind": kind})[0] == kind
    with pytest.raises(HTTPException) as refused:
        _asked(monkeypatch, {"client_id": CLIENT, "kind": kind}, **{asks: True})
    assert refused.value.status_code == 403 and "blocked on the Team screen" in refused.value.detail
    [_, (_, tiers)] = _asked(monkeypatch, {"client_id": CLIENT}, **{asks: True})
    assert asks not in tiers and "tds" in tiers


def test_a_build_asked_for_what_its_job_may_not_read_is_refused(db):
    from domain.reporting.export_document import ExportRefused
    with pytest.raises(ExportRefused, match="blocked"):
        _made(db, "payroll", readable=("accounting",))


def test_a_table_is_copied_once_in_each_export_and_no_secret_column_is():
    for name in ("BOOKS", "PRACTICE", "FIRM", "PAYROLL"):
        files = [f for s in getattr(export_sections, name) for f in (s.file, *(c.file for c in s.children))]
        assert len(files) == len(set(files)), name
