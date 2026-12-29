"""The boxes of Form No. 141 for one statement, in the form's own order (POST-A-592).

Read from the form in the Income-tax Rules 2026 as amended to 1 October 2026 (docs/compliance/sources/income-tax/income-tax-rules-2026-form-141.txt), 29-12-2026. A number is the form's
own item. FOR AN EVENT BEFORE 1 APRIL 2026 the same facts are given with no number, because Forms 26QB to 26QE themselves have not been read.

A box nobody has filled is shown empty, never as nil. # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Mapping, Optional, Sequence

from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.money_text import percent_text
from domain.tds import challan_statement as rule

_NATURE = {rule.RENT: "Payment of rent", rule.PROPERTY: "Transfer of immovable property",
           rule.CONTRACT: "Payment by way of commission/brokerage or fee for professional services or payment in pursuance of a contract",
           rule.ASSET: "Transfer of virtual digital asset",
           rule.PROPERTY_NON_RESIDENT: "Transfer of any immovable property by a non-resident to a resident individual or Hindu undivided family"}
RENTED = {"land": "Land", "building": "Building", "both": "Land and building both"}
BOUGHT = {"land": "Land (other than agricultural land)", "building": "Building or part of a building", "agricultural": "Agricultural land"}
MODES = {"lumpsum": "Lumpsum", "first": "Instalments: first", "subsequent": "Instalments: subsequent", "last": "Instalments: last"}
BECAUSE = {"year_end": "End of the tax year", "tenancy_end": "End of the tenancy"}
CONTRACT_NATURES = {"contract": "Work in pursuance of a contract", "commission": "Commission/brokerage", "professional": "Fee for professional services"}
TRANSACTIONS = {"cash": "Cash", "in_kind": "In kind/ In exchange of another VDA"}
#: Note 7 of the form: the status of a non-resident seller.
STATUSES = {"01": "Company, other than domestic company", "02": "Individual", "03": "Hindu undivided family",
            "04": "Association of persons, except one of only companies", "05": "Association of persons, of only companies", "06": "Co-operative society", "07": "Firm",
            "08": "Body of individuals", "09": "Artificial juridical person", "10": "Others"}
GAINS = {"long_term": "Long-term capital gains as referred to in section 197(1)", "short_term": "Short-term capital gains excluding those referred to in section 196"}


def _money(paise: Any) -> Optional[str]:
    return None if paise is None else rupee_text(int(paise))


def _day(value: Any) -> Optional[str]:
    return day_text(value) if value else None


def _percent(bps: Any) -> Optional[str]:
    return None if bps is None else f"{percent_text(int(bps))}"


class _Sheet:
    """Rows under headings. `numbered` is false for a form that has not been read."""

    def __init__(self, numbered: bool) -> None:
        self.numbered = numbered
        self.parts: list[dict] = []

    def part(self, title: str) -> None:
        self.parts.append({"title": title, "rows": []})

    def row(self, number: str, label: str, value: Optional[str]) -> None:
        self.parts[-1]["rows"].append({"number": number if self.numbered else None, "label": label, "value": value})


def _payer(sheet: _Sheet, kind: str, client: Mapping[str, Any], year: str, month: date) -> None:
    sheet.part("Part A: Particulars of the deductor")
    sheet.row("", "Tax year of transaction", year)
    sheet.row("", "Month of deduction", month.strftime("%m/%Y"))
    for number, label, key in (("1", "Name", "name"), ("2", "Address", "address"), ("3", "Permanent Account Number", "pan"), ("4", "Email id", "email"), ("5", "Contact number", "phone")):
        sheet.row(number, label, client.get(key) or None)
    sheet.row("6", "Nature of Transaction", _NATURE[kind])


def _shares(sheet: _Sheet, number: str, what: str, of_what: str, people: Sequence[tuple[Any, Any, Any]]) -> None:
    for i, (name, pan, share) in enumerate(people, 1):
        sheet.row(f"{number} ({i})", f"{what} {i}", ", ".join(x for x in (name, pan or "no PAN", _percent(share) and f"{_percent(share)} of the {of_what}") if x))


def _payers(facts: Mapping[str, Any], client: Mapping[str, Any]) -> list[tuple[Any, Any, Any]]:
    others = [(p.get("name"), p.get("pan"), p.get("share_bps")) for p in facts.get("other_payers") or []]
    return [(client.get("name"), client.get("pan"), facts.get("client_share_bps") or rule.WHOLE_BPS), *others]


def _payees(payees: Sequence[Mapping[str, Any]]) -> list[tuple[Any, Any, Any]]:
    return [(", ".join(x for x in (p.get("name"), p.get("phone"), p.get("email")) if x), p.get("pan"), p.get("share_bps")) for p in payees]


def _tax_rows(sheet: _Sheet, payee: Mapping[str, Any], worked: Mapping[str, Any], letters: Mapping[str, str], event_on: date, deducted_on: Optional[date]) -> None:
    sheet.row(letters["base"], "Amount on which tax is liable to be deducted", _money(worked.get("base_paise")))
    sheet.row(letters["tax"], "Amount of tax deducted at source", _money(worked.get("tax_paise")))
    sheet.row(letters["on"], "Date of credit/payment", _day(event_on))
    sheet.row(letters["certificate"], "Certificate Number under section 395(1), if applicable", payee.get("certificate_no") or None)
    sheet.row(letters["rate"], "Rate at which tax deducted", _percent(worked.get("rate_bps")))
    sheet.row(letters["deducted"], "Date of deduction", _day(deducted_on))


def _rent(sheet: _Sheet, facts: Mapping[str, Any], payees, worked, client, event_on, deducted_on) -> None:
    sheet.part("Schedule A: TDS on rent paid by Individual/HUF")
    sheet.row("1(i)", "Address of property rented", facts.get("property_address") or None)
    sheet.row("1(ii)", "Type of property", RENTED.get(str(facts.get("property_type"))))
    _shares(sheet, "1(iii)", "Tenant", "rent", _payers(facts, client))
    _shares(sheet, "1(iv)", "Landlord", "rent", _payees(payees))
    sheet.row("2", "Period of tenancy during tax year (in months)", None if facts.get("months") is None else str(facts["months"]))
    sheet.row("3", "Tax deducted due to the end of the tax year or of the tenancy", BECAUSE.get(str(facts.get("because"))))
    sheet.row("4", "Total amount of rent credited/paid during the tax year", _money(facts.get("year_rent_paise")))
    sheet.row("5", "Total amount of rent credited/paid in last month", _money(facts.get("last_month_rent_paise")))
    for i, (p, w) in enumerate(zip(payees, worked, strict=True), 1):
        sheet.part(f"6. Deductee wise TDS details: {i}. {p.get('name')}, {p.get('pan') or 'no PAN'}")
        _tax_rows(sheet, p, w, {"base": "6(D)", "tax": "6(E)", "on": "6(F)", "certificate": "6(G)", "rate": "6(H)", "deducted": "6(I)"}, event_on, deducted_on)


def _property_head(sheet: _Sheet, facts: Mapping[str, Any], payees, client) -> None:
    sheet.row("1(i)", "Address of property transferred/to be transferred", facts.get("property_address") or None)
    sheet.row("1(ii)", "Type of immovable property", BOUGHT.get(str(facts.get("property_type"))))
    _shares(sheet, "1(iii)", "Buyer", "price", _payers(facts, client))
    _shares(sheet, "1(iv)", "Seller", "price", _payees(payees))
    sheet.row("2", "Date of agreement", _day(facts.get("agreement_date")))
    sheet.row("3", "Date of registration (if available)", _day(facts.get("registration_date")))
    sheet.row("4", "Total Stamp Duty Value of the property", _money(facts.get("stamp_value_paise")))
    sheet.row("5", "Total sale consideration in respect of the property", _money(facts.get("consideration_paise")))
    sheet.row("6", "Payment being made in lumpsum or instalments", MODES.get(str(facts.get("mode"))))
    if facts.get("mode") in ("subsequent", "last"):
        sheet.row("6(b)", "Previous acknowledgement number", facts.get("previous_acknowledgement") or None)
    if facts.get("mode") == "last":
        sheet.row("6(c)", "Total consideration paid/credited (including payment in this instalment)", _money(sum(int(p.get("previous_paise") or 0) + int(p.get("paid_paise") or 0) for p in payees)))


def _stamp_part(facts: Mapping[str, Any], payee: Mapping[str, Any]) -> Optional[int]:
    if facts.get("stamp_value_paise") is None:
        return None
    return rule.share_of(int(facts["stamp_value_paise"]), int(facts.get("client_share_bps") or rule.WHOLE_BPS), int(payee.get("share_bps") or 0))


def _property(sheet: _Sheet, facts: Mapping[str, Any], payees, worked, client, event_on, deducted_on) -> None:
    sheet.part("Schedule B: TDS on transfer of immovable property")
    _property_head(sheet, facts, payees, client)
    for i, (p, w) in enumerate(zip(payees, worked, strict=True), 1):
        sheet.part(f"7. Transaction Details: {i}. {p.get('name')}, {p.get('pan') or 'no PAN'}")
        sheet.row("7(D)", "Proportionate amount of stamp duty value", _money(_stamp_part(facts, p)))
        sheet.row("7(E)", "Total amount paid/credited in previous instalments, if any", _money(p.get("previous_paise")))
        sheet.row("7(F)", "Amount paid/credited in present transaction", _money(p.get("paid_paise")))
        _tax_rows(sheet, p, w, {"base": "7(G)", "tax": "7(H)", "on": "7(I)", "certificate": "7(J)", "rate": "7(K)", "deducted": "7(L)"}, event_on, deducted_on)


def _contract(sheet: _Sheet, _facts: Mapping[str, Any], payees, worked, _client, event_on, deducted_on) -> None:
    for i, (p, w) in enumerate(zip(payees, worked, strict=True), 1):
        sheet.part(f"Schedule C: TDS on payment made by Individual / HUF to Contractor / Professionals: {i}")
        sheet.row("(B)", "Permanent Account Number of the Deductee", p.get("pan") or None)
        sheet.row("(C)", "Name of the Deductee", p.get("name"))
        sheet.row("(D)", "Nature of payment", CONTRACT_NATURES.get(str(p.get("nature"))))
        sheet.row("(E)", "Date of contract/agreement", _day(p.get("agreement_date")))
        sheet.row("(F)", "Aggregate payments/credit from 1st April to the end of the month of payment", _money(int(p.get("earlier_paise") or 0) + int(p.get("paid_paise") or 0)))
        sheet.row("(G)", "Amount paid/credited", _money(p.get("paid_paise")))
        sheet.row("(H)", "Date of payment/credit", _day(event_on))
        sheet.row("(I)", "Amount on which tax is liable to be deducted at source", _money(w.get("base_paise")))
        sheet.row("(J)", "Certificate Number under section 395(1), if applicable", p.get("certificate_no") or None)
        sheet.row("(K)", "Rate at which tax deducted at source", _percent(w.get("rate_bps")))
        sheet.row("(L)", "Amount of tax deducted at source", _money(w.get("tax_paise")))
        sheet.row("(M)", "Date of deduction", _day(deducted_on))


def _asset(sheet: _Sheet, facts: Mapping[str, Any], payees, worked, _client, event_on, deducted_on) -> None:
    for i, (p, w) in enumerate(zip(payees, worked, strict=True), 1):
        sheet.part(f"Schedule D: TDS on payment made by Individual/HUF on transfer of Virtual Digital Asset: {i}")
        sheet.row("", "Type of transaction", TRANSACTIONS.get(str(facts.get("transaction"))))
        sheet.row("(B)", "Permanent Account Number of the deductee", p.get("pan") or None)
        sheet.row("(C)", "Name of the Deductee", p.get("name"))
        sheet.row("(D)", "Date of Transfer of VDA", _day(p.get("transfer_date")))
        sheet.row("(E)", "Total value of Consideration", _money(p.get("total_value_paise")))
        for letter, label, key in (("(F)", "in cash", "cash_paise"), ("(G)", "in kind", "in_kind_paise"), ("(H)", "in exchange of another VDA", "exchange_paise")):
            sheet.row(letter, f"Amount paid/credited {label}", _money(p.get(key)))
        sheet.row("(I)", "Date of payment/credit", _day(event_on))
        sheet.row("(J)", "Tax paid, where payment is in kind or in exchange: amount", _money(p.get("tax_paid_paise")))
        sheet.row("(K)", "BSR code", p.get("tax_paid_bsr") or None)
        sheet.row("(L)", "Date on which tax deposited", _day(p.get("tax_paid_on")))
        sheet.row("(M)", "Challan serial number", p.get("tax_paid_serial") or None)
        sheet.row("(N)", "Amount on which tax is liable to be deducted", _money(w.get("base_paise")))
        sheet.row("(O)", "Certificate Number under section 395(1), if applicable", p.get("certificate_no") or None)
        sheet.row("(P)", "Rate at which tax to be deducted", _percent(w.get("rate_bps")))
        sheet.row("(Q)", "Amount of tax deducted at source", _money(w.get("tax_paise")))
        sheet.row("(R)", "Date of deduction", _day(deducted_on))


def _from_a_non_resident(sheet: _Sheet, facts: Mapping[str, Any], payees, worked, client, event_on, deducted_on) -> None:
    sheet.part("Schedule E: TDS on any consideration on transfer of any immovable property by a non-resident")
    _property_head(sheet, facts, payees, client)
    for i, p in enumerate(payees, 1):
        sheet.part(f"1(iv). Seller {i}: {p.get('name')}")
        for letter, label, value in (("(B)", "Permanent Account Number, if available", p.get("pan")), ("(D)", "Status", _status(p)), ("(E)", "Contact Number", p.get("phone")),
                                     ("(F)", "Email-id", p.get("email")), ("(G)", "Address in the country outside India of which the seller is a resident", p.get("address")),
                                     ("(H)", "Tax residency certificate Number", p.get("residency_certificate_no")), ("(I)", "Tax Identification Number", p.get("tax_id_abroad"))):
            sheet.row(letter, label, value or None)
    for i, (p, w) in enumerate(zip(payees, worked, strict=True), 1):
        sheet.part(f"7. Transaction Details: {i}. {p.get('name')}, {p.get('pan') or 'no PAN'}")
        sheet.row("7(iii)", "Whether the seller is opting out of the regime of section 202(1) for the tax year", {True: "Yes", False: "No"}.get(p.get("opted_out")))
        sheet.row("7(iv)", "Type of capital gains in the hands of the seller", GAINS.get(str(p.get("gains"))))
        sheet.row("7(v)", "Proportionate amount of stamp duty value", _money(_stamp_part(facts, p)))
        sheet.row("7(v)", "Total amount paid/credited in previous instalments, if any", _money(p.get("previous_paise")))
        sheet.row("7(v)", "Amount paid/credited in present transaction", _money(p.get("paid_paise")))
        _tax_rows(sheet, p, w, dict.fromkeys(("base", "tax", "on", "certificate", "rate", "deducted"), "7(v)"), event_on, deducted_on)
        sheet.row("7(v)", "Certificate Number under section 395(2), if obtained by the deductor", p.get("payer_certificate_no") or None)
        sheet.row("7(v)", "Unique acknowledgement number of the corresponding Form No. 145, if applicable", p.get("form_145_acknowledgement") or None)


def _status(payee: Mapping[str, Any]) -> Optional[str]:
    code = str(payee.get("status_code") or "")
    return f"{code} {STATUSES[code]}" if code in STATUSES else None


_SCHEDULES = {rule.RENT: _rent, rule.PROPERTY: _property, rule.CONTRACT: _contract, rule.ASSET: _asset, rule.PROPERTY_NON_RESIDENT: _from_a_non_resident}


def boxes(*, kind: str, facts: Mapping[str, Any], payees: Sequence[Mapping[str, Any]], prepared: Mapping[str, Any], client: Mapping[str, Any], event_on: date,
          deducted_on: Optional[date]) -> list[dict]:
    """The statement as the form asks for it. Nothing for a payment this statement is not for."""
    if prepared.get("refused"):
        return []
    sheet = _Sheet(rule.is_of_2025(event_on))
    _payer(sheet, kind, client, str(prepared["year"]), deducted_on or event_on)
    _SCHEDULES[kind](sheet, facts, payees, prepared["payees"], client, event_on, deducted_on)
    late = prepared.get("late") or {}
    sheet.part("Part C: Tax, Interest and Fee")
    sheet.row("", "Amount deducted", _money(prepared.get("tax_paise")))
    sheet.row("", "Interest", _money(late.get("interest_paise")))
    sheet.row("", "Fee", _money(late.get("fee_paise")))
    total = None if prepared.get("tax_paise") is None else int(prepared["tax_paise"]) + int(late.get("interest_paise") or 0) + int(late.get("fee_paise") or 0)
    sheet.row("", "Total Payments", _money(total))
    return sheet.parts
