"""What an Input Service Distributor changes in the returns of the client's other registrations (POST-B-102: `services/isd_credit_service.py`).

THE TEXTS: Rule 60(7)(ii) for the month a GSTR-6 reaches, GSTN's GSTR-3B questions for Table 4(A)(4) ("on net basis (i.e., values can be positive or negative)"), Circular 170/02/2022-GST for
the ineligible part, Rule 39(1)(n)(ii) for what is taken back past nil, and CBIC Circular 260/06/2026-GST Sr. 5 and 6 for a Rule 54(1A) document.

THE RULES UNDER TEST
    * Table 4(A)(4) is the registration's ISD invoices less its credit notes, in the month whose GSTR-2B shows them, and never before the GSTR-6 is recorded as filed: that is named instead;
    * its ineligible part goes in 4(A)(4) and out again in 4(B)(1); credit taken back past what the month has is added to the tax payable;
    * Rule 36(4) is about suppliers' own statements and does not cut it; Table 6 may use it;
    * a document typed from a distributor kept elsewhere counts in the month it was typed for;
    * a Rule 54(1A) document is on its issuer's GSTR-1 and in its Table 3.1(a), is said to be no supply, and is in neither where it passes integrated tax: that one is named in both;
    * nothing of this is in the return of another registration, in a build for the whole client, or in the check of the books against the ledger;
    * the annual return's 6G is the year's Table 4(A)(4), and credit handed to a distributor is not Net ITC in a refund claim.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import services.gst_return_service as grs
import services.isd_records_service as records
from domain.gst import gstr9_builder as g9
from domain.gst import isd as rule
from services import gst_refund_service, isd_credit_service
from tests._isd_books import CLIENT, FIRM, ISD, JUNE, KA, MAY, MH, a_bill, a_client_with_a_distributor, a_suppliers_note, filed, issue, turned_over, used_by


@pytest.fixture
def db(monkeypatch):
    return a_client_with_a_distributor(monkeypatch)


def _3b(db, gstin, period=MAY):
    return grs.gstr3b_from_books(db, FIRM, CLIENT, period, gstin)


def _avl(answer, ty="ISD"):
    row = next(r for r in answer["payload"]["itc_elg"]["itc_avl"] if r["ty"] == ty)
    return {k: v for k, v in row.items() if k != "ty" and v}


def _said(answer):
    return " ".join(r.get("reason") or r.get("why") or r.get("note") or str(r) for r in answer["undeclarable_rows"])


def _sent(db, *, filed_on="2026-06-12", **bill):
    """One service of Karnataka's, distributed in May and filed."""
    a_bill(db, "b-1", inter=True, **bill)
    used_by(db, "b-1", KA)
    issue(db)
    if filed_on:
        filed(db, on=filed_on)


# ── Table 4(A)(4) ────────────────────────────────────────────────────────────

def test_the_credit_is_in_the_receiving_registrations_return_and_nobody_elses(db):
    _sent(db)
    ka = _3b(db, KA)
    assert _avl(ka) == {"iamt": 18_000} and ka["payload"]["itc_elg"]["itc_net"]["iamt"] == 18_000
    assert [d["document_no"] for d in ka["distributor"]["received"]] == ["ISD/26-27/0001"] and ka["distributor"]["waiting"] == []
    (said,) = ka["distributor"]["said"]
    assert said.startswith("₹18,000.00 came from an Input Service Distributor (ISD/26-27/0001), in Table 4(A)(4).") and "the input tax Rule 42 is worked on" in said
    mh = _3b(db, MH)
    assert _avl(mh) == {} and mh["distributor"]["said"] == [] and _avl(ka, "OTH") == {}, "and the distributor's own bill is in no registration's 4(A)(5)"


def test_credit_whose_gstr6_is_not_recorded_as_filed_is_named_and_not_taken(db):
    _sent(db, filed_on=None)
    ka = _3b(db, KA)
    assert _avl(ka) == {} and [d["document_no"] for d in ka["distributor"]["waiting"]] == ["ISD/26-27/0001"]
    assert "₹18,000.00 was distributed to this registration (ISD/26-27/0001) and the distributor's GSTR-6 is not recorded as filed, so it is not in this return." in _said(ka)


def test_a_gstr6_filed_after_the_thirteenth_reaches_the_next_months_return(db):
    _sent(db, filed_on="2026-06-14")
    assert _avl(_3b(db, KA)) == {} and _avl(_3b(db, KA, JUNE)) == {"iamt": 18_000}


def test_the_ineligible_part_comes_in_and_goes_out_again(db):
    _sent(db, blocked=True)
    ka = _3b(db, KA)["payload"]["itc_elg"]
    assert next(r for r in ka["itc_avl"] if r["ty"] == "ISD")["iamt"] == 18_000 and next(r for r in ka["itc_rev"] if r["ty"] == "RUL")["iamt"] == 18_000 and ka["itc_net"]["iamt"] == 0


def test_credit_taken_back_comes_off_the_months_other_credit_and_what_is_left_is_owed(db):
    _sent(db)
    a_suppliers_note(db, "n-1", bill="b-1", day="2026-06-05", inter=True, rupees=50_000)
    issue(db, JUNE, "2026-06-30")
    filed(db, JUNE, "2026-07-10")
    alone = _3b(db, KA, JUNE)
    assert _avl(alone) == {"iamt": -9_000} and alone["distributor"]["owed_paise"] == 9_000_00
    assert [s.split(" an Input")[0].split(" more")[0] for s in alone["distributor"]["said"]] == ["₹9,000.00 was taken back by", "The distributor took back ₹9,000.00"]
    a_bill(db, "b-own", under=KA, day="2026-06-08", inter=True, rupees=30_000)
    with_some = _3b(db, KA, JUNE)
    assert with_some["distributor"]["owed_paise"] == 3_600_00, "the month's own ₹5,400 of credit bears it first, and Rule 39(1)(n)(ii) adds the rest to the tax payable"
    assert with_some["payload"]["itc_elg"]["itc_net"]["iamt"] == -3_600


def test_rule_36_4_does_not_cut_what_a_distributor_sent(db):
    _sent(db)
    a_bill(db, "b-own", under=KA, inter=True, rupees=10_000)
    db.seed("gstr2a_records", {"firm_id": FIRM, "client_id": CLIENT, "period": MAY, "gstin": KA, "recipient_gstin": KA, "supplier_gstin": "27CCCCC2222C1Z8", "invoice_number": "X-1",
                               "invoice_date": "2026-05-10", "taxable_amount_paise": 1_000_00, "igst_paise": 180_00, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0, "itc_available": True})
    ka = _3b(db, KA)
    assert _avl(ka) == {"iamt": 18_000}, "it is furnished in a GSTR-6, not under section 37"


def test_a_document_from_a_distributor_kept_elsewhere_counts_in_the_month_it_was_typed_for(db):
    from tests.e2e_harness import FakeDB
    assert isinstance(db, FakeDB)
    db._tables["client_gst_registrations"] = [r for r in db.rows("client_gst_registrations") if r["gstin"] != ISD]
    typed = dict(isd_gstin=ISD, kind="invoice", document_no="hq/77", document_date="2026-05-30", eligible=rule.Credit(igst=500_00), ineligible=rule.Credit(igst=20_00), by="U-1")
    made = records.record_a_received_isd_document(db, FIRM, CLIENT, KA, period=JUNE, **typed)
    assert made["document_no"] == "HQ/77" and _avl(_3b(db, KA)) == {} and _avl(_3b(db, KA, JUNE)) == {"iamt": 520}
    listed = records.isd_documents_received(db, FIRM, CLIENT, KA)["documents"]
    assert [(d["document_no"], d["typed"], d["taken_in"], d["eligible_paise"], d["ineligible_paise"]) for d in listed] == [("HQ/77", True, "June 2026", 500_00, 20_00)]
    records.take_back_a_received_isd_document(db, FIRM, CLIENT, made["id"], "U-1")
    assert _avl(_3b(db, KA, JUNE)) == {} and records.isd_documents_received(db, FIRM, CLIENT, KA)["documents"] == []


@pytest.mark.parametrize("change, said", [
    ({"isd_gstin": "27CCCCC2222C1Z8"}, "A distributor shares the PAN"), ({"isd_gstin": "27AAAAA0000A2Z9"}, "check digit"), ({"document_date": "2026-10-09"}, "has not come"),
    ({"eligible": rule.NIL}, "Enter the credit on the document."), ({"eligible": rule.Credit(cgst=1, sgst=1)}, "is integrated tax (Rule 39(1)(j))"),
    ({"period": "042026"}, "cannot be before the document")])
def test_what_is_typed_is_what_such_a_document_can_say(db, change, said):
    db._tables["client_gst_registrations"] = [r for r in db.rows("client_gst_registrations") if r["gstin"] != ISD]
    asked = {**dict(isd_gstin=ISD, kind="invoice", document_no="HQ/1", document_date="2026-05-30", period=MAY, eligible=rule.Credit(igst=1), ineligible=rule.NIL, by=None), **change}
    with pytest.raises(HTTPException) as e:
        records.record_a_received_isd_document(db, FIRM, CLIENT, KA, **asked)
    assert said in e.value.detail


def test_a_distributor_kept_here_sends_its_own_documents_and_none_is_typed_for_it(db):
    with pytest.raises(HTTPException) as e:
        records.record_a_received_isd_document(db, FIRM, CLIENT, KA, isd_gstin=ISD, kind="invoice", document_no="A", document_date="2026-05-30", period=MAY, eligible=rule.Credit(igst=1),
                                               ineligible=rule.NIL, by=None)
    assert e.value.status_code == 409 and "are not typed" in e.value.detail


def test_a_month_whose_gstr3b_is_filed_takes_no_document_typed_afterwards(db):
    db._tables["client_gst_registrations"] = [r for r in db.rows("client_gst_registrations") if r["gstin"] != ISD]
    db.seed("filings", {"firm_id": FIRM, "client_id": CLIENT, "filing_type": "GSTR3B", "period_start": "2026-05-01", "period_end": "2026-05-31", "status": "filed", "filed_date": "2026-06-20"})
    with pytest.raises(HTTPException) as e:
        records.record_a_received_isd_document(db, FIRM, CLIENT, KA, isd_gstin=ISD, kind="invoice", document_no="A", document_date="2026-05-30", period=MAY, eligible=rule.Credit(igst=1),
                                               ineligible=rule.NIL, by=None)
    assert e.value.detail.endswith("If its credit was not in that return, choose the month whose return takes it.")


# ── A Rule 54(1A) document in its issuer's returns ───────────────────────────

def _handed_over(db, *, inter=False):
    a_bill(db, "r-1", under=None, rcm=True, inter=inter)
    records.pass_credit_to_an_isd(db, FIRM, CLIENT, ISD, source_kind="bill", source_id="r-1", dated="2026-05-15", by=None)


def test_it_is_declared_in_the_gstr1_and_in_3_1a_and_said_to_be_no_supply(db):
    _handed_over(db)
    one, three = grs.gstr1_from_books(db, FIRM, CLIENT, MAY, MH), _3b(db, MH)
    inv = one["payload"]["b2b"][0]
    assert (inv["ctin"], inv["inv"][0]["inum"], inv["inv"][0]["pos"], inv["inv"][0]["itms"][0]["itm_det"]) == (
        ISD, "RCI/26-27/0001", "27", {"txval": 1_00_000.0, "rt": 18.0, "camt": 9_000.0, "samt": 9_000.0, "csamt": 0.0})
    assert (three["payload"]["sup_details"]["osup_det"]["camt"], three["payload"]["sup_details"]["osup_det"]["samt"]) == (9_000, 9_000)
    assert three["distributor"]["said"][-1] == ("RCI/26-27/0001 passes credit of ₹18,000.00 to the Input Service Distributor (Rule 54(1A)). It is declared so that the distributor receives it, "
                                                 "and is not a supply or turnover (CBIC Circular 260/06/2026-GST).")
    assert one["reconciliation"]["net_output_gst"]["books_paise"] == 0, "no ledger account holds that tax, so the check of the books against the ledger leaves it out"


def test_integrated_tax_passed_inside_one_state_is_named_in_both_returns_and_in_neither_figure(db):
    _handed_over(db, inter=True)
    one, three = grs.gstr1_from_books(db, FIRM, CLIENT, MAY, MH), _3b(db, MH)
    assert "b2b" not in one["payload"] and three["payload"]["sup_details"]["osup_det"]["txval"] == 0
    assert "RCI/26-27/0001 passes integrated tax of ₹18,000.00" in _said(three)
    assert [(g["kind"], g["withheld"]) for g in one["payload_gaps"] if "RCI/26-27/0001 passes integrated tax" in g["reason"]] == [("isd_integrated_tax", True)]


def test_another_registration_and_a_build_for_the_whole_client_carry_none_of_it(db):
    _handed_over(db)
    _sent(db)
    ka = _3b(db, KA)
    assert ka["payload"]["sup_details"]["osup_det"]["txval"] == 0 and not any("Rule 54(1A)" in s for s in ka["distributor"]["said"])
    assert isd_credit_service.credit_passed_on(db, FIRM, CLIENT, "2026-05-01", "2026-05-31") == isd_credit_service.PassedOn(), "no scope is a build for the client as a whole"
    assert isd_credit_service.credit_from_distributors(db, FIRM, CLIENT, [MAY], "2026-05-31") == isd_credit_service.DistributedToUs()


# ── The annual return and a refund ───────────────────────────────────────────

def test_the_annual_returns_6g_is_the_years_table_4a4(db):
    _sent(db)
    a_suppliers_note(db, "n-1", bill="b-1", day="2026-06-05", inter=True, rupees=50_000)
    issue(db, JUNE, "2026-06-30")
    filed(db, JUNE, "2026-07-10")
    months = [g9.MonthlyReturn(period=p, gstr1_status="submitted", gstr1_payload={}, gstr3b_status="submitted", gstr3b_row={"payload_json": _3b(db, KA, p)["payload"]}) for p in (MAY, JUNE)]
    answer = g9.build_gstr9(financial_year="2026-27", gstin=KA, months=months, reversals=[])
    rows = {r["code"]: r for r in answer.as_dict()["tables"]["6"]}
    assert tuple(rows[code]["igst_paise"] for code in ("6G", "6I", "6O")) == (9_000_00, 9_000_00, 9_000_00), "18,000 came in May and 9,000 went back in June"
    assert not any("ISD" in g or "Distributor" in g for g in answer.as_dict()["gaps"])


def test_credit_handed_to_a_distributor_is_not_net_itc_in_a_refund(db):
    _handed_over(db)
    db.seed("gstr3b_returns", {"firm_id": FIRM, "client_id": CLIENT, "period": MAY, "gstin": MH, "status": "submitted", "payload_json": {
        "itc_elg": {"itc_net": {"iamt": 0, "camt": 10_000, "samt": 10_000, "csamt": 0}}, "sup_details": {"osup_zero": {"txval": 1_000}}}})
    with gst_refund_service.gst_registration_scope.for_gstin(db, FIRM, CLIENT, MH) as registration:
        assert gst_refund_service._handed_to_a_distributor(db, FIRM, CLIENT, [MAY], registration) == {"igst": 0, "cgst": 9_000_00, "sgst": 9_000_00, "cess": 0}
        assert gst_refund_service._handed_to_a_distributor(db, FIRM, CLIENT, [JUNE], registration) == {"igst": 0, "cgst": 0, "sgst": 0, "cess": 0}, "by the month its GSTR-3B took it"


def test_turnover_is_what_the_recipients_say(db):
    turned_over(db, MH=1)
    assert db.rows("isd_recipient_years")[0]["turnover_paise"] == 100
