"""What a fee proposal offers, and what follows from accepting it (POST-A-201, second slice). Pure, no database.

A proposal offers one price or up to six, each with how often it is charged. What the client accepts is kept as it stood (`accepted_option`), so
a later change to the proposal changes no agreement. The letter written from it says in words what was accepted: the letter's own fee field
carries no period (`domain/practice/letter_fee`), so ₹5,000 a month and ₹5,000 once would read alike without it.

HOW OFTEN is `billing_schedules.cadence`, one vocabulary, so the schedule made from an accepted proposal charges what was accepted.
"""
from __future__ import annotations

from html import escape
from typing import Mapping, Optional

from domain.money_sentence import rupee_text

#: How often a fee is charged: the word `billing_schedules.cadence` stores, and how it reads after an amount.
HOW_OFTEN = {"one_time": "once", "monthly": "every month", "quarterly": "every quarter", "annual": "every year"}
#: The same, as `fee_engagements.billing_cycle` stores it.
BILLING_CYCLE = {"one_time": "One-time", "monthly": "Monthly", "quarterly": "Quarterly", "annual": "Annually"}
MOST_OPTIONS = 6
#: Said wherever the fee is: the public page, the dialog it is typed in and the letter. The practice's invoice adds GST to the fee.
GST_IS_ADDED = "GST is added to the fee where it applies."


class NotOffered(ValueError):
    """What was accepted is not something the proposal offers. Carries the sentence."""


def fee_words(fee_paise: Optional[int], how_often: Optional[str]) -> str:
    """"₹5,000.00 every month"; the amount alone where the proposal does not say how often."""
    each = HOW_OFTEN.get(str(how_often or ""))
    return f"{rupee_text(int(fee_paise or 0))}{' ' + each if each else ''}"


def options_of(proposal: Mapping) -> list[dict]:
    """The prices the proposal offers. One written with a single fee offers that one, under its own title."""
    listed = [o for o in (proposal.get("options") or []) if isinstance(o, Mapping)]
    if listed:
        return [{"id": str(o.get("id")), "name": o.get("name"), "detail": o.get("detail"), "fee_paise": int(o.get("fee_paise") or 0),
                 "how_often": o.get("how_often")} for o in listed]
    fee = proposal.get("fee_paise") if proposal.get("fee_paise") is not None else proposal.get("total_value_paise")
    return [{"id": "1", "name": proposal.get("title"), "detail": None, "fee_paise": int(fee or 0), "how_often": proposal.get("how_often")}]


def chosen(proposal: Mapping, option_id: Optional[str]) -> dict:
    """The offer that is accepted. With one offer it need not be named; with several it must be, and it must be one of them."""
    offers = options_of(proposal)
    if option_id:
        found = next((o for o in offers if o["id"] == str(option_id)), None)
        if found is None:
            raise NotOffered("That is not one of the options in this proposal.")
        return found
    if len(offers) > 1:
        raise NotOffered("Choose one of the options in this proposal.")
    return offers[0]


def billing_terms(accepted: Mapping) -> Optional[dict]:
    """The arrangement, cadence and amount a billing schedule takes from what was accepted; None where nothing can be billed from it: no fee, or
    a proposal that never said how often."""
    how_often, fee = str(accepted.get("how_often") or ""), int(accepted.get("fee_paise") or 0)
    if how_often not in HOW_OFTEN or fee <= 0:
        return None
    return {"arrangement": "one_time" if how_often == "one_time" else "retainer", "cadence": how_often, "amount_paise": fee}


def _paragraphs(text: Optional[str]) -> str:
    """Typed text as letter paragraphs. It was typed by a person and goes into a document's markup, so every character of it is text."""
    return "".join(f"<p>{escape(line.strip())}</p>" for line in str(text or "").splitlines() if line.strip())


def letter_body(proposal: Mapping, accepted: Mapping, template: Optional[str], day_accepted: str) -> str:
    """The draft letter's text: the firm's template where one was chosen, then what was proposed and accepted. The merge fields are filled when the
    CA generates the letter, as for any other."""
    by = f" by {escape(str(proposal.get('accepted_by_name')))}" if proposal.get("accepted_by_name") else ""
    name = f": {escape(str(accepted.get('name')))}" if len(options_of(proposal)) > 1 and accepted.get("name") else ""
    opening = template or f"<h2>Engagement Letter: {escape(str(proposal.get('title') or ''))}</h2><p>{{{{engagement_date}}}}</p><p>Dear {{{{client_name}}}},</p>"
    return (f"{opening}<h3>What was agreed</h3><p>Our proposal {escape(str(proposal.get('proposal_no') or ''))} was accepted{by} on {day_accepted}{name}. "
            f"The fee is {fee_words(accepted.get('fee_paise'), accepted.get('how_often'))}. {GST_IS_ADDED}</p>"
            f"{_paragraphs(accepted.get('detail'))}{_paragraphs(proposal.get('scope_of_work') or proposal.get('description'))}")
