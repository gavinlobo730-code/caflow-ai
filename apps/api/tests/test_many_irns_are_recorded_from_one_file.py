"""
Many IRNs are recorded from one file, each on the document whose IRN it is (POST-B-117).

An IRN is a hash of the supplier's GSTIN, the financial year, the document type and the number, so a file's IRN is matched by working the
document's own out. The order the four are joined in is proved here against the portal's own sample, not assumed.
"""
from __future__ import annotations

import base64
import io
import json
from datetime import date
from pathlib import Path

import pytest

import domain.income_tax.einvoice_service as store
import services.irn_import_service as svc
from domain.gst import irn_import as rule
from tests.e2e_harness import FakeDB

SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/e-invoice"
FIRM, CLIENT, OTHER = "FIRM-1", "CLI-1", "CLI-2"
GSTIN = "27AAAAA0000A1ZU"


def _sample() -> dict:
    return json.loads((SOURCES / "sample-signed-invoice-decoded.json").read_text())


@pytest.fixture
def db(monkeypatch):
    x = FakeDB()
    for c, g in ((CLIENT, GSTIN), (OTHER, "29BBBBB1111B1ZN")):
        x.seed("clients", {"id": c, "firm_id": FIRM, "client_name": c, "legal_name": c, "gstin": g, "state_code": g[:2]})
    x.seed("client_sales_invoices", {"id": "I1", "firm_id": FIRM, "client_id": CLIENT, "invoice_no": "INV/26-27/001", "invoice_date": "2026-10-05",
                                     "status": "issued", "total_paise": 1_18_000_00, "is_opening": False, "deleted_at": None})
    x.seed("client_sales_invoices", {"id": "I2", "firm_id": FIRM, "client_id": CLIENT, "invoice_no": "INV/26-27/002", "invoice_date": "2026-10-06",
                                     "status": "draft", "total_paise": 59_000_00, "is_opening": False, "deleted_at": None})
    x.seed("client_sales_invoices", {"id": "O1", "firm_id": FIRM, "client_id": OTHER, "invoice_no": "INV/26-27/001", "invoice_date": "2026-10-05",
                                     "status": "issued", "total_paise": 1_18_000_00, "is_opening": False, "deleted_at": None})
    x.seed("credit_notes", {"id": "N1", "firm_id": FIRM, "client_id": CLIENT, "credit_note_no": "CN/001", "credit_note_date": "2026-10-07",
                            "status": "issued", "total_paise": 11_800_00, "deleted_at": None})
    monkeypatch.setattr(store, "_USE_MOCK", False)
    monkeypatch.setattr(store, "_writer", lambda: x)
    return x


def _irn(number="INV/26-27/001", day="2026-10-05", kind="invoice", gstin=GSTIN) -> str:
    return rule.irn_of(gstin, day, rule.DOCUMENT_TYPES[kind], number)


def _qr(value) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"data": json.dumps({"TotInvVal": value})}).encode()).decode().rstrip("=")
    return f"aaa.{body}.bbb"


def _row(irn, **kw) -> dict:
    return {"Irn": irn, "AckNo": 112010000011474, "AckDt": "2026-10-08 12:55:00", "Status": "ACT", **kw}


def _read(rows) -> list:
    return rule.read_file("result.json", json.dumps(rows).encode()).rows


def _states(db, rows, client=CLIENT) -> list:
    return [r["state"] for r in svc.preview(db, FIRM, client, _read(rows))]


def test_the_order_of_the_four_parts_is_the_portals_own_sample():
    s = _sample()
    d, m, y = s["DocDtls"]["Dt"].split("/")
    assert rule.irn_of(s["SellerDtls"]["Gstin"], f"{y}-{m}-{d}", s["DocDtls"]["Typ"], s["DocDtls"]["No"]) == s["Irn"]


def test_an_irn_is_matched_to_the_document_it_was_made_for(db):
    out = svc.preview(db, FIRM, CLIENT, _read([_row(_irn()), _row(_irn("CN/001", "2026-10-07", "credit_note"))]))
    assert [(r["state"], r["document"]["kind"], r["document"]["number"]) for r in out] == [
        ("ready", "invoice", "INV/26-27/001"), ("ready", "credit_note", "CN/001")]
    assert db.rows("einvoice_records") == [], "a preview stores nothing"


def test_the_same_number_on_another_client_is_not_this_clients(db):
    theirs = _irn(gstin="29BBBBB1111B1ZN")
    assert _states(db, [_row(theirs)]) == ["no_document"]
    assert _states(db, [_row(theirs)], client=OTHER) == ["ready"]


def test_a_document_of_another_year_with_the_same_number_does_not_match(db):
    assert _states(db, [_row(_irn(day="2025-10-05"))]) == ["no_document"]


def test_each_reason_for_not_recording_is_its_own_state(db):
    db.seed("einvoice_records", {"id": "R1", "firm_id": FIRM, "client_id": CLIENT, "sales_credit_note_id": "N1", "status": "generated", "irn": "f" * 64})
    rows = [_row(_irn("INV/26-27/002", "2026-10-06")), _row(_irn(), Status="CNL"), _row(_irn("CN/001", "2026-10-07", "credit_note")),
            _row("0" * 64), _row("0" * 64)]
    assert _states(db, rows) == ["not_issued", "cancelled", "other_irn", "no_document", "repeated"]
    assert _states(db, [_row(_irn(), AckNo=None)]) == ["incomplete"]


def test_recording_writes_the_irn_once_and_a_second_import_changes_nothing(db):
    rows = _read([_row(_irn()), _row(_irn("CN/001", "2026-10-07", "credit_note")), _row("0" * 64)])
    first = svc.apply(db, FIRM, CLIENT, "USER-1", rows, treatment_of=lambda _: "taxable")
    assert [bool(r["recorded"]) for r in first] == [True, True, False]
    held = db.rows("einvoice_records")
    assert [(r.get("sales_invoice_id"), r.get("sales_credit_note_id"), r["status"], r["irn"], r["ack_date"][:10]) for r in held] == [
        ("I1", None, "generated", _irn(), "2026-10-08"), (None, "N1", "generated", _irn("CN/001", "2026-10-07", "credit_note"), "2026-10-08")]
    second = svc.apply(db, FIRM, CLIENT, "USER-1", rows, treatment_of=lambda _: "taxable")
    assert [r["state"] for r in second] == ["already", "already", "no_document"] and len(db.rows("einvoice_records")) == 2


def test_a_draft_record_takes_the_irn_and_no_second_record_is_made(db):
    db.seed("einvoice_records", {"id": "R1", "firm_id": FIRM, "client_id": CLIENT, "sales_invoice_id": "I1", "status": "draft", "irn": None})
    svc.apply(db, FIRM, CLIENT, "USER-1", _read([_row(_irn())]), treatment_of=lambda _: None)
    assert [(r["id"], r["status"], r["irn"]) for r in db.rows("einvoice_records")] == [("R1", "generated", _irn())]


def test_an_irn_cancelled_here_is_not_brought_back_by_a_file_made_before(db):
    """POST-A-932: a document has one IRN for ever. A record cancelled before it carried one does not count."""
    db.seed("einvoice_records", {"id": "R1", "firm_id": FIRM, "client_id": CLIENT, "sales_invoice_id": "I1", "status": "cancelled", "irn": _irn()})
    out = svc.apply(db, FIRM, CLIENT, "USER-1", _read([_row(_irn())]), treatment_of=lambda _: None)
    assert (out[0]["state"], out[0]["sentence"]) == ("cancelled", rule.CANCELLED_HERE) and len(db.rows("einvoice_records")) == 1
    db.rows("einvoice_records")[0]["irn"] = None
    assert _states(db, [_row(_irn())]) == ["ready"]


def test_a_value_the_irn_was_taken_for_that_is_not_the_documents_is_said(db):
    out = svc.preview(db, FIRM, CLIENT, _read([_row(_irn(), SignedQRCode=_qr(1_20_000))]))
    assert out[0]["state"] == "ready" and "₹1,20,000.00" in out[0]["note"] and "₹1,18,000.00" in out[0]["note"]
    assert svc.preview(db, FIRM, CLIENT, _read([_row(_irn(), SignedQRCode=_qr(1_18_000))]))[0]["note"] is None


def test_a_document_recorded_by_someone_else_a_moment_ago_does_not_stop_the_rest(db, monkeypatch):
    class Taken(Exception):
        code = "23505"
    real = svc._new_record

    def first_is_taken(firm_id, client_id, user_id, document, treatment_of):
        if document["kind"] == "invoice":
            raise Taken()
        return real(firm_id, client_id, user_id, document, treatment_of)
    monkeypatch.setattr(svc, "_new_record", first_is_taken)
    rows = _read([_row(_irn()), _row(_irn("CN/001", "2026-10-07", "credit_note"))])
    assert [r["state"] for r in svc.apply(db, FIRM, CLIENT, "USER-1", rows, treatment_of=lambda _: None)] == ["just_recorded", "recorded"]


# ── Reading a table ──────────────────────────────────────────────────────────

def _csv(*lines) -> bytes:
    return "\n".join(lines).encode()


def test_a_csv_is_read_by_what_its_columns_hold():
    out = rule.read_file("a.csv", _csv("Doc No,IRN,Ack No,Ack Date,Status", f"INV1,{'a' * 64},112010000011474,08/10/2026 12:55:00,ACT"))
    assert [(r.irn, r.ack_number, r.ack_date, r.cancelled) for r in out.rows] == [("a" * 64, "112010000011474", "2026-10-08", False)]


def test_a_column_it_cannot_name_is_asked_for_and_the_answer_is_used():
    content = _csv("Doc,Hash,Reference,When", f"INV1,{'a' * 64},112010000011474,08-10-2026")
    out = rule.read_file("a.csv", content)
    assert out.columns["ack_number"] is None and out.rows[0].problem.startswith("The file gives no acknowledgement number")
    assert out.headings == ["Doc", "Hash", "Reference", "When"]
    told = rule.read_file("a.csv", content, {"ack_number": 2, "ack_date": 3})
    assert told.rows[0].problem is None and told.rows[0].ack_date == "2026-10-08"


def test_two_columns_that_could_be_the_date_are_no_answer():
    out = rule.read_file("a.csv", _csv("IRN,Ack No,Ack Date,Ack Date of cancellation", f"{'a' * 64},112010000011474,08/10/2026,"))
    assert out.columns["ack_date"] is None


def test_an_excel_file_is_read_with_its_numbers_and_dates():
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(["IRN", "Ack No", "Ack Dt"])
    wb.active.append(["B" * 64, 112010000011474, date(2026, 10, 8)])
    buf = io.BytesIO()
    wb.save(buf)
    row = rule.read_file("a.xlsx", buf.getvalue()).rows[0]
    assert (row.irn, row.ack_number, row.ack_date, row.where) == ("b" * 64, "112010000011474", "2026-10-08", "row 2")


@pytest.mark.parametrize("cell", ["1.12E+14", "", "n/a"])
def test_an_acknowledgement_number_excel_has_rewritten_is_not_guessed(cell):
    row = rule.read_file("a.csv", _csv("IRN,Ack No,Ack Date", f"{'a' * 64},{cell},08/10/2026")).rows[0]
    assert row.ack_number == "" and "acknowledgement number" in row.problem


@pytest.mark.parametrize("name,content", [("a.json", b"{"), ("a.csv", b"IRN\nnothing"), ("a.xlsx", b"PK not a workbook"), ("a.json", b"[]")])
def test_a_file_with_no_irn_is_refused_in_words(name, content):
    with pytest.raises(rule.UnreadableFile):
        rule.read_file(name, content)


def test_a_wrapped_answer_is_opened_and_its_details_are_not_a_second_irn():
    nested = {"Status": 1, "Data": {"Irn": "a" * 64, "AckNo": 112010000011474, "AckDt": "2026-10-08 12:55:00", "SignedInvoice": {"Irn": "a" * 64}}}
    assert len(rule.read_file("a.json", json.dumps([nested]).encode()).rows) == 1
