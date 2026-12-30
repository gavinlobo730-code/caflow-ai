"""POST-B-082 (slice 1): the client AI reads the books through lookups the SERVER chooses, and a reply may state only their figures.

The owner decided on 29-11-2026: the assistant may READ a client's books, never write them, built and tested on the demo firm's
made-up data and switched on for real client data once counsel's reading is in. So:
  * the words of the question choose the lookups; a question that names nothing in the books reads nothing;
  * against a database, only a firm named in AI_BOOK_LOOKUP_FIRMS reads its books; every other firm's chat is as before;
  * what the lookups found goes to the model as the only figures it may state, and back to the screen beside the reply;
  * a reply that names a rupee amount the books did not give is withheld, and the stored turn is the withheld sentence;
  * the module only reads: it calls no insert, update, upsert, delete or database function.
"""
from __future__ import annotations

import pathlib
import re

import httpx
import pytest

import repositories.ai_copilot_repository as repo_mod
from services import ai_book_lookups as book_lookups
from repositories.ai_copilot_repository import MOCK_CONVERSATIONS, MOCK_MESSAGES, ai_copilot_repo
from routers import assistant as assistant_router
import tests.test_an_ai_answer_comes_from_the_configured_model_or_says_why_not as model_test
from tests._schema_checked_db import SchemaCheckedDB

_REAL_RUN = book_lookups.run
_REAL_BOOKS_BRIEF = assistant_router._books_brief
PARTNER = model_test.PARTNER
groq = model_test.groq
client = model_test.client
CLIENT = "client-1"


# ── Which lookups a question points to ───────────────────────────────────────

@pytest.mark.parametrize("question, keys", [
    ("What is the ITC this month?", ["gst"]),
    ("How much GST is payable on the last 3B?", ["gst"]),
    ("Who owes us money?", ["receivables"]),
    ("Which outstanding invoices are the biggest?", ["receivables"]),
    ("How much do we owe suppliers?", ["payables"]),
    ("Is any TDS still to deposit?", ["tds"]),
    ("Which returns are overdue?", ["compliance"]),
    ("What is the profit this year?", []),
    ("What is the limit under section 80C?", []),
])
def test_the_words_of_the_question_choose_the_lookups(question, keys):
    assert book_lookups.chosen(question) == keys


# ── The figure check ─────────────────────────────────────────────────────────

def test_every_way_of_writing_a_rupee_amount_is_read():
    assert book_lookups.amounts_in("₹1,23,456.78 and Rs 500 and Rs. 2,000.5") == [12345678, 50000, 200050]
    assert book_lookups.amounts_in("about 1.2 lakh, 3 crore and 750 rupees") == [12_000_000, 3_000_000_000, 75_000]
    assert book_lookups.amounts_in("GSTR-1 is due on the 11th of 2026.") == []


def _fact(*amounts):
    return [book_lookups.Fact("receivables", "What customers owe",
                              [book_lookups._line(f"line {i}", a) for i, a in enumerate(amounts)])]


def test_a_figure_from_the_books_passes_to_the_paise_or_the_whole_rupee_and_any_other_does_not():
    facts = _fact(12345678, 50000)
    assert book_lookups.ungrounded("Customers owe ₹1,23,456.78.", facts, []) == []
    assert book_lookups.ungrounded("Customers owe about ₹1,23,457.", facts, []) == []
    assert book_lookups.ungrounded("Customers owe ₹1,23,456.", facts, []) == []
    assert book_lookups.ungrounded("Together that is ₹1,23,956.78.", facts, []) == [12395678]
    assert book_lookups.ungrounded("Net profit is Rs 13,67,200.00.", facts, ["BOOKS: net profit Rs 13,67,200.00"]) == []


# ── Which firms read their books ─────────────────────────────────────────────

def test_against_a_database_only_a_named_firm_reads_its_books(monkeypatch):
    from core import db_provider
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: object())
    monkeypatch.delenv("AI_BOOK_LOOKUP_FIRMS", raising=False)
    assert book_lookups.enabled_for("firm-1") is False
    monkeypatch.setenv("AI_BOOK_LOOKUP_FIRMS", "demo-firm, firm-1")
    assert book_lookups.enabled_for("firm-1") is True and book_lookups.enabled_for("firm-2") is False
    monkeypatch.setattr(db_provider, "service_db_or_none", lambda: None)
    assert book_lookups.enabled_for("anyone") is True


# ── A lookup reads real columns ──────────────────────────────────────────────

def test_the_gst_lookup_reads_the_latest_return_of_each_registration():
    db = SchemaCheckedDB({"gstr3b_returns": [
        {"id": "r1", "firm_id": "f", "client_id": "c", "gstin": "G1", "period": "102026", "status": "filed",
         "tax_liability_paise": 100, "itc_claimed_paise": 40, "net_tax_paise": 60, "cash_payable_paise": 60, "created_at": "2026-11-01"},
        {"id": "r2", "firm_id": "f", "client_id": "c", "gstin": "G1", "period": "112026", "status": "draft",
         "tax_liability_paise": 200, "itc_claimed_paise": 50, "net_tax_paise": 150, "cash_payable_paise": 150, "created_at": "2026-12-01"},
        {"id": "r3", "firm_id": "f", "client_id": "other", "gstin": "G9", "period": "112026", "status": "draft",
         "tax_liability_paise": 999, "itc_claimed_paise": 9, "net_tax_paise": 990, "cash_payable_paise": 990, "created_at": "2026-12-01"},
    ]})
    fact = book_lookups.gst_position("f", "c", db)
    assert fact.unread is None
    amounts = [line["amount_paise"] for line in fact.lines]
    assert amounts == [200, 50, 150, 150]
    assert all("11/2026" in line["label"] for line in fact.lines)


def test_a_lookup_that_fails_is_said_in_words_and_the_others_still_run(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(book_lookups, "gst_position", boom)
    monkeypatch.setattr(book_lookups, "payables", lambda firm, cid, db: book_lookups.Fact("payables", "Payables", [book_lookups._line("Total", 5)]))
    from datetime import date
    facts = _REAL_RUN(["gst", "payables"], "f", "c", object(), date(2026, 12, 13))
    assert facts[0].unread and "could not be read" in facts[0].unread
    assert facts[1].lines[0]["amount_paise"] == 5


def test_a_lookup_the_person_may_not_read_is_not_run_and_says_so(monkeypatch):
    from datetime import date
    ran = []
    for key, name in (("receivables", "receivables"), ("payables", "payables"), ("tds", "tds_this_month"), ("compliance", "overdue_obligations"), ("gst", "gst_position")):
        monkeypatch.setattr(book_lookups, name, lambda *a, _k=key, **k: ran.append(_k) or book_lookups.Fact(_k, _k, [book_lookups._line("Total", 5)]))
    held = {("gst", "read"), ("tds", "read"), ("compliance", "read")}
    facts = _REAL_RUN(list(book_lookups.WORDS), "f", "c", object(), date(2026, 12, 13), may=lambda r, a: (r, a) in held)
    assert ran == ["gst", "tds", "compliance"]
    withheld = {f.key: f for f in facts if f.unread}
    assert set(withheld) == {"receivables", "payables"}
    assert all(f.unread == book_lookups.NOT_THEIRS and f.lines == [] for f in withheld.values())
    assert set(book_lookups.ASKS) == set(book_lookups.TITLES) == set(book_lookups.WORDS), "a lookup added later says what it asks"


def test_a_person_blocked_from_the_books_is_not_told_them_by_the_ai(monkeypatch):
    """The statements' own routes refuse a Reviewer, and anybody a Partner has blocked. The AI was given the same totals and could say them."""
    asked = []

    class Service:
        def profit_loss(self, *a):
            asked.append("pl")
            return {"revenue": {"total_paise": 5}, "net_profit_paise": 1}

        def balance_sheet(self, *a):
            asked.append("bs")
            return {"total_assets_paise": 7}

    import services.reporting_engine as engine
    monkeypatch.setattr(engine, "scoped_reporting_service", lambda user: Service())
    reviewer = {"role": "Reviewer", "firm_id": "f"}
    blocked = {"role": "Executive", "firm_id": "f", "permission_overrides": {"accounting:read": False}}
    for user in (reviewer, blocked):
        said = _REAL_BOOKS_BRIEF("c", user)
        assert "not part of this person's access" in said and "Rs " not in said
    assert asked == [], "the books were read for somebody who may not read them"
    assert "revenue Rs 0.05" in _REAL_BOOKS_BRIEF("c", {"role": "Executive", "firm_id": "f"})


def test_the_module_only_reads():
    src = pathlib.Path(book_lookups.__file__).read_text(encoding="utf-8")
    chains = re.findall(r"\.table\(.*?\.execute\(\)", src, re.S) + re.findall(r"\.table\(.*?key=", src, re.S)
    assert chains, "no database read was found: the scan is blind"
    for chain in chains:
        assert not re.search(r"\.(insert|update|upsert|delete)\(", chain), chain
    assert ".rpc(" not in src


# ── The route ────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def store(monkeypatch):
    monkeypatch.setattr(repo_mod, "_USE_MOCK", True)
    convs, msgs = list(MOCK_CONVERSATIONS), list(MOCK_MESSAGES)
    MOCK_CONVERSATIONS.clear()
    MOCK_MESSAGES.clear()
    import core.authz as authz
    monkeypatch.setattr(authz, "assert_client_access", lambda user, cid: None)
    monkeypatch.setattr(assistant_router, "_client_brief", lambda cid, user: None)
    monkeypatch.setattr(assistant_router, "_books_brief", lambda cid, user: "BOOKS: net profit Rs 13,67,200.00")
    monkeypatch.setattr(book_lookups, "run", lambda keys, firm, cid, db, today, may=None, question="": _fact(12345678))
    yield
    MOCK_CONVERSATIONS[:] = convs
    MOCK_MESSAGES[:] = msgs


def _says(text):
    return lambda req: httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                                                 "usage": {"total_tokens": 10}})


def test_a_reply_that_states_the_books_figure_is_shown_with_the_facts(groq, client):
    groq.respond = _says("Customers owe ₹1,23,456.78 in all.")
    r = client.post("/api/assistant", json={"question": "Who owes us money?", "client_id": CLIENT})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["answer"] == "Customers owe ₹1,23,456.78 in all." and data["withheld"] is False
    assert data["facts"][0]["lines"][0]["amount_paise"] == 12345678
    system = [m["content"] for m in groq.sent[-1]["messages"] if m["role"] == "system"]
    assert any("FIGURES READ FROM THIS CLIENT'S BOOKS" in s and "Rs 1,23,456.78" in s for s in system)


def test_a_reply_that_names_another_figure_is_withheld_and_so_is_the_stored_turn(groq, client):
    groq.respond = _says("Customers owe about ₹2,00,000.")
    data = client.post("/api/assistant", json={"question": "Who owes us money?", "client_id": CLIENT}).json()["data"]
    assert data["withheld"] is True and data["answer"] == book_lookups.WITHHELD
    stored = [m["content"] for m in ai_copilot_repo.list_messages(data["conversation_id"], firm_id=PARTNER["firm_id"]) if m["role"] == "assistant"]
    assert stored == [book_lookups.WITHHELD]


def test_a_question_that_names_nothing_in_the_books_reads_nothing(groq, client, monkeypatch):
    monkeypatch.setattr(book_lookups, "run", lambda *a, **k: pytest.fail("a lookup ran for a question about the law"))
    groq.respond = _says("The limit is Rs 1,50,000.")
    data = client.post("/api/assistant", json={"question": "What is the limit under section 80C?", "client_id": CLIENT}).json()["data"]
    assert data["facts"] == [] and data["withheld"] is False and data["answer"] == "The limit is Rs 1,50,000."


def test_a_firm_not_named_reads_no_books(groq, client, monkeypatch):
    monkeypatch.setattr(book_lookups, "enabled_for", lambda firm_id: False)
    monkeypatch.setattr(book_lookups, "run", lambda *a, **k: pytest.fail("a lookup ran for a firm not named"))
    groq.respond = _says("I cannot see that.")
    data = client.post("/api/assistant", json={"question": "Who owes us money?", "client_id": CLIENT}).json()["data"]
    assert data["facts"] == [] and data["withheld"] is False
