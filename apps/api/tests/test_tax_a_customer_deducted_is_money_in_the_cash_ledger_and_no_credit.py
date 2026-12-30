"""GST a customer deducted from what it pays this client, or a marketplace collected (POST-B-102, CGST Act sections 51(5) and 52(7)): it settles the invoice, stands in a ledger of its own until
the client uses it, and is no input tax credit."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import services.gst_tds_credit_service as credits_
from tests._gst_tds_books import CLIENT, DEDUCTOR, FIRM, KA, MH, a_client_that_deducts
from tests.e2e_harness import trial_balance

THEIRS, THE_MARKETPLACE = "27AAAAA0000A1DB", "27AAAAA0000A1CD"


@pytest.fixture
def db(monkeypatch):
    held = a_client_that_deducts(monkeypatch)
    held.seed("client_sales_invoices", {"id": "I-1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "C-1", "invoice_no": "INV/7", "invoice_date": "2026-09-05", "status": "issued",
                                        "total_paise": 11_80_000_00, "paid_paise": 0, "txn_currency": "INR", "deleted_at": None})
    return held


def taken(db, **more) -> dict:
    return credits_.record_tax_taken(db, FIRM, CLIENT, more.pop("gstin", MH), **{
        "kind": "tds", "customer_id": "C-1", "invoice_id": "I-1", "taken_by_gstin": THEIRS, "taken_on": "2026-09-20", "liable_paise": 10_00_000_00, "igst_paise": 0, "cgst_paise": 10_000_00,
        "sgst_paise": 10_000_00, "accepted_on": None, "by": "U-1", **more})


def refused(call, *args, status=None, **kw) -> str:
    with pytest.raises(HTTPException) as no:
        call(*args, **kw)
    assert status is None or no.value.status_code == status, (no.value.status_code, no.value.detail)
    return str(no.value.detail)


def held_from_customers(db) -> int:
    account = next(a["id"] for a in db.rows("chart_of_accounts") if a["system_account_key"] == "gst_deducted_by_customers")
    return sum(int(ln.get("debit_paise") or 0) - int(ln.get("credit_paise") or 0) for ln in db.rows("journal_lines") if ln["account_id"] == account)


def test_it_settles_the_invoice_and_stands_in_a_ledger_of_its_own(db):
    made = taken(db)
    assert (made["voucher_no"], made["tax_paise"]) == ("GTC/26-27/0001", 20_000_00) and held_from_customers(db) == 20_000_00
    [theirs] = [ln for ln in db.rows("journal_lines") if ln.get("customer_id")]
    assert (theirs["credit_paise"], theirs["settles_invoice_id"]) == (20_000_00, "I-1")
    t = trial_balance(db, FIRM, CLIENT)
    assert t["total_debit_paise"] == t["total_credit_paise"]
    assert next(e for e in db.rows("journal_entries"))["source_type"] == "gst_tds"


def test_no_input_tax_credit_comes_of_it(db):
    """Section 51(5) credits the electronic CASH ledger, so nothing is posted to an input tax ledger."""
    taken(db)
    input_tax = {a["id"] for a in db.rows("chart_of_accounts") if str(a.get("system_account_key") or "").startswith("gst_input")}
    assert input_tax and not [ln for ln in db.rows("journal_lines") if ln["account_id"] in input_tax]


def test_what_is_past_what_the_invoice_owes_is_on_the_customer_s_account(db):
    db.rows("client_sales_invoices")
    next(r for r in db._tables["client_sales_invoices"] if r["id"] == "I-1").update(paid_paise=11_65_000_00)
    taken(db)
    assert [(ln["credit_paise"], ln.get("settles_invoice_id")) for ln in db.rows("journal_lines") if ln.get("customer_id")] == [(15_000_00, "I-1"), (5_000_00, None)]


def test_it_waits_until_it_is_accepted_on_the_portal(db):
    made = taken(db)
    assert (credits_.tax_taken_from(db, FIRM, CLIENT)["accepted_paise"], credits_.tax_taken_from(db, FIRM, CLIENT)["waiting_paise"]) == (0, 20_000_00)
    credits_.record_it_accepted(db, FIRM, CLIENT, made["id"], "2026-10-02")
    said = credits_.tax_taken_from(db, FIRM, CLIENT)
    assert (said["accepted_paise"], said["waiting_paise"]) == (20_000_00, 0)
    [row] = said["rows"]
    assert (row["customer"], row["invoice_no"], row["accepted_on"], row["taken_by_gstin"]) == ("Public Works", "INV/7", "2026-10-02", THEIRS)
    assert "Accepted on" in refused(credits_.record_it_accepted, db, FIRM, CLIENT, made["id"], "2026-09-19")
    credits_.record_it_accepted(db, FIRM, CLIENT, made["id"], None)
    assert credits_.tax_taken_from(db, FIRM, CLIENT)["waiting_paise"] == 20_000_00


@pytest.mark.parametrize("more, words", [
    ({"taken_on": "2026-10-09"}, "has not come yet"),
    ({"taken_on": "2018-09-30"}, "nobody deducted GST before"),
    ({"accepted_on": "2026-09-01"}, "Accepted on"),
    ({"cgst_paise": 0, "sgst_paise": 0}, "Enter the tax"),
    ({"sgst_paise": 9_999_00}, "the same amount"),
    ({"liable_paise": 19_999_00}, "more than the amount it was taken from"),
    ({"taken_by_gstin": "27AAAAA0000A1DC"}, "Their GSTIN"),
    ({"kind": "tcs", "taken_by_gstin": THEIRS}, "Their GSTIN"),
    ({"kind": "tcs", "taken_by_gstin": THE_MARKETPLACE, "taken_on": "2026-09-04"}, "INV/7 is dated"),
    ({"gstin": DEDUCTOR}, "makes no sales"),
])
def test_what_cannot_be_on_a_certificate_is_refused_and_nothing_is_kept(db, more, words):
    assert words in refused(taken, db, status=422, **more)
    assert not db.rows("gst_tds_credits") and not db.rows("journal_entries")


def test_tax_a_marketplace_collected_is_the_same_kind_of_money(db):
    made = taken(db, kind="tcs", taken_by_gstin=THE_MARKETPLACE, invoice_id=None, gstin=KA, cgst_paise=0, sgst_paise=0, igst_paise=5_000_00)
    assert made["tax_paise"] == 5_000_00 and credits_.tax_taken_from(db, FIRM, CLIENT)["rows"][0]["kind"] == "tcs"
    assert "collected by Public Works" in db.rows("journal_entries")[0]["narration"]


def test_an_invoice_or_customer_that_is_not_theirs_is_not_found(db):
    db.seed("customers", {"id": "C-2", "firm_id": FIRM, "client_id": CLIENT, "name": "Somebody"})
    assert refused(taken, db, customer_id="C-2", status=404) == "Invoice not found"
    assert refused(taken, db, customer_id="C-9", status=404) == "Customer not found"


def test_one_recorded_by_mistake_is_taken_back_with_its_entry(db):
    made = taken(db)
    said = refused(credits_.refuse_if_a_customer_deducted, db, FIRM, CLIENT, "I-1", status=409)
    assert "GTC/26-27/0001" in said and "Take that entry back first" in said
    credits_.take_back_tax_taken(db, FIRM, CLIENT, made["id"], "U-1")
    assert held_from_customers(db) == 0 and credits_.tax_taken_from(db, FIRM, CLIENT)["rows"] == []
    credits_.refuse_if_a_customer_deducted(db, FIRM, CLIENT, "I-1")
    assert refused(credits_.take_back_tax_taken, db, FIRM, CLIENT, made["id"], "U-1", status=404)
    assert taken(db)["voucher_no"] == "GTC/26-27/0002"


def test_a_refused_entry_leaves_no_record(db, monkeypatch):
    def no(*_a, **_k):
        raise HTTPException(status_code=409, detail="no")
    monkeypatch.setattr(credits_.phase2_journal_service, "journal_for_gst_tds", no)
    assert refused(taken, db) == "no" and not db.rows("gst_tds_credits")


def test_a_reversal_that_is_refused_leaves_it_on_the_record(db, monkeypatch):
    made = taken(db)

    def no(*_a, **_k):
        raise HTTPException(status_code=409, detail="the year is closed")
    monkeypatch.setattr(credits_.phase2_journal_service, "reverse_entry", no)
    assert refused(credits_.take_back_tax_taken, db, FIRM, CLIENT, made["id"], "U-1") == "the year is closed"
    assert len(credits_.tax_taken_from(db, FIRM, CLIENT)["rows"]) == 1
