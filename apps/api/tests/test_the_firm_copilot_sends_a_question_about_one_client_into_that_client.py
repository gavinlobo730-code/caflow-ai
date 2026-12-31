"""The firm copilot answers questions about the whole firm, and sends a question about one client into that client (POST-A-646).

The owner's decision of the night of 6 to 7 December 2026 (IST). The firm copilot's context is counts with no names, so a
question naming a client could only be answered from figures that are not that client's. These hold:
  * a question that names one of the caller's clients, as whole words, is answered with the product's own sentence and the
    clients it named, the model is not called and the question is not sent anywhere;
  * a client the caller may not open is never matched, and a short name is never looked for;
  * a firm-wide answer carries the screens behind its figures, each a screen that exists.
"""
from __future__ import annotations

import asyncio
import pathlib

import pytest

import services.ai_copilot_service as svc
from domain.ai.firm_or_client_question import FIRM_SCREENS, clients_named, firm_screens

CLIENTS = [{"id": "c1", "client_name": "Demo Fabrication Works Private Limited"},
           {"id": "c2", "client_name": "Sharma Traders"},
           {"id": "c3", "client_name": "AB"}]


@pytest.mark.parametrize("question, ids", [
    ("Is GSTR-3B for Sharma Traders filed?", ["c2"]),
    ("what does sharma  traders owe", ["c2"]),
    ("How many returns are overdue across the firm?", []),
    ("Is AB late?", []),                                     # a two-letter name is never looked for
    ("Sharma Tradersx", []),                                 # whole words only
    # A name typed short or with a plural (12-12-2026, IST): the owner asked "what is the profit of the demo fabrications this
    # month" and the check missed it, so the model answered with a table of blanks.
    ("Okay what is the profit of the demo fabrications this momth", ["c1"]),
    ("profit of Demo Fabrication Works", ["c1"]),
    ("Demo Fabrication's receivables", ["c1"]),
    ("what does sharma owe", []),                            # one word left after the trade word is never matched alone
    ("is the demo working", []),                             # one word of a longer name is not the name
    ("fabrication rules under GST", []),
])
def test_which_questions_name_a_client(question, ids):
    assert [c["id"] for c in clients_named(question, CLIENTS)] == ids


class _Repo:
    def __init__(self):
        self.added = []

    def add_message(self, firm_id, conversation_id, role, content, tokens_used=None, metadata=None, model_used=None):
        m = {"id": f"m{len(self.added)}", "role": role, "content": content, "metadata": metadata or {}}
        self.added.append(m)
        return m

    def list_messages(self, conversation_id, limit=20, *, firm_id):
        return list(self.added)


@pytest.fixture
def service(monkeypatch):
    s = svc.AICopilotService.__new__(svc.AICopilotService)
    s._repo = _Repo()
    called = []

    async def _call(messages):
        called.append(messages)
        return "There are 3 overdue filings.", 10
    monkeypatch.setattr(s, "_call_groq", _call)
    monkeypatch.setattr(s, "_build_context", lambda *a, **k: "CONTEXT")
    monkeypatch.setattr(s, "_generate_suggestions", lambda *a, **k: [])
    monkeypatch.setattr(svc, "_get_client_repo", lambda: type("R", (), {"find_all": staticmethod(lambda firm_id: CLIENTS)}))
    return s, called


def _chat(s, question, allowed=None):
    return asyncio.run(s.chat(firm_id="F", user_id="u", conversation_id="conv", user_message=question,
                              context_type="global", allowed_client_ids=allowed))


def test_a_question_about_a_client_is_sent_into_the_client_and_never_to_the_model(service):
    s, called = service
    out = _chat(s, "Is GSTR-3B for Sharma Traders filed?")
    assert not called, "the question went to the model"
    assert out["ask_inside_client"] == [{"id": "c2", "client_name": "Sharma Traders"}]
    assert "Sharma Traders" in out["message"]["content"] and "the AI inside Sharma Traders reads its books" in out["message"]["content"]
    assert out["message"]["metadata"]["ask_inside_client"] == out["ask_inside_client"]


def test_a_client_the_caller_may_not_open_is_never_matched(service):
    s, called = service
    out = _chat(s, "Is GSTR-3B for Sharma Traders filed?", allowed={"c1"})
    assert called and "ask_inside_client" not in out


def test_a_firm_question_is_answered_with_the_screens_behind_its_figures(service):
    s, called = service
    out = _chat(s, "How many filings are overdue?")
    assert called
    assert out["links"] == firm_screens("global") and out["message"]["metadata"]["links"] == out["links"]
    assert {l["href"] for l in out["links"]} >= {"/deadlines", "/tasks"}


def test_every_screen_a_link_names_exists():
    app = pathlib.Path(__file__).resolve().parents[2] / "web" / "app"
    for _, href, _ in FIRM_SCREENS:
        assert (app / href.strip("/") / "page.tsx").is_file(), href


def test_the_firm_copilot_is_told_it_has_no_clients_books_and_how_to_read_this_month():
    """The owner's question of 12-12-2026 (IST) reached the model under a short name, and the reply was a table of blank figures
    "to be pulled from the client's sales ledger", for April when it was December. The brief now says it holds no client's
    figures, must not draw a template of blanks, and reads "this month" from the DATE line."""
    prompt = svc._system_prompt()
    assert "You hold no single client's books" in prompt
    assert "Never draw a table, layout or template of blank or" in prompt
    assert '"this month"' in prompt and "DATE line" in prompt


def test_the_hand_over_says_in_plain_words_where_to_ask():
    """The owner's design of 12-12-2026 (IST): a question about one client asked of the firm AI is handed to that client's AI,
    said plainly, with a button beside it on the screen."""
    from domain.ai.firm_or_client_question import ask_inside_the_client
    one = ask_inside_the_client([{"id": "c1", "client_name": "Demo Fabrication Works Private Limited"}])
    assert one.startswith("This question is about Demo Fabrication Works Private Limited.")
    assert "the AI inside Demo Fabrication Works Private Limited reads its books" in one and "your question goes with you" in one
    two = ask_inside_the_client([{"id": "c1", "client_name": "A Co"}, {"id": "c2", "client_name": "B Co"}])
    assert "more than one client" in two and "Choose the client below" in two
