"""A firm can turn off its AI's reading of client books, a question about a month is answered for that month, and a figure names its record (POST-B-082).

The owner decided the per-firm switch on 29-11-2026. Until it, the only way for a firm to keep its clients' figures from the AI was to block each person from the
AI altogether. The GST lookup answered every question with the latest return BUILT, so "what is the credit for October" in a month nobody had built one for was
answered with September's.
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

import routers.ai_status as ai_status
import routers.assistant as assistant
from core import db_provider
from domain.ai.which_month import month_named
from services import ai_book_lookups as lookups
from services import ai_books_switch_service as switch
from tests.e2e_harness import FakeDB

FIRM, OTHER, CLIENT = "firm-1", "firm-2", "client-1"
TODAY = date(2026, 12, 28)
PARTNER = {"id": "u1", "auth_user_id": "a1", "firm_id": FIRM, "role": "Partner"}


@pytest.fixture
def db(monkeypatch):
    held = FakeDB()
    held.seed("users", {"id": "u1", "firm_id": FIRM, "full_name": "Asha Rao"})
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: held)
    monkeypatch.setattr(db_provider, "service_db", lambda: held)
    monkeypatch.setattr(ai_status, "_db", lambda: held)
    monkeypatch.setattr(ai_status, "log_event", lambda *a, **k: held.seed("audit_log", {"id": str(len(held.rows("audit_log"))), "what": a, **k}))
    return held


def _turn(on):
    return ai_status.set_ai_books_switch(ai_status.BooksSwitchIn(reads_books=on), PARTNER)["data"]


def test_it_is_on_until_a_partner_turns_it_off_and_the_allowance_beside_it_is_left_alone(db):
    db.seed("ai_firm_budgets", {"firm_id": FIRM, "monthly_token_limit": 500, "books_off_at": None, "books_off_by": None})
    assert switch.may_read(FIRM) and switch.may_read(OTHER), "a firm with no row has it on"
    said = _turn(False)
    assert (said["reads_books"], said["off_by"]) == (False, "Asha Rao") and said["off_at"]
    assert not switch.may_read(FIRM) and switch.may_read(OTHER)
    (row,) = [r for r in db.rows("ai_firm_budgets") if r["firm_id"] == FIRM]
    assert row["monthly_token_limit"] == 500
    _turn(False)
    assert len(db.rows("audit_log")) == 1, "turning it off twice is one change"
    assert _turn(True) == {"reads_books": True, "off_at": None, "off_by": None, "looks_figures_up": False} and switch.may_read(FIRM)


def test_one_that_cannot_be_read_counts_as_off(monkeypatch):
    class Down:
        def table(self, _name):
            raise RuntimeError("down")
    monkeypatch.setattr(db_provider, "service_db_or_none", Down)
    monkeypatch.setattr(db_provider, "service_db", Down)
    assert switch.may_read(FIRM) is False


def test_off_nothing_from_the_books_is_put_in_front_of_the_model(db, monkeypatch):
    monkeypatch.setenv("AI_BOOK_LOOKUP_FIRMS", FIRM)
    monkeypatch.setattr(lookups, "run", lambda *a, **k: [lookups.Fact("gst", "GST")])
    import services.reporting_engine as engine
    asked = []
    monkeypatch.setattr(engine, "scoped_reporting_service", lambda user: asked.append(user) or SimpleNamespace(
        profit_loss=lambda *a: {"revenue": {"total_paise": 1}, "expenses": {"total_paise": 0}, "net_profit_paise": 1}, balance_sheet=lambda *a: None))
    assert assistant._book_facts("what is the ITC", CLIENT, PARTNER) and "THE BOOKS" not in assistant._books_brief(CLIENT, PARTNER)[:0]
    before = len(asked)
    _turn(False)
    assert assistant._book_facts("what is the ITC", CLIENT, PARTNER) == []
    brief = assistant._books_brief(CLIENT, PARTNER)
    assert "the firm has turned that off" in brief and len(asked) == before, "the statements are not even read"
    assert assistant.reads_the_books(PARTNER)["data"] == {"reads_books": False, "why_not": switch.OFF}


@pytest.mark.parametrize("question, month", [
    ("What is the ITC this month?", (2026, 12)), ("GST payable last month", (2026, 11)), ("ITC for October", (2026, 10)), ("ITC in Oct 2025", (2025, 10)),
    ("gst for 04/2026", (2026, 4)), ("gst of April '26", (2026, 4)), ("GST in May", (2026, 5)), ("may I claim this ITC", None), ("What is our GST position?", None),
    ("compare October and November GST", None), ("march past the due date", None), ("GST for March", (2026, 3)), ("gst for december", (2026, 12)),
])
def test_the_month_a_question_is_about(question, month):
    assert month_named(question, TODAY) == month


def test_a_month_with_no_year_is_the_latest_that_has_begun():
    assert month_named("GST for October", date(2026, 4, 3)) == (2025, 10)


def _held(*registrations, monkeypatch):
    from services import client_gst_registration_service as regs
    monkeypatch.setattr(regs, "held", lambda db, firm, client: [SimpleNamespace(files_gstr1_and_3b=True, filing_frequency="monthly", state_code="27", **r) if "state_code" not in r
                                                                else SimpleNamespace(**{"files_gstr1_and_3b": True, "filing_frequency": "monthly", **r}) for r in registrations])


def test_a_month_somebody_built_a_return_for_is_that_return_and_another_is_worked_from_the_books(monkeypatch):
    from services import gst_return_service
    held = FakeDB()
    held.seed("gstr3b_returns", {"id": "r9", "firm_id": FIRM, "client_id": CLIENT, "gstin": "G1", "period": "092026", "status": "submitted", "tax_liability_paise": 100,
                                 "itc_claimed_paise": 40, "net_tax_paise": 60, "cash_payable_paise": 60, "created_at": "2026-10-01"})
    _held({"gstin": "G1"}, monkeypatch=monkeypatch)
    asked = []
    monkeypatch.setattr(gst_return_service, "gstr3b_from_books", lambda db, firm, client, period, gstin, **k: asked.append((period, gstin, k)) or {
        "tax_liability_paise": 7, "itc_claimed_paise": 5, "net_tax_paise": 2, "cash_payable_paise": 2, "credit_ledger": {"opening": {"known": True}}})
    (built,) = lookups.run(["gst"], FIRM, CLIENT, held, TODAY, question="What was the ITC for September?")
    assert [line["amount_paise"] for line in built.lines] == [100, 40, 60, 60] and asked == []
    assert built.lines[1]["label"] == "Return for September 2026 (submitted): input tax credit claimed" and built.lines[1]["record"] == {"kind": "gstr3b", "id": "r9"}
    (worked,) = lookups.run(["gst"], FIRM, CLIENT, held, TODAY, question="What is the ITC this month?")
    assert [line["amount_paise"] for line in worked.lines] == [7, 5, 2, 2] and asked == [("122026", "G1", {"frequency": "monthly", "state_code": "27"})]
    assert "from the books as they stand now (no return built yet)" in worked.lines[0]["label"] and worked.lines[0]["record"] is None
    (latest,) = lookups.run(["gst"], FIRM, CLIENT, held, TODAY, question="What is our GST position?")
    assert latest.title == "GSTR-3B, the latest return built" and len(asked) == 1


def test_a_quarterly_registration_answers_for_its_quarter_and_a_composition_one_says_so(monkeypatch):
    from services import gst_return_service
    _held({"gstin": "G1", "filing_frequency": "quarterly", "state_code": "27"}, {"gstin": "G2", "files_gstr1_and_3b": False, "state_code": "29"}, monkeypatch=monkeypatch)
    asked = []
    monkeypatch.setattr(gst_return_service, "gstr3b_from_books", lambda db, firm, client, period, gstin, **k: asked.append(period) or {
        "tax_liability_paise": 0, "itc_claimed_paise": 0, "net_tax_paise": 0, "cash_payable_paise": 0, "credit_ledger": {"opening": {"known": True}}})
    (fact,) = lookups.run(["gst"], FIRM, CLIENT, FakeDB(), TODAY, question="GST for November")
    assert asked == ["102026"] and "(quarter) of the registration in state 27" in fact.lines[0]["label"]
    assert fact.lines[-1]["label"] == "The registration of the registration in state 29 files another return and no GSTR-3B." or "state 29" in fact.lines[-1]["label"]


def test_a_record_is_for_the_screen_and_is_never_put_in_the_prompt():
    fact = lookups.Fact("receivables", "Receivables", [lookups._line("Invoice S/1", 100, record=("invoice", "3f1c-the-id"))])
    assert fact.as_dict()["lines"][0]["record"] == {"kind": "invoice", "id": "3f1c-the-id"}
    assert "3f1c-the-id" not in lookups.as_prompt([fact])
