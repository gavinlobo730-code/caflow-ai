"""Opening a filed month for a GSTR-1A, recording one, and reading the two returns together from then on (POST-B-097, migration 974).

End to end over the shared fake: the books are seeded invoices, the filed return is what the product built from them, and every answer is the service's or the route's own.
"""
from __future__ import annotations

import ast
import pathlib

import pytest
from fastapi import HTTPException

import routers.gst_workspace as gw
import routers.gstr1a as routes
import services.gst_exception_service as exceptions
import services.gst_return_service as grs
from services import gst_filing_record_service as filing
from services import gstr1a_service as svc
from services import gstr3b_tie_out_service as tie_out
from services import gstr9_service, period_lock_service as lock
from tests.e2e_harness import FakeDB, seed_standard_coa, wire_e2e

API = pathlib.Path(__file__).resolve().parent.parent
FIRM, CLIENT, GSTIN, PERIOD = "FIRM-A", "CLI", "27AAAAA0000A1Z2", "062025"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "auth-1", "email": "ca@f.test", "role": "Partner"}


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [gw, grs, routes, lock])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("firms", {"id": FIRM, "name": "F", "locked_financial_years": []})
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": GSTIN, "financial_year_start": "2025-04-01", "state_code": "27"})
    d.seed("customers", {"id": "CUST", "firm_id": FIRM, "client_id": CLIENT, "name": "Acme", "gstin": "27BBBBB1111B1ZN", "state_code": "27", "is_active": True})
    seed_standard_coa(d, FIRM, CLIENT)
    return d


def _invoice(db, no, taxable):
    tax = taxable * 9 // 100
    return db.seed("client_sales_invoices", {
        "firm_id": FIRM, "client_id": CLIENT, "customer_id": "CUST", "invoice_no": no, "invoice_date": "2025-06-10", "status": "issued", "taxable_amount_paise": taxable, "cgst_paise": tax,
        "sgst_paise": tax, "igst_paise": 0, "total_paise": taxable + 2 * tax, "is_interstate": False, "supply_state_code": "27", "supply_type": "taxable", "invoice_type": "Regular",
        "is_reverse_charge": False, "deleted_at": None})


def _file_gstr1(db, on="2025-07-10"):
    payload = grs.gstr1_from_books(db, FIRM, CLIENT, PERIOD, GSTIN)["payload"]
    db.seed("gstr1_returns", {"firm_id": FIRM, "client_id": CLIENT, "period": PERIOD, "gstin": GSTIN, "status": "submitted", "return_type": "gstr1", "payload_json": payload,
                              "submitted_at": "2025-07-10T10:00:00Z", "arn": "AA270625000001X"})
    _filing(db, filing.FILING_TYPE_GSTR1, on, "AA270625000001X")
    return payload


def _filing(db, kind, on, arn):
    db.seed("filings", {"firm_id": FIRM, "client_id": CLIENT, "filing_type": kind, "period": PERIOD, "period_start": "2025-06-01", "period_end": "2025-06-30", "filed_date": on,
                        "arn": arn, "status": "filed", "deleted_at": None})


def _file_gstr3b(db, on="2025-07-20"):
    db.seed("gstr3b_returns", {"firm_id": FIRM, "client_id": CLIENT, "period": PERIOD, "gstin": GSTIN, "status": "submitted", "arn": "AB1"})
    _filing(db, filing.FILING_TYPE_GSTR3B, on, "AB1")


def _prepare(db):
    return svc.prepare(db, FIRM, CLIENT, PERIOD, None)


def _record(db, keys, on="2025-07-15", arn="AC270625000009Z"):
    from datetime import date
    return svc.record_filed(db, FIRM, CLIENT, PERIOD, None, arn=arn, filed_on=date.fromisoformat(on), entered=keys, by="u1")


def test_before_the_gstr1_is_filed_there_is_nothing_to_correct(db):
    _invoice(db, "INV-1", 1_00_000)
    out = _prepare(db)
    assert (out["status"], out["entries"]) == ("not_filed", [])
    with pytest.raises(HTTPException) as e:
        svc.open_month(db, FIRM, CLIENT, PERIOD, None, by="u1")
    assert e.value.status_code == 409


def test_a_missed_invoice_is_listed_and_the_portal_opens_on_the_later_of_the_two_days(db):
    _invoice(db, "INV-1", 1_00_000)
    _file_gstr1(db, on="2025-07-10")
    _invoice(db, "INV-2", 50_000)
    out = _prepare(db)
    assert (out["status"], out["portal_opens_on"]) == ("available", "2025-07-11"), "the due date is the later day"
    assert [(e["table"], e["doc_no"]) for e in out["entries"] if e["kind"] == "invoice"] == [("4A", "INV-2")]
    assert any("by hand" in n for n in out["notes"])


def test_the_month_is_shut_to_sales_until_it_is_opened_and_shut_again_by_the_gstr3b(db):
    _invoice(db, "INV-1", 1_00_000)
    _file_gstr1(db)
    said = lock.outward_lock_reason(db, FIRM, CLIENT, "2025-06-15")
    assert "10 Jul 2025" in said and "open the month for one" in said and "next return" not in said
    svc.open_month(db, FIRM, CLIENT, PERIOD, None, by="u1")
    assert lock.outward_lock_reason(db, FIRM, CLIENT, "2025-06-15") is None
    assert lock.outward_lock_reason(db, FIRM, CLIENT, "2025-07-15") is None, "a month no return covers was never shut"
    # A manual journal can move any account and has no table of the GSTR-1A: it keeps the wide lock.
    assert lock.lock_reason(db, FIRM, CLIENT, "2025-06-15") is not None
    _file_gstr3b(db)
    assert "GSTR-3B" in lock.outward_lock_reason(db, FIRM, CLIENT, "2025-06-15")
    assert _prepare(db)["status"] == "shut"


def test_a_closed_year_and_a_check_that_cannot_run_shut_an_open_month(db):
    _file_gstr1(db)
    svc.open_month(db, FIRM, CLIENT, PERIOD, None, by="u1")
    db.rows("firms")[0]["locked_financial_years"] = ["2025-26"]
    assert "2025-26 is locked" in lock.outward_lock_reason(db, FIRM, CLIENT, "2025-06-15")

    class Broken:
        def rpc(self, *_a, **_k):
            raise RuntimeError("connection reset by peer")
    assert lock.outward_lock_reason(Broken(), FIRM, CLIENT, "2025-06-15") == lock.UNVERIFIABLE


def test_opening_is_once_closing_ends_it_and_it_may_be_opened_again(db):
    _file_gstr1(db)
    svc.open_month(db, FIRM, CLIENT, PERIOD, None, by="u1")
    assert svc.open_month(db, FIRM, CLIENT, PERIOD, None, by="u1")["status"] == "open"
    assert len(db.rows("gstr1a_statements")) == 1
    assert svc.close_month(db, FIRM, CLIENT, PERIOD, None, by="u1")["status"] == "available"
    assert lock.outward_lock_reason(db, FIRM, CLIENT, "2025-06-15") is not None
    with pytest.raises(HTTPException):
        svc.close_month(db, FIRM, CLIENT, PERIOD, None, by="u1")
    assert svc.open_month(db, FIRM, CLIENT, PERIOD, None, by="u1")["status"] == "open"


def _filed_with_two_missed(db):
    _invoice(db, "INV-1", 1_00_000)
    filed = _file_gstr1(db)
    svc.open_month(db, FIRM, CLIENT, PERIOD, None, by="u1")
    _invoice(db, "INV-2", 50_000)
    _invoice(db, "INV-3", 70_000)
    return filed


def test_once_recorded_the_books_are_compared_with_the_two_returns_together(db):
    filed = _filed_with_two_missed(db)
    before = exceptions.gstr1_exceptions(db, FIRM, CLIENT, PERIOD)
    assert {d["doc_no"] for d in before["documents"]["missing_from_return"]} == {"INV-2", "INV-3"} and before["gstr1a"] is None
    keys = [e["key"] for e in _prepare(db)["entries"] if e.get("doc_no") != "INV-3"]
    out = _record(db, keys)
    assert (out["status"], out["statement"]["arn"], out["left_over"]) == ("filed", "AC270625000009Z", 1)
    assert {e.get("doc_no") for e in out["entries"]} >= {"INV-2"}
    after = exceptions.gstr1_exceptions(db, FIRM, CLIENT, PERIOD)
    assert {d["doc_no"] for d in after["documents"]["missing_from_return"]} == {"INV-3"}, "INV-2 is on the portal already and is not proposed again"
    assert after["gstr1a"] == {"arn": "AC270625000009Z", "filed_on": "2025-07-15"}
    # The month closed with it, and the return as it was filed is untouched.
    assert lock.outward_lock_reason(db, FIRM, CLIENT, "2025-06-15") is not None
    assert exceptions.gstr1_as_filed(db, FIRM, CLIENT, PERIOD, GSTIN)["payload_json"] == filed
    with pytest.raises(HTTPException) as again:
        _record(db, keys)
    assert again.value.status_code == 409 and "only once" in again.value.detail


def test_the_annual_return_reads_the_two_together(db, monkeypatch):
    _filed_with_two_missed(db)
    # Tables 15 to 18 are not about outward supplies and are read by a database function the fake does not hold.
    monkeypatch.setattr(gstr9_service.gstr9_inward_service, "_groups", lambda *_a, **_k: [])

    def taxable():
        out = gstr9_service.build(db, FIRM, CLIENT, financial_year="2025-26", gstin=GSTIN)
        return str(out["return_payload"] if "return_payload" in out else out)
    alone = taxable()
    _record(db, [e["key"] for e in _prepare(db)["entries"]])
    said = svc.amended_payloads(db, FIRM, CLIENT, GSTIN)
    assert list(said) == [PERIOD] and {i["inum"] for g in said[PERIOD]["b2b"] for i in g["inv"]} == {"INV-1", "INV-2", "INV-3"}
    assert taxable() != alone, "the annual return still consolidates the GSTR-1 alone"


@pytest.mark.parametrize("on, said", [("2025-07-10", "11 Jul 2025"), ("2099-01-01", "has not come yet")])
def test_a_day_the_portal_was_not_open_is_refused(db, on, said):
    _filed_with_two_missed(db)
    with pytest.raises(HTTPException) as e:
        _record(db, [x["key"] for x in _prepare(db)["entries"]], on=on)
    assert e.value.status_code == 422 and said in e.value.detail


def test_one_filed_before_the_gstr3b_may_be_recorded_after_it_and_one_dated_later_may_not(db):
    _filed_with_two_missed(db)
    _file_gstr3b(db, on="2025-07-20")
    keys = [x["key"] for x in _prepare(db)["entries"]]
    assert keys
    with pytest.raises(HTTPException) as e:
        _record(db, keys, on="2025-07-21")
    assert "20 Jul 2025" in e.value.detail
    assert _record(db, keys, on="2025-07-18")["status"] == "filed"


def test_nothing_ticked_and_a_list_that_moved_are_refused(db):
    _filed_with_two_missed(db)
    with pytest.raises(HTTPException) as nothing:
        _record(db, [])
    assert nothing.value.status_code == 422
    with pytest.raises(HTTPException) as moved:
        _record(db, ["invoice:GONE"])
    assert moved.value.status_code == 409 and "Nothing was recorded" in moved.value.detail


def test_the_tie_out_says_which_returns_it_read(db):
    from domain.gst import gstr1_3b_tie_out as tie
    _filed_with_two_missed(db)
    _record(db, [e["key"] for e in _prepare(db)["entries"]])
    row = exceptions.filed_gstr1(db, FIRM, CLIENT, PERIOD, GSTIN)
    assert row["gstr1a"]["arn"] == "AC270625000009Z"
    source = pathlib.Path(tie_out.__file__).read_text(encoding="utf-8")
    assert 'tie.GSTR_1A_COUNTED if filed_row.get("gstr1a") else tie.NOT_HELD' in source
    assert "not recorded here" in tie.NOT_HELD


def test_the_routes_ask_who_and_the_csv_is_the_list(db):
    _filed_with_two_missed(db)
    sheet = routes.gstr1a_csv(client_id=CLIENT, period=PERIOD, gstin=None, current_user=USER).body.decode()
    lines = sheet.splitlines()
    assert lines[0].startswith("Table,What to do,Document no") and any(line.startswith("4A,Add,INV-2,") for line in lines)
    out = routes.record_filed(routes.FiledIn(client_id=CLIENT, period=PERIOD, arn=" ac270625000009z ", filed_on="2025-07-15",
                                             entered=[e["key"] for e in _prepare(db)["entries"]]), current_user=USER)
    assert out["data"]["statement"]["arn"] == "AC270625000009Z"


#: (file, function) -> the table of the GSTR-1 it is reported in. A path is added by naming one.
OUTWARD = {
    ("services/sales_invoices/invoice_creation.py", "_create_invoice_core"), ("services/sales_invoices/invoice_edits.py", "update_invoice"),
    ("routers/credit_notes.py", "create_credit_note"), ("routers/credit_notes.py", "update_credit_note"), ("routers/credit_notes.py", "issue_credit_note"),
    ("services/sales_debit_note_creation.py", "create_sales_debit_note"), ("routers/sales_debit_notes.py", "update_sales_debit_note"), ("routers/sales_debit_notes.py", "issue_sales_debit_note"),
    ("services/receipt_service.py", "_assert_open_where_a_receipt_feeds_a_return"), ("services/advance_voucher_service.py", "issue_voucher"), ("services/issue_readiness_service.py", "_locks"),
    # The Rule 54(1A) invoice or credit note that hands a reverse-charge bill's credit to the distributor: Tables 4A and 9B, or the 12 (POST-B-102).
    ("services/isd_records_service.py", "pass_credit_to_an_isd"), ("services/isd_records_service.py", "take_back_passed_credit"),
}


def test_only_what_the_gstr1_reports_may_ask_the_outward_question():
    found = set()
    for path in [*sorted((API / "routers").glob("*.py")), *sorted((API / "services").rglob("*.py"))]:
        text = path.read_text(encoding="utf-8")
        if path.name == "period_lock_service.py" or "outward=True" not in text:
            continue
        for fn in (n for n in ast.walk(ast.parse(text)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "assert_open"]
            if any(k.arg == "outward" for c in calls for k in c.keywords):
                found.add((str(path.relative_to(API)), fn.name))
    assert found == OUTWARD
