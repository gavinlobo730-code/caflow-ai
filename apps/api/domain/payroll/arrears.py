"""
Salary arrears, §89(1) relief, and Form 10E.

THE PROBLEM THE SECTION SOLVES

Salary is taxed in the year of RECEIPT (§15). So a pay revision agreed in 2026
but backdated to 2023 lands three years' arrears in one year's income, pushing
the employee through slabs they would never have reached had they been paid on
time. §89(1) relieves that: the tax is compared with what would have been paid
had each instalment fallen in the year it related to, and the excess is
relieved.

  §89(1)   Where salary is received "in arrears or in advance" and the
           assessee's tax is thereby higher, the Assessing Officer "shall grant
           such relief as may be prescribed".

  Rule 21A(2) prescribes the method for salary arrears, and it is a comparison
           of two totals, not a re-assessment of the earlier years:

             A = tax on the year of receipt INCLUDING the arrears
                 minus tax on that year EXCLUDING them
             B = for each earlier year, tax on that year's income INCLUDING the
                 part of the arrears relating to it, minus tax on that year's
                 income as it was
             relief = A - B, and only where A exceeds B

           The earlier years are NOT reopened, no return is revised, and the
           earlier years' own tax is not refunded. Only the current year's
           liability falls.

  THE FORM (read 25-12-2026, and this paragraph used to say something no text held says: that a proviso to §89 "inserted by
           the Finance Act 2021" bars the relief unless Form 10E is filed on the portal before the return, and that a return
           without one draws a §143(1) disallowance. The stored §89 has one proviso, about voluntary retirement.)
           §192(2A): the employee "may furnish" the particulars "in such form ... as may be prescribed, and thereupon" the
           employer "shall compute the relief on the basis of such particulars and take it into account in making the
           deduction". Rule 21AA names the form, Form No. 10E. So an EMPLOYER gives the relief on the form and not without it.
           From tax year 2026-27: section 157(1) of the Income-tax Act 2025; rule 73(3) of the Income-tax Rules 2026, "To claim
           relief under section 157(1), the assessee shall furnish the particulars specified in Form No. 39 on or before the due
           date specified under section 263(1)(c)"; rule 73(4) and section 392(4)(a)(ii) for the employer. What follows where a
           return of a 1961-Act year claims the relief with no Form 10E filed is in no text held, and the answer says so.

WHAT THIS MODULE DOES AND DOES NOT DO

It computes A, B and the relief, using the FY-versioned rate registry so an
earlier year is taxed at ITS OWN rates — the whole point of the exercise
collapses if 2023-24's slice is taxed at 2026-27's slabs.

It does not file Form 10E, and it does not let the relief be applied without
one. `form_10e_acknowledgement` is required for the relief to be reported as
available; absent it, the relief is computed and reported as BLOCKED, with the
reason. Computing it silently and letting a CA apply it is how the §143(1)
notice happens.

It also does not decide which earlier year an instalment relates to. That comes
from the revision order or the award, and is an input.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from dataclasses import dataclass, field

from domain.income_tax import earlier_year_rates
from domain.income_tax.itr_engine import ITRComputeRequest, ITREngine
from domain.income_tax.statutory_rates import RATES_BY_FY, surcharge_printed_otherwise
from domain.money_sentence import rupee_text
from domain.tds import vocabulary


@dataclass
class ArrearSlice:
    """The part of an arrear that relates to one earlier financial year."""
    fy: str
    amount_paise: int
    # The employee's TOTAL INCOME as originally assessed for that year. Rule
    # 21A(2) adds the slice to what the year actually was, so this is needed —
    # and it is the employee's, from their own return, not something payroll
    # holds.
    total_income_that_year_paise: int | None = None
    # The regime the employee was taxed under IN THAT YEAR. Rule 21A(2) compares the year's tax as it was, and since the new
    # regime became the default (FY 2023-24) a person may be on one regime in the earlier year and the other in the year of
    # receipt. None is "not stated", which is asked for (`regime_of`): the receipt year's used to be taken, and the relief changes with it.
    use_new_regime: bool | None = None


@dataclass
class ReliefResult:
    relief_paise: int = 0
    tax_on_receipt_year_with_arrears_paise: int = 0
    tax_on_receipt_year_without_arrears_paise: int = 0
    difference_a_paise: int = 0
    difference_b_paise: int = 0

    available: bool = False
    blocked_reason: str = ""
    gaps: list[str] = field(default_factory=list)
    per_year: list[dict] = field(default_factory=list)
    # What is said beside the figure and does not block it.
    notes: list[str] = field(default_factory=list)


def rates_exist_for(fy: str) -> bool:
    """Whether this year's own rates are held, rather than another year's substituted: the return's registry (FY 2021-22 on) or, for
    this relief alone, `earlier_year_rates` (FY 2015-16 to FY 2020-21, POST-C-136).

    THIS CHECK IS THE DIFFERENCE BETWEEN A RELIEF AND A FICTION. `rates_for()`
    returns LATEST_VERIFIED_FY's figures for a year it does not hold — the
    documented convention across every registry here (CLAUDE.md) — so asking it
    for a year it lacks (FY 2014-15, say) returns the latest year's slabs and
    rebate without saying so.

    §89 relief is a comparison of years at THEIR OWN rates. Computed against a
    silent fallback, every earlier year is taxed at the current year's slabs,
    B collapses towards A, and the relief comes out wrong in whichever direction
    the two years' rates happen to differ. It looks perfectly reasonable.

    Caught in development on exactly that: a ₹12,00,000 earlier year came back
    with nil tax, because FY 2025-26's §87A rebate reaches ₹12,00,000 and FY
    2023-24's did not.
    """
    return fy in RATES_BY_FY or fy in earlier_year_rates.YEARS


def tax_of_a_year(income_paise: int, fy: str, use_new_regime: bool) -> int:
    """Tax on a total income for one financial year, at THAT year's rates.

    Taxing an earlier year's slice at the current year's slabs would defeat the
    exercise: the relief exists precisely because the years differ.
    """
    if fy not in RATES_BY_FY and fy in earlier_year_rates.YEARS:
        return earlier_year_rates.tax_on_total_income(fy, income_paise, use_new_regime)
    return ITREngine().compute(ITRComputeRequest(
        # Passed as other_income rather than salary so the §16(ia) standard
        # deduction is not applied a second time — these are TOTAL INCOME
        # figures, already net of it.
        other_income_paise=max(0, income_paise),
        fy=fy,
        use_new_regime=use_new_regime,
    )).total_tax_paise


def year_refusal(fy: str, use_new_regime: bool) -> str | None:
    """Why an earlier year's tax cannot be worked, or None (always None for a year the return's registry holds)."""
    if fy in RATES_BY_FY or fy not in earlier_year_rates.YEARS:
        return None
    return earlier_year_rates.refusal(fy, use_new_regime)


def without_the_form(relief_paise: int, receipt_fy: str) -> str:
    """Why a relief with no form recorded is not applied, in the words of the receipt year's own Act and Rules (module docstring)."""
    if vocabulary.act_for_fy(receipt_fy) == vocabulary.ACT_2025:
        return (f"Relief of {rupee_text(relief_paise)} is computed but NOT AVAILABLE: no Form No. 39 is recorded. To claim relief under "
                "section 157(1) of the Income-tax Act 2025 the employee furnishes its particulars on or before the due date of the return "
                "(rule 73(3) of the Income-tax Rules 2026), and an employer takes the relief into account on the particulars furnished to "
                "it (section 392(4)(a); rule 73(4)).")
    return (f"Relief of {rupee_text(relief_paise)} is computed but NOT AVAILABLE: no Form No. 10E is recorded. An employer takes this "
            "relief into account on the particulars the employee furnishes in Form No. 10E (section 192(2A) with Rule 21AA). No text "
            "held here says what follows where a return claims the relief and the form was not filed, so have it filed before the "
            "return.")


def regime_of(fy: str, stated: bool | None) -> tuple[bool | None, str | None]:
    """(the regime a year's tax is worked under, the question where nobody said it: POST-A-998). A year that had one regime answers for itself."""
    if stated is not None:
        return stated, None
    if not earlier_year_rates.had_a_choice_of_regime(fy):
        return False, None
    return None, f"{fy}: say whether the employee's tax of that year is on the new regime or the old one. The relief changes with it."


def compute_relief(
    *,
    receipt_fy: str,
    total_income_receipt_year_paise: int | None,
    arrears: list[ArrearSlice],
    use_new_regime: bool | None = None,
    form_10e_acknowledgement: str | None = None,
) -> ReliefResult:
    """§89(1) relief on salary arrears, per Rule 21A(2).

    `total_income_receipt_year_paise` INCLUDES the arrears — it is the year's
    income as it actually is.
    """
    out = ReliefResult()
    total_arrears = sum(max(0, a.amount_paise) for a in arrears)

    if total_arrears <= 0:
        out.blocked_reason = "No arrears, so there is nothing to relieve."
        return out

    if not rates_exist_for(receipt_fy):
        out.blocked_reason = (
            f"The product holds no tax rates for {receipt_fy}, the year of receipt, so the tax on it would be worked at another "
            f"year's. They have to be added from that year's Finance Act first."
        )
        out.gaps.append(out.blocked_reason)
        return out

    receipt_regime, unsaid = regime_of(receipt_fy, use_new_regime)
    if total_income_receipt_year_paise is None:
        unsaid = f"Enter the total income of {receipt_fy}, the year of receipt, with the arrears in it."
    if receipt_regime is None or total_income_receipt_year_paise is None:
        out.blocked_reason = unsaid or ""
        out.gaps.append(out.blocked_reason)
        return out
    refused = year_refusal(receipt_fy, receipt_regime)
    if refused:
        out.blocked_reason = refused
        out.gaps.append(refused)
        return out

    # ── A: the receipt year, with and without the arrears ────────────────────
    with_arrears = tax_of_a_year(total_income_receipt_year_paise, receipt_fy, receipt_regime)
    without = tax_of_a_year(max(0, total_income_receipt_year_paise - total_arrears),
                   receipt_fy, receipt_regime)
    out.tax_on_receipt_year_with_arrears_paise = with_arrears
    out.tax_on_receipt_year_without_arrears_paise = without
    out.difference_a_paise = max(0, with_arrears - without)

    # ── B: each earlier year, with and without its slice ─────────────────────
    b_total = 0
    for slice_ in arrears:
        if not rates_exist_for(slice_.fy):
            out.gaps.append(
                f"{slice_.fy}: the product holds no entry for that year's tax rates, and section 89 compares each year at its own "
                f"rates. Working it at another year's would give a figure that looks right and is not, so no relief is worked out. "
                f"The rates of {slice_.fy} have to be added from that year's Finance Act first."
            )
            continue
        if slice_.total_income_that_year_paise is None:
            out.gaps.append(
                f"{slice_.fy}: the employee's total income for that year is not "
                f"recorded, so Rule 21A(2)'s second half cannot be computed. It "
                f"comes from their own return for {slice_.fy}, not from payroll. "
                f"Without it the relief cannot be quantified."
            )
            continue
        base = max(0, slice_.total_income_that_year_paise)
        # Each earlier year at ITS OWN rates, and under the regime the employee was on in it where that is stated.
        year_regime, unsaid = (receipt_regime, None) if slice_.fy == receipt_fy and slice_.use_new_regime is None else regime_of(slice_.fy, slice_.use_new_regime)
        if year_regime is None:
            out.gaps.append(unsaid or "")
            continue
        refused = year_refusal(slice_.fy, year_regime)
        if refused:
            out.gaps.append(refused)
            continue
        printed = surcharge_printed_otherwise(slice_.fy, base + max(0, slice_.amount_paise))
        if printed:
            out.notes.append(printed)
        before = tax_of_a_year(base, slice_.fy, year_regime)
        after = tax_of_a_year(base + max(0, slice_.amount_paise), slice_.fy, year_regime)
        delta = max(0, after - before)
        b_total += delta
        out.per_year.append({
            "fy": slice_.fy,
            "regime": "new" if year_regime else "old",
            "arrear_paise": max(0, slice_.amount_paise),
            "tax_before_paise": before,
            "tax_after_paise": after,
            "additional_tax_paise": delta,
        })

    out.difference_b_paise = b_total

    if out.gaps:
        out.blocked_reason = (
            "Relief cannot be quantified — see the gaps. Each earlier year needs "
            "its own statutory rates, the regime it was taxed under and the "
            "employee's total income as originally assessed."
        )
        return out

    # Rule 21A(2): relief is A - B, and only where A exceeds B.
    out.relief_paise = max(0, out.difference_a_paise - out.difference_b_paise)

    # ── The form: §192(2A) with Rule 21AA; rule 73 of the 2026 Rules from tax year 2026-27 ──
    if not (form_10e_acknowledgement or "").strip():
        out.available = False
        out.blocked_reason = without_the_form(out.relief_paise, receipt_fy)
        return out

    out.available = True
    return out
