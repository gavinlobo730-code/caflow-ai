"""Schedule CG, Schedule 112A and Schedule VDA, from the capital-gains register (POST-B-128).

THE THREE SCHEDULES ASK FOR THE SAME SALE IN DIFFERENT WAYS

    Land and buildings take a row for each asset. Listed shares held long take a row of Schedule 112A for each share bought by
    31-01-2018 and one consolidated row for the rest. Crypto takes a row of Schedule VDA for each transfer. Everything else is one
    figure for each KIND of asset in Schedule CG, so there the register's rows are added up and the block says which it added.

WHICH KIND A SALE IS comes from the engine that taxed it (`capital_gains_engine.compute_register_entry`), never from a second
reading of the dates: a gain the engine took at 12.5% and this sheet put under short-term would be two answers to one question.

THE COST IS THE ONE THE GAIN WAS TAKEN ON

    With indexation for a transfer before 23-07-2024 that section 48 indexed; the deemed cost of section 55(2)(ac) for a share bought
    before 01-02-2018; the price paid otherwise. From 23-07-2024 the indexed cost of land and buildings is a comparison only (the
    second proviso to section 112(1)(a)), and the form keeps it in boxes of its own.

THE YEAR WITH TWO RATES (AY 2025-26) has two sets of these boxes, for a transfer before 23-07-2024 and after it, in most groups. The
schema names the earlier set `..._BE`. In the other years the one set takes every sale.

WHAT THE REGISTER DOES NOT HOLD, AND THE SHEET SAYS

    The value for stamp duty, the buyers, the ISIN and the number of shares, the fair market value of an
    unlisted share, and the year an improvement was made. A sale with an improvement therefore gets no indexed comparison: the
    improvement would have to be indexed from a year nobody recorded.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to the Income Tax Portal
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from domain.income_tax.capital_gains_engine import (
    FINANCE_NO2_ACT_2024, SECTION_112_INDEXED, CapitalGainsResult, section_48_gain_paise)
from domain.income_tax.schedule_rows import Block, Schedule, no_layout_for, part_of, rupees
from domain.money_sentence import rupee_whole_text

LAND_SHORT, LAND_LONG = "land_short", "land_long"
EQUITY_SHORT, EQUITY_LONG = "equity_short", "equity_long"
LISTED_LONG, OTHER_SHORT, OTHER_LONG = "listed_long", "other_short", "other_long"
CRYPTO = "crypto"

_EQUITY = ("equity", "equity_shares", "mutual_funds")
_LONG_KINDS = (LAND_LONG, EQUITY_LONG, LISTED_LONG, OTHER_LONG)
#: s.55(2)(ac): the deemed cost is for a share acquired before this day.
_GRANDFATHERED_BEFORE = date(2018, 2, 1)
#: The printed form's items eiA and eiB: 1e at 12.5%, and 1ea at 20%.
_FLAT_BPS, _INDEXED_BPS = 1_250, 2_000
_BUYERS = "each buyer's name, PAN or Aadhaar number, share and amount, with the property's address"


@dataclass(frozen=True)
class Exempted:
    """One claim under section 54, 54B, 54EC or 54F that the working allowed."""
    section: str
    amount_paise: int
    new_asset: str = ""
    cost_paise: int = 0
    acquired_on: Optional[date] = None
    deposit_paise: int = 0
    deposited_on: Optional[date] = None


@dataclass(frozen=True)
class Sale:
    """One row of the register with the working the engine gave it."""
    name: str
    asset_type: str
    bought: date
    sold: date
    price_paise: int
    paid_paise: int
    improvement_paise: int
    working: CapitalGainsResult
    is_listed: Optional[bool] = None
    is_zero_coupon: Optional[bool] = None
    fmv_31_01_2018_paise: Optional[int] = None
    exempted: tuple[Exempted, ...] = field(default=())

    @property
    def before_the_change(self) -> bool:
        return self.sold < FINANCE_NO2_ACT_2024

    @property
    def gain_paise(self) -> int:
        return section_48_gain_paise(self.working, self.sold)

    @property
    def is_indexed(self) -> bool:
        """Whether the gain was taken on the indexed cost. A listed asset whose 10% without indexation was the lower tax was not."""
        w = self.working
        if not self.before_the_change or kind_of(self) == LISTED_LONG:
            return False
        return w.section_ref == SECTION_112_INDEXED or w.tax_with_indexation_paise is not None

    @property
    def cost_paise(self) -> int:
        """The cost of acquisition the gain was taken on."""
        if self.is_indexed:
            return self.working.indexed_cost_paise - self.working.indexed_improvement_paise
        return self.working.cost_of_acquisition_paise or self.paid_paise

    @property
    def expense_paise(self) -> int:
        """What selling it cost, as the gain was taken on it."""
        return self.working.transfer_expense_paise or 0

    @property
    def improvement_deducted_paise(self) -> int:
        """The improvements as the gain was taken on them: indexed from the year each was made where the cost was."""
        return self.working.indexed_improvement_paise if self.is_indexed else self.improvement_paise


def kind_of(sale: Sale) -> str:
    """Which part of the form the sale belongs to, on the facts the engine taxed it on."""
    long = sale.working.is_long_term
    if sale.asset_type == "vda":
        return CRYPTO
    if sale.asset_type == "property":
        return LAND_LONG if long else LAND_SHORT
    if sale.asset_type in _EQUITY:
        return EQUITY_LONG if long else EQUITY_SHORT
    if not long:
        return OTHER_SHORT
    plain, indexed = sale.working.tax_without_indexation_paise, sale.working.tax_with_indexation_paise
    if _is_listed(sale) and sale.before_the_change and plain is not None and indexed is not None:
        # The proviso to s.112(1): the lower of 10% without indexation and 20% with it. Where the second is lower, the proviso was not used.
        return LISTED_LONG if plain <= indexed else OTHER_LONG
    return LISTED_LONG if _is_listed(sale) else OTHER_LONG


def _is_listed(sale: Sale) -> bool:
    """A listed security other than a unit, or a notified zero coupon bond: the words of the proviso to section 112(1)."""
    return (sale.is_listed is True or sale.is_zero_coupon is True) and sale.asset_type not in ("debt_mf", "unlisted")


# ── what a set of boxes is filled from ───────────────────────────────────────

@dataclass
class _Sum:
    """Sales added up for one set of boxes, in whole rupees."""
    sales: list[Sale]

    @property
    def price(self) -> int:
        return sum(rupees(s.price_paise) for s in self.sales)

    @property
    def cost(self) -> int:
        return sum(rupees(s.cost_paise) for s in self.sales)

    @property
    def improvement(self) -> int:
        return sum(rupees(s.improvement_deducted_paise) for s in self.sales)

    @property
    def expense(self) -> int:
        return sum(rupees(s.expense_paise) for s in self.sales)

    @property
    def exempt(self) -> int:
        return sum(rupees(e.amount_paise) for s in self.sales for e in s.exempted)


def _names(sales: list[Sale]) -> str:
    shown = ", ".join(s.name for s in sales[:4])
    return shown if len(sales) <= 4 else f"{shown} and {len(sales) - 4} more"


def _exemption_boxes(sheet: Schedule, block: Block, at: Optional[str], sales: list[Sale], *single: str) -> int:
    """The deduction under the section 54 family: a row a section where the form lists them, one box where it does not."""
    by_section: dict[str, int] = {}
    for sale in sales:
        for e in sale.exempted:
            by_section[e.section] = by_section.get(e.section, 0) + rupees(e.amount_paise)
    total = sum(by_section.values())
    rows = f"{at}.ExemptionOrDednUs54.ExemptionOrDednUs54Dtls[]"
    if at and sheet.leaf(rows):
        for section, amount in by_section.items():
            if not sheet.word(block, rows, "Deduction claimed under", "ExemptionSecCode", {section: f"Section {section}"}):
                block.says.append(f"This part of the form does not take a deduction under section {section}. Check the claim of {rupee_whole_text(amount * 100)}.")
                continue
            sheet.put(block, rows, f"Deduction under section {section}", "ExemptionAmount", amount)
        sheet.put(block, f"{at}.ExemptionOrDednUs54", "Total deduction", "ExemptionGrandTotal", total)
    elif total and not (single and sheet.put(block, at, "Deduction claimed", single, total)):
        block.says.append(f"This part of the form has no box for the deduction of {rupee_whole_text(total * 100)} claimed. Check the claim.")
    return total


def _section_48(sheet: Schedule, block: Block, at: Optional[str], added: _Sum, *, price_boxes: tuple[tuple[str, tuple[str, ...]], ...]) -> int:
    """The price, the deductions of section 48 and the balance, as every part of the form lays them out. The balance."""
    for label, names in price_boxes:
        sheet.put(block, at, label, names, added.price)
    indexed = " with indexation" if any(s.is_indexed for s in added.sales) else ""
    sheet.put(block, at, f"Cost of acquisition{indexed}", ("DeductSec48.AquisitCost", "AquisitCost"), added.cost)
    sheet.put(block, at, "Cost of improvement", ("DeductSec48.ImproveCost", "ImproveCost"), added.improvement)
    sheet.put(block, at, "Expenditure on the transfer", ("DeductSec48.ExpOnTrans", "ExpOnTrans"), added.expense)
    deducted = added.cost + added.improvement + added.expense
    sheet.put(block, at, "Total deductions", ("DeductSec48.TotalDedn", "TotalDedn"), deducted)
    balance = added.price - deducted
    sheet.put(block, at, "Balance", ("BalanceCG", "Balance"), balance)
    return balance


# ── land and buildings ───────────────────────────────────────────────────────

def _land_costs(sheet: Schedule, block: Block, at: Optional[str], sale: Sale) -> int:
    """The deductions of one asset, in the row's own boxes. What they come to."""
    paid, cost, selling = rupees(sale.paid_paise), rupees(sale.cost_paise), rupees(sale.expense_paise)
    improved, deducted = rupees(sale.improvement_paise), rupees(sale.improvement_deducted_paise)
    sheet.put(block, at, "Cost of acquisition without indexation", "AquisitCost", paid if sale.is_indexed else cost)
    if sale.is_indexed:
        sheet.put(block, at, "Cost of acquisition with indexation", "AquisitCostIndex", cost)
    sheet.put(block, at, "Cost of improvement without indexation",
              ("ImproveCost", "CostOfImprovements.TotalImprovecost", "CostOfImprovements.ImproveCost"), improved)
    _improvements_by_year(sheet, block, at, sale)
    sheet.put(block, at, "Expenditure on the transfer", "ExpOnTrans", selling)
    sheet.put(block, at, "Total deductions", "TotalDedn", cost + deducted + selling)
    return cost + deducted + selling


def _improvements_by_year(sheet: Schedule, block: Block, at: Optional[str], sale: Sale) -> None:
    """The form's table of improvements, where it has one and the year of each is known."""
    rows = f"{at}.CostOfImprovements.CostOfImprovementsDtls[]"
    made = [i for i in sale.working.improvements if i[1]]
    if not at or not made or not sheet.leaf(rows) or any(year is None for year, _, _ in made):
        return
    for year, spent, _ in made:
        sheet.word(block, rows, "Year of the improvement", "ImproveDate", {str(year): str(year)})
        sheet.put(block, rows, f"Cost of the improvement of {year}", "ImproveCost", rupees(spent))
    sheet.put(block, at, "Improvements with indexation", "CostOfImprovements.TotalindexImprovecost", sum(rupees(i) for _, _, i in made))


def _second_proviso(sheet: Schedule, block: Block, at: Optional[str], sale: Sale, exempt: int, gain: int) -> int:
    """Items biia, biva, 1ca, 1ea, eiA, eiB and eii: 12.5% of the gain against 20% of the indexed one, for land bought before
    23-07-2024 and sold from it by a resident individual or HUF. What is ignored of the tax."""
    if not sale.working.indexed_cost_is_known:
        block.says.append("The comparison with 20% on the indexed cost is not filled. It does not change the tax, but it needs the year each improvement was made "
                          "and the Cost Inflation Index of the year of sale, and one of them is not recorded.")
        return 0
    indexed_improvement = rupees(sale.working.indexed_improvement_paise)
    indexed_cost = rupees(sale.working.indexed_cost_paise - sale.working.indexed_improvement_paise)
    deducted = indexed_cost + indexed_improvement + rupees(sale.expense_paise)
    balance = max(0, rupees(sale.price_paise) - deducted)
    indexed_gain = max(0, balance - exempt)
    flat, on_index = part_of(max(0, gain), _FLAT_BPS), part_of(indexed_gain, _INDEXED_BPS)
    ignored = max(0, flat - on_index)
    for label, names, amount in (
        ("Cost of acquisition with indexation (for the comparison)", "AquisitCostIndex", indexed_cost),
        ("Total deductions with indexation (for the comparison)", "TotalDednForEiB", deducted),
        ("Balance with indexation (for the comparison)", "BalanceForEiB", balance),
        ("Gain with indexation (for the comparison)", ("LTCGonImmvblPrprtyBE", "CapgainonAssets_1ea"), indexed_gain),
        ("Tax at 12.5% of the gain", "TaxSec1121aiiB", flat),
        ("Tax at 20% of the gain with indexation", "TaxSec1121a", on_index),
        ("Tax to be ignored (the first less the second)", "ExcessAmtSec1121a", ignored),
    ):
        sheet.put(block, at, label, names, amount)
    return ignored


def _land_row(sheet: Schedule, sale: Sale, *, long: bool, individual_or_huf: Optional[bool]) -> tuple[int, int]:
    """One asset. Its gain, and the tax its comparison ignores."""
    at = sheet.under("LongTermCapGain23.SaleofLandBuild.SaleofLandBuildDtls[]", "LongTermCapGain.SaleofLandBuild.SaleofLandBuildDtls[]") if long else \
        sheet.under("ShortTermCapGainFor23.SaleofLandBuild.SaleofLandBuildDtls[]", "ShortTermCapGain.SaleofLandBuild.SaleofLandBuildDtls[]")
    block = sheet.block(f"{sale.name}: land or building held {'long' if long else 'short'} term")
    sheet.day(block, at, "Date of purchase", "DateofPurchase", sale.bought)
    sheet.day(block, at, "Date of sale", "DateofSale", sale.sold)
    price = rupees(sale.price_paise)
    sheet.put(block, at, "Full value of consideration", "FullConsideration", price)
    sheet.put(block, at, "Full value for section 50C", "FullConsideration50C", price)
    block.says.append("The value for stamp duty is not on the register. Where it is more than 110% of the price, it is the full value for section 50C: "
                      "correct the sale value on the register first, and the figures here follow.")
    balance = price - _land_costs(sheet, block, at, sale)
    sheet.put(block, at, "Balance", "Balance", balance)
    exempt = _exemption_boxes(sheet, block, at, [sale], "DeductionUs54B")
    gain = balance - exempt
    sheet.put(block, at, "Gain on this asset", ("LTCGonImmvblPrprty", "STCGonImmvblPrprty", "CapgainonAssets"), gain)
    compared = long and individual_or_huf is True and not sale.before_the_change and sale.bought < FINANCE_NO2_ACT_2024
    if not compared or not at or sheet.leaf(f"{at}.TaxSec1121a") is None:
        return gain, 0
    return gain, _second_proviso(sheet, block, at, sale, exempt, gain)


def _all_the_land(sheet: Schedule, gains: list[tuple[Sale, int, int]]) -> None:
    at = sheet.under("LongTermCapGain23.SaleofLandBuild", "LongTermCapGain.SaleofLandBuild")
    if not gains or not at:
        return
    block = sheet.block("All land and buildings held long term")
    sheet.put(block, at, "Gain on transfers before 23 July 2024", "TotalLTCGImmblPrprtyBE", sum(g for s, g, _ in gains if s.before_the_change))
    sheet.put(block, at, "Gain on transfers from 23 July 2024", "TotalLTCGImmblPrprtyAE", sum(g for s, g, _ in gains if not s.before_the_change))
    sheet.put(block, at, "Total gain", "TotalLTCGImmblPrprty", sum(g for _, g, _ in gains))
    if any(e for _, _, e in gains):
        sheet.put(block, at, "Total tax to be ignored", "TotalExcessTax", sum(e for _, _, e in gains))
    if not block.boxes:
        sheet.blocks.remove(block)


# ── the kinds that are one figure ────────────────────────────────────────────

_PRICE = (("Full value of consideration", ("FullConsideration",)),)
#: kind -> (what it is, where its boxes are for a transfer the year's one set takes, where the earlier set is in the year with two).
_KINDS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    EQUITY_SHORT: ("Listed shares and equity funds held short term (section 111A)",
                   ("ShortTermCapGainFor23.EquityMFonSTT[].EquityMFonSTTDtls", "ShortTermCapGain.EquityMFonSTT[].EquityMFonSTTDtls"),
                   ("ShortTermCapGainFor23.EquityMFonSTT[].EquityMFonSTTDtls_BE", "ShortTermCapGain.EquityMFonSTT[].EquityMFonSTTDtls_BE")),
    OTHER_SHORT: ("Other assets held short term", ("ShortTermCapGainFor23.SaleOnOtherAssets", "ShortTermCapGain.SaleOnOtherAssets"), ()),
    LISTED_LONG: ("Listed securities other than units, and zero coupon bonds, held long term",
                  ("LongTermCapGain23.Proviso112Applicable[].Proviso112Applicabledtls", "LongTermCapGain.Proviso112Applicable.Proviso112Applicabledtls"),
                  ("LongTermCapGain23.Proviso112Applicable[].Proviso112Applicabledtls_BE", "LongTermCapGain.Proviso112Applicable.Proviso112Applicabledtls_BE")),
    OTHER_LONG: ("Other assets held long term",
                 ("LongTermCapGain23.SaleofAssetNADtls.SaleofAssetNA", "LongTermCapGain.SaleofAssetNADtls.SaleofAssetNA",
                  "LongTermCapGain23.SaleofAssetNA", "LongTermCapGain.SaleofAssetNA"),
                 ("LongTermCapGain23.SaleofAssetNADtls.SaleofAssetNA_BE", "LongTermCapGain.SaleofAssetNADtls.SaleofAssetNA_BE")),
}
_SECTION_CODES = {EQUITY_SHORT: ("MFSectionCode", {"1A": "Section 111A"}), LISTED_LONG: ("Proviso112SectionCode", {"22": "Listed securities or zero coupon bonds"})}


def _one_set(sheet: Schedule, kind: str, sales: list[Sale], at: Optional[str], when: str) -> None:
    """One set of boxes for sales of one kind."""
    block = sheet.block(f"{_KINDS[kind][0]}{when}")
    block.says.append(f"{'One sale' if len(sales) == 1 else f'{len(sales)} sales added together'}: {_names(sales)}.")
    if kind in _SECTION_CODES and at:
        name, codes = _SECTION_CODES[kind]
        sheet.word(block, at.rsplit(".", 1)[0], "What they are", name, codes)
    added = _Sum(sales)
    price_boxes = _PRICE
    if kind in (OTHER_SHORT, OTHER_LONG):
        unquoted = [s for s in sales if s.asset_type == "unlisted"]
        for label, name, of in (("Full value received for unquoted shares", "FullValueConsdRecvUnqshr", unquoted),
                                ("Full value for unquoted shares under section 50CA", "FullValueConsdSec50CA", unquoted),
                                ("Full value of the other assets", "FullValueConsdOthUnqshr", [s for s in sales if s.asset_type != "unlisted"])):
            sheet.put(block, at, label, name, _Sum(of).price)
        if unquoted:
            block.says.append("The fair market value of the unquoted shares is not on the register. Where it is more than the price, section 50CA takes it as "
                              "the full value.")
        price_boxes = (("Total full value", ("FullConsideration",)),)
    balance = _section_48(sheet, block, at, added, price_boxes=price_boxes)
    exempt = _exemption_boxes(sheet, block, at, sales, "DeductionUs54F")
    sheet.put(block, at, "Gain", "CapgainonAssets", balance - exempt)
    if not at:
        block.says.append(f"{sheet.form} has no boxes for this kind of sale. Check that it is the client's form.")


def _two_taxes_not_placed(sheet: Schedule, by_kind: dict[str, list[Sale]]) -> dict[str, list[Sale]]:
    """AY 2025-26 only: listed securities sold before 23-07-2024 have one set of boxes that works BOTH taxes of the proviso to section
    112(1) and takes the lower, with two costs and two gains in it. The schema does not say which is the indexed one, and that
    year's printed form has not been read, so they are named with their figures and not placed. What is left, by kind."""
    at = sheet.under("LongTermCapGain23.Proviso112Applicable[].Proviso112Applicabledtls_BE", "LongTermCapGain.Proviso112Applicable.Proviso112Applicabledtls_BE")
    if at is None:
        return by_kind
    asked = {id(s) for k in (LISTED_LONG, OTHER_LONG) for s in by_kind.get(k) or [] if s.before_the_change and _is_listed(s)}
    for sale in [s for k in (LISTED_LONG, OTHER_LONG) for s in by_kind.get(k) or [] if id(s) in asked]:
        block = sheet.block(f"{sale.name}: listed security or zero coupon bond held long term, sold before 23 July 2024")
        block.says.append(
            f"Not placed. This part of the form works the tax both ways, at 20% with indexation and at 10% without, and the form does not say in its file "
            f"layout which cost goes in which box. Sold for {rupee_whole_text(sale.price_paise)}; cost {rupee_whole_text(sale.paid_paise)}, or "
            f"{rupee_whole_text(sale.working.indexed_cost_paise)} with indexation (a bond has none); selling it cost {rupee_whole_text(sale.expense_paise)}. Key it in the Department's utility.")
    return {k: [s for s in v if id(s) not in asked] for k, v in by_kind.items()}


def _kinds_as_one_figure(sheet: Schedule, by_kind: dict[str, list[Sale]]) -> None:
    by_kind = _two_taxes_not_placed(sheet, by_kind)
    for kind, (_, now, before) in _KINDS.items():
        sales = by_kind.get(kind) or []
        earlier_at = sheet.under(*before) if before else None
        if earlier_at is None:
            if sales:
                _one_set(sheet, kind, sales, sheet.under(*now), "")
            continue
        for these, at, when in (([s for s in sales if s.before_the_change], earlier_at, ", sold before 23 July 2024"),
                                ([s for s in sales if not s.before_the_change], sheet.under(*now), ", sold from 23 July 2024")):
            if these:
                _one_set(sheet, kind, these, at, when)


# ── the deductions claimed, item D ───────────────────────────────────────────

def _claims(sheet: Schedule, sales: list[Sale]) -> None:
    for sale in sales:
        for e in sale.exempted:
            at = sheet.under(f"DeducClaimInfo.DeducClaimDtlsUs{e.section}[]")
            block = sheet.block(f"{sale.name}: deduction under section {e.section}" + (f", {e.new_asset}" if e.new_asset else ""))
            if not at:
                block.says.append(f"{sheet.form} has no table for a deduction under section {e.section}. Check the claim.")
                continue
            sheet.day(block, at, "Date of transfer of the asset sold", "DateofTransfer", sale.sold)
            sheet.put(block, at, "Cost of the new asset", ("CostofNewResHouse", "CostofNewAgriLand", "AmtInvested"), rupees(e.cost_paise))
            sheet.day(block, at, "Date it was bought or invested in", ("DateofPurchase", "DateofInvestment"), e.acquired_on)
            if e.deposit_paise:
                sheet.put(block, at, "Put in the Capital Gains Accounts Scheme", "AmtDeposited", rupees(e.deposit_paise))
                sheet.day(block, at, "Date it was put there", "DepositDate", e.deposited_on)
                block.says.append("The account number and IFSC of the scheme account are not held here.")
            sheet.put(block, at, "Deduction claimed", "AmtDeducted", rupees(e.amount_paise))


# ── Schedule 112A ────────────────────────────────────────────────────────────

def _share_row(sheet: Schedule, block: Block, sales: list[Sale], *, before_2018: bool) -> int:
    """One row of Schedule 112A. The balance, column 14."""
    at = sheet.under("Schedule112ADtls[]")
    sheet.word(block, at, "Bought on or before 31 January 2018?", "ShareOnOrBefore",
               {"BE": "On or before"} if before_2018 else {"AE": "After"})
    sheet.word(block, at, "Sold before 23 July 2024?", "ShareTransferredOnOrBefore",
               {"BE": "Before"} if sales[0].before_the_change else {"AE": "On or after"})
    price = _Sum(sales).price
    paid = sum(rupees(s.paid_paise) for s in sales)
    not_valued = before_2018 and any(s.fmv_31_01_2018_paise is None for s in sales)
    market = sum(rupees(s.fmv_31_01_2018_paise or 0) for s in sales) if before_2018 else 0
    lower = min(price, market)
    cost, selling = max(paid, lower), _Sum(sales).expense
    for label, names, amount in (
        ("Full value of consideration", "TotSaleValue", price),
        ("Cost of acquisition without indexation (the higher of the next two)", "CostAcqWithoutIndx", cost),
        ("Cost of acquisition paid", "AcquisitionCost", paid),
        ("Lower of the full value and the value on 31 January 2018", ("LTCGBeforelowerB1B2", "LTCGBeforelower6and11"), lower),
        ("Fair market value on 31 January 2018", "TotFairMktValueCapAst", market),
        ("Expenditure on the transfer", "ExpExclCnctTransfer", selling),
        ("Total deductions", "TotalDeductions", cost + selling),
        ("Balance", "Balance", price - cost - selling),
    ):
        if not_valued and "31 January 2018" in label:
            continue
        sheet.put(block, at, label, names, amount)
    return price - cost - selling


def _schedule_112a(form: str, assessment_year: str, sales: list[Sale]) -> tuple[Optional[Schedule], dict[bool, int]]:
    """A row a share for one bought by 31-01-2018, one consolidated row for the rest. The balances by whether sold before 23-07-2024."""
    balances = {True: 0, False: 0}
    if not sales:
        return None, balances
    sheet = Schedule(form, assessment_year, "Schedule 112A: listed shares and equity funds held long term", ("Schedule112A",))
    old = [s for s in sales if s.bought < _GRANDFATHERED_BEFORE]
    for s in old:
        block = sheet.block(s.name)
        if s.fmv_31_01_2018_paise is None:
            block.says.append("Its value on 31 January 2018 is not on the register. It does not change the gain, because the shares were sold for no more than was "
                              "paid, but the form asks for it: key it in.")
        balances[s.before_the_change] += _share_row(sheet, block, [s], before_2018=True)
    splits = sheet.under("Schedule112ADtls[].ShareTransferredOnOrBefore") is not None
    rest = [s for s in sales if s.bought >= _GRANDFATHERED_BEFORE]
    groups = [[s for s in rest if s.before_the_change], [s for s in rest if not s.before_the_change]] if splits else [rest]
    for these in groups:
        if these:
            block = sheet.block("Consolidated: bought after 31 January 2018")
            block.says.append(f"{'One sale' if len(these) == 1 else f'{len(these)} sales added together'}: {_names(these)}.")
            balances[these[0].before_the_change] += _share_row(sheet, block, these, before_2018=False)
    if sheet.root is None:
        sheet.blocks = []
        sheet.says.append(f"{form} has no Schedule 112A: its total goes straight into the capital gains schedule.")
        return sheet, balances
    total = sheet.block("Totals")
    sheet.put(total, sheet.root, "Balance of the shares sold before 23 July 2024", "Balance112ABE", balances[True])
    sheet.put(total, sheet.root, "Balance of the shares sold from 23 July 2024", "Balance112AAE", balances[False])
    sheet.put(total, sheet.root, "Total balance", ("TotalBalance112A", "Balance112A"), sum(balances.values()))
    if old:
        sheet.to_key.append("for each share bought by 31 January 2018: its ISIN, its name, the number sold, the price of one and the value of one on that day")
    return sheet, balances


def _shares_in_schedule_cg(sheet: Schedule, sales: list[Sale], balances: dict[bool, int]) -> None:
    """The part of Schedule CG that carries Schedule 112A's total."""
    at = sheet.under("LongTermCapGain23.SaleOfEquityShareUs112A", "LongTermCapGain.SaleOfEquityShareUs112A")
    block = sheet.block("Listed shares and equity funds held long term (section 112A)")
    exempt = {when: _Sum([s for s in sales if s.before_the_change is when]).exempt for when in (True, False)}
    for when, suffix, words in ((True, "BE", "sold before 23 July 2024"), (False, "AE", "sold from 23 July 2024")):
        sheet.put(block, at, f"Gain of Schedule 112A, {words}", f"BalanceCGTransfer{suffix}", balances[when])
        sheet.put(block, at, f"Deduction claimed, {words}", f"DeductionUs54F{suffix}", exempt[when])
        sheet.put(block, at, f"Gain after it, {words}", f"CapgainonAssetsTransfer{suffix}", balances[when] - exempt[when])
    total, off = sum(balances.values()), sum(exempt.values())
    sheet.put(block, at, "Gain of Schedule 112A", "BalanceCG", total)
    if off and not sheet.put(block, at, "Deduction claimed", "DeductionUs54F", off):
        block.says.append(f"This part of the form has no box for the deduction of {rupee_whole_text(off * 100)} claimed. Check the claim.")
    sheet.put(block, at, "Gain after the deduction", ("CapgainonAssets", "SaleOfEquityShareUs112AAmt"), total - off)


# ── Schedule VDA ─────────────────────────────────────────────────────────────

def _schedule_vda(form: str, assessment_year: str, sales: list[Sale]) -> tuple[Optional[Schedule], int]:
    if not sales:
        return None, 0
    sheet = Schedule(form, assessment_year, "Schedule VDA: crypto and other virtual digital assets", ("ScheduleVDA",))
    if sheet.root is None:
        sheet.says.append(f"{form} has no schedule for crypto, and the register holds {len(sales)} sales. Check that it is the client's form.")
        return sheet, 0
    at, total = sheet.under("ScheduleVDADtls[]"), 0
    for s in sales:
        block = sheet.block(s.name)
        cost, price = rupees(s.cost_paise), rupees(s.price_paise)
        sheet.day(block, at, "Date of acquisition", "DateofAcquisition", s.bought)
        sheet.day(block, at, "Date of transfer", "DateofTransfer", s.sold)
        sheet.word(block, at, "Head it is taxed under", "HeadUndIncTaxed", {"CG": "Capital gain"})
        sheet.put(block, at, "Cost of acquisition", "AcquisitionCost", cost)
        sheet.put(block, at, "Consideration received", "ConsidReceived", price)
        sheet.put(block, at, "Income from the transfer", "IncomeFromVDA", max(0, price - cost))
        if price < cost:
            block.says.append(f"A loss of {rupee_whole_text((cost - price) * 100)}. The box takes nothing below nil, and no loss on a crypto asset is set off "
                              "(section 115BBH(2)(b)).")
        total += max(0, price - cost)
    sheet.put(sheet.block("Total"), sheet.root, "Total of the incomes above nil", "TotIncCapGain", total)
    return sheet, total


# ── the whole of it ──────────────────────────────────────────────────────────

def _against_the_computation(sheet: Schedule, by_kind: dict[str, list[Sale]], heads: dict[str, int]) -> None:
    """The register's gains beside the figures the computation was given. A loss is nil on the computation's head, as on the form's."""
    for words, kinds, key in (("short-term", (LAND_SHORT, EQUITY_SHORT, OTHER_SHORT), "capital_gains_short_term"),
                              ("long-term", _LONG_KINDS, "capital_gains_long_term")):
        carried = heads.get(key)
        rows = [s for k in kinds for s in by_kind.get(k) or []]
        if carried is None or not (rows or carried):
            continue
        register = sum(s.gain_paise - sum(e.amount_paise for e in s.exempted) for s in rows)
        if abs(max(0, rupees(register)) - rupees(carried)) > 2 * max(1, len(rows)):
            sheet.says.append(
                f"The register's {words} gains come to {rupee_whole_text(register)} after what was exempted, and the pinned computation carries "
                f"{rupee_whole_text(carried)}. Settle which is right before keying.")


def schedules(form: str, assessment_year: str, sales: list[Sale], *, individual_or_huf: Optional[bool] = None,
              heads: Optional[dict[str, int]] = None) -> list[dict]:
    """Schedule CG and the two schedules beside it, or nothing where neither the register nor the computation has a gain."""
    heads = heads or {}
    if not sales and not any(heads.get(k) for k in ("capital_gains_short_term", "capital_gains_long_term")):
        return []
    if (unknown := no_layout_for(form, assessment_year, "Capital gains")) is not None:
        return [unknown]
    by_kind: dict[str, list[Sale]] = {}
    for sale in sorted(sales, key=lambda s: (s.sold, s.name)):
        by_kind.setdefault(kind_of(sale), []).append(sale)
    sheet = Schedule(form, assessment_year, "Capital gains", ("ScheduleCGFor23", "ScheduleCG"))
    _against_the_computation(sheet, by_kind, heads)
    if sheet.root is None:
        sheet.says.append(f"{form} has no capital gains schedule. Check that it is the client's form.")
        return [sheet.to_dict()]
    for sale in by_kind.get(LAND_SHORT) or []:
        _land_row(sheet, sale, long=False, individual_or_huf=individual_or_huf)
    _all_the_land(sheet, [(s, *_land_row(sheet, s, long=True, individual_or_huf=individual_or_huf)) for s in by_kind.get(LAND_LONG) or []])
    _kinds_as_one_figure(sheet, by_kind)
    shares, balances = _schedule_112a(form, assessment_year, by_kind.get(EQUITY_LONG) or [])
    if shares is not None:
        _shares_in_schedule_cg(sheet, by_kind[EQUITY_LONG], balances)
    crypto, crypto_total = _schedule_vda(form, assessment_year, by_kind.get(CRYPTO) or [])
    if crypto is not None:
        sheet.put(sheet.block("Crypto and other virtual digital assets"), sheet.root, "Income from Schedule VDA", "IncmFromVDATrnsf", crypto_total)
    _claims(sheet, sales)
    if by_kind.get(LAND_SHORT) or by_kind.get(LAND_LONG):
        sheet.to_key.append(_BUYERS)
    if sales:
        sheet.to_key.append("the schedule's own totals, the set-off of losses inside it and the gains by quarter, once every row is in")
    return [s.to_dict() for s in (sheet, shares, crypto) if s is not None]
