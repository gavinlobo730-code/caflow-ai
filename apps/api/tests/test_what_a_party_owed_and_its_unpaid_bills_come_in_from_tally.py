"""What each customer and supplier owed or was owed when the books began comes in from Tally, with the dated bills behind it (POST-C-153; 27-12-2026).

Tally keeps a party's opening balance on its ledger and lists its open bills under it. The importer took neither, so a client moved over had every
customer and nobody who owed anything, and an ageing that began at nothing. The file here is laid out as Tally's own export of its sample company is
(the owner's file of 27-12-2026, whose names are not in this repository)."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import domain.tally.migration_service as svc
import routers.tally_migration as tm
import services.opening_document_service as ods
import services.party_dependencies as pd
import services.tally_openings_service as tos
from core import db_provider
from domain.accounting import opening_documents as od
from domain.tally import export_reader
from services import opening_balance_service as obs
from services.customer_statement_service import customer_statement_service
from tests.e2e_harness import FakeDB, account_balance, coa_id, seed_standard_coa, trial_balance, wire_e2e

FIRM, CLIENT = "11111111-1111-1111-1111-111111111111", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
PARTNER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@example.test"}
YEAR = "2025-26"


def _bill(name, day, amount, period="", advance="No"):
    return (f"<BILLALLOCATIONS.LIST><BILLDATE>{day}</BILLDATE><NAME>{name}</NAME>" + (f'<BILLCREDITPERIOD JD="1" P="{period}">{period}</BILLCREDITPERIOD>' if period else "")
            + f"<ISADVANCE>{advance}</ISADVANCE><OPENINGBALANCE>{amount}</OPENINGBALANCE></BILLALLOCATIONS.LIST>")


def _ledger(name, group, opening="", bills=""):
    return (f'<TALLYMESSAGE><LEDGER NAME="{name}"><PARENT>{group}</PARENT><OPENINGBALANCE>{opening}</OPENINGBALANCE>{bills}</LEDGER></TALLYMESSAGE>')


FILE = "<ENVELOPE><BODY><DATA>" + "".join([
    '<TALLYMESSAGE><GROUP NAME="Sundry Debtors" RESERVEDNAME="Sundry Debtors"><PARENT>Current Assets</PARENT></GROUP></TALLYMESSAGE>',
    '<TALLYMESSAGE><GROUP NAME="Sundry Creditors" RESERVEDNAME="Sundry Creditors"><PARENT>Current Liabilities</PARENT></GROUP></TALLYMESSAGE>',
    # Two bills that make up the balance: one with days, one with a day. (A debit is written negative.)
    _ledger("Asha Traders", "Sundry Debtors", "-70000.00", _bill("OP1", "20250301", "-45000.00", "30 Days") + _bill("INV/88", "20250331", "-25000.00", "31-Mar-25")),
    # The same reference as Asha's, and an amount held in no bill.
    _ledger("Bela Mills", "Sundry Debtors", "-1500.00", _bill("OP1", "20250215", "-1000.00")),
    # A customer in credit: an advance, which is no unpaid bill.
    _ledger("Chitra Stores", "Sundry Debtors", "400.00", _bill("ADV", "20250310", "400.00", advance="Yes")),
    _ledger("Deep Steel", "Sundry Creditors", "30000.00", _bill("D/7", "20241201", "30000.00", "2 Months")),
    _ledger("Rent", "Indirect Expenses", "0"),
]) + "</DATA></BODY></ENVELOPE>"
ALL = ["customers", "vendors", "party_balances", "unpaid_bills"]


@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [obs, tos])
    monkeypatch.setattr(svc, "_USE_MOCK", False)
    for mod in (svc,):
        monkeypatch.setattr(mod, "_supabase", lambda: db)
    for mod in (db_provider, ods, pd, tos, obs):
        monkeypatch.setattr(mod, "privileged_for", lambda _db: db)
    monkeypatch.setattr(tos.period_lock_service, "assert_not_closed", lambda *a, **k: None)
    monkeypatch.setattr(tm, "_assert_job_scope", lambda _u, job_id: next(j for j in db.rows("tally_migration_jobs") if j["id"] == job_id))
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2025-04-01"})
    seed_standard_coa(db, FIRM, CLIENT)
    db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_name": "Opening Balance Equity", "is_active": True})
    return db


def _job(db, types=ALL, year=YEAR, job="job-1", xml=FILE):
    db.seed("tally_migration_jobs", {"id": job, "firm_id": FIRM, "client_id": CLIENT, "status": "uploaded", "target_financial_year": year, "import_types": types})
    return tm.parse_xml(job, tm.ParseXMLRequest(xml_content=xml), current_user=PARTNER)["data"]


def _run(db, job="job-1"):
    svc.execute_import(FIRM, job, "u1", is_dry_run=False, openings=tm._openings_writer(PARTNER))
    return next(j for j in db.rows("tally_migration_jobs") if j["id"] == job)


def _party(db, table, name):
    return next(r for r in db.rows(table) if r["name"] == name)


def _account(db, key):
    return coa_id(db, FIRM, key)


def _stands(db, key):
    return account_balance(db, _account(db, key))


def _live(db, table):
    return [r for r in db.rows(table) if not r.get("deleted_at")]


def test_the_balances_the_bills_and_the_ledger_all_say_what_tally_says(world):
    _job(world)
    job = _run(world)
    assert (job["status"], job["failed_items"]) == ("completed", 0), job["import_audit_log"]
    assert {c["name"]: c["opening_balance_paise"] for c in world.rows("customers")} == {"Asha Traders": 7_000_000, "Bela Mills": 150_000, "Chitra Stores": -40_000}
    assert _party(world, "vendors", "Deep Steel")["opening_balance_paise"] == 3_000_000
    got = {(i["invoice_no"], i["invoice_date"], i["due_date"], i["total_paise"]) for i in _live(world, "client_sales_invoices")}
    assert got == {("OP1 (Asha Traders)", "2025-03-01", "2025-03-31", 4_500_000), ("INV/88", "2025-03-31", "2025-03-31", 2_500_000),
                   ("OP1 (Bela Mills)", "2025-02-15", None, 100_000)}
    bill, = _live(world, "purchase_bills")
    assert (bill["bill_no"], bill["bill_date"], bill["due_date"], bill["total_paise"], bill["is_opening"]) == ("D/7", "2024-12-01", None, 3_000_000, True)
    # One entry, on the day the year of the job begins, and the control accounts at Tally's own totals.
    entry, = world.rows("journal_entries")
    assert entry["entry_date"] == "2025-04-01" and entry["created_by"] == "u1"
    assert _stands(world, "ar") == 7_000_000 + 150_000 - 40_000
    assert _stands(world, "ap") == -3_000_000
    sheet = trial_balance(world, FIRM, CLIENT)
    assert sheet["total_debit_paise"] == sheet["total_credit_paise"]
    assert all(i["created_by"] == "au1" for i in _live(world, "client_sales_invoices")), "a document names the sign-in id, an entry the internal one"


def test_what_tally_holds_in_no_bill_is_named_and_never_spread(world):
    _job(world)
    job = _run(world)
    rows = {r["party_name"]: r["difference_paise"] for r in ods.listing(world, FIRM, CLIENT, od.RECEIVABLE)["reconciliation"]}
    assert rows == {"Asha Traders": 0, "Bela Mills": 50_000, "Chitra Stores": -40_000}
    assert "The bills of 2 parties do not add up to their opening balance." in svc.run_message(job)


def test_the_ageing_and_the_statement_agree_with_the_ledger(world):
    _job(world)
    _run(world)
    asha = _party(world, "customers", "Asha Traders")["id"]
    ageing = {r["invoice_no"]: r["days_overdue"] for r in customer_statement_service.ar_aging(world, FIRM, CLIENT, as_of="2025-04-30")["invoices"]}
    assert ageing["OP1 (Asha Traders)"] == 30 and ageing["OP1 (Bela Mills)"] == 74
    out = customer_statement_service.generate(world, FIRM, CLIENT, asha, "2025-04-01", "2026-03-31")
    assert out["closing_balance_paise"] == 7_000_000, "its two bills are that balance and are not added to it again"


def test_the_preview_says_what_will_not_come_in_one_by_one(world):
    said = " ".join(_job(world)["notes"])
    assert "Chitra Stores, ADV (₹400.00)" in said and "stays in the party's opening balance" in said
    assert "Deep Steel, D/7 (2 Months)" in said and "no due date" in said


def test_running_the_same_file_again_adds_nothing(world):
    _job(world)
    _run(world)
    before = (len(_live(world, "client_sales_invoices")), len(world.rows("journal_entries")), _stands(world, "ar"))
    _job(world, types=["party_balances", "unpaid_bills"], job="job-2")
    job = _run(world, "job-2")
    assert job["failed_items"] == 0
    assert (len(_live(world, "client_sales_invoices")), len(world.rows("journal_entries")), _stands(world, "ar")) == before
    # And undoing the second takes back nothing of the first.
    tm.rollback_import("job-2", current_user=PARTNER)
    assert len(_live(world, "client_sales_invoices")) == before[0] and _party(world, "customers", "Asha Traders")["opening_balance_paise"] == 7_000_000


def test_a_balance_somebody_typed_is_left_and_said(world):
    world.seed("customers", {"id": "typed", "firm_id": FIRM, "client_id": CLIENT, "name": "asha  traders", "opening_balance_paise": 100, "is_active": True})
    _job(world, types=["party_balances"])
    job = _run(world)
    assert _party(world, "customers", "asha  traders")["opening_balance_paise"] == 100
    failed = [i for i in world.rows("tally_migration_items") if i["status"] == "failed"]
    assert "Asha Traders already has an opening balance of ₹1.00 here and the file says ₹70,000.00" in " ".join(i["error_message"] for i in failed)
    assert job["imported_items"] == 0


def test_a_bill_of_the_year_itself_stops_the_import_before_it_starts(world):
    out = _job(world, year="2024-25")
    assert out["can_proceed"] is False
    problems = svc.get_migration_preview(FIRM, "job-1")["problems"]
    assert len(problems) == 4 and all("the books of this job open on" in p["reasons"][0] for p in problems)


def test_books_already_opened_on_another_day_take_nothing(world):
    world.seed("journal_entries", {"id": "j0", "firm_id": FIRM, "client_id": CLIENT, "source_type": "Opening", "entry_date": "2026-04-01", "deleted_at": None})
    world.seed("journal_lines", {"id": "l0", "journal_entry_id": "j0", "account_id": _account(world, "ar"), "debit_paise": 5, "credit_paise": 0})
    _job(world)
    job = _run(world)
    assert not _live(world, "client_sales_invoices") and all(not c.get("opening_balance_paise") for c in world.rows("customers"))
    assert "One set of books has one opening day" in svc.run_message(job)
    assert len(world.rows("customers")) == 3, "the customers themselves came in"


def test_a_closed_year_takes_nothing_and_says_why(world, monkeypatch):
    def shut(*_a, **_k):
        raise HTTPException(status_code=422, detail="This client's year-end for 2025-26 is finalised.")
    monkeypatch.setattr(tos.period_lock_service, "assert_not_closed", shut)
    _job(world)
    job = _run(world)
    assert "year-end for 2025-26 is finalised" in svc.run_message(job) and not world.rows("journal_entries")


def test_where_the_ledger_refuses_the_total_no_balance_is_left_on_a_party(world, monkeypatch):
    def refuse(*_a, **_k):
        raise RuntimeError("the ledger is away")
    monkeypatch.setattr(tos, "post_opening_balances", refuse)
    _job(world)
    job = _run(world)
    assert all(not p.get("opening_balance_paise") for t in ("customers", "vendors") for p in world.rows(t))
    assert not _live(world, "client_sales_invoices") and job["failed_items"] == 8


def test_undoing_takes_back_the_bills_the_balances_and_the_ledger_with_the_parties(world):
    _job(world)
    _run(world)
    out = tm.rollback_import("job-1", current_user=PARTNER)["data"]
    assert out["rolled_back"] is True and not world.rows("customers") and not world.rows("vendors")
    assert not _live(world, "client_sales_invoices") and not _live(world, "purchase_bills")
    assert _stands(world, "ar") == 0 and _stands(world, "ap") == 0
    # The wrong year taken back does not hold the right one out.
    assert obs.existing_opening_date(world, FIRM, CLIENT) is None


def test_undoing_keeps_a_bill_that_has_been_paid_with_its_balance_and_its_customer(world):
    _job(world)
    _run(world)
    paid = next(i for i in world.rows("client_sales_invoices") if i["invoice_no"] == "INV/88")
    paid["paid_paise"] = 2_500_000
    world.seed("receipts", {"id": "r1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": paid["customer_id"]})
    out = tm.rollback_import("job-1", current_user=PARTNER)["data"]
    assert out["rolled_back"] is False
    assert [c["name"] for c in world.rows("customers")] == ["Asha Traders"] and not world.rows("vendors")
    assert [i["invoice_no"] for i in _live(world, "client_sales_invoices")] == ["INV/88"]
    assert _party(world, "customers", "Asha Traders")["opening_balance_paise"] == 7_000_000 and _stands(world, "ar") == 7_000_000
    assert "Asha Traders, INV/88 (something settled against it)" in out["message"]


def test_a_credit_period_is_days_or_a_day_and_nothing_is_guessed():
    assert export_reader.due_day("2025-03-01", "30 Days") == ("2025-03-31", True)
    assert export_reader.due_day("2025-03-01", "1 Day") == ("2025-03-02", True)
    assert export_reader.due_day("2025-03-01", "5-Apr-25") == ("2025-04-05", True)
    assert export_reader.due_day("2025-03-01", "") == (None, True)
    assert export_reader.due_day("2025-03-01", "2 Months") == (None, False)


def test_a_live_job_with_no_way_to_write_them_is_not_reported_as_done(world):
    _job(world)
    with pytest.raises(ValueError, match="without a way to write them"):
        svc.execute_import(FIRM, "job-1", "u1", is_dry_run=False)
