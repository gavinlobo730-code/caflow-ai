"""A client's month on one page is read from the books, worded by a person and sent by their click (POST-B-181).

WHAT IS PROVEN HERE
    * the owner's five parts are on the page, each the figure its own screen gives, and it is one page whatever is on it;
    * a month that has not ended has no page; a part that could not be read is named, and such a page is neither printed nor sent;
    * the things to do are suggested in a fixed order and, once a person has saved theirs, only theirs are shown;
    * a send goes to the client's own people once, is kept as it went, and a second one started meanwhile is refused;
    * a mail that did not go is recorded as not sent, and a portal copy that failed is said.
"""
from __future__ import annotations

import io
from datetime import date

import pytest
from fastapi import HTTPException

from domain.practice import month_summary as rule
from models.month_summary import MonthSummaryIn, SendMonthSummaryIn
from routers import month_summary as route
from services import email_service, invoice_pdf_service, month_summary_pdf_service, practice_mail_service
from services import month_summary_service as months
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT = "f1810000-0000-0000-0000-000000000001", "c1810000-0000-0000-0000-000000000001"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@practice.test"}
TODAY = date(2027, 1, 5)
PL = {"2026-12": {"cost_of_sales": {"lines": [{"account_id": "a1", "account_name": "Purchases", "amount_paise": 50_00_000_00}]},
                  "operating_expenses": {"lines": [{"account_id": f"e{i}", "account_name": n, "amount_paise": p} for i, (n, p) in enumerate(
                      [("Rent", 1_00_000_00), ("Salaries", 8_00_000_00), ("Freight", 40_000_00), ("Power", 60_000_00), ("Audit fees", 25_000_00), ("Refund of an old bill", -5_000_00)])]}},
      "2026-11": {"cost_of_sales": {"lines": [{"account_id": "a1", "account_name": "Purchases", "amount_paise": 45_00_000_00}]}, "operating_expenses": {"lines": []}}}


@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Acme", "legal_name": "Acme Traders Pvt Ltd", "is_internal": False, "email": "owner@acme.test", "deleted_at": None})
    for kind, label, due, status, filed in (("GSTR1", "November 2026", "2026-12-11", "Filed", "2026-12-10"), ("GSTR3B", "November 2026", "2026-12-20", "Pending", None),
                                            ("TDS_NON_SALARY_DEPOSIT", "November 2026", "2026-12-07", "Filed", "2026-12-07"), ("GSTR4", "2026", "2026-12-15", "Not Required", None)):
        db.seed("compliance_records", {"id": f"r-{kind}", "firm_id": FIRM, "client_id": CLIENT, "obligation_type": kind, "period_label": label, "due_date": due, "status": status,
                                       "filed_date": filed, "deleted_at": None})
    db.seed("gstr3b_returns", {"id": "g1", "firm_id": FIRM, "client_id": CLIENT, "gstin": "27AAACA1111A1Z1", "period": "112026", "status": "submitted", "tax_liability_paise": 9_00_000_00,
                               "itc_claimed_paise": 7_00_000_00, "cash_payable_paise": 2_00_000_00})
    db.seed("tds_challans", {"id": "ch1", "firm_id": FIRM, "client_id": CLIENT, "payment_date": "2026-12-07", "total_paise": 30_000_00, "financial_year": "2026-27", "quarter": "Q3"})
    db.seed("tds_challans", {"id": "ch2", "firm_id": FIRM, "client_id": CLIENT, "payment_date": "2027-01-04", "total_paise": 99_000_00, "financial_year": "2026-27", "quarter": "Q3"})
    db.seed("document_requests", {"id": "d1", "firm_id": FIRM, "client_id": CLIENT, "title": "Rent agreement", "status": "pending", "is_urgent": False, "created_at": "2026-12-02T05:00:00+00:00"})
    wire_e2e(monkeypatch, db, [route])
    monkeypatch.setattr(route, "_mock", lambda: False)
    monkeypatch.setattr(route, "_db", lambda: db)
    monkeypatch.setattr(route.personal_data_access, "record", lambda *a, **k: None)
    monkeypatch.setattr(months, "privileged_for", lambda d: d)
    monkeypatch.setattr(months, "ist_today", lambda: TODAY)
    monkeypatch.setattr(months, "log_event", lambda *a, **k: None)
    monkeypatch.setattr(months, "_profit_and_loss", lambda user, client, first, last: PL[f"{first:%Y-%m}"])
    monkeypatch.setattr(months, "_ageing", lambda d, f, c: {"total_outstanding_paise": 6_00_000_00, "buckets": {"not_due": 1_00_000_00, "90+": 5_00_000_00},
                                                            "invoices": [{"aging_bucket": "90+", "customer_name": "Beta Ltd", "outstanding_paise": 4_00_000_00},
                                                                         {"aging_bucket": "90+", "customer_name": "Gamma", "outstanding_paise": 1_00_000_00}]})
    monkeypatch.setattr(months, "_unexplained_bank_lines", lambda d, f, c, last: 12)
    monkeypatch.setattr(months, "_credit_waiting", lambda d, f, c, both: {"count": 2, "paise": 36_000_00, "month": "November 2026"})
    monkeypatch.setattr(practice_mail_service, "mail_enabled", lambda: True)
    monkeypatch.setattr(practice_mail_service, "practice_sender", lambda firm: ("Sharma & Co", "office@sharma.test"))
    monkeypatch.setattr(invoice_pdf_service, "_load_branding", lambda firm: {"primary_color": "#0F766E"})
    sent: list[dict] = []
    monkeypatch.setattr(email_service, "send_with_attachments", lambda to, subject, words, files, **k: sent.append({"to": to, "subject": subject, "words": words, "files": files, **k}) or (True, "m1"))
    db.mails = sent
    return db


def _read(month="2026-12"):
    return route.read_month_summary(client_id=CLIENT, month=month, current_user=USER)["data"]


def _text(pdf: bytes) -> tuple[int, str]:
    pdfplumber = pytest.importorskip("pdfplumber")
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        return len(doc.pages), " ".join(" ".join((p.extract_text() or "").split()) for p in doc.pages)


def test_the_five_parts_are_the_screens_own_figures(world):
    page = _read()
    assert [(r["what"], r["said"], r["done"]) for r in page["gst"]["rows"]] == [("GSTR-1 November 2026", "Filed on 10 Dec 2026", True), ("GSTR-3B November 2026", "Not done yet", False)]
    assert page["gst"]["figures"] == {"tax_paise": 9_00_000_00, "credit_paise": 7_00_000_00, "cash_paise": 2_00_000_00, "registrations": 1}
    assert page["tds"]["paid_paise"] == 30_000_00 and page["tds"]["rows"][0]["said"] == "Deposited on 07 Dec 2026"
    assert [(r["name"], r["paise"], r["before_paise"]) for r in page["expenses"]["rows"]] == [
        ("Purchases", 50_00_000_00, 45_00_000_00), ("Salaries", 8_00_000_00, 0), ("Rent", 1_00_000_00, 0), ("Power", 60_000_00, 0), ("Freight", 40_000_00, 0)]
    assert page["expenses"]["total_paise"] == 60_20_000_00 and page["expenses"]["others_paise"] == 20_000_00
    assert page["receivables"]["total_paise"] == 6_00_000_00 and page["receivables"]["rows"][-1] == {"age": "More than 90 days late", "paise": 5_00_000_00}
    assert page["gaps"] == [] and page["cannot_send"] is None


def test_a_return_only_prepared_says_nothing(world):
    world.rows("gstr3b_returns")[0]["status"] = "ca_approved"
    assert _read()["gst"]["figures"] is None


def test_what_needs_doing_is_suggested_in_order_until_a_person_says_otherwise(world):
    page = _read()
    assert [s["kind"] for s in page["suggestions"]] == ["late", "papers", "bank", "credit", "customers"]
    assert page["points"] == [s["text"] for s in page["suggestions"][:3]]
    assert page["points"][0] == "GSTR-3B November 2026 was due on 20 Dec 2026 and is not done yet."
    assert page["suggestions"][-1]["text"] == "Customers owe Rs 5,00,000 for more than 90 days. Beta Ltd owes Rs 4,00,000 of it."
    saved = route.save_month_summary(MonthSummaryIn(points=["  Send us the   rent agreement. ", ""], note=" A good month. "), client_id=CLIENT, month="2026-12", current_user=USER)["data"]
    assert saved["points"] == ["Send us the rent agreement."] and saved["note"] == "A good month."
    assert route.save_month_summary(MonthSummaryIn(points=[]), client_id=CLIENT, month="2026-12", current_user=USER)["data"]["points"] == [], "nothing to do is an answer"
    assert len(world.rows("client_month_summaries")) == 1


@pytest.mark.parametrize("points,note,said", [(["a", "b", "c", "d"], None, "room for 3"), (["x" * 221], None, "220 letters"), ([], "y" * 501, "500 letters")])
def test_too_much_for_one_page_is_refused_in_words(world, points, note, said):
    with pytest.raises(HTTPException) as e:
        route.save_month_summary(MonthSummaryIn(points=points, note=note), client_id=CLIENT, month="2026-12", current_user=USER)
    assert e.value.status_code == 422 and said in e.value.detail


@pytest.mark.parametrize("month,said", [("2027-01", "has not ended"), ("2026-13", "Choose a month"), ("Dec", "Choose a month")])
def test_a_month_that_has_not_ended_has_no_page(world, month, said):
    with pytest.raises(HTTPException) as e:
        _read(month)
    assert e.value.status_code == 422 and said in e.value.detail


def test_the_practices_own_record_has_no_client_to_send_to(world):
    world.rows("clients")[0]["is_internal"] = True
    with pytest.raises(HTTPException) as e:
        _read()
    assert "practice's own record" in e.value.detail


def test_a_part_that_cannot_be_read_is_named_and_stops_the_page(world, monkeypatch):
    def broken(*_a):
        raise RuntimeError("no answer")
    monkeypatch.setattr(months, "_ageing", broken)
    page = _read()
    assert page["gaps"] == ["What customers owe could not be read just now."] and "could not be read" in page["cannot_send"]
    assert page["expenses"]["rows"], "the other parts are still read"
    with pytest.raises(HTTPException) as e:
        route.download_month_summary(client_id=CLIENT, month="2026-12", current_user=USER)
    assert e.value.status_code == 503
    with pytest.raises(HTTPException):
        route.send_month_summary(SendMonthSummaryIn(to=["owner@acme.test"]), client_id=CLIENT, month="2026-12", current_user=USER)
    assert world.mails == [] and not world.rows("client_month_summary_sends")


def test_it_is_one_page_however_much_is_on_it(world):
    paper = months._paper(_read())
    pages, text = _text(month_summary_pdf_service.draw_month(paper, FIRM))
    assert pages == 1
    for said in ("Sharma & Co", "Acme Traders Pvt Ltd", "December 2026 on one page", "Filed on 10 Dec 2026", "Rs 50,00,000", "Rs 45,00,000", "More than 90 days late", "What needs doing",
                 "From the books as they stood on 05 Jan 2027", "not a filed return"):
        assert said in text, said
    full = {**paper, "note": "word " * 100, "points": ["long " * 44] * 3,
            "gst": {**paper["gst"], "rows": [{"what": f"GSTR-{i} for the quarter ending December 2026", "due": "2026-12-20", "done": True, "said": "Filed on 20 Dec 2026"} for i in range(14)]},
            "expenses": {**paper["expenses"], "rows": [{"name": "A very long name of an account " * 3, "paise": 99_99_99_999_00, "before_paise": 99_99_99_999_00}] * 5}}
    pages, text = _text(month_summary_pdf_service.draw_month(full, FIRM))
    assert pages == 1 and "GSTR-13" in text and "What your customers owe" in text


def test_an_empty_month_says_so_in_words(world):
    empty = {**months._paper(_read()), "gst": {"rows": [], "figures": None, "for_month": "November 2026"}, "tds": {"rows": []}, "points": [],
             "expenses": {"rows": [], "others_paise": 0, "total_paise": 0, "before_total_paise": 0}, "receivables": {"as_on": "2027-01-05", "rows": [], "total_paise": 0}}
    text = _text(month_summary_pdf_service.draw_month(empty, FIRM))[1]
    for said in ("No GST return fell due", "No TDS date fell", "No expense is in the books", "No customer owed anything", "Nothing needs doing"):
        assert said in text, said


def test_one_click_sends_it_once_and_keeps_it_as_it_went(world):
    out = route.send_month_summary(SendMonthSummaryIn(to=["Owner@acme.test"]), client_id=CLIENT, month="2026-12", current_user=USER)["data"]
    assert out == {"sent": True, "sent_to": ["owner@acme.test"], "said": None}
    mail = world.mails[0]
    assert (mail["to"], mail["sender_name"], mail["reply_to"]) == ("owner@acme.test", "Sharma & Co", "office@sharma.test")
    assert mail["files"][0][1] == "Acme-Traders-Pvt-Ltd-2026-12-summary.pdf"
    row = world.rows("client_month_summary_sends")[0]
    assert row["status"] == "sent" and row["page"]["points"] and "suggestions" not in row["page"]
    # the books move afterwards; what went does not
    months_page = dict(row["page"])
    world.rows("compliance_records")[1]["status"] = "Filed"
    body = route.download_sent_month_summary(row["id"], client_id=CLIENT, current_user=USER).body
    assert "Not done yet" in _text(body)[1] and world.rows("client_month_summary_sends")[0]["page"] == months_page


def test_a_stranger_is_not_written_to(world):
    with pytest.raises(HTTPException) as e:
        route.send_month_summary(SendMonthSummaryIn(to=["owner@acme.test", "someone@else.test"]), client_id=CLIENT, month="2026-12", current_user=USER)
    assert e.value.status_code == 422 and "someone@else.test" in e.value.detail and world.mails == []


def test_a_second_send_meanwhile_is_refused_and_one_that_died_is_not_in_the_way(world):
    world.seed("client_month_summary_sends", {"id": "s0", "firm_id": FIRM, "client_id": CLIENT, "month_start": "2026-12-01", "status": "sending", "page": {}, "sent_to": [],
                                              "not_reached": [], "on_portal": False, "created_at": "2999-01-01T00:00:00+00:00", "finished_at": None})
    with pytest.raises(HTTPException) as e:
        route.send_month_summary(SendMonthSummaryIn(to=["owner@acme.test"]), client_id=CLIENT, month="2026-12", current_user=USER)
    assert e.value.status_code == 409 and world.mails == [] and "sending this month" in _read()["cannot_send"]
    world.rows("client_month_summary_sends")[0]["created_at"] = "2026-01-01T00:00:00+00:00"
    assert _read()["sends"][0]["status"] == "failed" and _read()["cannot_send"] is None
    assert route.send_month_summary(SendMonthSummaryIn(to=["owner@acme.test"]), client_id=CLIENT, month="2026-12", current_user=USER)["data"]["sent"] is True
    assert world.rows("client_month_summary_sends")[0]["status"] == "failed"


def test_a_mail_that_did_not_go_is_not_sent(world, monkeypatch):
    monkeypatch.setattr(email_service, "send_with_attachments", lambda *a, **k: (False, None))
    out = route.send_month_summary(SendMonthSummaryIn(to=["owner@acme.test"], on_portal=True), client_id=CLIENT, month="2026-12", current_user=USER)["data"]
    assert out["sent"] is False and "did not accept" in out["said"]
    row = world.rows("client_month_summary_sends")[0]
    assert (row["status"], row["sent_to"], row["not_reached"], row["on_portal"]) == ("failed", [], ["owner@acme.test"], False)


class _Folder:
    def __init__(self, breaks=False):
        self.held, self.breaks = {}, breaks

    def upload(self, path, body, _kind, upsert=False):
        if self.breaks:
            raise RuntimeError("storage")
        self.held[path] = body

    def remove(self, paths):
        for p in paths:
            self.held.pop(p, None)


def test_the_portal_copy_is_the_same_page_and_a_failed_one_is_said(world, monkeypatch):
    folder = _Folder()
    monkeypatch.setattr(months, "storage_folder", lambda *a: folder)
    assert route.send_month_summary(SendMonthSummaryIn(to=["owner@acme.test"], on_portal=True), client_id=CLIENT, month="2026-12", current_user=USER)["data"]["said"] is None
    shared = world.rows("shared_reports")[0]
    assert shared["report_type"] == "month_summary" and shared["financial_year"] == "2026-27" and folder.held[shared["storage_path"]] == world.mails[0]["files"][0][0]
    monkeypatch.setattr(months, "storage_folder", lambda *a: _Folder(breaks=True))
    out = route.send_month_summary(SendMonthSummaryIn(to=["owner@acme.test"], on_portal=True), client_id=CLIENT, month="2026-12", current_user=USER)["data"]
    assert out["sent"] is True and "portal" in out["said"] and world.rows("client_month_summary_sends")[-1]["on_portal"] is False


def test_with_the_practices_mail_off_nothing_goes(world, monkeypatch):
    monkeypatch.setattr(practice_mail_service, "mail_enabled", lambda: False)
    assert _read()["mail_off"] == rule.MAIL_OFF
    with pytest.raises(HTTPException) as e:
        route.send_month_summary(SendMonthSummaryIn(to=["owner@acme.test"]), client_id=CLIENT, month="2026-12", current_user=USER)
    assert e.value.detail == rule.MAIL_OFF and not world.rows("client_month_summary_sends")


def test_a_person_whose_gst_or_tds_is_switched_off_is_told_so(world, monkeypatch):
    monkeypatch.setattr(route, "can_user", lambda user, resource, action: resource != "tds")
    with pytest.raises(HTTPException) as e:
        _read()
    assert e.value.status_code == 403 and "TDS" in e.value.detail


def test_the_page_never_leaves_by_itself():
    import pathlib
    root = pathlib.Path(months.__file__).resolve().parents[1]
    named = [p.name for folder in ("jobs", "domain/workflow", "services") for p in (root / folder).rglob("*.py") if "send_month(" in p.read_text(encoding="utf-8")]
    assert named == ["month_summary_service.py"], named
