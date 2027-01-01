"""What the statement of tax COLLECTED asks of each buyer, and its own words: Form 143, from tax year 2026-27 (POST-A-590).

READ FROM Protean's published format, stored in `docs/compliance/sources/protean/`: "TCS File - Form Number 143 (27EQ) - Q1 to Q4 (Version 1.1) for Tax Year 2026-27 and
onwards" of 22-07-2026. A test holds the codes below to it. Its four records have the fields of Form 140's, so the writer is the same one.

WHAT IS ASKED, because nothing records it: what kind of person the buyer is where the PAN does not say, and whether they opted out of the new tax regime. Both are kept
on the customer. THE BUYER IS RESIDENT on every row: a sale to a buyer outside India is refused where the tax is worked out (`domain/tcs/collection`).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This builds a file; it transmits nothing.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from domain.pan import is_pan
from domain.tds.statement_file import non_resident, shape

FORM = "143"

#: The writer's sentences are about tax deducted from payees. Here the tax is collected from buyers, so each is said again in those words, longest first.
_WORDS = (
    ("person responsible for deducting tax", "person responsible for collecting tax"), ("tax was deducted", "tax was collected"), ("tax deducted", "tax collected"),
    ("No tax was deducted", "No tax was collected"), ("correct the deduction", "correct the invoice"), ("lower-deduction certificate", "lower-collection certificate"),
    ("kind of deductor", "kind of collector"), ("Every payee's row", "Every buyer's row"), ("There is no payee", "There is no buyer"), ("A payee has", "A buyer has"),
    ("no payee here", "no buyer here"), ("a payment of", "a sale of"), ("the payment", "the sale"), ("the supplier", "the customer"),
)


def is_one(form: Any) -> bool:
    return str(form) == FORM


def in_its_own_words(sentence: str) -> str:
    for deducted, collected in _WORDS:
        sentence = sentence.replace(deducted, collected)
    return sentence


def _about(d: Mapping[str, Any]) -> Mapping[str, Any]:
    return d.get("about") or {}


def _status(d: Mapping[str, Any]) -> Optional[int]:
    return non_resident.status_of(str(d.get("deductee_pan") or ""), None, _about(d).get("status"))


def _regime(d: Mapping[str, Any]) -> Optional[bool]:
    return non_resident.opts_out(_status(d), None, _about(d).get("opts_out"))


def questions(deductees: list[dict]) -> list[dict[str, Any]]:
    """Each buyer whose record leaves something the statement asks for, with what is asked, so the screen can ask it there."""
    out: dict[str, dict[str, Any]] = {}
    for d in deductees:
        buyer, asks = str(d.get("customer_id") or ""), [k for k, v in (("status", _status(d)), ("opts_out", _regime(d))) if v is None]
        if asks and buyer not in out:
            out[buyer] = {"customer_id": buyer, "name": str(d.get("deductee_name") or ""), "asks": asks, "statuses": non_resident.statuses_for(str(d.get("deductee_pan") or ""))}
    return list(out.values())


def stops(deductees: list[dict]) -> list[str]:
    asked = questions(deductees)
    return [f"The statement asks a few things about {shape.several([q['name'] for q in asked])} that are not recorded. Answer them below."] if asked else []


def fields(d: Mapping[str, Any]) -> dict[int, str]:
    """The fields of a buyer's record that only this statement has, by their number."""
    return {11: "N", 12: str(_status(d) or ""), 14: {True: "Y", False: "N", None: ""}[_regime(d)]}


def notes(deductees: list[dict]) -> list[str]:
    higher = [str(d.get("deductee_name")) for d in deductees if d.get("reason_code") == "C" and is_pan(str(d.get("deductee_pan") or ""))]
    return [f"Collected at the higher rate before the PAN was recorded, so shown with the PAN and no reason letter: {shape.several(higher)}."] if higher else []
