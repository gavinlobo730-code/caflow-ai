"""
CGST Rule 43 — input tax credit on CAPITAL GOODS used partly for exempt
supplies, apportioned monthly over a five-year life.

WHAT THE RULE DOES

    A business that makes both taxable and exempt supplies cannot keep the
    whole credit on a machine used for both. Rule 43 spreads that credit over
    SIXTY tax periods and, in each one, adds back the exempt-turnover share as
    output tax. The letters are the rule's own:

        A   the credit taken on one common capital good        43(1)(c)
        Tc  the aggregate of A over common capital goods       43(1)(d)
        Tm  a period's share of one good's credit, A ÷ 60      43(1)(e)
        Tr  Σ Tm over goods whose useful life REMAINS          43(1)(f)
        Te  (E ÷ F) × Tr — the amount added to output tax      43(1)(g)/(h)

        E   aggregate value of EXEMPT supplies in the period
        F   total turnover in the State in the period

    Rule 43(2) computes Te separately for IGST, CGST and SGST/UTGST, so this
    module carries three figures throughout and never a single total.

THE THREE USES, AND WHY AN UNCLASSIFIED ASSET IS REFUSED

    43(1)(a) exclusively for non-business or exempt supplies — NO credit.
    43(1)(b) exclusively for supplies other than exempt, zero-rated included —
             FULL credit, and no Te ever.
    43(1)(c) everything else — COMMON, and this rule applies.

    Only the CA knows which. Guessing is unsafe in BOTH directions, which is
    why `fixed_assets.rule_43_use` is nullable and a NULL is reported rather
    than assumed:

      * assuming COMMON reverses credit on a machine used only for taxable
        supplies — the business loses credit §16(1) gives it;
      * assuming EXCLUSIVELY TAXABLE leaves Te unpaid, and 43(1)(h) attaches
        interest to it, so the shortfall grows.

    Same shape as `vendors.msme_status` and `chart_of_accounts.unbilled_dues_side`:
    a fact about the world that no ledger holds, refused and named.

AN ASSET THAT CHANGES USE (POST-B-111, migration 971; the provisos as the consolidated Rules carry them)

    The register keeps the day each change happened, so an asset is judged by what it was used for in the tax period and not by what it is used for now.
    A period in which it was common on any day is a common period.

    (a) to (c)  "input tax ... denoted as 'A' shall be credited to the electronic credit ledger subject to the condition that the ineligible credit attributable to
                the period during which such capital goods were covered by clause (a), denoted as 'Tie', shall be calculated at the rate of five percentage points for
                every quarter or part thereof and added to the output tax liability of the tax period in which such credit is claimed". So the period of the change
                claims A whole and gives Tie back, and A joins Tc from then on. The quarters run from the invoice, as rule 40 counts them.
    (b) to (c)  "the input tax credit claimed in respect of such capital good(s) shall be added to arrive at the aggregate value 'Tc'": A joins Tc, whole.
    to (a) or (b) from another use: the rule gives no computation. The asset is no longer a common one, so it leaves Tc, and what the credit already taken comes to
                is said to be the CA's to settle, once, in the period of the change.

WHAT COMES OUT OF E AND F is `domain/gst/exempt_turnover.py`, for this rule and Rule 42 alike.

WHAT IS LEFT TO THE CA. Rule 42 is `rule_42.py`. The rule does not say whether the sixtieths go on after the asset is sold; they are counted, and the answer says so.

WHAT IT DOES NOT DO EITHER: post anything. `services/itc_register_service`
records the deliberate choice that giving credit back is a real movement the CA
raises as a journal, and this module only says how much.
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Iterable, Optional, Sequence

from domain.compliance_engine import november_30_cutoff
from domain.day_text import day_text
from domain.gst.section_18_6 import quarters_or_part

#: Rule 43(1)(c) — "the useful life of such goods shall be taken as five years
#: from the date of the invoice".
USEFUL_LIFE_MONTHS = 60

#: `fixed_assets.rule_43_use`. NULL is a fourth state and is the default.
USE_COMMON = "common"
USE_EXCLUSIVELY_EXEMPT = "exclusively_exempt"
USE_EXCLUSIVELY_TAXABLE = "exclusively_taxable"
VALID_USES = (USE_COMMON, USE_EXCLUSIVELY_EXEMPT, USE_EXCLUSIVELY_TAXABLE)

HEADS = ("igst", "cgst", "sgst")

GAP_USE_NOT_CLASSIFIED = "rule_43_use_not_classified"
GAP_ITC_NOT_STATED = "rule_43_itc_eligibility_not_stated"
GAP_NO_INVOICE_DATE = "rule_43_no_invoice_date"
GAP_NO_TURNOVER = "rule_43_no_turnover_in_the_period"

GAP_CLAIM_NOT_STATED = "rule_43_claim_on_change_not_stated"

#: The proviso to 43(1)(c): "five percentage points for every quarter or part thereof". Twenty quarters are the whole five years.
TIE_POINTS_PER_QUARTER = 5
WHOLE_LIFE_QUARTERS = 20

IN_WORDS = {
    USE_COMMON: "both taxable and exempt supplies",
    USE_EXCLUSIVELY_EXEMPT: "exempt or non-business supplies only",
    USE_EXCLUSIVELY_TAXABLE: "taxable or zero-rated supplies only",
}


@dataclass(frozen=True)
class UseChange:
    """The day an asset went from one of the rule's three uses to another."""
    changed_on: date
    from_use: str
    to_use: str
    #: Asked only where an asset of clause (a) becomes common: whether its credit is claimed on the change. A credit barred by s.17(5) is not.
    credit_claimed: Optional[bool] = None


@dataclass(frozen=True)
class CapitalGood:
    """One asset, as Rule 43 needs to see it."""
    asset_id: str
    asset_name: str
    #: Rule 43(1)(c): the five years run "from the date of the invoice".
    invoice_date: Optional[date]
    #: The tax on the acquisition, by head, in paise.
    igst_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    #: `fixed_assets.itc_eligible` — True credited, False blocked under §17(5)
    #: and capitalised, None not stated (an asset predating migration 343).
    itc_eligible: Optional[bool] = None
    #: `fixed_assets.rule_43_use` — one of VALID_USES, or None. What it is used for NOW: `changes` say since when.
    use: Optional[str] = None
    changes: tuple[UseChange, ...] = ()
    disposed_on: Optional[date] = None

    def credit_paise(self, head: str) -> int:
        return max(0, int(getattr(self, f"{head}_paise") or 0))

    def credits(self) -> dict[str, int]:
        return {h: self.credit_paise(h) for h in HEADS}

    def first_use(self) -> Optional[str]:
        return self.changes[0].from_use if self.changes else self.use

    def uses_between(self, first: date, last: date) -> tuple[Optional[str], ...]:
        """What it was used for on the days from `first` to `last`, in order."""
        if not self.changes:
            return (self.use,)
        out: list[Optional[str]] = []
        began = date.min
        for use, until in [(self.first_use(), self.changes[0].changed_on),
                           *((c.to_use, after.changed_on) for c, after in zip(self.changes, self.changes[1:], strict=False)),
                           (self.changes[-1].to_use, date.max)]:
            if began <= last and until > first:
                out.append(use)
            began = until
        return tuple(out)

    def changes_in(self, first: date, last: date) -> list[UseChange]:
        return [c for c in self.changes if first <= c.changed_on <= last]


@dataclass(frozen=True)
class Turnover:
    """E and F for the tax period, in paise, exclusive of tax.

    `exempt_paise` is §2(47)'s exempt supply, which INCLUDES a non-taxable
    supply (§2(78)) — so nil-rated, wholly exempt under §11, and non-GST
    together. Zero-rated supplies are deliberately NOT in it: §16(1) of the
    IGST Act allows credit on them and Rule 43(1)(b) names them expressly as
    supplies "other than exempted supplies".

    `total_paise` is turnover in the State under §2(112): taxable supplies,
    exempt supplies, exports and inter-State supplies, excluding tax itself and
    excluding inward supplies on reverse charge.
    """
    exempt_paise: int
    total_paise: int


@dataclass(frozen=True)
class AssetLine:
    """What one asset contributed, and why it contributed nothing."""
    asset_id: str
    asset_name: str
    use: Optional[str]
    #: Which of the sixty periods this is for the asset — 1-based. None where
    #: it does not participate.
    period_index: Optional[int]
    included: bool
    reason: str
    #: A ÷ 60 for this asset, per head, before the E/F share. Exact paise are
    #: not taken here — the division happens once, on the aggregate.
    credit_paise: dict = field(default_factory=dict)


@dataclass(frozen=True)
class CameIntoCommonUse:
    """An asset of clause (a) that became common in the period: the credit A it claims, and Tie, the part of it to give back."""
    asset_id: str
    asset_name: str
    changed_on: date
    quarters: int
    credit_paise: dict[str, int]
    tie_paise: dict[str, int]


@dataclass(frozen=True)
class Rule43Result:
    """The period's answer, per head, with everything it rests on."""
    period: str
    #: Te — the amount to be added to output tax liability, per head.
    te_paise: dict
    #: Tr × 60, per head: the aggregate A over participating commons. Kept
    #: undivided so a reader can check the arithmetic without rounding.
    common_credit_paise: dict
    turnover: Optional[Turnover]
    lines: tuple
    #: Assets that could not be judged, one sentence each.
    gaps: tuple
    #: Things true of the whole answer.
    caveats: tuple
    #: True where Te could not be computed at all.
    refused: bool
    refusal: str = ""
    #: The assets that came into common use in the period, with their Tie. It does not depend on the turnover, so a refused Te leaves it standing.
    came_in: tuple[CameIntoCommonUse, ...] = ()

    @property
    def tie_paise(self) -> dict[str, int]:
        return {h: sum(c.tie_paise[h] for c in self.came_in) for h in HEADS}

    def to_dict(self) -> dict:
        return {
            "period": self.period,
            "te_paise": dict(self.te_paise),
            "te_total_paise": sum(self.te_paise.values()),
            "common_credit_paise": dict(self.common_credit_paise),
            "exempt_turnover_paise": self.turnover.exempt_paise if self.turnover else None,
            "total_turnover_paise": self.turnover.total_paise if self.turnover else None,
            "useful_life_months": USEFUL_LIFE_MONTHS,
            "assets": [
                {
                    "asset_id": ln.asset_id,
                    "asset_name": ln.asset_name,
                    "use": ln.use,
                    "period_index": ln.period_index,
                    "included": ln.included,
                    "reason": ln.reason,
                    "credit_paise": dict(ln.credit_paise),
                }
                for ln in self.lines
            ],
            "gaps": list(self.gaps),
            "caveats": list(self.caveats),
            "refused": self.refused,
            "refusal": self.refusal,
            "tie_paise": self.tie_paise,
            "tie_total_paise": sum(self.tie_paise.values()),
            # What the period gives back in all, head by head: Te and Tie.
            "to_give_back_paise": {h: self.te_paise[h] + self.tie_paise[h] for h in HEADS},
            "came_into_common_use": [
                {"asset_id": c.asset_id, "asset_name": c.asset_name, "changed_on": c.changed_on.isoformat(), "quarters": c.quarters,
                 "credit_paise": dict(c.credit_paise), "tie_paise": dict(c.tie_paise)} for c in self.came_in],
        }


def _months_between(earlier: date, later: date) -> int:
    """Whole calendar months from `earlier`'s month to `later`'s month.

    Month arithmetic, not day arithmetic, and deliberately so: Rule 43 spreads
    a credit over sixty TAX PERIODS, and a tax period is a month. An asset
    invoiced on the 28th and one invoiced on the 2nd of the same month take
    their first instalment in the same return.
    """
    return (later.year - earlier.year) * 12 + (later.month - earlier.month)


def period_index(invoice_date: date, period_start: date) -> int:
    """Which of the sixty instalments this tax period is — 1-based.

    Returns 0 or less for a period BEFORE the asset was acquired, and 61 or
    more once the life has run out.

    WHY 1-BASED AND WHY EXACTLY SIXTY. Rule 43(1)(c) gives a useful life of
    "five years from the date of the invoice" and (e) divides by sixty, so the
    credit is designed to come back in sixty equal instalments. Counting the
    month of the invoice as the first makes them sixty exactly, and settles
    the "useful life remains DURING the tax period" question in the month the
    five years expire without any part-of-a-month arithmetic.
    """
    return _months_between(invoice_date, period_start) + 1


def _ceil_div(numerator: int, denominator: int) -> int:
    """Round UP.

    Te is added to the output tax liability and Rule 43(1)(h) attaches "the
    applicable interest" to it, so an understated figure is a shortfall that
    grows. Rounding up is the direction that cannot create one — the same
    reasoning as the §50 interest and the ESI contribution, and the opposite of
    the GST discount, which floors because there understating cannot
    under-declare tax.
    """
    if denominator <= 0:
        raise ZeroDivisionError("denominator must be positive")
    return -(-numerator // denominator)


@dataclass(frozen=True)
class _Judged:
    """One asset in one period: its line, what has to be settled before it can be judged, what is said of it, and whether its credit is in Tc."""
    line: AssetLine
    gap: Optional[str] = None
    note: Optional[str] = None
    joins: bool = False
    came_in: Optional[CameIntoCommonUse] = None


def _left_out(g: CapitalGood, use: Optional[str], reason: str, *, gap: Optional[str] = None, index: Optional[int] = None) -> _Judged:
    return _Judged(AssetLine(g.asset_id, g.asset_name, use, index, False, reason, g.credits()), gap=gap)


def _not_common(g: CapitalGood, use: str, changes: Sequence[UseChange]) -> _Judged:
    """An asset of clause (a) or (b) at the end of the period. A change into it made in the period is one the rule gives no computation for."""
    moved, change = None, changes[-1] if changes else None
    if change is not None:
        moved = (f"{g.asset_name}: since {day_text(change.changed_on)} it is used for {IN_WORDS[use]}, and before that for {IN_WORDS[change.from_use]}. Rule 43 gives no "
                 f"computation for that change, so what becomes of its credit is yours to settle.")
    if use == USE_EXCLUSIVELY_EXEMPT:
        if not g.changes and g.itc_eligible is True:
            return _left_out(g, use, "Rule 43(1)(a): used exclusively for exempt or non-business supplies, so no credit was available, but it is recorded as taken.", gap=(
                f"{g.asset_name}: its credit is recorded as taken, and Rule 43(1)(a) gives none on an asset used only for exempt or non-business supplies. "
                f"Correct what it is used for, or reverse the credit."))
        return _left_out(g, use, "Rule 43(1)(a) — used exclusively for exempt or non-business supplies, so no credit was available and there is nothing to reverse.", gap=moved)
    return _left_out(g, use, "Rule 43(1)(b) — used exclusively for supplies other than exempt ones, zero-rated included, so the whole credit stands and Rule 43 never reaches it.",
                     gap=moved)


def _credit_missing(g: CapitalGood) -> Optional[_Judged]:
    """Why a common asset has no credit to apportion, or None where it has. An asset that began under clause (a) took its credit on the change, not on purchase."""
    if g.first_use() == USE_EXCLUSIVELY_EXEMPT and g.changes[0].to_use == USE_COMMON and g.itc_eligible is not True:
        claimed = g.changes[0].credit_claimed
        if claimed is None:
            return _left_out(g, USE_COMMON, GAP_CLAIM_NOT_STATED, gap=(
                f"{g.asset_name}: whether its credit was claimed when it became common on {day_text(g.changes[0].changed_on)} is not recorded, so it is left out."))
        return None if claimed else _left_out(g, USE_COMMON, "Its credit was not claimed when it became common, so there is nothing to apportion.")
    if g.itc_eligible is None:
        return _left_out(g, USE_COMMON, GAP_ITC_NOT_STATED, gap=(
            f"{g.asset_name}: whether the tax on this acquisition was CLAIMED as credit is not recorded (it predates the column). "
            f"Rule 43 apportions credit actually taken, so it is left out."))
    if g.itc_eligible is False:
        return _left_out(g, USE_COMMON, "No credit was taken — the tax is blocked under §17(5) and was capitalised into the cost, so there is nothing to apportion.")
    return None


def _outside_its_life(g: CapitalGood, period_start: date) -> tuple[int, Optional[_Judged]]:
    if g.invoice_date is None:
        return 0, _left_out(g, USE_COMMON, GAP_NO_INVOICE_DATE, gap=(
            f"{g.asset_name}: no acquisition date, so the five years Rule 43(1)(c) counts \"from the date of the invoice\" cannot be measured."))
    idx = period_index(g.invoice_date, period_start)
    if idx < 1:
        return idx, _left_out(g, USE_COMMON, "Acquired after this tax period.", index=idx)
    if idx > USEFUL_LIFE_MONTHS:
        return idx, _left_out(g, USE_COMMON, f"The five-year useful life ran out — this would be instalment {idx} of {USEFUL_LIFE_MONTHS}.", index=idx)
    if not any(g.credits().values()):
        return idx, _left_out(g, USE_COMMON, "No GST recorded on the acquisition, so there is no credit to apportion.", index=idx)
    return idx, None


def tie_of(credit: dict[str, int], invoice_date: date, changed_on: date) -> tuple[int, dict[str, int]]:
    """The quarters an asset spent under clause (a), and Tie on its credit for them, head by head. Rounded up, for the reason `_ceil_div` gives."""
    quarters = min(WHOLE_LIFE_QUARTERS, quarters_or_part(invoice_date, changed_on))
    return quarters, {h: _ceil_div(credit[h] * TIE_POINTS_PER_QUARTER * quarters, 100) for h in HEADS}


def _came_in(g: CapitalGood, changes: Sequence[UseChange]) -> tuple[Optional[CameIntoCommonUse], Optional[str], Optional[str]]:
    """What the period of a change into common use owes, what has to be settled first, and what is said of it."""
    change = next((c for c in changes if c.to_use == USE_COMMON and c.from_use == USE_EXCLUSIVELY_EXEMPT), None)
    if change is None or g.invoice_date is None:
        return None, None, None
    if change is not g.changes[0]:
        return None, (f"{g.asset_name}: it was used for exempt or non-business supplies only until {day_text(change.changed_on)}, after another use before that. Rule 43 does "
                      f"not say what is given back for that time, so none is worked out."), None
    if g.itc_eligible is True:
        return None, (f"{g.asset_name}: its credit is recorded as taken when it was bought, though it was used for exempt or non-business supplies only until "
                      f"{day_text(change.changed_on)}. Settle that credit first: nothing is worked out here for that time."), None
    quarters, tie = tie_of(g.credits(), g.invoice_date, change.changed_on)
    closes = november_30_cutoff(g.invoice_date.year + (g.invoice_date.month >= 4))
    late = (f"{g.asset_name}: section 16(4) closed the credit on its invoice by {day_text(closes)}, before it became common. Rule 43 does not say it is set aside for this claim."
            if change.changed_on > closes else None)
    return CameIntoCommonUse(g.asset_id, g.asset_name, change.changed_on, quarters, g.credits(), tie), None, late


def _judge(g: CapitalGood, period_start: date) -> _Judged:
    """What the period says of one asset."""
    last = period_start.replace(day=monthrange(period_start.year, period_start.month)[1])
    uses, changes = g.uses_between(period_start, last), g.changes_in(period_start, last)
    if None in uses:
        return _left_out(g, None, GAP_USE_NOT_CLASSIFIED, gap=(
            f"{g.asset_name}: no Rule 43 use recorded. Mark it as used exclusively for exempt supplies (43(1)(a), no credit), exclusively for taxable or zero-rated "
            f"supplies (43(1)(b), full credit), or COMMON (43(1)(c), this reversal). It is left out until then — assuming either way is wrong in a direction that costs "
            f"somebody money."))
    if USE_COMMON not in uses:
        return _not_common(g, str(uses[-1]), changes)
    without = _credit_missing(g)
    if without:
        return without
    idx, outside = _outside_its_life(g, period_start)
    if outside:
        return outside
    came_in, gap, note = _came_in(g, changes)
    if gap is None and uses[-1] != USE_COMMON:
        gap = _not_common(g, str(uses[-1]), changes).gap
    if g.disposed_on is not None and g.disposed_on < period_start:
        note = (f"{g.asset_name} was sold or scrapped on {day_text(g.disposed_on)}. Rule 43 does not say whether its sixtieths stop then, so they are still counted.")
    line = AssetLine(g.asset_id, g.asset_name, USE_COMMON, idx, True, f"Common capital good, instalment {idx} of {USEFUL_LIFE_MONTHS}.", g.credits())
    return _Judged(line, gap=gap, note=note, joins=True, came_in=came_in)


NO_TURNOVER = (
    "Total turnover (F) for this period is nil or unknown, so E ÷ F has no value. The proviso to Rule 43(1)(g) says to take E and F from the last tax period for which "
    "they are available — those are a different period's figures and are not substituted automatically.")


def compute(
    goods: Iterable[CapitalGood],
    *,
    period: str,
    period_start: date,
    turnover: Optional[Turnover],
) -> Rule43Result:
    """Te and Tie for one tax period, per head.

    `period` is the label the caller uses (this module never parses it);
    `period_start` is the first day of the tax period and is what the sixty
    instalments are counted against.
    """
    judged = [_judge(g, period_start) for g in goods]
    # Σ A over the commons whose useful life remains, per head, so the ÷60 and the ×E/F happen ONCE, at the end — a per-asset division would round
    # sixty times and drift.
    common = {h: sum(j.line.credit_paise[h] for j in judged if j.joins) for h in HEADS}
    caveats = [j.note for j in judged if j.note]
    without_te = Rule43Result(
        period=period, te_paise={h: 0 for h in HEADS}, common_credit_paise=common, turnover=turnover, lines=tuple(j.line for j in judged),
        gaps=tuple(j.gap for j in judged if j.gap), caveats=tuple(caveats), refused=True, refusal=NO_TURNOVER, came_in=tuple(j.came_in for j in judged if j.came_in))

    if turnover is None or turnover.total_paise <= 0:
        # The proviso to Rule 43(1)(g): where there is no turnover in the period, or the information is not available, E and F are taken from the LAST period
        # for which they are — which is a different period's figures and cannot be invented here.
        return without_te

    if turnover.exempt_paise <= 0:
        caveats.append(
            "No exempt supplies in this period, so E is nil and Te is nil "
            "however much common credit is running. The instalment still "
            "counts against the sixty."
        )

    # Te = (E ÷ F) × (Σ A ÷ 60), computed as one integer division per head so
    # the rounding happens once rather than three times.
    te = {
        h: _ceil_div(common[h] * max(0, turnover.exempt_paise),
                     USEFUL_LIFE_MONTHS * turnover.total_paise)
        for h in HEADS
    }

    if not any(j.joins for j in judged):
        caveats.append(
            "No common capital good is inside its five-year life this period, "
            "so there is nothing to apportion."
        )

    return replace(without_te, te_paise=te, caveats=tuple(caveats), refused=False, refusal="")
