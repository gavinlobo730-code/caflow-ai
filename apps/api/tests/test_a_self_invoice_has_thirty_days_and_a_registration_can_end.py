"""CGST Rule 47A gives a client thirty days from receipt to issue its own invoice for a reverse-charge purchase from an unregistered supplier, and a supplier's
registration can end (POST-B-109).

Before this nothing said how long was left or which bills had none, a self-invoice was dated on the BILL's day whenever it was issued, and a GSTIN was read as a
registration for ever.
"""
from __future__ import annotations

import inspect
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from domain.gst import rcm_documents as rd
from domain.gst import self_invoice_clock as rule
from services import rcm_document_service, self_invoice_clock_service
from tests.test_reverse_charge_tax_that_fell_due_in_another_period_is_said import CLIENT, FIRM, GSTIN, _bill, db  # noqa: F401

TODAY = date(2026, 7, 20)


# ── the clock ─────────────────────────────────────────────────────────────────

def test_the_day_of_receipt_is_not_counted_and_the_thirtieth_is_the_last():
    """General Clauses Act s.9: "from" excludes the first day."""
    assert rule.last_day(date(2026, 6, 1)) == date(2026, 7, 1)
    assert [rule.clock(date(2026, 6, 1), rule.RECEIPT_NOTE, on).state for on in (date(2026, 6, 30), date(2026, 7, 1), date(2026, 7, 2))] == [
        rule.IN_TIME, rule.LAST_DAY, rule.LATE]
    assert rule.clock(date(2026, 6, 1), rule.BILL_DATE, date(2026, 7, 4)).days == 3


def test_a_supply_received_before_the_rule_has_no_last_day():
    assert rule.last_day(date(2024, 10, 31)) is None and rule.last_day(date(2024, 11, 1)) == date(2024, 12, 1)
    old = rule.clock(date(2024, 10, 31), rule.BILL_DATE, TODAY)
    assert old.state == rule.NO_LIMIT and "1 November 2024" in rule.said(old, issued=False)


@pytest.mark.parametrize("on, issued, words", [
    (date(2026, 6, 21), False, "10 days left"), (date(2026, 7, 1), False, "today is the last day"), (date(2026, 7, 2), False, "1 day ago"),
    (date(2026, 6, 21), True, "Issued within the thirty days"), (date(2026, 7, 3), True, "Issued 2 days after the last day, 01 Jul 2026")])
def test_each_state_is_said_in_words(on, issued, words):
    assert words in rule.said(rule.clock(date(2026, 6, 1), rule.RECEIPT_NOTE, on), issued=issued)


def test_the_bills_date_standing_in_is_said():
    assert rule.as_dict(rule.clock(TODAY, rule.BILL_DATE, TODAY), issued=False)["stands_in"] == rule.STANDS_IN
    assert rule.as_dict(rule.clock(TODAY, rule.RECEIPT_NOTE, TODAY), issued=False)["stands_in"] is None


# ── a registration that ended ─────────────────────────────────────────────────

ENDED = {"name": "Ravi", "gstin": "27AAPFU0939F1ZV", "gst_registration_ended_on": "2026-06-15"}


def test_a_gstin_is_a_registration_up_to_the_day_before_it_ended():
    assert rd.registration_of(ENDED, date(2026, 6, 14)) == (rd.REGISTERED, None)
    assert rd.registration_of(ENDED, date(2026, 6, 15)) == (rd.UNREGISTERED, None)
    assert rd.registration_of({**ENDED, "gst_registration_ended_on": None}, date(2027, 1, 1))[0] == rd.REGISTERED


def test_with_no_day_to_ask_about_it_is_not_decided():
    state, why = rd.registration_of(ENDED, None)
    assert state == rd.UNRECORDED and "15 Jun 2026" in why


def test_the_self_invoice_asks_about_the_day_of_receipt_and_not_the_bills():
    bill = {"is_reverse_charge": True, "bill_date": "2026-06-20"}
    assert rd.self_invoice_due(bill, ENDED).due
    assert not rd.self_invoice_due(bill, ENDED, date(2026, 6, 10)).due, "received while the supplier was registered"


@pytest.mark.parametrize("model", ["VendorIn", "VendorUpdateIn"])
def test_the_day_it_ended_is_a_day_that_has_happened(model):
    import models.parties as parties
    base = {"name": "Ravi", "client_id": CLIENT} if model == "VendorIn" else {}
    assert getattr(parties, model)(**base, gst_registration_ended_on="2026-06-15").gst_registration_ended_on == "2026-06-15"
    with pytest.raises(ValidationError, match="cannot be after today"):
        getattr(parties, model)(**base, gst_registration_ended_on="2099-01-01")


@pytest.mark.parametrize("day", ["gst_registration_ended_on", "pan_inoperative_from"])
def test_a_day_recorded_by_mistake_can_be_taken_back(day):
    """Unticking "PAN found inoperative" sent null, the route dropped it and said "saved", and the tax went on being deducted as for no PAN."""
    from models.clearable import patch_dict
    from models.parties import VendorUpdateIn
    assert patch_dict(VendorUpdateIn(**{day: None})) == {day: None}
    assert day not in patch_dict(VendorUpdateIn(email="a@b.in"))


# ── the list, from the books ──────────────────────────────────────────────────

@pytest.fixture
def books(db, monkeypatch):  # noqa: F811
    db.rows("vendors")[0].update(gst_registration_status="unregistered")
    monkeypatch.setattr(self_invoice_clock_service, "ist_today", lambda: TODAY)
    monkeypatch.setattr(rcm_document_service, "ist_today", lambda: TODAY)
    return db


def _list(conn):
    return self_invoice_clock_service.for_client(conn, FIRM, CLIENT)


def _states(conn):
    return {r["bill_no"]: r["state"] for r in _list(conn)["to_issue"]}


def test_every_live_reverse_charge_bill_without_one_is_listed_the_least_time_first(books):
    _bill(books, "LATE", "2026-06-01")
    _bill(books, "TODAY", "2026-06-20")
    _bill(books, "SOON", "2026-07-10")
    _bill(books, "OLD", "2024-10-01")
    _bill(books, "DRAFT", "2026-07-01", status="draft")
    _bill(books, "CARRIED", "2026-07-01", opening=True)
    _bill(books, "ORDINARY", "2026-07-01", rcm=False)
    _bill(books, "DONE", "2026-07-01")
    books.seed("rcm_documents", {"id": "D1", "firm_id": FIRM, "client_id": CLIENT, "kind": "self_invoice", "purchase_bill_id": "DONE", "deleted_at": None})
    got = _list(books)
    assert [r["bill_no"] for r in got["to_issue"]] == ["OLD", "LATE", "TODAY", "SOON"]
    assert _states(books) == {"OLD": "no_limit", "LATE": "late", "TODAY": "last_day", "SOON": "in_time"}
    assert got["counts"] == {"no_limit": 1, "late": 1, "last_day": 1, "in_time": 1}
    assert got["to_issue"][1]["tax_paise"] == 5_000 and got["to_issue"][1]["supplier"] == "Ravi Transport"


def test_a_deleted_self_invoice_leaves_the_bill_without_one(books):
    _bill(books, "B", "2026-07-01")
    books.seed("rcm_documents", {"id": "D1", "firm_id": FIRM, "client_id": CLIENT, "kind": "self_invoice", "purchase_bill_id": "B", "deleted_at": "2026-07-02"})
    assert _states(books) == {"B": "in_time"}


def test_a_receipt_note_says_the_day_it_came_in(books):
    _bill(books, "B", "2026-07-10", order="PO1")
    books.seed("goods_receipt_notes", {"id": "G", "firm_id": FIRM, "client_id": CLIENT, "order_id": "PO1", "received_on": "2026-06-05", "status": "recorded"})
    row = _list(books)["to_issue"][0]
    assert (row["received_on"], row["basis"], row["state"], row["stands_in"]) == ("2026-06-05", "receipt_note", "late", None)


def test_a_supplier_nobody_classified_is_asked_about_once_and_not_guessed(books):
    books.rows("vendors")[0].update(gst_registration_status=None)
    _bill(books, "A", "2026-07-01")
    _bill(books, "B", "2026-07-02")
    got = _list(books)
    assert got["to_issue"] == [] and [(u["bills"], u["tax_paise"]) for u in got["not_decided"]] == [(2, 10_000)]
    assert "has not been recorded" in got["not_decided"][0]["why"]


def test_a_registered_supplier_owes_none_until_the_registration_ends(books):
    books.rows("vendors")[0].update(gst_registration_status=None, gstin=GSTIN)
    _bill(books, "BEFORE", "2026-07-01")
    _bill(books, "AFTER", "2026-07-05")
    assert _states(books) == {}
    books.rows("vendors")[0].update(gst_registration_ended_on="2026-07-03")
    assert _states(books) == {"AFTER": "in_time"}


# ── the document itself ───────────────────────────────────────────────────────

def test_it_is_dated_the_day_it_is_issued_and_not_the_bills(books):
    """Rule 46(c): "the date of its issue". It took the bill's date, so one issued months later read as issued in time."""
    _bill(books, "B", "2026-06-01")
    seen = rcm_document_service.preview_self_invoice(books, firm_id=FIRM, client_id=CLIENT, bill_id="B")
    assert seen["particulars"]["document_date"] == TODAY.isoformat()
    assert (seen["clock"]["state"], seen["clock"]["days"]) == ("late", 19)
    earlier = rcm_document_service.preview_self_invoice(books, firm_id=FIRM, client_id=CLIENT, bill_id="B", document_date="2026-06-20")
    assert earlier["particulars"]["document_date"] == "2026-06-20"


def test_one_already_issued_is_judged_on_its_own_date(books):
    _bill(books, "B", "2026-06-01")
    books.seed("rcm_documents", {"id": "D1", "firm_id": FIRM, "client_id": CLIENT, "kind": "self_invoice", "purchase_bill_id": "B", "deleted_at": None,
                                 "document_no": "S1", "document_date": "2026-06-20", "created_at": "2026-06-20"})
    clock = rcm_document_service.preview_self_invoice(books, firm_id=FIRM, client_id=CLIENT, bill_id="B")["clock"]
    assert clock["state"] == "in_time" and clock["says"].startswith("Issued within")


def test_a_day_that_has_not_come_is_refused():
    from routers.rcm_documents import IssueRcmDocumentIn
    with pytest.raises(ValidationError, match="cannot be dated after today"):
        IssueRcmDocumentIn(client_id=CLIENT, kind="self_invoice", purchase_bill_id="B", document_date="2099-01-01")


# ── the monthly return and the tax audit ──────────────────────────────────────

def _papers(conn, period="072026"):
    from services.gst_return_service import gstr3b_from_books
    return gstr3b_from_books(conn, FIRM, CLIENT, period, GSTIN)["papers_behind_the_credit"]


def test_the_return_names_its_own_bills_and_no_others(books):
    _bill(books, "JUNE", "2026-06-10")
    _bill(books, "JULY", "2026-07-10")
    got = _papers(books)
    assert [r["bill_no"] for r in got["to_issue"]] == ["JULY"] and got["supplier_not_registered"] == []


def test_a_bill_that_charges_gst_after_the_registration_ended_is_named(books):
    books.rows("vendors")[0].update(gst_registration_status=None, gstin=GSTIN, gst_registration_ended_on="2026-07-10")
    _bill(books, "BEFORE", "2026-07-09", rcm=False)
    _bill(books, "AFTER", "2026-07-10", rcm=False)
    rows = _papers(books)["supplier_not_registered"]
    assert [r["bill_no"] for r in rows] == ["AFTER"] and "32(1)" in rows[0]["why"] and "16(2)(a)" in rows[0]["why"]


def test_the_yearly_split_follows_the_day_and_a_note_follows_its_bill(books):
    from services import gst_return_service as grs
    books.rows("vendors")[0].update(gst_registration_status=None, gstin=GSTIN, gst_registration_ended_on="2026-07-01")
    _bill(books, "MAY", "2026-05-10")
    _bill(books, "JULY", "2026-07-10")
    note = {"id": "N", "vendor_id": "VEND", "is_reverse_charge": True, "debit_note_date": "2026-07-15", "purchase_bill_id": "MAY"}
    assert grs._reverse_charge_registrations(books, FIRM, CLIENT, [*books.rows("purchase_bills"), note, {**note, "id": "M", "purchase_bill_id": None}]) == {
        "MAY": "registered", "JULY": "unregistered", "N": "registered", "M": "unregistered"}


def test_the_tax_audits_split_reads_a_gstin_as_the_registration_it_is(books):
    """Clause 44 counted a supplier with a GSTIN and no recorded status as "unrecorded"."""
    from services.form_3cd_service import _clause_44
    books.rows("vendors")[0].update(gst_registration_status=None, gstin=GSTIN, gst_registration_ended_on="2026-07-01")
    _bill(books, "MAY", "2026-05-10", rcm=False)
    _bill(books, "JULY", "2026-07-10", rcm=False)
    value, _note = _clause_44(books, FIRM, CLIENT, "2026-27")
    assert (value["registered_paise"], value["unregistered_paise"], value["unrecorded_paise"]) == (1_00_000, 1_00_000, 0)


def test_the_rules_figures_are_the_notifications():
    assert (rule.DAYS, rule.IN_FORCE_FROM) == (30, date(2024, 11, 1))
    text = (__import__("pathlib").Path(__file__).resolve().parents[3] / "docs/compliance/sources/gst-notifications/20-2024-central-tax.txt").read_text()
    joined = " ".join(text.split())
    assert "he shall issue the said invoice within a period of thirty days from the date of receipt of the said supply" in joined
    assert "after rule 47, the following rule shall be inserted with effect from the 1st day of November, 2024" in joined
    assert timedelta(days=rule.DAYS) == rule.last_day(rule.IN_FORCE_FROM) - rule.IN_FORCE_FROM
    assert "ist_today" in inspect.getsource(self_invoice_clock_service.for_client)
