"""Migrations 911 to 915 on real Postgres: what each new table and column holds, what it refuses, and that no signed-in session reaches the four tables
(POST-C-031, POST-A-850, 851, 806, 859, POST-C-043, POST-C-151)."""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FIRM = "91100000-0000-0000-0000-000000000001"
OTHER_FIRM = "91100000-0000-0000-0000-000000000002"
CLIENT = "91100000-0000-0000-0000-0000000000c1"
EMP = "91100000-0000-0000-0000-0000000000e1"
VENDOR = "91100000-0000-0000-0000-0000000000f1"
CHALLAN = "91100000-0000-0000-0000-0000000000a1"
LINE = "91100000-0000-0000-0000-0000000000b1"
GSTIN = "27AAPFU0939F1ZV"
TABLES = ("gst_portal_statement_openings", "gst_iff_furnished", "payroll_voluntary_pf", "client_equity_shares")


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)


def _one(dsn, sql) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"c5_m911_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        _one(dsn, f"""
          INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER_FIRM}', 'G', 'g@t.in');
          INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited');
          INSERT INTO payroll_employees (id, firm_id, client_id, name, status) VALUES ('{EMP}', '{FIRM}', '{CLIENT}', 'Asha', 'active');
          INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{VENDOR}', '{FIRM}', '{CLIENT}', 'Acme GmbH');
          INSERT INTO delivery_challans (id, firm_id, client_id, document_no, document_date, reason, status)
            VALUES ('{CHALLAN}', '{FIRM}', '{CLIENT}', 'JW-1', '2026-05-01', 'job_work', 'issued');
          INSERT INTO delivery_challan_lines (id, challan_id, firm_id, client_id, description, quantity)
            VALUES ('{LINE}', '{CHALLAN}', '{FIRM}', '{CLIENT}', 'Castings', 10);""")
        yield dsn
    finally:
        _psql(f"{admin} dbname=postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _insert(table: str, defaults: dict, over: dict) -> str:
    v = {"firm_id": f"'{FIRM}'", "client_id": f"'{CLIENT}'", **defaults, **over}
    return f"INSERT INTO public.{table} ({', '.join(v)}) VALUES ({', '.join(str(x) for x in v.values())});"


def opening(**o) -> str:
    return _insert("gst_portal_statement_openings", dict(gstin=f"'{GSTIN}'", statement="'credit_reclaim'", window_start="'2026-04-01'",
                                                          igst_paise=100, cgst_paise=0, sgst_paise=0, cess_paise=0), o)


def iff(**o) -> str:
    return _insert("gst_iff_furnished", dict(gstin=f"'{GSTIN}'", period="'042026'", furnished_on="'2026-05-12'",
                                             documents="'[{\"reference_no\": \"A-1\"}]'::jsonb"), o)


def voluntary(**o) -> str:
    return _insert("payroll_voluntary_pf", dict(employee_id=f"'{EMP}'", first_month="'2026-10-01'", rate_bps=1200), o)


def shares(**o) -> str:
    return _insert("client_equity_shares", dict(financial_year="'2026-27'", weighted_average_shares=10000, nominal_value_paise=1000,
                                                preference_dividend_paise=0), o)


def bill(**o) -> str:
    return _insert("purchase_bills", dict(vendor_id=f"'{VENDOR}'", bill_no="'B-1'", bill_date="'2026-10-10'", taxable_amount_paise=100,
                                          total_paise=100, txn_currency="'USD'", exchange_rate="88"), o)


def lot(**o) -> str:
    return _insert("delivery_challan_returns", dict(challan_id=f"'{CHALLAN}'", challan_line_id=f"'{LINE}'", returned_on="'2026-07-01'",
                                                    quantity_returned=1), o)


GOOD = [
    opening(), opening(igst_paise=-500), opening(statement="'reverse_charge'"),
    iff(), iff(period="'052026'", furnished_on="'2026-06-01'"),
    voluntary(), voluntary(rate_bps="NULL", amount_paise=500000, last_month="'2027-03-01'"),
    shares(), shares(has_potential_shares="true", potential_shares=500, potential_shares_earnings_paise=-10), shares(has_potential_shares="false"),
    bill(), bill(tds_exchange_rate="87.5", tds_exchange_rate_date="'2026-10-09'"),
    lot(), lot(lot_kind="'back_from_another_worker'", other_worker_gstin=f"'{GSTIN}'"),
    lot(lot_kind="'back_from_another_worker'", other_worker_state_code="'27'", other_worker_name="'Second'"),
    lot(lot_kind="'supplied_from_the_premises'", supply_invoice_no="'INV-9'", supply_invoice_date="'2026-07-01'"),
    f"UPDATE clients SET gst_registration_date='2020-01-01', gst_registration_end_date='2026-06-30' WHERE id='{CLIENT}';",
    f"UPDATE clients SET gst_registration_end_date='2026-06-30' WHERE id='{CLIENT}';",
]


@pytest.mark.parametrize("sql", GOOD, ids=range(len(GOOD)))
def test_what_each_may_hold(db, sql):
    _one(db, sql)


BAD = [
    (opening(gstin="'27AAPFU0939F1'"), "gst_portal_statement_openings_gstin"),
    (opening(statement="'credit_ledger'"), "gst_portal_statement_openings_statement"),
    (opening(window_start="'2026-04-02'"), "gst_portal_statement_openings_month_start"),
    (iff(period="'062026'", furnished_on="'2026-07-02'"), "gst_iff_furnished_month_of_the_quarter"),
    (iff(period="'132026'"), "gst_iff_furnished_"),
    (iff(furnished_on="'2026-04-30'"), "gst_iff_furnished_after_the_month"),
    (iff(documents="'[]'::jsonb"), "gst_iff_furnished_documents"),
    (iff(documents="'{}'::jsonb"), "gst_iff_furnished_documents"),
    (iff(retracted_at="now()"), "gst_iff_furnished_retraction_says_why"),
    (voluntary(amount_paise=100), "payroll_voluntary_pf_rate_or_amount"),
    (voluntary(rate_bps="NULL"), "payroll_voluntary_pf_rate_or_amount"),
    (voluntary(rate_bps=0), "payroll_voluntary_pf_rate"),
    (voluntary(first_month="'2026-10-15'"), "payroll_voluntary_pf_months"),
    (voluntary(last_month="'2026-09-01'"), "payroll_voluntary_pf_months"),
    (shares(weighted_average_shares=0), "client_equity_shares_counts"),
    (shares(financial_year="'2026'"), "client_equity_shares_fy_label"),
    (shares(potential_shares=5, potential_shares_earnings_paise=0), "client_equity_shares_potential_shares"),
    (shares(has_potential_shares="true"), "client_equity_shares_potential_shares"),
    (shares(has_potential_shares="true", potential_shares_earnings_paise=5), "client_equity_shares_potential_shares"),
    (bill(tds_exchange_rate="87.5"), "purchase_bills_tds_rate_is_dated_and_foreign"),
    (bill(tds_exchange_rate_date="'2026-10-09'"), "purchase_bills_tds_rate_is_dated_and_foreign"),
    (bill(txn_currency="'INR'", exchange_rate=1, tds_exchange_rate="87.5", tds_exchange_rate_date="'2026-10-09'"),
     "purchase_bills_tds_rate_is_dated_and_foreign"),
    (lot(lot_kind="'lost'"), "delivery_challan_returns_lot_kind"),
    (lot(lot_kind="'back_from_another_worker'"), "delivery_challan_returns_names_the_other_worker"),
    (lot(other_worker_state_code="'27'"), "delivery_challan_returns_names_the_other_worker"),
    (lot(lot_kind="'supplied_from_the_premises'", supply_invoice_no="'INV-9'"), "delivery_challan_returns_names_the_supply_invoice"),
    (lot(supply_invoice_no="'INV-9'", supply_invoice_date="'2026-07-01'"), "delivery_challan_returns_names_the_supply_invoice"),
    (f"UPDATE clients SET gst_registration_date='2020-01-01', gst_registration_end_date='2019-12-31' WHERE id='{CLIENT}';",
     "clients_gst_registration_ends_after_it_begins"),
]


@pytest.mark.parametrize("sql,constraint", BAD, ids=range(len(BAD)))
def test_what_each_refuses(db, sql, constraint):
    r = _psql(db, sql)
    assert r.returncode != 0 and constraint in r.stderr, r.stderr


def test_a_month_is_furnished_once_and_a_retracted_one_may_be_recorded_again(db):
    _one(db, iff())
    r = _psql(db, iff())
    assert r.returncode != 0 and "uq_gst_iff_furnished_one_live_per_month" in r.stderr
    _one(db, "UPDATE gst_iff_furnished SET retracted_at = now(), retraction_reason = 'the wrong month';")
    _one(db, iff())
    assert _one(db, "SELECT count(*) FROM gst_iff_furnished") == "2"


@pytest.mark.parametrize("table", TABLES)
def test_the_table_is_the_apis_alone_and_carries_every_client_tables_policies(db, table):
    for role in ("authenticated", "anon"):
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert _one(db, f"SELECT has_table_privilege('{role}', 'public.{table}', '{verb}')") == "f", (role, verb)
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _one(db, f"SELECT has_table_privilege('service_role', 'public.{table}', '{verb}')") == "t", verb
    assert _one(db, f"SELECT relrowsecurity FROM pg_class WHERE oid = 'public.{table}'::regclass") == "t"
    names = _one(db, f"SELECT string_agg(polname, ',' ORDER BY polname) FROM pg_policy WHERE polrelid = 'public.{table}'::regclass")
    assert names == ",".join(f"{table}_{p}" for p in ("assignment_scope", "firm_isolation", "internal_partner_only", "ro_delete", "ro_insert", "ro_update"))


@pytest.mark.parametrize("sql", [opening(), iff(), voluntary(), shares()], ids=TABLES)
def test_a_row_names_a_client_of_its_own_firm(db, sql):
    assert _psql(db, sql.replace(f"'{FIRM}'", f"'{OTHER_FIRM}'")).returncode != 0


def test_an_account_may_be_an_exceptional_item_and_nothing_else_new(db):
    account = ("INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type, schedule_iii_mapping) "
               f"VALUES ('{FIRM}', '{CLIENT}', '{{code}}', 'Account {{code}}', 'Expense', '{{caption}}');")
    _one(db, account.format(code="9901", caption="Exceptional items"))
    _one(db, account.format(code="9902", caption="Other expenses"))
    r = _psql(db, account.format(code="9903", caption="Exceptional Item"))
    assert r.returncode != 0 and "chart_of_accounts_schedule_iii_mapping_check" in r.stderr


def test_a_slip_keeps_how_much_of_the_deduction_is_voluntary(db):
    cols = _one(db, """SELECT string_agg(column_name || ':' || is_nullable || ':' || coalesce(column_default, '-'), ',' ORDER BY column_name)
                       FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'payroll_slips'
                       AND column_name LIKE 'pf_voluntary%'""")
    assert cols == "pf_voluntary_paise:NO:0,pf_voluntary_wages_paise:NO:0"
    assert _one(db, "SELECT convalidated FROM pg_constraint WHERE conname = 'payroll_slips_pf_voluntary_is_within_the_deduction'") == "t"


def test_a_lot_recorded_through_the_function_keeps_its_kind(db):
    out = _one(db, f"""SELECT public.record_challan_lot_atomic('{FIRM}', '{CLIENT}', '{CHALLAN}',
        jsonb_build_object('challan_line_id', '{LINE}', 'returned_on', '2026-07-01', 'quantity_returned', 4, 'lot_kind', 'supplied_from_the_premises',
                           'supply_invoice_no', 'INV-9', 'supply_invoice_date', '2026-07-01')) -> 'lot' ->> 'lot_kind'""")
    assert out == "supplied_from_the_premises"
    _one(db, f"""SELECT public.record_challan_lot_atomic('{FIRM}', '{CLIENT}', '{CHALLAN}',
        jsonb_build_object('challan_line_id', '{LINE}', 'returned_on', '2026-07-02', 'quantity_returned', 1))""")
    assert _one(db, "SELECT string_agg(lot_kind, ',' ORDER BY returned_on) FROM delivery_challan_returns") == \
        "supplied_from_the_premises,back_from_the_same_worker"


def test_each_can_be_rolled_back_over_what_it_kept_and_applied_again(db):
    for sql in (opening(), iff(), voluntary(), shares(), bill(tds_exchange_rate="87.5", tds_exchange_rate_date="'2026-10-09'"),
                lot(lot_kind="'supplied_from_the_premises'", supply_invoice_no="'INV-9'", supply_invoice_date="'2026-07-01'"),
                "INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type, schedule_iii_mapping) "
                f"VALUES ('{FIRM}', '{CLIENT}', '9901', 'Flood loss', 'Expense', 'Exceptional items');"):
        _one(db, sql)
    ups = sorted(p for n in range(911, 916) for p in MIGRATIONS.glob(f"{n}_*.sql") if not p.name.endswith("_rollback.sql"))
    assert len(ups) == 5
    for up in reversed(ups):
        down = up.with_name(up.stem + "_rollback.sql")
        r = subprocess.run(["psql", db, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(down)], capture_output=True, text=True)
        assert r.returncode == 0, (down.name, r.stderr)
    assert _one(db, "SELECT count(*) FROM purchase_bills") == "1" and _one(db, "SELECT count(*) FROM delivery_challan_returns") == "1"
    assert _one(db, "SELECT schedule_iii_mapping IS NULL FROM chart_of_accounts WHERE account_code = '9901'") == "t"
    for up in ups:
        r = subprocess.run(["psql", db, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(up)], capture_output=True, text=True)
        assert r.returncode == 0, (up.name, r.stderr)
