"""The steps of a workflow the AI does, each ending with a person (POST-A-051). Pure: the words, the prompts, and what of a reply may be shown.

THE AI PREPARES AND A PERSON DECIDES. A step here reads a document, sums one up or drafts a message to the client; what it made is put on the approvals list and
the run waits there. Nothing is sent, and no later step runs, until somebody the step names has approved it, and what is sent is the words THEY approved, which
they may have changed. A step the AI could not do stops the run with the reason: it is never passed over.

A DRAFT SAYS NOTHING THE FIRM DID NOT. The message is written from the firm's own instruction and the few facts the run holds (the return and its date). A figure,
a web address or an e-mail address that stands in the draft and in none of those is named to the approver (`not_given`), because a wrong amount in a mail to a
client is the mistake that matters.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from domain.ai import untrusted
from domain.ai.extraction_schemas import ExtractionRefused, load_json_object
from domain.ai.gateway import JsonSchema

#: The step kinds, as (key, words). `domain/workflow/vocabulary` adds them to the list the builder offers.
STEP_KINDS: tuple[tuple[str, str], ...] = (
    ("ai_read_document", "AI reads the document that arrived, for approval"),
    ("ai_summary", "AI sums up a document or the client's messages, for approval"),
    ("ai_client_message", "AI drafts a message to the client, sent once approved"),
)
ACTIONS = tuple(key for key, _ in STEP_KINDS)
#: The ones that are given something of the client's to read, not only the firm's own words.
READS_THE_CLIENT = ("ai_read_document", "ai_summary")

#: The triggers that hand a run a document.
DOCUMENT_TRIGGERS = ("document_uploaded", "client_sent_document")
READ_AS: dict[str, str] = {"bill": "A supplier's bill or invoice", "notice": "A notice from a government office"}
SUMMARY_OF: dict[str, str] = {"document": "The document that arrived", "messages": "The client's messages on the portal"}
PURPOSES: dict[str, str] = {"document_request": "Ask for a document", "payment_reminder": "Remind them of a payment", "other": "Something else"}
APPROVERS = ("Partner", "Manager")

#: What a later task or notification may leave to be filled in with what was approved, and the step kind it comes from.
WORDS_OF: dict[str, str] = {"{reading}": "ai_read_document", "{summary}": "ai_summary"}

SUBJECT_LIMIT, MESSAGE_LIMIT, INSTRUCTION_LIMIT, SUMMARY_LIMIT = 200, 3000, 1000, 2000
#: The most of a document that is summed up. A longer one is refused, never summed up in part.
DOCUMENT_LIMIT = 20000
#: How many of the client's last messages are read, and how far back in days.
MESSAGES_LIMIT, MESSAGES_DAYS = 40, 60


def problem_with(action: str, params: dict, trigger: str) -> Optional[str]:
    """Why an AI step cannot be saved, in words that follow "Step 2: ", or None."""
    if params.get("approver_role") not in APPROVERS:
        return "say whether a Partner or a Manager approves what the AI prepared."
    if action == "ai_read_document":
        if params.get("read_as") not in READ_AS:
            return "say what the AI should read the document as."
        needs_document = True
    elif action == "ai_summary":
        if params.get("of") not in SUMMARY_OF:
            return "say what the AI should sum up."
        needs_document = params["of"] == "document"
    else:
        return _message_problem(params)
    if needs_document and trigger not in DOCUMENT_TRIGGERS:
        return "only a workflow that a document starts has a document for the AI to read."
    return None


def _message_problem(params: dict) -> Optional[str]:
    if params.get("purpose") not in PURPOSES:
        return "say what the message is for."
    about = str(params.get("about") or "").strip()
    if not about:
        return "tell the AI, in your own words, what the message should say."
    if len(about) > INSTRUCTION_LIMIT:
        return f"what the message should say is at most {INSTRUCTION_LIMIT} characters."
    if params["purpose"] == "document_request" and not str(params.get("title") or "").strip():
        return "say which document to ask for."
    return None


def missing_step(text: str, earlier: Iterable[str]) -> Optional[str]:
    """A word a task or notification leaves to be filled in though no earlier step makes it, in words, or None."""
    made = set(earlier)
    for word, action in WORDS_OF.items():
        if word in text and action not in made:
            return f"{word} is what {dict(STEP_KINDS)[action].split(',')[0]} makes, and no earlier step does that."
    return None


def with_approved_words(text: Any, context: dict) -> Any:
    """A task's or notification's words with what an earlier step's approval settled put in."""
    if not isinstance(text, str):
        return text
    for word, value in (context.get("approved_words") or {}).items():
        text = text.replace(word, str(value))
    return text


# ── the message ───────────────────────────────────────────────────────────────

MESSAGE_PROMPT = (
    "You write one short e-mail from an Indian chartered accountant's practice to its client. You are given what the practice wants to say and, sometimes, the "
    "name of a return and its date.\n"
    "Write only what you were asked to say. Never add a figure, a date, a name, a law, a penalty, a deadline or a promise that is not in what you were given. "
    "Do not write a greeting or a sign-off: they are added. No web address. Plain, polite, simple English, at most 120 words, no markdown.\n"
    "Return JSON: subject (a short line), message (the body)."
)
MESSAGE_SCHEMA = JsonSchema(name="client_message", schema={
    "type": "object", "additionalProperties": False, "required": ["subject", "message"],
    "properties": {"subject": {"type": "string"}, "message": {"type": "string"}}})


def message_request(params: dict, about: str, facts: Iterable[str]) -> str:
    lines = [f"The purpose: {PURPOSES[params['purpose']].lower()}."]
    if params["purpose"] == "document_request":
        lines.append(f"The document asked for: {untrusted.label(params['title'])}.")
    return "\n".join([*lines, f"What the practice wants to say: {about}", *facts])


def read_message(reply: str) -> tuple[str, str]:
    """The subject and the body, or a refusal in words. Markdown marks are taken out: a mail is plain text."""
    obj = load_json_object(reply, what="a message")
    subject, message = (_plain(obj.get(k)) for k in ("subject", "message"))
    if not subject or not message:
        raise ExtractionRefused("The AI did not write a whole message, so there is nothing to approve.")
    return " ".join(subject.split())[:SUBJECT_LIMIT], message[:MESSAGE_LIMIT]


def _plain(value: Any) -> str:
    return re.sub(r"\*\*|__|^#+\s*", "", str(value or ""), flags=re.MULTILINE).strip()


_FIGURE = re.compile(r"\d[\d,]*(?:\.\d+)?%?")
_ADDRESS = re.compile(r"(?:https?://|www\.)\S+|\S+@\S+\.\S+")


def _bare(figure: str) -> str:
    return figure.replace(",", "").rstrip("%")


def not_given(draft: str, *given: str) -> list[str]:
    """The figures and addresses that stand in the draft and in nothing it was written from, in the order they appear."""
    source = " ".join(given)
    known = {_bare(f) for f in _FIGURE.findall(source)}
    addresses = [a.rstrip(".,)") for a in _ADDRESS.findall(draft)]
    figures = [f.rstrip(",") for f in _FIGURE.findall(_ADDRESS.sub(" ", draft))]
    found = [a for a in addresses if a not in source] + [f for f in figures if _bare(f) not in known]
    return list(dict.fromkeys(found))


# ── the summary ───────────────────────────────────────────────────────────────

SUMMARY_PROMPT = (
    "You sum up something a client sent to their chartered accountant in India, for the accountant's staff. Say what it is, what it asks for or says, and any date "
    "or amount that matters, exactly as written there. At most five short sentences, plain words, no markdown, no advice, and nothing that is not in the text. "
    "If the text is too unclear to sum up, say only that.\n"
    "Return JSON: summary."
)
SUMMARY_SCHEMA = JsonSchema(name="summary", schema={
    "type": "object", "additionalProperties": False, "required": ["summary"], "properties": {"summary": {"type": "string"}}})


def read_summary(reply: str) -> str:
    summary = _plain(load_json_object(reply, what="a summary").get("summary"))
    if not summary:
        raise ExtractionRefused("The AI wrote no summary, so there is nothing to approve.")
    return summary[:SUMMARY_LIMIT]
