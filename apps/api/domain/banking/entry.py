"""
Bank entries — the voucher a statement line becomes, and the draft on it.

The design is docs/architecture/09-bank-entries.md. This module is the pure
half: no database, no HTTP. Everything here is a function of a row and of
what the other domain modules (rules, matcher, history, transfers) already
computed for it.

THREE THINGS LIVE HERE AND NOWHERE ELSE

  kind_for      Receipt / Payment / Contra — decided by the line's direction,
                never chosen. The one place that says so.
  entry_state   The Python twin of migration 322's bank_transaction_entry_state()
                trigger, for the tests' in-memory databases. The trigger is the authority on a real
                database; tests/test_bank_entry_state_parity_pg.py holds the two
                identical. Change both or neither.
  choose        Which proposal goes on the row, and at what grade. A rule
                outranks a document match outranks a TDS challan outranks a
                loan's instalment outranks a transfer outranks history
                (but see `choose` on an instalment and its own two ledgers),
                and within each a READY grade outranks a PROPOSED one from a
                stronger source — the CA's time is spent on what the machine is
                least sure of, so the sure things must come first.

WHAT A GRADE MEANS
    ready     — can be passed as it stands, and IS passed by "Pass N ready".
    proposed  — a human should look. The reason says what the question is.
    None      — nothing defensible to propose; the line needs the CA.

    Never a percentage. A CA cannot audit "92% confident"; they can judge
    "coded this way 8 of the last 9 times" and "exact amount, only candidate".
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional

from datetime import date

from domain.day_text import day_text
from domain.payroll.remittance_match import DEFAULT_WINDOW_DAYS as CHALLAN_WINDOW_DAYS
from .rules import RuleSuggestion
from .history import HistorySuggestion, describe as describe_history
from .matcher import _rupees, _rate_label
from .posting_map import TRANSFER, AUTO_COUNTER

RECEIPT, PAYMENT, CONTRA = "receipt", "payment", "contra"
KINDS = (RECEIPT, PAYMENT, CONTRA)

NEEDS_YOU, PROPOSED, READY, COVERED, PASSED, SET_ASIDE = (
    "needs_you", "proposed", "ready", "covered", "passed", "set_aside")
STATES = (NEEDS_YOU, PROPOSED, READY, COVERED, PASSED, SET_ASIDE)
# The states still needing anything from anyone. "covered" is not among them:
# the paying side carries the journal, and this side passes with it.
OPEN_STATES = (NEEDS_YOU, PROPOSED, READY)

SOURCE_RULE, SOURCE_DOCUMENT, SOURCE_HISTORY, SOURCE_TRANSFER = (
    "rule", "document", "history", "transfer")
# POST-A-272, migration 578. A bank debit that equals the total of exactly one recorded TDS challan not yet tied to the ledger.
SOURCE_CHALLAN = "challan"
# POST-B-240, migration 984. A debit that equals exactly one open instalment of a loan whose schedule is recorded.
SOURCE_INSTALMENT = "loan_instalment"
SOURCES = (SOURCE_RULE, SOURCE_DOCUMENT, SOURCE_HISTORY, SOURCE_TRANSFER, SOURCE_CHALLAN, SOURCE_INSTALMENT)
GRADE_READY, GRADE_PROPOSED = "ready", "proposed"

# A document match is READY when the amounts agree exactly, the ranker scored
# it at least this high (exact amount + the narration or the date agreeing),
# and no OTHER candidate also agrees exactly — two invoices of ₹50,000 open on
# the same day is a question, not an answer. The 90 is the threshold the
# screen used for its green button; it is now decided in one place.
DOCUMENT_READY_CONFIDENCE = 90
# Below this a candidate is not worth putting on the row at all — unless it is
# short by an amount that looks like TDS, which is a question worth asking.
DOCUMENT_PROPOSE_CONFIDENCE = 50
# History is READY only when it has never disagreed with itself over at least
# this many postings. One posting is a data point; three the same way is a habit.
HISTORY_READY_MIN_POSTINGS = 3

# The categories whose counter account the posting engine resolves itself,
# so a line carrying one is answered without a ledger. The same set the
# trigger names; mirrored here so the twin cannot drift by import.
_AUTO_COUNTER_CATEGORIES = frozenset(AUTO_COUNTER)


@dataclass(frozen=True)
class Draft:
    """What goes on the row. A proposal, never an answer: passing it is what
    applies it, and a rejected proposal leaves nothing to undo."""
    source: str
    grade: str
    label: str
    reason: str
    account_id: Optional[str] = None
    category: Optional[str] = None
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    rule_id: Optional[str] = None
    gst_rate_bps: Optional[int] = None
    is_interstate: bool = False
    # BANK-11 step 3. The party a rule PROPOSED; `payee_*` is what was
    # recorded. Two columns rather than one because the pair is what migration
    # 404's CHECK constrains, and because a proposal a CA rejects must leave
    # the recorded party alone.
    payee_type: Optional[str] = None
    payee_id: Optional[str] = None
    # D19, migration 413. The PROPOSAL that a human must decide the withholding
    # on this line. Cleared with every other draft_* column when the line is
    # re-drafted, which is the point of it being a draft_* column at all: the
    # RECORDED fact is `bank_transactions.tds_decision_needed`, stamped when
    # the line was actually passed. Migration 382's split between
    # `draft_gst_rate_bps` and `gst_rate_bps`, for the same reason — a rejected
    # proposal must not read as a recorded one.
    flags_tds_decision: bool = False

    def as_columns(self) -> dict:
        """The bank_transactions columns this draft is stored in."""
        return {
            "draft_source": self.source, "draft_grade": self.grade,
            "draft_label": self.label, "draft_reason": self.reason,
            "draft_account_id": self.account_id, "draft_category": self.category,
            "draft_entity_type": self.entity_type, "draft_entity_id": self.entity_id,
            "draft_rule_id": self.rule_id,
            "draft_gst_rate_bps": self.gst_rate_bps,
            "draft_is_interstate": bool(self.is_interstate),
            "draft_payee_type": self.payee_type,
            "draft_payee_id": self.payee_id,
            "draft_flags_tds_decision": bool(self.flags_tds_decision),
        }


EMPTY_DRAFT_COLUMNS: dict = {
    "draft_source": None, "draft_grade": None, "draft_label": None,
    "draft_reason": None, "draft_account_id": None, "draft_category": None,
    "draft_entity_type": None, "draft_entity_id": None, "draft_rule_id": None,
    "draft_gst_rate_bps": None, "draft_is_interstate": False,
    "draft_payee_type": None, "draft_payee_id": None,
    # FALSE, not None — the column is NOT NULL DEFAULT false, and clearing a
    # draft must put the row back to "nothing proposed", not to NULL.
    "draft_flags_tds_decision": False,
}


# ── the kind ─────────────────────────────────────────────────────────────────

def kind_for(txn: dict) -> str:
    """Receipt for money in, Payment for money out, Contra between own
    accounts. A confirmed transfer pair, or the Transfer category (which is
    what picking a bank/cash ledger stores), is a contra whichever way the
    money moved."""
    if txn.get("transfer_pair_id") or txn.get("category") == TRANSFER:
        return CONTRA
    return RECEIPT if int(txn.get("credit_paise") or 0) > 0 else PAYMENT


# ── the state ────────────────────────────────────────────────────────────────

def entry_state(row: dict) -> str:
    """The Python twin of bank_transaction_entry_state(). Same branches, same
    order. Read the migration's comment for why each is where it is."""
    if row.get("match_status") == "posted":
        return PASSED
    if row.get("match_status") == "ignored":
        return SET_ASIDE
    if row.get("transfer_pair_id") and row.get("transfer_is_primary") is False:
        return COVERED
    if (row.get("account_id")
            or row.get("matched_entity_id")
            or bool(row.get("has_splits"))
            or (row.get("transfer_pair_id") and row.get("transfer_is_primary") is True)
            or (row.get("category") in _AUTO_COUNTER_CATEGORIES)):
        return READY
    if row.get("draft_error"):
        return NEEDS_YOU
    if row.get("draft_grade") == GRADE_READY:
        return READY
    if row.get("draft_grade") == GRADE_PROPOSED:
        return PROPOSED
    return NEEDS_YOU


def coded_by_a_human(row: dict) -> bool:
    """True when the CA has already answered the line themselves — the
    'ready' branch above that owes nothing to a draft. Passing such a line
    posts what they chose and applies no proposal over it."""
    return bool(
        row.get("account_id")
        or row.get("matched_entity_id")
        or row.get("has_splits")
        or (row.get("transfer_pair_id") and row.get("transfer_is_primary") is True)
        or (row.get("category") in _AUTO_COUNTER_CATEGORIES))


# ── grading each source ──────────────────────────────────────────────────────

def from_rule(hit: Optional[RuleSuggestion], account_name: Optional[str]) -> Optional[Draft]:
    """A rule the CA wrote. Always READY: a human already decided this."""
    if hit is None or hit.is_empty():
        return None
    if not (hit.account_id or hit.category):
        return None                        # a narration-only rule proposes no posting
    label = account_name or hit.category or ""
    reason = f"Rule “{hit.rule_name}”" if hit.rule_name else "A rule"
    return Draft(
        source=SOURCE_RULE, grade=GRADE_READY, label=label, reason=reason,
        account_id=hit.account_id, category=hit.category, rule_id=hit.rule_id,
        gst_rate_bps=hit.gst_rate_bps, is_interstate=bool(hit.is_interstate),
        payee_type=hit.payee_type, payee_id=hit.payee_id,
        flags_tds_decision=bool(hit.flags_tds_decision),
    )


def _why_it_is_the_one(best: dict, exact: list[dict]) -> Optional[str]:
    """Why the best candidate is the answer and not a question, or None while it is a question."""
    if len(exact) == 1:
        return "exact amount, the only document that fits"
    named = [s for s in exact if s.get("number_in_narration")]
    if len(named) != 1 or named[0] is not best or any(s.get("matched_entity_type") not in ("sales_invoice", "purchase_bill") for s in exact):
        return None
    others = "1 other document has" if len(exact) == 2 else f"{len(exact) - 1} other documents have"
    return f"exact amount, and the bank printed its number; {others} the same amount"


def from_documents(suggestions: Iterable[dict]) -> Optional[Draft]:
    """The ranked candidates the matcher produced (wire dicts, best first).

    READY needs an exact amount, a high score, and NO other exact candidate, or one whose own number the bank printed on the line while
    every other is an open document it did not name (two invoices of one amount, and the narration says which). Money already in the books
    at this amount is never outvoted by a printed number: the invoice may be the one that receipt was for.
    A short line whose shortfall looks like TDS is PROPOSED with the question
    on it — it settles through the settlement modal, never in bulk, because
    someone has to say what the shortfall was.
    """
    ranked = [s for s in (suggestions or []) if s]
    if not ranked:
        return None
    best = ranked[0]
    exact = [s for s in ranked if int(s.get("difference_paise") or 0) == 0]
    conf = int(best.get("confidence") or 0)
    diff = int(best.get("difference_paise") or 0)
    label = str(best.get("label") or "")
    base: dict[str, Any] = dict(source=SOURCE_DOCUMENT, label=label,
                entity_type=best.get("matched_entity_type"),
                entity_id=best.get("matched_entity_id"))

    settled = _why_it_is_the_one(best, exact)
    if diff == 0 and conf >= DOCUMENT_READY_CONFIDENCE and settled:
        return Draft(grade=GRADE_READY, reason=settled, **base)
    if diff == 0 and len(exact) > 1:
        return Draft(grade=GRADE_PROPOSED,
                     reason=f"{len(exact)} documents have exactly this amount — which one?",
                     **base)
    if diff > 0:
        rate = best.get("tds_rate_bps")
        why = (f"short by {_rupees(diff)} — TDS at {_rate_label(int(rate))}?"
               if rate else f"short by {_rupees(diff)} — bank charges, or TDS?")
        return Draft(grade=GRADE_PROPOSED, reason=why, **base)
    if conf >= DOCUMENT_PROPOSE_CONFIDENCE:
        return Draft(grade=GRADE_PROPOSED, reason="exact amount — confirm it is this one", **base)
    return None


def from_history(s: Optional[HistorySuggestion], account_name: Optional[str]) -> Optional[Draft]:
    """How this payee was coded before. The reason IS the evidence sentence."""
    if s is None or not (s.account_id or s.category):
        return None
    label = account_name or s.category or ""
    ready = bool(s.is_unanimous) and int(s.total_seen or 0) >= HISTORY_READY_MIN_POSTINGS
    return Draft(
        source=SOURCE_HISTORY, grade=GRADE_READY if ready else GRADE_PROPOSED,
        label=label, reason=describe_history(s),
        account_id=s.account_id, category=s.category,
    )


def from_transfer(pair: Optional[dict], this_id: str, other_account_name: Optional[str]) -> Optional[Draft]:
    """The counterpart line on another of the client's own accounts (the
    transfer service's wire dict). Written on BOTH sides, pointing at the
    other, so neither reads as unexplained; passing either side pairs them
    and posts the paying side."""
    if not pair:
        return None
    primary, counter = pair.get("primary_id"), pair.get("counterpart_id")
    if this_id not in (primary, counter):
        return None
    other = counter if this_id == primary else primary
    ready = pair.get("confidence") == "high" and bool(pair.get("is_unambiguous"))
    side = "to" if this_id == primary else "from"
    label = f"{side} {other_account_name}" if other_account_name else pair.get("summary") or "own account"
    return Draft(
        source=SOURCE_TRANSFER, grade=GRADE_READY if ready else GRADE_PROPOSED,
        label=label, reason=str(pair.get("summary") or "same amount on another own account"),
        category=TRANSFER, entity_type="bank_transaction", entity_id=other,
    )


def _day(value) -> Optional[date]:
    """A date from a stored value ('2026-04-07' or '2026-04-07T00:00:00+00:00'), or None when it cannot be read."""
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        # Not a date. A DATE or timestamp column always reads back as ISO text, so a stored one never lands here: this is an absent value or text that
        # was never a date, and None says there is none.
        return None


def from_challan(txn: dict, challans: Iterable[dict]) -> Optional[Draft]:
    """A debit whose amount is the total of EXACTLY ONE recorded TDS challan that is tied to nothing in the ledger, paid within a week
    of the line's date (POST-A-272).

    WHY IT EXISTS. The tax a deductor deposits leaves the bank on a statement line, and the product's one path for that money is passing
    the line (the ordinary bank-line posting writes Dr <liability> / Cr Bank). The challan the CA records from the portal carries the
    deposit's own facts and no ledger entry, so TDS Payable kept its whole credit until somebody coded the line by hand and nothing
    offered the line whose amount equals a recorded challan. This is that offer, and only that: it POSTS NOTHING from the challan (which
    would debit the liability twice) and it ties the challan to the entry only when the line is passed.

    PROPOSED, NEVER READY. An amount is not a payment: two challans of one amount are a question, and a debit of a round figure can be
    something else. So the grade is always `proposed` ("Pass N ready" never reaches it), and a line that more than one challan fits gets
    no draft at all rather than a guess between them (the CA ties it from the Challans tab, which lists the entries that could be the
    payment). The window is `CHALLAN_WINDOW_DAYS`, the one the challan's own candidate list uses: a product tolerance between the day the
    CA says the tax was paid and the day the bank shows it, not a statutory period.

    Each row of `challans` carries `id`, `challan_no`, `payment_date`, `total_paise` and the ledger account its section clears
    (`account_id`, `account_name`); the service resolves the account, so a client whose chart has none never reaches here.
    """
    debit, credit = int(txn.get("debit_paise") or 0), int(txn.get("credit_paise") or 0)
    if debit <= 0 or credit != 0:
        return None
    on = _day(txn.get("transaction_date"))
    if on is None:
        return None
    fits = []
    for c in challans or []:
        paid = _day(c.get("payment_date"))
        if (paid is not None and int(c.get("total_paise") or 0) == debit and c.get("account_id")
                and abs((on - paid).days) <= CHALLAN_WINDOW_DAYS):
            fits.append(c)
    if len(fits) != 1:
        return None
    c = fits[0]
    number = str(c.get("challan_no") or "").strip()
    named = f"challan {number}" if number else "a recorded challan"
    return Draft(
        source=SOURCE_CHALLAN, grade=GRADE_PROPOSED,
        label=f"TDS {named}",
        reason=(f"exactly the total of TDS {named} (paid {day_text(c.get('payment_date'))}), which is not tied to the ledger yet — "
                f"is this its payment? Passing it posts Dr {c.get('account_name') or 'TDS Payable'} / Cr Bank and ties the challan."),
        account_id=c["account_id"], entity_type="tds_challan", entity_id=c["id"],
    )


def from_loan_instalment(txn: dict, instalments: Iterable[dict]) -> Optional[Draft]:
    """A debit that is EXACTLY ONE open instalment of a loan, due within a week of the line's date: offered already split into what
    repays the loan and what is interest (POST-B-240).

    PROPOSED, NEVER READY, for a challan's reasons above: an amount is not a payment, and two loans with one instalment are a question.
    Each row carries the instalment, its loan's name and the two ledgers (`domain/loans/schedule` says where the split comes from).
    """
    debit, credit, on = int(txn.get("debit_paise") or 0), int(txn.get("credit_paise") or 0), _day(txn.get("transaction_date"))
    if debit <= 0 or credit != 0 or on is None:
        return None
    fits = [i for i in instalments or [] if int(i["instalment_paise"]) == debit and abs((on - i["due_on"]).days) <= CHALLAN_WINDOW_DAYS]
    if len(fits) != 1:
        return None
    i = fits[0]
    principal, interest = int(i["principal_paise"]), int(i["interest_paise"])
    parts = ([f"{_rupees(principal)} to {i['principal_account_name']}"] if principal else []) + (
        [f"{_rupees(interest)} to {i['interest_account_name']}"] if interest else [])
    asks = i.get("lender_is_a_bank") is False and interest > 0
    return Draft(
        source=SOURCE_INSTALMENT, grade=GRADE_PROPOSED, label=f"Loan instalment {i['instalment_no']}, {i['lender_name']}",
        reason=(f"exactly instalment {i['instalment_no']} of the {i['lender_name']} loan, due {day_text(i['due_on'])}. Is this its payment? Passing it posts "
                + " and ".join(parts) + "." + (" The lender is not a bank, so the line will ask whether tax had to be deducted on the interest." if asks else "")),
        account_id=i["principal_account_id"] if principal else i["interest_account_id"],
        entity_type="loan_instalment", entity_id=i["id"], flags_tds_decision=asks,
    )


def _answers_half_of_it(d: Optional[Draft], its_ledgers: Iterable[str]) -> bool:
    """Whether a rule or a habit puts the whole of an instalment on one of the loan's own two ledgers."""
    return d is not None and d.source in (SOURCE_RULE, SOURCE_HISTORY) and d.account_id in set(its_ledgers)


# ── choosing ─────────────────────────────────────────────────────────────────

def choose(rule: Optional[Draft], document: Optional[Draft],
           transfer: Optional[Draft], history: Optional[Draft],
           challan: Optional[Draft] = None, instalment: Optional[Draft] = None,
           instalment_ledgers: Iterable[str] = ()) -> Optional[Draft]:
    """One draft per row. READY from any source beats PROPOSED from any
    source; within a grade, rule > document > challan > instalment > transfer > history.

    ONE EXCEPTION (POST-B-240). A rule, or a habit three postings long, that puts the whole of a loan's instalment on the loan's own
    ledger (or on its interest ledger) is the half-answer the schedule was recorded to complete. It is READY, so it would be passed in
    bulk with the interest inside the loan's balance. Where the line is an instalment of that very loan it gives way to the split.

    Why a rule first: a human wrote it for this narration. Why a document
    before a transfer: settling a specific invoice is a stronger claim than
    "the same amount arrived in another account". Why a challan between the
    two: a recorded statutory deposit of exactly this amount is a stronger
    claim than a same-amount movement between own accounts, and weaker than
    an invoice the line settles (and it is only ever PROPOSED, so it never
    outranks a READY draft of any source). Why history last: it is the only
    source that is an inference rather than a fact.
    """
    if instalment is not None:
        rule = None if _answers_half_of_it(rule, instalment_ledgers) else rule
        history = None if _answers_half_of_it(history, instalment_ledgers) else history
    ranked = [d for d in (rule, document, challan, instalment, transfer, history) if d is not None]
    for grade in (GRADE_READY, GRADE_PROPOSED):
        for d in ranked:
            if d.grade == grade:
                return d
    return None


def draft_changed(row: dict, draft: Optional[Draft]) -> bool:
    """Whether writing `draft` would change what the row already carries.
    Redraft writes only what changed, so a steady-state pass over three
    thousand open lines is three thousand reads and no writes."""
    want = draft.as_columns() if draft else EMPTY_DRAFT_COLUMNS
    for k, v in want.items():
        have = row.get(k)
        # EVERY boolean draft column is compared as a boolean, stated as the
        # rule rather than as a list of column names. It used to read
        # `if k == "draft_is_interstate"`, and the second such column (D19's
        # `draft_flags_tds_decision`) broke three tests the day it was added:
        # those columns are NOT NULL DEFAULT false, so a row read with a narrow
        # projection has no key at all, `None != False`, and every steady-state
        # pass would rewrite all three thousand open lines it was written to
        # leave alone. Keyed off the EMPTY map's own type, so a third boolean
        # needs nothing here.
        if isinstance(EMPTY_DRAFT_COLUMNS.get(k), bool):
            have = bool(have)
        if have != v:
            return True
    return False
