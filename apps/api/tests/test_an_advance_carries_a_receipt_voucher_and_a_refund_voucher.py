"""CGST s.31(3)(d) and (e), Rules 50 and 51: the receipt voucher and refund voucher of an advance (POST-A-770).

The rule is `domain/gst/advance_vouchers.py`; the last tests drive the service over the in-memory books and the return that declares the numbers.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from domain.gst import advance_vouchers as av
from domain.gst import table_13_coverage as cov
from domain.gst.rcm_documents import Party

RECEIPT = {"id": "R1", "receipt_no": "REC-1", "receipt_date": "2026-11-05", "amount_paise": 1_18_000_00, "gst_rate_bps": 1800,
           "place_of_supply": "27", "is_interstate": False}


def _alloc(paise, day):
    return av.Allocation(paise, day)


def test_an_advance_is_what_did_not_settle_an_invoice_that_already_existed():
    allocations = [_alloc(18_000_00, "2026-11-05"), _alloc(50_000_00, "2026-12-01"), _alloc(10_000_00, None)]
    assert av.advance_paise(RECEIPT, allocations) == 90_000_00, "an invoice raised later is set against the advance; it does not unmake it"
    assert av.advance_left_paise(RECEIPT, allocations) == 40_000_00
    assert av.advance_paise(RECEIPT, [_alloc(1_28_000_00, "2026-11-01")]) == 0, "nothing is left where the invoices took more than was received"
    withheld = {**RECEIPT, "tds_paise": 10_000_00}
    assert av.advance_paise(withheld, allocations) == 1_00_000_00, "the income tax withheld is part of what was received (POST-A-775)"
    assert av.advance_left_paise(withheld, allocations) == 50_000_00


def test_a_voucher_is_due_on_any_advance_and_on_nothing_else():
    assert av.receipt_voucher_due(RECEIPT, 1, bears_tax=True, reverse_charge=False).due
    # Notification 66/2017 took away the tax on an advance for goods, not the document.
    assert av.receipt_voucher_due({**RECEIPT, "gst_rate_bps": None}, 1, bears_tax=False, reverse_charge=False).due
    assert av.receipt_voucher_due(RECEIPT, 0, bears_tax=True, reverse_charge=False).reasons == [av.NOT_AN_ADVANCE]
    assert av.receipt_voucher_due({**RECEIPT, "is_reversed": True}, 1, bears_tax=True, reverse_charge=False).reasons == [av.REVERSED]


@pytest.mark.parametrize("key, words", [("gst_rate_bps", "a GST rate"), ("place_of_supply", "a place of supply"), ("is_interstate", "inter-state")])
def test_a_voucher_that_would_state_a_tax_nobody_recorded_is_refused_and_the_rules_own_default_is_quoted_not_applied(key, words):
    answer = av.receipt_voucher_due({**RECEIPT, key: None}, 1, bears_tax=True, reverse_charge=False)
    assert not answer.due and words in answer.gaps[0] and "eighteen per cent." in answer.gaps[0]
    assert av.receipt_voucher_due({**RECEIPT, key: None}, 1, bears_tax=True, reverse_charge=True).due, "under reverse charge the voucher states no tax"


def test_a_refund_voucher_answers_a_receipt_voucher_and_only_what_no_invoice_took():
    first = {"document_no": "RV/2026-27/001", "document_date": "2026-11-05"}
    assert av.refund_voucher_due(RECEIPT, first, 1).due
    assert av.refund_voucher_due(RECEIPT, None, 1).gaps == [av.NO_RECEIPT_VOUCHER]
    assert av.refund_voucher_due(RECEIPT, first, 0).reasons == [av.NOTHING_LEFT]
    assert av.refund_problem(0, left=5, voucher_amount=5) and av.refund_problem(5, left=5, voucher_amount=5) is None
    assert "₹40,000.00" in av.refund_problem(50_000_00, left=40_000_00, voucher_amount=90_000_00)
    assert "₹30,000.00" in av.refund_problem(50_000_00, left=40_000_00, voucher_amount=30_000_00)


def test_the_day_of_issue_is_between_the_money_and_today():
    ok = dict(receipt_date="2026-11-05", today="2026-12-23")
    assert av.date_problem("2026-11-05", **ok) is None and av.date_problem("2026-12-23", **ok) is None
    assert "before the money" in av.date_problem("2026-11-04", **ok) and "not come" in av.date_problem("2026-12-24", **ok)
    assert "before the receipt voucher" in av.date_problem("2026-11-06", receipt_voucher_date="2026-11-07", **ok)


def _said(kind=av.KIND_RECEIPT, amount=1_18_000_00, description="Audit of 2026-27", receipt=RECEIPT, **treatment):
    t = av.Treatment(**{**dict(rate_bps=receipt["gst_rate_bps"], is_interstate=receipt["is_interstate"], place_of_supply=receipt["place_of_supply"],
                               bears_tax=True, reverse_charge=False), **treatment})
    return av.particulars(kind, receipt=receipt, amount_paise=amount, treatment=t, supplier=Party("Seller", "Pune", "27AAPFU0939F1ZV", "27"),
                          recipient=Party("Buyer"), description=description, document_no="RV/2026-27/001", document_date="2026-11-05",
                          state_name="Maharashtra")


def test_the_tax_is_inside_the_advance_and_is_split_as_table_11a_splits_it():
    said = _said()
    assert (said["taxable_paise"], said["taxes"]) == (1_00_000_00, [{"head": "CGST", "amount_paise": 9_000_00}, {"head": "SGST", "amount_paise": 9_000_00}])
    assert said["rate_bps"] == 1800 and said["place_of_supply"] == {"code": "27", "name": "Maharashtra"}
    assert _said(is_interstate=True)["taxes"] == [{"head": "IGST", "amount_paise": 18_000_00}]
    from services.gst_advance_service import _bucket_totals_paise
    odd = 1_00_001
    table = _bucket_totals_paise({("27", False, 1800): odd})
    voucher = _said(amount=odd)
    assert (voucher["taxable_paise"], [t["amount_paise"] for t in voucher["taxes"]]) == (table["taxable_paise"], [table["cgst_paise"], table["sgst_paise"]])


def test_no_tax_is_charged_for_goods_or_on_reverse_charge_and_the_voucher_says_which():
    goods = _said(bears_tax=False)
    assert goods["taxes"] == [] and goods["taxable_paise"] == goods["amount_paise"] and goods["rate_bps"] is None
    assert any("66/2017" in c for c in goods["caveats"])
    reverse = _said(reverse_charge=True)
    assert reverse["taxes"] == [] and reverse["tax_payable_on_reverse_charge"] is True
    assert any("declares tax on this advance as this client's own" in c for c in reverse["caveats"]), "the voucher and the return disagree and it says so"


def test_what_the_rule_asks_and_nobody_stated_is_a_gap_and_the_money_withheld_or_foreign_is_said():
    assert any("Rule 50(e)" in g for g in _said(description=" ")["gaps"])
    assert any("Rule 51(f)" in g for g in _said(av.KIND_REFUND, description="")["gaps"])
    said = _said(receipt={**RECEIPT, "tds_paise": 10_000_00, "txn_currency": "USD"})["caveats"]
    assert any("includes income tax of ₹10,000.00" in c and "2(31)" in c for c in said) and any("USD" in c for c in said)
    refund = _said(av.KIND_REFUND)["caveats"]
    assert any("posts nothing and changes no return" in c and "54(8)(c)" in c for c in refund)


# ── The service, over the in-memory books ────────────────────────────────────

FIRM, CLIENT = "F", "C"


@pytest.fixture
def books(monkeypatch):
    from datetime import date
    from services import advance_voucher_service as svc
    from services import period_lock_service
    from services.period_validation_service import period_validation_service
    from tests.e2e_harness import FakeDB
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Seller", "legal_name": "Seller LLP", "gstin": "27AAPFU0939F1ZV",
                        "state_code": "27", "city": "Pune", "gst_advance_tax_applicable": True})
    db.seed("customers", {"id": "B", "firm_id": FIRM, "client_id": CLIENT, "name": "Buyer & Sons", "state_code": "27"})
    db.seed("receipts", {**RECEIPT, "firm_id": FIRM, "client_id": CLIENT, "customer_id": "B", "tds_paise": 0, "txn_currency": "INR",
                         "is_reversed": False, "registration_gstin": None})
    db.seed("receipts", {**RECEIPT, "id": "R9", "firm_id": FIRM, "client_id": "ANOTHER", "customer_id": "B9"})
    db.seed("client_sales_invoices", {"id": "I1", "firm_id": FIRM, "client_id": CLIENT, "invoice_date": "2026-12-01"})
    db.seed("receipt_allocations", {"id": "A1", "receipt_id": "R1", "sales_invoice_id": "I1", "allocated_paise": 78_000_00, "is_voided": False})
    db.seed("receipt_allocations", {"id": "A2", "receipt_id": "R1", "sales_invoice_id": "I1", "allocated_paise": 5_00, "is_voided": True})
    monkeypatch.setattr(svc, "privileged_for", lambda d: d)
    monkeypatch.setattr(svc, "ist_today", lambda: date(2026, 12, 23))
    asked: list = []
    monkeypatch.setattr(period_lock_service, "assert_open", lambda d, f, c, day, *a, **_: asked.append((f, c, day)))
    monkeypatch.setattr(period_validation_service, "validate_posting_date", lambda f, day: asked.append((f, day)))
    db.asked = asked
    return db


def _call(db, fn="issue_voucher", **kw):
    from services import advance_voucher_service as svc
    base = dict(firm_id=FIRM, client_id=CLIENT, receipt_id="R1", kind=av.KIND_RECEIPT, amount_paise=None, description="Audit fee", reverse_charge=False,
                document_no=None, document_date=None)
    if fn == "issue_voucher":
        base["actor_id"] = "U1"
    return getattr(svc, fn)(db, **{**base, **kw})


def test_the_two_vouchers_are_issued_once_each_and_the_refund_repeats_what_the_first_one_said(books):
    row = _call(books)
    said = row["particulars_json"]
    assert (row["document_no"], row["document_date"], row["amount_paise"]) == ("RV/2026-27/001", "2026-11-05", 1_18_000_00)
    assert (row["taxable_paise"], row["cgst_paise"], row["sgst_paise"], row["igst_paise"]) == (1_00_000_00, 9_000_00, 9_000_00, 0)
    assert said["supplier"]["name"] == "Seller LLP" and said["recipient"]["gstin"] is None
    assert books.asked == [(FIRM, "2026-11-05"), (FIRM, CLIENT, "2026-11-05")], "both locks are asked for the day on the voucher"
    with pytest.raises(HTTPException) as e:
        _call(books)
    assert e.value.status_code == 409 and "RV/2026-27/001 has already been issued" in e.value.detail

    seen = _call(books, "voucher_preview", kind=av.KIND_REFUND, description="")
    assert len(books.table("advance_vouchers").select("id").execute().data) == 1, "a preview stored something"
    assert seen["left_paise"] == 40_000_00 and seen["particulars"]["amount_paise"] == 40_000_00
    assert seen["particulars"]["description"] == "Audit fee" and seen["particulars"]["document_date"] == "2026-12-23"
    assert seen["particulars"]["receipt_voucher"] == {"no": "RV/2026-27/001", "date": "2026-11-05"}
    with pytest.raises(HTTPException) as e:
        _call(books, kind=av.KIND_REFUND, amount_paise=40_000_01)
    assert e.value.status_code == 422 and "cannot state more" in e.value.detail
    refund = _call(books, kind=av.KIND_REFUND, amount_paise=11_800_00, description="")
    assert refund["receipt_voucher_id"] == row["id"] and refund["document_no"] == "RFV/2026-27/001"
    assert (refund["taxable_paise"], refund["cgst_paise"]) == (10_000_00, 900_00)


def test_another_clients_receipt_is_not_found_and_a_voucher_that_states_too_little_is_refused(books):
    with pytest.raises(HTTPException) as e:
        _call(books, "voucher_preview", receipt_id="R9")
    assert (e.value.status_code, e.value.detail) == (404, "Receipt not found.")
    for kw, words in ((dict(description=""), "Rule 50(e)"), (dict(document_no="A NUMBER THAT IS TOO LONG"), "Rule 50(b)"), (dict(document_date="2026-11-04"), "before the money")):
        with pytest.raises(HTTPException) as e:
            _call(books, **kw)
        assert e.value.status_code == 422 and words in e.value.detail, e.value.detail
    assert books.asked == [], "nothing was asked of the locks for a voucher that was never going to be written"


def test_the_voucher_prints_what_was_issued_and_only_for_its_own_client(books):
    import io

    from pypdf import PdfReader

    from services import advance_voucher_service as svc
    row = _call(books)
    pdf, name = svc.voucher_pdf(books, firm_id=FIRM, client_id=CLIENT, voucher_id=row["id"])
    text = " ".join(PdfReader(io.BytesIO(pdf)).pages[0].extract_text().split())
    assert name == "RV-2026-27-001.pdf"
    for words in ("Receipt voucher", "CGST Rule 50", "RV/2026-27/001", "05 Nov 2026", "Seller LLP", "27AAPFU0939F1ZV", "Buyer & Sons", "Audit fee",
                  "Rs. 1,18,000.00", "18%", "Rs. 9,000.00", "Maharashtra (27)", "Tax payable on reverse charge No", "Authorised signatory"):
        assert words in text, (words, text)
    assert "Page 1 of 1" in text
    with pytest.raises(HTTPException) as e:
        svc.voucher_pdf(books, firm_id=FIRM, client_id="ANOTHER", voucher_id=row["id"])
    assert e.value.status_code == 404


def test_the_return_declares_both_numbers_and_one_of_a_reversed_receipt_as_cancelled(books, monkeypatch):
    from services import table_13_coverage_service as t13
    monkeypatch.setattr(t13, "privileged_for", lambda d: d)
    _call(books)
    _call(books, kind=av.KIND_REFUND, amount_paise=100_00)
    november = t13.issued_vouchers(books, FIRM, CLIENT, "2026-11-01", "2026-11-30")
    assert november == [cov.Voucher("RV/2026-27/001", av.KIND_RECEIPT)]
    december = t13.issued_vouchers(books, FIRM, CLIENT, "2026-12-01", "2026-12-31")
    assert december == [cov.Voucher("RFV/2026-27/001", av.KIND_REFUND)]
    books.table("receipts").update({"is_reversed": True}).eq("id", "R1").execute()
    gone = t13.issued_vouchers(books, FIRM, CLIENT, "2026-11-01", "2026-11-30")
    assert gone == [cov.Voucher("RV/2026-27/001", av.KIND_RECEIPT, is_cancelled=True)]

    from domain.gst.gstr1_builder import build_gstr1
    import inspect
    assert "other_documents" in inspect.signature(build_gstr1).parameters
    nature = cov.OtherDocuments(vouchers=[*november, *gone, *december]).by_nature()
    assert {n: [d.is_cancelled for d in docs] for n, docs in nature.items()} == {"Receipt Voucher": [False, True], "Refund Voucher": [False]}
    note = cov.vouchers_block([*gone, *december])["note"]
    assert "1 receipt voucher under \"Receipt Voucher\" and 1 refund voucher under \"Refund Voucher\"" in note
    assert "1 voucher belongs to a receipt that was reversed and is in the table's cancelled count." in note
