"""A read of a person's payroll, bank or document record, or an export, is recorded before it is served (POST-B-008, migration 799).

THE RULES UNDER TEST
    * BY RULE: every route that signs or downloads a stored file (the storage door's `create_signed_url(s)` or `download`, in its own
      body or in a function of its module it calls) records the read with `services.personal_data_access`, unless it is named below
      with the reason it is not a read by a member of the firm.
    * BY RULE OVER PAYROLL: every read route of the payroll router records, unless it is named below as a read that carries no
      person's data (a total, a setting, the employer's own identity), with the reason. The employee's own portal is another router.
    * BY NAME: the bank and export routes the owner listed record theirs.
    * Every record names the route it is made on, as the route's own template: a record made on one route that names another, or a
      path with a query, is refused.
    * `record` writes one row and refuses the read (503, in words) when the row cannot be written; `record_for_clients` writes one
      row per client in the answer and nothing for an empty one; the rows written are the table's own columns.
    * The log is served one client at a time, newest first, as a window with its total, to whoever holds the audit log's pair.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException

from services import personal_data_access as P
from tests._schema_checked_db import SchemaCheckedDB
from tests import stores
from tests import seams

API = Path(__file__).resolve().parents[1]
ROUTERS = API / "routers"
FIRM = "00000000-0000-4000-8000-0000000008f1"
CLIENT, OTHER = "00000000-0000-4000-8000-0000000008c1", "00000000-0000-4000-8000-0000000008c2"
PARTNER = {"id": "00000000-0000-4000-8000-0000000008a1", "firm_id": FIRM, "role": "Partner", "email": "p@pda.in"}
EXEC = {**PARTNER, "id": "00000000-0000-4000-8000-0000000008a2", "role": "Executive", "email": "e@pda.in"}

RECORDERS = {"record", "record_for_clients"}
FILE_READS = {"create_signed_url", "create_signed_urls", "download"}

#: Routes that sign or download a stored file and are NOT a read of a client's records by a member of the firm, with why.
NOT_A_MEMBERS_READ = {
    ("routers/portal_data.py", "portal_document_download"):
        "a client portal contact downloading their own client's document: the data principal's own side, not a member's read",
}

#: The payroll router's reads that carry no person's data, with why. Every other read route of that router records.
PAYROLL_READS_WITH_NO_PERSON = {
    "list_salary_structures": "salary structure templates, no employee",
    "profits_in_lieu_kinds": "the kinds of sum paid in lieu of salary and their limits, no employee",
    "list_runs": "the runs of a client with their totals and headcount, no employee",
    "get_run_summaries": "totals per run",
    "payroll_department_cost": "cost per department, a total",
    "get_statutory_values": "the statutory rates in force",
    "get_work_states": "what payroll works out in each State, and no person",
    "one_time_earning_defaults": "the defaults for a kind of one-time earning",
    "payroll_wage_definition": "the question the definition of wages leaves open and the answer recorded for the client",
    "payroll_client_states": "the state each client's payroll is in",
    "get_statutory_identity": "the employer's own PF, ESI and PT registrations",
    "list_remittances": "the employer's challans",
    "remittance_reconciliation": "the employer's challans against the runs, as totals",
    "client_ecr_sequence": "the employer's ECR months in order",
    "statutory_summary": "what a released run deducted, as totals",
}

#: The bank and export reads the owner listed, which record by name: (file, handler) -> the route's template.
NAMED = {
    ("routers/banking.py", "reconciliation_report_pdf"): "/api/banking/reconciliations/{recon_id}/report.pdf",
    ("routers/banking.py", "reconciliation_report_csv"): "/api/banking/reconciliations/{recon_id}/report.csv",
    ("routers/data_export.py", "export_client_books"): "/api/data-export/client-books",
}


# ── reading the routers ──────────────────────────────────────────────────────────────────────────────────────────────

def _module(rel: str) -> tuple[ast.Module, str]:
    tree = ast.parse(seams.text(API / rel))
    prefix = ""
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "APIRouter"):
            for kw in node.keywords:
                if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                    prefix = kw.value.value
    return tree, prefix


def _functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}


def _route_path(fn: ast.FunctionDef, prefix: str) -> str | None:
    for d in fn.decorator_list:
        if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in {"get", "post", "put", "patch", "delete"}
                and getattr(d.func.value, "id", None) == "router" and d.args and isinstance(d.args[0], ast.Constant)):
            return prefix + d.args[0].value
    return None


def _called(fn: ast.AST) -> set[str]:
    out = set()
    for c in ast.walk(fn):
        if isinstance(c, ast.Call):
            out.add(c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", ""))
    return out


def _reach(fn: ast.FunctionDef, funcs: dict[str, ast.FunctionDef]) -> list[ast.FunctionDef]:
    """The handler and every module function it calls, followed through the module (the export builds in a helper)."""
    seen, todo, out = set(), [fn], []
    while todo:
        f = todo.pop()
        if f.name in seen:
            continue
        seen.add(f.name)
        out.append(f)
        todo.extend(funcs[n] for n in _called(f) if n in funcs and n not in seen)
    return out


def _records(fns: list[ast.FunctionDef]) -> list[ast.Call]:
    return [c for f in fns for c in ast.walk(f) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
            and c.func.attr in RECORDERS and getattr(c.func.value, "id", None) == "personal_data_access"]


def _routes():
    for path in sorted(ROUTERS.glob("*.py")):
        rel = f"routers/{path.name}"
        tree, prefix = _module(rel)
        funcs = _functions(tree)
        for fn in funcs.values():
            route = _route_path(fn, prefix)
            if route:
                yield rel, fn, route, funcs


def _route_kw(call: ast.Call) -> str | None:
    for kw in call.keywords:
        if kw.arg == "route" and isinstance(kw.value, ast.Constant):
            return kw.value.value
    return None


# ── the rules ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_every_route_that_hands_out_a_stored_file_records_the_read_or_says_why_not():
    reading, unrecorded = [], []
    for rel, fn, _route, funcs in _routes():
        reach = _reach(fn, funcs)
        if not any(_called(f) & FILE_READS for f in reach):
            continue
        reading.append((rel, fn.name))
        if (rel, fn.name) in NOT_A_MEMBERS_READ:
            assert not _records(reach), f"{rel}::{fn.name} records now: take it off NOT_A_MEMBERS_READ"
            continue
        if not _records(reach):
            unrecorded.append(f"{rel}::{fn.name}")
    assert len(reading) >= 10, f"the rule found {len(reading)} routes that hand out a file: the reader is not reading"
    assert not unrecorded, ("these routes hand out a stored file and do not record who opened it; call "
                            f"personal_data_access.record before the link or file leaves: {unrecorded}")
    assert set(NOT_A_MEMBERS_READ) <= set(reading), "a route named as not a member's read no longer hands out a file"


@pytest.mark.parametrize("rel, name", sorted(NAMED))
def test_each_named_payroll_bank_and_export_read_records_it(rel, name):
    tree, prefix = _module(rel)
    funcs = _functions(tree)
    fn = funcs[name]
    assert _route_path(fn, prefix) == NAMED[(rel, name)], f"{rel}::{name} moved"
    assert _records(_reach(fn, funcs)), f"{rel}::{name} no longer records the read"


def test_every_read_of_the_payroll_router_records_or_is_named_as_carrying_no_persons_data():
    tree, prefix = _module("routers/payroll.py")
    funcs = _functions(tree)
    reads = {name: fn for name, fn in funcs.items() if any(
        isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "get" for d in fn.decorator_list)}
    assert len(reads) >= 40, f"found {len(reads)} payroll reads: the reader is not reading"
    unrecorded = sorted(n for n, fn in reads.items() if n not in PAYROLL_READS_WITH_NO_PERSON and not _records(_reach(fn, funcs)))
    assert not unrecorded, f"these payroll reads show an employee's details and do not record who read them: {unrecorded}"
    named_but_recording = sorted(n for n in PAYROLL_READS_WITH_NO_PERSON if n in reads and _records(_reach(reads[n], funcs)))
    assert not named_but_recording, f"named as carrying no person's data but recording: {named_but_recording}"
    assert set(PAYROLL_READS_WITH_NO_PERSON) <= set(reads), "a route named as carrying no person's data is gone"


def test_every_record_names_the_route_it_is_made_on():
    wrong, found = [], 0
    for rel, fn, route, funcs in _routes():
        for call in _records(_reach(fn, funcs)):
            found += 1
            named = _route_kw(call)
            if named != route:
                wrong.append(f"{rel}::{fn.name} records route={named!r} on {route!r}")
    assert found >= 45, f"found {found} records: the reader is not reading"
    assert not wrong, wrong


# ── the service ──────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def table(monkeypatch):
    db = SchemaCheckedDB({"personal_data_access_log": []})
    for name in ("service_db", "service_db_or_none"):
        monkeypatch.setattr(P.db_provider, name, lambda: db)
    return db


@pytest.fixture(autouse=True)
def _fresh():
    stores.PERSONAL_DATA_ACCESS_LOG.clear()
    yield
    stores.PERSONAL_DATA_ACCESS_LOG.clear()


def test_a_record_writes_the_tables_own_columns(table):
    P.record(EXEC, kind="payroll", what="a salary slip (PDF)", route="/api/payroll/salary-slips/{slip_id}/pdf",
             client_id=CLIENT, record_type="payroll_slip", record_id="slip-1")
    [row] = table.rows["personal_data_access_log"]
    assert (row["firm_id"], row["client_id"], row["read_by"], row["reader_email"], row["kind"]) == (
        FIRM, CLIENT, EXEC["id"], "e@pda.in", "payroll")
    assert row["route"] == "/api/payroll/salary-slips/{slip_id}/pdf" and row["record_id"] == "slip-1"


def test_a_read_that_cannot_be_recorded_is_refused_in_words(monkeypatch):
    class Broken:
        def table(self, name):
            raise RuntimeError("connection reset")
    for name in ("service_db", "service_db_or_none"):
        monkeypatch.setattr(P.db_provider, name, lambda: Broken())
    with pytest.raises(HTTPException) as e:
        P.record(EXEC, kind="document", what="a document", route="/api/client-documents/{doc_id}/download-url", client_id=CLIENT)
    assert e.value.status_code == 503 and e.value.detail == P.NOT_RECORDED


@pytest.mark.parametrize("kind, route", [("salary", "/api/x"), ("payroll", "/api/x?y=1"), ("payroll", "api/x")])
def test_a_record_with_an_unknown_kind_or_a_path_that_is_not_a_template_is_a_programming_error(kind, route):
    with pytest.raises(ValueError):
        P.record(EXEC, kind=kind, what="x", route=route)


def test_a_read_across_clients_writes_one_row_per_client_and_nothing_for_an_empty_answer(table):
    P.record_for_clients(EXEC, [], kind="payroll", what="the employee list", route="/api/payroll/employees")
    assert table.rows["personal_data_access_log"] == []
    P.record_for_clients(EXEC, [CLIENT, OTHER, CLIENT, None], kind="payroll", what="the employee list", route="/api/payroll/employees")
    assert sorted(r["client_id"] for r in table.rows["personal_data_access_log"]) == sorted([CLIENT, OTHER])


def test_the_log_is_served_one_client_at_a_time_newest_first_with_its_total():
    for i in range(3):
        P.record(EXEC, kind="document", what=f"doc {i}", route="/api/client-documents/{doc_id}/download-url", client_id=CLIENT)
    P.record(EXEC, kind="document", what="elsewhere", route="/api/client-documents/{doc_id}/download-url", client_id=OTHER)
    rows, total = P.window(FIRM, client_id=CLIENT, limit=2, offset=0)
    assert total == 3 and [r["what"] for r in rows] == ["doc 2", "doc 1"]
    rows, total = P.window(FIRM, client_id=CLIENT, limit=2, offset=2)
    assert [r["what"] for r in rows] == ["doc 0"]
    assert P.window("another-firm", client_id=CLIENT, limit=10, offset=0) == ([], 0)


def test_the_log_is_read_with_the_audit_logs_pair_and_the_clients_assignment(monkeypatch):
    import core.permissions as perms
    import routers.audit as A
    assert perms.can_user(PARTNER, "audit", "read") and not perms.can_user(EXEC, "audit", "read")
    asked = []
    monkeypatch.setattr(A, "assert_client_access", lambda user, cid: asked.append(cid))
    P.record(PARTNER, kind="export", what="the client's books", route="/api/data-export/client-books", client_id=CLIENT)
    out = A.personal_data_reads(client_id=CLIENT, limit=50, offset=0, current_user=PARTNER)["data"]
    assert asked == [CLIENT] and out["total"] == 1 and out["rows"][0]["what"] == "the client's books"
