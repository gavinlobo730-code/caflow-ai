"""What a client is asked, and what an answer may be (POST-A-207). Pure: the shape of a list of questions, what stops an answer, and the lines a person reads.

A LIST IS DATA AND THIS IS ITS GRAMMAR. A question has a kind (yes or no, words, an amount, a number, a date, one of several, files), may be asked only where an
earlier question was answered a certain way, and may name the piece of work its answer makes for whoever prepares the return. The two lists the product comes with
(`questionnaire_lists`) and the ones a firm writes are the same shape and go through the same `problem_with`.

AN ANSWER THAT IS NOT GIVEN IS SAID AS NOT GIVEN. A line says "Not answered", never a zero or a no, and a question nobody was asked (its condition was not met) is
left out rather than shown empty. An answer to a question that is no longer asked is dropped when it is sent: it belongs to a question the client took back.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Optional

from domain.day_text import day_text
from domain.money_sentence import rupee_text

KINDS: dict[str, str] = {
    "yes_no": "Yes or no", "words": "Their own words", "amount": "An amount in rupees", "number": "A number", "date": "A date", "choice": "One of several",
    "files": "Files to send",
}
PURPOSES: dict[str, str] = {"itr": "Income-tax return", "gst": "Month's GST", "other": "Something else"}
MAX_QUESTIONS, MAX_CHOICES, WORDS_LIMIT, ANSWER_LIMIT, FILES_PER_QUESTION = 80, 12, 300, 2000, 10
#: Ten thousand crore rupees in paise: above it a figure is a slip of the keyboard.
MAX_PAISE = 10 ** 13
_KEY = re.compile(r"^[a-z0-9_]{1,40}$")
_PLAIN = re.compile(r"^\d{1,12}(\.\d{1,3})?$")
NOT_ANSWERED = "Not answered"


class CannotBeTaken(ValueError):
    """An answer, or a list, that cannot be used; the message is for the person who gave it."""


# ── a list ────────────────────────────────────────────────────────────────────

def problem_with(questions: Any) -> Optional[str]:
    """Why a list cannot be sent, in words, or None."""
    if not isinstance(questions, list) or not questions:
        return "Add at least one question."
    if len(questions) > MAX_QUESTIONS:
        return f"A list holds at most {MAX_QUESTIONS} questions."
    earlier: dict[str, dict] = {}
    for n, q in enumerate(questions, 1):
        problem = _question_problem(q, earlier)
        if problem:
            return f"Question {n}: {problem}"
        earlier[q["key"]] = q
    return None


def _question_problem(q: Any, earlier: dict[str, dict]) -> Optional[str]:
    if not isinstance(q, dict) or not _KEY.match(str(q.get("key") or "")):
        return "it has no name of its own."
    if q["key"] in earlier:
        return "it has the same name as an earlier one."
    if q.get("kind") not in KINDS:
        return "choose how it is answered."
    if not str(q.get("words") or "").strip():
        return "write the question."
    if any(len(str(q.get(k) or "")) > WORDS_LIMIT for k in ("words", "help", "section", "work")):
        return f"its words are at most {WORDS_LIMIT} characters."
    if q["kind"] == "choice":
        choices = q.get("choices")
        if not isinstance(choices, list) or not 2 <= len(choices) <= MAX_CHOICES or any(not str(c).strip() for c in choices) or len(set(choices)) != len(choices):
            return f"give it 2 to {MAX_CHOICES} different choices."
    return _condition_problem(q.get("only_if"), earlier)


def _condition_problem(only_if: Any, earlier: dict[str, dict]) -> Optional[str]:
    if only_if is None:
        return None
    asked = earlier.get(str((only_if or {}).get("key"))) if isinstance(only_if, dict) else None
    if asked is None:
        return "it can depend only on an earlier question."
    allowed = ("yes", "no") if asked["kind"] == "yes_no" else tuple(asked.get("choices") or ()) if asked["kind"] == "choice" else ()
    if only_if.get("is") not in allowed:
        return "it can depend only on a yes, a no or a choice."
    return None


def as_kept(questions: Iterable[dict]) -> list[dict]:
    """The questions with only what a question may carry, so a list is never stored with something nobody reads."""
    kept = []
    for q in questions:
        out = {"key": q["key"], "kind": q["kind"], "words": str(q["words"]).strip(), "required": bool(q.get("required"))}
        for k in ("section", "help", "work"):
            if str(q.get(k) or "").strip():
                out[k] = str(q[k]).strip()
        if q["kind"] == "choice":
            out["choices"] = [str(c).strip() for c in q["choices"]]
        if q.get("only_if"):
            out["only_if"] = {"key": q["only_if"]["key"], "is": q["only_if"]["is"]}
        kept.append(out)
    return kept


# ── the answers ───────────────────────────────────────────────────────────────

def asked(questions: Iterable[dict], answers: dict) -> list[dict]:
    """The questions this client is asked, given what they have answered: one that depends on an earlier one is asked only where that one was asked and says so."""
    out: list[dict] = []
    keys: set[str] = set()
    for q in questions:
        only = q.get("only_if")
        if only and (only["key"] not in keys or answers.get(only["key"]) != only["is"]):
            continue
        keys.add(q["key"])
        out.append(q)
    return out


def taken(questions: list[dict], given: Any, held_files: Iterable[str]) -> dict:
    """The answers as they are kept, or the sentence that says which one cannot be. `held_files` are the documents this client has sent for this list: an answer may
    name only those."""
    if not isinstance(given, dict):
        raise CannotBeTaken("The answers could not be read.")
    by_key = {q["key"]: q for q in questions}
    mine = set(held_files)
    out: dict[str, Any] = {}
    for key, value in given.items():
        q = by_key.get(key)
        if q is None or value is None or value == "" or value == []:
            continue
        out[key] = _one(q, value, mine)
    return out


def _one(q: dict, value: Any, mine: set[str]) -> Any:
    kind, words = q["kind"], q["words"]
    if kind == "yes_no" and value in ("yes", "no"):
        return value
    if kind == "choice" and value in q["choices"]:
        return value
    if kind == "words" and isinstance(value, str):
        if len(value) > ANSWER_LIMIT:
            raise CannotBeTaken(f"\"{words}\": write at most {ANSWER_LIMIT} characters.")
        return value.strip()
    if kind == "amount" and isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_PAISE:
        return value
    if kind == "number" and isinstance(value, str) and _PLAIN.match(value.strip()):
        return value.strip()
    if kind == "date" and _is_day(value):
        return value
    if kind == "files" and isinstance(value, list) and all(isinstance(v, str) for v in value):
        if len(value) > FILES_PER_QUESTION:
            raise CannotBeTaken(f"\"{words}\": send at most {FILES_PER_QUESTION} files.")
        return [v for v in dict.fromkeys(value) if v in mine]
    raise CannotBeTaken(f"\"{words}\": that answer could not be read.")


def _is_day(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        # Not a day: the caller refuses it by name, in the question's own words.
        return False


def to_send(questions: list[dict], answers: dict) -> dict:
    """The answers of the questions still asked, or which one must be answered first."""
    live = asked(questions, answers)
    missing = [q["words"] for q in live if q.get("required") and answers.get(q["key"]) in (None, "", [])]
    if missing:
        more = f" and {len(missing) - 1} more" if len(missing) > 1 else ""
        raise CannotBeTaken(f"Please answer \"{missing[0]}\"{more} before you send this.")
    kept = {q["key"]: answers[q["key"]] for q in live if answers.get(q["key"]) not in (None, "", [])}
    if not kept:
        raise CannotBeTaken("There is nothing to send yet: answer at least one question.")
    return kept


# ── what a person reads ───────────────────────────────────────────────────────

def _said(q: dict, value: Any, file_names: dict[str, str]) -> str:
    if value in (None, "", []):
        return NOT_ANSWERED
    kind = q["kind"]
    if kind == "yes_no":
        return "Yes" if value == "yes" else "No"
    if kind == "amount":
        return rupee_text(int(value))
    if kind == "date":
        return day_text(value)
    if kind == "files":
        return ", ".join(file_names.get(v, "A file no longer kept") for v in value)
    if kind == "number":
        return _number(value)
    return str(value)


def _number(value: str) -> str:
    try:
        return f"{Decimal(value).normalize():f}"
    except InvalidOperation:
        # Never kept by `taken`; an older row is shown as it is rather than hidden.
        return value


def lines(questions: list[dict], answers: dict, file_names: dict[str, str], before: Optional[dict] = None) -> list[dict]:
    """The questions that were asked with their answers in words. `before` is the version sent earlier: a line whose answer is not what it was says so."""
    out = []
    was = {q["key"]: _said(q, before.get(q["key"]), file_names) for q in asked(questions, before)} if before is not None else None
    for q in asked(questions, answers):
        said = _said(q, answers.get(q["key"]), file_names)
        line = {"key": q["key"], "section": q.get("section"), "words": q["words"], "answer": said, "answered": said != NOT_ANSWERED,
                "files": list(answers.get(q["key"]) or []) if q["kind"] == "files" else []}
        if was is not None and was.get(q["key"], NOT_ANSWERED) != said:
            line["was"] = was.get(q["key"], "Not asked")
        out.append(line)
    return out


def _makes_work(q: dict, answers: dict) -> bool:
    value = answers.get(q["key"])
    return bool(q.get("work")) and value not in (None, "", [], "no")


def work(questions: list[dict], answers: dict, done: dict) -> list[dict]:
    """The pieces of work the answers make for the preparer. One that was ticked against an answer since changed is open again, and says so."""
    out = []
    for q in asked(questions, answers):
        if not _makes_work(q, answers):
            continue
        tick = done.get(q["key"]) or None
        same = tick is not None and tick.get("answer") == answers.get(q["key"])
        out.append({"key": q["key"], "words": q["work"], "done": same, "done_by": tick.get("by") if tick and same else None,
                    "done_at": tick.get("at") if tick and same else None, "changed_since": tick is not None and not same})
    return out
