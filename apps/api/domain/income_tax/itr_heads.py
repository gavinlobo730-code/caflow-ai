"""The heads of the return's trading account, manufacturing account and profit and loss account, and which box of each form each one is (POST-A-343).

WHAT THIS IS FOR
    Part A-P&L of ITR-3, ITR-5 and ITR-6 takes income and expenditure in about eighty boxes of their own (freight, rents, repairs, audit fee and the rest) and a chart
    of accounts carries one Schedule III caption per account, so the books could fill seven of them. The CA says once, on the account, which head it is. It is kept on
    `chart_of_accounts.itr_head` under the key below.

WHERE THE HEADS ARE FROM
    The words are the printed forms' own (G.S.R. 228(E), 229(E) and 230(E) of 30-03-2026, stored under docs/compliance/sources/income-tax) and the boxes are the
    committed schemas'. `tests/test_every_head_of_the_return_is_in_each_forms_schema.py` reads the schemas and holds that every box of the three accounts is a head here,
    a figure the form works out, or on a list that says why no account fills it. So a schema of a later year that adds or renames a box fails until somebody reads it.

WHAT IS NOT DECIDED HERE
    Which head an account is: the CA says. `suggested` offers one for the accounts of the standard chart whose name is the form's own word, and nothing uses it until it
    is saved.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.income_tax.itr_schema import LATEST_ASSESSMENT_YEAR

INCOME, EXPENSE = "income", "expense"
#: A head whose box the form takes as a gain or a loss, so an account of either type may be it.
EITHER = "either"

TRADING, MANUFACTURING, PROFIT_LOSS = "trading", "manufacturing", "profit_loss"
PART_LABELS = {TRADING: "Trading account", MANUFACTURING: "Manufacturing account", PROFIT_LOSS: "Profit and loss account"}

_ALL = ("ITR-3", "ITR-5", "ITR-6")


@dataclass(frozen=True)
class Head:
    key: str
    label: str                     # the form's words, shortened only where the form explains itself at length
    row: str                       # the row of the printed form, as ITR-3 numbers it (ITR-5 has one row more from 46 on)
    side: str
    part: str
    #: The box, from the object of its part: `{debit}` is where the form keeps the debits of the profit and loss account.
    box: str
    #: The total the form keeps over this box and its neighbours, or None for a box that stands alone.
    under: Optional[str] = None
    #: The box is a list the form takes by name and amount: (the name's key, the amount's key, the box of the list's total).
    named: Optional[tuple[str, str, str]] = None
    forms: tuple[str, ...] = _ALL
    #: Said beside the figure where the form asks for more than the account can tell.
    note: str = ""
    #: The earliest assessment year whose form has the box, where the years held do not all have it.
    since: str = ""


_T, _M, _I, _D = "TradingAccount.", "ManufacturingAccount.OpeningInventory.", "PARTA_PL.CreditsToPL.OthIncome.", "{debit}."
_OTHER_INCOME, _EMPLOYEE, _INSURANCE = _I + "TotOthIncome", _D + "EmployeeComp.TotEmployeeComp", _D + "Insurances.TotInsurances"
_INTEREST = _D + "InterestExpdrtDtls.InterestExpdr"
_REVENUE, _DIRECT = _T + "SalesGrossReceiptsTotal", _T + "DirectExpenses"
_FACTORY, _FACTORY_DIRECT = _M + "TotalFactoryOverheads", _M + "DirectExpenses"
_RATES = _D + "RatesTaxesPays.ExciseCustomsVAT.TotExciseCustomsVAT"
_NON_RESIDENT = "paid outside India, or in India to a non-resident other than a company or a foreign company"


def _to_a_non_resident_or_not(key: str, words: str, row: str, group: str) -> tuple[Head, Head]:
    total = f"{_D}{group}.Total"
    return (Head(f"{key}_to_non_residents", f"{words}, {_NON_RESIDENT}", f"{row}(i)", EXPENSE, PROFIT_LOSS, f"{_D}{group}.NonResOtherCompany", total),
            Head(key, f"{words}, to others", f"{row}(ii)", EXPENSE, PROFIT_LOSS, f"{_D}{group}.Others", total))


#: The one head that is no box. The product keeps stock as it moves, so its books hold what the goods sold had cost; the form asks for the opening stock, the purchases
#: and the closing stock that make that figure, and `books_profit_loss` works them from the stock at the two ends of the year.
COST_OF_GOODS = Head("cost_of_goods_sold", "Cost of goods sold, or the change in stock: shown as opening stock, purchases and closing stock", "5, 7 and 8",
                     EXPENSE, TRADING, "")

HEADS: tuple[Head, ...] = (
    Head("sale_of_goods", "Sale of goods", "4A(i)", INCOME, TRADING, _T + "SaleOfGoods", _REVENUE),
    Head("sale_of_services", "Sale of services", "4A(ii)", INCOME, TRADING, _T + "SaleOfServices", _REVENUE),
    Head("other_operating_revenue", "Other operating revenue, named by its nature", "4A(iii)", INCOME, TRADING, _T + "OtherOperatingRevenueDtls", _REVENUE,
         ("OperatingRevenueName", "OperatingRevenueAmt", _T + "OperatingRevenueTotal")),
    Head("gross_receipts_from_profession", "Gross receipts from profession", "4B", INCOME, TRADING, _T + "GrossRcptFromProfession"),
    COST_OF_GOODS,
    Head("purchases", "Purchases of goods sold as they were bought", "8", EXPENSE, TRADING, _T + "Purchases"),
    Head("carriage_inward", "Carriage inward", "9(i)", EXPENSE, TRADING, _T + "CarriageInward", _DIRECT),
    Head("direct_power_and_fuel", "Power and fuel, a direct expense of trading", "9(ii)", EXPENSE, TRADING, _T + "PowerAndFuel", _DIRECT),
    Head("other_direct_expense", "Other direct expense of trading, named by its nature", "9(iii)", EXPENSE, TRADING, _T + "OtherDirectExpenses", _DIRECT,
         ("NatureOfDirectExpense", "Amount", _T + "DirectExpensesTotal"), ("ITR-5",)),
    Head("other_direct_expense", "Other direct expense of trading, named by its nature", "9(iii)", EXPENSE, TRADING, _T + "OtherDirectExpenses", _DIRECT,
         ("NatureOfDirectExpense", "Amount", _T + "TotOthDirectExpenses"), ("ITR-6",)),
    # ITR-3's schema keeps the same row under another name.
    Head("other_direct_expense", "Other direct expense of trading, named by its nature", "9(iii)", EXPENSE, TRADING, _T + "OtherIncDtls", _DIRECT,
         ("NatureOfIncome", "Amount", _T + "DirectExpensesTotal"), ("ITR-3",)),
    Head("intraday_trading", "Income from intraday trading", "12b", EITHER, TRADING, _T + "IncomeIntradayTrd", forms=("ITR-3",), note="The form also asks the turnover, row 12a."),
    Head("intraday_trading", "Income from intraday trading", "12b", EITHER, TRADING, _T + "IntradayTradingIncome", forms=("ITR-5", "ITR-6"),
         note="The form also asks the turnover, row 12a."),
    Head("futures_and_options", "Income from futures and options trading", "12d", EITHER, TRADING, _T + "IncomeFutureTrd", note="The form also asks the turnover, row 12c.",
         since="2026-27"),

    Head("factory_purchases", "Purchases of material for making goods", "1B", EXPENSE, MANUFACTURING, _M + "Purchases"),
    Head("direct_wages", "Direct wages", "1C", EXPENSE, MANUFACTURING, _M + "DirectWages"),
    Head("factory_carriage_inward", "Carriage inward, of material for making goods", "1D(i)", EXPENSE, MANUFACTURING, _M + "CarriageInward", _FACTORY_DIRECT),
    Head("factory_direct_power", "Power and fuel, a direct expense of making goods", "1D(ii)", EXPENSE, MANUFACTURING, _M + "PowerAndFuel", _FACTORY_DIRECT),
    Head("factory_other_direct", "Other direct expenses of making goods", "1D(iii)", EXPENSE, MANUFACTURING, _M + "OthDirectExpenses", _FACTORY_DIRECT),
    Head("indirect_wages", "Indirect wages", "1E(i)", EXPENSE, MANUFACTURING, _M + "IndirectWages", _FACTORY),
    Head("factory_rent_and_rates", "Factory rent and rates", "1E(ii)", EXPENSE, MANUFACTURING, _M + "FactoryRentAndRates", _FACTORY),
    Head("factory_insurance", "Factory insurance", "1E(iii)", EXPENSE, MANUFACTURING, _M + "FactoryInsurance", _FACTORY),
    Head("factory_fuel_and_power", "Factory fuel and power, an overhead", "1E(iv)", EXPENSE, MANUFACTURING, _M + "FactoryFuelAndPower", _FACTORY),
    Head("factory_general_expenses", "Factory general expenses", "1E(v)", EXPENSE, MANUFACTURING, _M + "FactoryGeneralExpenses", _FACTORY),
    Head("factory_depreciation", "Depreciation of factory machinery", "1E(vi)", EXPENSE, MANUFACTURING, _M + "DeprctnOfFactoryMachinery", _FACTORY),

    Head("rent_income", "Rent", "14(i)", INCOME, PROFIT_LOSS, _I + "RentInc", _OTHER_INCOME),
    Head("commission_income", "Commission", "14(ii)", INCOME, PROFIT_LOSS, _I + "Comissions", _OTHER_INCOME),
    Head("dividend_income", "Dividend income", "14(iii)", INCOME, PROFIT_LOSS, _I + "Dividends", _OTHER_INCOME),
    Head("interest_income", "Interest income", "14(iv)", INCOME, PROFIT_LOSS, _I + "InterestInc", _OTHER_INCOME),
    Head("profit_on_sale_of_fixed_assets", "Profit on sale of fixed assets", "14(v)", INCOME, PROFIT_LOSS, _I + "ProfitOnSaleFixedAsset", _OTHER_INCOME),
    Head("profit_on_securities_charged_to_stt", "Profit on sale of investments that are securities chargeable to Securities Transaction Tax", "14(vi)", INCOME, PROFIT_LOSS,
         _I + "ProfitOnInvChrSTT", _OTHER_INCOME),
    Head("profit_on_other_investments", "Profit on sale of other investments", "14(vii)", INCOME, PROFIT_LOSS, _I + "ProfitOnOthInv", _OTHER_INCOME),
    Head("exchange_fluctuation", "Gain or loss on foreign exchange fluctuation (section 43AA)", "14(viii)", EITHER, PROFIT_LOSS, _I + "ProfitOnCurrFluct", _OTHER_INCOME),
    Head("inventory_made_a_capital_asset", "Profit on conversion of inventory into a capital asset (section 28(via))", "14(ix)", INCOME, PROFIT_LOSS,
         _I + "ProfitOnCnvInvntryToCapAsst", _OTHER_INCOME),
    Head("agricultural_income", "Agricultural income", "14(x)", INCOME, PROFIT_LOSS, _I + "ProfitOnAgriIncome", _OTHER_INCOME),
    Head("other_income_by_nature", "Any other income, named by its nature", "14(xi)", INCOME, PROFIT_LOSS, _I + "OtherIncDtls", _OTHER_INCOME,
         ("NatureOfIncome", "Amount", _I + "MiscOthIncome")),

    Head("freight_outward", "Freight outward", "16", EXPENSE, PROFIT_LOSS, _D + "Freight"),
    Head("stores_and_spares", "Consumption of stores and spare parts", "17", EXPENSE, PROFIT_LOSS, _D + "ConsumptionOfStores"),
    Head("power_and_fuel", "Power and fuel", "18", EXPENSE, PROFIT_LOSS, _D + "PowerFuel"),
    Head("rents", "Rents", "19", EXPENSE, PROFIT_LOSS, _D + "RentExpdr"),
    Head("repairs_to_building", "Repairs to building", "20", EXPENSE, PROFIT_LOSS, _D + "RepairsBldg"),
    Head("repairs_to_machinery", "Repairs to machinery", "21", EXPENSE, PROFIT_LOSS, _D + "RepairMach"),
    Head("salaries_and_wages", "Salaries and wages", "22(i)", EXPENSE, PROFIT_LOSS, _D + "EmployeeComp.SalsWages", _EMPLOYEE),
    Head("bonus", "Bonus", "22(ii)", EXPENSE, PROFIT_LOSS, _D + "EmployeeComp.Bonus", _EMPLOYEE),
    Head("medical_reimbursement", "Reimbursement of medical expenses", "22(iii)", EXPENSE, PROFIT_LOSS, _D + "EmployeeComp.MedExpReimb", _EMPLOYEE),
    Head("leave_encashment", "Leave encashment", "22(iv)", EXPENSE, PROFIT_LOSS, _D + "EmployeeComp.LeaveEncash", _EMPLOYEE),
    Head("leave_travel", "Leave travel benefits", "22(v)", EXPENSE, PROFIT_LOSS, _D + "EmployeeComp.LeaveTravelBenft", _EMPLOYEE),
    Head("superannuation_fund", "Contribution to approved superannuation fund", "22(vi)", EXPENSE, PROFIT_LOSS, _D + "EmployeeComp.ContToSuperAnnFund", _EMPLOYEE),
    Head("provident_fund", "Contribution to recognised provident fund", "22(vii)", EXPENSE, PROFIT_LOSS, _D + "EmployeeComp.ContToPF", _EMPLOYEE),
    Head("gratuity_fund", "Contribution to recognised gratuity fund", "22(viii)", EXPENSE, PROFIT_LOSS, _D + "EmployeeComp.ContToGratFund", _EMPLOYEE),
    Head("other_fund", "Contribution to any other fund", "22(ix)", EXPENSE, PROFIT_LOSS, _D + "EmployeeComp.ContToOthFund", _EMPLOYEE),
    Head("other_employee_benefit", "Any other benefit to employees", "22(x)", EXPENSE, PROFIT_LOSS, _D + "EmployeeComp.OthEmpBenftExpdr", _EMPLOYEE),
    Head("medical_insurance", "Medical insurance", "23(i)", EXPENSE, PROFIT_LOSS, _D + "Insurances.MedInsur", _INSURANCE),
    Head("life_insurance", "Life insurance", "23(ii)", EXPENSE, PROFIT_LOSS, _D + "Insurances.LifeInsur", _INSURANCE),
    Head("keyman_insurance", "Keyman's insurance", "23(iii)", EXPENSE, PROFIT_LOSS, _D + "Insurances.KeyManInsur", _INSURANCE),
    Head("other_insurance", "Other insurance, including factory, office, car and goods", "23(iv)", EXPENSE, PROFIT_LOSS, _D + "Insurances.OthInsur", _INSURANCE),
    Head("staff_welfare", "Workmen and staff welfare expenses", "24", EXPENSE, PROFIT_LOSS, _D + "StaffWelfareExp"),
    Head("entertainment", "Entertainment", "25", EXPENSE, PROFIT_LOSS, _D + "Entertainment"),
    Head("hospitality", "Hospitality", "26", EXPENSE, PROFIT_LOSS, _D + "Hospitality"),
    Head("conference", "Conference", "27", EXPENSE, PROFIT_LOSS, _D + "Conference"),
    Head("sales_promotion", "Sales promotion including publicity (other than advertisement)", "28", EXPENSE, PROFIT_LOSS, _D + "SalePromoExp"),
    Head("advertisement", "Advertisement", "29", EXPENSE, PROFIT_LOSS, _D + "Advertisement"),
    *_to_a_non_resident_or_not("commission", "Commission", "30", "CommissionExpdrDtls"),
    *_to_a_non_resident_or_not("royalty", "Royalty", "31", "RoyalityDtls"),
    *_to_a_non_resident_or_not("professional_fees", "Professional or consultancy fees, or fee for technical services", "32", "ProfessionalConstDtls"),
    Head("hotel_boarding_lodging", "Hotel, boarding and lodging", "33", EXPENSE, PROFIT_LOSS, _D + "HotelBoardLodge"),
    Head("travelling", "Travelling expenses other than on foreign travelling", "34", EXPENSE, PROFIT_LOSS, _D + "TravelExp"),
    Head("foreign_travelling", "Foreign travelling expenses", "35", EXPENSE, PROFIT_LOSS, _D + "ForeignTravelExp"),
    Head("conveyance", "Conveyance expenses", "36", EXPENSE, PROFIT_LOSS, _D + "ConveyanceExp"),
    Head("telephone", "Telephone expenses", "37", EXPENSE, PROFIT_LOSS, _D + "TelephoneExp"),
    Head("guest_house", "Guest house expenses", "38", EXPENSE, PROFIT_LOSS, _D + "GuestHouseExp"),
    Head("club", "Club expenses", "39", EXPENSE, PROFIT_LOSS, _D + "ClubExp"),
    Head("festival_celebration", "Festival celebration expenses", "40", EXPENSE, PROFIT_LOSS, _D + "FestivalCelebExp"),
    Head("scholarship", "Scholarship", "41", EXPENSE, PROFIT_LOSS, _D + "Scholarship"),
    Head("gift", "Gift", "42", EXPENSE, PROFIT_LOSS, _D + "Gift"),
    Head("donation", "Donation", "43", EXPENSE, PROFIT_LOSS, _D + "Donation"),
    Head("cess", "Cess, paid or payable to Government", "44(iv)", EXPENSE, PROFIT_LOSS, _D + "RatesTaxesPays.ExciseCustomsVAT.Cess", _RATES),
    Head("other_rates_and_taxes", "Any other rate, tax, duty or cess including STT and CTT (not tax on income, and not GST)", "44(ix)", EXPENSE, PROFIT_LOSS,
         _D + "RatesTaxesPays.ExciseCustomsVAT.OthDutyTaxCess", _RATES),
    Head("audit_fee", "Audit fee", "45", EXPENSE, PROFIT_LOSS, _D + "AuditFee"),
    Head("remuneration_to_partners", "Salary or remuneration paid to partners of the firm", "46 of ITR-5", EXPENSE, PROFIT_LOSS, _D + "SalRemuneration", forms=("ITR-5",)),
    Head("other_expense_by_nature", "Other expense, named by its nature", "46", EXPENSE, PROFIT_LOSS, _D + "OtherExpensesDtls", None,
         ("ExpenseNature", "Amount", _D + "OtherExpenses")),
    Head("bad_debts", "Bad debts", "47", EXPENSE, PROFIT_LOSS, _D + "BadDebtDtls.BadDebt",
         note=("The form takes each debt of Rs. 1 lakh or more by the debtor's PAN or Aadhaar number, or their name and address, and the rest in one figure. An account "
               "does not say which debts.")),
    Head("provision_for_bad_debts", "Provision for bad and doubtful debts", "48", EXPENSE, PROFIT_LOSS, _D + "ProvForBadDoubtDebt"),
    Head("other_provisions", "Other provisions", "49", EXPENSE, PROFIT_LOSS, _D + "OthProvisionsExpdr"),
    Head("interest_to_non_residents", f"Interest, {_NON_RESIDENT}", "51(i)", EXPENSE, PROFIT_LOSS, _D + "InterestExpdrtDtls.NonResOtherCompany", _INTEREST),
    Head("interest", "Interest, to others", "51(ii)", EXPENSE, PROFIT_LOSS, _D + "InterestExpdrtDtls.Others", _INTEREST),
    Head("depreciation", "Depreciation and amortisation", "52", EXPENSE, PROFIT_LOSS, _D + "DepreciationAmort"),
)
KEYS: frozenset[str] = frozenset(h.key for h in HEADS)

#: What the statement lines that are tax on income are: worked by the form's own rows 54 and 55, so no account under them takes a head.
_TAX_LINES = ("current_tax", "deferred_tax")


def debits_of(form: str) -> str:
    """Where a form keeps the debits of its profit and loss account: ITR-3 flat, ITR-5 and ITR-6 one object down."""
    return "PARTA_PL.DebitsToPL" if form == "ITR-3" else "PARTA_PL.DebitsToPL.DebitPlAcnt"


def box_of(head: Head, form: str) -> str:
    return head.box.replace("{debit}", debits_of(form))


def list_total_of(head: Head, form: str) -> Optional[str]:
    return head.named and head.named[2].replace("{debit}", debits_of(form))


def total_of(head: Head, form: str) -> Optional[str]:
    return head.under and head.under.replace("{debit}", debits_of(form))


def head_for(key: Optional[str], form: str, assessment_year: str = LATEST_ASSESSMENT_YEAR) -> Optional[Head]:
    """The head as one form of one year has it, or None where nothing is recorded or that form has no such box."""
    return next((h for h in HEADS if h.key == key and form in h.forms and h.since <= assessment_year), None)


def choices() -> list[dict]:
    """What a screen offers, once each, in the form's own order."""
    seen: dict[str, dict] = {}
    for h in HEADS:
        row = seen.setdefault(h.key, {"key": h.key, "label": h.label, "row": h.row, "side": h.side, "part": h.part, "part_label": PART_LABELS[h.part], "forms": []})
        row["forms"] = sorted({*row["forms"], *h.forms})
    return list(seen.values())


def problem(key: str, account_type: Optional[str], line: Optional[str] = None) -> Optional[str]:
    """Why an account cannot be this head, in words, or None."""
    found = next((h for h in HEADS if h.key == key), None)
    if found is None:
        return "That is not a head of the income-tax return. Choose one from the list."
    kind = str(account_type or "").strip().lower()
    side = INCOME if kind in ("income", "revenue") else EXPENSE if kind == "expense" else None
    if side is None:
        return "Only an income or an expense account goes in the profit and loss account of the return."
    if line in _TAX_LINES:
        return "This account is tax on income. The return has rows of its own for it, so it takes no head."
    if found.side not in (side, EITHER):
        return f"{found.label} is {'income' if found.side == INCOME else 'an expense'} on the return, and this is {'an income' if side == INCOME else 'an expense'} account."
    return None


#: The standard chart's own ledgers whose key or name IS a head. An account that could be two (Sales Revenue is goods or services; Travel & Conveyance is two boxes; the
#: funds an employer pays into are three) is offered none.
_BY_KEY = {"cogs": "cost_of_goods_sold", "purchases": "purchases", "bad_debts": "bad_debts", "fx_realized": "exchange_fluctuation", "fx_unrealized": "exchange_fluctuation",
           "asset_disposal_profit": "profit_on_sale_of_fixed_assets", "asset_disposal_loss": "other_expense_by_nature", "stock_written_off": "other_expense_by_nature",
           "asset_value_loss": "other_expense_by_nature", "asset_value_loss_reversed": "other_income_by_nature",
           "discount_allowed": "other_expense_by_nature", "discount_received": "other_income_by_nature", "other_income": "other_income_by_nature",
           "general_expenses": "other_expense_by_nature", "payroll_salaries_expense": "salaries_and_wages", "depreciation_expense": "depreciation"}
_BY_NAME = {"audit fees": "audit_fee", "audit fee": "audit_fee", "interest income": "interest_income", "office rent": "rents", "rent": "rents", "rent expense": "rents",
            "staff welfare": "staff_welfare", "electricity & utilities": "power_and_fuel", "electricity": "power_and_fuel", "advertisement": "advertisement", "advertising": "advertisement",
            "bonus": "bonus", "carriage inward": "carriage_inward", "freight outward": "freight_outward", "carriage outward": "freight_outward", "donation": "donation",
            "donations": "donation", "telephone expenses": "telephone", "conveyance": "conveyance", "conveyance expenses": "conveyance", "salaries": "salaries_and_wages",
            "salaries and wages": "salaries_and_wages", "purchases": "purchases", "bad debts": "bad_debts", "dividend income": "dividend_income", "rent received": "rent_income",
            "commission received": "commission_income", "commission paid": "commission", "office supplies & stationery": "other_expense_by_nature",
            "printing & stationery": "other_expense_by_nature", "printing and stationery": "other_expense_by_nature", "software subscriptions": "other_expense_by_nature"}


def suggested(account_type: Optional[str], name: Optional[str], system_key: Optional[str], line: Optional[str] = None) -> Optional[str]:
    """The head an account's own name says it is, for the CA to accept, or None. Never used until it is saved."""
    key = _BY_KEY.get(str(system_key or "")) or _BY_NAME.get(" ".join(str(name or "").lower().split()))
    return key if key and problem(key, account_type, line) is None else None
