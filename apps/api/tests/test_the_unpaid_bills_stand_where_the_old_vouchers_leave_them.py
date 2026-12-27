"""A client's unpaid bills come over as they stood on the opening day, and the vouchers of its old books that came in after them paid some and raised others.
What each party owed was right; which bills it was made of was still the opening day's, so the ageing and the receipt screen listed bills since paid and
missed bills since raised (POST-A-946). On Tally's own sample company the rule here gives Tally's closing list of unpaid bills exactly (18 of 18,
28-12-2026); the files below are laid out the same way with made-up names."""
from __future__ import annotations

import pytest

import routers.customers as customers_router
import routers.opening_documents as opening_router
import routers.tally_migration as tm
import services.old_books_bills_service as obb
import services.opening_document_service as ods
from domain.accounting import opening_documents as od
from domain.tally import export_reader, open_bills
from domain.tally.open_bills import Moved, OpenBill
from tests.test_tallys_vouchers_come_in_as_they_stood_and_declare_nothing import (  # noqa: F401 - `world` is the fixture
    CLIENT, FIRM, PARTNER, _bill, _entry, _file, _run, _voucher, world)


# ── the rule ─────────────────────────────────────────────────────────────────

def _worked(opening, *moves):
    out = open_bills.work([OpenBill("p", ref, paise) for ref, paise in opening], [Moved("p", *m) for m in moves])
    return {b.reference: b.paise for b in out.bills.values()}, out


def test_a_bill_is_what_it_opened_at_and_every_movement_of_its_reference():
    bills, out = _worked([("OP1", 500), ("OP2", 300)], ("7", "New Ref", 1000, "2025-05-10"), ("7", "Agst Ref", -400, "2025-06-01"),
                         ("OP1", "Agst Ref", -500, "2025-06-02"), ("op2", "Agst Ref", -100, "2025-06-03"))
    assert bills == {"OP1": 0, "OP2": 200, "7": 600} and not out.other_way and not out.not_opened


def test_a_bill_raised_there_falls_due_from_the_day_tally_ages_it_from():
    _bills, out = _worked([], ("7", "New Ref", 1000, "2025-05-10", "30 Days"), ("8", "New Ref", 1000, "2025-05-10", "whenever"),
                          ("9", "New Ref", -50, "2025-05-01"), ("9", "Agst Ref", 80, "2025-05-20"),
                          ("10", "Agst Ref", 5, "2025-06-01"), ("10", "New Ref", 5, "2025-04-01"))      # two vouchers of one day, in either order
    assert {b.reference: (b.billed_on, b.due_on) for b in out.bills.values()} == {
        "7": ("2025-05-10", "2025-06-09"), "8": ("2025-05-10", None), "9": ("2025-05-20", None),
        "10": ("2025-04-01", None)}, "money that came first does not date the bill"


def test_what_is_not_known_to_be_a_bill_never_becomes_one():
    """An advance from before the books here begin was not brought in, so a sale set against it moves a reference nothing opened."""
    bills, out = _worked([("OP1", 500)], ("old advance", "Agst Ref", 700, "2025-05-10"), ("ahead", "Advance", -900, "2025-05-11"),
                         ("OP1", "Agst Ref", -650, "2025-06-01"), ("", "On Account", -40, "2025-06-01"), ("mine", "On Account", -40, "2025-06-01"),
                         ("used", "Advance", -10, "2025-05-01"), ("used", "Agst Ref", 10, "2025-05-02"))
    assert bills == {"OP1": 0}
    assert out.not_opened == [("p", "old advance")] and out.other_way == [("p", "OP1", 150), ("p", "ahead", 900)]


def test_a_bill_is_aged_from_the_vouchers_effective_day_where_somebody_gave_it_one():
    lines = (_entry("Asha Traders", "-100.00", _bill("7", "New Ref", "-100.00")), _entry("Machine sales", "100.00"))
    read = export_reader.read(_file(_voucher("Sales", "1", "20250601", *lines, more="<EFFECTIVEDATE>20250401</EFFECTIVEDATE>"),
                                    _voucher("Sales", "2", "20250601", *lines)), year=("2025-04-01", "2026-03-31")).vouchers.taken
    assert [v["lines"][0]["bills"][0]["billed_on"] for v in read] == ["2025-04-01", "2025-06-01"]


# ── the import, the screens and the undo ─────────────────────────────────────

@pytest.fixture
def books(world, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: world)
    monkeypatch.setattr(obb, "privileged_for", lambda _db: world)
    monkeypatch.setattr(ods, "privileged_for", lambda _db: world)
    monkeypatch.setattr(customers_router, "_USE_MOCK", False)
    monkeypatch.setattr(opening_router, "assert_client_access", lambda *_a: None)
    monkeypatch.setattr(customers_router, "assert_client_access", lambda *_a: None)
    next(c for c in world.rows("customers") if c["id"] == "asha")["opening_balance_paise"] = 80_000
    next(v for v in world.rows("vendors") if v["id"] == "bharat")["opening_balance_paise"] = 50_000
    world.seed("customers", {"id": "bela", "firm_id": FIRM, "client_id": CLIENT, "name": "Bela Mills", "opening_balance_paise": 0, "is_active": True})
    for kind, party, number, paise in ((od.RECEIVABLE, "asha", "OP1", 50_000), (od.RECEIVABLE, "asha", "OP2", 30_000), (od.PAYABLE, "bharat", "B1", 50_000)):
        ods.create(world, FIRM, CLIENT, kind=kind, party_id=party, document_no=number, document_date="2025-03-10", due_date=None, outstanding_paise=paise)
    return world


def _sold(number, day, party, reference, rupees, **more):
    return _voucher("Sales", number, day, _entry(party, f"-{rupees}", _bill(reference, "New Ref", f"-{rupees}")), _entry("Machine sales", rupees), **more)


def _received(number, day, party, reference, rupees, kind="Agst Ref"):
    return _voucher("Receipt", number, day, _entry("State Bank 1234", f"-{rupees}"), _entry(party, rupees, _bill(reference, kind, rupees)))


APRIL = (_received("1", "20250420", "Asha Traders", "OP1", "500.00"), _received("2", "20250421", "Asha Traders", "OP2", "100.00"),
         _sold("1", "20250425", "Asha Traders", "1", "900.00"), _sold("2", "20250426", "Bela Mills", "1", "70.00"),
         _voucher("Payment", "1", "20250427", _entry("Bharat Steel", "-500.00", _bill("B1", "Agst Ref", "-500.00")), _entry("State Bank 1234", "500.00")),
         _voucher("Purchase", "1", "20250428", _entry("Bharat Steel", "60.00", _bill("BS/9", "New Ref", "60.00")), _entry("Machine purchases", "-60.00")))
MAY = (_received("3", "20250505", "Asha Traders", "1", "900.00"),)


def _open(db):
    """{number: what is unpaid on it} over the carried-over documents that stand."""
    return {r.get("invoice_no") or r.get("bill_no"): r["total_paise"] for t in ("client_sales_invoices", "purchase_bills") for r in db.rows(t)
            if not r.get("deleted_at")}


def _agrees(db):
    return all(ods.listing(db, FIRM, CLIENT, kind)["unreconciled_parties"] == 0 for kind in od.KINDS)


def test_the_bills_stand_where_the_old_vouchers_leave_them_and_add_up_to_what_each_party_owes(books):
    _job, _answer, report = _run(books, *APRIL)
    assert _open(books) == {"OP2": 20_000, "1 (Asha Traders)": 90_000, "1 (Bela Mills)": 7_000, "BS/9": 6_000}
    assert "The unpaid bills now stand where the old vouchers leave them on 28 Apr 2025: 2 paid there, 1 changed, 3 raised there and still unpaid." in report["message"]
    raised = next(r for r in books.rows("client_sales_invoices") if r["invoice_no"] == "1 (Bela Mills)")
    assert (raised["invoice_date"], raised["is_opening"], raised["total_gst_paise"]) == ("2025-04-26", True, 0) and "The reference in Tally is 1" in raised["notes"]
    assert _agrees(books)
    owed = ods.listing(books, FIRM, CLIENT, od.RECEIVABLE)
    assert (owed["opening_balance_paise"], owed["moved_paise"], owed["documents_carried_paise"], owed["not_broken_up_paise"]) == (80_000, 37_000, 117_000, 0)
    assert owed["old_books_until"] == "2025-04-28"
    entries = len(books.rows("journal_entries"))
    assert obb.bring_up_to_date(books, FIRM, CLIENT, auth_user_id=None) == [] and len(books.rows("journal_entries")) == entries, "again changes and posts nothing"


def test_another_month_is_worked_from_the_opening_day_and_undoing_either_puts_the_bills_back(books):
    _run(books, *APRIL)
    may, _answer, _report = _run(books, *MAY)
    assert _open(books) == {"OP2": 20_000, "1 (Bela Mills)": 7_000, "BS/9": 6_000} and _agrees(books)
    tm.rollback_import(may["id"], current_user=PARTNER)
    # Its own number again: the other customer's "1" is written with their name by now.
    assert _open(books) == {"OP2": 20_000, "1": 90_000, "1 (Bela Mills)": 7_000, "BS/9": 6_000} and _agrees(books)
    tm.rollback_import(_job_of(books, "Sales 1 of 25 Apr 2025"), current_user=PARTNER)
    assert _open(books) == {"OP1": 50_000, "OP2": 30_000, "B1": 50_000} and _agrees(books)
    assert all(r.get("opening_day_paise") is None for t in ("client_sales_invoices", "purchase_bills") for r in books.rows(t))


def _job_of(db, name):
    return next(i["job_id"] for i in db.rows("tally_migration_items") if i["tally_data"].get("name") == name)


def test_a_bill_something_was_received_against_here_is_left_and_named(books):
    row = next(r for r in books.rows("client_sales_invoices") if r["invoice_no"] == "OP1")
    row["paid_paise"] = 10_000
    _job, _answer, report = _run(books, *APRIL)
    assert _open(books)["OP1"] == 50_000
    assert "Something has been received here against Asha Traders, OP1, so it was left as the screen showed." in report["message"]
    assert not _agrees(books), "and the Opening Balances tab shows the party does not add up"


def test_a_bill_recorded_after_the_vouchers_is_of_the_opening_day_and_they_are_applied_to_it(books):
    world_bills = [r for r in books.rows("client_sales_invoices") if r["invoice_no"] == "OP1"]
    ods.remove(books, FIRM, CLIENT, kind=od.RECEIVABLE, document_id=world_bills[0]["id"])
    _job, _answer, report = _run(books, *APRIL)
    assert "nothing here opened them" in report["message"] and "Asha Traders, OP1" in report["message"]
    said = opening_router.add_document(opening_router.OpeningDocumentIn(client_id=CLIENT, kind=od.RECEIVABLE, party_id="asha", document_no="OP1",
                                                                        document_date="2025-03-10", outstanding_paise=60_000), current_user=PARTNER)["data"]
    assert _open(books)["OP1"] == 10_000 and "1 changed" in said["old_books_said"][0]


def test_removing_a_bill_the_old_books_paid_forgets_it(books):
    _run(books, *APRIL)
    paid = next(r for r in books.rows("client_sales_invoices") if r["invoice_no"] == "OP1")
    assert paid["deleted_at"] and paid["opening_day_paise"] == 50_000
    ods.remove(books, FIRM, CLIENT, kind=od.RECEIVABLE, document_id=paid["id"])
    assert paid["opening_day_paise"] is None
    with pytest.raises(Exception, match="not found"):
        ods.remove(books, FIRM, CLIENT, kind=od.RECEIVABLE, document_id=paid["id"])


def test_what_a_customer_owes_counts_the_old_vouchers_once(books):
    _run(books, *APRIL)
    said = customers_router.get_outstanding_summary(client_id=CLIENT, current_user=PARTNER)["data"]
    assert {c["customer_id"]: c["outstanding_paise"] for c in said["customers"]} == {"asha": 110_000, "bela": 7_000}


def test_an_invoice_made_here_takes_the_number_an_unpaid_one_of_the_old_books_had(books):
    books.rows("client_sales_invoices")[0]["customers"] = {"name": "Asha Traders"}
    assert ods.give_way(books, FIRM, CLIENT, "OP1") == "OP1 (Asha Traders)" and ods.give_way(books, FIRM, CLIENT, "OP1") is None
    assert "The number in the old books is OP1" in books.rows("client_sales_invoices")[0]["notes"]
    # It is still Tally's OP1 to the vouchers that pay it.
    _run(books, *APRIL)
    assert "OP1 (Asha Traders)" not in _open(books)


def test_a_bill_paid_here_is_still_part_of_the_opening_balance():
    """It was compared by what is left on it, so a client whose opening invoice was paid read as having no document behind the balance."""
    party = [{"id": "p", "name": "P", "opening_balance_paise": 500}]
    paid = [{"customer_id": "p", "total_paise": 500, "outstanding_paise": 0, "is_opening": True}]
    assert od.reconcile(party, paid, kind=od.RECEIVABLE)[0].agrees
    said = od.reconcile(party, paid, kind=od.RECEIVABLE, moved={"p": 200})[0].sentence
    assert said == "P: ₹2.00 of the ₹7.00 balance the old books' vouchers leave has no document behind it and will not age."
