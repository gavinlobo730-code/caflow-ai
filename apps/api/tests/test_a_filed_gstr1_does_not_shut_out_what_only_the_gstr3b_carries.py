"""A filed GSTR-1 closes a month to the documents it reports, and a purchase bill is not one of them (POST-A-963, migration 973).

WHAT WAS WRONG. Any filed return covering the date refused every document. GSTR-1 is due on the 11th and reports outward supplies (CGST Act section 37, rule 59); GSTR-2B
comes on the 14th and GSTR-3B, which claims the credit on purchases, is due on the 20th. From the day the GSTR-1 was recorded as filed the product refused that month's
bills, in the days a CA matches GSTR-2B and enters what was missed.

THE RULES UNDER TEST
    * with the GSTR-1 alone filed, a bill, a purchase return, a bill of entry and an asset bought are open; once the GSTR-3B is filed they are not;
    * an outward document, a manual journal and an asset sold stay shut from the GSTR-1, because section 37 puts the supply in it;
    * a closed year shuts both;
    * which paths may ask the narrower question is a list with a reason for each, read off the source: a path nobody judged keeps the wider lock.
"""
from __future__ import annotations

import ast
import pathlib

import pytest
from fastapi import HTTPException

import routers.purchase_bills as pb
from services.purchase_bills import bill_edits
import routers.sales_invoices as si
from services.sales_invoices import invoice_edits
from services import gst_filing_record_service as filing
from services import period_lock_service as lock
from tests.e2e_harness import FakeDB, wire_e2e
from tests import seams

API = pathlib.Path(__file__).resolve().parent.parent
FIRM, CLIENT = "firm-1", "client-1"
ITS_CLIENTS = {FIRM: [CLIENT]}
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "u1", "email": "ca@f.test", "role": "Partner"}

#: (file, function) -> why no GSTR-1 reports what it writes. A path is added by naming the box of the GSTR-3B that carries it.
ONLY_IN_GSTR3B = {
    ("services/purchase_bills/bill_creation.py", "_create_purchase_bill_core"): "Input tax credit, Table 4(A); tax payable on reverse charge, Table 3.1(d).",
    ("services/purchase_bills/bill_dates.py", "_assert_the_edited_days_are_open"): "The same bill, corrected or moved to another date.",
    ("services/purchase_bills/bill_dates.py", "_dated_for_the_books"): "Asks which day a bill made from a document can be booked on, before the door above asks it again.",
    ("services/purchase_bills/bill_receipt.py", "receive_purchase_bill"): "The same bill, put on the books.",
    ("routers/purchase_credit_notes.py", "create_purchase_credit_note"): "More credit on a bill, Table 4(A).",
    ("routers/purchase_credit_notes.py", "update_purchase_credit_note"): "The same note, corrected or moved.",
    ("routers/purchase_credit_notes.py", "issue_purchase_credit_note"): "The same note, put on the books.",
    ("routers/debit_notes.py", "create_debit_note"): "Goods returned to a supplier: credit reversed, Table 4(B). The supplier's own credit note is in the supplier's GSTR-1.",
    ("routers/debit_notes.py", "update_debit_note"): "The same note, corrected or moved.",
    ("routers/debit_notes.py", "issue_debit_note"): "The same note, put on the books.",
    ("services/bill_of_entry_service.py", "post"): "Tax on an import of goods, Table 4(A)(1).",
    ("services/customs_duty_service.py", "pay"): "The credit of a deferred duty, Table 4(A)(1) of the day it is paid.",
    ("routers/fixed_assets.py", "create_asset"): "The credit on an asset bought, Table 4(A)(5).",
    ("routers/fixed_assets.py", "correct_asset"): "The same purchase, corrected or moved.",
    ("routers/fixed_assets.py", "delete_asset"): "The same purchase, taken off.",
    ("routers/cwip.py", "add_cost"): "The credit on a cost of an asset under construction, Table 4(A)(5).",
    ("routers/cwip.py", "capitalise"): "A transfer inside the books, with no supply in it.",
    ("routers/inventory.py", "adjust_stock"): "Credit reversed on goods lost, section 17(5)(h), Table 4(B)(1).",
    ("services/stock_count_service.py", "post_session"): "The same reversal, from a count sheet.",
    ("services/bank_posting_service.py", "post"): "Asked by which way the money went: paid out claims a credit; received is an outward supply and keeps the wider lock.",
}


def _callers() -> dict[tuple[str, str], list[str]]:
    """Every function that passes `only_in_gstr3b`, with the expression it passes."""
    found: dict[tuple[str, str], list[str]] = {}
    for path in [*sorted((API / "routers").glob("*.py")), *sorted((API / "services").rglob("*.py"))]:
        text = path.read_text(encoding="utf-8")
        if path.name == "period_lock_service.py" or "only_in_gstr3b" not in text:
            continue
        for fn in ast.walk(ast.parse(text)):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for call in (n for n in ast.walk(fn) if isinstance(n, ast.Call)):
                for kw in call.keywords:
                    if kw.arg == "only_in_gstr3b":
                        found.setdefault((str(path.relative_to(API)), fn.name), []).append(ast.unparse(kw.value))
    return found


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.test")
    wire_e2e(monkeypatch, d, [si, pb, lock])
    d.seed("firms", {"id": FIRM, "name": "F1", "locked_financial_years": []})
    return d


def _filed(db, kind, on):
    db.seed("filings", {"firm_id": FIRM, "client_id": CLIENT, "filing_type": kind, "period_start": "2026-06-01", "period_end": "2026-06-30", "filed_date": on, "status": "filed",
                        "deleted_at": None})


def test_a_junes_bill_is_open_after_the_gstr1_and_shut_after_the_gstr3b(db):
    _filed(db, "GSTR-1", "2026-07-11")
    assert lock.lock_reason(db, FIRM, CLIENT, "2026-06-15", only_in_gstr3b=True) is None
    assert lock.lock_reason(db, FIRM, CLIENT, "2026-06-15").startswith("GSTR-1 covering this date was filed on 11 Jul 2026")
    _filed(db, "GSTR-3B", "2026-07-20")
    assert lock.lock_reason(db, FIRM, CLIENT, "2026-06-15", only_in_gstr3b=True).startswith("GSTR-3B covering this date was filed on 20 Jul 2026")


def test_a_closed_year_shuts_both(db):
    db.rows("firms")[0]["locked_financial_years"] = ["2026-27"]
    assert "2026-27 is locked" in lock.lock_reason(db, FIRM, CLIENT, "2026-06-15", only_in_gstr3b=True)


def test_a_check_that_cannot_run_is_still_a_refusal():
    class Broken:
        def rpc(self, *_a, **_k):
            raise RuntimeError("connection reset by peer")
    assert lock.lock_reason(Broken(), FIRM, CLIENT, "2026-06-15", only_in_gstr3b=True) == lock.UNVERIFIABLE


def test_the_two_questions_never_share_a_remembered_answer(db):
    """One cache across both: the narrower question's "open" must not answer for the wider one."""
    _filed(db, "GSTR-1", "2026-07-11")
    cache: dict = {}
    assert lock.lock_reason(db, FIRM, CLIENT, "2026-06-15", cache, only_in_gstr3b=True) is None
    assert lock.lock_reason(db, FIRM, CLIENT, "2026-06-15", cache) is not None


def test_a_bill_is_edited_and_an_invoice_is_refused_on_the_same_day(db):
    _filed(db, "GSTR-1", "2026-07-11")
    db.seed("purchase_bills", {"id": "B1", "firm_id": FIRM, "client_id": CLIENT, "status": "draft", "bill_date": "2026-06-15", "bill_no": "S-1"})
    db.seed("client_sales_invoices", {"id": "I1", "firm_id": FIRM, "client_id": CLIENT, "status": "draft", "invoice_date": "2026-06-15", "invoice_no": "INV-1"})
    assert pb.update_purchase_bill("B1", bill_edits.PurchaseBillUpdateIn(notes="checked"), current_user=USER)["success"] is True
    with pytest.raises(HTTPException) as e:
        si.update_invoice("I1", invoice_edits.SalesInvoiceUpdateIn(notes="checked"), current_user=USER)
    assert e.value.status_code == 422 and "GSTR-1" in e.value.detail


def test_every_path_that_asks_the_narrower_question_is_on_the_list_with_its_box():
    found = _callers()
    assert set(found) == set(ONLY_IN_GSTR3B), {"not on the list": sorted(set(found) - set(ONLY_IN_GSTR3B)), "gone": sorted(set(ONLY_IN_GSTR3B) - set(found))}
    for (path, name), said in found.items():
        expected = {"not _amount(txn)[1]"} if name == "post" and path.endswith("bank_posting_service.py") else {"True"}
        assert set(said) == expected, (path, name, said)


@pytest.mark.parametrize("path", ["routers/sales_invoices.py", "routers/credit_notes.py", "routers/sales_debit_notes.py", "services/receipt_service.py", "services/advance_voucher_service.py",
                                  "services/manual_journal_service.py", "services/journal_posting_service.py", "services/voucher_import_service.py", "services/rcm_document_service.py",
                                  "services/fixed_asset_disposal_undo.py"])
def test_an_outward_document_a_journal_and_a_numbered_document_keep_the_wider_lock(path):
    text = seams.text(API / path)
    assert "assert_open(" in text and "only_in_gstr3b" not in text, path


def test_the_return_set_aside_is_the_one_the_filing_record_writes():
    assert lock._GSTR1 == filing.FILING_TYPE_GSTR1
