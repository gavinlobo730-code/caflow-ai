"""A purchase cancelled in a later month reverses its ITC in THAT month's 3B.

WHAT WAS WRONG
    gstr3b_from_books passed no reversals at all, and Table 4(B) was filed as
    an empty list. Two separate consequences, both seen on a live firm:

      * The RETURN said no credit had been given back in a month when the books
        had given some back. Apex cancelled four FY2025-26 purchase bills on
        17 July 2026; the July GSTR-3B declared Rs 0 reversed.
      * The books-vs-ledger RECONCILIATION reported a difference of exactly the
        reversed tax — Rs 88,141.67 — because the ledger's gst_input movement is
        net of the cancellation credit and the books comparator was not.

    And the same four bills broke their ORIGINAL month too, from the other
    direction: _posted_bills filtered on status, so once the bill read
    "cancelled" it vanished from February's Table 4(A) while February's ledger
    kept the debit it had always had.

    Neither shows up in a total. The tax payable came out right in both months;
    what was wrong was which month the credit was declared in, and a
    reconciliation that told a CA their books disagreed with their ledger when
    they did not.

WHY THIS TEST POSTS REAL DOCUMENTS
    The claim is about agreement between two independently derived numbers —
    documents on one side, posted journal lines on the other. A fake that is
    handed both sides cannot test it. This drives routers/purchase_bills.py
    through the e2e harness so the GL movement is the one the posting kernel
    actually writes.
"""
from datetime import datetime, timezone


import core.ist_clock as ist_clock
import routers.sales_invoices as si
import routers.purchase_bills as pb
from services.purchase_bills import bill_creation
from tests import seams
import routers.credit_notes as cn
import routers.sales_debit_notes as sdn
import routers.purchase_credit_notes as pcn
import services.gst_return_service as grs
from models.invoices import PurchaseBillIn, PurchaseBillLineIn
from tests.e2e_harness import FakeDB, wire_e2e, seed_standard_coa, with_lines

FIRM = "FIRM-A"
CALLER = {"firm_id": FIRM, "id": "u-int", "auth_user_id": "auth",
          "email": "ca@f.test", "role": "Partner"}
GSTIN = "27AAAAA0000A1Z2"

JUNE, JULY, AUGUST = "062025", "072025", "082025"
BILL_TAX = 90000            # Rs 5,000 @ 18% intra-state -> 45000 CGST + 45000 SGST


def _setup(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [si, pb, cn, sdn, pcn])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    db.seed("clients", {"id": "CLI", "firm_id": FIRM, "gstin": GSTIN,
                        "financial_year_start": "2025-04-01"})
    db.seed("vendors", {"id": "VEND1", "firm_id": FIRM, "client_id": "CLI",
                        "name": "Supplier", "state_code": "27",
                        "gstin": "27CCCCC2222C1Z5", "tds_applicable": False})
    seed_standard_coa(db, FIRM, "CLI")
    db.seed("service_catalogue", {"id": "SVC-1", "firm_id": FIRM, "client_id": "CLI",
                                  "name": "Materials", "kind": "good"})
    return db


def _receive_bill(db, no, rate, date):
    res = bill_creation.create_purchase_bill(PurchaseBillIn(
        client_id="CLI", vendor_id="VEND1", bill_date=date, bill_no=no,
        lines=[PurchaseBillLineIn(service_catalogue_id="SVC-1", description="mat",
                                  rate_paise=rate, quantity=1, gst_rate_percent=18.0)],
    ), CALLER)
    assert res["success"] is True
    assert pb.receive_purchase_bill(res["data"]["id"], CALLER)["success"] is True
    return res["data"]["id"]


def _cancel_on(monkeypatch, bill_id, when: str):
    """Cancel with the clock set, so the reversal journal and cancelled_at both
    land on `when` — the router dates the reversal 'today' (the Indian day)."""
    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(int(when[:4]), int(when[5:7]), int(when[8:10]),
                            tzinfo=tz or timezone.utc)
    seams.put(monkeypatch, "purchase_bills", "datetime", _Clock)           # cancelled_at, a stored instant
    monkeypatch.setattr(ist_clock, "datetime", _Clock)    # the reversal's date: the Indian day since POST-A-048
    res = pb.cancel_purchase_bill(bill_id, CALLER)
    assert res["success"] is True


def _cancel_at_utc(monkeypatch, bill_id, utc_iso: str):
    """Cancel with the process clock frozen at one real INSTANT. `cancelled_at` is that UTC stamp and the reversal
    journal is dated with the INDIAN day of it, which is how the product behaves in the 00:00-05:30 IST window."""
    fixed = datetime.fromisoformat(utc_iso).replace(tzinfo=timezone.utc)

    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz) if tz is not None else fixed

    seams.put(monkeypatch, "purchase_bills", "datetime", _Clock)
    monkeypatch.setattr(ist_clock, "datetime", _Clock)
    assert pb.cancel_purchase_bill(bill_id, CALLER)["success"] is True


def _3b(db, period):
    return grs.gstr3b_from_books(db, FIRM, "CLI", period, GSTIN)


def _rev(out):
    return {r["ty"]: r for r in out["payload"]["itc_elg"]["itc_rev"]}


def _avl(out, ty="OTH"):
    """Table 4(A) is five rows; ordinary purchase credit is "All other ITC"."""
    return {r["ty"]: r for r in out["payload"]["itc_elg"]["itc_avl"]}[ty]


# ── the fixture has to actually move the ledger ──────────────────────────────

def test_the_cancellation_really_reverses_the_ledger(monkeypatch):
    """Guard. If cancelling posted no reversal, every assertion below would be
    comparing two zeros and would hold with the fix removed."""
    db = _setup(monkeypatch)
    bill = _receive_bill(db, "B-1", 5_00000, "2025-06-12")
    assert _3b(db, JUNE)["reconciliation"]["itc"]["ledger_paise"] == BILL_TAX
    _cancel_on(monkeypatch, bill, "2025-07-15")
    assert _3b(db, JULY)["reconciliation"]["itc"]["ledger_paise"] == -BILL_TAX, (
        "the cancellation did not credit gst_input in July")


# ── the month the credit is given back ───────────────────────────────────────

def test_july_declares_the_reversal_in_table_4b1(monkeypatch):
    db = _setup(monkeypatch)
    bill = _receive_bill(db, "B-1", 5_00000, "2025-06-12")
    _cancel_on(monkeypatch, bill, "2025-07-15")

    out = _3b(db, JULY)
    rev = _rev(out)
    # 4(B)(1): permanent. The credit on a cancelled purchase is not coming back,
    # so declaring it in 4(B)(2) would leave a balance in the electronic credit
    # reversal and re-claimed statement that never clears.
    assert rev["RUL"]["camt"] == 45000 // 100
    assert rev["RUL"]["samt"] == 45000 // 100
    assert rev["OTH"]["camt"] == 0 and rev["OTH"]["samt"] == 0

    perm = out["working"]["itc_reversal"]["permanent_paise"]
    assert perm["cgst_paise"] == 45000 and perm["sgst_paise"] == 45000
    reasons = out["working"]["itc_reversal"]["reasons"]
    assert len(reasons) == 1 and "B-1" in reasons[0]["reason"], reasons


def test_july_reconciles_to_the_ledger_after_the_reversal(monkeypatch):
    db = _setup(monkeypatch)
    bill = _receive_bill(db, "B-1", 5_00000, "2025-06-12")
    _cancel_on(monkeypatch, bill, "2025-07-15")

    itc = _3b(db, JULY)["reconciliation"]["itc"]
    assert itc["books_paise"] == -BILL_TAX
    assert itc["ledger_paise"] == -BILL_TAX
    assert itc["difference_paise"] == 0, (
        "the books side is not net of the reversal — this is the Rs 88,141.67 "
        "difference the CA was shown on a return they were about to file")
    assert itc["matched"] is True


# ── and the month the credit was taken must not change ───────────────────────

def test_the_original_month_still_claims_the_credit_it_claimed(monkeypatch):
    db = _setup(monkeypatch)
    bill = _receive_bill(db, "B-1", 5_00000, "2025-06-12")
    before = _avl(_3b(db, JUNE))["camt"]
    _cancel_on(monkeypatch, bill, "2025-07-15")
    after = _3b(db, JUNE)

    assert _avl(after)["camt"] == before == 45000 // 100, (
        "cancelling in July retroactively removed the bill from June's Table "
        "4(A) — a return that was filed claiming that credit")
    assert after["reconciliation"]["itc"]["books_paise"] == BILL_TAX
    assert after["reconciliation"]["itc"]["matched"] is True
    # And June must not ALSO declare the reversal; that belongs to July alone.
    assert _rev(after)["RUL"]["camt"] == 0


# ── raised and cancelled in the same month ───────────────────────────────────

def test_a_bill_cancelled_in_its_own_month_reverses_nothing(monkeypatch):
    """Its receive journal and its reversal both sit in July, netting to zero,
    and Table 4(A) never claimed it. A 4(B) entry would deduct a credit that was
    never taken and put the reconciliation out by the tax."""
    db = _setup(monkeypatch)
    bill = _receive_bill(db, "B-2", 5_00000, "2025-07-03")
    _cancel_on(monkeypatch, bill, "2025-07-20")

    out = _3b(db, JULY)
    assert _avl(out)["camt"] == 0
    assert _rev(out)["RUL"]["camt"] == 0
    itc = out["reconciliation"]["itc"]
    assert itc["ledger_paise"] == 0 and itc["books_paise"] == 0
    assert itc["matched"] is True


# ── a month with no cancellations is untouched ───────────────────────────────

def test_an_ordinary_month_is_unchanged(monkeypatch):
    db = _setup(monkeypatch)
    _receive_bill(db, "B-3", 5_00000, "2025-06-12")
    out = _3b(db, JUNE)
    assert out["reconciliation"]["itc"]["matched"] is True
    assert _rev(out)["RUL"]["camt"] == 0 and _rev(out)["OTH"]["camt"] == 0
    assert out["working"]["itc_reversal"]["reasons"] == []


# ── Rule 36(4): the cap has to reach the return a CA actually files ──────────

def _seed_2a(db, period, *, cgst=0, sgst=0, igst=0):
    db.seed("gstr2a_records", {
        "firm_id": FIRM, "client_id": "CLI", "return_period": period,
        "supplier_gstin": "27CCCCC2222C1Z5", "invoice_number": "S-1",
        "invoice_date": "2025-06-12", "taxable_value_paise": (cgst + sgst + igst) * 100 // 18,
        "cgst_paise": cgst, "sgst_paise": sgst, "igst_paise": igst})


def test_the_cap_fires_when_suppliers_filed_less_than_the_books_claim(monkeypatch):
    """gstr3b_from_books passed [] for GSTR-2A, so CGST Rule 36(4) was live code
    reachable only from an endpoint nothing calls. A client claiming credit no
    supplier had filed was never told."""
    db = _setup(monkeypatch)
    _receive_bill(db, "B-1", 5_00000, "2025-06-12")      # ITC 45,000 + 45,000
    _seed_2a(db, JUNE, cgst=30000, sgst=30000)           # suppliers filed less

    out = _3b(db, JUNE)
    assert out["working"]["rule_36_4"]["cap_applied"] is True
    assert out["working"]["rule_36_4"]["gstr2a_record_count"] == 1
    assert _avl(out)["camt"] == 30000 // 100, (
        "credit was claimed above what suppliers filed")


def test_a_client_who_has_uploaded_no_2a_is_not_capped_to_nil(monkeypatch):
    """THE risk in wiring this up. A zero 2A total means 'nothing uploaded',
    not 'suppliers filed nothing' — capping there would zero the whole return."""
    db = _setup(monkeypatch)
    _receive_bill(db, "B-1", 5_00000, "2025-06-12")

    out = _3b(db, JUNE)
    r36 = out["working"]["rule_36_4"]
    assert r36["gstr2a_record_count"] == 0
    assert r36["compared"] is False, (
        "the response must distinguish 'no data' from 'books agree with 2A'")
    assert r36["cap_applied"] is False
    assert _avl(out)["camt"] == 45000 // 100


def test_2a_from_another_period_does_not_cap_this_one(monkeypatch):
    db = _setup(monkeypatch)
    _receive_bill(db, "B-1", 5_00000, "2025-06-12")
    _seed_2a(db, JULY, cgst=1000, sgst=1000)

    out = _3b(db, JUNE)
    assert out["working"]["rule_36_4"]["gstr2a_record_count"] == 0
    assert _avl(out)["camt"] == 45000 // 100


# ── Table 3.2 reaches the return from real invoices ──────────────────────────

def _b2c_customer(db):
    """A walk-in with no GSTIN — the only recipient class Table 3.2 can see."""
    db.seed("customers", {"id": "CUST-B2C", "firm_id": FIRM, "client_id": "CLI",
                          "name": "Walk-in", "gstin": None, "state_code": "29",
                          "is_active": True, "opening_balance_paise": 0})


def _issue(db, no, *, customer, taxable, igst=0, cgst=0, sgst=0,
           interstate=True, pos="29", date="2025-06-10"):
    inv = db.seed("client_sales_invoices", {
        "firm_id": FIRM, "client_id": "CLI", "customer_id": customer,
        "invoice_no": no, "invoice_date": date, "status": "draft",
        "taxable_amount_paise": taxable, "cgst_paise": cgst, "sgst_paise": sgst,
        "igst_paise": igst, "total_paise": taxable + cgst + sgst + igst,
        "paid_paise": 0, "credited_paise": 0, "is_interstate": interstate,
        "supply_state_code": pos})
    with_lines(db, "sales_invoice", inv)
    assert si.issue_invoice(inv["id"], CALLER)["success"] is True
    return inv["id"]


def test_an_unregistered_inter_state_sale_reaches_table_3_2(monkeypatch):
    """The service has to derive the recipient class from the customer. A
    domain-level test cannot see that wiring — it hands the class in."""
    db = _setup(monkeypatch)
    _b2c_customer(db)
    _issue(db, "INV-B2C", customer="CUST-B2C", taxable=1_00000, igst=18000)

    inter = _3b(db, JUNE)["payload"]["inter_sup"]
    assert inter["unreg_details"] == [{"pos": "29", "txval": 1000, "iamt": 180}]


def test_a_registered_buyer_stays_out_of_table_3_2(monkeypatch):
    """VEND1 aside, the harness's CUST1 carries a GSTIN. If the service ignored
    the customer and called everything unregistered, this would fail."""
    db = _setup(monkeypatch)
    db.seed("customers", {"id": "CUST-REG", "firm_id": FIRM, "client_id": "CLI",
                          "name": "Acme", "gstin": "29BBBBB1111B1Z5",
                          "state_code": "29", "is_active": True,
                          "opening_balance_paise": 0})
    _issue(db, "INV-B2B", customer="CUST-REG", taxable=1_00000, igst=18000)

    assert _3b(db, JUNE)["payload"]["inter_sup"]["unreg_details"] == []


# ── the register reaches the return, and the ledger still agrees ─────────────

def _register_reversal(db, *, journal_id, period, cgst, sgst):
    return db.seed("itc_reversal_register", {
        "firm_id": FIRM, "client_id": "CLI", "journal_entry_id": journal_id,
        "kind": "reversal", "reason_code": "rule_37", "period": period,
        "igst_paise": 0, "cgst_paise": cgst, "sgst_paise": sgst,
        "cess_paise": 0, "reverses_id": None})


def _register_reclaim(db, *, journal_id, period, reverses_id, cgst, sgst):
    return db.seed("itc_reversal_register", {
        "firm_id": FIRM, "client_id": "CLI", "journal_entry_id": journal_id,
        "kind": "reclaim", "reason_code": "other", "period": period,
        "igst_paise": 0, "cgst_paise": cgst, "sgst_paise": sgst,
        "cess_paise": 0, "reverses_id": reverses_id})


def test_a_registered_reversal_is_declared_in_4b2(monkeypatch):
    db = _setup(monkeypatch)
    _receive_bill(db, "B-1", 5_00000, "2025-06-12")
    _register_reversal(db, journal_id="je-x", period=JUNE, cgst=1000, sgst=1000)

    rev = _rev(_3b(db, JUNE))
    assert rev["OTH"]["camt"] == 10, (
        "a reversal the CA registered never reached Table 4(B)(2)")
    assert rev["RUL"]["camt"] == 0, "it is reclaimable, not permanent"


def test_a_registered_reclaim_is_declared_in_4d1(monkeypatch):
    db = _setup(monkeypatch)
    _receive_bill(db, "B-1", 5_00000, "2025-06-12")
    r = _register_reversal(db, journal_id="je-x", period=JUNE, cgst=1000, sgst=1000)
    _register_reclaim(db, journal_id="je-y", period=JULY,
                      reverses_id=r["id"], cgst=1000, sgst=1000)

    inelg = {x["ty"]: x for x in _3b(db, JULY)["payload"]["itc_elg"]["itc_inelg"]}
    assert inelg["RUL"]["camt"] == 10, "4(D)(1) is still hard-zero"
    assert inelg["OTH"]["camt"] == 0, "§16(4)/PoS is a different row"


def test_a_reclaim_does_not_reduce_4c(monkeypatch):
    """4(D)(1) is a disclosure. The credit comes back through 4(A)(5); netting
    it in 4(C) as well would take it away again."""
    db = _setup(monkeypatch)
    _receive_bill(db, "B-1", 5_00000, "2025-07-04")
    r = _register_reversal(db, journal_id="je-x", period=JUNE, cgst=1000, sgst=1000)
    _register_reclaim(db, journal_id="je-y", period=JULY,
                      reverses_id=r["id"], cgst=1000, sgst=1000)

    t4 = _3b(db, JULY)["payload"]["itc_elg"]
    assert t4["itc_net"]["camt"] == 45000 // 100


def test_a_registered_reversal_is_netted_in_the_books_comparator(monkeypatch):
    """It is POSTED — that is the whole premise of the register — so the books
    side must net it or the reconciliation reports a difference that is really
    just one side ignoring a real journal."""
    db = _setup(monkeypatch)
    _receive_bill(db, "B-1", 5_00000, "2025-06-12")     # ITC 45,000 + 45,000
    _register_reversal(db, journal_id="je-x", period=JUNE, cgst=1000, sgst=1000)

    itc = _3b(db, JUNE)["reconciliation"]["itc"]
    assert itc["books_paise"] == 90000 - 2000



# ── a cancellation after midnight in India, before midnight in UTC ───────────

def test_a_cancellation_after_midnight_in_india_is_one_month_in_the_ledger_and_in_the_return(monkeypatch):
    """Cancelled at 01:40 IST on 1 August, which is 20:10 UTC on 31 July. The reversal journal is dated 1 August (the
    Indian day), so the return must declare the reversal in AUGUST too. Keyed on the UTC day of `cancelled_at` it said
    July, and both months then showed a difference between the books and the ledger that was not real."""
    db = _setup(monkeypatch)
    bill = _receive_bill(db, "B-1", 5_00000, "2025-06-12")
    _cancel_at_utc(monkeypatch, bill, "2025-07-31T20:10:00")

    july, august = _3b(db, JULY), _3b(db, AUGUST)
    assert august["reconciliation"]["itc"]["ledger_paise"] == -BILL_TAX, "the reversal journal is an August posting"
    assert _rev(august)["RUL"]["camt"] == 45000 // 100 and _rev(august)["RUL"]["samt"] == 45000 // 100
    assert august["reconciliation"]["itc"]["books_paise"] == -BILL_TAX
    assert august["reconciliation"]["itc"]["matched"] is True
    assert _rev(july)["RUL"]["camt"] == 0, "July must not declare a reversal that the ledger dated in August"
    assert july["reconciliation"]["itc"]["ledger_paise"] == 0 and july["reconciliation"]["itc"]["books_paise"] == 0
    assert july["reconciliation"]["itc"]["matched"] is True


def test_the_same_cancellation_a_few_hours_earlier_is_a_july_one(monkeypatch):
    """Control: 15:30 IST on 31 July (10:00 UTC). Both calendars agree, so the reversal is July's in both places."""
    db = _setup(monkeypatch)
    bill = _receive_bill(db, "B-1", 5_00000, "2025-06-12")
    _cancel_at_utc(monkeypatch, bill, "2025-07-31T10:00:00")

    july, august = _3b(db, JULY), _3b(db, AUGUST)
    assert _rev(july)["RUL"]["camt"] == 45000 // 100 and july["reconciliation"]["itc"]["matched"] is True
    assert _rev(august)["RUL"]["camt"] == 0 and august["reconciliation"]["itc"]["matched"] is True


def test_a_bill_posted_in_july_and_cancelled_after_midnight_in_india_is_live_in_july_and_reversed_in_august(monkeypatch):
    """The other branch of the cancellation month. The bill is dated in JULY, so its credit was availed in July's return
    and the reversal belongs to the month it was cancelled in: 01:40 IST on 1 August is 20:10 UTC on 31 July. Taking
    `cancelled_at`'s first ten characters (the UTC day) put the cancellation in July, so July's return dropped a bill that
    the ledger still carried in July (books 0 against ledger 90000, not matched)."""
    db = _setup(monkeypatch)
    bill = _receive_bill(db, "B-1", 5_00000, "2025-07-20")
    _cancel_at_utc(monkeypatch, bill, "2025-07-31T20:10:00")

    july, august = _3b(db, JULY), _3b(db, AUGUST)
    assert july["reconciliation"]["itc"]["ledger_paise"] == BILL_TAX, "the reversal journal is dated 1 August"
    assert july["reconciliation"]["itc"]["books_paise"] == BILL_TAX, "cancelled on the Indian 1 August: still live in July"
    assert july["reconciliation"]["itc"]["matched"] is True
    assert _rev(july)["RUL"]["camt"] == 0
    assert august["reconciliation"]["itc"]["ledger_paise"] == -BILL_TAX
    assert august["reconciliation"]["itc"]["books_paise"] == -BILL_TAX
    assert august["reconciliation"]["itc"]["matched"] is True
    assert _rev(august)["RUL"]["camt"] == 45000 // 100 and _rev(august)["RUL"]["samt"] == 45000 // 100
