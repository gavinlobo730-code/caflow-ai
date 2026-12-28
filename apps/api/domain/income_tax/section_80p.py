"""Section 80P: what a co-operative society deducts from its income (POST-C-104).

WHAT IS READ, AND WHERE
    1961 Act s.80P with s.80AC and s.115BAD (ita-1961-pages-0301-0400.txt, -0201-0300.txt and -0401-0500.txt); from tax year 2026-27 s.149 of the 2025 Act with
    s.122(5) and s.203(7) (income-tax-act-2025.txt; Finance Act 2026 ss.48 and 57). The rows are the ones Schedule 80P of ITR-5 for AY 2026-27 asks for, each
    with the income and the amount deducted.

THE SHAPE
    * Six kinds of activity, and supplying milk, oilseeds, fruit or vegetables, are deducted whole: sub-section (2)(a) and (b).
    * Any other business is deducted up to Rs 1,00,000 for a consumers' society and Rs 50,000 for another: (2)(c). The limit is on all of it together.
    * Interest and dividend from ANOTHER CO-OPERATIVE SOCIETY, and the letting of godowns, are deducted whole: (2)(d) and (e). Interest from a bank that is not a
      co-operative society is neither.
    * Interest on securities and rent, for a small society: (2)(f), where the gross total income is within Rs 20,000.
    * A co-operative BANK gets none of it, but for a primary agricultural credit society or a primary agricultural and rural development bank: (4).
    * Nothing is allowed where the return is late: s.80AC(ii); s.122(5)(a).

    A society taxed at 22% or 15% (s.115BAD, s.115BAE) gives all of it up. From tax year 2026-27 it keeps the dividend from another society so far as it passed it
    on to its own members a month before the return is due (s.203(7), s.204(5)).

A fact the answer turns on and no record holds is asked, and the figure is given only when it is answered. All money is integer paise.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional

from domain.money_sentence import rupee_text
from domain.tds.vocabulary import ACT_2025, act_for_fy

CONSUMERS_LIMIT_PAISE = 1_00_000_00
OTHER_LIMIT_PAISE = 50_000_00
SMALL_SOCIETY_LIMIT_PAISE = 20_000_00


@dataclass(frozen=True)
class Row:
    key: str
    clause: str
    label: str


ROWS: tuple[Row, ...] = (
    Row("banking_or_credit", "(2)(a)(i)", "Banking, or credit to its members"),
    Row("cottage_industry", "(2)(a)(ii)", "A cottage industry"),
    Row("marketing", "(2)(a)(iii)", "Marketing its members' agricultural produce"),
    Row("supplies", "(2)(a)(iv)", "Buying seeds, livestock and implements to supply its members"),
    Row("processing", "(2)(a)(v)", "Processing its members' produce without power"),
    Row("labour", "(2)(a)(vi)", "Collective disposal of its members' labour"),
    Row("fishing", "(2)(a)(vii)", "Fishing and allied activities"),
    Row("primary_supply", "(2)(b)", "Milk, oilseeds, fruit or vegetables supplied to a federal society or the Government"),
    Row("other_business", "(2)(c)", "Any other business"),
    Row("from_societies", "(2)(d)", "Interest and dividend from other co-operative societies"),
    Row("letting_of_godowns", "(2)(e)", "Letting a godown or a warehouse"),
    Row("small_society", "(2)(f)", "Interest on securities and rent, for a small society"),
)
_BY_KEY = {r.key: r for r in ROWS}


class WorksheetRefused(ValueError):
    """The worksheet cannot be worked as entered. The message says what to change."""


@dataclass(frozen=True)
class SocietyYear:
    income: Mapping[str, int] = field(default_factory=dict)
    is_cooperative_bank: Optional[bool] = None
    is_consumers_society: Optional[bool] = None
    #: The rules give votes only to those the section lists: a condition of the labour and fishing rows.
    voting_restricted: Optional[bool] = None
    #: A housing society, an urban consumers' society, or one that runs transport or manufactures with power: none of them gets clause (f).
    outside_clause_f: Optional[bool] = None
    gross_total_income_paise: Optional[int] = None
    return_in_time: Optional[bool] = None
    #: Of the income from other societies: the dividend, and what of it went on to the society's own members in time.
    dividend_paise: int = 0
    dividend_passed_on_paise: int = 0


def _question(key: str, text: str) -> dict:
    return {"key": key, "text": text}


def _check(s: SocietyYear) -> None:
    unknown = sorted(set(s.income) - set(_BY_KEY))
    if unknown:
        raise WorksheetRefused(f"There is no row called {unknown[0]!r} in section 80P.")
    if s.dividend_paise > int(s.income.get("from_societies") or 0):
        raise WorksheetRefused("The dividend from other societies is part of the interest and dividend from them, so it cannot be more.")
    if s.dividend_passed_on_paise > s.dividend_paise:
        raise WorksheetRefused("The dividend passed on to members cannot be more than the dividend received from other societies.")


def _allowed(row: Row, income: int, s: SocietyYear) -> tuple[int, str, Optional[dict]]:
    """(allowed, why, what is still to be answered) for one row with income in it."""
    if row.key in ("labour", "fishing"):
        if s.voting_restricted is None:
            return 0, "", _question("voting_restricted", (
                "Do the society's rules give votes only to the members who do the work, the credit societies that lend to it and the State Government? "
                f"{row.label} is deducted only where they do."))
        return (income, "Deducted whole", None) if s.voting_restricted else (0, "The rules give votes to other members too, so nothing is deducted", None)
    if row.key == "other_business":
        if s.is_consumers_society is None:
            return 0, "", _question("is_consumers_society", (
                f"Is this a consumers' society? Its other business is deducted up to {rupee_text(CONSUMERS_LIMIT_PAISE)} if it is, and up to {rupee_text(OTHER_LIMIT_PAISE)} "
                "if it is not."))
        limit = CONSUMERS_LIMIT_PAISE if s.is_consumers_society else OTHER_LIMIT_PAISE
        return min(income, limit), f"Deducted up to {rupee_text(limit)}", None
    if row.key == "small_society":
        if s.gross_total_income_paise is None:
            return 0, "", _question("gross_total_income_paise", (
                f"What is the society's gross total income? This row is deducted only where it is within {rupee_text(SMALL_SOCIETY_LIMIT_PAISE)}."))
        if s.gross_total_income_paise > SMALL_SOCIETY_LIMIT_PAISE:
            return 0, f"The gross total income is over {rupee_text(SMALL_SOCIETY_LIMIT_PAISE)}, so nothing is deducted", None
        if s.outside_clause_f is None:
            return 0, "", _question("outside_clause_f", (
                "Is it a housing society or an urban consumers' society, or does it run transport or manufacture with power? None of those gets this row."))
        return (0, "A society of this kind does not get this row", None) if s.outside_clause_f else (income, "Deducted whole", None)
    return income, "Deducted whole", None


def compute(s: SocietyYear, *, fy: str) -> dict:
    """Every row with what is deducted and why; the total at ordinary rates, and what a society taxed at 22% or 15% keeps."""
    _check(s)
    new_act = act_for_fy(fy) == ACT_2025
    section = "s.149" if new_act else "§80P"
    lines: list[dict] = []
    questions: list[dict] = []
    notes: list[str] = []
    for row in ROWS:
        income = int(s.income.get(row.key) or 0)
        if not income:
            continue
        allowed, why, question = _allowed(row, income, s)
        if question:
            questions.append(question)
        # The 2025 Act numbers the voting condition apart, as sub-section (3); the rows keep the clauses they have in both Acts.
        lines.append({"group": "rows", "key": row.key, "label": row.label, "where": f"{section}{row.clause}", "income_paise": income,
                      "amount_paise": allowed, "note": why})
    total = sum(ln["amount_paise"] for ln in lines)
    if lines and s.is_cooperative_bank is None:
        questions.insert(0, _question("is_cooperative_bank", (
            "Is it a co-operative bank? One gets nothing under this section, unless it is a primary agricultural credit society or a primary co-operative agricultural "
            f"and rural development bank ({section}({'5' if new_act else '4'})). Answer no for either of those two.")))
    if lines and s.return_in_time is None:
        questions.append(_question("return_in_time", (
            "Was, or will, the return be given by its due date? Nothing is deducted under this section where it is late "
            f"({'s.122(5)' if new_act else '§80AC(ii)'}).")))
    kept_at_22 = 0
    if new_act and s.dividend_paise:
        kept_at_22 = min(s.dividend_paise, s.dividend_passed_on_paise)
        notes.append(f"A society taxed at 22% or 15% keeps {rupee_text(kept_at_22)} of this: the dividend from another society that it passed on to its own members at least a "
                     "month before the return is due (s.203(7) and s.204(5)).")
    if s.is_cooperative_bank:
        total = kept_at_22 = 0
        notes.append(f"A co-operative bank gets no deduction under this section ({section}({'5' if new_act else '4'})).")
    elif s.return_in_time is False:
        total = kept_at_22 = 0
        notes.append(f"The return is late, so nothing is deducted under this section ({'s.122(5)' if new_act else '§80AC(ii)'}).")
    if new_act:
        notes.append("A deduction for a notified federal co-operative's dividend from companies (s.150) is not worked out here.")
    figures = None if questions else {"deduction_80p_paise": total, "deduction_80p_at_22_paise": kept_at_22}
    answers = [] if figures is None else [{"key": "deduction_80p_paise", "label": "Deducted", "amount_paise": total}]
    if answers and new_act:
        answers.append({"key": "deduction_80p_at_22_paise", "label": "Deducted by a society taxed at 22% or 15%", "amount_paise": kept_at_22})
    return {"financial_year": fy, "act": "2025" if new_act else "1961", "titles": {"rows": "What is deducted"}, "lines": lines, "answers": answers,
            "questions": questions, "notes": notes, "figures": figures}


def boxes(fy: str) -> list[dict]:
    """The worksheet's boxes for a year, in groups, as `trust_income.boxes` gives its own."""
    def box(key: str, label: str, kind: str = "amount", note: str = "", asked_only: bool = False) -> dict:
        return {"key": key, "label": label, "kind": kind, "note": note, "asked_only": asked_only}
    groups = [
        {"title": "Income of the year from each activity", "folded": False, "boxes": [box(f"income.{r.key}", r.label) for r in ROWS]},
        {"title": "The society", "folded": False, "boxes": [
            box("is_cooperative_bank", "Is it a co-operative bank?", "yes_no", "Answer no for a primary agricultural credit society or development bank."),
            box("return_in_time", "Is the return given by its due date?", "yes_no"),
            box("is_consumers_society", "Is it a consumers' society?", "yes_no", asked_only=True),
            box("voting_restricted", "Do the rules give votes only to those the section lists?", "yes_no", asked_only=True),
            box("gross_total_income_paise", "Its gross total income", asked_only=True),
            box("outside_clause_f", "Housing, urban consumers', transport, or manufacture with power?", "yes_no", asked_only=True)]},
    ]
    if act_for_fy(fy) == ACT_2025:
        groups.append({"title": "Dividend from other co-operative societies", "folded": True, "boxes": [
            box("dividend_paise", "Of the interest and dividend above, the dividend"),
            box("dividend_passed_on_paise", "Of that, passed on to its own members a month before the return is due")]})
    return groups
