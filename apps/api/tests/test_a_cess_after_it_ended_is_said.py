"""POST-A-764 — a compensation cess typed on a document dated after the rate went Nil is said, on the screen and on the return.

The product took any cess on any date. Notification 2/2025-Compensation Cess (Rate) made most rates Nil from 22 September 2025 and
3/2025 the rest from 1 February 2026, and both, with every earlier amendment, are stored. The facts below are read off those stored
texts, so a rate somebody restores later fails here and not on a client's invoice.
"""
import re
from datetime import date
from pathlib import Path

import pytest

from domain.gst import cess_in_force as cif

HELD = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"


def _text(name: str) -> str:
    return " ".join((HELD / name).read_text().split())


def _made_nil(name: str) -> set[str]:
    return {m.replace(" ", "") for m in re.findall(r"against S\. No\. ?(\d+[A-Z]?), for the entr(?:y|ies) in column \(4\), the entry .Nil.", _text(name))}


def _entries_with_a_rate() -> dict[str, str]:
    """S. No. -> the first four digits of its heading, for each entry of the 2017 Schedule that carried a rate."""
    out = {}
    for line in (HELD / "01-2017-compensation-cess-rate.txt").read_text().splitlines():
        m = re.match(r"^ {0,2}(\d{1,2})\.\s+(\d{4})", line)
        if m and not re.search(r"\bNIL\b|\bNil\b", line):
            out[m.group(1)] = m.group(2)
    return out


# ── the dates and the two groups, against the texts ──────────────────────────

def test_the_two_dates_are_the_ones_the_notifications_come_into_force_on():
    assert "come into force on 22nd day of September, 2025" in _text("02-2025-compensation-cess-rate.txt")
    assert "come into force on the 1st day of February, 2026" in _text("03-2025-compensation-cess-rate.txt")
    assert cif.MOST_ITEMS_NIL_FROM == date(2025, 9, 22)
    assert cif.EVERYTHING_NIL_FROM == date(2026, 2, 1)


def test_every_entry_that_carried_a_rate_was_made_nil_by_one_of_the_two():
    first, second = _made_nil("02-2025-compensation-cess-rate.txt"), _made_nil("03-2025-compensation-cess-rate.txt")
    carried = _entries_with_a_rate()
    assert len(carried) >= 45, carried
    assert set(carried) <= first | second, sorted(set(carried) - first - second)
    assert not first & second


def test_what_waited_until_february_is_pan_masala_and_tobacco_and_nothing_else():
    second = _made_nil("03-2025-compensation-cess-rate.txt")
    waited = {code for sno, code in _entries_with_a_rate().items() if sno in second}
    assert waited <= {"2106", "2401", "2402", "2403", "2404"} and "2106" in waited, waited


# ── the notice ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("on", ["2025-08-31", "2025-09-21"])
def test_a_document_from_before_the_change_keeps_its_cess_and_nothing_is_said(on):
    assert cif.notice(on, ["8703", "2202", "2402", ""]) is None


@pytest.mark.parametrize("on, codes, said", [
    ("2025-09-22", ["87032391"], True),
    ("2025-12-31", ["2701"], True),
    ("2026-01-31", ["2402", "24011010"], False),
    ("2026-01-31", ["21069020", "2106", "210690"], False),
    ("2026-01-31", ["21069099"], True),     # under 2106 and not pan masala
    ("2026-01-31", ["2402", "8703"], True),
    ("2026-01-31", ["997311"], True),       # a hire follows the goods, and a hired car's rate is Nil
    ("2026-02-01", ["2402"], True),
    ("2026-02-01", ["21069020"], True),
    ("2026-12-22", [""], True),
])
def test_what_is_said_on_each_side_of_the_two_dates(on, codes, said):
    assert (cif.notice(on, codes) is not None) is said


def test_no_line_with_a_cess_and_no_readable_date_say_nothing():
    assert cif.notice("2026-03-05", []) is None
    assert cif.notice(None, ["8703"]) is None
    assert cif.notice("not a date", ["8703"]) is None


def test_the_sentence_names_the_code_the_day_and_the_supply_made_before_it():
    said = cif.notice("2025-10-10", ["8703", "2402", "8703"])
    assert "HSN 8703." in said and "2402" not in said
    assert "22 September 2025" in said and "sections 12 and 14" in said and "take the cess off" in said
    bought = cif.notice("2026-03-05", ["2402"], cif.PURCHASE)
    assert "1 February 2026" in bought and "supplier" in bought and "take the cess off" not in bought


def test_a_line_with_no_code_between_the_dates_is_asked_about_and_not_called_wrong():
    said = cif.notice("2025-10-10", [""])
    assert "add the code" in said and "take the cess off" not in said


def test_only_the_lines_that_carry_a_cess_are_judged():
    lines = [{"hsn_sac": "8703", "cess_paise": 0}, {"hsn_sac": "2402", "cess_paise": 500}, {"hsn_sac": "9983"}]
    assert cif.for_document("2025-10-10", lines) is None
    assert cif.for_document("2026-03-05", lines)
    assert cif.for_document("2026-03-05", lines[:1]) is None


# ── the doors that show it ───────────────────────────────────────────────────

PARTNER = {"id": "u1", "auth_user_id": "a1", "role": "Partner", "firm_id": "firm-1"}


def test_the_editors_question_is_answered_and_a_bad_date_is_refused():
    from fastapi.testclient import TestClient
    from main import app
    from core.auth import get_current_user
    app.dependency_overrides[get_current_user] = lambda: PARTNER
    try:
        http = TestClient(app)
        ok = http.get("/api/hsn/cess-in-force", params={"on": "2026-03-05", "hsn": ["8703", ""], "side": "sale"}).json()
        assert ok["success"] and "Nil on everything" in ok["data"]["notice"]
        quiet = http.get("/api/hsn/cess-in-force", params={"on": "2025-03-05", "hsn": "8703"}).json()
        assert quiet["success"] and quiet["data"]["notice"] is None
        assert http.get("/api/hsn/cess-in-force", params={"on": "5 March", "hsn": "8703"}).status_code == 422
        assert http.get("/api/hsn/cess-in-force", params={"hsn": "8703"}).status_code == 422
        assert http.get("/api/hsn/cess-in-force", params={"on": "2026-03-05", "hsn": "8703", "side": "x"}).status_code == 422
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# ── the saved documents and the two returns, end to end on the harness ───────

FIRM, CLIENT = "FIRM-C", "CLI"
GSTIN = "27AAAAA0000A1Z2"


@pytest.fixture
def db(monkeypatch):
    import routers.purchase_bills as pb
    import routers.sales_invoices as si
    import services.gst_return_service as grs
    from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e
    d = FakeDB()
    wire_e2e(monkeypatch, d, [si, pb, grs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": GSTIN, "financial_year_start": "2025-04-01", "state_code": "27"})
    d.seed("customers", {"id": "CUST", "firm_id": FIRM, "client_id": CLIENT, "name": "Acme", "gstin": "27BBBBB1111B1ZN",
                         "state_code": "27", "is_active": True})
    d.seed("vendors", {"id": "VEND", "firm_id": FIRM, "client_id": CLIENT, "vendor_name": "Motors", "gstin": "27BBBBB1111B1ZN",
                       "state_code": "27"})
    seed_standard_coa(d, FIRM, CLIENT)
    return d


CALLER = {"firm_id": FIRM, "id": "u", "auth_user_id": "auth", "email": "ca@f.test", "role": "Partner"}


def _invoice(db, no, on, hsn="87032391", cess=22_000):
    db.seed("client_sales_invoices", {
        "id": no, "firm_id": FIRM, "client_id": CLIENT, "customer_id": "CUST", "invoice_no": no, "invoice_date": on, "status": "issued",
        "taxable_amount_paise": 100_000, "cgst_paise": 9_000, "sgst_paise": 9_000, "igst_paise": 0, "cess_paise": cess,
        "total_paise": 118_000 + cess, "is_interstate": False, "supply_state_code": "27", "supply_type": "taxable",
        "invoice_type": "Regular", "is_reverse_charge": False, "deleted_at": None})
    db.seed("client_sales_invoice_lines", {
        "id": f"{no}-1", "sales_invoice_id": no, "description": "x", "hsn_sac": hsn, "quantity": 1, "unit": "NOS", "rate_paise": 100_000,
        "taxable_amount_paise": 100_000, "gst_rate_bps": 1800, "cgst_paise": 9_000, "sgst_paise": 9_000, "igst_paise": 0,
        "cess_paise": cess, "line_total_paise": 118_000 + cess, "sort_order": 0})


def _bill(db, no, on, hsn="87032391", cess=22_000):
    db.seed("purchase_bills", {
        "id": no, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "VEND", "bill_no": no, "bill_date": on, "status": "received",
        "taxable_amount_paise": 100_000, "cgst_paise": 9_000, "sgst_paise": 9_000, "igst_paise": 0, "cess_paise": cess,
        "total_paise": 118_000 + cess, "is_reverse_charge": False, "deleted_at": None})
    db.seed("purchase_bill_lines", {"id": f"{no}-1", "bill_id": no, "hsn_sac": hsn, "cess_paise": cess})


def test_the_saved_invoice_and_the_saved_bill_carry_the_sentence(db):
    import routers.purchase_bills as pb
    import routers.sales_invoices as si
    _invoice(db, "INV-NEW", "2026-03-05")
    _invoice(db, "INV-OLD", "2025-08-05")
    _bill(db, "B-NEW", "2026-03-05")
    _bill(db, "B-OLD", "2025-08-05")
    assert "take the cess off" in si.get_invoice("INV-NEW", current_user=CALLER)["data"]["cess_notice"]
    assert si.get_invoice("INV-OLD", current_user=CALLER)["data"]["cess_notice"] is None
    assert "supplier" in pb.get_purchase_bill("B-NEW", current_user=CALLER)["data"]["cess_notice"]
    assert pb.get_purchase_bill("B-OLD", current_user=CALLER)["data"]["cess_notice"] is None


def _cess_warnings(built):
    return [(w["invoice_ref"], w["message"]) for w in built["validation_warnings"] if w["field"] == "cess"]


def test_gstr_1_names_the_invoice_and_not_the_note_against_an_older_sale(db):
    import services.gst_return_service as grs
    _invoice(db, "INV-NEW", "2026-03-05")
    _invoice(db, "INV-FREE", "2026-03-06", cess=0)
    _invoice(db, "INV-OLD", "2025-08-05")
    db.seed("credit_notes", {
        "id": "CN-1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "CUST", "sales_invoice_id": "INV-OLD", "credit_note_no": "CN-1",
        "credit_note_date": "2026-03-10", "status": "issued", "taxable_amount_paise": 10_000, "cgst_paise": 900, "sgst_paise": 900,
        "igst_paise": 0, "cess_paise": 2_200, "total_paise": 14_000, "deleted_at": None})
    db.seed("credit_note_lines", {"id": "CN-1-1", "credit_note_id": "CN-1", "hsn_sac": "87032391", "quantity": 1, "unit": "NOS",
                                  "rate_paise": 10_000, "taxable_amount_paise": 10_000, "gst_rate_bps": 1800, "cgst_paise": 900,
                                  "sgst_paise": 900, "igst_paise": 0, "cess_paise": 2_200, "line_total_paise": 14_000, "sort_order": 0})
    named = _cess_warnings(grs.gstr1_from_books(db, FIRM, CLIENT, "032026", GSTIN))
    assert [ref for ref, _ in named] == ["INV-NEW"]
    assert _cess_warnings(grs.gstr1_from_books(db, FIRM, CLIENT, "082025", GSTIN)) == []


def test_gstr_3b_names_the_bill_whose_cess_it_is_about_to_claim(db):
    import services.gst_return_service as grs
    _bill(db, "B-NEW", "2026-03-05")
    _bill(db, "B-FREE", "2026-03-06", cess=0)
    named = _cess_warnings(grs.gstr3b_from_books(db, FIRM, CLIENT, "032026", GSTIN))
    assert [ref for ref, _ in named] == ["B-NEW"] and "before taking the credit" in named[0][1]
    _bill(db, "B-TOBACCO", "2025-12-05", hsn="2402")
    _bill(db, "B-CAR", "2025-12-06")
    named = _cess_warnings(grs.gstr3b_from_books(db, FIRM, CLIENT, "122025", GSTIN))
    assert [ref for ref, _ in named] == ["B-CAR"]
