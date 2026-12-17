"""
Choosing between the tax regimes — IT Act 1961, §115BAC(6) and Rule 21AGA.

Since AY 2024-25 the §115BAC regime is the DEFAULT. A taxpayer who wants the
old regime must opt out, and how they do that — and whether they may ever do it
again — depends entirely on one thing: whether they have income from business
or profession.

§115BAC(6) has two clauses, and they are not variations of one rule.

    CLAUSE (i) — a person WITH income from business or profession.
        The option is exercised in FORM 10-IEA (Rule 21AGA), on or before the
        due date under §139(1). Filed late, or not filed, the new regime
        applies whatever the return says.

        It "once exercised for any previous year can be withdrawn only once for
        a previous year other than the year in which it was exercised and
        thereafter, the person shall never be eligible to exercise the option
        under this sub-section" — except where they cease to have business or
        professional income, when clause (ii) becomes available instead.

        So a business taxpayer has, in effect, one return journey. Opting out,
        then going back to the new regime, closes the old regime to them for
        the rest of their working life.

    CLAUSE (ii) — a person WITHOUT such income.
        The option is exercised in the RETURN itself under §139(1). No form, no
        deadline beyond the return's own, and no lock-out: they may choose
        afresh every year.

WHY THIS IS MODELLED RATHER THAN LEFT TO THE CA

The consequence of getting clause (i) wrong is not a rounding difference. A
missed Form 10-IEA taxes a client on the new regime for a year they planned
around the old one, and it cannot be cured after the due date. A withdrawal
made without realising it is final closes an option worth lakhs over a career.
Neither failure is visible in the return — it computes cleanly either way.

WHAT THIS DOES NOT KNOW

Prior-year elections. The product holds no filing history, so the lock-out
cannot be derived; it is an INPUT (`prior_elections`) the CA supplies, and when
nothing is supplied the result says the history is unknown rather than assuming
the option is available. Assuming availability is the dangerous direction: it
would tell a CA the old regime is open when the client spent it years ago.

FROM TAX YEAR 2026-27, THE INCOME-TAX ACT 2025 (POST-A-725)

s.202(4) of the 2025 Act keeps the same two limbs: (a) with income from
business or profession, the option is exercised on or before the due date
under s.263(1), applies to later years, may be withdrawn only once, and after
that withdrawal is closed while such income lasts; (b) without it, the option
goes along with the return. Rule 136 of the Income-tax Rules 2026 puts every
s.202(4) option IN THE RETURN, business income included, so Form 10-IEA is a
1961-Act form and is not used for those years. s.536(2)(f) deems an option
exercised under the 1961 Act and in force on 1 April 2026 exercised under the
2025 Act, so earlier years' elections still count. Read 15-12-2026 from the
stored Act (s.202(4), s.536(2)(f)) and Rules (rule 136).

All monetary values elsewhere in this package are integer paise; this module
deals in dates and elections only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional

# What a taxpayer did in one earlier year, as the CA reports it.
#   "opted_out"  — exercised the clause (i) option and used the old regime
#   "withdrew"   — withdrew that option and returned to the new regime
ElectionAction = Literal["opted_out", "withdrew"]

# How the election must be made. "in_the_return_by_due_date" is the 2025 Act's limb (a): in the return, on or before its due
# date, with the once-only withdrawal (s.202(4)(a) with rule 136, from tax year 2026-27).
ElectionRoute = Literal["form_10iea", "in_the_return", "in_the_return_by_due_date"]

#: The 31 March that ends tax year 2026-27, the first year the Income-tax Act 2025 governs (s.536(2) speaks of tax years
#: beginning before 1 April 2026 as the repealed Act's).
FIRST_2025_ACT_YEAR_END = 2027


def under_the_2025_act(financial_year_end: int) -> bool:
    return int(financial_year_end) >= FIRST_2025_ACT_YEAR_END


@dataclass(frozen=True)
class PriorElection:
    fy: str
    action: ElectionAction


@dataclass(frozen=True)
class RegimeElectionResult:
    regime: Literal["old", "new"]
    route: ElectionRoute
    form_10iea_required: bool
    due_date: Optional[date]
    # False when the old regime cannot be chosen at all — the option is spent,
    # or the form was filed late.
    election_is_available: bool
    # True when the product cannot tell, because prior-year history was not
    # supplied. Distinct from "unavailable": one is a fact, the other is a gap.
    history_unknown: bool
    reasons: tuple[str, ...]


def election_route(has_business_income: bool, financial_year_end: Optional[int] = None) -> ElectionRoute:
    """Which limb applies. The whole shape of the election — form, deadline, and whether it can ever be made again — follows
    from this one fact, and from the year: Form 10-IEA under §115BAC(6)(i) to tax year 2025-26, the return itself under
    s.202(4)(a) with rule 136 from tax year 2026-27."""
    if not has_business_income:
        return "in_the_return"
    if financial_year_end is not None and under_the_2025_act(financial_year_end):
        return "in_the_return_by_due_date"
    return "form_10iea"


def form_10iea_due_date(
    financial_year_end: int,
    *,
    is_audit: bool = False,
    has_transfer_pricing_report: bool = False,
) -> date:
    """Rule 21AGA ties Form 10-IEA to the §139(1) due date, so this defers to
    domain.compliance_engine.itr_due_date rather than restating it.

    The form is filed only by a person with income from business or profession
    (`election_route`), so an unaudited filer is row 3 of Explanation 2 as
    substituted by the Finance Act 2026: 31 August from FY 2025-26, not 31 July.

    CLAUDE.md names compliance_engine as the single source for every due date
    in the product; a second copy here would be the thing that drifts when a
    year's dates are extended by circular.
    """
    from domain.compliance_engine import itr_due_date
    return itr_due_date(financial_year_end, is_audit=is_audit,
                        has_transfer_pricing_report=has_transfer_pricing_report,
                        business_income_not_audited=not is_audit)


def _option_is_spent(prior: list[PriorElection]) -> bool:
    """Whether clause (i)'s single withdrawal has already been used.

    The proviso bars a further election only after a WITHDRAWAL. Opting out
    repeatedly across years is not a withdrawal — the option stays exercised —
    so only "withdrew" consumes it.
    """
    return any(p.action == "withdrew" for p in prior)


def evaluate_election(**kwargs) -> RegimeElectionResult:
    """`_evaluate_election`'s answer, with one more reason where a recorded extension moved this year's RETURN date (POST-A-718).

    Rule 21AGA ties Form 10-IEA to the s.139(1) date, and CBDT Circular No. 07/2026 extends the AY 2026-27 return of a company or
    an audited assessee to 21-11-2026 without saying whether the form's date moves with it. The product does not choose: the
    rule's date stays the one this answer is judged by (the earlier, stricter one), and the reason says so in words, so a CA
    whose form was filed between the two dates is told why it reads late rather than being told nothing."""
    from dataclasses import replace
    from domain.compliance.due_date_extensions import return_date_extended_note
    result = _evaluate_election(**kwargs)
    if result.due_date is None:
        return result
    what = ("the date for Form 10-IEA" if result.route == "form_10iea"
            else "the date by which the return must carry the option")
    note = return_date_extended_note(kwargs["financial_year_end"], result.due_date, what)
    return replace(result, reasons=(*result.reasons, note)) if note else result


def _evaluate_election(
    *,
    wants_old_regime: bool,
    has_business_income: bool,
    financial_year_end: int,
    form_10iea_filed_on: Optional[date] = None,
    is_audit: bool = False,
    has_transfer_pricing_report: bool = False,
    prior_elections: Optional[list[PriorElection]] = None,
    business_income_ceased: bool = False,
) -> RegimeElectionResult:
    """What regime actually applies, and what the CA must do to get there.

    `form_10iea_filed_on` is the date the form was ACTUALLY filed; None means
    it has not been. A date after the due date does not merely warn — under
    clause (i) the option is exercised by filing on or before that date, so a
    late form is no election and the new regime applies.
    """
    reasons: list[str] = []
    new_act = under_the_2025_act(financial_year_end)
    route = election_route(has_business_income, financial_year_end)
    due = (form_10iea_due_date(financial_year_end, is_audit=is_audit,
                               has_transfer_pricing_report=has_transfer_pricing_report)
           if route in ("form_10iea", "in_the_return_by_due_date") else None)

    # The default. Everything below is about whether it can be displaced.
    if not wants_old_regime:
        reasons.append(
            "The new regime is the default under s.202(1) of the Income-tax Act 2025; no option is needed to remain in it."
            if new_act else
            "The §115BAC regime is the default since AY 2024-25; no election "
            "is needed to remain in it."
        )
        return RegimeElectionResult(
            regime="new", route=route, form_10iea_required=False,
            due_date=due, election_is_available=True, history_unknown=False,
            reasons=tuple(reasons),
        )

    # ── Clause (ii): no business income — choose in the return, every year ───
    if route == "in_the_return":
        reasons.append(
            "With no income from business or profession, s.202(4)(b) of the Income-tax Act 2025 lets the option be exercised "
            "along with the return, and rule 136 of the Income-tax Rules 2026 puts it in the return itself. No form is filed "
            "and no once-only limit applies to it."
            if new_act else
            "With no income from business or profession, §115BAC(6)(ii) allows "
            "the old regime to be chosen in the return itself under §139(1). "
            "Form 10-IEA is not required, and the choice may be made afresh "
            "each year."
        )
        return RegimeElectionResult(
            regime="old", route=route, form_10iea_required=False,
            due_date=None, election_is_available=True, history_unknown=False,
            reasons=tuple(reasons),
        )

    # ── Clause (i): business income — Form 10-IEA (or, from tax year 2026-27, the return), once, on time ──
    prior = prior_elections if prior_elections is not None else []
    history_unknown = prior_elections is None
    if new_act:
        reasons.append(
            "An option exercised under the 1961 Act and in force on 1 April 2026 is deemed exercised under s.202(4) of the "
            "Income-tax Act 2025 (s.536(2)(f)), so the earlier years' elections count here."
        )

    if history_unknown:
        reasons.append(
            "Prior-year elections were not supplied, so whether this client has already withdrawn the option (under "
            "s.202(4) of the Income-tax Act 2025, or under §115BAC(6) before it) — which would close the old regime to them "
            "while they have business income — cannot be determined here. Confirm before relying on this."
            if new_act else
            "Prior-year elections were not supplied, so whether this client "
            "has already withdrawn the §115BAC(6) option — which would close "
            "the old regime to them permanently — cannot be determined here. "
            "Confirm before relying on this."
        )

    spent = _option_is_spent(prior)
    if spent and not business_income_ceased:
        reasons.append(
            "The option has already been withdrawn once. s.202(4)(a)(iv) of the Income-tax Act 2025 bars exercising it again, "
            "so the old regime is not available while the client has income from business or profession."
            if new_act else
            "The §115BAC(6) option has already been withdrawn once. The "
            "proviso bars exercising it again, so the old regime is not "
            "available while the client has income from business or "
            "profession."
        )
        return RegimeElectionResult(
            regime="new", route=route, form_10iea_required=False,
            due_date=due, election_is_available=False,
            history_unknown=history_unknown, reasons=tuple(reasons),
        )
    if spent and business_income_ceased:
        reasons.append(
            "The option was withdrawn once, but the client no longer has income from business or profession, so "
            "s.202(4)(a)(iv)'s exception applies and the option under s.202(4)(b) is available, in the return."
            if new_act else
            "The option was withdrawn once, but the client no longer has "
            "income from business or profession — the proviso's exception "
            "applies and the choice reverts to §115BAC(6)(ii), made in the "
            "return each year."
        )
        return RegimeElectionResult(
            regime="old", route="in_the_return", form_10iea_required=False,
            due_date=None, election_is_available=True,
            history_unknown=history_unknown, reasons=tuple(reasons),
        )

    if route == "in_the_return_by_due_date":
        # s.202(4)(a) with rule 136: the option is in the return, furnished on or before the s.263(1) due date. Whether that
        # return was on time is a fact this rule is not given, so the deadline is stated, not judged.
        assert due is not None, "the route of s.202(4)(a) always has the return's due date"
        reasons.append(
            f"Under s.202(4)(a) of the Income-tax Act 2025 with rule 136 of the Income-tax Rules 2026, the option is exercised "
            f"in the return itself, furnished on or before the due date under s.263(1), {due.isoformat()}. A return furnished "
            f"after that date carries no option, and the new regime applies. Form 10-IEA belongs to the 1961 Act and is not "
            f"used from tax year 2026-27."
        )
        if form_10iea_filed_on is not None:
            reasons.append("A Form 10-IEA date was given; from tax year 2026-27 the option is made in the return, so the "
                           "form's date decides nothing.")
        reasons.append(
            "Note for later years: the option may be withdrawn only ONCE, and after that withdrawal it is closed while the "
            "client has income from business or profession (s.202(4)(a)(iii) and (iv))."
        )
        return RegimeElectionResult(
            regime="old", route=route, form_10iea_required=False,
            due_date=due, election_is_available=True,
            history_unknown=history_unknown, reasons=tuple(reasons),
        )

    if form_10iea_filed_on is None:
        reasons.append(
            f"Form 10-IEA has not been filed. Under §115BAC(6)(i) read with "
            f"Rule 21AGA it must be filed on or before {due.isoformat()} for "
            f"the old regime to apply; without it the new regime applies "
            f"whatever the return says."
        )
        return RegimeElectionResult(
            regime="new", route=route, form_10iea_required=True,
            due_date=due, election_is_available=True,
            history_unknown=history_unknown, reasons=tuple(reasons),
        )

    if form_10iea_filed_on > due:
        reasons.append(
            f"Form 10-IEA was filed on {form_10iea_filed_on.isoformat()}, "
            f"after the §139(1) due date of {due.isoformat()}. The option is "
            f"exercised by filing on or before that date, so this is no "
            f"election and the new regime applies. It cannot be cured now."
        )
        return RegimeElectionResult(
            regime="new", route=route, form_10iea_required=True,
            due_date=due, election_is_available=False,
            history_unknown=history_unknown, reasons=tuple(reasons),
        )

    reasons.append(
        f"Form 10-IEA filed on {form_10iea_filed_on.isoformat()}, on or before "
        f"the due date of {due.isoformat()}, so the old regime applies."
    )
    reasons.append(
        "Note for later years: this option may be withdrawn only ONCE, and "
        "after that withdrawal the old regime is closed permanently while the "
        "client has business or professional income."
    )
    return RegimeElectionResult(
        regime="old", route=route, form_10iea_required=True,
        due_date=due, election_is_available=True,
        history_unknown=history_unknown, reasons=tuple(reasons),
    )
