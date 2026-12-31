"""A month furnished through the Invoice Furnishing Facility is recorded, and the quarter's GSTR-1 file leaves its documents out (POST-A-850).

CGST Rule 59(3): those details "shall not be furnished in FORM GSTR-1 for the said quarter". WHAT IS HELD: the file leaves out exactly the documents the
CA recorded, by kind and number; the return kept here, its Tables 12 and 13 and what the GSTR-3B is tied to stay the whole quarter's; a document changed
or taken off the books since is named with the table that corrects it; a month is recorded once, for a day it could have been used, with documents the
books hold; and a record taken back puts the documents back in the file.
"""
from __future__ import annotations

import copy
from datetime import date

import pytest
from fastapi import HTTPException

import routers.gst as gst_router
from services.gst_from_books import books_returns
import routers.gst_iff as router
import services.gst_iff_service as svc
import services.gst_return_service as grs
from domain.gst import iff_furnished as rule
from tests.test_gst_return_reconciliation import CALLER, FIRM, GSTIN, _issue_invoice, _setup
from tests import seams

CLI = "CLI"
APRIL, MAY, JUNE = "042025", "052025", "062025"


# ── The rule, on a payload ──────────────────────────────────────────────────

def _inv(number, taxable, igst=0, **kw):
    return {"inum": number, "idt": "10-04-2025", "val": taxable + igst, "pos": "29",
            "itms": [{"num": 1, "itm_det": {"txval": taxable, "rt": 18, "iamt": igst}}], **kw}


def _quarter() -> dict:
    return {"gstin": GSTIN, "fp": JUNE, "b2b": [{"ctin": "A", "inv": [_inv("1", 100.5, 18.09), _inv("2", 200)]}, {"ctin": "B", "inv": [_inv("3", 300)]}],
            "cdnr": [{"ctin": "A", "nt": [{"ntty": "C", "nt_num": "1", "nt_dt": "11-04-2025", "val": 50}, {"ntty": "D", "nt_num": "1", "val": 60}]}],
            "b2ba": [{"ctin": "A", "inv": [{"oinum": "9", **_inv("9", 70)}]}], "hsn": {"data": ["whole"]}, "doc_issue": {"doc_det": ["whole"]}, "b2cs": ["b2cs"]}


def _month(payload, *keys, period=APRIL):
    return rule.FurnishedMonth(period, "2025-05-11", [d for d in rule.documents(payload) if d["key"] in keys])


def test_the_file_leaves_out_exactly_what_was_furnished_and_keeps_every_other_table_whole():
    whole = _quarter()
    cut = rule.without_furnished(whole, [_month(whole, "b2b||1", "cdnr|C|1", "b2ba||9")])
    assert whole == _quarter(), "the quarter's own return is not changed"
    assert [[i["inum"] for i in g["inv"]] for g in cut.payload["b2b"]] == [["2"], ["3"]]
    assert cut.payload["cdnr"] == [{"ctin": "A", "nt": [{"ntty": "D", "nt_num": "1", "val": 60}]}], "a debit note of the same number is another document"
    assert "b2ba" not in cut.payload, "a table with nothing left is not sent empty"
    for table in ("hsn", "doc_issue", "b2cs", "fp"):
        assert cut.payload[table] == whole[table]
    assert [d["key"] for d in cut.left_out] == ["b2b||1", "cdnr|C|1", "b2ba||9"] and cut.changed == []
    assert cut.amounts_left_out == {"taxable": 10050, "igst": 1809, "cgst": 0, "sgst": 0}, "the invoice alone: a note and an amendment are not in the totals"


def test_a_customer_with_nothing_left_leaves_the_table():
    whole = _quarter()
    assert [g["ctin"] for g in rule.without_furnished(whole, [_month(whole, "b2b||3")]).payload["b2b"]] == ["A"]


@pytest.mark.parametrize("change,words", [
    (lambda p: p["b2b"][0]["inv"][0].update(val=999), "has been changed in the books since"),
    (lambda p: p["b2b"][0].update(ctin="C"), "to A and is now to C"),
])
def test_a_document_changed_since_is_left_out_and_named_with_the_table_that_corrects_it(change, words):
    then, now = _quarter(), _quarter()
    change(now)
    cut = rule.without_furnished(now, [_month(then, "b2b||1")])
    assert [d["number"] for d in cut.left_out] == ["1"] and "1" not in [i["inum"] for g in cut.payload["b2b"] for i in g["inv"]]
    assert len(cut.changed) == 1 and words in cut.changed[0]["reason"] and "Table 9A" in cut.changed[0]["reason"]


def test_a_document_no_longer_among_the_registered_ones_is_named_and_nothing_is_taken_out_for_it():
    then, now = _quarter(), _quarter()
    now["cdnr"][0]["nt"].pop(0)
    cut = rule.without_furnished(now, [_month(then, "cdnr|C|1")])
    assert cut.payload == now and cut.left_out == [] and "Table 9C" in cut.changed[0]["reason"]


def test_a_document_recorded_in_both_months_is_taken_out_once():
    whole = _quarter()
    cut = rule.without_furnished(whole, [_month(whole, "b2b||1"), _month(whole, "b2b||1", period=MAY)])
    assert len(cut.left_out) == 1 and cut.amounts_left_out["taxable"] == 10050


# ── Through the routes, on a quarterly client's books ───────────────────────

@pytest.fixture()
def books(monkeypatch):
    db = _setup(monkeypatch)
    for row in db.rows("clients"):
        row["gst_filing_frequency"] = "quarterly"
    monkeypatch.setattr(router, "_db", lambda: db)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
    monkeypatch.setattr(router, "assert_client_access", lambda *a, **k: None)
    seams.put(monkeypatch, "gst", "assert_client_access", lambda *a, **k: None)
    monkeypatch.setattr(router, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(svc, "ist_today", lambda: date(2025, 7, 5))
    _issue_invoice(db, "INV-APR", taxable=10_000_00, cgst=900_00, sgst=900_00, date="2025-04-10")
    _issue_invoice(db, "INV-APR-2", taxable=2_000_00, cgst=180_00, sgst=180_00, date="2025-04-20")
    _issue_invoice(db, "INV-JUN", taxable=5_000_00, cgst=450_00, sgst=450_00, date="2025-06-10")
    return db


def _april(db):
    return svc.month(db, FIRM, CLI, APRIL, GSTIN)


def _record(db, keys=None, **kw):
    return router.record_furnished(router.IffFurnishedIn(**{**dict(client_id=CLI, period=APRIL, furnished_on=date(2025, 5, 11), arn=" AA27 ",
                                                                   documents=keys or [d["key"] for d in _april(db)["documents"]]), **kw}), CALLER)


def _quarterly(include_amendments=False):
    return gst_router.gstr1_from_books_endpoint(books_returns.GSTR1FromBooksRequest(
        client_id=CLI, period=APRIL, filing_frequency="quarterly", include_amendments=include_amendments), CALLER)["data"]


def _numbers(payload):
    return sorted(i["inum"] for g in payload.get("b2b", []) for i in g["inv"])


def test_before_anything_is_recorded_the_file_is_the_whole_quarter(books):
    out = _quarterly()
    assert out["file_payload"] == out["payload"] and out["iff_furnished"] is None
    assert _numbers(out["file_payload"]) == ["INV-APR", "INV-APR-2", "INV-JUN"]


@pytest.mark.parametrize("include_amendments", [False, True])
def test_a_recorded_month_leaves_the_file_and_stays_in_the_quarters_return(books, include_amendments):
    made = _record(books)["data"]["furnished"]
    assert (made["document_count"], made["arn"], made["notice"]) == (2, "AA27", None)
    out = _quarterly(include_amendments)
    assert _numbers(out["file_payload"]) == ["INV-JUN"] and _numbers(out["payload"]) == ["INV-APR", "INV-APR-2", "INV-JUN"]
    others = set(out["payload"]) - {"b2b"}
    assert "doc_issue" in others and {k: out["file_payload"][k] for k in others} == {k: out["payload"][k] for k in others}
    told = out["iff_furnished"]
    assert (told["taxable_left_out_paise"], told["tax_left_out_paise"]) == (12_000_00, 2_160_00)
    assert (told["taxable_in_file_paise"], told["tax_in_file_paise"]) == (5_000_00, 900_00)
    assert out["taxable_total_paise"] == 17_000_00, "the quarter's own total is what the GSTR-3B is filled from"


def test_the_amendments_tab_downloads_the_same_file(books):
    _record(books)
    out = gst_router.gstr1_with_amendments_endpoint(books_returns.FromBooksRequest(client_id=CLI, period=APRIL, filing_frequency="quarterly"), CALLER)["data"]
    assert _numbers(out["file_payload"]) == ["INV-JUN"] and out["iff_furnished"]["months"][0]["period"] == APRIL


def test_a_document_the_ca_did_not_furnish_stays_in_the_file(books):
    one = [d["key"] for d in _april(books)["documents"] if d["number"] == "INV-APR"]
    _record(books, one)
    assert _numbers(_quarterly()["file_payload"]) == ["INV-APR-2", "INV-JUN"]


def test_a_month_is_recorded_once_and_taking_it_back_puts_its_documents_back(books):
    record_id = _record(books)["data"]["furnished"]["id"]
    assert _april(books)["furnished"]["id"] == record_id
    with pytest.raises(HTTPException) as again:
        _record(books)
    assert again.value.status_code == 409
    assert router.take_back_furnished(record_id, router.IffTakeBackIn(reason="the wrong client"), CALLER)["success"] is True
    assert _numbers(_quarterly()["file_payload"]) == ["INV-APR", "INV-APR-2", "INV-JUN"] and _april(books)["furnished"] is None
    kept = books.rows("gst_iff_furnished")
    assert len(kept) == 1 and kept[0]["retraction_reason"] == "the wrong client"
    with pytest.raises(HTTPException) as twice:
        router.take_back_furnished(record_id, router.IffTakeBackIn(reason="again"), CALLER)
    assert twice.value.status_code == 409
    with pytest.raises(HTTPException) as unknown:
        router.take_back_furnished("not-a-record", router.IffTakeBackIn(reason="again"), CALLER)
    assert unknown.value.status_code == 404
    _record(books)


@pytest.mark.parametrize("change,status,words", [
    (dict(furnished_on=date(2025, 4, 30)), 422, "opens on the 1st of the next month"),
    (dict(furnished_on=date(2025, 7, 6)), 422, "cannot be in the future"),
    (dict(period=JUNE, furnished_on=date(2025, 7, 5)), 422, "third month of a quarter"),
    (dict(documents=["b2b||NOT-HERE"]), 409, "no longer in this month's facility"),
])
def test_a_record_the_facility_could_not_have_made_is_refused(books, change, status, words):
    with pytest.raises(HTTPException) as e:
        _record(books, **change) if "documents" not in change else _record(books, change["documents"])
    assert e.value.status_code == status and words in e.value.detail and not books.rows("gst_iff_furnished")


def test_a_day_after_the_thirteenth_is_kept_and_questioned(books):
    assert "closes on 13 May 2025" in _record(books, furnished_on=date(2025, 5, 14))["data"]["furnished"]["notice"]
    december = svc._late_notice("012026", date(2026, 2, 14)), svc._late_notice("012026", date(2026, 2, 13))
    assert "13 February 2026" in december[0] and december[1] is None


def test_another_registration_and_a_monthly_filer_are_untouched(books):
    _record(books)
    books.rows("gst_iff_furnished")[0]["gstin"] = "29AAAAA0000A1Z0"
    assert _quarterly()["iff_furnished"] is None
    monthly = gst_router.gstr1_from_books_endpoint(books_returns.GSTR1FromBooksRequest(
        client_id=CLI, period=APRIL, filing_frequency="monthly", include_amendments=False), CALLER)["data"]
    assert monthly["iff_furnished"] is None and monthly["file_payload"] == monthly["payload"]


def test_the_two_tables_are_read_with_the_servers_own_client(books, monkeypatch):
    """The signed-in role holds nothing on either (migration 911), and the return is built with the caller's client."""
    from core import db_provider
    from services import gst_portal_statement_service as statements

    class Refused:
        def __getattr__(self, name):
            raise AssertionError("read with the caller's own client")

    monkeypatch.setattr(db_provider, "privileged_for", lambda db: books)
    assert svc.live(Refused(), FIRM, CLI, GSTIN, [APRIL]) == []
    assert not any(b.known or b.source == "unreadable" for b in statements.balances(Refused(), FIRM, CLI, GSTIN, "2025-04-01").values())


def test_what_is_recorded_is_the_line_that_was_furnished(books):
    _record(books)
    line = next(d for d in books.rows("gst_iff_furnished")[0]["documents"] if d["number"] == "INV-APR")
    built = grs.iff_from_books(books, FIRM, CLI, APRIL, GSTIN)
    assert line["node"] == next(i for g in built["payload"]["b2b"] for i in g["inv"] if i["inum"] == "INV-APR")
    changed = copy.deepcopy(line)
    changed["node"]["val"] = 1
    assert rule.without_furnished(_quarterly()["payload"], [rule.FurnishedMonth(APRIL, "", [changed])]).changed
