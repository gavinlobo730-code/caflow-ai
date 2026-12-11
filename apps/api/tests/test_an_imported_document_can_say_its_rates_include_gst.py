"""An invoice or bill import can say its rates include GST, and each is worked back by the editors' own rule (POST-A-587 (3)).

The owner's request of 29-11-2026: the imports read the rate before GST only; add a choice, DEFAULTING TO BEFORE GST so every
existing file reads exactly as today. VERIFY on the item: a bill typed from a printed GST-inclusive total and the same bill
imported from a file store the same taxable value and tax. These hold:
  * with the choice off, every row reaches the route exactly as sent;
  * with it on, each line's rate is the unit price including GST and is worked back by `rate_for_inclusive`, the rule the
    editors' route answers with, so the typed and the imported bill store the same rate, taxable value and tax;
  * a line no rate reaches exactly is imported at the nearest rate and named in a note, never silently;
  * a document in a foreign currency, a bill under reverse charge and a line with cess are refused as that row, naming it,
    and the rest of the batch is imported.
"""
from __future__ import annotations

import pytest

from domain.sales import inclusive_price as ip
from models.invoices import PurchaseBillIn, PurchaseBillLineIn
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

FIRM = "FIRM-A"
CALLER = {"firm_id": FIRM, "auth_user_id": "u1", "email": "ca@firma.test", "role": "Partner"}


def _doc(rate_paise=118_000, quantity=1, gst=18.0, **extra):
    return {"bill_no": "B-1", "lines": [{"description": "Paper", "quantity": quantity, "rate_paise": rate_paise,
                                         "gst_rate_percent": gst, **extra}], "currency": "INR"}


def test_with_the_choice_off_every_row_passes_through_unchanged():
    rows = [_doc(), {"not": "a document"}, "junk"]
    out, errors, notes = ip.prepare_imported_rows(rows, rates_include_gst=False, number_key="bill_no", label_word="Bill")
    assert [r for _, _, r in out] == rows and errors == [] and notes == []
    assert out[0][2] is rows[0], "an existing file must reach the route exactly as sent"


def test_a_rate_including_gst_is_worked_back_by_the_editors_rule():
    worked, notes = ip.work_back_imported_lines(_doc(rate_paise=118_000, quantity=3), label="Bill B-1")
    answer = ip.rate_for_inclusive(inclusive_paise=118_000, basis="unit", quantity=3, gst_rate_bps=1800)
    assert worked["lines"][0]["rate_paise"] == answer.rate_paise == 100_000
    assert notes == []


def test_a_rate_no_rate_reaches_exactly_is_imported_at_the_nearest_and_named():
    worked, notes = ip.work_back_imported_lines(_doc(rate_paise=100_004, quantity=1), label="Bill B-1")
    answer = ip.rate_for_inclusive(inclusive_paise=100_004, basis="unit", quantity=1, gst_rate_bps=1800)
    assert not answer.exact
    assert worked["lines"][0]["rate_paise"] == answer.rate_paise
    assert notes == [f"Bill B-1, line 1: {answer.sentence}"]


@pytest.mark.parametrize("doc, words", [
    ({**_doc(), "currency": "USD"}, "foreign currency"),
    ({**_doc(), "is_reverse_charge": True}, "reverse charge"),
    (_doc(cess_rate_bps=1200), "line 1: This line carries compensation cess"),
])
def test_what_cannot_be_worked_back_is_refused_naming_the_row(doc, words):
    with pytest.raises(ip.CannotWorkBack) as e:
        ip.work_back_imported_lines(doc, label="Bill B-1")
    assert "Bill B-1" in str(e.value) and words in str(e.value)
    out, errors, _notes = ip.prepare_imported_rows([doc, _doc()], rates_include_gst=True, number_key="bill_no", label_word="Bill")
    assert len(out) == 1 and errors[0]["index"] == 0 and words in errors[0]["error"]


def test_the_document_sent_is_never_changed_in_place():
    doc = _doc(rate_paise=118_000)
    ip.work_back_imported_lines(doc, label="Bill B-1")
    assert doc["lines"][0]["rate_paise"] == 118_000


class _Payload:
    def __init__(self, bills, rates_include_gst=False):
        self.bills = bills
        self.rates_include_gst = rates_include_gst


def _setup(monkeypatch):
    import routers.purchase_bills as pb
    db = FakeDB()
    wire_e2e(monkeypatch, db, [pb])
    db.seed("clients", {"id": "CLI", "firm_id": FIRM, "gstin": "27ABCDE1234F1Z5"})
    db.seed("vendors", {"id": "VEND", "firm_id": FIRM, "client_id": "CLI", "name": "Supplier Co", "state_code": "27",
                        "gstin": "27PQRST9012K1Z8", "pan": "PQRST9012K", "is_active": True, "tds_applicable": False})
    seed_standard_coa(db, FIRM, "CLI")
    db.seed("service_catalogue", {"id": "SVC-1", "firm_id": FIRM, "client_id": "CLI", "name": "Paper", "kind": "good"})
    return pb


def _bill(bill_no, rate_paise, quantity=3):
    return PurchaseBillIn(client_id="CLI", vendor_id="VEND", bill_date="2026-04-05", bill_no=bill_no, lines=[
        PurchaseBillLineIn(description="Paper", hsn_sac="4802", quantity=quantity, rate_paise=rate_paise, gst_rate_percent=18.0,
                           service_catalogue_id="SVC-1")]).model_dump()


def test_a_bill_typed_from_its_printed_total_and_the_same_bill_imported_store_the_same(monkeypatch):
    pb = _setup(monkeypatch)
    # Typed: the editor asks the route, which answers with the rate before GST, and the bill is saved at that rate.
    typed_rate = ip.rate_for_inclusive(inclusive_paise=118_000, basis="unit", quantity=3, gst_rate_bps=1800).rate_paise
    typed = pb.bulk_create_purchase_bills(_Payload([_bill("TYPED", typed_rate)]), CALLER)["data"]["created"][0]
    # Imported: the file carries the price including GST and says so.
    imported = pb.bulk_create_purchase_bills(_Payload([_bill("FILE", 118_000)], rates_include_gst=True), CALLER)
    got = imported["data"]["created"][0]
    assert imported["data"]["errors"] == [] and imported["data"]["notes"] == []
    for key in ("subtotal_paise", "cgst_paise", "sgst_paise", "igst_paise", "total_paise"):
        assert got.get(key) == typed.get(key), key


def test_without_the_choice_the_same_file_reads_exactly_as_before(monkeypatch):
    pb = _setup(monkeypatch)
    resp = pb.bulk_create_purchase_bills(_Payload([_bill("OLD", 118_000)]), CALLER)["data"]
    assert resp["notes"] == [] and resp["created"][0]["lines"][0]["rate_paise"] == 118_000
