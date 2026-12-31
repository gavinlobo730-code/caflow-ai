"""
Splitting one bank line across several GL accounts (Tier 1.2).

WHY THIS EXISTS
    One debit on a statement is often several things. A ₹47,200 payment to a
    landlord might be ₹40,000 of rent, ₹5,000 of maintenance and ₹2,200 of
    parking; a single vendor payment might cover two cost centres. Until now the
    posting engine could only ever produce a TWO-line entry — one bank leg, one
    counter leg — so the only way to record that was to code the whole amount to
    one account and fix it later with a manual journal.

THE ONE INVARIANT
    The splits must sum EXACTLY to the transaction amount. Not "close enough",
    not "with a rounding line" — exactly. A bank debited a specific number of
    paise, and a journal that does not account for every one of them either does
    not balance or hides the difference in whichever account was last in the
    list. Both are worse than refusing.

    So there is no plug line here and no auto-balancing. `validate_splits`
    refuses, and the caller shows the shortfall.

DIRECTION COMES FROM THE TRANSACTION, NOT THE SPLIT
    Every split amount is POSITIVE. Whether it lands as a debit or a credit is
    decided by the bank line: money out of the bank debits each split account,
    money in credits them. A "negative split" would be a movement in the other
    direction, which is not part of this transaction at all — it is a separate
    one, and modelling it here would let a ₹1,000 debit be recorded as ₹5,000 of
    expense against ₹4,000 of something else.

A PART MAY CARRY ITS OWN GST (POST-B-230, migration 875)
    A bank's ₹1,180 debit can be ₹590 of charges and ₹590 of a locker's rent, each with 18% inside it. The rate is stated on the part,
    because the parts of one line may differ and one of them may carry none. A part's amount includes its tax, exactly as a whole
    line's does, and `charge_gst.non_bank_legs` is what separates it for both. None is "nobody said" and 0 is "it carries none"; both
    post the part whole. A part whose credit s.17(5) blocks posts whole too, as a blocked line does.

Integer paise throughout.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

from domain.accounting.centre_legs import on_the_ledger
from domain.banking.charge_gst import non_bank_legs, split_inclusive_charge
from domain.money_sentence import rupee_text

# A split entry needs somewhere to go and something to put there. More than this
# is optional.
MAX_SPLITS = 50          # a sanity bound; a 50-way split is already pathological
MIN_SPLITS = 2           # one "split" is just an ordinary posting


@dataclass(frozen=True)
class Split:
    """One leg of a split bank line. `amount_paise` is always positive."""
    account_id: str
    amount_paise: int
    narration: Optional[str] = None
    gst_rate_bps: Optional[int] = None
    gst_is_interstate: bool = False
    gst_credit_blocked_clause: Optional[str] = None
    gst_place_of_supply: Optional[str] = None
    gst_recipient_class: Optional[str] = None
    cost_centre_id: Optional[str] = None

    @property
    def separates_gst(self) -> bool:
        """Whether posting this part puts tax on a GST ledger: it has a rate and its credit is not blocked."""
        return bool(self.gst_rate_bps) and self.gst_credit_blocked_clause is None


def carries_gst(splits: Optional[Iterable[Split]]) -> bool:
    """Whether any part declares GST: the return then reads the parts of this line, blocked ones included."""
    return any(bool(s.gst_rate_bps) for s in splits or ())


class SplitError(ValueError):
    """A split set that cannot be posted, with a message meant for a CA."""


def parse_splits(raw: Iterable[dict]) -> list[Split]:
    """Turn request/DB dicts into Splits, rejecting anything unusable."""
    out: list[Split] = []
    for i, r in enumerate(raw or []):
        account_id = str(r.get("account_id") or "").strip()
        if not account_id:
            raise SplitError(f"Split {i + 1} has no account selected.")
        given: Any = r.get("amount_paise")
        try:
            amount = int(given)
        except (TypeError, ValueError) as _cause:
            raise SplitError(f"Split {i + 1} has no amount.") from _cause
        narration = r.get("narration")
        rate = r.get("gst_rate_bps")
        out.append(Split(account_id, amount,
                         str(narration).strip() if narration else None,
                         int(rate) if rate is not None else None, bool(r.get("gst_is_interstate")),
                         r.get("gst_credit_blocked_clause") or None, r.get("gst_place_of_supply") or None,
                         r.get("gst_recipient_class") or None, r.get("cost_centre_id") or None))
    return out


def validate_splits(splits: list[Split], amount_paise: int) -> None:
    """Refuse anything that would produce a wrong or unbalanced journal.

    Raises SplitError with a message a CA can act on — the shortfall in rupees,
    not "constraint violated".
    """
    total_expected = int(amount_paise)
    if total_expected <= 0:
        raise SplitError("The transaction has no amount to split.")
    if len(splits) < MIN_SPLITS:
        raise SplitError(
            "A split needs at least two lines — for a single account, post it "
            "the ordinary way.")
    if len(splits) > MAX_SPLITS:
        raise SplitError(f"A bank line can be split at most {MAX_SPLITS} ways.")

    for i, s in enumerate(splits):
        if s.amount_paise <= 0:
            # Not merely invalid — a negative leg would let the split total look
            # right while describing a movement the bank never made.
            raise SplitError(
                f"Split {i + 1} must be a positive amount. Every split moves in "
                "the same direction as the bank line.")

    total = sum(s.amount_paise for s in splits)
    if total != total_expected:
        short = total_expected - total
        raise SplitError(
            f"The splits come to {_rupees(total)} but the transaction is "
            f"{_rupees(total_expected)} — "
            + (f"{_rupees(short)} is unallocated." if short > 0
               else f"{_rupees(-short)} too much has been allocated."))


def _rupees(paise: int) -> str:
    """₹ for a human-readable error. Display only — never fed back into maths."""
    return rupee_text(paise)


def _legs_of(s: Split, *, is_credit: bool, tax_account: Optional[Callable[[str], str]]) -> list[dict]:
    """The legs one part puts on the entry: itself, or its taxable value and its tax. `tax_account` answers a head (CGST, SGST, IGST)
    with the ledger it goes to; it is asked only where a part separates tax, so a split with none needs no GST ledger."""
    words = s.narration or "Split allocation"
    if not s.separates_gst:
        return [{"account_id": s.account_id, "cost_centre_id": s.cost_centre_id,
                 "debit_paise": 0 if is_credit else s.amount_paise,
                 "credit_paise": s.amount_paise if is_credit else 0,
                 "narration": words}]
    if tax_account is None:
        raise SplitError("The ledgers for this part's GST were not given.")
    try:
        gst = split_inclusive_charge(s.amount_paise, int(s.gst_rate_bps or 0), s.gst_is_interstate)
        heads = {}
        if gst.has_gst:
            heads = ({"igst_account_id": tax_account("IGST")} if s.gst_is_interstate
                     else {"cgst_account_id": tax_account("CGST"), "sgst_account_id": tax_account("SGST")})
        return on_the_ledger(non_bank_legs(gst, counter_account_id=s.account_id, is_credit=is_credit, narration=words, **heads), s.account_id, s.cost_centre_id)
    except ValueError as e:
        raise SplitError(str(e)) from e


def build_split_lines(splits: list[Split], *, is_credit: bool,
                      bank_account_id: str, amount_paise: int,
                      tax_account: Optional[Callable[[str], str]] = None) -> list[dict]:
    """The n-leg balanced journal for a split bank line.

        money OUT of the bank      Dr each split account (its own amount)
                                       Cr Bank (the total)
        money INTO the bank        Dr Bank (the total)
                                       Cr each split account (its own amount)

    One bank leg for the whole amount and one leg per split — never one bank leg
    per split, which would balance just as well but litter the bank ledger with
    fragments of a single real movement and break reconciliation against the
    statement line.
    """
    if not bank_account_id:
        raise SplitError("The bank account is required.")
    same = [s for s in splits if s.account_id == bank_account_id]
    if same:
        # One leg of a split pointing at the statement's OWN bank ledger is the
        # same fault as the two-leg case, hidden better: the journal still
        # balances, the other legs still look right, and the bank ledger quietly
        # carries a debit and a credit for part of one movement. Reconciliation
        # then shows the line as posted with a fragment of it unclassified.
        raise SplitError(
            "A split cannot allocate to the account the statement itself "
            "belongs to — that leg would debit and credit the same ledger. "
            "Use a Contra/Transfer if the money moved to another own account.")
    validate_splits(splits, amount_paise)

    total = sum(s.amount_paise for s in splits)
    lines: list[dict] = []

    if is_credit:                       # money in: bank is debited once
        lines.append({"account_id": bank_account_id,
                      "debit_paise": total, "credit_paise": 0,
                      "narration": "Bank receipt (split)"})
        for s in splits:
            lines.extend(_legs_of(s, is_credit=True, tax_account=tax_account))
    else:                               # money out: bank is credited once
        for s in splits:
            lines.extend(_legs_of(s, is_credit=False, tax_account=tax_account))
        lines.append({"account_id": bank_account_id,
                      "debit_paise": 0, "credit_paise": total,
                      "narration": "Bank payment (split)"})

    # The validation above already guarantees this. Assert it anyway: this is
    # the last point before the lines reach the ledger, and a silent imbalance
    # here is exactly the failure the double-entry engine exists to prevent.
    dr = sum(l["debit_paise"] for l in lines)
    cr = sum(l["credit_paise"] for l in lines)
    if dr != cr:
        raise SplitError(f"Split lines do not balance: {dr} vs {cr}")
    return lines


def unallocated_paise(splits: list[Split], amount_paise: int) -> int:
    """What is left to allocate. Positive = short, negative = over-allocated.

    For the UI's live indicator, so the person splitting can see the gap close
    rather than discovering it when they try to post.
    """
    return int(amount_paise) - sum(s.amount_paise for s in splits)
