"""The credit for tax a resident paid abroad (POST-C-103).

THE RULE, AS READ
    Rule 128 of the Income-tax Rules 1962 to the year 2025-26, rule 76 of the Income-tax Rules 2026 after it. They are the same rule with its sub-rules counted
    differently:
      * a RESIDENT is allowed credit for foreign tax in the year the income it was paid on is offered to tax here, and where that income is offered over more
        than one year, in the same proportion;
      * worked "separately for each source of income arising from a particular country", each the LOWER of the tax payable under the Act on that income and the
        foreign tax paid on it, and what was paid above the treaty's own limit is ignored;
      * the foreign tax is turned into rupees "at the telegraphic transfer buying rate on the last day of the month immediately preceding the month in which such
        tax has been paid or deducted";
      * tax in dispute gives no credit until it is settled, and then only on evidence furnished within six months from the end of the month of settlement;
      * the credit stands against tax, surcharge and cess, never against interest, fee or penalty.
    The STATEMENT is Form 67, by the end of the assessment year (rule 128(9)); Form 44 after it, within twelve months from the end of the tax year (rule 76(12)),
    verified by an accountant where the assessee is a company or the foreign tax of the year is Rs 1,00,000 or more (rule 76(16)).

WHAT THE RULE LEAVES OPEN, AND WHAT THIS DOES ABOUT IT
    It does not say how much of the year's tax is "payable on such income". The Act defines it for ONE case, a country with no treaty: the average rate, the
    year's income-tax "after deduction of any relief due under the provisions of this Act but before" this one, "by the total income" (section 91, Explanation
    clause (ii); section 160(3)(c)). That is used for every income unless the CA states the tax on one, which a gain taxed at a rate of its own needs; and it is
    said each time. For a country with no treaty nothing else can be stated, because the Act has said it.
    Where minimum tax is payable the credit is allowed against that tax "in the same manner" and an excess does not add to its carried-forward credit. How that
    tax divides between incomes is not said either, so it is named and not worked out.

WHAT IT NEVER ASSUMES
    Whether a country has a treaty, what its limit is and what the bank's rate was are the CA's: only two treaties are held here and no rate is.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

from domain.day_text import day_text
from domain.income_tax import act_2025
from domain.money_sentence import rupee_text, rupee_whole_text
from domain.tds.vocabulary import ACT_2025, act_for_fy

HEADS: dict[str, str] = {
    "salary": "Salary", "house_property": "House property", "business": "Business or profession", "capital_gains": "Capital gains", "other_sources": "Other sources",
}
#: Which day's bank rate the income itself is turned into rupees at (rule 115(1), Explanation clause (2)). Said beside the box; the income is typed in rupees.
INCOME_RATE_DAY: dict[str, str] = {
    "salary": "the last day of the month before the month it fell due or was paid",
    "house_property": "the last day of the year",
    "business": "the last day of the year",
    "capital_gains": "the last day of the month before the month of transfer",
    "other_sources": "the last day of the year; for a dividend, the last day of the month before it was declared or paid",
}
TREATY, TREATY_SPECIFIED, NO_TREATY = "treaty", "treaty_specified", "no_treaty"
AVERAGE, STATED = "average", "stated"
#: Rule 76(16)(b).
ACCOUNTANT_FROM_PAISE = 1_00_000_00


class WorksheetRefused(ValueError):
    """The credit cannot be worked on what was entered. The message names the income and says what to change."""


@dataclass(frozen=True)
class Words:
    """The one rule in its two numberings."""
    rule: str
    form: str
    dispute_form: str
    treaty: dict[str, str]
    average: str
    rule_income: str


_OLD = Words("rule 128", "Form 67", "the evidence rule 128(4) asks for", {TREATY: "section 90", TREATY_SPECIFIED: "section 90A", NO_TREATY: "section 91"},
             "section 91, Explanation clause (ii)", "rule 115")
_NEW = Words("rule 76 of the Income-tax Rules 2026", "Form 44", "Form 45", {TREATY: "section 159 of the Income-tax Act 2025", TREATY_SPECIFIED:
             "section 159 of the Income-tax Act 2025", NO_TREATY: "section 160 of the Income-tax Act 2025"}, "section 160(3)(c) of the Income-tax Act 2025", "rule 206 of the Income-tax Rules 2026")


def words(fy: str) -> Words:
    return _NEW if act_for_fy(fy) == ACT_2025 else _OLD


@dataclass(frozen=True)
class Country:
    code: str
    name: str
    relief: str
    tax_id: str = ""


@dataclass(frozen=True)
class Income:
    key: str
    country: str
    head: str
    description: str
    #: What this year's total income includes of it, in rupees.
    income_paise: int
    currency: str
    #: Exact, in the currency's own money: "1234.56".
    foreign_tax: str
    paid_on: date
    #: Rupees for one unit of the currency, on `rate_day(paid_on)`; None while nobody has entered it.
    rate: Optional[str] = None
    #: The whole income the foreign tax was charged on, where it is offered to tax over more than one year.
    income_all_years_paise: Optional[int] = None
    #: The most the treaty lets that country charge: a rate on the gross income, in the currency.
    treaty_rate_bps: Optional[int] = None
    gross_income: Optional[str] = None
    article: str = ""
    disputed: bool = False
    settled_on: Optional[date] = None
    basis: str = AVERAGE
    stated_tax_paise: Optional[int] = None


@dataclass(frozen=True)
class Year:
    """This year's computation, as the CA has it. None is "not worked out yet"."""
    total_income_paise: Optional[int] = None
    #: Tax, surcharge and cess after every rebate, before this credit and with no interest or fee in it.
    tax_paise: Optional[int] = None
    minimum_tax_payable: Optional[bool] = None


@dataclass(frozen=True)
class Refund:
    """Schedule TR item 4: foreign tax a credit was given for here, returned by the foreign authority."""
    amount_paise: int
    assessment_year: str


@dataclass
class Worked:
    income: Income
    rate_day: date
    tax_paid_paise: int
    tax_counted_paise: int
    indian_tax_paise: int
    credit_paise: int
    workings: list[str] = field(default_factory=list)


def _half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def rate_day(paid_on: date) -> date:
    """The last day of the month before the month the foreign tax was paid or deducted in."""
    return paid_on.replace(day=1) - timedelta(days=1)


def _months_on(day: date, months: int) -> date:
    """The last day of the month `months` after the month of `day`."""
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    return date(year, month + 1, calendar.monthrange(year, month + 1)[1])


def statement_last_day(fy: str) -> date:
    """31 March after the year: the end of the assessment year, and twelve months from the end of the tax year. One day under both rules."""
    return date(int(fy[:4]) + 2, 3, 31)


def _money(text: str, what: str, who: str) -> Decimal:
    if not re.fullmatch(r"\d{1,13}(\.\d{1,3})?", (text or "").strip()):
        raise WorksheetRefused(f"{who}: {what} must be an amount in the foreign currency, such as 1250.50.")
    return Decimal(text.strip())


def _rate(text: str, who: str) -> Decimal:
    if not re.fullmatch(r"\d{1,7}(\.\d{1,6})?", (text or "").strip()) or Decimal(text.strip()) <= 0:
        raise WorksheetRefused(f"{who}: the bank's rate must be the rupees for one unit of the currency, such as 88.1250.")
    return Decimal(text.strip())


def _check(countries: dict[str, Country], incomes: list[Income], year: Year) -> None:
    for i in incomes:
        who = i.description or HEADS.get(i.head, i.head)
        country = countries.get(i.country)
        if country is None:
            raise WorksheetRefused(f"{who}: its country is not on the list above. Add the country first.")
        if i.income_all_years_paise is not None and i.income_all_years_paise < i.income_paise:
            raise WorksheetRefused(f"{who}: the whole income ({rupee_text(i.income_all_years_paise)}) is less than this year's part of it ({rupee_text(i.income_paise)}).")
        if (i.treaty_rate_bps is None) != (not i.gross_income):
            raise WorksheetRefused(f"{who}: the treaty's limit needs both the rate and the gross income it applies to.")
        if country.relief == NO_TREATY and i.treaty_rate_bps is not None:
            raise WorksheetRefused(f"{who}: {country.name} is marked as having no treaty with India, so there is no treaty limit to state.")
        if i.basis == STATED:
            if country.relief == NO_TREATY:
                raise WorksheetRefused(f"{who}: for a country with no treaty the Act itself says the average rate is used, so the tax on it cannot be stated.")
            if i.stated_tax_paise is None:
                raise WorksheetRefused(f"{who}: enter the tax payable here on this income, or use the average rate.")
            if year.tax_paise is not None and i.stated_tax_paise > year.tax_paise:
                raise WorksheetRefused(f"{who}: the tax stated on it ({rupee_text(i.stated_tax_paise)}) is more than the whole year's tax ({rupee_text(year.tax_paise)}).")
        if i.settled_on is not None and not i.disputed:
            raise WorksheetRefused(f"{who}: a day the dispute was settled is given, but the tax is not marked as disputed.")
    total = sum(i.income_paise for i in incomes)
    if year.total_income_paise is not None and total > year.total_income_paise:
        raise WorksheetRefused(f"The income from outside India entered here ({rupee_text(total)}) is more than the year's total income "
                               f"({rupee_text(year.total_income_paise)}). Enter only what the total income includes.")


def _counted(i: Income, w: Words, workings: list[str], gaps: list[str], who: str, relief: str) -> Decimal:
    """The foreign tax that can count, in its own currency."""
    paid = _money(i.foreign_tax, "the foreign tax", who)
    counted = paid
    if i.disputed and i.settled_on is None:
        workings.append(f"The tax is in dispute, so none of it counts until the dispute is settled ({w.rule}).")
        return Decimal(0)
    if i.disputed and i.settled_on is not None:
        workings.append(f"The dispute was settled on {day_text(i.settled_on)}. The evidence has to be furnished by {day_text(_months_on(i.settled_on, 6))} "
                        f"({w.dispute_form}), with an undertaking that no refund of it is claimed.")
    if i.treaty_rate_bps is not None:
        gross = _money(i.gross_income or "", "the gross income", who)
        limit = (gross * i.treaty_rate_bps / Decimal(10_000)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        if counted > limit:
            workings.append(f"{i.currency} {paid} was paid and the treaty allows {i.currency} {limit.normalize():f}, so the rest is ignored. It is for the client to "
                            "claim back from that country.")
            counted = limit
    elif relief != NO_TREATY:
        gaps.append(f"{who}: the treaty's own limit is not entered, so tax paid above it, which does not count, is not looked for.")
    if i.income_all_years_paise is not None and i.income_all_years_paise > i.income_paise:
        workings.append(f"{rupee_text(i.income_paise)} of {rupee_text(i.income_all_years_paise)} is offered this year, so the same part of the foreign tax counts.")
        counted = counted * i.income_paise / i.income_all_years_paise
    return counted


def _work(i: Income, country: Country, year: Year, w: Words, gaps: list[str]) -> Worked:
    who = i.description or HEADS[i.head]
    day = rate_day(i.paid_on)
    workings: list[str] = []
    counted = _counted(i, w, workings, gaps, who, country.relief)
    rate = _rate(i.rate, who) if i.rate else None
    if rate is None:
        gaps.append(f"{who}: enter the State Bank of India's telegraphic transfer buying rate for {i.currency} on {day_text(day)}. Without it the foreign tax is not in rupees "
                    "and no credit is worked out.")
    paid_paise = _half_up(_money(i.foreign_tax, "the foreign tax", who) * rate * 100) if rate else 0
    counted_paise = _half_up(counted * rate * 100) if rate else 0
    if i.basis == STATED:
        indian = i.stated_tax_paise or 0
        workings.append("The tax payable here on it is as you stated.")
    elif year.tax_paise is None or not year.total_income_paise:
        indian = 0
    else:
        indian = _half_up(Decimal(i.income_paise) * year.tax_paise / year.total_income_paise)
        workings.append(f"The tax payable here on it is the average rate: {rupee_text(year.tax_paise)} on {rupee_text(year.total_income_paise)} ({w.average}).")
    return Worked(i, day, paid_paise, counted_paise, indian, min(indian, counted_paise), workings)


def _rupees(paise: int) -> int:
    return _half_up(Decimal(paise) / 100)


def _schedules(countries: list[Country], worked: list[Worked], gaps: list[str]) -> tuple[list[dict], list[dict]]:
    """Schedule FSI by country and head, and Schedule TR by country, in the return's whole rupees.

    The return's own check is that column (e) is the lower of (c) and (d) on each LINE, and a line is a head of one country. The rule works each income by itself. The
    two differ only where one line holds two incomes that fall on different sides, and then the rule's figure is kept and the line is named."""
    fsi: list[dict[str, Any]] = []
    tr: list[dict[str, Any]] = []
    for c in countries:
        mine = [w for w in worked if w.income.country == c.code]
        if not mine:
            continue
        lines = []
        for head, label in HEADS.items():
            rows = [w for w in mine if w.income.head == head]
            if not rows:
                continue
            line: dict[str, Any] = {"head": head, "label": label, "income": _rupees(sum(w.income.income_paise for w in rows)), "tax_outside": _rupees(sum(w.tax_counted_paise for w in rows)),
                    "tax_in_india": _rupees(sum(w.indian_tax_paise for w in rows)), "relief": _rupees(sum(w.credit_paise for w in rows)),
                    "article": ", ".join(sorted({w.income.article.strip() for w in rows if w.income.article.strip()}))}
            if abs(min(line["tax_outside"], line["tax_in_india"]) - line["relief"]) > 1:
                gaps.append(f"{c.name}, {label}: the credit is worked income by income, which gives {rupee_whole_text(line['relief'] * 100)} on this line, while the return checks for "
                            f"the lower of the line's two totals, {rupee_whole_text(min(line['tax_outside'], line['tax_in_india']) * 100)}. Decide how to show it before the return is filed.")
            lines.append(line)
        total = {k: sum(x[k] for x in lines) for k in ("income", "tax_outside", "tax_in_india", "relief")}
        fsi.append({"country_code": c.code, "country": c.name, "tax_id": c.tax_id, "lines": lines, "total": total})
        tr.append({"country_code": c.code, "country": c.name, "tax_id": c.tax_id, "tax_outside": total["tax_outside"], "relief": total["relief"], "relief_under": c.relief})
    return fsi, tr


def compute(countries: list[Country], incomes: list[Income], year: Year, *, fy: str, refund: Optional[Refund] = None, is_company: Optional[bool] = None) -> dict:
    """The working, or a refusal that says what to change. Nothing is claimed by it: the CA puts the figure in the computation and furnishes the statement."""
    w = words(fy)
    by_code = {c.code: c for c in countries}
    _check(by_code, incomes, year)
    gaps: list[str] = []
    caveats: list[str] = []
    if incomes and (year.tax_paise is None or not year.total_income_paise) and any(i.basis == AVERAGE for i in incomes):
        gaps.append("Enter the year's total income and the tax on it, from the computation, so the tax payable here on each income can be worked out.")
    worked = [_work(i, by_code[i.country], year, w, gaps) for i in incomes]
    for c in countries:
        if any(x.income.country == c.code for x in worked) and not c.tax_id.strip():
            gaps.append(f"{c.name}: the taxpayer number there is not entered, and the return asks for it (the passport number where there is none).")
    credit = sum(x.credit_paise for x in worked)
    if year.tax_paise is not None and credit > year.tax_paise:
        raise WorksheetRefused(f"The credit comes to {rupee_text(credit)}, more than the year's tax of {rupee_text(year.tax_paise)}. Check the tax stated on each income.")
    if year.minimum_tax_payable:
        caveats.append(f"Minimum tax is payable for the year. {w.rule[0].upper()}{w.rule[1:]} allows the credit against that tax too, and an excess of it over the credit against ordinary "
                       "tax does not add to the minimum-tax credit carried forward. The rule does not say how minimum tax divides between incomes, so this works the credit on "
                       "the tax entered above and the rest is for you to decide.")
    fsi, tr = _schedules(countries, worked, gaps)
    if any(x.tax_counted_paise != x.tax_paid_paise for x in worked):
        caveats.append("\"Tax paid outside India\" on Schedule FSI is shown as the part that counts, because the return checks the credit against it. The tax actually paid is in the working.")
    if any(x.income.basis == AVERAGE for x in worked) and any(by_code[x.income.country].relief != NO_TREATY for x in worked):
        caveats.append(f"The rule does not say how much of the year's tax is payable on one income. The average rate is what the Act uses for a country with no treaty ({w.average}). For "
                       "income taxed here at a rate of its own, such as a long-term gain, state the tax on it instead.")
    paid_total = sum(x.tax_paid_paise for x in worked)
    return {
        "credit_paise": credit, "tax_paid_paise": paid_total, "relief_with_treaty_paise": sum(x.credit_paise for x in worked if by_code[x.income.country].relief != NO_TREATY),
        "relief_without_treaty_paise": sum(x.credit_paise for x in worked if by_code[x.income.country].relief == NO_TREATY),
        "incomes": [{"key": x.income.key, "name": x.income.description or HEADS[x.income.head], "country": by_code[x.income.country].name, "rate_day": x.rate_day.isoformat(),
                     "tax_paid_paise": x.tax_paid_paise, "tax_counted_paise": x.tax_counted_paise, "indian_tax_paise": x.indian_tax_paise, "credit_paise": x.credit_paise,
                     "workings": x.workings} for x in worked],
        "schedule_fsi": fsi, "schedule_tr": [{**row, "relief_under": w.treaty[row["relief_under"]]} for row in tr],
        "refund": {"amount_paise": refund.amount_paise, "assessment_year": refund.assessment_year, "said": act_2025.return_year(refund.assessment_year)} if refund else None,
        "statement": _statement(w, fy, paid_total, refund, is_company) if worked or refund else None,
        "gaps": gaps, "caveats": caveats,
    }


def _statement(w: Words, fy: str, paid_total: int, refund: Optional[Refund], is_company: Optional[bool]) -> dict:
    last = statement_last_day(fy)
    says = [f"{w.form} is to be furnished by {day_text(last)}, with proof of the foreign tax: a certificate from that country's tax office or from whoever deducted it, or the client's own "
            "signed statement with the challan or the proof of deduction. The return itself must be in time or belated, not later.",
            "The portal's checks for AY 2026-27 ask for it by the due date of the return, so furnish it before the return." if w is _OLD else
            "Furnish it before the return. This year's return and the portal's checks on it are not published yet."]
    if refund:
        says.append(f"{w.form} is also to be furnished for the foreign tax that was returned, because a credit was given for it here in {act_2025.return_year(refund.assessment_year)}.")
    accountant = None
    if w is _NEW:
        accountant = bool(is_company) or paid_total >= ACCOUNTANT_FROM_PAISE
        says.append("An accountant has to verify it: " + ("the client is a company." if is_company else f"the foreign tax of the year is {rupee_text(ACCOUNTANT_FROM_PAISE)} or more.") if accountant
                    else f"An accountant has to verify it only for a company, or where the year's foreign tax is {rupee_text(ACCOUNTANT_FROM_PAISE)} or more.")
    return {"form": w.form, "last_day": last.isoformat(), "accountant": accountant, "says": says}
