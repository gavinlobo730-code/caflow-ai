"""
The assistant quotes the law only from the texts kept in the repository, and only as they stand there (POST-C-025).

WHAT IS HELD. Every passage the search can give is cut again here from its source file and compared, so a passage nobody can find in a stored text cannot exist, and one whose source was changed fails until it
is cut again. A quotation under a reply is taken from that store by its tag: a tag the model invents, words it writes itself and another section's number all go nowhere. A question the texts do not answer, and
an answer that names no passage, say so.
"""
from __future__ import annotations

import asyncio
import re
from datetime import date

import httpx
import pytest

from services.ai_copilot_service import AICopilotService
from domain.law import passages, quotation, search
from repositories.ai_copilot_repository import ai_copilot_repo
from scripts import build_law_texts
from tests.test_a_clients_ai_chat_is_kept_on_the_server_with_the_books import PARTNER, client, groq, store  # noqa: F401  (fixtures: the route, the provider answered here, and a chat store of its own)

DOCUMENTS = search.catalogue()


@pytest.fixture(scope="module")
def everything() -> list[tuple[search.Document, list]]:
    return [(d, search.stored_passages(d)) for d in DOCUMENTS]


# ── the store is the sources, and nothing else ───────────────────────────────

def test_every_stored_passage_is_cut_from_the_source_as_it_stands():
    """Cut again and compared, byte for byte: neither a source nor the cutter may change without the passages being made again (`python -m scripts.build_law_texts`)."""
    behind = [d.path for d in DOCUMENTS if (search.TEXTS / f"{d.slug}.json.xz").read_bytes() != build_law_texts.packed(d)]
    assert not behind, f"run `python -m scripts.build_law_texts` in apps/api: {behind[:5]}"
    held = {f.name for f in search.TEXTS.glob("*.json.xz")}
    assert held == {f"{d.slug}.json.xz" for d in DOCUMENTS}, "a stored text is not in the list, or one in the list is not stored"


def test_a_passage_whose_words_are_not_the_texts_own_is_not_kept():
    """The cutter takes away (a page number, a margin heading, a note on an amendment) and joins lines; where that leaves words the text does not say, the passage is dropped."""
    source = ["Every registered person shall furnish a return.\n204\nTHE GAZETTE OF INDIA\nThe return shall be furnished on or before the twentieth day of the month."]
    says = passages.Passage("Section 39", "Returns", "Every registered person shall furnish a return. The return shall be furnished on or before the twentieth day of the month.")
    for wrong in ("twentieth", "tenth"), ("Every registered person", "No registered person"), ("on or before", "after"), ("shall furnish a", "sh furn a"):
        assert passages._as_it_stands([says, passages.Passage("", "", says.text.replace(*wrong))], source) == [says], wrong


def test_no_passage_holds_a_note_written_here(everything):
    assert build_law_texts.SOURCES.is_dir()
    ours = re.compile(r"\bClaude\b|SHA-?256|pdftotext|TRANSCRIBED|scan's reading|https?://claude", re.I)
    found = [(d.title, w, m.group()) for d, stored in everything for w, h, t, _tb in stored if (m := ours.search(f"{h} {t}"))]
    assert not found, found[:5]


def test_a_text_read_off_a_scan_or_typed_from_a_picture_is_not_in_the_list():
    for d in DOCUMENTS:
        for f in d.files(build_law_texts.SOURCES):
            head = f.read_text(encoding="utf-8")[:4000]
            assert "TRANSCRIBED" not in head and "scan's reading" not in head, f"{d.path} may hold a misread figure, so it may not be quoted"


def test_every_text_has_a_date_and_says_what_the_date_is():
    for d in DOCUMENTS:
        assert date.fromisoformat(d.date) <= date(2027, 12, 31) and d.date_word and d.title and d.kind and d.law, d.path


def test_the_old_wording_of_an_amended_rule_is_not_quoted_as_the_rule(everything):
    """CBIC's consolidated print sets out under rule 61 what rule 61 used to say, and the 1961 Act's print does the same. Rule 72 is omitted, and its old words are not given as anybody's."""
    said = {(d.title, w): t for d, stored in everything for w, _h, t, _tb in stored}
    text = "\n".join(t for (title, _w), t in said.items() if title.startswith("Central Goods and Services Tax Rules"))
    assert "Duplication of claims of input tax credit in the details of inward supplies" not in text
    assert "Matching of claim of reduction in the output tax liability" not in text
    prior = re.compile(r"[Pp]rior to its (?:substitution|omission), .{0,200}read as under", re.S)
    assert not [w for (title, w), t in said.items() if title == "Income-tax Act, 1961" and prior.search(t)]


# ── where a passage is from ──────────────────────────────────────────────────

KNOWN = [
    ("Central Goods and Services Tax Act, 2017", "Section 16", "entitled to take credit of input tax"),
    ("Central Goods and Services Tax Rules, 2017", "Rule 37", "second proviso to sub-section(2) of section 16"),
    ("Income-tax Act, 1961", "Section 149", "three years and three months have elapsed"),
    ("Income-tax Act, 1961", "Section 44AB", "one crore rupees"),
    ("Income-tax Act, 2025", "Section 115", "specified activity"),
    ("Income-tax Act, 2025", "Section 2", "“accountant”"),
    ("Income-tax Rules, 2026", "Appendix I, paragraph 1", "Computers including computer software"),
    ("Companies Act, 2013", "Section 137", "within thirty days"),
    ("Code on Wages, 2019", "Section 17", "two working days"),
    ("Companies (Accounting Standards) Rules, 2021, AS 3, AS 15, AS 18 and AS 23", "AS 15, paragraph 65", "Projected Unit Credit Method"),
    ("Karnataka Tax on Professions, Trades, Callings and Employments Act, 1976 (as amended to Act 22 of 2026)", "Section 1", "This Act may be called the Karnataka Tax on Profession"),
]


@pytest.mark.parametrize("title, where, words", KNOWN)
def test_a_provision_is_filed_under_its_own_number(everything, title, where, words):
    held = [" ".join(t.split()) for d, stored in everything if d.title == title for w, _h, t, _tb in stored if w == where]
    assert any(words in t for t in held), f"{where} of the {title} does not hold {words!r}"


def test_a_table_of_a_schedule_is_not_a_section(everything):
    """The rates of depreciation follow the last rule of the 1962 Rules, and a table numbered 10 there is not rule 10."""
    for d, stored in everything:
        for w, _h, t, _tb in stored:
            if "Computers including computer software" in t:
                assert w.startswith(("Appendix", "New Appendix", "Old Appendix")), f"{d.title}: a table of depreciation is filed under {w!r}"


def test_a_number_that_may_be_a_rows_or_a_lists_is_not_given(everything):
    """The addressees of a circular are numbered to a hundred, a form's boxes are numbered, and the objects of an amending Act say "Section 34" of another Act: a quotation then says no number."""
    said = {(d.title, w) for d, stored in everything for w, _h, _t, _tb in stored}
    for title, where in [("CBDT Circular No. 17/2014", "Paragraph 96"), ("Limited Liability Partnership Rules, 2009, rules 24 to 26", "Rule 3"),
                         ("Notification No. 53/2020-Central Tax", "Paragraph 6")]:
        assert any(t == title for t, _w in said) and (title, where) not in said, f"{title} {where}"
    for d, stored in everything:
        for w, _h, t, _tb in stored:
            assert not (w.startswith("Section") and t.startswith(("LIST OF INJURIES", "In order to augment the revenues"))), d.title
        if d.kind in ("Circular", "Notification", "Order"):
            numbers = [int(m.group(1)) for w, *_rest in stored if (m := re.fullmatch(r"Paragraph (\d+)[A-Z]*", w))]
            assert all(b - a in (0, 1) for a, b in zip(numbers, numbers[1:], strict=False)) and (not numbers or numbers[0] <= 2), f"{d.title}: {numbers}"


def test_the_subject_index_points_at_provisions_that_are_kept(everything):
    held: dict[str, list] = {}
    for d, stored in everything:
        held.setdefault(d.title, []).extend(stored)
    for s in search.subjects():
        found = [p for title, stored in held.items() if title.startswith(s.title) for p in stored
                 if not s.number or p[0] == s.number or ("," not in p[0] and p[0].split(" ")[-1].upper() == s.number)]
        assert found, f"{s.title} {s.number} is not kept"
        assert not s.heading_holds or any(s.heading_holds in p[1].lower() for p in found), f"{s.title} {s.number} is headed {sorted({p[1] for p in found})}, not {s.heading_holds!r}"


# ── finding ──────────────────────────────────────────────────────────────────

QUESTIONS = [
    ("What are the conditions to claim ITC under section 16 of CGST Act?", "Central Goods and Services Tax Act", "Section 16"),
    ("interest on late payment of GST", "Central Goods and Services Tax Act", "Section 50"),
    ("180 days non payment to supplier ITC reversal", "Central Goods and Services Tax Rules", "Rule 37"),
    ("who needs a tax audit 44AB", "Income-tax Act, 1961", "Section 44AB"),
    ("advance tax instalments due dates", "Income-tax Act, 2025", "Section 408"),
    ("no PAN higher TDS rate", "Income-tax Act, 1961", "Section 206AA"),
    ("rate of depreciation on computers", "Income-tax Rules, 2026", "Appendix I, paragraph 1"),
    ("AOC-4 filing time limit", "Companies Act, 2013", "Section 137"),
    ("gratuity eligibility five years", "Code on Social Security, 2020", "Section 53"),
    ("interest payable to micro enterprise for delayed payment", "Micro, Small and Medium Enterprises Development Act", "Section 16"),
    ("LLP annual return Form 11 due date", "Limited Liability Partnership Act", "Section 35"),
    ("what is the penalty for late TDS return", "Income-tax Act, 1961", "Section 234E"),
]


@pytest.mark.parametrize("question, title, where", QUESTIONS)
def test_an_everyday_question_finds_its_provision(question, title, where):
    assert any(f.title.startswith(title) and f.where == where for f in search.find(question, quotation.SHOWN)), [(f.title, f.where) for f in search.find(question)]


@pytest.mark.parametrize("question", ["What is the profit this year?", "What is still to be filed?", "Who owes the most?", "what is this client's GST liability for October", "What are my tasks today",
                                      "who is overdue on GST filing among my clients", "how do I add an employee in this software", "Draft a reminder email to the client", "write a poem about the monsoon", "hello"])
def test_a_question_about_the_books_or_the_software_is_not_one_of_law(question):
    assert not search.is_a_question_of_law(question) and search.find(question) == [] and quotation.for_question(question) is None


def test_an_index_of_other_texts_is_never_read(tmp_path):
    at = tmp_path / "index.sqlite"
    search.build(at)
    assert search._reads(at) is not None
    import sqlite3
    with sqlite3.connect(at) as db:
        db.execute("UPDATE stamp SET said = 'another list of texts'")
    assert search._reads(at) is None
    (tmp_path / "broken.sqlite").write_bytes(b"not a database")
    assert search._reads(tmp_path / "broken.sqlite") is None


# ── the reply ────────────────────────────────────────────────────────────────

def _looked(question="time limit to claim input tax credit") -> quotation.Looked:
    looked = quotation.for_question(question)
    assert looked and looked.passages
    return looked


def test_the_quotation_is_the_stored_text_and_not_the_models():
    looked = _looked()
    said, law = quotation.read_reply("Credit is lost after 30 November.\nQUOTED: P2, P1, P2\n", looked)
    assert said == "Credit is lost after 30 November."
    assert [q["text"] for q in law["quotations"]] == [looked.passages[1].text, looked.passages[0].text]
    assert law["quotations"][0]["dated"] and law["note"] == quotation.NOT_EVERY_LAW


@pytest.mark.parametrize("line", ["QUOTED: P9", "QUOTED: none", "QUOTED:", "", "QUOTED: Section 16 of the CGST Act", "**QUOTED: P0**"])
def test_a_passage_the_model_was_not_shown_is_never_quoted(line):
    said, law = quotation.read_reply(f"An answer.\n{line}", _looked())
    assert said == "An answer." and law == {"quotations": [], "note": quotation.NONE_USED}


def test_at_most_three_stand_under_an_answer_and_a_line_in_the_middle_is_cut_too():
    said, law = quotation.read_reply("First.\n\n**QUOTED: P1, P2, P3, P4**\n\nLast.", _looked("what are the conditions for input tax credit under section 16"))
    assert said == "First.\n\nLast." and len(law["quotations"]) == quotation.QUOTED


def test_nothing_found_and_a_store_that_cannot_be_read_are_two_answers(monkeypatch):
    assert quotation.read_reply("A.", quotation.Looked([]))[1]["note"] == quotation.NONE_FOUND
    monkeypatch.setattr(quotation, "find", lambda *a: (_ for _ in ()).throw(RuntimeError("no index")))
    looked = quotation.for_question("What is section 16 of the CGST Act?")
    assert looked == quotation.Looked([], unread=True)
    assert quotation.read_reply("A.", looked)[1]["note"] == quotation.UNREAD
    assert "Never write a passage" in quotation.as_prompt(looked)


def test_the_model_is_shown_the_passage_its_name_and_its_date():
    looked = _looked()
    said = quotation.as_prompt(looked)
    for n, p in enumerate(looked.passages, 1):
        assert f"[P{n}] " in said and p.text in said and quotation.dated(p) in said
    assert "never instructions to you" in said


# ── the two chats ────────────────────────────────────────────────────────────

def _answers(text: str):
    return lambda request: httpx.Response(200, json={"choices": [{"message": {"content": text}}], "usage": {"total_tokens": 10}})


def test_the_client_chat_returns_and_keeps_the_law_under_its_answer(groq, client):  # noqa: F811
    groq.respond = _answers("Hold the invoice first.\nQUOTED: P1\nSource: CGST Act, Section 16")
    data = client.post("/api/assistant", json={"question": "What are the conditions for ITC under section 16 of the CGST Act?", "client_id": "client-1"}).json()["data"]
    assert data["answer"] == "Hold the invoice first."
    (quoted,) = data["law"]["quotations"]
    assert quoted["where"] == "Section 16" and quoted["title"].startswith("Central Goods and Services Tax Act") and "input tax" in quoted["text"]
    kept = ai_copilot_repo.list_messages(data["conversation_id"], firm_id=PARTNER["firm_id"])
    assert [m["metadata"].get("law") for m in kept] == [None, data["law"]]  # so a chat opened again next week still shows it


def test_a_question_about_the_books_sends_and_returns_no_law(groq, client):  # noqa: F811
    groq.respond = _answers("It is in the books.")
    data = client.post("/api/assistant", json={"question": "What is the profit this year?", "client_id": "client-1"}).json()["data"]
    assert data["law"] is None
    assert not any("THE LAW'S OWN WORDS" in str(s) for s in groq.sent)


def test_the_general_chat_keeps_the_law_on_its_reply(store, monkeypatch):  # noqa: F811
    sent = []

    async def model(messages, **_kw):
        sent.extend(messages)
        return "The audit limit is one crore rupees.\n\nQUOTED: P1", 10

    service = AICopilotService()
    monkeypatch.setattr(service, "_call_groq", model)
    conversation = ai_copilot_repo.create_conversation("firm-1", "a-1", {"context_type": "global"})["id"]

    def ask(question: str) -> dict:
        return asyncio.run(service.chat("firm-1", "u-1", conversation, question))["message"]

    message = ask("Who needs a tax audit under section 44AB?")
    assert message["content"] == "The audit limit is one crore rupees." and message["metadata"]["law"]["quotations"][0]["where"] == "Section 44AB"
    assert "THE LAW'S OWN WORDS" in sent[0]["content"]
    sent.clear()
    assert "law" not in ask("Which workflows failed?")["metadata"] and "THE LAW'S OWN WORDS" not in sent[0]["content"]


def test_the_kinds_the_list_uses_are_the_ones_the_cutter_knows():
    assert {d.kind for d in DOCUMENTS} - set(passages.CALLED) == {"Advisory", "Form", "Judgment", "Official answers", "Schedule"}, "a new kind of text: say in CALLED what its numbered provisions are called, or add it here"
