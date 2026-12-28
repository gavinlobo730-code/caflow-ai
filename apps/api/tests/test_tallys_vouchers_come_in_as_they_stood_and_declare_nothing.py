"""Tally's vouchers of a year already kept there are posted as they stood, and declare nothing here (POST-C-154; 28-12-2026).

The importer read a voucher only in accounting view, so most sales and purchases were missed, took an attendance voucher for an entry, and then posted
none of them. The files here are laid out as Tally's own are (the owner's exports of 27-12-2026, whose names are not in this repository)."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import domain.tally.migration_service as svc
import routers.tally_migration as tm
import services.carried_over_voucher_service as cov
import services.party_dependencies as pd
import services.tally_ledgers_service as tls
import services.tally_openings_service as tos
import services.tally_vouchers_service as tvs
import services.trial_balance_import_service as tbi
from core import db_provider
from domain.tally import export_reader, vouchers
from services import opening_balance_service as obs
from services.coa_seed_service import STANDARD_COA, standard_key
from services.customer_statement_service import customer_statement_service
from services.vendor_statement_service import vendor_statement_service
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT = "11111111-1111-1111-1111-111111111111", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
PARTNER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@example.test"}
YEAR = ("2025-04-01", "2026-03-31")


def _entry(name, amount, more="", tag="ALLLEDGERENTRIES.LIST"):
    return f"<{tag}><LEDGERNAME>{name}</LEDGERNAME><AMOUNT>{amount}</AMOUNT>{more}</{tag}>"


def _bill(name, kind, amount):
    return f"<BILLALLOCATIONS.LIST><NAME>{name}</NAME><BILLTYPE>{kind}</BILLTYPE><AMOUNT>{amount}</AMOUNT></BILLALLOCATIONS.LIST>"


def _voucher(kind, number, day, *lines, key=None, more=""):
    return (f'<TALLYMESSAGE><VOUCHER VCHTYPE="{kind}"><DATE>{day}</DATE><GUID>{key or f"co-{kind}-{number}"}</GUID><VOUCHERTYPENAME>{kind}</VOUCHERTYPENAME>'
            f"<VOUCHERNUMBER>{number}</VOUCHERNUMBER>{more}{''.join(lines)}</VOUCHER></TALLYMESSAGE>")


def _file(*parts):
    return "<ENVELOPE><BODY><DATA>" + "".join(parts) + "</DATA></BODY></ENVELOPE>"


#: A sale of items: the customer and the tax are ledger lines, and the sales ledger is only inside the item.
SALE = _voucher("Sales", "7", "20250510", _entry("Asha Traders", "-11800.00", _bill("7", "New Ref", "-11800.00"), "LEDGERENTRIES.LIST"),
                _entry("CGST", "900.00", tag="LEDGERENTRIES.LIST"), _entry("SGST", "900.00", tag="LEDGERENTRIES.LIST"),
                "<ALLINVENTORYENTRIES.LIST><STOCKITEMNAME>Bolt</STOCKITEMNAME><AMOUNT>10000.00</AMOUNT>"
                + _entry("Machine sales", "10000.00", tag="ACCOUNTINGALLOCATIONS.LIST") + "</ALLINVENTORYENTRIES.LIST>")
RECEIPT = _voucher("Receipt", "3", "20250601", _entry("State Bank 1234", "-5000.00"), _entry("Asha Traders", "5000.00", _bill("7", "Agst Ref", "5000.00")))
PURCHASE = _voucher("Purchase", "1", "20250415", _entry("Bharat Steel", "2000.00"), _entry("Machine purchases", "-2000.00"), more="<REFERENCE>BS/247</REFERENCE>")
PAYROLL = _voucher("Payroll", "1", "20250831", more="<PARTYLEDGERNAME>Salary Payable</PARTYLEDGERNAME><CATEGORYENTRY.LIST><EMPLOYEEENTRIES.LIST>"
                   "<EMPLOYEENAME>A</EMPLOYEENAME><AMOUNT>-7000.00</AMOUNT><PAYHEADALLOCATIONS.LIST><PAYHEADNAME>Basic pay</PAYHEADNAME><AMOUNT>-8000.00</AMOUNT>"
                   "</PAYHEADALLOCATIONS.LIST><PAYHEADALLOCATIONS.LIST><PAYHEADNAME>PF kept back</PAYHEADNAME><AMOUNT>1000.00</AMOUNT></PAYHEADALLOCATIONS.LIST>"
                   "</EMPLOYEEENTRIES.LIST><EMPLOYEEENTRIES.LIST><EMPLOYEENAME>B</EMPLOYEENAME><AMOUNT>-500.00</AMOUNT><PAYHEADALLOCATIONS.LIST>"
                   "<PAYHEADNAME>Basic pay</PAYHEADNAME><AMOUNT>-500.00</AMOUNT></PAYHEADALLOCATIONS.LIST></EMPLOYEEENTRIES.LIST></CATEGORYENTRY.LIST>")
LEDGERS = {"State Bank 1234": "Asset", "CGST": "Liability", "SGST": "Liability", "Machine sales": "Revenue", "Machine purchases": "Expense",
           "Basic pay": "Expense", "PF kept back": "Liability", "Salary Payable": "Liability"}


def _read(*parts, **more):
    return export_reader.read(_file(*parts), **{"year": YEAR, **more}).vouchers


# ── what a voucher is ──

def test_a_voucher_is_read_in_each_of_tallys_three_layouts():
    read = {v["base_type"]: {ln["ledger_name"]: (-1 if ln["is_debit"] else 1) * ln["amount_paise"] for ln in v["lines"]} for v in _read(SALE, RECEIPT, PAYROLL).taken}
    assert read == {
        "Sales": {"Asha Traders": -1180000, "CGST": 90000, "SGST": 90000, "Machine sales": 1000000},
        "Receipt": {"State Bank 1234": -500000, "Asha Traders": 500000},
        # Two employees' basic together, and what the pay heads leave over on the ledger the voucher names.
        "Payroll": {"Basic pay": -850000, "PF kept back": 100000, "Salary Payable": 750000},
    }


def test_tallys_own_type_decides_whether_a_voucher_is_in_the_books():
    """An order and a delivery note have ledgers and amounts that agree. A memorandum and an optional voucher are entries Tally keeps off the books."""
    two_sides = (_entry("Asha Traders", "-100.00"), _entry("Machine sales", "100.00"))
    read = _read(SALE, _voucher("Sales Order", "1", "20250501", *two_sides), _voucher("Delivery Note", "1", "20250501", *two_sides),
                 _voucher("Memorandum", "1", "20250501", *two_sides), _voucher("Reversing Journal", "1", "20250501", *two_sides), _voucher("Attendance", "1", "20250501"),
                 _voucher("Sales", "8", "20250501", *two_sides, more="<ISOPTIONAL>Yes</ISOPTIONAL>"),
                 _voucher("Sales", "9", "20250501", more="<ISCANCELLED>Yes</ISCANCELLED>"), _voucher("Sales", "10", "20250501"))
    assert [v["name"] for v in read.taken] == ["Sales 7 of 10 May 2025"]
    assert read.left_out == {"Sales Order": 1, "Delivery Note": 1, "Memorandum": 1, "Reversing Journal": 1, "Attendance": 1, "optional": 1, "cancelled": 1,
                             "of no amount": 1}


def test_a_type_the_firm_made_is_what_its_file_says_it_is_under_and_is_named_where_nothing_says():
    types = '<TALLYMESSAGE><VOUCHERTYPE NAME="Tax Invoice" RESERVEDNAME=""><PARENT>Sales</PARENT></VOUCHERTYPE></TALLYMESSAGE>'
    order = '<TALLYMESSAGE><VOUCHERTYPE NAME="Booking" RESERVEDNAME=""><PARENT>Sales Order</PARENT></VOUCHERTYPE></TALLYMESSAGE>'
    made = [_voucher(kind, "1", "20250501", _entry("Asha Traders", "-100.00"), _entry("Machine sales", "100.00")) for kind in ("Tax Invoice", "Booking")]
    alone = _read(*made)
    assert alone.taken == [] and alone.unknown_types == {"Tax Invoice": 1, "Booking": 1}
    told = _read(types, order, *made)
    assert [(v["voucher_type"], v["base_type"]) for v in told.taken] == [("Tax Invoice", "Sales")] and told.left_out == {"Sales Order": 1}
    # The masters file came first, in a job of its own.
    held = export_reader.read(_file(types, order)).voucher_types
    assert held == {"tax invoice": "Sales", "booking": "Sales Order"} and len(_read(*made, voucher_types=held).taken) == 1


def test_a_type_that_is_under_itself_or_in_a_ring_is_unknown_and_does_not_hang():
    assert vouchers.base_type("A", {"a": "B", "b": "A"}) is None and vouchers.base_type("A", {"a": "A"}) is None
    assert vouchers.base_type("sales", {"sales": "Sales"}) == "Sales"


def test_a_voucher_of_another_year_of_a_day_to_come_or_whose_sides_differ_is_counted_or_named_and_not_taken():
    from datetime import date
    apart = _voucher("Journal", "5", "20250501", _entry("CGST", "-100.00"), _entry("SGST", "99.99"))
    read = _read(SALE, _voucher("Sales", "1", "20240501", _entry("CGST", "-1.00"), _entry("SGST", "1.00")), apart, on=date(2025, 5, 9))
    assert read.taken == [] and read.left_out == {"of another year": 1, "dated after today": 1}
    assert read.unbalanced == ["Journal 5 of 01 May 2025 (₹0.01 more in debits)"]


# ── the import ──

@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [obs, tos, tbi, tls])
    monkeypatch.setattr(svc, "_USE_MOCK", False)
    monkeypatch.setattr(svc, "_supabase", lambda: db)
    for mod in (db_provider, pd, tos, obs, tls, tvs, cov):
        monkeypatch.setattr(mod, "privileged_for", lambda _db: db)
    monkeypatch.setattr(tos.period_lock_service, "assert_not_closed", lambda *a, **k: None)
    monkeypatch.setattr(tm, "_assert_job_scope", lambda _u, job_id: next(j for j in db.rows("tally_migration_jobs") if j["id"] == job_id))
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2025-04-01"})
    for code, name, kind, sub in STANDARD_COA:
        db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": None, "account_code": code, "account_name": name, "account_type": kind, "account_subtype": sub,
                                      "is_active": True, "system_account_key": standard_key(code, name)})
    for at, (name, kind) in enumerate(LEDGERS.items()):
        db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_code": f"T{at}", "account_name": name, "account_type": kind, "is_active": True})
    db.seed("customers", {"id": "asha", "firm_id": FIRM, "client_id": CLIENT, "name": "Asha Traders", "opening_balance_paise": 0, "is_active": True})
    db.seed("vendors", {"id": "bharat", "firm_id": FIRM, "client_id": CLIENT, "name": "Bharat Steel", "opening_balance_paise": 0, "is_active": True})
    return db


def _job(db, *parts, types=("journals",)):
    job = db.seed("tally_migration_jobs", {"firm_id": FIRM, "client_id": CLIENT, "import_types": list(types), "target_financial_year": "2025-26"})
    answer = tm.parse_xml(job["id"], tm.ParseXMLRequest(xml_content=_file(*parts)), current_user=PARTNER)["data"]
    return job, answer


def _run(db, *parts):
    job, answer = _job(db, *parts)
    report = svc.execute_import(FIRM, job["id"], "u1", is_dry_run=False, openings=tm._openings_writer(PARTNER))
    return job, answer, report


def _ledger(db):
    """{account: debit less credit} over what stands in the ledger."""
    live = {e["id"] for e in db.rows("journal_entries") if not e.get("deleted_at")}
    names = {a["id"]: a["account_name"] for a in db.rows("chart_of_accounts")}
    out: dict[str, int] = {}
    for line in db.rows("journal_lines"):
        if line["journal_entry_id"] in live:
            out[names[line["account_id"]]] = out.get(names[line["account_id"]], 0) + line["debit_paise"] - line["credit_paise"]
    return {k: v for k, v in out.items() if v}


def test_each_voucher_is_one_entry_in_tallys_own_ledgers_with_the_parties_in_their_control_accounts(world):
    _job_row, answer, report = _run(world, SALE, RECEIPT, PURCHASE, PAYROLL)
    assert answer["parsed_counts"]["journals"] == 4 and answer["can_proceed"]
    assert answer["notes"] == ["4 vouchers come in as entries in the books and go on no return prepared here, for months whose returns were made from the "
                               "old books."]
    assert (report["imported"], report["failed"]) == (4, 0)
    assert _ledger(world) == {"Trade Receivables": 680000, "CGST": -90000, "SGST": -90000, "Machine sales": -1000000, "State Bank 1234": 500000,
                              "Trade Payables": -200000, "Machine purchases": 200000, "Basic pay": 850000, "PF kept back": -100000, "Salary Payable": -750000}
    entries = {e["reference_no"]: e for e in world.rows("journal_entries")}
    assert {k: (e["entry_type"], e["entry_date"], e["source_type"]) for k, e in entries.items()} == {
        "Sales 7": ("Sales", "2025-05-10", "carried_over_voucher"), "Receipt 3": ("Receipt", "2025-06-01", "carried_over_voucher"),
        "Purchase 1": ("Purchase", "2025-04-15", "carried_over_voucher"), "Payroll 1": ("Journal", "2025-08-31", "carried_over_voucher")}
    assert entries["Purchase 1"]["narration"] == "Purchase 1 (ref BS/247)"
    # No invoice, bill, receipt or payment of ours stands for any of them. What is unpaid is a carried-over bill, which declares nothing (POST-A-946).
    assert not any(world.rows(t) for t in ("purchase_bills", "receipts", "purchase_payments"))
    assert [(i["invoice_no"], i["is_opening"], i["total_paise"], i["total_gst_paise"]) for i in world.rows("client_sales_invoices")] == [("7", True, 680000, 0)]
    assert "declare nothing here" in report["message"] and "closing stock in no voucher" in report["message"]


def test_a_partys_statement_carries_the_old_vouchers_as_movements_of_its_own(world):
    _run(world, SALE, RECEIPT, PURCHASE)
    said = customer_statement_service.generate(world, FIRM, CLIENT, "asha", "2025-06-01", "2026-03-31")
    assert (said["opening_balance_paise"], said["closing_balance_paise"]) == (1180000, 680000)
    assert [(t["particulars"], t["debit_paise"], t["credit_paise"]) for t in said["transactions"]] == [("Receipt 3", 0, 500000)]
    assert said["totals"] == {"invoiced_paise": 0, "received_paise": 500000, "credited_paise": 0, "debited_paise": 0, "transaction_count": 1}
    owed = vendor_statement_service.generate(world, FIRM, CLIENT, "bharat", "2025-04-01", "2026-03-31")
    assert (owed["closing_balance_paise"], owed["totals"]["billed_paise"]) == (200000, 200000)
    assert owed["transactions"][0]["particulars"] == "Purchase 1 (ref BS/247)"


def test_the_same_file_again_adds_nothing_and_a_voucher_changed_there_since_is_named(world):
    _run(world, SALE, RECEIPT)
    before = _ledger(world)
    second, _answer, report = _run(world, SALE, RECEIPT)
    assert (report["imported"], report["failed"]) == (2, 0) and _ledger(world) == before
    # The second run made nothing, so undoing it takes nothing away.
    assert all(i["created_record_id"] is None for i in world.rows("tally_migration_items") if i["job_id"] == second["id"])
    changed = SALE.replace("Machine sales", "CGST")                     # the same total to other ledgers
    _j, _a, report = _run(world, changed)
    assert report["failed"] == 1 and "the file has changed since" in report["message"] and _ledger(world) == before
    # Another copy of the company gives the same voucher another id.
    _j, _a, report = _run(world, RECEIPT.replace("co-Receipt-3", "other-3"))
    assert report["failed"] == 1 and "An entry numbered Receipt 3 is in these books on that day already" in report["message"] and _ledger(world) == before


def test_two_vouchers_tally_gave_one_number_on_one_day_both_come_in(world):
    twice = [_voucher("Journal", "", "20250501", _entry("CGST", "-100.00"), _entry("SGST", "100.00"), key=f"co-0000000{n}") for n in (1, 2)]
    _j, _a, report = _run(world, *twice)
    assert report["imported"] == 2 and {e["reference_no"] for e in world.rows("journal_entries")} == {"Journal", "Journal (00000002)"}


def test_a_ledger_nobody_brought_in_is_said_before_the_run_and_stops_the_vouchers_that_use_it_alone(world):
    unknown = _voucher("Payment", "4", "20250701", _entry("Shed hire", "-100.00"), _entry("State Bank 1234", "100.00"))
    _job_row, answer, report = _run(world, SALE, unknown)
    assert "1 ledger these vouchers use is not in this client's books" in answer["notes"][-1] and "Shed hire" in answer["notes"][-1]
    assert (report["imported"], report["failed"]) == (1, 1) and "Payment 4 of 01 Jul 2025: Shed hire is not in this client's books" in report["message"]
    failed = next(i for i in world.rows("tally_migration_items") if i["status"] == "failed")
    assert "All Masters" in failed["error_message"]


@pytest.mark.parametrize("name, said", [("Trade Receivables", "adds up what each customer owes here"), ("Twice", "the name of more than one"),
                                        ("Closed one", "switched off in this client's chart")])
def test_a_name_that_cannot_be_posted_to_is_refused_with_the_reason(world, name, said):
    for table in ("customers", "vendors"):
        world.seed(table, {"firm_id": FIRM, "client_id": CLIENT, "name": "Twice", "is_active": True})
    world.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": CLIENT, "account_code": "X", "account_name": "Closed one", "account_type": "Asset", "is_active": False})
    _j, _a, report = _run(world, _voucher("Journal", "1", "20250501", _entry(name, "-100.00"), _entry("CGST", "100.00")))
    assert report["failed"] == 1 and said in report["message"] and _ledger(world) == {}


def test_a_voucher_of_before_the_books_opened_is_already_in_the_opening_balances(world):
    entry = world.seed("journal_entries", {"firm_id": FIRM, "client_id": CLIENT, "source_type": "TrialBalance", "entry_date": "2025-05-15", "is_posted": True})
    world.seed("journal_lines", {"journal_entry_id": entry["id"], "account_id": "a", "debit_paise": 5, "credit_paise": 0})
    _j, _a, report = _run(world, SALE, RECEIPT)
    assert (report["imported"], report["failed"]) == (1, 1) and "books here open on 15 May 2025" in report["message"]


def test_undoing_the_import_takes_every_voucher_off_the_ledger_and_the_statements(world):
    job, _a, _r = _run(world, SALE, RECEIPT)
    undone = tm.rollback_import(job["id"], current_user=PARTNER)["data"]
    assert undone["rolled_back"] and _ledger(world) == {} and world.rows("carried_over_voucher_parties") == []
    assert customer_statement_service.generate(world, FIRM, CLIENT, "asha", "2025-04-01", "2026-03-31")["closing_balance_paise"] == 0


def test_a_customer_an_old_voucher_moved_is_not_deleted_for_good(world, monkeypatch):
    import routers.customers as customers
    monkeypatch.setattr(customers, "privileged_for", lambda _db: world)
    _run(world, SALE)
    held = customers._customer_dependencies(world, "asha", 0)
    assert held["has_any"] and held["counts"]["old_books"] == 1 and held["latest_record_date"] == "2025-05-10"
    assert pd.imported_parties_with_records(world, FIRM, "customers", ["asha"]) == {"asha": ["invoices", "vouchers of the client's old books"]}


# ── what is prepared here leaves them out, and says so ──

GSTIN = "27AAPFU0939F1ZV"


def test_the_returns_of_those_months_carry_none_of_it_and_say_how_many_they_leave_out(world):
    from services import gst_return_service as gst
    _run(world, SALE, PURCHASE)
    gstr1 = gst.gstr1_from_books(world, FIRM, CLIENT, "052025", GSTIN)
    assert not gstr1["payload"].get("b2b") and [g["reason"] for g in gstr1["payload_gaps"] if g["kind"] == "old_books_vouchers"] == [
        "1 voucher of this period was brought in from the client's old books. It is in the ledger and not in this return, because what it declared went into the "
        "return made from those books."]
    gstr3b = gst.gstr3b_from_books(world, FIRM, CLIENT, "042025", GSTIN)
    said = [r["reason"] for r in gstr3b["undeclarable_rows"] if r["row"] == "Every row"]
    assert len(said) == 1 and said[0].startswith("1 voucher of this period was brought in")
    # The tax ledgers moved by a sale that is on no return: the check of the return against the ledger leaves it out, or it would never agree.
    assert gst._gl_gst_movements(world, FIRM, CLIENT, "2025-05-01", "2025-05-31") == {"output_paise": 0, "itc_paise": 0, "by_head": {}}
    # A month with none says nothing.
    assert not [g for g in gst.gstr1_from_books(world, FIRM, CLIENT, "072025", GSTIN)["payload_gaps"] if g["kind"] == "old_books_vouchers"]


def test_a_working_that_reads_bills_and_the_cash_view_say_what_they_cannot_tell_of_the_old_vouchers(world):
    from services import form_3cd_service, msme_43bh_service, report_basis_service
    assert cov.span(world, FIRM, CLIENT) is None and "old books" not in " ".join(msme_43bh_service.for_financial_year(world, FIRM, CLIENT, "2025-26")["gaps"])
    _run(world, SALE, RECEIPT, PURCHASE)
    assert "1 purchase voucher of FY 2025-26 came from the client's old books" in msme_43bh_service.for_financial_year(world, FIRM, CLIENT, "2025-26")["gaps"][-1]
    assert form_3cd_service._clause_44(world, FIRM, CLIENT, "2025-26")[1].startswith("1 purchase voucher(s) of the year came from the client's old books")
    assert form_3cd_service._clause_44(world, FIRM, CLIENT, "2024-25")[1].startswith("The year's purchase bills")
    note, = report_basis_service.cash_notes("Partnership", False, cov.span(world, FIRM, CLIENT))
    assert note.startswith("The vouchers of 15 Apr 2025 to 01 Jun 2025 came from the client's old books") and "counts on the day it was made" in note


def test_an_entry_of_the_old_books_is_put_right_by_its_import_and_not_edited_or_reversed_alone(world, monkeypatch):
    """A bare reversal would put the ledger back and leave the party's statement where it was."""
    import routers.accounting as accounting
    from services import manual_journal_service
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: world)
    monkeypatch.setattr(accounting, "can_access_client", lambda *_a: True)
    monkeypatch.setattr(accounting.period_validation_service, "validate_posting_date", lambda *_a, **_k: None)
    _run(world, SALE)
    entry = world.rows("journal_entries")[0]
    with pytest.raises(HTTPException) as refused:
        accounting.reverse_journal_entry(entry["id"], accounting.JournalReversalIn(reversal_date="2025-06-30", reason="r"), current_user=PARTNER)
    assert (refused.value.status_code, refused.value.detail) == (422, manual_journal_service.OLD_BOOKS_ENTRY)
    assert manual_journal_service._not_manual_message(entry) == manual_journal_service.OLD_BOOKS_ENTRY and len(world.rows("journal_entries")) == 1
