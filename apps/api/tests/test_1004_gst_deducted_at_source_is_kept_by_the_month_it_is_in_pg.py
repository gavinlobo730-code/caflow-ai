"""Migration 1004: GST a client deducts from its suppliers, its GSTR-7 as filed, and GST its customers deducted from it, in the database (POST-B-102, CGST Act section 51).

THE RULES UNDER TEST
    * `record_gst_tds_deduction` numbers a deduction in one series a financial year and marks the rows of a filed month it says again, or writes nothing;
    * a month whose return is recorded as filed takes nothing more and gives nothing back, however the row is written; the two sides take one lock, so they cannot pass each other;
    * `take_back_gst_tds_deduction` gives back the rows an amendment had replaced, is refused while a later row says this one again, and can be undone;
    * `bills_a_gst_deductor_may_deduct_from` picks the bills nobody has deducted from in full or answered for, and gives the answer the tests' in-memory double gives;
    * a deductor's and an operator's number are checked by their own shape, and an ordinary number as before;
    * a ledger entry of this kind names its supplier or customer, settles its bill or invoice, and is on that party's account;
    * all four tables and the functions are the server's: a signed-in session reaches none;
    * the migration runs twice, and its rollback is refused while a deduction is on record and otherwise takes everything back, twice.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.gst import gst_tds as rule
from tests.e2e_harness import FakeDB

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_STEM = "1004_a_client_deducts_gst_from_its_suppliers_and_a_customer_deducts_it_from_a_client"
MIGRATION, ROLLBACK = MIGRATIONS / f"{_STEM}.sql", MIGRATIONS / f"{_STEM}_rollback.sql"
TABLES = ("gst_tds_deductions", "gst_tds_not_due", "gst_tds_returns", "gst_tds_credits")

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER = "10040000-0000-0000-0000-000000000001", "10040000-0000-0000-0000-000000000002"
CLIENT, THEIRS = "10040000-1111-0000-0000-000000000001", "10040000-1111-0000-0000-000000000002"
PARTNER, AUTH = "10040000-2222-0000-0000-000000000001", "10040000-3333-0000-0000-000000000001"
DEALER, FAR, UNREGISTERED = (f"10040000-5555-0000-0000-00000000000{n}" for n in (1, 2, 3))
CUSTOMER, INVOICE = "10040000-6666-0000-0000-000000000001", "10040000-7777-0000-0000-000000000001"
MH, KA, DEDUCTOR, THEIR_DEDUCTOR = "27AAAAA0000A1Z2", "29AAAAA0000A1ZY", "27AAAAA0000A1DB", "27AAAAA0000A2DA"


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
    admin, name = _ADMIN.strip(), f"e1004_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert MIGRATION.name not in pg_template.failed
        _val(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{AUTH}', 'p@m1004.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m1004.in'), ('{OTHER}', 'G', 'g@m1004.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES ('{PARTNER}', '{FIRM}', '{AUTH}', 'p@m1004.test', 'P', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type, gstin) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited', '{MH}'), ('{THEIRS}', '{OTHER}', 'T', 'Private Limited', NULL);
            INSERT INTO client_gst_registrations (firm_id, client_id, gstin, state_code, registration_type, filing_frequency, deducts_on) VALUES
                ('{FIRM}', '{CLIENT}', '{DEDUCTOR}', '27', 'tds_deductor', 'monthly', 'metal_scrap'), ('{FIRM}', '{CLIENT}', '{KA}', '29', 'regular', 'monthly', NULL),
                ('{OTHER}', '{THEIRS}', '{THEIR_DEDUCTOR}', '27', 'tds_deductor', 'monthly', NULL);
            INSERT INTO vendors (id, firm_id, client_id, name, gstin) VALUES ('{DEALER}', '{FIRM}', '{CLIENT}', 'Bharat Scrap', '27CCCCC2222C1Z8'), ('{FAR}', '{FIRM}', '{CLIENT}', 'Kaveri', '29DDDDD3333D1ZP'),
                ('{UNREGISTERED}', '{FIRM}', '{CLIENT}', 'Roadside', NULL);
            INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT}', 'Public Works');""")
        yield d
    finally:
        subprocess.run(["psql", f"{admin} dbname=postgres", "-X", "-q", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);'], capture_output=True, text=True)


def _row(**more) -> dict:
    return {"deductor_gstin": DEDUCTOR, "vendor_id": DEALER, "deductee_gstin": "27CCCCC2222C1Z8", "document_no": "SC/1", "document_date": "2026-09-10",
            "document_value_paise": 47_200_000, "deducted_on": "2026-09-12", "liable_paise": 40_000_000, "cgst_paise": 400_000, "sgst_paise": 400_000, "created_by": PARTNER, **more}


def _deduct(dsn, replaces=(), **more) -> subprocess.CompletedProcess:
    firm, client = more.pop("firm_id", FIRM), more.pop("client_id", CLIENT)
    said = json.dumps(_row(**more)).replace("'", "''")
    return _psql(dsn, f"SELECT public.record_gst_tds_deduction('{firm}', '{client}', '{said}'::jsonb, ARRAY[{', '.join(repr(str(r)) for r in replaces)}]::uuid[]);")


def _made(dsn, replaces=(), **more) -> dict:
    r = _deduct(dsn, replaces, **more)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _file_it(dsn, period="092026", on="2026-10-08", arn="AA1") -> subprocess.CompletedProcess:
    return _psql(dsn, f"SELECT public.record_gst_tds_return('{FIRM}', '{CLIENT}', '{DEDUCTOR}', '{period}', '{on}', '{arn}', '{PARTNER}');")


def _back(dsn, deduction, put_back=None) -> subprocess.CompletedProcess:
    freed = "NULL" if put_back is None else f"ARRAY[{', '.join(repr(str(r)) for r in put_back)}]::uuid[]"
    return _psql(dsn, f"SELECT public.take_back_gst_tds_deduction('{FIRM}', '{CLIENT}', '{deduction}', '{PARTNER}', {freed});")


# ── The number of each kind of registration ──────────────────────────────────

@pytest.mark.parametrize("kind, number, taken", [
    ("tds_deductor", "27AAAAA0000A3D9", True), ("tds_deductor", "27MUMA12345B1D5", True), ("tcs_collector", "27AAAAA0000A1CD", True), ("regular", "24AAAAA0000A1Z8", True),
    ("tcs_collector", "27AAAAA0000A3Z0", False), ("regular", "27AAAAA0000A3D9", False), ("input_service_distributor", "27AAAAA0000A1CD", False)])
def test_a_number_is_checked_by_the_shape_of_its_own_kind(dsn, kind, number, taken):
    r = _psql(dsn, f"INSERT INTO client_gst_registrations (firm_id, client_id, gstin, state_code, registration_type, filing_frequency) VALUES ('{FIRM}', '{CLIENT}', '{number}', '{number[:2]}', '{kind}', 'monthly');")
    assert (r.returncode == 0) is taken, r.stderr


def test_the_clients_own_number_follows_the_kind_it_is_of(dsn):
    of = lambda gstin, kind: _psql(dsn, f"UPDATE clients SET gstin = '{gstin}', gst_registration_type = '{kind}' WHERE id = '{THEIRS}';")      # noqa: E731
    assert of("27AAAAA0000A3D9", "tds_deductor").returncode == 0 and of("27AAAAA0000A1CD", "tcs_collector").returncode == 0 and of("27AAAAA0000A3Z0", "regular").returncode == 0
    assert of("27AAAAA0000A3D9", "regular").returncode != 0 and of("27AAAAA0000A3Z0", "tcs_collector").returncode != 0


def test_only_a_deductor_says_what_it_deducts_from(dsn):
    assert _psql(dsn, f"UPDATE client_gst_registrations SET deducts_on = 'metal_scrap' WHERE gstin = '{KA}';").returncode != 0
    assert _psql(dsn, f"UPDATE client_gst_registrations SET deducts_on = 'gold' WHERE gstin = '{DEDUCTOR}';").returncode != 0


# ── A deduction and its month ────────────────────────────────────────────────

def test_deductions_are_numbered_in_one_series_a_financial_year(dsn):
    numbers = [_made(dsn, deducted_on=day, document_no=f"SC/{n}")["voucher_no"] for n, day in enumerate(("2026-03-31", "2026-04-01", "2026-09-12", "2027-03-31"))]
    assert numbers == ["GTD/25-26/0001", "GTD/26-27/0001", "GTD/26-27/0002", "GTD/26-27/0003"]


@pytest.mark.parametrize("wrong", [{"sgst_paise": 300_000}, {"cgst_paise": 0, "sgst_paise": 0}, {"liable_paise": 700_000}, {"document_no": " "}, {"deductee_gstin": "27CCCCC"}])
def test_a_row_that_cannot_be_is_refused(dsn, wrong):
    assert _deduct(dsn, **wrong).returncode != 0 and _val(dsn, "SELECT count(*) FROM gst_tds_deductions;") == "0"


def test_a_row_names_only_what_is_its_own_client_s(dsn):
    assert "is not a registration of this client" in _deduct(dsn, deductor_gstin=THEIR_DEDUCTOR).stderr
    assert "Client not found" in _deduct(dsn, firm_id=OTHER).stderr
    assert _deduct(dsn, client_id=THEIRS, firm_id=OTHER, deductor_gstin=THEIR_DEDUCTOR).returncode != 0, "the supplier is another client's"
    assert "Purchase bill not found" in _deduct(dsn, purchase_bill_id=str(uuid.uuid4())).stderr


def test_a_filed_month_takes_nothing_more_and_gives_nothing_back(dsn):
    first = _made(dsn)
    assert _file_it(dsn).returncode == 0
    for refused in (_deduct(dsn, document_no="SC/2"), _back(dsn, first["id"]), _psql(dsn, f"UPDATE gst_tds_deductions SET liable_paise = 39000000 WHERE id = '{first['id']}';"),
                    _psql(dsn, f"UPDATE gst_tds_deductions SET deducted_on = '2026-10-01' WHERE id = '{first['id']}';")):
        assert "recorded as filed on 8 October 2026" in refused.stderr
    assert _psql(dsn, f"UPDATE gst_tds_deductions SET journal_entry_id = NULL WHERE id = '{first['id']}';").returncode == 0, "what the return does not say may still be written"
    assert _made(dsn, deducted_on="2026-10-01", document_no="SC/2")["voucher_no"] == "GTD/26-27/0002"


def test_a_deduction_waits_for_a_filing_being_recorded_and_is_then_refused(dsn):
    """Both take the registration's lock, so a deduction cannot slip into a month between its last reading and its filing."""
    filing = subprocess.Popen(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c",
                               f"BEGIN; SELECT public.record_gst_tds_return('{FIRM}', '{CLIENT}', '{DEDUCTOR}', '092026', '2026-10-08', 'A', NULL); SELECT pg_sleep(2); COMMIT;"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for _ in range(60):
        if _val(dsn, "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted AND database = (SELECT oid FROM pg_database WHERE datname = current_database());") != "0":
            break
    late = _deduct(dsn)
    assert filing.wait(timeout=20) == 0, filing.stderr.read()
    assert "recorded as filed" in late.stderr


def test_the_return_of_a_month_is_one_row_and_the_last_word(dsn):
    first = _file_it(dsn).stdout.strip()
    assert _file_it(dsn, on="2026-10-09", arn="AA2").stdout.strip() == first
    assert _val(dsn, "SELECT count(*) || ' ' || min(filed_on) || ' ' || min(arn) FROM gst_tds_returns;") == "1 2026-10-09 AA2"


# ── A filed row said again ───────────────────────────────────────────────────

def test_a_filed_row_is_said_again_by_a_later_one_and_given_back_when_that_is_taken_back(dsn):
    a, b = _made(dsn), _made(dsn, deducted_on="2026-09-20")
    october = dict(deducted_on="2026-10-05", liable_paise=0, cgst_paise=0, sgst_paise=0)
    assert "not recorded as filed" in _deduct(dsn, [a["id"], b["id"]], **october).stderr, "an open month is put right by taking the deduction back"
    _file_it(dsn)
    again = _made(dsn, [a["id"], b["id"]], **october)
    assert _val(dsn, f"SELECT count(*) FROM gst_tds_deductions WHERE replaced_by = '{again['id']}';") == "2"
    assert _val(dsn, f"SELECT is_amendment FROM gst_tds_deductions WHERE id = '{again['id']}';") == "t"
    assert "corrected or taken back while it was open" in _deduct(dsn, [a["id"]], **october).stderr
    assert _deduct(dsn, **october).returncode != 0, "only an amendment may come to nothing"
    freed = json.loads(_back(dsn, again["id"]).stdout)
    assert sorted(freed["freed"]) == sorted([a["id"], b["id"]]) and _val(dsn, "SELECT count(*) FROM gst_tds_deductions WHERE replaced_by IS NOT NULL;") == "0"
    assert _back(dsn, again["id"], freed["freed"]).returncode == 0
    assert _val(dsn, f"SELECT count(*) FROM gst_tds_deductions WHERE replaced_by = '{again['id']}' AND cancelled_at IS NULL;") == "2", "a take-back whose entry was not reversed is undone whole"


def test_a_row_a_later_one_says_again_is_taken_back_after_it(dsn):
    a = _made(dsn)
    _file_it(dsn)
    b = _made(dsn, [a["id"]], deducted_on="2026-10-05")
    _file_it(dsn, "102026", "2026-11-08")
    c = _made(dsn, [b["id"]], deducted_on="2026-11-10")
    assert "was corrected by GTD/26-27/0003" in _back(dsn, b["id"]).stderr
    assert _back(dsn, c["id"]).returncode == 0 and "recorded as filed" in _back(dsn, b["id"]).stderr


# ── The bills it is asked about ──────────────────────────────────────────────

def _bill(dsn, no, *lines, vendor=DEALER, day="2026-09-10", inter=False, status="received", under=None, more="", values="") -> str:
    """lines: (code, rupees, rate in basis points)."""
    bill, total = str(uuid.uuid4()), sum(v for _, v, _ in lines) * 100
    tax = sum(v * r // 100 for _, v, r in lines)
    igst, half = (tax, 0) if inter else (0, tax // 2)
    named = f"'{under}'" if under else "NULL"
    _val(dsn, f"""
        SET session_replication_role = replica;
        INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, our_reference, bill_date, status, is_interstate, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, total_paise,
                                    net_payable_paise, registration_gstin{more}) VALUES
            ('{bill}', '{FIRM}', '{CLIENT}', '{vendor}', '{no}', 'PB/{no}', '{day}', '{status}', {str(inter).lower()}, {total}, {igst}, {half}, {half}, {total + tax}, {total + tax}, {named}{values});""")
    for code, rupees, rate in lines:
        said = f"'{code}'" if code else "NULL"
        _val(dsn, f"SET session_replication_role = replica; INSERT INTO purchase_bill_lines (bill_id, description, hsn_sac, quantity, rate_paise, taxable_amount_paise, gst_rate_bps, line_total_paise) "
                  f"VALUES ('{bill}', 'x', {said}, 1, {rupees * 100}, {rupees * 100}, {rate}, {rupees * 100});")
    return bill


def _asked(dsn, *, codes=True, unnamed=True, state="27", registrations=(MH,), first="2025-04-01", month="2026-09-01", last="2026-09-30", limit=200) -> dict:
    """The database's answer, which is also the answer of the double every other test of this feature runs on: each scenario below holds the two together."""
    said = lambda v: "ARRAY[" + ", ".join(f"'{x}'" for x in v) + "]::text[]"      # noqa: E731
    got = json.loads(_val(dsn, f"SELECT public.bills_a_gst_deductor_may_deduct_from('{FIRM}', '{CLIENT}', {said(registrations)}, {str(unnamed).lower()}, '{state}', '{first}', '{month}', '{last}', "
                               f"{said(rule.SCRAP_CODES) if codes else 'NULL'}, {said(rule.MIXED_CODES) if codes else 'NULL'}, {limit});"))
    double = FakeDB()
    for table in ("purchase_bills", "purchase_bill_lines", "vendors", "gst_tds_deductions", "gst_tds_not_due"):
        double._tables[table] = json.loads(_val(dsn, f"SELECT COALESCE(jsonb_agg(to_jsonb(t)), '[]') FROM {table} t;"))
    assert got == double.rpc("bills_a_gst_deductor_may_deduct_from", {
        "p_firm_id": FIRM, "p_client_id": CLIENT, "p_registrations": list(registrations), "p_unnamed": unnamed, "p_state": state, "p_from": first, "p_month_start": month, "p_to": last,
        "p_codes": list(rule.SCRAP_CODES) if codes else None, "p_mixed": list(rule.MIXED_CODES) if codes else None, "p_limit": limit}).execute().data
    return got


def test_a_buyer_of_scrap_is_asked_about_scrap_and_a_code_that_does_not_say(dsn):
    scrap, sheets = _bill(dsn, "1", ("7204 49 00", 400_000, 1800)), _bill(dsn, "2", ("7208", 400_000, 1800))
    short, mixed, none = _bill(dsn, "3", ("72", 10, 1800)), _bill(dsn, "4", ("811292", 10, 1800)), _bill(dsn, "5", (None, 10, 1800))
    both = _bill(dsn, "6", ("7208", 10, 1800), ("7404", 20, 1800))
    nil = _bill(dsn, "7", ("7204", 10, 0))
    got = _asked(dsn)
    assert set(got["asked"]) == {scrap, short, mixed, both} and got["no_code"] == [none] and got["asked_in_all"] == 4
    assert sheets not in got["asked"] and nil not in got["asked"]
    assert set(_asked(dsn, codes=False)["asked"]) == {scrap, sheets, short, mixed, none, both}, "a body of the Government deducts from every taxable supply"


def test_it_is_asked_about_the_bills_of_its_own_state_and_of_no_other(dsn):
    named, unnamed, karnataka = _bill(dsn, "1", ("7204", 10, 1800), under=MH), _bill(dsn, "2", ("7204", 10, 1800)), _bill(dsn, "3", ("7204", 10, 1800), under=KA)
    assert set(_asked(dsn)["asked"]) == {named, unnamed} and _asked(dsn, unnamed=False)["asked"] == [named] and _asked(dsn, registrations=(KA,), unnamed=False, state="29")["asked"] == []
    assert karnataka not in _asked(dsn)["asked"]


def test_a_local_purchase_in_another_state_is_left_out_and_one_across_the_line_is_not(dsn):
    there, across = _bill(dsn, "1", ("7204", 10, 1800), vendor=FAR), _bill(dsn, "2", ("7204", 10, 1800), vendor=FAR, inter=True)
    assert _asked(dsn)["asked"] == [across] and there


def test_a_supplier_with_no_number_is_counted_for_the_month_and_never_listed(dsn):
    _bill(dsn, "1", ("7204", 10, 1800), vendor=UNREGISTERED)
    _bill(dsn, "2", ("7204", 10, 1800), vendor=UNREGISTERED, day="2026-08-10")
    _bill(dsn, "3", ("7204", 10, 1800), vendor=UNREGISTERED, more=", is_reverse_charge", values=", true")
    assert (_asked(dsn)["asked"], _asked(dsn)["no_gstin"]) == ([], 1)


@pytest.mark.parametrize("kind", [{"status": "draft"}, {"status": "cancelled"}, {"day": "2026-10-01"}, {"day": "2025-03-31"}, {"more": ", is_opening", "values": ", true"},
                                  {"more": ", deleted_at", "values": ", now()"}])
def test_a_bill_that_is_none_of_the_months_is_not_asked_about(dsn, kind):
    _bill(dsn, "1", ("7204", 10, 1800), **kind)
    assert _asked(dsn)["asked"] == []


def test_a_bill_deducted_from_in_full_or_answered_for_is_not_asked_about_again(dsn):
    bill, answered = _bill(dsn, "1", ("7204", 400_000, 1800)), _bill(dsn, "2", ("7204", 10, 1800))
    _val(dsn, f"INSERT INTO gst_tds_not_due (firm_id, client_id, purchase_bill_id, bill_dated, reason) VALUES ('{FIRM}', '{CLIENT}', '{answered}', '2026-09-10', 'contract_within_the_limit');")
    part = _made(dsn, purchase_bill_id=bill, liable_paise=30_000_000, cgst_paise=300_000, sgst_paise=300_000)
    assert _asked(dsn)["asked"] == [bill]
    _made(dsn, purchase_bill_id=bill, liable_paise=10_000_000, cgst_paise=100_000, sgst_paise=100_000)
    assert _asked(dsn)["asked"] == []
    assert _back(dsn, part["id"]).returncode == 0 and _asked(dsn)["asked"] == [bill]


def test_the_list_is_cut_at_what_is_shown_and_counted_in_full(dsn):
    bills = [_bill(dsn, str(n), ("7204", 10, 1800), day=f"2026-09-0{n}") for n in (3, 1, 2)]
    got = _asked(dsn, limit=2)
    assert got["asked"] == [bills[1], bills[2]] and got["asked_in_all"] == 3


# ── The ledger ───────────────────────────────────────────────────────────────

def _entry(dsn, source_id, *lines, source_type="gst_tds", day="2026-09-12", no="GTD/26-27/0001") -> subprocess.CompletedProcess:
    """lines: (system key, debit, credit, {column: id})."""
    entry, said = str(uuid.uuid4()), []
    for n, (key, debit, credit, names) in enumerate(lines):
        account = f"(SELECT id FROM chart_of_accounts WHERE firm_id = '{FIRM}' AND system_account_key = '{key}' LIMIT 1)"
        columns, values = "".join(f", {c}" for c in names), "".join(f", '{v}'" for v in names.values())
        said.append(f"INSERT INTO journal_lines (journal_entry_id, account_id, debit_paise, credit_paise, line_order{columns}) VALUES ('{entry}', {account}, {debit}, {credit}, {n}{values});")
    return _psql(dsn, f"""BEGIN;
        INSERT INTO journal_entries (id, firm_id, client_id, entry_date, reference_no, narration, entry_type, is_posted, source_type, source_id)
        VALUES ('{entry}', '{FIRM}', '{CLIENT}', '{day}', '{no}', 'n', 'Journal', true, '{source_type}', '{source_id}');
        {' '.join(said)} COMMIT;""")


def _chart(dsn) -> None:
    _val(dsn, f"""INSERT INTO chart_of_accounts (firm_id, account_code, account_name, account_type, account_subtype, system_account_key) VALUES
        ('{FIRM}', '2001', 'Trade Payables', 'Liability', 'Current Liability', 'accounts_payable'), ('{FIRM}', '1100', 'Trade Receivables', 'Asset', 'Current Asset', 'accounts_receivable'),
        ('{FIRM}', '2016', 'GST Deducted at Source Payable', 'Liability', 'Current Liability', 'gst_deducted_payable'), ('{FIRM}', '1404', 'GST Deducted by Customers', 'Asset', 'Tax', 'gst_deducted_by_customers');""")


def test_an_entry_of_this_kind_settles_the_bill_and_is_on_the_supplier_s_account(dsn):
    _chart(dsn)
    bill = _bill(dsn, "1", ("7204", 400_000, 1800))
    before = int(_val(dsn, f"SELECT outstanding_paise FROM purchase_bills WHERE id = '{bill}';"))
    made = _made(dsn, purchase_bill_id=bill)
    done = _entry(dsn, made["id"], ("accounts_payable", 800_000, 0, {"vendor_id": DEALER, "settles_bill_id": bill}), ("gst_deducted_payable", 0, 800_000, {}))
    assert done.returncode == 0, done.stderr
    assert int(_val(dsn, f"SELECT outstanding_paise FROM purchase_bills WHERE id = '{bill}';")) == before - 800_000
    stranger = _entry(dsn, made["id"], ("accounts_payable", 1, 0, {"vendor_id": str(uuid.uuid4())}), ("gst_deducted_payable", 0, 1, {}), no="X")
    assert stranger.returncode != 0


def test_a_kind_that_names_nobody_may_not_name_a_party(dsn):
    """The columns are for the entries that say whom they are for. A sale or a payment names its party by its own document."""
    _chart(dsn)
    refused = _entry(dsn, str(uuid.uuid4()), ("accounts_payable", 800_000, 0, {"vendor_id": DEALER}), ("gst_deducted_payable", 0, 800_000, {}), source_type="purchase_bill")
    assert refused.returncode != 0


def test_every_firm_that_has_a_chart_has_the_two_ledgers(dsn):
    _val(dsn, f"INSERT INTO chart_of_accounts (firm_id, account_code, account_name, account_type) VALUES ('{FIRM}', '2016', 'Something else', 'Liability');")
    r = _file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr
    assert _val(dsn, f"SELECT string_agg(account_code || ' ' || account_name, ', ' ORDER BY account_code) FROM chart_of_accounts WHERE firm_id = '{FIRM}' AND system_account_key LIKE 'gst_deducted%';") == \
        "1404 GST Deducted by Customers, 2016-GDS GST Deducted at Source Payable"


# ── Tax a customer deducted ──────────────────────────────────────────────────

def _credit(dsn, **more) -> subprocess.CompletedProcess:
    row = {"firm_id": FIRM, "client_id": CLIENT, "gstin": MH, "voucher_no": "GTC/26-27/0001", "kind": "tds", "customer_id": CUSTOMER, "taken_on": "2026-09-20", "liable_paise": 100_000, "igst_paise": 0,
           "cgst_paise": 1_000, "sgst_paise": 1_000, "taken_by_gstin": "27AAAAA0000A1DB", **more}
    return _psql(dsn, f"INSERT INTO gst_tds_credits ({', '.join(row)}) VALUES ({', '.join('NULL' if v is None else repr(v) for v in row.values())});")


@pytest.mark.parametrize("more, taken", [
    ({}, True), ({"taken_by_gstin": None}, True), ({"kind": "tcs", "taken_by_gstin": "27AAAAA0000A1CD"}, True), ({"accepted_on": "2026-09-21"}, True),
    ({"kind": "tcs"}, False), ({"kind": "gift"}, False), ({"sgst_paise": 999}, False), ({"liable_paise": 1_999}, False), ({"accepted_on": "2026-09-19"}, False),
    ({"gstin": THEIR_DEDUCTOR}, False), ({"gstin": "24AAAAA0000A1Z8"}, False)])
def test_what_a_customer_deducted_is_kept_where_it_could_be_true(dsn, more, taken):
    r = _credit(dsn, **more)
    assert (r.returncode == 0) is taken, r.stderr


# ── Whose tables they are ────────────────────────────────────────────────────

def test_a_signed_in_session_reads_writes_and_runs_none_of_it(dsn):
    as_partner = lambda sql: _psql(dsn, f"SET request.jwt.claims = '{json.dumps({'sub': AUTH, 'role': 'authenticated'})}'; SET ROLE authenticated; {sql}")      # noqa: E731
    for table in TABLES:
        for asked in (f"SELECT count(*) FROM {table}", f"DELETE FROM {table}", f"UPDATE {table} SET firm_id = firm_id"):
            assert "permission denied" in as_partner(asked + ";").stderr, (table, asked)
    for call in (f"record_gst_tds_deduction('{FIRM}', '{CLIENT}', '{{}}'::jsonb, '{{}}'::uuid[])", f"take_back_gst_tds_deduction('{FIRM}', '{CLIENT}', '{FIRM}', NULL, NULL)",
                 f"record_gst_tds_return('{FIRM}', '{CLIENT}', '{DEDUCTOR}', '092026', '2026-10-08', 'A', NULL)",
                 f"bills_a_gst_deductor_may_deduct_from('{FIRM}', '{CLIENT}', NULL, true, '27', '2026-04-01', '2026-09-01', '2026-09-30', NULL, NULL, 1)"):
        assert "permission denied" in as_partner(f"SELECT public.{call};").stderr, call


def test_the_migration_runs_twice_and_its_rollback_is_refused_while_a_deduction_is_on_record(dsn):
    again = _file(dsn, MIGRATION)
    assert again.returncode == 0, again.stderr
    made = _made(dsn)
    assert _back(dsn, made["id"]).returncode == 0
    refused = _file(dsn, ROLLBACK)
    assert "is not undone while tax deducted under GST is recorded" in refused.stderr, "even one taken back: its entry and its reversal name the supplier"
    _val(dsn, f"DELETE FROM gst_tds_deductions; DELETE FROM client_gst_registrations WHERE gstin IN ('{DEDUCTOR}', '{THEIR_DEDUCTOR}');")
    for _ in range(2):
        r = _file(dsn, ROLLBACK)
        assert r.returncode == 0, r.stderr
    assert _val(dsn, "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public' AND table_name LIKE 'gst_tds%';") == "0"
    assert _val(dsn, "SELECT count(*) FROM pg_proc WHERE proname IN ('record_gst_tds_deduction', 'take_back_gst_tds_deduction', 'record_gst_tds_return', 'bills_a_gst_deductor_may_deduct_from', "
                     "'a_filed_gstr7_keeps_its_rows');") == "0"
    r = _file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr
