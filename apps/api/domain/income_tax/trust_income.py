"""What a charitable or religious trust, or an institution, is taxed on for a year (POST-C-104).

WHAT WAS MISSING
    A trust was refused by name: sections 11 to 13 were not worked, so nothing could say how much of its income stays out of the tax.

WHAT IS READ, AND WHERE
    1961 Act, for a year to 31-3-2026 (docs/compliance/sources/income-tax/ita-1961-pages-0001-0100.txt and -0401-0500.txt), as the stored text prints it:
      s.11(1)(a) and Explanation 1 ... income applied in India stays out, and so does up to fifteen per cent. of the income set apart; a shortfall below
                                       eighty-five per cent. may be deemed applied where the income was not received, or for any other reason
      s.11(1), Explanation 3 ......... s.40(a)(ia) and s.40A(3) and (3A) apply "for the purposes of determining the amount of application"
      s.11(1), Explanation 4(iii) .... a donation to another registered trust counts "only to the extent of eighty-five per cent."
      s.11(1), Explanation 5 ......... no set-off of an earlier year's excess application
      s.11(1)(d), s.12(1) ............ a donation given for the corpus, and every other voluntary contribution
      s.11(1A), (1B), (2), (3), (4) .. a sale put into another asset, an option not honoured, accumulation up to five years, and what brings either back
      s.12A(1)(b), (ba) .............. books and audit where the income passes the exemption limit; the return in time
      s.13(1)(c), (d), (8) to (11) ... benefit to an interested person, funds outside s.11(5), and the computation where the conditions are not met
      s.115BBC, s.115BBI ............. thirty per cent. on anonymous donations over the limit, and on "specified income"
    2025 Act, from tax year 2026-27 (income-tax-act-2025.txt): Chapter XVII, Part B, sections 334 to 353, with sections 77 to 80 of the Finance Act 2026.
    The return: ITR-7 for AY 2026-27, its schema and its validation rules (stored), whose Part B1 and Part B3 are the two computations here.

THE TWO ACTS DIFFER, AND THE MODULE SPEAKS BY YEAR
    * What is left unapplied is charged at ordinary rates by s.336 with s.334(1)(b) of the 2025 Act. In the 1961 Act the part of it "accumulated or set apart
      in excess of fifteen per cent" is specified income at thirty per cent. (s.115BBI, Explanation (a)), and only the CA knows how much of it was kept.
    * The 2025 Act's list of specified income (s.337) is longer: it names income spent on another purpose and an undertaking's excess.
    * "Income" includes a voluntary contribution to any charitable trust in s.2(24)(iia), and only one to a REGISTERED organisation in s.2(49)(c).

WHAT IT DOES NOT DO
    It does not decide whether a trust is charitable, whether a payment benefits an interested person or whether a condition was met: each is the CA's answer,
    and one the figure depends on is asked before the figure is given. It works out no tax: `itr_engine` does, from the three figures this hands it.

All money is integer paise.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.income_tax.statutory_rates import rates_for
from domain.money_sentence import rupee_text
from domain.tds.vocabulary import ACT_2025, act_for_fy

PURPOSES: dict[str, str] = {"charitable": "Charitable", "religious": "Religious", "both": "Charitable and religious"}

#: s.11(1)(a); s.336(b) and s.343(1) of the 2025 Act: what may be kept without being applied.
FREE_PERCENT = 15
#: s.11(1), Explanation 4(iii); s.341(1)(b): what counts of a donation to another registered trust.
DONATION_COUNTS_PERCENT = 85
#: s.40(a)(ia); s.35(b)(i): what is lost of a payment on which tax was not deducted.
NO_TDS_PERCENT = 30
#: s.115BBC(1)(i); s.337 (Table: Sl. No. 1): anonymous donations are left alone up to the higher of these.
ANONYMOUS_FREE_PERCENT = 5
ANONYMOUS_FREE_PAISE = 1_00_000_00


class WorksheetRefused(ValueError):
    """The worksheet cannot be worked as entered. The message says what to change."""


@dataclass(frozen=True)
class TrustYear:
    registered: Optional[bool] = None
    purpose: str = "charitable"
    # The year's income, before anything spent.
    activities_paise: int = 0
    property_paise: int = 0
    investments_paise: int = 0
    other_income_paise: int = 0
    asset_sale_net_paise: int = 0
    asset_cost_paise: int = 0
    asset_reinvested_paise: int = 0
    # Donations.
    contributions_paise: int = 0
    corpus_paise: int = 0
    anonymous_paise: int = 0
    anonymous_for_institution_paise: int = 0
    # Applied in the year.
    applied_paise: int = 0
    applied_without_tds_paise: int = 0
    applied_in_cash_paise: int = 0
    donated_to_trusts_paise: int = 0
    loans_repaid_paise: int = 0
    corpus_put_back_paise: int = 0
    outside_directed_paise: int = 0
    outside_not_directed_paise: int = 0
    # Set apart.
    deemed_not_received_paise: int = 0
    deemed_other_paise: int = 0
    option_in_time: Optional[bool] = None
    accumulated_paise: int = 0
    accumulation_in_time: Optional[bool] = None
    shortfall_kept_paise: Optional[int] = None
    # Taxed whatever was applied.
    lapsed_option_paise: int = 0
    lapsed_accumulation_paise: int = 0
    benefit_paise: int = 0
    other_modes_paise: int = 0
    services_paise: int = 0
    undertaking_excess_paise: int = 0
    repair_corpus_breach_paise: int = 0
    other_purposes_paise: int = 0
    # The conditions, and what is allowed where one is not met.
    books_kept: Optional[bool] = None
    audited_in_time: Optional[bool] = None
    return_in_time: Optional[bool] = None
    commercial_over_limit: Optional[bool] = None
    expenditure_paise: int = 0
    # Two points the text leaves to the CA.
    corpus_is_income: Optional[bool] = None
    contributions_are_income: Optional[bool] = None


@dataclass(frozen=True)
class _Words:
    """The places of one Act."""
    exempt: str
    free: str
    donation: str
    corpus: str
    contribution: str
    no_tds: str
    cash: str
    outside: str
    reinvested: str
    option: str
    accumulate: str
    anonymous: str
    specified: str
    ordinary: str
    failed: str
    loans: str
    income_word: str


_1961 = _Words(
    exempt="§11(1)(a)", free="§11(1)(a)", donation="§11(1), Explanation 4(iii)", corpus="§11(1)(d)", contribution="§12(1)",
    no_tds="§11(1), Explanation 3, with §40(a)(ia)", cash="§11(1), Explanation 3, with §40A(3)", outside="§11(1)(c)", reinvested="§11(1A)",
    option="§11(1), Explanation 1(2)", accumulate="§11(2)", anonymous="§115BBC", specified="§115BBI", ordinary="§164(2)", failed="§13(10)",
    loans="§11(1), Explanation 4", income_word="income derived from property held under trust")
_2025 = _Words(
    exempt="s.336", free="s.336 and s.343(1)", donation="s.341(1)(b)", corpus="s.338(b) and s.339", contribution="s.335(d)",
    no_tds="s.341(1)(a) with s.35(b)(i)", cash="s.341(1)(a) with s.36(4)", outside="s.338(a)", reinvested="s.341(9)",
    option="s.341(5)", accumulate="s.342", anonymous="s.337 (Table: Sl. No. 1)", specified="s.337", ordinary="s.334(1)(b)", failed="s.353",
    loans="s.341(2)", income_word="regular income")


#: The parts of the answer, in the order they are read.
TITLES: dict[str, str] = {"income": "Income of the year", "free": "Left out without condition", "applied": "Applied in the year", "set_apart": "Set apart",
                          "ordinary": "Taxed at ordinary rates", "thirty": "Taxed at 30%"}


def _box(key: str, label: str, kind: str = "amount", note: str = "", asked_only: bool = False) -> dict:
    """One box of the worksheet as the screen draws it. `asked_only`: drawn when the answer asks for it, or once it is filled."""
    return {"key": key, "label": label, "kind": kind, "note": note, "asked_only": asked_only}


def boxes(fy: str) -> list[dict]:
    """The worksheet's boxes for a year, in groups. The two Acts ask for different amounts, so the list is the server's and not the screen's."""
    new_act = act_for_fy(fy) == ACT_2025
    less_common = [
        _box("outside_directed_paise", "Applied outside India under the Board's direction"),
        _box("outside_not_directed_paise", "Applied outside India without a direction"),
        _box("lapsed_option_paise", "Treated as applied in an earlier year, and not applied in time"),
        _box("lapsed_accumulation_paise", "Set apart in an earlier year, and used otherwise, moved out of its investment, or not used in time"),
        _box("benefit_paise", "Used for the benefit of a related person"),
        _box("services_paise", "Medical or educational services given free or cheaply to a related person"),
        _box("other_modes_paise", "Funds invested or kept outside the permitted forms"),
        _box("undertaking_excess_paise", "Income of an undertaking over what its books show"),
        _box("repair_corpus_breach_paise", "Donation to repair a notified place, where a condition was broken"),
    ]
    if new_act:
        less_common.append(_box("other_purposes_paise", "Applied to a purpose it is not registered for"))
    return [
        {"title": "The trust", "folded": False, "boxes": [
            _box("registered", "Registered for the year?", "yes_no"), _box("purpose", "Its purpose", "purpose")]},
        {"title": "Income of the year, before anything spent", "folded": False, "boxes": [
            _box("activities_paise", "From its activities"), _box("property_paise", "Rent and property"),
            _box("investments_paise", "Interest and dividends"), _box("other_income_paise", "Any other income")]},
        {"title": "Donations", "folded": False, "boxes": [
            _box("contributions_paise", "Donations with a donor on record, not for the corpus"), _box("corpus_paise", "Donations given for the corpus"),
            _box("anonymous_paise", "Anonymous donations"),
            _box("anonymous_for_institution_paise", "Of those, given for a university, school or hospital it runs", note="Asked of a charitable and religious trust.")]},
        {"title": "Applied to its objects in India", "folded": False, "boxes": [
            _box("applied_paise", "Paid in the year, on running costs and on assets", note="Only what was paid, and not out of the corpus or a loan."),
            _box("applied_without_tds_paise", "Of that, paid without the tax that had to be deducted"),
            _box("applied_in_cash_paise", "Of that, paid in cash over the limit"),
            _box("donated_to_trusts_paise", "Donations to other registered trusts, not for their corpus"),
            _box("loans_repaid_paise", "Loans repaid that had paid for its objects", note="Within five years of the year the loan was used in."),
            _box("corpus_put_back_paise", "Put back into the corpus", note="Within five years of the year it was used in.")]},
        {"title": "Set apart", "folded": False, "boxes": [
            _box("deemed_not_received_paise", "To be treated as applied: income not received in the year"),
            _box("deemed_other_paise", "To be treated as applied: another reason"),
            _box("option_in_time", "Was that option given in time?", "yes_no",
                 "By the due date of the return." if new_act else "Two months before the due date of the return."),
            _box("accumulated_paise", "Set apart for a stated purpose, up to five years"),
            _box("accumulation_in_time", "Were that statement and the return given in time?", "yes_no"),
            _box("shortfall_kept_paise", "Of the shortfall, what the trust still holds", asked_only=True)]},
        {"title": "Conditions of the exemption", "folded": False, "boxes": [
            _box("books_kept", "Books kept as the rules ask?", "yes_no"), _box("audited_in_time", "Audited, and the report given, in time?", "yes_no"),
            _box("return_in_time", "Return given in time, a belated one included?", "yes_no"),
            _box("commercial_over_limit", "Trading receipts over 20% of all receipts?", "yes_no", "Only for another object of general public utility. Answer no for any other trust."),
            _box("expenditure_paise", "Spent in India on its objects, but on no asset, donation, corpus or loan",
                 note="Used only where a condition is not met. Leave out what bore no tax deduction and what was paid in cash over the limit."),
            _box("corpus_is_income", "Is the corpus donation income?", "yes_no", asked_only=True),
            _box("contributions_are_income", "Are the donations income?", "yes_no", asked_only=True)]},
        {"title": "An asset held for its objects and sold", "folded": True, "boxes": [
            _box("asset_sale_net_paise", "Sold for, less the cost of selling"), _box("asset_cost_paise", "What it had cost"),
            _box("asset_reinvested_paise", "Spent on another asset held for its objects")]},
        {"title": "Less common amounts", "folded": True, "boxes": less_common},
    ]


def _line(group: str, label: str, amount: int, where: str = "", note: str = "") -> dict:
    return {"group": group, "label": label, "amount_paise": amount, "where": where, "note": note}


def _question(key: str, text: str) -> dict:
    return {"key": key, "text": text}


def _check(t: TrustYear) -> None:
    """What cannot be so, whatever the year."""
    if t.purpose not in PURPOSES:
        raise WorksheetRefused("Say whether the trust is charitable, religious or both.")
    spent = t.applied_without_tds_paise + t.applied_in_cash_paise
    if spent > t.applied_paise:
        raise WorksheetRefused(
            f"The payments with no tax deducted and in cash ({rupee_text(spent)}) are part of what was applied, so they cannot be more than it "
            f"({rupee_text(t.applied_paise)}).")
    if t.anonymous_for_institution_paise > t.anonymous_paise:
        raise WorksheetRefused("The anonymous donations given for a university, school or hospital cannot be more than all the anonymous donations.")
    if (t.asset_cost_paise or t.asset_reinvested_paise) and not t.asset_sale_net_paise:
        raise WorksheetRefused("Enter what the asset was sold for, less the cost of selling it, or clear its cost and what was spent on another.")
    if (t.deemed_not_received_paise or t.deemed_other_paise) and t.option_in_time is None:
        raise WorksheetRefused("Say whether the option to treat the shortfall as applied was given in time.")
    if t.accumulated_paise and t.accumulation_in_time is None:
        raise WorksheetRefused("Say whether the statement for the income set apart, and the return, were given in time.")


def anonymous_taxed_paise(t: TrustYear) -> int:
    """The anonymous donations charged at thirty per cent.: none for a wholly religious trust, only those given for a university, school or hospital where the
    trust is religious and charitable, and otherwise all, over the higher of five per cent. of the year's donations and Rs 1 lakh."""
    if t.purpose == "religious":
        return 0
    reached = t.anonymous_for_institution_paise if t.purpose == "both" else t.anonymous_paise
    donations = t.contributions_paise + t.corpus_paise + t.anonymous_paise
    return max(0, reached - max(donations * ANONYMOUS_FREE_PERCENT // 100, ANONYMOUS_FREE_PAISE))


def exemption_limits_paise(fy: str) -> tuple[int, int]:
    """(new regime's, old regime's) maximum amount not chargeable to tax, for an association of persons."""
    rates = rates_for(fy)
    return tuple(int(s[0].upto_paise or 0) if s[0].rate_percent == 0 else 0
                 for s in (rates.new_regime_slabs, rates.old_regime_slabs_general))  # type: ignore[return-value]


def _conditions(t: TrustYear, whole_income: int, fy: str, new_act: bool) -> tuple[list[str], list[dict], list[str]]:
    """(why the exemption is lost, what is still to be answered, notes)."""
    new_limit, old_limit = exemption_limits_paise(fy)
    if whole_income <= min(new_limit, old_limit):
        return [], [], [f"The whole income of the year ({rupee_text(whole_income)}) is within the amount not chargeable to tax, so books, an audit and a return are "
                        f"not conditions of the exemption this year ({'s.347 to s.349' if new_act else '§12A(1)(b) and §139(4A)'})."]
    asked = (
        ("books_kept", t.books_kept, False, "Were the books of account and other documents kept as the rules ask?",
         "The books were not kept as the rules ask", "s.353(1)(a) with s.347" if new_act else "§12A(1)(b)(i)"),
        ("audited_in_time", t.audited_in_time, False, "Were the accounts audited, and the report given, in time?",
         "The accounts were not audited in time", "s.353(1)(b) with s.348" if new_act else "§12A(1)(b)(ii)"),
        ("return_in_time", t.return_in_time, False, "Was the return given within the time allowed, a belated return included?",
         "The return was not given within the time allowed", "s.353(1)(c) with s.349" if new_act else "§12A(1)(ba)"),
        ("commercial_over_limit", t.commercial_over_limit, True,
         "Does the trust exist for another object of general public utility, and did its trading receipts pass twenty per cent. of all its receipts?",
         "Trading receipts passed twenty per cent. of all receipts", "s.353(1)(d) with s.346" if new_act else "§13(8) with the proviso to §2(15)"),
    )
    lost = [f"{said} ({where})." for _k, answer, bad, _q, said, where in asked if answer is bad]
    questions = [_question(k, q) for k, answer, _bad, q, _s, _w in asked if answer is None]
    notes = []
    if whole_income <= max(new_limit, old_limit):
        notes.append(f"The limit is {rupee_text(new_limit)} in the new regime and {rupee_text(old_limit)} in the old one, and the whole income "
                     f"({rupee_text(whole_income)}) is between them: the conditions bind only where the lower one applies.")
    return lost, questions, notes


def _ordinary_and_specified(t: TrustYear, new_act: bool) -> tuple[list[dict], list[dict]]:
    """The amounts charged whatever was applied: (at ordinary rates, at thirty per cent.)."""
    if new_act:
        thirty = [
            ("Applied for the benefit of a related person", t.benefit_paise + t.services_paise, "s.337 (Table: Sl. No. 2)"),
            ("Applied outside India without the Board's direction", t.outside_not_directed_paise, "s.337 (Table: Sl. No. 3)"),
            ("Invested or held outside the permitted modes", t.other_modes_paise, "s.337 (Table: Sl. No. 4 and 12)"),
            ("Donation for repair of a notified place, a condition broken", t.repair_corpus_breach_paise, "s.337 (Table: Sl. No. 5)"),
            ("Set apart in an earlier year and no longer kept for the purpose", t.lapsed_accumulation_paise, "s.337 (Table: Sl. No. 6 to 9)"),
            ("Applied to a purpose the organisation is not registered for", t.other_purposes_paise, "s.337 (Table: Sl. No. 10)"),
            ("Income of an undertaking over what its books show", t.undertaking_excess_paise, "s.337 (Table: Sl. No. 11)"),
            ("Treated as applied in an earlier year and not applied in time", t.lapsed_option_paise, "s.337 (Table: Sl. No. 13)"),
        ]
        ordinary: list[tuple[str, int, str]] = []
    else:
        thirty = [
            ("Treated as applied in an earlier year and not applied in time", t.lapsed_option_paise, "§115BBI, Explanation (b), with §11(1B)"),
            ("Set apart in an earlier year and no longer kept for the purpose", t.lapsed_accumulation_paise, "§115BBI, Explanation (b), with §11(3)"),
            ("For the benefit of an interested person", t.benefit_paise, "§115BBI, Explanation (d), with §13(1)(c)"),
            ("Funds outside the permitted modes", t.other_modes_paise, "§115BBI, Explanation (c), with §13(1)(d)"),
            ("Applied outside India without the Board's direction", t.outside_not_directed_paise, "§115BBI, Explanation (e), with §11(1)(c)"),
        ]
        ordinary = [
            ("Medical or educational services given to an interested person", t.services_paise, "§12(2)"),
            ("Income of an undertaking over what its accounts show", t.undertaking_excess_paise, "§11(4)"),
            ("Donation for repair of a notified place, a condition broken", t.repair_corpus_breach_paise, "§11(1), Explanation 3B"),
        ]
    return ([_line("ordinary", label, n, w) for label, n, w in ordinary if n], [_line("thirty", label, n, w) for label, n, w in thirty if n])


def _gain(t: TrustYear) -> tuple[int, int]:
    """(the gain on an asset held for the trust's purposes, how much of it is deemed applied): s.11(1A)(a); s.341(9)(a)."""
    gain = max(0, t.asset_sale_net_paise - t.asset_cost_paise)
    if t.asset_reinvested_paise >= t.asset_sale_net_paise:
        return gain, gain
    return gain, min(gain, max(0, t.asset_reinvested_paise - t.asset_cost_paise))


def _application(t: TrustYear, gain_applied: int, w: _Words) -> tuple[int, list[dict]]:
    no_tds = t.applied_without_tds_paise * NO_TDS_PERCENT // 100
    donated = t.donated_to_trusts_paise * DONATION_COUNTS_PERCENT // 100
    lines = [
        _line("applied", "Paid in the year for the trust's objects in India", t.applied_paise, w.exempt),
        _line("applied", "Less 30% of the payments on which tax was not deducted", -no_tds, w.no_tds),
        _line("applied", "Less payments in cash over the limit", -t.applied_in_cash_paise, w.cash),
        _line("applied", "85% of the donations to other registered trusts", donated, w.donation),
        _line("applied", "Loans repaid that had paid for the objects", t.loans_repaid_paise, w.loans),
        _line("applied", "Put back into the corpus", t.corpus_put_back_paise, w.loans),
        _line("applied", "Gain put into another asset held for the objects", gain_applied, w.reinvested),
    ]
    return sum(ln["amount_paise"] for ln in lines), [ln for ln in lines if ln["amount_paise"]]


def _set_apart(t: TrustYear, shortfall: int, w: _Words) -> tuple[int, list[dict], list[str]]:
    """What is treated as applied, and what is accumulated for a stated purpose, out of the shortfall."""
    lines: list[dict] = []
    notes: list[str] = []
    left = shortfall
    deemed = t.deemed_not_received_paise + t.deemed_other_paise
    if deemed and t.option_in_time is False:
        notes.append(f"The option to treat {rupee_text(deemed)} as applied was not given in time, so none of it counts ({w.option}).")
    elif deemed:
        used = min(deemed, left)
        lines.append(_line("set_apart", "Treated as applied, to be applied later", used, w.option))
        if used < deemed:
            notes.append(f"Only the shortfall ({rupee_text(used)}) can be treated as applied, not the {rupee_text(deemed)} entered ({w.option}).")
        left -= used
    if t.accumulated_paise and t.accumulation_in_time is False:
        notes.append(f"The statement or the return was late, so the {rupee_text(t.accumulated_paise)} set apart does not stay out of the income "
                     f"({'s.342(1)' if w is _2025 else '§11(2)(c) and §13(9)'}).")
    elif t.accumulated_paise:
        used = min(t.accumulated_paise, left)
        lines.append(_line("set_apart", "Set apart for a stated purpose, up to five years", used, w.accumulate))
        if used < t.accumulated_paise:
            notes.append(f"Only {rupee_text(used)} of the {rupee_text(t.accumulated_paise)} set apart is needed to cover the shortfall.")
        left -= used
    return left, lines, notes


def _not_registered(t: TrustYear, income: int, new_act: bool) -> dict:
    """Sections 11 and 12, or Part B of Chapter XVII, reach a registered trust alone: nothing is exempt."""
    donations = t.contributions_paise + t.anonymous_paise
    questions: list[dict] = []
    counted = donations
    if new_act:
        if donations + t.corpus_paise and t.contributions_are_income is None:
            questions.append(_question("contributions_are_income", (
                "Are the donations income here? Section 2(49)(c) of the Income-tax Act 2025 names voluntary contributions received by a registered non-profit "
                "organisation, and this trust is not one. Whether they are taxed as money received without consideration (s.92) is for you to decide.")))
        counted = donations if t.contributions_are_income else 0
    if t.corpus_paise and (not new_act or t.contributions_are_income) and t.corpus_is_income is None:
        questions.append(_question("corpus_is_income", (
            "Is the corpus donation income here? " + (
                "Section 2(49)(c) of the Income-tax Act 2025 says \"voluntary contributions\"" if new_act else "§2(24)(iia) says \"voluntary contributions received by a trust\"")
            + " and makes no exception for one given for the corpus; the exception belongs to a registered trust.")))
    corpus = t.corpus_paise if t.corpus_is_income else 0
    lines = [_line("income", "Income of the year", income), _line("income", "Donations", counted, "§2(24)(iia)" if not new_act else ""),
             _line("income", "Corpus donations", corpus)]
    notes = ["The trust is not registered, so " + ("Part B of Chapter XVII of the Income-tax Act 2025 does not reach it: nothing is left out for what it applied." if new_act
             else "§11 and §12 do not apply to its income (§12A(1)): nothing is left out for what it applied."),
             "Enter the year's income after the expenses each head allows, or leave it out here and enter each head in the computation."]
    if t.anonymous_paise:
        notes.append("The thirty per cent. on anonymous donations is not applied: the Department's own return takes it only from a trust that claims the exemption.")
    return {"basis": "not_registered", "lines": [ln for ln in lines if ln["amount_paise"]], "questions": questions, "notes": notes,
            "ordinary_paise": income + counted + corpus, "specified_paise": 0, "anonymous_paise": 0}


def _conditions_failed(t: TrustYear, pool: int, lost: list[str], w: _Words, new_act: bool) -> dict:
    """s.13(10) and (11); s.353: income less what was spent in India on the objects, and nothing else."""
    questions = []
    if t.corpus_paise and t.corpus_is_income is None:
        questions.append(_question("corpus_is_income", (
            "Is the corpus donation part of the income here? " + (
                "Section 353(1) starts from the regular income, which leaves a corpus donation out (s.338(b)), and s.353(2) then charges the specified and residual income "
                "\"irrespective of the provisions of section 338\"." if new_act else
                "Where a condition is not met §11 does not operate, and it is §11(1)(d) that leaves a corpus donation out. The Department's return takes the income "
                "with it or without it."))))
    corpus = t.corpus_paise if t.corpus_is_income else 0
    income = pool + corpus
    allowed = min(t.expenditure_paise, income)
    lines = [_line("income", "Income of the year with the donations", pool), _line("income", "Corpus donations", corpus),
             _line("applied", "Spent in India on the objects, not on an asset, from the corpus or a loan, or as a donation", -allowed, w.failed)]
    return {"lines": [ln for ln in lines if ln["amount_paise"]], "questions": questions, "taxed": income - allowed,
            "notes": [*lost, f"So nothing is left out as applied or set apart: the income is charged less the expenditure {w.failed} allows."]}


def _excess(t: TrustYear, left: int, w: _Words, new_act: bool) -> tuple[int, int, list[dict], list[dict]]:
    """(at ordinary rates, at thirty per cent., lines, questions) for what was neither applied nor set apart."""
    if not left:
        return 0, 0, [], []
    if new_act:
        return left, 0, [_line("ordinary", "Neither applied nor set apart", left, "s.336(b)")], []
    if t.shortfall_kept_paise is None:
        return 0, 0, [], [_question("shortfall_kept_paise", (
            f"{rupee_text(left)} was neither applied nor set apart as the Act asks. How much of it does the trust still hold? §115BBI charges thirty per cent. on "
            "\"income accumulated or set apart in excess of fifteen per cent of the income where such accumulation is not allowed under any specific provision\"; "
            "the rest, spent in a way that does not count, is charged at ordinary rates (§164(2))."))]
    if t.shortfall_kept_paise > left:
        raise WorksheetRefused(f"The trust cannot still hold more than the {rupee_text(left)} that was neither applied nor set apart.")
    kept, spent = t.shortfall_kept_paise, left - t.shortfall_kept_paise
    lines = [_line("thirty", "Kept beyond fifteen per cent. with nothing allowing it", kept, "§115BBI, Explanation (a)"),
             _line("ordinary", "Neither applied nor kept", spent, w.ordinary)]
    return spent, kept, [ln for ln in lines if ln["amount_paise"]], []


#: The first year the text read here is the law of: the Finance Act 2022 brought in s.115BBI and s.13(10) from AY 2023-24, and the Finance Act 2023 changed
#: s.11 again from AY 2024-25 (the eighty-five per cent. of a donation to another trust among them). An earlier year is refused, not worked at a later one's rules.
FIRST_FY_READ = "2023-24"


def compute(t: TrustYear, *, fy: str) -> dict:
    """The year worked out: every line with the place it comes from, what is still to be answered, and the three figures the computation takes.

    `figures` is None while a question is open, so a half-answered worksheet never hands a figure over."""
    if fy < FIRST_FY_READ:
        raise WorksheetRefused(f"The rules held here for a trust's income are those of FY {FIRST_FY_READ} and later, and the Finance Acts 2022 and 2023 changed them, "
                               f"so FY {fy} is not worked here.")
    _check(t)
    new_act = act_for_fy(fy) == ACT_2025
    w = _2025 if new_act else _1961
    gain, gain_applied = _gain(t)
    receipts = t.activities_paise + t.property_paise + t.investments_paise + t.other_income_paise + gain
    head = {"act": "2025" if new_act else "1961", "financial_year": fy, "purpose": PURPOSES[t.purpose]}
    if t.registered is None:
        return {**head, "titles": TITLES, "answers": [], "basis": "unanswered", "lines": [], "notes": [], "figures": None, "questions": [_question("registered", (
            "Was the trust registered for the year? " + ("Part B of Chapter XVII of the Income-tax Act 2025 reaches a registered non-profit organisation alone (s.332)."
                                                          if new_act else "§11 and §12 apply only to a trust registered under §12A, §12AA or §12AB (§12A(1)).")))]}
    if not t.registered:
        return _finish(head, _not_registered(t, receipts, new_act))

    anonymous = anonymous_taxed_paise(t)
    pool = receipts + t.contributions_paise + t.anonymous_paise - anonymous
    ordinary_lines, thirty_lines = _ordinary_and_specified(t, new_act)
    also_ordinary = sum(ln["amount_paise"] for ln in ordinary_lines)
    specified = sum(ln["amount_paise"] for ln in thirty_lines)
    income_lines = [ln for ln in (
        _line("income", "Income of the year", receipts, w.exempt if not new_act else "s.335"),
        _line("income", "Donations, other than for the corpus", t.contributions_paise + t.anonymous_paise - anonymous, w.contribution),
    ) if ln["amount_paise"]]
    if anonymous:
        thirty_lines.insert(0, _line("thirty", "Anonymous donations over the limit", anonymous, w.anonymous))

    whole = receipts + t.contributions_paise + t.anonymous_paise + t.corpus_paise
    lost, questions, notes = _conditions(t, whole, fy, new_act)
    if lost:
        failed = _conditions_failed(t, pool, lost, w, new_act)
        return _finish(head, {
            "basis": "conditions_failed", "lines": [*failed["lines"], *ordinary_lines, *thirty_lines], "questions": failed["questions"],
            "notes": failed["notes"], "ordinary_paise": failed["taxed"] + also_ordinary, "specified_paise": specified, "anonymous_paise": anonymous})

    base = pool - t.outside_directed_paise if new_act else pool
    free = max(0, base) * FREE_PERCENT // 100
    applied, applied_lines = _application(t, gain_applied, w)
    if t.outside_directed_paise:
        income_lines.append(_line("income", "Less applied outside India under the Board's direction", -t.outside_directed_paise, w.outside))
    shortfall = max(0, pool - t.outside_directed_paise - free - applied)
    left, apart_lines, apart_notes = _set_apart(t, shortfall, w)
    spent, kept, excess_lines, excess_questions = _excess(t, left, w, new_act)
    notes += apart_notes
    if t.corpus_paise:
        notes.append(f"Corpus donations of {rupee_text(t.corpus_paise)} are left out ({w.corpus}): only those kept in a permitted form of investment for the corpus are.")
    if new_act and specified:
        notes.append("s.336 does not take the amounts charged at thirty per cent. out of the regular income. Where the same money is in both, decide it before filing.")
    if t.applied_without_tds_paise or t.applied_in_cash_paise:
        notes.append("The payments with no tax deducted and in cash reduce what counts as applied, as the Act says. "
                     + ("" if new_act else "The return has boxes of its own for them, which add them to the income: where the trust applied more than enough, the Act "
                        "adds nothing."))
    return _finish(head, {
        "basis": "applied",
        "lines": [*income_lines, _line("free", "Kept without condition, 15%", free, w.free), *applied_lines, *apart_lines,
                  *[ln for ln in excess_lines if ln["group"] == "ordinary"], *ordinary_lines, *[ln for ln in excess_lines if ln["group"] == "thirty"], *thirty_lines],
        "questions": [*questions, *excess_questions], "notes": notes,
        "ordinary_paise": spent + also_ordinary, "specified_paise": kept + specified, "anonymous_paise": anonymous, "shortfall_paise": left})


def _finish(head: dict, worked: dict) -> dict:
    """The answer, with the figures only where nothing is left to answer."""
    figures = None if worked["questions"] else {
        "trust_income_paise": worked["ordinary_paise"], "specified_income_115bbi_paise": worked["specified_paise"],
        "anonymous_donations_115bbc_paise": worked["anonymous_paise"]}
    answers = [] if figures is None else [
        {"key": "trust_income_paise", "label": "Taxed at ordinary rates", "amount_paise": worked["ordinary_paise"]},
        {"key": "specified_income_115bbi_paise", "label": "Specified income, taxed at 30%", "amount_paise": worked["specified_paise"]},
        {"key": "anonymous_donations_115bbc_paise", "label": "Anonymous donations, taxed at 30%", "amount_paise": worked["anonymous_paise"]}]
    return {**head, "titles": TITLES, "answers": answers, "basis": worked["basis"], "lines": worked["lines"], "notes": [n for n in worked["notes"] if n], "questions": worked["questions"],
            "figures": figures, "shortfall_paise": worked.get("shortfall_paise")}
