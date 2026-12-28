"""Schedule HP, one row for each house, from the house-property worksheet (POST-B-128).

WHAT THE ROW ASKS THAT THE WORKSHEET DOES NOT SAY IN THOSE WORDS

    The printed form takes the WHOLE house down to its annual value (items a to e) and only then the owner's part of it ("f Annual
    value of the property owned (own percentage share x 1e)"). The worksheet takes every figure at the owner's share from the
    start. So items a to e are worked here by the worksheet's own rule on the whole house, and f to k are the owner's. The
    interest at item h is the owner's own loan in both.

    Item a less item b is the annual value before tax. Where the rent received settled that value, a is the rent and b is what
    could not be realised; where the expected rent settled it, a is that ("lettable value") and nothing is taken off it, because
    section 23(1)(a) had no rent in it to be unrealised.

    A FORM WITH NO LINE FOR THE SHARE TAKES THE CLIENT'S SHARE THROUGHOUT. ITR-7's row goes from the annual value straight to the
    30%, and its validation rule 181 wants 30% of that annual value; the ITR-1 and ITR-4 of a year with one house ask no share.

WHAT IS LEFT FOR A PERSON

    The form asks for the address, who owns the house, each co-owner, each tenant and each loan. The worksheet holds none of
    them, so they are listed and never guessed. A builder's unsold house in its two nil years is given no type: the form offers
    let out, self-occupied and deemed let out, the validation rules want a rent above nil for the last two, and neither says
    which such a house is.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to the Income Tax Portal
"""
from __future__ import annotations

from dataclasses import replace
from typing import Optional

from domain.income_tax import house_property as hp
from domain.income_tax.schedule_rows import Block, Schedule, no_layout_for, part_of, rupees
from domain.money_sentence import rupee_whole_text

#: Where each form keeps its houses: a schedule of its own, or inside the income details of ITR-1 and ITR-4.
_ROOTS = ("ScheduleHP", "ITR1_IncomeDeductions", "IncomeDeductions")

#: The use on the worksheet, as the form's own code for it. ITR-5, ITR-6 and ITR-7 write let out as "Y", the rest as "L".
_TYPE_CODES: dict[str, dict[str, str]] = {
    hp.USE_LET_OUT: {"L": "Let out", "Y": "Let out"},
    hp.USE_DEEMED_LET_OUT: {"D": "Deemed let out"},
    hp.USE_SELF_OCCUPIED: {"S": "Self-occupied"},
}
#: The uses whose income is under another head altogether.
_NOT_THIS_SCHEDULE = {
    hp.USE_LET_WITH_FURNITURE: "is let with furniture in one letting, so its income goes in the schedule for other sources and it has no row here",
    hp.USE_OWN_BUSINESS: "is used for the client's own business, so it has no annual value and no row here",
}
_WITH_AN_ANNUAL_VALUE = (hp.USE_LET_OUT, hp.USE_DEEMED_LET_OUT, hp.USE_STOCK_IN_TRADE)
#: A row and the worksheet are each rounded, so a rupee or two between them is the rounding and not a difference.
_ROUNDING_RUPEES = 2


def _above_the_annual_value(p: hp.Property, share_bps: int, fy: str, use_new_regime: bool) -> tuple[int, int, int]:
    """Items a, b and c of the row in paise, at this share of the house."""
    if p.use not in _WITH_AN_ANNUAL_VALUE:
        return 0, 0, 0
    r = hp.compute([replace(p, share_bps=share_bps)], fy=fy, use_new_regime=use_new_regime).properties[0]
    rent = hp.at_share(p.rent_receivable_paise, share_bps)
    unrealised = hp.at_share(p.unrealised_rent_paise, share_bps) if p.unrealised_rent_rule_4_met is True else 0
    if unrealised and r.gross_annual_value_paise == rent - unrealised:   # the rent settled the value
        return rent, unrealised, r.municipal_tax_paise
    return r.gross_annual_value_paise, 0, r.municipal_tax_paise


def _figures(sheet: Schedule, block: Block, at: Optional[str], p: hp.Property, r: hp.PropertyResult, *, fy: str, use_new_regime: bool) -> int:
    """Items a to k of the printed row, each box the schema has. The income, in whole rupees."""
    asks_the_share = bool(at and sheet.leaf(f"{at}.AnnualOfPropOwned"))
    if not asks_the_share and p.share_bps != 10_000:
        block.says.append("This form has no line that takes the client's share of the annual value, so every figure here is already at that share.")
    a, b, c = (rupees(x) for x in _above_the_annual_value(p, 10_000 if asks_the_share else p.share_bps, fy, use_new_regime))
    annual = max(0, a - (b + c))
    owned = part_of(annual, p.share_bps) if asks_the_share else annual
    thirty = part_of(owned, hp.STANDARD_DEDUCTION_BPS)
    interest = rupees(r.interest_allowed_paise)
    late = rupees(r.recovered_rent_paise - r.recovered_rent_deduction_paise)
    income = owned - (thirty + interest) + late
    for label, names, amount in (
        ("Gross rent received or receivable, or lettable value", ("AnnualLetableValue", "GrossRentReceived"), a),
        ("Rent which cannot be realised", "RentNotRealized", b),
        ("Tax paid to local authorities", ("LocalTaxes", "TaxPaidlocalAuth"), c),
        ("Total of the two above", "TotalUnrealizedAndTax", b + c),
        ("Annual value", ("BalanceALV", "AnnualValue"), annual),
        ("Annual value of the share owned", "AnnualOfPropOwned", owned),
        ("30% of the annual value", ("ThirtyPercentOfBalance", "StandardDeduction", "AnnualValue30Percent"), thirty),
        ("Interest payable on borrowed capital", ("IntOnBorwCap", "InterestPayable"), interest),
        ("Total of the 30% and the interest", "TotalDeduct", thirty + interest),
        ("Arrears and unrealised rent received in the year, less 30%", "ArrearsUnrealizedRentRcvd", late),
        ("Income from this house", ("IncomeOfHP", "TotalIncomeOfHP"), income),
    ):
        sheet.put(block, at, label, names, amount)
    return income


def _row(sheet: Schedule, p: hp.Property, r: hp.PropertyResult, *, at: Optional[str], figures: Optional[str], fy: str, use_new_regime: bool) -> int:
    """One house. `at` is where the row's own facts are and `figures` where its amounts are: ITR-2 keeps the two apart."""
    block = sheet.block(p.name)
    if not sheet.word(block, at, "Type of house", ("ifLetOut", "TypeOfHP"), _TYPE_CODES.get(p.use, {})):
        block.says.append(
            "The form offers let out, self-occupied and deemed let out, and which of them this house is has not been settled here. Choose it in the "
            "Department's utility."
            if p.use in (hp.USE_STOCK_IN_TRADE, hp.USE_NO_LONGER_OWNED) else
            "This form offers no type for a house used this way. Check that it is the client's form.")
    if p.share_bps != 10_000:
        sheet.word(block, at, "Is the house co-owned?", "PropCoOwnedFlg", {"YES": "Yes"})
    else:
        sheet.word(block, at, "Is the house co-owned?", "PropCoOwnedFlg", {"NO": "No"})
    sheet.share(block, at, "The client's share", ("AsseseeShareProperty", "AssessePercentShareProp"), p.share_bps)
    income = _figures(sheet, block, figures, p, r, fy=fy, use_new_regime=use_new_regime)
    if r.interest_disallowed_paise:
        block.says.append(f"{rupee_whole_text(r.interest_disallowed_paise)} of the interest is not allowed, and is not in the interest box.")
    if abs(income - rupees(r.income_paise)) > _ROUNDING_RUPEES:
        block.says.append(
            f"The row comes to {rupee_whole_text(income * 100)} and the worksheet to {rupee_whole_text(r.income_paise)}. Check the house's figures "
            "before keying it.")
    return income


def _still_to_key(sheet: Schedule, at: Optional[str], rows: list[hp.Property]) -> list[str]:
    """What the row asks that nothing here holds, asked of the schema so ITR-1's short row is not given ITR-3's questions."""
    def has(name: str) -> bool:
        return bool(at and sheet.leaf(f"{at}.{name}"))

    asked = [("the address", has("AddressDetailWithZipCode")), ("who owns the house (self, minor, spouse, others)", has("PropertyOwner")),
             ("each co-owner's name, PAN or Aadhaar number and share", has("CoOwners[]") and any(p.share_bps != 10_000 for p in rows)),
             ("each tenant's name, with the PAN or TAN where tax was deducted from the rent",
              has("TenantDetails[]") and any(p.use == hp.USE_LET_OUT for p in rows)),
             ("each loan behind the interest: the lender, the account, the day and the amounts",
              has("Rentdetails.Section24B") and any(p.interest_paise for p in rows))]
    return [words for words, yes in asked if yes]


def schedule(form: str, assessment_year: str, properties: list[hp.Property], *, fy: str, use_new_regime: bool,
             computed_head_paise: Optional[int] = None) -> Optional[dict]:
    """The rows, or None where the client's worksheet holds no house."""
    if not properties:
        return None
    if (unknown := no_layout_for(form, assessment_year, "House property")) is not None:
        return unknown
    sheet = Schedule(form, assessment_year, "House property", _ROOTS)
    if sheet.root is None:
        sheet.says.append(f"{form} has no schedule for houses, and the worksheet holds {len(properties)}. Check that it is the client's form.")
        return sheet.to_dict()
    result = hp.compute(properties, fy=fy, use_new_regime=use_new_regime)
    rows_at = sheet.under("PropertyDetails[]")   # None on the ITR-1 and ITR-4 of the years that take one house, whose boxes are not in a row
    at = rows_at or sheet.root
    figures = sheet.under("PropertyDetails[].Rentdetails") or at
    pairs = list(zip(properties, result.properties, strict=True))
    rows = [(p, r) for p, r in pairs if p.use not in _NOT_THIS_SCHEDULE or r.recovered_rent_paise]
    sheet.says.extend(f"{p.name} {_NOT_THIS_SCHEDULE[p.use]}." for p, r in pairs if p.use in _NOT_THIS_SCHEDULE and not r.recovered_rent_paise)
    if rows_at is None and len(rows) > 1:
        sheet.says.append(f"{form} of this year takes one house and the worksheet holds {len(rows)}, so none is placed. Check that it is the client's form.")
        return sheet.to_dict()
    total = sum(_row(sheet, p, r, at=at, figures=figures, fy=fy, use_new_regime=use_new_regime) for p, r in rows)
    if rows and rows_at is not None:
        last = sheet.block("All the houses")
        sheet.put(last, sheet.root, "Income chargeable under the head House property", "TotalIncomeChargeableUnHP", total)
        last.says.append("Income passed through by a business trust or an investment fund is a line of its own above this one and is not held here.")
    if computed_head_paise is not None and rows and abs(max(0, total) - rupees(computed_head_paise)) > _ROUNDING_RUPEES * len(rows):
        sheet.says.append(
            f"The worksheet's houses come to {rupee_whole_text(total * 100)} and the pinned computation carries {rupee_whole_text(computed_head_paise)} "
            "for the head. One of them was changed after the other: settle which is right before keying.")
    sheet.to_key = _still_to_key(sheet, at, [p for p, _ in rows])
    return sheet.to_dict()

