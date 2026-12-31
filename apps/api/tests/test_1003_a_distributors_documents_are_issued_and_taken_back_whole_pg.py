"""Migration 1003: an Input Service Distributor's documents, what they rest on and its return, in the database (POST-B-102).

THE RULES UNDER TEST
    * `issue_isd_documents` writes a month's documents and their lines together, numbered in one series each for invoices and credit notes, or nothing: where one does not add up to its
      lines, where a bill was distributed by somebody else since it was read, or where the month is recorded as filed;
    * `take_back_isd_documents` cancels a month whole, is refused once it is filed or while a later credit note answers one of its invoices, and a number is never used again;
    * `record_isd_return` keeps one row a month, the last word said;
    * a row names only registrations of its own client, a recipient of the distributor's own PAN, and a month its date belongs to;
    * a reverse-charge bill's credit is handed over once at a time, and a credit note always answers an invoice;
    * all six tables and the functions are the server's: a signed-in session reaches none;
    * the migration runs twice, and its rollback is refused while a document stands and otherwise takes everything back, twice.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_STEM = "1003_an_input_service_distributor_shares_out_its_credit_and_a_registration_receives_it"
MIGRATION, ROLLBACK = MIGRATIONS / f"{_STEM}.sql", MIGRATIONS / f"{_STEM}_rollback.sql"
#: 1004's triggers ask the function 1003 made, so it comes off before 1003 does.
DEDUCTED_ROLLBACK = MIGRATIONS / "1004_a_client_deducts_gst_from_its_suppliers_and_a_customer_deducts_it_from_a_client_rollback.sql"
#: A non-resident's GSTR-5 (migration 1010) asks the same registration check, so it is rolled back first.
GSTR5_ROLLBACK = next(MIGRATIONS.glob("1010_*_rollback.sql"))
TABLES = ("isd_recipient_years", "isd_transfers", "isd_service_users", "isd_documents", "isd_document_lines", "isd_returns")

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER = "10030000-0000-0000-0000-000000000001", "10030000-0000-0000-0000-000000000002"
CLIENT, THEIRS = "10030000-1111-0000-0000-000000000001", "10030000-1111-0000-0000-000000000002"
PARTNER, AUTH = "10030000-2222-0000-0000-000000000001", "10030000-3333-0000-0000-000000000001"
MH, ISD, KA = "27AAAAA0000A1Z2", "27AAAAA0000A2Z1", "29AAAAA0000A1ZY"
THEIR_ISD = "27AAAAA0000A3Z0"
BILL = "10030000-4444-0000-0000-000000000001"


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


@pytest.fixture()
def dsn(pg_template):
    admin, name = _ADMIN.strip(), f"e1003_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert MIGRATION.name not in pg_template.failed
        _val(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{AUTH}', 'p@m1003.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m1003.in'), ('{OTHER}', 'G', 'g@m1003.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES ('{PARTNER}', '{FIRM}', '{AUTH}', 'p@m1003.test', 'P', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type, gstin) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited', '{MH}'), ('{THEIRS}', '{OTHER}', 'T', 'Private Limited', NULL);
            INSERT INTO client_gst_registrations (firm_id, client_id, gstin, state_code, registration_type, filing_frequency) VALUES
                ('{FIRM}', '{CLIENT}', '{ISD}', '27', 'input_service_distributor', 'monthly'), ('{FIRM}', '{CLIENT}', '{KA}', '29', 'regular', 'monthly'),
                ('{OTHER}', '{THEIRS}', '{THEIR_ISD}', '27', 'input_service_distributor', 'monthly');""")
        yield d
    finally:
        subprocess.run(["psql", f"{admin} dbname=postgres", "-X", "-q", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);'], capture_output=True, text=True)


def _q(v) -> str:
    return "'" + json.dumps(v).replace("'", "''") + "'::jsonb"


def _paper(recipient=KA, igst=100, kind="invoice", dated="2026-05-31", against=None, table="5") -> dict:
    return {"id": str(uuid.uuid4()), "recipient": recipient, "kind": kind, "form_table": table, "document_date": dated, "against_id": against, "eligible_igst_paise": igst}


def _line(paper, igst=None, bill=BILL, kind="bill") -> dict:
    return {"document_id": paper["id"], "source_kind": kind, "source_id": bill, "eligible_igst_paise": paper["eligible_igst_paise"] if igst is None else igst}


def _issue(dsn, papers, lines, seen=(), *, period="052026", firm=FIRM, client=CLIENT, isd=ISD) -> subprocess.CompletedProcess:
    return _psql(dsn, f"SELECT public.issue_isd_documents('{firm}', '{client}', '{isd}', '{period}', {_q(papers)}, {_q(lines)}, {_q(list(seen))}, '{PARTNER}');")


def _seen(*lines, bill=BILL, kind="bill") -> dict:
    return {"source_kind": kind, "source_id": bill, "lines": list(lines)}


def _take_back(dsn, period="052026"):
    return _psql(dsn, f"SELECT public.take_back_isd_documents('{FIRM}', '{CLIENT}', '{ISD}', '{period}', NULL, '{PARTNER}');")


def _file_it(dsn, period="052026", on="2026-06-12", arn="AA1"):
    return _psql(dsn, f"SELECT public.record_isd_return('{FIRM}', '{CLIENT}', '{ISD}', '{period}', '{on}', '{arn}', '{PARTNER}');")


def _count(dsn, table):
    return int(_val(dsn, f"SELECT count(*) FROM {table};"))


# ── Issued together, or not ──────────────────────────────────────────────────

def test_a_months_documents_are_numbered_and_written_with_their_lines(dsn):
    a, b, c = _paper(igst=60), _paper(MH, 40), _paper(igst=5)
    c.update(kind="credit_note", against_id=a["id"], form_table="8")
    done = _issue(dsn, [a, b, c], [_line(a), _line(b), _line(c, kind="purchase_return")], [_seen()])
    assert done.returncode == 0, done.stderr
    assert [d["document_no"] for d in json.loads(done.stdout)["documents"]] == ["ISD/26-27/0001", "ISD/26-27/0002", "ISC/26-27/0001"]
    assert _val(dsn, "SELECT count(DISTINCT run_id) || ' ' || count(*) FROM isd_documents;") == "1 3" and _count(dsn, "isd_document_lines") == 3


def test_the_series_starts_again_with_the_financial_year(dsn):
    a, b = _paper(dated="2026-03-31"), _paper(dated="2026-04-01")
    assert _issue(dsn, [a], [_line(a)], period="032026").returncode == 0 and _issue(dsn, [b], [_line(b, bill=str(uuid.uuid4()))], period="042026").returncode == 0
    assert _val(dsn, "SELECT string_agg(document_no, ' ' ORDER BY document_no) FROM isd_documents;") == "ISD/25-26/0001 ISD/26-27/0001"


@pytest.mark.parametrize("wrong", ["too much", "no lines", "nothing"])
def test_a_document_that_does_not_add_up_writes_nothing(dsn, wrong):
    a = _paper(igst=100)
    lines = {"too much": [_line(a, igst=99)], "no lines": [], "nothing": []}[wrong]
    done = _issue(dsn, [] if wrong == "nothing" else [a], lines)
    assert done.returncode != 0 and _count(dsn, "isd_documents") == 0 and _count(dsn, "isd_document_lines") == 0


def test_a_bill_distributed_since_it_was_read_stops_the_whole_run(dsn):
    a = _paper()
    assert _issue(dsn, [a], [_line(a)], [_seen()]).returncode == 0
    b = _paper()
    second = _issue(dsn, [b], [_line(b)], [_seen()])
    assert "Somebody distributed one of these while this was open" in second.stderr and _count(dsn, "isd_documents") == 1
    held = _val(dsn, "SELECT id FROM isd_document_lines;")
    assert _issue(dsn, [b], [_line(b)], [_seen(held)]).returncode == 0, "with what is really there, it may go on"


def test_a_month_recorded_as_filed_takes_nothing_and_gives_nothing_back(dsn):
    a, b = _paper(), _paper()
    assert _issue(dsn, [a], [_line(a)]).returncode == 0 and _file_it(dsn).returncode == 0
    assert "recorded as filed, so nothing more is issued in it" in _issue(dsn, [b], [_line(b)]).stderr
    assert "corrected in a later month and not taken back" in _take_back(dsn).stderr


# ── Taken back whole ─────────────────────────────────────────────────────────

def test_a_month_goes_back_whole_and_its_numbers_are_not_used_again(dsn):
    a, b = _paper(), _paper()
    _issue(dsn, [a], [_line(a)])
    assert json.loads(_take_back(dsn).stdout) == {"documents": ["ISD/26-27/0001"], "journals": []}
    assert "Nothing is issued in this month." in _take_back(dsn).stderr
    assert json.loads(_issue(dsn, [b], [_line(b)], [_seen()]).stdout)["documents"][0]["document_no"] == "ISD/26-27/0002", "a cancelled line is nobody's distribution"
    assert _val(dsn, "SELECT count(*) FROM isd_documents WHERE cancelled_by = '" + PARTNER + "' AND cancelled_at IS NOT NULL;") == "1"


def test_an_invoice_a_later_credit_note_answers_is_taken_back_after_it(dsn):
    a = _paper()
    _issue(dsn, [a], [_line(a)])
    note = _paper(igst=10, kind="credit_note", dated="2026-06-30", against=a["id"], table="8")
    assert _issue(dsn, [note], [_line(note, kind="purchase_return")], period="062026").returncode == 0
    assert "Later credit notes (ISC/26-27/0001) answer invoices of this month" in _take_back(dsn).stderr
    assert _take_back(dsn, "062026").returncode == 0 and _take_back(dsn).returncode == 0


def test_the_return_of_a_month_is_one_row_and_the_last_word(dsn):
    first = _val(dsn, f"SELECT public.record_isd_return('{FIRM}', '{CLIENT}', '{ISD}', '052026', '2026-06-12', 'AA1', NULL);")
    assert _file_it(dsn, on="2026-06-14", arn="AA2").stdout.strip() == first
    assert _val(dsn, "SELECT count(*) || ' ' || min(filed_on) || ' ' || min(arn) FROM isd_returns;") == "1 2026-06-14 AA2"


# ── What a row may name ──────────────────────────────────────────────────────

def test_a_row_names_only_registrations_of_its_own_client(dsn):
    year = lambda key, client=CLIENT, firm=FIRM: _psql(dsn, f"INSERT INTO isd_recipient_years (firm_id, client_id, recipient, financial_year) VALUES ('{firm}', '{client}', '{key}', '2025-26');")      # noqa: E731
    assert year(KA).returncode == 0 and year("33").returncode == 0, "a State's code is an establishment with no registration"
    assert "is not a registration of this client" in year(THEIR_ISD).stderr and "is not a registration of this client" in year(KA, THEIRS, OTHER).stderr
    a = _paper()
    assert "is not a registration of this client" in _issue(dsn, [a], [_line(a)], isd=THEIR_ISD).stderr
    assert "Client not found" in _issue(dsn, [a], [_line(a)], firm=OTHER).stderr
    stranger = _paper(THEIR_ISD)
    assert _issue(dsn, [stranger], [_line(stranger)]).returncode != 0 and _count(dsn, "isd_documents") == 0


@pytest.mark.parametrize("paper, period", [(_paper(ISD), "052026"), (_paper(dated="2026-06-01"), "052026"), (_paper(kind="credit_note"), "052026"), (_paper(table="7"), "052026")])
def test_a_document_that_cannot_be_is_refused(dsn, paper, period):
    assert _issue(dsn, [paper], [_line(paper)], period=period).returncode != 0 and _count(dsn, "isd_documents") == 0


def _received(no="HQ/1", dated="2026-05-30", period="052026", recipient=KA, more=""):
    return (f"INSERT INTO isd_documents (firm_id, client_id, origin, isd_gstin, period, recipient, kind, form_table, document_no, document_date, eligible_igst_paise{', cancelled_at' if more else ''}) "
            f"VALUES ('{FIRM}', '{CLIENT}', 'received', '27AAAAA0000A9Z4', '{period}', '{recipient}', 'credit_note', '5', '{no}', '{dated}', 5{more});")


def test_a_document_received_from_a_distributor_kept_elsewhere_is_one_a_year_and_never_before_its_date(dsn):
    assert _psql(dsn, _received(period="072026")).returncode == 0, "a late GSTR-6 reaches a later month, and a credit note typed here answers an invoice this product need not hold"
    assert _psql(dsn, _received()).returncode != 0
    assert _psql(dsn, _received(no="HQ/2", period="042026")).returncode != 0
    assert _psql(dsn, _received(no="HQ/3", recipient="29")).returncode != 0, "somebody with a registration received it"
    _val(dsn, "UPDATE isd_documents SET cancelled_at = now();")
    assert _psql(dsn, _received()).returncode == 0, "one typed by mistake and taken off may be typed again"


def _over(dsn, no="RCI/26-27/0001", source=BILL, kind="invoice", against="NULL", gstin=MH):
    return _psql(dsn, f"INSERT INTO isd_transfers (firm_id, client_id, from_gstin, isd_gstin, kind, document_no, document_date, source_kind, source_id, source_date, against_id, taxable_paise) "
                      f"VALUES ('{FIRM}', '{CLIENT}', '{gstin}', '{ISD}', '{kind}', '{no}', '2026-05-15', 'bill', '{source}', '2026-05-10', {against}, 100) RETURNING id;")


def test_a_bills_credit_is_handed_over_once_at_a_time_from_the_same_state(dsn):
    first = _over(dsn).stdout.strip()
    assert first and _over(dsn, "RCI/26-27/0002").returncode != 0
    assert _over(dsn, "RCI/26-27/0003", str(uuid.uuid4()), gstin=KA).returncode != 0, "same PAN and same State (Rule 54(1A)(a))"
    assert _over(dsn, "RCC/26-27/0001", str(uuid.uuid4()), kind="credit_note").returncode != 0, "a credit note answers an invoice"
    assert _over(dsn, "RCC/26-27/0001", str(uuid.uuid4()), kind="credit_note", against=f"'{first}'").returncode == 0
    _val(dsn, f"UPDATE isd_transfers SET cancelled_at = now() WHERE id = '{first}';")
    assert _over(dsn, "RCI/26-27/0004").returncode == 0


# ── Whose tables they are ────────────────────────────────────────────────────

def test_a_signed_in_session_reads_writes_and_runs_none_of_it(dsn):
    as_partner = lambda sql: _psql(dsn, f"SET request.jwt.claims = '{json.dumps({'sub': AUTH, 'role': 'authenticated'})}'; SET ROLE authenticated; {sql}")      # noqa: E731
    for table in TABLES:
        for asked in (f"SELECT count(*) FROM {table}", f"DELETE FROM {table}", f"UPDATE {table} SET firm_id = firm_id"):
            assert "permission denied" in as_partner(asked + ";").stderr, (table, asked)
    for call in (f"lock_an_isd('{FIRM}', '{CLIENT}', '{ISD}')", f"issue_isd_documents('{FIRM}', '{CLIENT}', '{ISD}', '052026', '[]', '[]', '[]', NULL)",
                 f"take_back_isd_documents('{FIRM}', '{CLIENT}', '{ISD}', '052026', NULL, NULL)", f"record_isd_return('{FIRM}', '{CLIENT}', '{ISD}', '052026', '2026-06-12', 'A', NULL)"):
        assert "permission denied" in as_partner(f"SELECT public.{call};").stderr, call


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_document_stands(dsn):
    again = _file(dsn, MIGRATION)
    assert again.returncode == 0, again.stderr
    assert _file(dsn, GSTR5_ROLLBACK).returncode == 0
    assert _file(dsn, DEDUCTED_ROLLBACK).returncode == 0
    a = _paper()
    _issue(dsn, [a], [_line(a)])
    refused = _file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "take each back before this is rolled back" in refused.stderr
    _take_back(dsn)
    handed = _over(dsn).stdout.strip()
    assert _file(dsn, ROLLBACK).returncode != 0, "and while a credit is handed over"
    _val(dsn, f"UPDATE isd_transfers SET cancelled_at = now() WHERE id = '{handed}';")
    for _ in range(2):
        r = _file(dsn, ROLLBACK)
        assert r.returncode == 0, r.stderr
    assert _val(dsn, "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_name LIKE 'isd_%';") == "0"
    assert _val(dsn, "SELECT count(*) FROM pg_proc WHERE proname IN ('lock_an_isd', 'issue_isd_documents', 'take_back_isd_documents', 'record_isd_return', "
                     "'a_row_names_its_clients_own_registrations');") == "0"
    r = _file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr
