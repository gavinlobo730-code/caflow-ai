"""The IMS worksheet (POST-B-092): a suggestion per supplier document of a reconciled GSTR-2B, read from the reconciliation.

THE RULES UNDER TEST
    * matched with credit available -> accept; matched with 2B saying not available -> pending, quoting 2B's reason;
    * an amount that differs -> pending, the difference named in rupees and which way;
    * not in the books -> pending, saying when to reject; a supplier's note -> pending;
    * nothing is ever suggested as a rejection by the worksheet itself;
    * rows by supplier and number, with the counts; the CSV is headed by what the worksheet is;
    * the routes ask the client's assignment, say whether there is a reconciliation to read, and the CSV refuses a month that
      has none; nothing in the module states a date, a deadline or a figure of the law, except the one rule read from its
      text on 24-12-2026: a credit note can be kept pending for one tax period only (GSTN's advisory of 23 September 2025).
"""
from __future__ import annotations

import inspect

import pytest
from fastapi import HTTPException

import routers.gst_workspace as G
from domain.gst import ims_worksheet as W

FIRM = "00000000-0000-4000-8000-0000000092f1"
CLIENT = "00000000-0000-4000-8000-0000000092c1"
PARTNER = {"id": "u1", "auth_user_id": "a1", "firm_id": FIRM, "role": "Partner", "email": "p@ims.in"}


def _rec(**over) -> dict:
    base = {"id": "r1", "supplier_gstin": "27AAACB1234C1Z5", "supplier_name": "Bharat Steel", "supplier_trade_name": "",
            "invoice_number": "INV-1", "invoice_date": "2026-11-03", "document_type": "invoice", "section": "b2b",
            "taxable_value_paise": 10_000_00, "igst_paise": 1_800_00, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0,
            "match_status": "matched", "match_difference_paise": 0, "itc_available": "Y", "itc_unavailable_reason": "",
            "purchase_bill_id": "b1"}
    base.update(over)
    return base


def test_a_matched_document_with_credit_available_is_suggested_for_acceptance():
    assert W.suggest(_rec()) == (W.ACCEPT, "The books hold this bill for the same tax.")


def test_a_matched_document_2b_says_carries_no_credit_is_kept_pending_with_2bs_own_reason():
    action, reason = W.suggest(_rec(itc_available="N", itc_unavailable_reason="POS and supplier state are same"))
    assert action == W.PENDING and "not available (POS and supplier state are same)" in reason


@pytest.mark.parametrize("diff, words", [(12_345_67, "The books carry ₹12,345.67 more tax"),
                                         (-1_00_000_00, "The supplier uploaded ₹1,00,000.00 more tax")])
def test_an_amount_that_differs_is_kept_pending_and_names_the_difference_and_which_way(diff, words):
    action, reason = W.suggest(_rec(match_status="amount_mismatch", match_difference_paise=diff))
    assert action == W.PENDING and reason.startswith(words)


def test_a_document_not_in_the_books_is_kept_pending_and_says_when_to_reject():
    action, reason = W.suggest(_rec(match_status="missing_in_books", purchase_bill_id=None))
    assert action == W.PENDING and "reject it on the portal if the client did not receive this supply" in reason


def test_a_suppliers_note_is_kept_pending():
    assert W.suggest(_rec(document_type="credit_note", section="cdnr"))[0] == W.PENDING
    assert W.suggest(_rec(section="cdnra"))[0] == W.PENDING


def test_the_worksheet_never_suggests_a_rejection_by_itself():
    statuses = ("matched", "amount_mismatch", "missing_in_books", "unmatched", "anything else")
    sheet = W.worksheet([_rec(id=s, match_status=s) for s in statuses] + [_rec(id="n", itc_available="N")])
    assert {r["suggestion"] for r in sheet["rows"]} <= {W.ACCEPT, W.PENDING}
    assert "reject" not in {r["suggestion"] for r in sheet["rows"]}


def test_rows_are_by_supplier_and_number_with_the_counts_and_the_tax():
    sheet = W.worksheet([_rec(id="2", supplier_name="Zeta", invoice_number="A"),
                         _rec(id="1", supplier_name="alpha", invoice_number="B", match_status="missing_in_books"),
                         _rec(id="3", supplier_name="Alpha", invoice_number="A", cgst_paise=900_00, sgst_paise=900_00,
                              igst_paise=0)])
    assert [r["record_id"] for r in sheet["rows"]] == ["3", "1", "2"]
    assert sheet["counts"] == {"accept": 2, "pending": 1} and sheet["document_count"] == 3
    assert sheet["rows"][0]["tax_paise"] == 1_800_00
    assert sheet["what_this_is"] == W.WHAT_THIS_IS and "does not act on IMS" in W.WHAT_THIS_IS


def test_the_csv_writes_rupees_for_a_person_and_the_suggestion_as_ims_names_it():
    rows = W.csv_rows(W.worksheet([_rec()]))
    assert rows[0] == list(W.CSV_COLUMNS)
    assert rows[1][5:8] == ["10,000.00", "1,800.00", "Accept"]


def test_the_route_asks_the_clients_assignment_and_says_there_is_nothing_reconciled_in_mock_mode(monkeypatch):
    asked = []
    monkeypatch.setattr(G, "assert_client_access", lambda user, cid, **k: asked.append(cid))
    monkeypatch.setattr(G, "_USE_MOCK", True)
    out = G.read_ims_worksheet(client_id=CLIENT, period="112026", gstin=None, current_user=PARTNER)["data"]
    assert asked == [CLIENT] and out["reconciled"] is False and out["rows"] == []
    with pytest.raises(HTTPException) as e:
        G.download_ims_worksheet(client_id=CLIENT, period="112026", gstin=None, current_user=PARTNER)
    assert e.value.status_code == 409 and "not been reconciled" in e.value.detail


def test_the_route_reads_the_stored_reconciliation_of_the_registration_asked_for(monkeypatch):
    seen = {}

    def read(db, **kw):
        seen.update(kw)
        return {"reconciled": True, "gstin": "27AAACB1234C1Z5", "reconciled_at": "2026-12-01T10:00:00+05:30",
                "records": [_rec(), _rec(id="r2", match_status="missing_in_books")]}

    monkeypatch.setattr(G, "assert_client_access", lambda user, cid, **k: None)
    monkeypatch.setattr(G, "_USE_MOCK", False)
    monkeypatch.setattr(G.gst_2b_reconciliation_service, "read_reconciliation", read)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: object())
    out = G.read_ims_worksheet(client_id=CLIENT, period="112026", gstin="27AAACB1234C1Z5", current_user=PARTNER)["data"]
    assert seen == {"firm_id": FIRM, "client_id": CLIENT, "period": "112026", "gstin": "27AAACB1234C1Z5"}
    assert out["reconciled"] is True and out["counts"] == {"accept": 1, "pending": 1}
    resp = G.download_ims_worksheet(client_id=CLIENT, period="112026", gstin="27AAACB1234C1Z5", current_user=PARTNER)
    text = resp.body.decode("utf-8-sig")
    assert text.splitlines()[0].strip('"') == W.WHAT_THIS_IS and "Pending" in text and "Accept" in text


def test_nothing_in_the_worksheet_states_a_date_a_deadline_or_a_figure_of_the_law():
    src = inspect.getsource(W).split('"""', 2)[-1]
    for word in ("timedelta", "deadline", "due", "14th", "date(", "Notification", "Rule "):
        assert word not in src, word


def test_a_credit_note_says_how_long_it_can_be_kept_pending_and_the_words_are_the_advisorys():
    """POST-A-732. The worksheet suggested "pending" for a supplier's credit note and did not say the portal keeps one
    pending for a single tax period."""
    from pathlib import Path
    advisory = " ".join((Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gstn-advisories"
                         / "advisory-624-ims-pending-for-one-tax-period-and-itc-reduction-2025-09-23.txt"
                         ).read_text(encoding="utf-8").split())
    assert "Dated Sep 23rd, 2025" in advisory
    assert ("Taxpayers can keep specified records pending for a limited time period. For monthly taxpayers, this period is one "
            "tax period (months), for quarterly taxpayers also it is one tax period (quarter) only.") in advisory
    assert "a. Credit notes, or upward amendment of Credit note" in advisory
    assert "one tax period only" in W.CREDIT_NOTE_PENDING_LIMIT and "23 September 2025" in W.CREDIT_NOTE_PENDING_LIMIT

    action, reason = W.suggest(_rec(document_type="credit_note", section="cdnr"))
    assert action == W.PENDING and reason.endswith(W.CREDIT_NOTE_PENDING_LIMIT)
    # An amended note the file does not call a debit note may be a credit note, so it is told too.
    assert W.suggest(_rec(section="cdnra"))[1].endswith(W.CREDIT_NOTE_PENDING_LIMIT)
    # The advisory names no such limit for a debit note.
    action, reason = W.suggest(_rec(document_type="debit_note", section="cdnr"))
    assert action == W.PENDING and W.CREDIT_NOTE_PENDING_LIMIT not in reason
    assert W.CREDIT_NOTE_PENDING_LIMIT not in W.suggest(_rec())[1]
