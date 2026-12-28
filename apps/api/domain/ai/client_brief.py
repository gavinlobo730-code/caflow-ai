"""What the copilot is told about the client it is answering for — Phase 3a-7.

`routers/assistant` was a pure Groq passthrough over a static SYSTEM_PROMPT
that loaded no client data at all, so a CA asking "what does Acme still owe
this month" got a generic tax chatbot wearing the product's name. This module
turns the figures the product ALREADY COMPUTED into the block of text the model
is given beside the question.

── THE RULE THIS EXISTS UNDER ───────────────────────────────────────────────

    The LLM narrates figures the product computed. It never computes them.

So the brief carries FIGURES AND NOTHING ELSE — no ratios it worked out, no
totals it summed across tiles, no sentence about what a number means. Every
line is one tile's own label, its own question and its own signal, taken
verbatim from `domain/hub/tiles.describe`. The model may read them out and
reason about what to DO; it is told, in the block itself, that it may not
compute a new figure from them, because a CA who catches the AI inventing a
number stops trusting the software entirely and there is no way to audit the
number afterwards.

── IT IS BUILT FROM THE HUB PAYLOAD, WHICH IS WHY IT CANNOT GO STALE ────────

`services/hub_service.hub(current_user, client_id)` already answers every
tile's figure for one client in one request, scoped, with its own three-state
discipline. Building the brief from that payload rather than from a second
list of things-to-fetch means a tile added next year appears here the day it
is added, and a tile whose meaning changes changes here too. A private list
would be the `capital_wip` shape: two authorities, one of them quietly wrong.

── A NIL AND AN UNREADABLE ARE DIFFERENT AND THE MODEL IS TOLD WHICH ────────

`describe` sets `answerable: false` with a REASON where a tile is a
destination rather than a queue, and `signal: None` with `answerable: true`
where the fetch failed. Flattening either to "0" would have the model tell a
CA there is nothing outstanding in a module nobody could read. The three
states are carried through in words.

── WHAT IS DELIBERATELY NOT IN THE BRIEF ────────────────────────────────────

Named, so the next reader does not add them by accident:

  · **No document text.** Not an invoice narration, not a bank statement's
    counterparty, not a document the client uploaded. A statement line names a
    counterparty who is a stranger to the engagement (`docs/compliance/06`),
    and sending one to Groq is an egress of third-party personal data that
    nothing here has a lawful basis for.
  · **No employee record.** Salary is §17(1) data about a person who is not
    the CA's client.
  · **No name and no identifier — the client is "this client", plus its entity
    type** (02-10-2026, the owner's decision). The brief used to carry the
    client's legal name beside the entity type, on the reasoning that the model
    needs to know WHO it is answering about; the firm-level copilot had already
    decided the opposite (counts only, never a name — ICAI client
    confidentiality, and a client list is exactly what a practice must not hand
    to a third-party processor), so the two features followed different rules
    about the same fact. One rule now: a name never leaves in anything THIS
    SERVICE ATTACHES. The figures are about one client whose id was validated,
    so nothing is lost by calling it "this client", and a PAN or GSTIN is
    removed by `domain/ai/redaction` from every request regardless. ⚠️ What a CA
    TYPES into the question or the conversation is theirs and is sent as typed:
    a name written there is not removed (that is the reversible `Client A`
    layer, unbuilt).
  · **No figure from another client**, which is structural rather than
    checked: `build_client_brief` takes ONE hub payload, and that payload is
    produced for one validated client id.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

from typing import Optional

from domain.day_text import day_text
from domain.money_sentence import rupee_whole_text

#: What the model is told about its own licence, in the block itself rather
#: than only in the system prompt — the figures and the rule about them travel
#: together, so a future prompt edit cannot separate them.
NARRATE_ONLY = (
    "These figures were computed by the application from this client's own "
    "records. Read them out, and reason about what the CA should DO. Do NOT "
    "add them up, work out a ratio, project a trend or produce any figure that "
    "is not written above — if the answer needs a number that is not here, say "
    "which one is missing and where in the application it lives."
)

#: Said once at the top, so an answer cannot imply the model saw the ledger.
WHAT_THIS_IS = (
    "The CA is asking about one client. What follows is every question the "
    "application's hub asks of that client, with the answer it computed. It is "
    "a summary of OUTSTANDING WORK, not the books: no document, no ledger "
    "line, no employee record and no tax identifier is included."
)


def _figure(unit: str, signal: int) -> str:
    """A tile's signal in the unit the tile itself declares.

    `rupee_whole_text` rather than a second grouping — `domain/money_sentence` over `domain/money_text` is the one backend authority
    and this module is not going to become a fourth implementation of it.
    """
    return rupee_whole_text(signal, "Rs ") if unit == "paise" else str(signal)


def build_client_brief(entity_type: Optional[str],
                       hub_payload: Optional[dict]) -> Optional[str]:
    """The prompt block, or None where there is nothing worth sending.

    None rather than an empty block: a heading with no figures under it invites
    the model to fill the silence, which is the one thing it must not do.

    There is deliberately NO name parameter: a name that cannot be passed cannot
    reach the prompt, which is a stronger guarantee than a caller remembering to
    leave it out (the signature is asserted).
    """
    if not isinstance(hub_payload, dict):
        return None
    tiles = hub_payload.get("tiles")
    if not isinstance(tiles, list) or not tiles:
        return None

    who = "this client"
    if entity_type:
        who = f"{who} ({entity_type})"

    lines: list[str] = []
    for t in tiles:
        if not isinstance(t, dict):
            continue
        label = t.get("label") or t.get("id") or "?"
        question = t.get("question") or ""
        if not t.get("answerable"):
            why = t.get("no_signal_because") or "no figure is kept for this"
            lines.append(f"- {label}: no figure — {why}")
            continue
        signal = t.get("signal")
        if signal is None:
            # `answerable` and yet no signal: the fetch failed. Saying "0" here
            # would have the model report a clean module nobody could read.
            lines.append(
                f"- {label} ({question}): could not be read just now — do not "
                f"treat this as nil.")
            continue
        line = f"- {label} ({question}): {_figure(str(t.get('unit') or ''), int(signal))}"
        # A tile's own caveat is part of its answer: a nil beside "tax deducted in a quarter with no challan recorded" is not a
        # clean module, and the model must not be handed the nil alone.
        if t.get("caveat"):
            line += f" — {t['caveat']}"
        lines.append(line)

    if not lines:
        return None

    return (
        f"CLIENT CONTEXT — {who}\n"
        f"{WHAT_THIS_IS}\n\n"
        + "\n".join(lines)
        + f"\n\n{NARRATE_ONLY}"
    )


__all__ = ["build_client_brief", "NARRATE_ONLY", "WHAT_THIS_IS"]


# ── THE BOOKS' OWN TOTALS (POST-A-677) ───────────────────────────────────────
#
# The owner asked the assistant "what is the profit?" on 7-12-2026 and it could not answer: the brief above carried the
# outstanding work and nothing of the books. These lines are the reporting engine's own totals for the financial year to
# date (the same functions the Profit and Loss and the Balance Sheet in Reports call), worded once, so the model reads out
# figures the product computed and never works one out. A statement that could not be read is said in words, so the model
# is never given silence to fill.

def withheld_books_brief() -> str:
    """The block for a person whose access does not take in the books: that they are withheld, and no figure."""
    return ("THIS CLIENT'S BOOKS are not part of this person's access, so none of their figures is here. If asked for a profit, a balance, a "
            "receivable or a payable, say that a Partner decides who may read the books; never guess a figure and never say there is none.")


def books_off_brief() -> str:
    """The block for a firm that has turned the AI's reading of client books off (POST-B-082): that they are not given, and no figure."""
    return ("THIS CLIENT'S BOOKS are not given to you: the firm has turned that off, so none of their figures is here. If asked for a profit, a balance, a "
            "receivable, a payable or a tax figure, say that the firm has turned this off and that the client's own screens show it; never guess a figure and "
            "never say there is none.")


def build_books_brief(fy_label: str, start: str, end: str, pl: Optional[dict], bs: Optional[dict]) -> str:
    """The prompt block with this client's books for the year to date. `pl` is `ReportingService.profit_loss`'s answer and
    `bs` is `balance_sheet`'s, or None where the statement could not be read."""
    from domain.money_sentence import rupee_text

    def rs(paise) -> str:
        return rupee_text(int(paise or 0), "Rs ")

    lines = [
        f"THIS CLIENT'S BOOKS (posted entries, accrual basis), as worked out by {PRODUCT_NAME}'s own reporting. These figures "
        "are facts: read them out, do not recompute them, and do not work out any other figure from them. If a figure the "
        "CA asks for is not here, say the books screen in Reports has it.",
    ]
    if pl:
        expenses = int((pl.get("cost_of_sales") or {}).get("total_paise") or 0) + \
            int((pl.get("operating_expenses") or {}).get("total_paise") or 0)
        net = int(pl.get("net_profit_paise") or 0)
        lines.append(
            f"- Profit and loss, financial year {fy_label} from {day_text(start)} to {day_text(end)}: revenue "
            f"{rs((pl.get('revenue') or {}).get('total_paise'))}; expenses {rs(expenses)}; "
            f"{'net profit' if net >= 0 else 'net loss'} {rs(abs(net))}.")
    else:
        lines.append(f"- The profit and loss for {fy_label} could not be read just now. Say so if asked; never guess it.")
    if bs:
        lines.append(
            f"- Balance sheet as at {day_text(end)}: total assets {rs(bs.get('total_assets_paise'))}; total equity and liabilities "
            f"{rs(bs.get('total_liabilities_equity_paise'))}.")
    else:
        lines.append(f"- The balance sheet as at {day_text(end)} could not be read just now. Say so if asked; never guess it.")
    return "\n".join(lines)
