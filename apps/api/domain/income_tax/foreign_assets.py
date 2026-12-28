"""Schedule FA: what a resident holds outside India, as the return asks for it (POST-C-103).

WHAT IS READ AND WHERE
    The ten tables are the return's own, items A1 to G of Schedule FA in ITR-3 for AY 2026-27 (G.S.R. 228(E), stored), and the names, lengths, lists and which boxes
    must be filled are read off the Department's schema for that form, so a box this asks for is a box that file has. Tables A1 to E are about the CALENDAR year that
    ends inside the year of the return ("at any time during the calendar year ending as on 31st December 2025", on the return for 2025-26). Tables F and G name no such
    year. The fourth proviso to section 139(1) makes a resident who is not "not ordinarily resident" furnish a return for these alone, income or none.

WHAT IT DOES
    Keeps the register, says what each row still lacks, and gives each row back in the form's order and in whole rupees for keying. It works out no tax.

WHAT IT LEAVES TO THE CA
    The rupees. The form asks for each figure in rupees and no text held says which day's rate turns a balance into them, so the amounts are entered in rupees and the
    question is said.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Any, Optional

from domain.day_text import day_text
from domain.income_tax.itr_schema import load_schema
from domain.income_tax.return_countries import name_of
from domain.tds.vocabulary import ACT_2025, act_for_fy

TEXT, DATE, MONEY, CHOICE, COUNTRY = "text", "date", "money", "choice", "country"
MAX_ROWS = 300


class WorksheetRefused(ValueError):
    """The register cannot be kept as entered. The message names the row and says what to change."""


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str
    required: bool
    max_length: Optional[int] = None
    choices: tuple[tuple[str, str], ...] = ()
    minimum: Optional[int] = None


@dataclass(frozen=True)
class Table:
    #: The return's own name for the list, misspellings and all: it is where the row goes.
    key: str
    item: str
    title: str
    #: Tables A1 to E are asked about the calendar year; F and G are not.
    calendar_year: bool
    #: The box that names the row, and the day it was opened or acquired on.
    named_by: str
    since: Optional[str]
    labels: tuple[tuple[str, str], ...]


_WHERE = (("CountryCodeExcludingIndia", "Country"),)
_TAXED = (("IncTaxAmt", "Amount taxed in this return"), ("IncTaxSch", "Schedule it is offered in"), ("IncTaxSchNo", "Item number in that schedule"))
_OFFERED = (("IncOfferedAmt", "Amount taxed in this return"), ("IncOfferedSch", "Schedule it is offered in"), ("IncOfferedSchNo", "Item number in that schedule"))

TABLES: tuple[Table, ...] = (
    Table("DetailsForiegnBank", "A1", "Bank and other deposit accounts", True, "Bankname", "AccOpenDate", (
        *_WHERE, ("Bankname", "Name of the institution"), ("AddressOfBank", "Its address"), ("ZipCode", "ZIP code"), ("ForeignAccountNumber", "Account number"),
        ("OwnerStatus", "Held as"), ("AccOpenDate", "Opened on"), ("PeakBalanceDuringYear", "Highest balance in the period"), ("ClosingBalance", "Closing balance"),
        ("IntrstAccured", "Gross interest credited in the period"))),
    Table("DtlsForeignCustodialAcc", "A2", "Custodial accounts, such as a brokerage account", True, "FinancialInstName", "AccOpenDate", (
        *_WHERE, ("FinancialInstName", "Name of the institution"), ("FinancialInstAddress", "Its address"), ("ZipCode", "ZIP code"), ("AccountNumber", "Account number"),
        ("Status", "Held as"), ("AccOpenDate", "Opened on"), ("PeakBalanceDuringPeriod", "Highest balance in the period"), ("ClosingBalance", "Closing balance"),
        ("GrossAmtPaidCredited", "Gross amount credited in the period"), ("NatureOfAmount", "What was credited"))),
    Table("DtlsForeignEquityDebtInterest", "A3", "Shares, bonds and other interests in an entity", True, "NameOfEntity", "InterestAcquiringDate", (
        *_WHERE, ("NameOfEntity", "Name of the entity"), ("AddressOfEntity", "Its address"), ("ZipCode", "ZIP code"), ("NatureOfEntity", "What kind of entity it is"),
        ("InterestAcquiringDate", "Acquired on"), ("InitialValOfInvstmnt", "Value when acquired"), ("PeakBalanceDuringPeriod", "Highest value in the period"),
        ("ClosingBalance", "Closing value"), ("TotGrossAmtPaidCredited", "Gross amount received on it in the period"), ("TotGrossProceeds", "Gross sale proceeds in the period"))),
    Table("DtlsForeignCashValueInsurance", "A4", "Insurance and annuity contracts with a cash value", True, "FinancialInstName", "ContractDate", (
        *_WHERE, ("FinancialInstName", "Name of the institution"), ("FinancialInstAddress", "Its address"), ("ZipCode", "ZIP code"), ("ContractDate", "Date of the contract"),
        ("CashValOrSurrenderVal", "Cash or surrender value"), ("TotGrossAmtPaidCredited", "Gross amount received on it in the period"))),
    Table("DetailsFinancialInterest", "B", "A financial interest in any entity", True, "NameOfEntity", "DateHeld", (
        *_WHERE, ("ZipCode", "ZIP code"), ("NatureOfEntity", "What kind of entity it is"), ("NameOfEntity", "Name of the entity"), ("AddressOfEntity", "Its address"),
        ("NatureOfInt", "Held as"), ("DateHeld", "Held since"), ("TotalInvestment", "Total invested, at cost"), ("IncFromInt", "Income from it"), ("NatureOfInc", "What the income is"), *_TAXED)),
    Table("DetailsImmovableProperty", "C", "Land and buildings", True, "AddressOfProperty", "DateOfAcq", (
        *_WHERE, ("ZipCode", "ZIP code"), ("AddressOfProperty", "Address of the property"), ("Ownership", "Held as"), ("DateOfAcq", "Acquired on"),
        ("TotalInvestment", "Total invested, at cost"), ("IncDrvProperty", "Income from it"), ("NatureOfInc", "What the income is"), *_TAXED)),
    Table("DetailsOthAssets", "D", "Any other capital asset", True, "NatureOfAsset", "DateOfAcq", (
        *_WHERE, ("ZipCode", "ZIP code"), ("NatureOfAsset", "What the asset is"), ("Ownership", "Held as"), ("DateOfAcq", "Acquired on"),
        ("TotalInvestment", "Total invested, at cost"), ("IncDrvAsset", "Income from it"), ("NatureOfInc", "What the income is"), *_TAXED)),
    Table("DetailsOfAccntsHvngSigningAuth", "E", "Accounts you may sign on, not listed above", True, "NameOfInstitution", None, (
        ("NameOfInstitution", "Name of the institution"), ("AddressOfInstitution", "Its address"), *_WHERE, ("ZipCode", "ZIP code"), ("NameMentionedInAccnt", "Name of the account holder"),
        ("InstitutionAccountNumber", "Account number"), ("PeakBalanceOrInvestment", "Highest balance or investment in the year"), ("IncAccuredTaxFlag", "Is its income taxed in the client's hands?"),
        ("IncAccuredInAcc", "Income in the account"), *_OFFERED)),
    Table("DetailsOfTrustOutIndiaTrustee", "F", "Trusts made under a foreign country's law", False, "NameOfTrust", "DateHeld", (
        *_WHERE, ("ZipCode", "ZIP code"), ("NameOfTrust", "Name of the trust"), ("AddressOfTrust", "Its address"), ("NameOfOtherTrustees", "Names of the trustees"),
        ("AddressOfOtherTrustees", "Their addresses"), ("NameOfSettlor", "Name of the settlor"), ("AddressOfSettlor", "The settlor's address"),
        ("NameOfBeneficiaries", "Names of the beneficiaries"), ("AddressOfBeneficiaries", "Their addresses"), ("DateHeld", "Position held since"),
        ("IncDrvTaxFlag", "Is its income taxed in the client's hands?"), ("IncDrvFromTrust", "Income from the trust"), *_OFFERED)),
    Table("DetailsOfOthSourcesIncOutsideIndia", "G", "Any other income from outside India, or business income there", False, "NameOfPerson", None, (
        *_WHERE, ("ZipCode", "ZIP code"), ("NameOfPerson", "Received from"), ("AddressOfPerson", "Their address"), ("IncDerived", "Income"), ("NatureOfInc", "What the income is"),
        ("IncDrvTaxFlag", "Is it taxed in the client's hands?"), *_OFFERED)),
)
BY_KEY = {t.key: t for t in TABLES}
_WORDS = {"OWNER": "Owner", "BENEFICIAL_OWNER": "Beneficial owner", "BENIFICIARY": "Beneficiary", "DIRECT": "Direct", "Y": "Yes", "N": "No",
          "SA": "Salary (not on ITR-5, ITR-6 or ITR-7)", "HP": "House property", "BU": "Business (not on ITR-2)", "CG": "Capital gains", "OS": "Other sources", "EI": "Exempt income",
          "NI": "No income during the year"}
_CREDITED = {"I": "Interest", "D": "Dividend", "S": "Sale or redemption proceeds", "O": "Other income", "N": "Nothing was credited"}
_WHEN_TAXED = ("IncAccuredInAcc", "IncDrvFromTrust", "IncOfferedAmt", "IncOfferedSch", "IncOfferedSchNo")


@lru_cache(maxsize=None)
def fields(table_key: str) -> tuple[Field, ...]:
    """The table's boxes in the form's order, with what the schema says of each."""
    definitions = load_schema("ITR-3")["definitions"]
    spec = definitions[definitions["ScheduleFA"]["properties"][table_key]["items"]["$ref"].rsplit("/", 1)[-1]]
    needed = set(spec.get("required", []))
    out = []
    for key, label in BY_KEY[table_key].labels:
        box = spec["properties"][key]
        if key == "CountryCodeExcludingIndia":
            out.append(Field(key, label, COUNTRY, True))
        elif box.get("enum"):
            words = _CREDITED if key == "NatureOfAmount" else _WORDS
            out.append(Field(key, label, CHOICE, key in needed, choices=tuple((v, words[v]) for v in box["enum"])))
        elif box.get("type") == "integer":
            out.append(Field(key, label, MONEY, key in needed, minimum=box.get("minimum")))
        elif "Date in" in str(box.get("description")):
            out.append(Field(key, label, DATE, key in needed))
        else:
            out.append(Field(key, label, TEXT, key in needed, max_length=box["maxLength"]))
    return tuple(out)


@dataclass(frozen=True)
class Row:
    key: str
    table: str
    values: dict[str, Any]


def period_end(fy: str) -> date:
    """31 December inside the year: the last day of the calendar year tables A1 to E are about."""
    return date(int(fy[:4]), 12, 31)


def _name(t: Table, row: Row) -> str:
    return str(row.values.get(t.named_by) or "").strip() or f"A row of table {t.item}"


def _one(t: Table, f: Field, value: Any, who: str) -> Any:
    """The value as it will be kept, None where nobody entered it."""
    if value is None or value == "":
        return None
    if f.kind == MONEY:
        if isinstance(value, bool) or not isinstance(value, int):
            raise WorksheetRefused(f"{who}: {f.label.lower()} is not an amount.")
        if f.minimum is not None and value < f.minimum * 100:
            raise WorksheetRefused(f"{who}: {f.label.lower()} cannot be below nil on the return.")
        return value
    text = str(value).strip()
    if f.kind == COUNTRY:
        if name_of(text) is None:
            raise WorksheetRefused(f"{who}: choose the country from the return's own list.")
    elif f.kind == CHOICE:
        if text not in dict(f.choices):
            raise WorksheetRefused(f"{who}: {f.label.lower()} must be one of the return's own choices.")
    elif f.kind == DATE:
        try:
            date.fromisoformat(text)
        except ValueError:
            raise WorksheetRefused(f"{who}: {f.label.lower()} is not a date.") from None
    elif f.max_length and len(text) > f.max_length:
        raise WorksheetRefused(f"{who}: {f.label.lower()} is {len(text)} characters long and the return takes {f.max_length}. Shorten it.")
    return text or None


def _missing(t: Table, values: dict[str, Any]) -> list[str]:
    taxed = next((values.get(k) for k in ("IncAccuredTaxFlag", "IncDrvTaxFlag") if k in {f.key for f in fields(t.key)}), None)
    return [f.label.lower().rstrip("?") for f in fields(t.key) if values.get(f.key) is None and (f.required or (taxed == "Y" and f.key in _WHEN_TAXED))]


def _keyed(f: Field, value: Any) -> dict:
    said: Any = value
    if f.kind == MONEY and value is not None:
        said = (abs(value) + 50) // 100 * (1 if value >= 0 else -1)
    elif f.kind == COUNTRY and value is not None:
        said = f"{value} {name_of(value)}"
    elif f.kind == CHOICE and value is not None:
        said = dict(f.choices)[value]
    elif f.kind == DATE and value is not None:
        said = day_text(date.fromisoformat(value))
    return {"key": f.key, "label": f.label, "kind": f.kind, "value": said}


def compute(rows: list[Row], *, fy: str) -> dict:
    """The register checked, what each row still lacks, and each row as the form takes it."""
    if len(rows) > MAX_ROWS:
        raise WorksheetRefused(f"The register holds up to {MAX_ROWS} rows.")
    last = period_end(fy)
    gaps: list[str] = []
    kept: dict[str, list[dict]] = {t.key: [] for t in TABLES}
    for row in rows:
        t = BY_KEY.get(row.table)
        if t is None:
            raise WorksheetRefused("A row names a table the return does not have.")
        who = _name(t, row)
        stray = sorted(set(row.values) - {f.key for f in fields(t.key)})
        if stray:
            raise WorksheetRefused(f"{who}: table {t.item} has no box called {stray[0]}.")
        values = {f.key: _one(t, f, row.values.get(f.key), who) for f in fields(t.key)}
        since = values.get(t.since) if t.since else None
        if since and t.calendar_year and date.fromisoformat(since) > last:
            raise WorksheetRefused(f"{who}: it was opened or acquired on {day_text(date.fromisoformat(since))}, after {day_text(last)}. Table {t.item} for {fy} is about the calendar year ending on "
                                   f"{day_text(last)}, so it belongs in next year's.")
        missing = _missing(t, values)
        if missing:
            gaps.append(f"{who} (table {t.item}): still to fill in: {', '.join(missing)}.")
        kept[t.key].append({"key": row.key, "name": who, "boxes": [_keyed(f, values[f.key]) for f in fields(t.key)]})
    return {
        "tables": [{"key": t.key, "item": t.item, "title": t.title, "rows": kept[t.key]} for t in TABLES if kept[t.key]],
        "rows": len(rows), "gaps": gaps, "caveats": _caveats(fy, last) if rows else [],
    }


def _caveats(fy: str, last: date) -> list[str]:
    said = [f"Tables A1 to E are about the calendar year ending on {day_text(last)}, whatever was still held on 31 March.",
            "Enter every amount in rupees. The form does not say which day's exchange rate to use, and nothing held here settles it.",
            "A resident, other than one not ordinarily resident, has to furnish a return for these even with no taxable income (section 139(1)). The form excuses a person who is not an "
            "Indian citizen, is here on a business, employment or student visa, and acquired the asset while non-resident, if it earned nothing in the year."]
    if act_for_fy(fy) == ACT_2025:
        said.append("This year's return is not published yet. The tables are those of the return for AY 2026-27.")
    return said


def choices() -> list[dict]:
    """The tables and their boxes, for the screen that fills them."""
    return [{"key": t.key, "item": t.item, "title": t.title, "named_by": t.named_by,
             "fields": [{"key": f.key, "label": f.label, "kind": f.kind, "required": f.required, "max_length": f.max_length,
                         "choices": [{"value": v, "label": w} for v, w in f.choices]} for f in fields(t.key)]} for t in TABLES]
