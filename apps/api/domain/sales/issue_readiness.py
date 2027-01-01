"""What stands between a draft sales invoice and its issue, as a list a screen can show BEFORE the click (POST-A-125).

Issuing a draft posts a dated journal and turns the draft into a tax invoice (CGST Act §31, Rule 46), so the route refuses in a
fixed order for these reasons: the status; a locked period (the firm's locked year, a finalised client year or a filed return
covering the date, which the lock check reports together and which therefore share one code, `PERIOD_LOCKED`, with the sentence
saying which); a number Rule 46(b) does not allow; a placeholder number; a place of supply Rule 46(n) needs; a line that does not say
what is supplied, which Rule 46(h) needs (POST-A-798); a draft that does not add up to its own lines; a line that bills a sales-order line it may no longer bill (POST-A-104); a chart of accounts that lacks an account the posting needs; and an entry already in the ledger under the invoice's number and date, or belonging to it by its source, that the draft does not match (usually one an earlier issue left, POST-A-092). Each was an English sentence, and the
editor showed whichever the server sent after the CA had already clicked, with no way for the screen to tell "go and fix the state"
from "ask a Partner to reopen the year".

This module is the vocabulary and the pure parts:

    * `Blocker` carries a stable `code`, the sentence the server already said (the same words, one speaker), and an `action`
      the screen can offer: `fix_in_editor` (with the field), `seed_chart_of_accounts`, or nothing where only a Partner or the
      calendar can help. The action names what the SCREEN does and never an address, so the server does not guess a URL.
    * `required_accounts` is which ledger accounts the sales journal looks up for an invoice. It is the one definition the
      pre-flight asks, and `tests/test_the_issue_preflight_asks_for_the_accounts_the_posting_looks_up.py` records the posting's
      own lookups and holds the two identical, so the pre-flight cannot say "ready" for an invoice the posting then refuses.
    * `place_of_supply_problem` and the two number problems are the sentences the issue route used to carry inline.

It touches no database and raises nothing: `services/issue_readiness_service` asks the checks that need one and builds the list.
It is a READING, not a gate: the issue route still refuses, from the same list, and a pre-flight that says "ready" promises
nothing about a lock that changes between the two requests.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.gst.validator import VALID_STATE_CODES

# Codes: stable words a screen may branch on. Adding one is a change to this tuple, the service and the screen together.
NOT_A_DRAFT = "NOT_A_DRAFT"
PERIOD_LOCKED = "PERIOD_LOCKED"
INVOICE_NO_NOT_ALLOWED = "INVOICE_NO_NOT_ALLOWED"
INVOICE_NO_PLACEHOLDER = "INVOICE_NO_PLACEHOLDER"
PLACE_OF_SUPPLY_MISSING = "PLACE_OF_SUPPLY_MISSING"
PLACE_OF_SUPPLY_INVALID = "PLACE_OF_SUPPLY_INVALID"
LINE_NOT_DESCRIBED = "LINE_NOT_DESCRIBED"
DRAFT_DOES_NOT_ADD_UP = "DRAFT_DOES_NOT_ADD_UP"
COA_MISSING = "COA_MISSING"
ENTRY_ALREADY_IN_LEDGER = "ENTRY_ALREADY_IN_LEDGER"
ORDER_LINES_NOT_BILLABLE = "ORDER_LINES_NOT_BILLABLE"

CODES: tuple[str, ...] = (
    NOT_A_DRAFT, PERIOD_LOCKED, INVOICE_NO_NOT_ALLOWED, INVOICE_NO_PLACEHOLDER,
    PLACE_OF_SUPPLY_MISSING, PLACE_OF_SUPPLY_INVALID, LINE_NOT_DESCRIBED, DRAFT_DOES_NOT_ADD_UP, ORDER_LINES_NOT_BILLABLE, COA_MISSING,
    ENTRY_ALREADY_IN_LEDGER,
)

# What the SCREEN can do about a blocker. `fix_in_editor` carries the field; the screen maps the field to its own control.
ACTION_FIX_IN_EDITOR = "fix_in_editor"
ACTION_SEED_CHART_OF_ACCOUNTS = "seed_chart_of_accounts"
ACTION_KINDS: tuple[str, ...] = (ACTION_FIX_IN_EDITOR, ACTION_SEED_CHART_OF_ACCOUNTS)
EDITOR_FIELDS: tuple[str, ...] = ("invoice_no", "supply_state")


@dataclass(frozen=True)
class Blocker:
    code: str
    message: str
    action: Optional[dict] = None

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "action": self.action}


def fix_in_editor(field: str, label: str) -> dict:
    assert field in EDITOR_FIELDS, field
    return {"kind": ACTION_FIX_IN_EDITOR, "field": field, "label": label}


def seed_chart_of_accounts() -> dict:
    return {"kind": ACTION_SEED_CHART_OF_ACCOUNTS, "label": "Set up the chart of accounts"}


# Which action each code offers. A locked period offers none: what unlocks it is a Partner reopening the year, or a later period's
# amendment after a filed return, and the sentence the server already says names which. A draft that does not add up offers none
# either: it can be a tampered figure, a stale total or a carried-over flag, and "re-save the lines" fixes only the first.
ACTION_FOR: dict[str, Optional[dict]] = {
    NOT_A_DRAFT: None,
    PERIOD_LOCKED: None,
    INVOICE_NO_NOT_ALLOWED: fix_in_editor("invoice_no", "Change the invoice number"),
    INVOICE_NO_PLACEHOLDER: fix_in_editor("invoice_no", "Enter the invoice number"),
    PLACE_OF_SUPPLY_MISSING: fix_in_editor("supply_state", "Set the supply state"),
    PLACE_OF_SUPPLY_INVALID: fix_in_editor("supply_state", "Set the supply state"),
    # The sentence names the line; which words describe the supply is the CA's to type, and the product's name is never put there for them.
    LINE_NOT_DESCRIBED: None,
    DRAFT_DOES_NOT_ADD_UP: None,
    # A line that bills a sales-order line it may no longer bill (POST-A-104): the order was cancelled, the customer changed, another
    # invoice bills the quantity, or the line names another item. The sentence says which; the fix is in the lines or on the order,
    # and which of the two is the CA's answer.
    ORDER_LINES_NOT_BILLABLE: None,
    COA_MISSING: seed_chart_of_accounts(),
    # An entry is already in the ledger under this invoice's number and date, or belongs to this invoice by its source, and the draft does
    # not match it: usually one an earlier issue left (POST-A-092), though the check cannot tell it from another entry that carries the
    # same number and date. What fixes it is a Partner reversing that entry from the ledger (a reversal is not counted as the invoice's
    # entry) or, for a draft, putting it back; neither is the editor's to offer.
    ENTRY_ALREADY_IN_LEDGER: None,
}


def blocker(code: str, message: str) -> Blocker:
    """A blocker with the action its code offers."""
    assert code in CODES, code
    return Blocker(code=code, message=message, action=ACTION_FOR[code])


def place_of_supply_problem(supply_state_code: Optional[str]) -> Optional[tuple[str, str]]:
    """(code, sentence) for a place of supply Rule 46(n) cannot accept on a tax invoice, or None.

    The place of supply is checked at ISSUE and not at draft: a draft may be incomplete, and issuing is the moment the document
    becomes a tax invoice. GSTR-1 enters each invoice under a place of supply, a two-digit state code (`domain/gst/validator`), so a wrong one
    found on the 10th of the following month is a §34 credit note and not an edit (SALES-29)."""
    pos = (supply_state_code or "").strip()
    if pos in VALID_STATE_CODES:
        return None
    code = PLACE_OF_SUPPLY_MISSING if not pos else PLACE_OF_SUPPLY_INVALID
    return code, (
        f"Cannot issue — place of supply is {'missing' if not pos else f'invalid ({pos})'}. CGST Rule 46(n) "
        f"requires it on an inter-State tax invoice, and GSTR-1 enters each invoice under a "
        f"place of supply, a 2-digit state code. Set the Supply State on the invoice, "
        f"or record the customer's state or GSTIN and re-open the draft."
    )


def undescribed_lines_problem(lines: list[dict]) -> Optional[str]:
    """The sentence for lines that do not say what is supplied, or None. CGST Rule 46(h): a tax invoice contains the "description of goods
    or services".

    A product picked on a line brings its own description and, where it has none, leaves the box empty: a CA asked in July 2026 that the
    product's NAME not be put there unasked, so nothing puts it there now either. It is asked at issue, as the place of supply is, because a
    draft may be incomplete."""
    blank = [str(i) for i, line in enumerate(lines, start=1) if not str(line.get("description") or "").strip()]
    if not blank:
        return None
    which = f"Line {blank[0]} has" if len(blank) == 1 else f"Lines {', '.join(blank[:-1])} and {blank[-1]} have"
    return (f"{which} no description. A tax invoice has to say what is supplied (CGST Rule 46(h)). Type it on the invoice, or give the "
            "product a description of its own so that each invoice carries it.")


@dataclass(frozen=True)
class RequiredAccount:
    """One ledger account the sales journal looks up: the name pattern, the system key it is found by first, and a label a person
    reads ("Trade Receivables") when it is missing."""
    label: str
    pattern: str
    system_key: str


def required_accounts(invoice: dict) -> tuple[RequiredAccount, ...]:
    """The accounts `phase2_journal_service.journal_for_sales_invoice` resolves for this invoice, in its order.

    Receivables and sales always; a GST head only when the invoice carries that head's tax (IGST Act §§7-8: an intra-state supply
    posts CGST and SGST, an inter-state one IGST); the compensation cess ledger only when the invoice carries cess (its own
    liability ledger, GST (Compensation to States) Act s.11(2) proviso); TCS Payable only when income tax was collected from the buyer; Round Off only when the
    total was rounded."""
    out = [
        RequiredAccount("Trade Receivables", "%Trade Receivable%", "ar"),
        RequiredAccount("Sales", "%Sales%", "revenue"),
    ]
    if int(invoice.get("cgst_paise") or 0) > 0:
        out.append(RequiredAccount("GST Output (CGST)", "%GST Output%", "gst_cgst"))
    if int(invoice.get("sgst_paise") or 0) > 0:
        out.append(RequiredAccount("GST Output (SGST)", "%GST Output%", "gst_sgst"))
    if int(invoice.get("igst_paise") or 0) > 0:
        out.append(RequiredAccount("GST Output (IGST)", "%GST Output%", "gst_igst"))
    if int(invoice.get("cess_paise") or 0) > 0:
        out.append(RequiredAccount("Compensation Cess Payable", "%Compensation Cess Payable%", "gst_cess_output"))
    if int(invoice.get("tcs_paise") or 0) > 0:
        out.append(RequiredAccount("TCS Payable", "%TCS Payable%", "tcs_payable"))
    if int(invoice.get("round_off_paise") or 0) != 0:
        out.append(RequiredAccount("Round Off", "%Round Off%", "round_off"))
    return tuple(out)


def missing_accounts_sentence(labels: list[str]) -> str:
    """The sentence for a chart where the posting cannot tell which ledger it needs: there is none, or two could be it. Written for the person who has to fix it,
    so it names the accounts and the way out."""
    names = ", ".join(labels)
    return (
        f"Cannot issue — the chart of accounts has no one ledger for: {names}. The invoice remains a draft. Accounting, Account Groups, says what is "
        "missing or which two could be it; settle it there and issue it again."
    )
