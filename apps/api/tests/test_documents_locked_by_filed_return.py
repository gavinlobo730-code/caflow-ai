"""
A filed return closes the period for invoices and bills too, not just journals.

WHAT WAS MISSING
    Sales invoices and purchase bills already refuse a lot: cancelled documents
    cannot be touched at all, an issued document is frozen to soft fields only
    (CGST §34 — corrections go through a credit or debit note), and the
    financial-year lock is checked at every write.

    None of that knows about filed returns. period_validation_service takes
    (firm_id, date) and a filed return is a fact about a CLIENT, so an invoice
    could be created, or its date moved, inside a period whose GSTR-1 had
    already gone to the portal. The return said one thing and the books said
    another, with nothing recording why.

WHY THE CHECK LIVES IN SQL
    period_lock_reason (migration 267) is the same function the journal edit
    path enforces with, inside the transaction that rewrites posted rows.
    Answering it a second time in Python would give us two definitions of
    "closed" that agree until the day one is changed.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.sales_invoices as si
import routers.purchase_bills as pb
import routers.credit_notes as cn
import routers.sales_debit_notes as sdn
import routers.purchase_credit_notes as pcn
import routers.debit_notes as pdn
from models.invoices import InvoiceLineIn, PurchaseBillIn, PurchaseBillLineIn
from services import period_lock_service
from tests.e2e_harness import FakeDB, wire_e2e

FIRM = "firm-1"
CLIENT = "client-1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "u1",
        "email": "ca@f.test", "role": "Partner"}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.test")
    wire_e2e(monkeypatch, d, [si, pb, cn, sdn, pcn, pdn, period_lock_service])
    d.seed("firms", {"id": FIRM, "name": "F1", "locked_financial_years": []})
    return d


def _file_gstr1_for_june(db, filed_on="2026-07-11"):
    db.seed("filings", {
        "firm_id": FIRM, "client_id": CLIENT, "filing_type": "GSTR-1",
        "period_start": "2026-06-01", "period_end": "2026-06-30",
        "filed_date": filed_on, "status": "filed", "deleted_at": None,
    })


# ── the lock itself ──────────────────────────────────────────────────────────

def test_an_open_period_reports_no_reason(db):
    assert period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-06-15") is None


def test_a_filed_return_names_itself_and_the_date_it_was_filed(db):
    _file_gstr1_for_june(db)

    reason = period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-06-15")

    assert reason is not None
    assert "GSTR-1" in reason, "the CA needs to know WHICH return closed the period"
    assert "11 Jul 2026" in reason, "and when it went"
    assert "amendment" in reason.lower(), "and what to do instead"


def test_the_lock_stops_at_the_period_boundary(db):
    _file_gstr1_for_june(db)

    assert period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-05-31") is None
    assert period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-06-01") is not None
    assert period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-06-30") is not None
    assert period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-07-01") is None


def test_an_unfiled_filing_row_does_not_close_anything(db):
    """A filing row with no filed_date is a task in the calendar, not a document
    at the portal. Blocking on it would freeze books nobody has submitted
    anything for."""
    db.seed("filings", {
        "firm_id": FIRM, "client_id": CLIENT, "filing_type": "GSTR-1",
        "period_start": "2026-06-01", "period_end": "2026-06-30",
        "filed_date": None, "status": "draft", "deleted_at": None,
    })

    assert period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-06-15") is None


def test_another_clients_filing_does_not_close_this_ones_books(db):
    _file_gstr1_for_june(db)

    assert period_lock_service.lock_reason(db, FIRM, "client-2", "2026-06-15") is None


def test_a_locked_year_still_reports_as_before(db):
    """267 moved this function; it did not change what it decides."""
    db.rows("firms")[0]["locked_financial_years"] = ["2026-27"]

    reason = period_lock_service.lock_reason(db, FIRM, CLIENT, "2026-06-15")

    assert reason is not None and "2026-27 is locked" in reason


# ── failing closed ───────────────────────────────────────────────────────────

class _Broken:
    def rpc(self, *_a, **_k):
        raise RuntimeError("connection reset by peer")


def test_a_check_that_cannot_run_treats_the_period_as_closed():
    """A document wrongly allowed into a filed period is not recoverable from
    the UI — the return has already gone. Same posture as
    manual_journal_service._lock_reason and period_validation_service."""
    reason = period_lock_service.lock_reason(_Broken(), FIRM, CLIENT, "2026-06-15")

    assert reason == period_lock_service.UNVERIFIABLE
    assert "again" in reason.lower(), "say that retrying is the fix"


def test_the_unverifiable_message_is_not_dressed_up_as_a_real_lock():
    """The CA can act on 'the year is locked'. All they can do about a failed
    check is retry, so the two must not read the same."""
    assert "locked" not in period_lock_service.UNVERIFIABLE.lower()
    assert "filed" not in period_lock_service.UNVERIFIABLE.lower()


def test_nothing_to_check_is_not_a_lock(db):
    """Bulk paths and drafts legitimately arrive without a client or a date."""
    assert period_lock_service.lock_reason(db, FIRM, None, "2026-06-15") is None
    assert period_lock_service.lock_reason(db, FIRM, CLIENT, None) is None
    assert period_lock_service.lock_reason(db, "", CLIENT, "2026-06-15") is None


# ── wired into the documents ─────────────────────────────────────────────────

def test_editing_a_sales_invoice_inside_a_filed_period_is_refused(db):
    _file_gstr1_for_june(db)
    db.seed("client_sales_invoices", {
        "id": "INV1", "firm_id": FIRM, "client_id": CLIENT,
        "status": "draft", "invoice_date": "2026-06-15", "invoice_no": "INV-1",
    })

    with pytest.raises(HTTPException) as e:
        si.update_invoice("INV1", si.SalesInvoiceUpdateIn(notes="edited"),
                          current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-1" in e.value.detail


def test_moving_a_sales_invoice_into_a_filed_period_is_refused(db):
    """Moving a document INTO a closed period changes that period's numbers as
    surely as editing one already there — checking only its current date would
    miss it entirely."""
    _file_gstr1_for_june(db)
    db.seed("client_sales_invoices", {
        "id": "INV1", "firm_id": FIRM, "client_id": CLIENT,
        "status": "draft", "invoice_date": "2026-07-15", "invoice_no": "INV-1",
    })

    with pytest.raises(HTTPException) as e:
        si.update_invoice("INV1", si.SalesInvoiceUpdateIn(invoice_date="2026-06-15"),
                          current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-1" in e.value.detail


def test_an_invoice_in_an_open_period_is_still_editable(db):
    """The guard has to let the ordinary case through, or it is just an outage."""
    _file_gstr1_for_june(db)
    db.seed("client_sales_invoices", {
        "id": "INV2", "firm_id": FIRM, "client_id": CLIENT,
        "status": "draft", "invoice_date": "2026-07-15", "invoice_no": "INV-2",
    })

    resp = si.update_invoice("INV2", si.SalesInvoiceUpdateIn(notes="fine"),
                             current_user=USER)

    assert resp["success"] is True


def test_editing_a_purchase_bill_inside_a_filed_period_is_refused(db):
    """The purchase side matters for a different reason: a bill inside a filed
    period carries ITC already claimed in that GSTR-3B."""
    db.seed("filings", {
        "firm_id": FIRM, "client_id": CLIENT, "filing_type": "GSTR-3B",
        "period_start": "2026-06-01", "period_end": "2026-06-30",
        "filed_date": "2026-07-20", "status": "filed", "deleted_at": None,
    })
    db.seed("purchase_bills", {
        "id": "BILL1", "firm_id": FIRM, "client_id": CLIENT,
        "status": "draft", "bill_date": "2026-06-15", "bill_no": "B-1",
    })

    with pytest.raises(HTTPException) as e:
        pb.update_purchase_bill("BILL1", pb.PurchaseBillUpdateIn(notes="edited"),
                       current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-3B" in e.value.detail


# ── every document that lands in the return, not only the invoice ────────────
#
# SALES-15. Until migration 267's lock reached them, only sales invoices and
# purchase bills consulted it: credit notes, sales debit notes and the ISSUE
# transitions checked the financial-year lock alone. That was theoretical while
# nothing wrote public.filings, and stopped being theoretical the moment
# lib/data/gst.ts started PATCHing the status through the API — the lock fires
# for invoices and bills and, until now, silently did not for the rest.

def _line():
    return InvoiceLineIn(description="x", quantity=1, rate_paise=1_000_00,
                         gst_rate_percent=18.0, service_catalogue_id="SVC-1")


def _seed_party_and_catalogue(db):
    db.seed("customers", {"id": "CUST1", "firm_id": FIRM, "client_id": CLIENT,
                          "name": "Acme", "state_code": "27", "is_active": True})
    db.seed("service_catalogue", {"id": "SVC-1", "firm_id": FIRM, "client_id": CLIENT,
                                  "name": "Materials", "kind": "good"})


def test_a_credit_note_dated_inside_a_filed_period_is_refused(db):
    """§34(2) lets a credit note be declared only up to 30 November following
    the FY or the date GSTR-9 was furnished — and once GSTR-1 for the note's own
    period is filed, THAT return can no longer take it. The reduction goes in a
    later period's amendment tables."""
    _seed_party_and_catalogue(db)
    _file_gstr1_for_june(db)

    with pytest.raises(HTTPException) as e:
        cn.create_credit_note(cn.CreditNoteIn(
            client_id=CLIENT, customer_id="CUST1", credit_note_date="2026-06-15",
            reason="rate correction", lines=[_line()]), current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-1" in e.value.detail
    assert "amendment" in e.value.detail.lower(), "refusing must say what to do instead"


def test_a_credit_note_in_an_open_period_is_still_allowed(db):
    """The control. A guard that refuses everything is an outage, not a rule."""
    _seed_party_and_catalogue(db)
    _file_gstr1_for_june(db)

    resp = cn.create_credit_note(cn.CreditNoteIn(
        client_id=CLIENT, customer_id="CUST1", credit_note_date="2026-07-15",
        reason="rate correction", lines=[_line()]), current_user=USER)

    assert resp["success"] is True, resp.get("error")


def test_moving_a_credit_note_into_a_filed_period_is_refused(db):
    _file_gstr1_for_june(db)
    db.seed("credit_notes", {
        "id": "CN1", "firm_id": FIRM, "client_id": CLIENT, "status": "draft",
        "credit_note_date": "2026-07-15", "credit_note_no": "CN-1", "deleted_at": None,
    })

    with pytest.raises(HTTPException) as e:
        cn.update_credit_note("CN1", cn.CreditNoteUpdateIn(credit_note_date="2026-06-15"),
                              current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-1" in e.value.detail


def test_issuing_a_credit_note_into_a_filed_period_is_refused(db):
    """THE DEFERRED-POSTING GAP. A draft raised in June and issued in September
    posts with its JUNE date, so checking only at create is checking at the
    moment nothing was posted."""
    db.seed("credit_notes", {
        "id": "CN2", "firm_id": FIRM, "client_id": CLIENT, "status": "draft",
        "credit_note_date": "2026-06-15", "credit_note_no": "CN-2",
        "total_paise": 1_18_000, "deleted_at": None,
    })
    _file_gstr1_for_june(db, filed_on="2026-09-11")

    with pytest.raises(HTTPException) as e:
        cn.issue_credit_note("CN2", current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-1" in e.value.detail


def test_a_sales_debit_note_dated_inside_a_filed_period_is_refused(db):
    """§34(3) makes a debit note a declaration in the return for the month it is
    issued in, and CGST §37 stops a filed return taking one."""
    _seed_party_and_catalogue(db)
    _file_gstr1_for_june(db)

    with pytest.raises(HTTPException) as e:
        sdn.create_sales_debit_note(sdn.SalesDebitNoteIn(
            client_id=CLIENT, customer_id="CUST1", debit_note_date="2026-06-15",
            reason="undercharged", lines=[_line()]), current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-1" in e.value.detail


def test_issuing_a_sales_debit_note_into_a_filed_period_is_refused(db):
    db.seed("sales_debit_notes", {
        "id": "SDN1", "firm_id": FIRM, "client_id": CLIENT, "status": "draft",
        "debit_note_date": "2026-06-15", "debit_note_no": "SDN-1",
        "total_paise": 1_18_000, "deleted_at": None,
    })
    _file_gstr1_for_june(db, filed_on="2026-09-11")

    with pytest.raises(HTTPException) as e:
        sdn.issue_sales_debit_note("SDN1", current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-1" in e.value.detail


def test_issuing_a_sales_invoice_into_a_filed_period_is_refused(db):
    """The same gap on the invoice itself: create checked the lock, issue did
    not, so a June draft could still be posted into a filed June."""
    db.seed("client_sales_invoices", {
        "id": "INV9", "firm_id": FIRM, "client_id": CLIENT, "status": "draft",
        "invoice_date": "2026-06-15", "invoice_no": "INV-9",
        "taxable_amount_paise": 1_00_000, "cgst_paise": 9_000, "sgst_paise": 9_000,
        "igst_paise": 0, "total_paise": 1_18_000,
    })
    _file_gstr1_for_june(db, filed_on="2026-09-11")

    with pytest.raises(HTTPException) as e:
        si.issue_invoice("INV9", current_user=USER)

    assert e.value.status_code == 422
    # Since POST-A-125 the sales invoice's refusal is {message, code, action}; the words are the lock's own.
    assert "GSTR-1" in e.value.detail["message"] and e.value.detail["code"] == "PERIOD_LOCKED"


def _receipt_db(monkeypatch, advance_tax: bool):
    """A FakeDB with one client, wired for the receipt path."""
    from services import receipt_service, gst_advance_service
    d = FakeDB()
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.test")
    wire_e2e(monkeypatch, d,
             [receipt_service, gst_advance_service, period_lock_service])
    d.seed("firms", {"id": FIRM, "name": "F1", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "name": "C1",
                       "gst_advance_tax_applicable": advance_tax})
    return d, receipt_service


def test_a_receipt_is_locked_by_a_filed_return_where_it_feeds_one(monkeypatch):
    """SALES-15. The receipt paths asked only the CA's own financial-year lock,
    on the argument that "a receipt moves Bank and Debtors and touches no output
    tax". GST-15 falsified that for one class of client.

    For a client marked `gst_advance_tax_applicable`, CGST s.13(2) puts the time
    of supply for SERVICES at the earlier of invoice or payment, so the advance
    is declared in GSTR-1 Table 11A and discharged in GSTR-3B Table 3.1(a). A
    receipt dated 20 June, entered on 15 July after June's GSTR-1 went on the
    11th, changes what that filed return should have said.
    """
    db, receipt_service = _receipt_db(monkeypatch, advance_tax=True)
    _file_gstr1_for_june(db, filed_on="2026-07-11")

    with pytest.raises(HTTPException) as e:
        receipt_service._assert_open_where_a_receipt_feeds_a_return(
            db, FIRM, CLIENT, "2026-06-20")

    assert e.value.status_code == 422
    assert "GSTR-1" in e.value.detail


def test_every_other_client_keeps_the_receipt_open(monkeypatch):
    """And this is the half that must NOT change. Notification 66/2017-Central
    Tax removed the charge on advances for GOODS, so the flag is off by default
    and for most clients a receipt still reaches no return. Refusing there would
    block an ordinary thing — recording a payment received on 20 June on 15 July.
    """
    db, receipt_service = _receipt_db(monkeypatch, advance_tax=False)
    _file_gstr1_for_june(db, filed_on="2026-07-11")

    receipt_service._assert_open_where_a_receipt_feeds_a_return(
        db, FIRM, CLIENT, "2026-06-20")          # no raise


def test_an_open_period_is_open_for_an_advance_tax_client_too(monkeypatch):
    """The flag decides WHETHER the question is asked, never the answer."""
    db, receipt_service = _receipt_db(monkeypatch, advance_tax=True)

    receipt_service._assert_open_where_a_receipt_feeds_a_return(
        db, FIRM, CLIENT, "2026-06-20")          # nothing filed — no raise


def test_mock_mode_has_no_filings_to_read(monkeypatch):
    """`db is None` is the in-memory path; there is no `filings` table there and
    a receipt must still be creatable."""
    from services import receipt_service
    receipt_service._assert_open_where_a_receipt_feeds_a_return(
        None, FIRM, CLIENT, "2026-06-20")        # no raise


def test_both_receipt_paths_ask_before_they_write():
    """The rule has ONE implementation and BOTH doors reach it.

    A guard on one door is one code path from being none, and the foreign
    receipt is the door reached second. The AST is read rather than the text so
    a call inside a comment or a docstring cannot satisfy it.
    """
    import ast
    import inspect

    from services import receipt_service

    tree = ast.parse(inspect.getsource(receipt_service))
    fns = {n.name: n for n in ast.walk(tree)
           if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    for door in ("create_receipt_core", "create_foreign_receipt"):
        called = {c.func.id for c in ast.walk(fns[door])
                  if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
        assert "_assert_open_where_a_receipt_feeds_a_return" in called, (
            f"{door} writes a dated receipt without asking whether the period "
            "is closed for a client whose advances reach a return")

    # And the helper itself must actually ask, rather than being a name that
    # satisfies the ratchet in test_every_dated_posting_path_asserts_the_client_
    # lock.py without doing anything.
    helper = fns["_assert_open_where_a_receipt_feeds_a_return"]
    attrs = {c.func.attr for c in ast.walk(helper)
             if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)}
    assert "assert_open" in attrs
    assert "advance_tax_applicable" in (attrs | {
        c.func.id for c in ast.walk(helper)
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}), (
        "the helper must gate on the client's own flag, not on the receipt's shape")


def test_the_premise_behind_leaving_other_receipts_open(monkeypatch):
    """If a filing type appears that depends on collections or on the balance
    sheet — an ITR, a tax audit report, GSTR-9 — the decision has to be retaken
    for EVERY client, not just the advance-tax ones.

    GSTR-5 joined on 31-12-2026 (POST-A-966) and changes nothing: the form is made of supplies, notes and imports,
    and has no table for an advance, so a receipt moves no figure of it."""
    from services import gst_filing_record_service as gfr

    types = {v for k, v in vars(gfr).items()
             if k.startswith("FILING_TYPE_") and isinstance(v, str)}
    assert types == {"GSTR-1", "GSTR-3B", "GSTR-5"}, (
        f"public.filings now records {sorted(types)} — re-read the argument in "
        "receipt_service._assert_open_where_a_receipt_feeds_a_return before "
        "leaving ordinary receipts unguarded")


# ── the purchase side, which had almost none of this (PUR-08) ────────────────
#
# The finding named the purchase BILL's create and receive. Reading the four
# note routers side by side found the same omission across the whole purchase
# half — the sales documents assert the lock on create, on both dates of an
# edit, and again at issue; purchase bills asserted it only on edit, and
# purchase credit and debit notes not at all. Ten call sites, one rule.
#
# It matters MORE here than on the sales side. A sales document that slips into
# a filed period overstates output tax the return already declared; a purchase
# document claims INPUT CREDIT that return never took, and §16(4) says where
# that credit actually belongs — the current period, not the closed one.

def _file_gstr3b_for_june(db, filed_on="2026-07-20"):
    db.seed("filings", {
        "firm_id": FIRM, "client_id": CLIENT, "filing_type": "GSTR-3B",
        "period_start": "2026-06-01", "period_end": "2026-06-30",
        "filed_date": filed_on, "status": "filed", "deleted_at": None,
    })


def _seed_vendor(db):
    db.seed("vendors", {"id": "VEND1", "firm_id": FIRM, "client_id": CLIENT,
                        "name": "Supplier Co", "state_code": "27",
                        "is_active": True, "residential_status": "Resident"})


def _bill_line():
    return PurchaseBillLineIn(description="raw material", quantity=1,
                              rate_paise=1_000_00, gst_rate_percent=18.0,
                              service_catalogue_id="SVC-1")


def test_a_purchase_bill_dated_inside_a_filed_period_is_refused(db):
    """THE FINDING. A late March bill booked in June carries ITC the filed
    March GSTR-3B never claimed. The equivalent sales invoice has been refused
    with a sentence naming the filing date since SALES-15; the bill was not."""
    _seed_vendor(db)
    _seed_party_and_catalogue(db)
    _file_gstr3b_for_june(db)

    with pytest.raises(HTTPException) as e:
        pb.create_purchase_bill(PurchaseBillIn(
            client_id=CLIENT, vendor_id="VEND1", bill_date="2026-06-15",
            bill_no="B-99", lines=[_bill_line()]), current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-3B" in e.value.detail


def test_a_purchase_bill_in_an_open_period_is_still_created(db):
    """The control. A guard that refuses everything is an outage, not a rule."""
    _seed_vendor(db)
    _seed_party_and_catalogue(db)
    _file_gstr3b_for_june(db)

    resp = pb.create_purchase_bill(PurchaseBillIn(
        client_id=CLIENT, vendor_id="VEND1", bill_date="2026-07-15",
        bill_no="B-100", lines=[_bill_line()]), current_user=USER)

    assert resp["success"] is True, resp.get("error")


def test_receiving_a_purchase_bill_into_a_filed_period_is_refused(db):
    """THE DEFERRED-POSTING HALF. Receiving is what posts the journal, and it
    posts with the BILL's date — so a draft entered in March and received in
    June claims credit in a return filed in April. Checking only at create is
    checking at the moment nothing was posted."""
    db.seed("purchase_bills", {
        "id": "BILL9", "firm_id": FIRM, "client_id": CLIENT, "status": "draft",
        "bill_date": "2026-06-15", "bill_no": "B-9", "vendor_id": "VEND1",
        "taxable_amount_paise": 1_00_000, "cgst_paise": 9_000,
        "sgst_paise": 9_000, "igst_paise": 0, "total_paise": 1_18_000,
    })
    _file_gstr3b_for_june(db, filed_on="2026-09-20")

    with pytest.raises(HTTPException) as e:
        pb.receive_purchase_bill("BILL9", current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-3B" in e.value.detail


def test_a_purchase_credit_note_dated_inside_a_filed_period_is_refused(db):
    """A purchase credit note REVERSES input credit (Rule 37 / §16(2) second
    proviso), so dating one into a filed period leaves that return's 4(B)
    reversal short — the direction that overstates credit."""
    _seed_vendor(db)
    _seed_party_and_catalogue(db)
    _file_gstr3b_for_june(db)

    with pytest.raises(HTTPException) as e:
        pcn.create_purchase_credit_note(pcn.PurchaseCreditNoteIn(
            client_id=CLIENT, vendor_id="VEND1", credit_note_date="2026-06-15",
            reason="short supply", lines=[_line()]), current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-3B" in e.value.detail


def test_issuing_a_purchase_credit_note_into_a_filed_period_is_refused(db):
    db.seed("purchase_credit_notes", {
        "id": "PCN1", "firm_id": FIRM, "client_id": CLIENT, "status": "draft",
        "credit_note_date": "2026-06-15", "credit_note_no": "PCN-1",
        "vendor_id": "VEND1", "total_paise": 1_18_000, "deleted_at": None,
    })
    _file_gstr3b_for_june(db, filed_on="2026-09-20")

    with pytest.raises(HTTPException) as e:
        pcn.issue_purchase_credit_note("PCN1", current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-3B" in e.value.detail


def test_moving_a_purchase_credit_note_into_a_filed_period_is_refused(db):
    _file_gstr3b_for_june(db)
    db.seed("purchase_credit_notes", {
        "id": "PCN2", "firm_id": FIRM, "client_id": CLIENT, "status": "draft",
        "credit_note_date": "2026-07-15", "credit_note_no": "PCN-2",
        "vendor_id": "VEND1", "deleted_at": None,
    })

    with pytest.raises(HTTPException) as e:
        pcn.update_purchase_credit_note(
            "PCN2", pcn.PurchaseCreditNoteUpdateIn(credit_note_date="2026-06-15"),
            current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-3B" in e.value.detail


def test_a_purchase_debit_note_dated_inside_a_filed_period_is_refused(db):
    """A purchase debit note INCREASES what the vendor charged and the credit
    taken with it, so dating one into a filed period claims ITC that return
    never did."""
    _seed_vendor(db)
    _seed_party_and_catalogue(db)
    _file_gstr3b_for_june(db)

    with pytest.raises(HTTPException) as e:
        pdn.create_debit_note(pdn.DebitNoteIn(
            client_id=CLIENT, vendor_id="VEND1", debit_note_date="2026-06-15",
            reason="undercharged", lines=[_line()]), current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-3B" in e.value.detail


def test_issuing_a_purchase_debit_note_into_a_filed_period_is_refused(db):
    db.seed("debit_notes", {
        "id": "PDN1", "firm_id": FIRM, "client_id": CLIENT, "status": "draft",
        "debit_note_date": "2026-06-15", "debit_note_no": "PDN-1",
        "vendor_id": "VEND1", "total_paise": 1_18_000, "deleted_at": None,
    })
    _file_gstr3b_for_june(db, filed_on="2026-09-20")

    with pytest.raises(HTTPException) as e:
        pdn.issue_debit_note("PDN1", current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-3B" in e.value.detail


def test_moving_a_purchase_debit_note_into_a_filed_period_is_refused(db):
    _file_gstr3b_for_june(db)
    db.seed("debit_notes", {
        "id": "PDN2", "firm_id": FIRM, "client_id": CLIENT, "status": "draft",
        "debit_note_date": "2026-07-15", "debit_note_no": "PDN-2",
        "vendor_id": "VEND1", "deleted_at": None,
    })

    with pytest.raises(HTTPException) as e:
        pdn.update_debit_note(
            "PDN2", pdn.DebitNoteUpdateIn(debit_note_date="2026-06-15"),
            current_user=USER)

    assert e.value.status_code == 422
    assert "GSTR-3B" in e.value.detail
