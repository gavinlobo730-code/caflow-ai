"""Migration 970 on real PostgreSQL: a year's inward supplies by HSN code, unit and rate (POST-B-098).

WHAT IS PROVEN HERE: received bills of the days asked for, a supplier's price rise added and a purchase return taken off; a foreign bill in rupees by its header's own
conversion, the same rounding `amount_in_rupees` does; an import read off its Bill of Entry's items in place of the foreign supplier's bill; an opening bill, a draft, another
client, another firm and another registration left out; and that the server alone may call it.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid

import pytest

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="needs HARNESS_PG and psql on PATH")


def _id(n: str) -> str:
    return f"97000000-0000-0000-0000-0000000000{n}"


FIRM, OTHER, CLIENT, THEIRS, SISTER = _id("f1"), _id("f2"), _id("c1"), _id("c2"), _id("c3")
FN = "public.gstr9_inward_by_code(uuid, uuid, date, date, text, boolean)"
SECOND = "29AAPFU0939F1ZR"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1", *(["-tA"] if tuples else []), "-c", sql], capture_output=True, text=True)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"m970_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        assert not [f for f in pg_template.failed if f.startswith("970_")], "migration 970 did not apply, so everything below would pass vacuously"
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F970', 'f970@t.in'), ('{OTHER}', 'G970', 'g970@t.in');
            INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type, financial_year_start) VALUES
              ('{CLIENT}', '{FIRM}', 'C', 'C', 'Private Limited', '2025-04-01'), ('{SISTER}', '{FIRM}', 'E', 'E', 'Private Limited', '2025-04-01'),
              ('{THEIRS}', '{OTHER}', 'D', 'D', 'Private Limited', '2025-04-01');
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{CLIENT}', '{FIRM}', '{CLIENT}', 'V'), ('{SISTER}', '{FIRM}', '{SISTER}', 'V'), ('{THEIRS}', '{OTHER}', '{THEIRS}', 'V');
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _bill(dsn: str, n: int, hsn: str, value: int, *, firm=FIRM, client=CLIENT, day="2025-06-01", status="received", unit="nos", rate=1800, qty="2", igst=0, extra: str = "", values: str = "") -> str:
    bill = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"970.{n}"))
    r = _psql(dsn, f"""
        INSERT INTO purchase_bills (id, firm_id, client_id, vendor_id, bill_no, bill_date, status{extra}) VALUES ('{bill}', '{firm}', '{client}', '{client}', 'B{n}', '{day}', '{status}'{values});
        INSERT INTO purchase_bill_lines (bill_id, description, hsn_sac, unit, gst_rate_bps, quantity, rate_paise, taxable_amount_paise, igst_paise)
          VALUES ('{bill}', 'x', NULLIF('{hsn}', ''), '{unit}', {rate}, {qty}, 1, {value}, {igst});""")
    assert r.returncode == 0, r.stderr
    return bill


def _rows(dsn: str, *, gstin: str = "NULL", main: str = "TRUE") -> list[str]:
    r = _psql(dsn, f"SELECT * FROM public.gstr9_inward_by_code('{FIRM}', '{CLIENT}', '2025-04-01', '2026-03-31', {gstin}, {main})", tuples=True)
    assert r.returncode == 0, r.stderr
    return [line for line in r.stdout.splitlines() if line]


def test_the_years_bills_are_added_up_by_code_unit_and_rate_and_nothing_else_is_counted(db):
    _bill(db, 1, "8482", 100_00, igst=18_00)
    _bill(db, 2, "8482 ", 50_00, unit=" NOS ", day="2026-03-31", igst=9_00)
    _bill(db, 3, "8482", 7_00, unit="KGS")
    _bill(db, 4, "", 5_00)
    for n, over in enumerate(({"status": "draft"}, {"status": "cancelled"}, {"day": "2025-03-31"}, {"day": "2026-04-01"}, {"client": SISTER}, {"client": THEIRS, "firm": OTHER},
                              {"extra": ", is_opening", "values": ", TRUE"}), start=10):
        _bill(db, n, "8482", 1_000_00, **over)
    assert _rows(db) == ["8482|KGS|1800|2.000|700|0|0|0|0", "8482|NOS|1800|4.000|15000|2700|0|0|0", "|NOS|1800|2.000|500|0|0|0|0"]


def test_a_return_takes_off_and_a_price_rise_adds(db):
    bill = _bill(db, 1, "8482", 100_00, igst=18_00)
    r = _psql(db, f"""
        INSERT INTO debit_notes (id, firm_id, client_id, vendor_id, purchase_bill_id, debit_note_no, debit_note_date, status) VALUES ('{bill}', '{FIRM}', '{CLIENT}', '{CLIENT}', '{bill}', 'D1', '2025-07-01', 'issued');
        INSERT INTO debit_note_lines (debit_note_id, description, hsn_sac, unit, gst_rate_bps, quantity, rate_paise, taxable_amount_paise, igst_paise) VALUES ('{bill}', 'x', '8482', 'NOS', 1800, 0.5, 1, 2500, 450);
        INSERT INTO purchase_credit_notes (id, firm_id, client_id, vendor_id, purchase_bill_id, credit_note_no, credit_note_date, status) VALUES ('{bill}', '{FIRM}', '{CLIENT}', '{CLIENT}', '{bill}', 'C1', '2025-07-02', 'issued');
        INSERT INTO purchase_credit_note_lines (credit_note_id, description, hsn_sac, unit, gst_rate_bps, quantity, rate_paise, taxable_amount_paise, igst_paise) VALUES ('{bill}', 'x', '8482', 'NOS', 1800, 0, 1, 1000, 180);""")
    assert r.returncode == 0, r.stderr
    assert _rows(db) == ["8482|NOS|1800|1.500|8500|1530|0|0|0"]


def test_a_foreign_bill_is_counted_in_rupees_as_the_product_converts_it(db):
    from domain.currency.lines_in_rupees import amount_in_rupees
    header = {"txn_currency": "USD", "txn_taxable": 300_00, "taxable_amount_paise": 25_501_07}
    _bill(db, 1, "998314", 100_01, unit="", rate=1800, igst=18_00, extra=", txn_currency, txn_taxable, taxable_amount_paise, exchange_rate",
          values=f", 'USD', {header['txn_taxable']}, {header['taxable_amount_paise']}, 85")
    assert _rows(db) == [f"998314||1800|2.000|{amount_in_rupees(header, 100_01)}|{amount_in_rupees(header, 18_00)}|0|0|0"]


def test_an_import_is_read_off_the_bill_of_entry_and_not_twice(db):
    bill = _bill(db, 1, "8482", 90_000_00, rate=0)
    boe, journal, cash = (str(uuid.uuid4()) for _ in range(3))
    seed = _psql(db, f"""
        INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES ('{cash}', '{FIRM}', '{CLIENT}', 'X1', 'Current Account', 'Asset');
        INSERT INTO journal_entries (id, firm_id, client_id, entry_date, narration, reference_no, entry_type, is_posted, status) VALUES ('{journal}', '{FIRM}', '{CLIENT}', '2025-06-20', 'x', 'R', 'Journal', TRUE, 'posted');
        INSERT INTO bills_of_entry (id, firm_id, client_id, be_number, be_date, port_code, igst_paise, purchase_bill_id) VALUES ('{boe}', '{FIRM}', '{CLIENT}', '1', '2025-06-20', 'INNSA1', 1980000, '{bill}');""")
    assert seed.returncode == 0, seed.stderr
    assert _rows(db) == ["8482|NOS|0|2.000|9000000|0|0|0|0"], "a draft Bill of Entry speaks for nothing"
    r = _psql(db, f"""
        INSERT INTO bill_of_entry_lines (firm_id, client_id, bill_of_entry_id, position, hsn_code, uqc, quantity, assessable_value_paise, basic_customs_duty_paise, igst_paise)
          VALUES ('{FIRM}', '{CLIENT}', '{boe}', 1, '84821011', 'NOS', 2, 10000000, 1000000, 1980000);
        UPDATE bills_of_entry SET status = 'posted', journal_entry_id = '{journal}', payment_account_id = '{cash}' WHERE id = '{boe}';""")
    assert r.returncode == 0, r.stderr
    assert _rows(db) == ["84821011|NOS||2.000|10000000|1980000|0|0|0"], "no rate is made up for it, and the foreign supplier's bill is not counted beside it"


def test_each_registration_gets_its_own_and_a_bill_that_names_none_is_the_main_ones(db):
    r = _psql(db, f"INSERT INTO client_gst_registrations (firm_id, client_id, gstin, state_code) VALUES ('{FIRM}', '{CLIENT}', '{SECOND}', '29');")
    assert r.returncode == 0, r.stderr
    _bill(db, 1, "8482", 100_00)
    _bill(db, 2, "7318", 200_00, extra=", registration_gstin", values=f", '{SECOND}'")
    assert [r.split("|")[0] for r in _rows(db, gstin=f"'{SECOND}'", main="FALSE")] == ["7318"]
    assert [r.split("|")[0] for r in _rows(db, gstin="'27AAPFU0939F1ZV'")] == ["8482"]
    assert [r.split("|")[0] for r in _rows(db)] == ["7318", "8482"]


def test_the_server_alone_may_call_it(db):
    for role, may in (("anon", "f"), ("authenticated", "f"), ("service_role", "t")):
        assert _psql(db, f"SELECT has_function_privilege('{role}', '{FN}', 'EXECUTE')", tuples=True).stdout.strip() == may
