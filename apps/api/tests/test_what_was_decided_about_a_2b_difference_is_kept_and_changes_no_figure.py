"""A decision about a GSTR-2B difference is recorded on the figures it was made on, and changes none of them (POST-B-096, migration 972).

THE RULES UNDER TEST
    * the differences are worked from the stored documents and the books as they are now, a bill nobody filed among them;
    * what is written about a row is the server's reading of it, never the request's; a row that has gone is refused and nothing is written for the others;
    * a decision answers the row only while the row reads the same; a note adds to a decision and does not undo one;
    * a decision on a bill still shows once the supplier's document arrives, and one on a row that is settled is listed apart;
    * accepting needs a reason, and permission to approve GST returns;
    * the reconciliation, its credit figures and the bills are what they were before the decision.
"""
from __future__ import annotations

import copy

import pytest
from fastapi import HTTPException

import routers.gst_variance_reviews as routes
import services.gst_2b_reconciliation_service as recon
import services.gst_2b_variance_service as service
from domain.gst import variance_review as rule
from domain.gst.itc_matching import BookBill, PortalDocument, reconcile
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT, PERIOD = "FIRM-VR", "CLI-VR", "062025"
MAIN, KA, SUPPLIER = "27AAAAA0000A1Z2", "29AAAAA0000A1Z5", "27AAACB1234B1ZM"
CA = {"id": "U1", "auth_user_id": "AUTH-1", "email": "ca@t.in", "firm_id": FIRM, "role": "Partner", "permission_overrides": None}


def _bill(no, tax=9_000, gstin=None, taxable=100_000):
    return {"firm_id": FIRM, "client_id": CLIENT, "vendor_id": "VEND", "registration_gstin": gstin, "bill_no": no, "bill_date": "2025-06-10", "status": "received",
            "taxable_amount_paise": taxable, "cgst_paise": tax, "sgst_paise": tax, "igst_paise": 0, "is_opening": False, "deleted_at": None}


def _raw(recipient, *documents):
    return {"data": {"gstin": recipient, "rtnprd": PERIOD, "gendt": "14-07-2025", "docdata": {"b2b": [
        {"ctin": SUPPLIER, "trdnm": "Supplier", "supfildt": "10-07-2025", "inv": [
            {"inum": no, "dt": "10-06-2025", "val": 1180.0, "itcavl": "Y", "items": [{"num": 1, "rt": 18.0, "txval": 1000.0, "cgst": tax, "sgst": tax, "igst": 0}]}
            for no, tax in documents]}]}}}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [recon, service])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": MAIN, "state_code": "27"})
    d.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": CLIENT, "gstin": KA, "state_code": "29", "registration_type": "regular", "filing_frequency": "monthly",
                                        "deleted_at": None})
    d.seed("vendors", {"id": "VEND", "firm_id": FIRM, "client_id": CLIENT, "name": "Supplier", "gstin": SUPPLIER})
    d.seed("users", {"id": "U1", "firm_id": FIRM, "full_name": "Meera Rao", "email": "ca@t.in"})
    for no in ("AGREES", "DIFFERS", "UNFILED"):
        d.seed("purchase_bills", _bill(no))
    recon.reconcile_2b(d, firm_id=FIRM, client_id=CLIENT, period=PERIOD, raw=_raw(MAIN, ("AGREES", 90.0), ("DIFFERS", 80.0), ("NO-BILL", 90.0)))
    return d


def _list(db, gstin=None):
    return service.differences(db, FIRM, CLIENT, PERIOD, gstin)


def _by_number(out):
    return {r["document_number"]: r for r in out["rows"]}


def _decide(db, numbers, decision="accepted", note="Checked with the supplier", gstin=None):
    keys = [_by_number(_list(db, gstin))[n]["key"] for n in numbers]
    return service.record(db, FIRM, CLIENT, PERIOD, gstin, keys=keys, decision=decision, note=note, by="U1")


def test_the_list_holds_the_three_kinds_of_difference_and_not_what_agrees(db):
    out = _list(db)
    assert {n: r["status"] for n, r in _by_number(out).items()} == {"DIFFERS": "amount_mismatch", "UNFILED": "missing_in_2b", "NO-BILL": "missing_in_books"}
    assert out["counts"] == {"differences": 3, "signed_off": 0, "decided": 0, "open": 3}
    assert [abs(r["difference_paise"]) for r in out["rows"]] == [18_000, 18_000, 2_000], "the largest first"
    assert out["books_moved_note"] is None and out["gstin"] == MAIN


def test_a_decision_is_kept_with_the_figures_the_server_read_and_who_made_it(db):
    out = _decide(db, ["DIFFERS"], note="  Rounding on their side, agreed by phone ")
    row = _by_number(out)["DIFFERS"]
    assert (row["decision"], row["signed_off"], out["counts"]["signed_off"]) == ("accepted", True, 1)
    said = row["history"][0]
    assert (said["decided_by_name"], said["note"], said["figures_unchanged"]) == ("Meera Rao", "Rounding on their side, agreed by phone", True)
    stored = db.rows("gstr2b_variance_reviews")[0]
    assert (stored["book_tax_paise"], stored["portal_tax_paise"], stored["registration_gstin"], stored["decided_by"]) == (18_000, 16_000, MAIN, "U1")
    assert (stored["supplier_gstin"], stored["document_number"], stored["section"], stored["document_type"]) == (SUPPLIER, "DIFFERS", "b2b", "invoice")


def test_nothing_but_the_log_changes(db):
    before = {t: copy.deepcopy(db.rows(t)) for t in ("gstr2a_records", "gstr2b_reconciliations", "purchase_bills", "journal_entries")}
    _decide(db, ["DIFFERS", "UNFILED", "NO-BILL"])
    assert {t: db.rows(t) for t in before} == before
    assert len(db.rows("gstr2b_variance_reviews")) == 3


def test_a_row_that_has_gone_is_refused_and_nothing_is_written_for_the_others(db):
    good = _by_number(_list(db))["DIFFERS"]["key"]
    with pytest.raises(HTTPException) as e:
        service.record(db, FIRM, CLIENT, PERIOD, None, keys=[good, "bill|never"], decision="with_supplier", note=None, by="U1")
    assert e.value.status_code == 409 and e.value.detail == service.GONE
    agrees = "|".join(("document", "b2b", "invoice", SUPPLIER, "AGREES"))
    with pytest.raises(HTTPException):
        service.record(db, FIRM, CLIENT, PERIOD, None, keys=[agrees], decision="with_supplier", note=None, by="U1")
    assert db.rows("gstr2b_variance_reviews") == []


def test_the_same_row_named_twice_is_one_decision(db):
    key = _by_number(_list(db))["DIFFERS"]["key"]
    service.record(db, FIRM, CLIENT, PERIOD, None, keys=[key, key], decision="correct_the_books", note=None, by="U1")
    assert len(db.rows("gstr2b_variance_reviews")) == 1


@pytest.mark.parametrize("decision", ["accepted", "note"])
def test_a_reason_is_asked_for_where_the_note_is_all_a_reader_has(db, decision):
    for note in (None, "", "   "):
        with pytest.raises(HTTPException) as e:
            _decide(db, ["DIFFERS"], decision=decision, note=note)
        assert e.value.status_code == 422 and e.value.detail == rule.NEEDS_A_REASON
    assert db.rows("gstr2b_variance_reviews") == []


def test_a_month_never_reconciled_has_nothing_to_decide_on(db):
    out = service.differences(db, FIRM, CLIENT, "052025", None)
    assert (out["reconciled"], out["rows"]) == (False, [])
    with pytest.raises(HTTPException) as e:
        service.record(db, FIRM, CLIENT, "052025", None, keys=["bill|x"], decision="with_supplier", note=None, by="U1")
    assert e.value.detail == service.NOT_RECONCILED


def test_a_corrected_bill_opens_the_row_again_and_keeps_what_was_said(db):
    _decide(db, ["DIFFERS"])
    next(b for b in db.rows("purchase_bills") if b["bill_no"] == "DIFFERS")["cgst_paise"] = 8_500
    out = _list(db)
    row = _by_number(out)["DIFFERS"]
    assert (row["decision"], row["signed_off"]) == (None, False), "it was accepted at Rs 180 and reads Rs 175"
    assert row["history"][0]["figures_unchanged"] is False and out["counts"]["open"] == 3


def test_a_row_settled_in_the_books_is_listed_apart_and_the_page_says_the_credit_follows_the_upload(db):
    _decide(db, ["DIFFERS"], decision="correct_the_books", note=None)
    bill = next(b for b in db.rows("purchase_bills") if b["bill_no"] == "DIFFERS")
    bill.update(cgst_paise=8_000, sgst_paise=8_000)
    out = _list(db)
    assert "DIFFERS" not in _by_number(out)
    assert [(s["document_number"], s["label"], s["figures_unchanged"]) for s in out["settled"]] == [("DIFFERS", "Books to be corrected", None)]
    assert out["books_moved_note"].startswith("One document reads differently") and "upload the file again" in out["books_moved_note"]


def test_a_note_adds_to_a_decision_and_a_later_decision_replaces_it(db):
    _decide(db, ["UNFILED"], decision="with_supplier", note=None)
    row = _by_number(_decide(db, ["UNFILED"], decision="note", note="Called on Monday"))["UNFILED"]
    assert (row["decision"], [h["decision"] for h in row["history"]].count("note")) == ("with_supplier", 1)
    db.rows("gstr2b_variance_reviews")[0]["decided_at"] = "2025-07-15T00:00:00+00:00"
    db.rows("gstr2b_variance_reviews")[1]["decided_at"] = "2025-07-16T00:00:00+00:00"
    _decide(db, ["UNFILED"])
    db.rows("gstr2b_variance_reviews")[2]["decided_at"] = "2025-07-17T00:00:00+00:00"
    row = _by_number(_list(db))["UNFILED"]
    assert (row["decision"], [h["decision"] for h in row["history"]]) == ("accepted", ["accepted", "note", "with_supplier"])


def test_a_decision_on_an_unfiled_bill_follows_it_when_the_supplier_files_other_figures(db):
    _decide(db, ["UNFILED"], decision="with_supplier", note="Asked them to file")
    recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD, raw=_raw(MAIN, ("AGREES", 90.0), ("DIFFERS", 80.0), ("UNFILED", 70.0)))
    row = _by_number(_list(db))["UNFILED"]
    assert (row["status"], row["decision"]) == ("amount_mismatch", None)
    assert [h["note"] for h in row["history"]] == ["Asked them to file"]


def test_each_registration_has_its_own_differences_and_its_own_log(db):
    db.seed("purchase_bills", _bill("KA-1", gstin=KA))
    recon.reconcile_2b(db, firm_id=FIRM, client_id=CLIENT, period=PERIOD, raw=_raw(KA, ("KA-2", 90.0)))
    assert set(_by_number(_list(db, KA))) == {"KA-1", "KA-2"}
    _decide(db, ["KA-1"], decision="with_supplier", note=None, gstin=KA)
    assert _list(db)["counts"]["decided"] == 0 and _list(db, KA)["counts"]["decided"] == 1
    assert [(m["period"], m["gstin"]) for m in service.reconciled_months(db, FIRM, CLIENT)] == [(PERIOD, KA), (PERIOD, MAIN)]


def test_a_credit_note_and_a_debit_note_of_one_number_keep_their_own_verdicts():
    """The stored row of each used to take the other's: the lookup that writes them left the kind of document out."""
    def doc(kind, tax):
        return PortalDocument(section="cdnr", document_type=kind, supplier_gstin=SUPPLIER, supplier_name="S", document_number="7", document_date=None, taxable_paise=tax * 10,
                              igst_paise=tax, cgst_paise=0, sgst_paise=0, cess_paise=0, itc_available="Y")
    rec = reconcile([], [doc("credit_note", -100), doc("debit_note", 300)])
    assert len({rule.key_of(m) for m in rec.matches}) == 2

    class Parsed:
        documents = [type("D", (), {**doc(k, t).__dict__, "taxable_value_paise": t * 10, "invoice_value_paise": 0, "itc_unavailable_reason_code": None,
                                    "itc_unavailable_reason": None, "supplier_filed_on": None, "is_amendment": False, "amends_document_number": None})()
                     for k, t in (("credit_note", -100), ("debit_note", 300))]
    rows = recon._record_rows(FIRM, CLIENT, PERIOD, Parsed, rec)
    assert [r["match_difference_paise"] for r in rows] == [100, -300]


def test_a_bill_with_no_number_is_still_a_row():
    b = BookBill("B9", "", "", None, 100, 9, 0, 0)
    assert rule.key_of(reconcile([b], []).matches[0]) == "bill|B9"


def _body(**over):
    return routes.VarianceDecisionIn(**{"client_id": CLIENT, "period": PERIOD, "keys": ["bill|1"], "decision": "accepted", "note": "Fine", **over})


def test_only_somebody_who_may_approve_a_gst_return_signs_a_difference_off(db, monkeypatch):
    monkeypatch.setattr(routes, "assert_client_access", lambda *a, **k: None)
    monkeypatch.setattr(routes, "_db", lambda: db)
    logged = []
    monkeypatch.setattr(routes, "log_event", lambda *a, **k: logged.append(k["new_data"]))
    key = _by_number(_list(db))["DIFFERS"]["key"]
    executive = {**CA, "role": "Executive"}
    with pytest.raises(HTTPException) as e:
        routes.decide(_body(keys=[key]), executive)
    assert e.value.status_code == 403 and e.value.detail == routes.SIGN_OFF_NEEDS_APPROVAL
    routes.decide(_body(keys=[key], decision="with_supplier", note=None), executive)
    db.rows("gstr2b_variance_reviews")[0]["decided_at"] = "2025-07-15T00:00:00+00:00"
    assert routes.decide(_body(keys=[key]), CA)["data"]["counts"]["signed_off"] == 1
    assert logged == [{"period": PERIOD, "decision": "with_supplier", "rows": 1}, {"period": PERIOD, "decision": "accepted", "rows": 1}]


def test_the_page_says_a_decision_moves_no_credit():
    assert "does not change the credit" in rule.EVIDENCE_ONLY
