"""One company's year as an XBRL file: what it needs, what is wrong with it, and the file (POST-C-170).

WHAT WAS WRONG
    The file put every figure in one period, though the taxonomy states a balance sheet AT a day and a profit and loss OVER the year; it gave no
    figure for the year before, which MCA's rules make mandatory beside every amount (Business Rules V1.3, generic rule 6); it dropped the paise,
    named no taxonomy to read it with, and wrote a currency under a prefix it never declared.

WHERE THE FIGURES COME FROM
    The year-end statements, both years, in integer paise (`services/year_end_financial_service`). No figure is typed over them. Four things the
    books do not hold are asked for (`questions`) and nothing is assumed in their place: how the revenue divides between products and services
    (generic rule 1: a total needs its parts), how much was spent on corporate social responsibility (mandatory, and it is within other
    expenses in the books), and, where the company has intangible assets, how much of the depreciation is amortisation.

WHAT THE FILE IS NOT
    The whole filing. It carries the two statements and the company's particulars; `NOT_CARRIED` names what MCA's rules want besides, in words.

    Nothing here is sent anywhere. Pure: no database, no clock.

# CA REVIEW REQUIRED — DO NOT AUTO-FILE XBRL to MCA portal
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Optional
from xml.etree.ElementTree import Element, SubElement, indent, tostring

from domain.income_tax.xbrl_taxonomy import BALANCE_SHEET, Taxonomy
from domain.money_sentence import rupee_text

THIS, LAST = "current", "previous"

NOT_CARRIED = (
    "This file carries the balance sheet, the statement of profit and loss and the company's name, CIN, PAN, address and year. It is not the whole "
    "filing. MCA's rules also ask for the cash flow statement, the notes, the auditor's report, the directors' report, the signatories, the day the "
    "board approved the accounts, the number of employees and where the books are kept. Add those in the software the full filing is made with."
)

#: What the books do not hold: (key, label, what it is, the line it is part of).
_ASKED = (
    ("revenue_products", "Sale of products", "How much of the revenue from operations is the sale of products.", "revenue_from_operations"),
    ("revenue_services", "Sale of services", "How much of it is the sale of services.", "revenue_from_operations"),
    ("revenue_other_operating", "Other operating revenue", "The rest of it, such as the sale of scrap.", "revenue_from_operations"),
    ("csr", "Spent on corporate social responsibility", "It is within other expenses in the books. Enter 0 if there was none.", "other_expenses"),
    ("amortisation", "Amortisation of intangible assets", "How much of the depreciation and amortisation is amortisation.", "depreciation_and_amortisation"),
)
ANSWERS = tuple(key for key, *_ in _ASKED)


@dataclass(frozen=True)
class Company:
    """The company's own particulars. None is "not recorded", and a mandatory one is then missing from the file."""
    name: Optional[str] = None
    cin: Optional[str] = None
    pan: Optional[str] = None
    registered_office: Optional[str] = None
    incorporated_on: Optional[str] = None


@dataclass
class Year:
    """One package's facts. `books` is {"current": {code: paise}, "previous": the same or None}; `answers` {key: {"current", "previous"}}."""
    financial_year: str
    start: str
    end: str
    previous_start: str
    previous_end: str
    books: dict[str, Optional[dict[str, int]]]
    answers: dict[str, dict[str, Optional[int]]] = field(default_factory=dict)
    company: Company = field(default_factory=Company)
    # Basic and diluted earnings per share in paise, by year, and the sentence saying why there are none.
    per_share: dict[str, dict[str, Optional[int]]] = field(default_factory=dict)
    per_share_gap: Optional[str] = None

    @property
    def years(self) -> tuple[str, ...]:
        return (THIS, LAST) if self.books.get(LAST) is not None else (THIS,)

    def book(self, when: str, code: str) -> int:
        return int((self.books.get(when) or {}).get(code) or 0)

    def answer(self, key: str, when: str) -> Optional[int]:
        value = (self.answers.get(key) or {}).get(when)
        return None if value is None else int(value)

    def label(self, when: str) -> str:
        if when == THIS:
            return self.financial_year
        first = int(self.financial_year[:4]) - 1
        return f"{first}-{str(first + 1)[2:]}"


def from_statements(statements: dict) -> dict[str, Optional[dict[str, int]]]:
    """The lines of both years out of the year-end statements' answer, under `year_end_lines`' codes. No earlier year in the books is None."""
    def one(st: dict) -> dict[str, int]:
        sheet, result = st["balance_sheet"], st["profit_loss"]
        return {
            **{k: int(v or 0) for part in ("equity_and_liabilities", "assets") for k, v in sheet[part].items()},
            **{k: int(v or 0) for part in ("income", "expenses") for k, v in result[part].items()},
            # The books hold a charge as a positive figure and the taxonomy adds the item to the profit.
            "exceptional": -int(result.get("exceptional_items_paise") or 0),
            "current_tax": int(result.get("current_tax_paise") or 0), "deferred_tax": int(result.get("deferred_tax_paise") or 0),
        }
    before = statements.get("comparatives")
    return {THIS: one(statements), LAST: one(before) if before else None}


def questions(year: Year) -> list[dict[str, Any]]:
    """What the CA states because the books do not say it, each with the figure it is part of. One whose figure is nil is not asked."""
    out = []
    for key, label, what, part_of in _ASKED:
        whens = [w for w in year.years if year.book(w, part_of)]
        if key == "csr":
            whens = list(year.years)      # mandatory whatever the other expenses are
        if key == "amortisation" and not any(year.book(w, "intangible_assets") for w in year.years):
            whens = []
        if whens:
            out.append({"key": key, "label": label, "what": what, "years": [
                {"when": w, "financial_year": year.label(w), "part_of_paise": year.book(w, part_of), "paise": year.answer(key, w)} for w in whens]})
    return out


def _leaves(year: Year, when: str) -> dict[str, int]:
    """Every line that is not a total, with what the CA stated taken out of the line it is within."""
    held = {code: year.book(when, code) for code in (year.books.get(when) or {})}
    csr, amortisation = year.answer("csr", when) or 0, year.answer("amortisation", when) or 0
    charge = held.pop("depreciation_and_amortisation", 0)
    held.pop("revenue_from_operations", None)
    return {**held, **{k: year.answer(k, when) or 0 for k in ("revenue_products", "revenue_services", "revenue_other_operating")},
            "csr": csr, "other_expenses": held.get("other_expenses", 0) - csr, "amortisation": amortisation, "depreciation": charge - amortisation}


def figures(year: Year, taxonomy: Taxonomy) -> dict[str, dict[str, int]]:
    """Every line of the file for each year, the totals added up from their own parts in the order the taxonomy gives them."""
    out: dict[str, dict[str, int]] = {}
    for when in year.years:
        held = _leaves(year, when)
        row: dict[str, int] = {}
        for ln in taxonomy.lines:
            row[ln.code] = sum(sign * row[part] for part, sign in ln.parts) if ln.parts else held.get(ln.code, 0)
            if ln.code == "revenue_not_finance":      # the books' own total: the CA states only how it divides, and `errors` compares the two
                row[ln.code] = year.book(when, "revenue_from_operations")
        out[when] = row
    return out


def _unanswered(year: Year) -> list[str]:
    return [f"{q['label']} for FY {y['financial_year']} is not stated." for q in questions(year) for y in q["years"] if y["paise"] is None]


def _company_gaps(company: Company) -> list[str]:
    out = []
    if not (company.name or "").strip():
        out.append("The company's name is not recorded.")
    cin = (company.cin or "").strip()
    if not cin:
        out.append("The company's CIN is not recorded. Add the company under MCA, Companies.")
    elif len(cin) != 21:
        out.append(f"The CIN on record, {cin}, is not 21 characters.")
    if not (company.pan or "").strip():
        out.append("The company's PAN is not recorded on the client.")
    if not (company.registered_office or "").strip():
        out.append("The registered office is not recorded. Add it to the company under MCA, Companies.")
    return out


def missing(year: Year) -> list[str]:
    """What the file must have and does not, in words."""
    out = _company_gaps(year.company)
    first_year = bool(year.company.incorporated_on) and str(year.company.incorporated_on)[:10] >= year.start
    if year.books.get(LAST) is None and not first_year:
        out.append(f"The books hold nothing for FY {year.label(LAST)}. Every amount needs last year's beside it, unless this is the company's first "
                   "year. If it is, record the day it was incorporated under MCA, Companies.")
    out += _unanswered(year)
    if any((year.per_share.get(THIS) or {}).get(k) is None for k in ("basic", "diluted")):
        out.append(year.per_share_gap or "Earnings per share is not worked out for this year.")
    return out


def _split_errors(year: Year, when: str) -> list[str]:
    fy, out = year.label(when), []
    stated = [year.answer(k, when) for k in ("revenue_products", "revenue_services", "revenue_other_operating")]
    revenue = year.book(when, "revenue_from_operations")
    if revenue and None not in stated and sum(s or 0 for s in stated) != revenue:
        out.append(f"FY {fy}: products, services and other operating revenue add up to {rupee_text(sum(s or 0 for s in stated))}, and the books' "
                   f"revenue from operations is {rupee_text(revenue)}.")
    if (year.answer("csr", when) or 0) > max(year.book(when, "other_expenses"), 0):
        out.append(f"FY {fy}: more is stated for corporate social responsibility than the other expenses in the books, "
                   f"{rupee_text(year.book(when, 'other_expenses'))}.")
    if (year.answer("amortisation", when) or 0) > max(year.book(when, "depreciation_and_amortisation"), 0):
        out.append(f"FY {fy}: more is stated as amortisation than the depreciation and amortisation in the books, "
                   f"{rupee_text(year.book(when, 'depreciation_and_amortisation'))}.")
    return out


def errors(year: Year, taxonomy: Taxonomy) -> list[str]:
    """What is wrong with what is there."""
    out: list[str] = []
    if year.financial_year < taxonomy.first_year:
        out.append(f"{taxonomy.title} is for a year from FY {taxonomy.first_year} on.")
    held = figures(year, taxonomy)
    for when in year.years:
        fy, row = year.label(when), held[when]
        out += _split_errors(year, when)
        if row["assets"] != row["equity_and_liabilities"]:
            out.append(f"FY {fy}: total assets are {rupee_text(row['assets'])} and total equity and liabilities {rupee_text(row['equity_and_liabilities'])}.")
        out += [f"FY {fy}: {ln.label} is {rupee_text(row[ln.code])}, and MCA's rules take no negative figure there."
                for ln in taxonomy.lines if ln.not_negative and row[ln.code] < 0]
    return out


def written(year: Year, taxonomy: Taxonomy) -> list[dict[str, Any]]:
    """The lines the file will carry: a mandatory one always, any other only where one of the years has a figure. A part the CA has still to state is
    left out rather than shown as nil; `missing` names it, and no file is made until it is stated."""
    held = figures(year, taxonomy)
    unsaid = {q["key"] for q in questions(year) if any(y["paise"] is None for y in q["years"])}
    unsaid |= {"depreciation"} if "amortisation" in unsaid else set()
    return [{"code": ln.code, "name": f"{taxonomy.prefix}:{ln.name}", "label": ln.label, "statement": ln.statement, "is_total": bool(ln.parts),
             "current_paise": held[THIS][ln.code], "previous_paise": held[LAST][ln.code] if LAST in held else None}
            for ln in taxonomy.lines if ln.code not in unsaid and (ln.mandatory or any(held[w][ln.code] for w in held))]


# ── the file ────────────────────────────────────────────────────────────────────────────────────────────────────────────

_XBRLI = "http://www.xbrl.org/2003/instance"
#: What an entity's CIN is written under. MCA's filing manuals, seen only in a search engine's summary of them, give this one (POST-C-910).
CIN_SCHEME = "http://www.mca.gov.in/CIN"


def _amount(paise: int) -> str:
    """Rupees with both paise figures: MCA takes at most two decimals (generic rule 8), so nothing is rounded away."""
    rupees = Decimal(paise) / 100
    return str(rupees.quantize(Decimal("0.01")))


def _context(root: Element, name: str, cin: str, start: Optional[str], end: str) -> None:
    ctx = SubElement(root, "xbrli:context", {"id": name})
    SubElement(SubElement(ctx, "xbrli:entity"), "xbrli:identifier", {"scheme": CIN_SCHEME}).text = cin
    period = SubElement(ctx, "xbrli:period")
    if start is None:
        SubElement(period, "xbrli:instant").text = end
    else:
        SubElement(period, "xbrli:startDate").text = start
        SubElement(period, "xbrli:endDate").text = end


def _particulars(root: Element, year: Year, taxonomy: Taxonomy) -> None:
    """The company's own facts, in this year's period; last year repeats only its two dates (generic rule 12)."""
    def say(name: str, value: Optional[str], when: str = THIS) -> None:
        if value:
            SubElement(root, f"{taxonomy.company_prefix}:{name}", {"contextRef": f"{when}Year"}).text = value
    company = year.company
    say("NameOfCompany", company.name)
    say("CorporateIdentityNumber", (company.cin or "").strip().upper())
    say("PermanentAccountNumberOfEntity", (company.pan or "").strip().upper())
    say("AddressOfRegisteredOfficeOfCompany", company.registered_office)
    say("TypeOfIndustry", "Commercial and Industrial")        # the only one MCA's rules let this taxonomy say
    say("RegistrationDate", str(company.incorporated_on)[:10] if company.incorporated_on else None)
    say("DateOfStartOfReportingPeriod", year.start)
    say("DateOfEndOfReportingPeriod", year.end)
    if LAST in year.years:
        say("DateOfStartOfReportingPeriod", year.previous_start, LAST)
        say("DateOfEndOfReportingPeriod", year.previous_end, LAST)
    say("NatureOfReportStandaloneConsolidated", "Standalone")
    say("ContentOfReport", "Financial Statements")
    say("DescriptionOfPresentationCurrency", "INR")
    say("LevelOfRoundingUsedInFinancialStatements", "Actual")


def write(year: Year, taxonomy: Taxonomy) -> str:
    """The XBRL file. The caller has already refused a year with anything in `missing` or `errors`."""
    cin = (year.company.cin or "").strip().upper()
    root = Element("xbrli:xbrl", {
        "xmlns:xbrli": _XBRLI, "xmlns:link": "http://www.xbrl.org/2003/linkbase", "xmlns:xlink": "http://www.w3.org/1999/xlink",
        "xmlns:iso4217": "http://www.xbrl.org/2003/iso4217",
        f"xmlns:{taxonomy.prefix}": taxonomy.namespace, f"xmlns:{taxonomy.company_prefix}": taxonomy.company_namespace,
    })
    SubElement(root, "link:schemaRef", {"xlink:type": "simple", "xlink:href": taxonomy.entry_point})
    ends = {THIS: (year.start, year.end), LAST: (year.previous_start, year.previous_end)}
    for when in year.years:
        _context(root, f"{when}Year", cin, *ends[when])
        _context(root, f"{when}YearEnd", cin, None, ends[when][1])
    SubElement(SubElement(root, "xbrli:unit", {"id": "INR"}), "xbrli:measure").text = "iso4217:INR"
    divide = SubElement(SubElement(root, "xbrli:unit", {"id": "INRPerShare"}), "xbrli:divide")
    SubElement(SubElement(divide, "xbrli:unitNumerator"), "xbrli:measure").text = "iso4217:INR"
    SubElement(SubElement(divide, "xbrli:unitDenominator"), "xbrli:measure").text = "xbrli:shares"

    _particulars(root, year, taxonomy)
    held = figures(year, taxonomy)
    for shown in written(year, taxonomy):
        for when in year.years:
            SubElement(root, shown["name"], {"contextRef": f"{when}YearEnd" if shown["statement"] == BALANCE_SHEET else f"{when}Year",
                                             "unitRef": "INR", "decimals": "2"}).text = _amount(held[when][shown["code"]])
    for name, key in (("BasicEarningPerEquityShare", "basic"), ("DilutedEarningsPerEquityShare", "diluted")):
        for when in year.years:
            paise = (year.per_share.get(when) or {}).get(key)
            if paise is not None:
                SubElement(root, f"{taxonomy.prefix}:{name}", {"contextRef": f"{when}Year", "unitRef": "INRPerShare", "decimals": "2"}).text = _amount(paise)
    indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + tostring(root, encoding="unicode") + "\n"
