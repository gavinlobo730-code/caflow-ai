"""The control accounts the posting kernel finds by key: one vocabulary, and which standard-chart row carries each key (POST-B-174).

`chart_of_accounts.system_account_key` (migration 092) is how the posting kernel finds the receivable, payable, bank, GST, stock and
sales ledgers whatever a CA has renamed them to: `services/phase2_journal_service._find_account(pattern, system_key=...)` asks the key
first and the name pattern only for a chart nobody has keyed. Until POST-B-174 a firm onboarded through the product got no key on any
of these (the standard chart seeded only the payroll keys), so every posting fell back to the name, and a renamed "Trade Receivables"
stopped every sale. This module names, for each key the kernel asks, the account the standard chart seeds and the pattern the kernel
searches an unkeyed chart with (the posting's own, unchanged). The seed stamps the key on that row for a new firm, and migration 827
stamps it on an existing firm's row where exactly one firm-level active account is the answer, the rule migration 640 used for the
payroll ledgers, so no firm is moved onto a different account. `tests/test_control_accounts_carry_a_key.py` holds the migration's list
equal to this one and the patterns equal to the kernel's own calls.

WHAT CAME AFTER (POST-B-174, migration 950): every other ledger the kernel still looked for by its name alone is here too (purchases,
depreciation, the asset ledgers, opening balance equity, the single GST output ledger, TDS payable, cash and the rest), so renaming
"Purchases" no longer stops every bill. The bank's key is asked only of an ASSET account, because "%Bank%" also matches "Bank Charges".
The choice between two accounts is `domain/accounting/ledger_choice.py`'s: never a guess, and a CA settles it by saying on the chart of
accounts what a ledger is for (`services/control_ledger_service.py`).

OUTPUT GST STAYS ONE LEDGER ON THE STANDARD CHART, unlike input credit (POST-B-176): what is paid to the government leaves the bank as one
amount, and one ledger takes it back whole. A firm that keeps one for each head says so on the chart of accounts, or names them so ("GST
Output - CGST"), and each head then goes to its own; a head with none goes to the ledger that takes all three, never to another head's.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional

from domain.fixed_assets.asset_ledger import OWN_ACCUMULATED_PATTERN, SHARED_ACCUMULATED_PATTERN


@dataclass(frozen=True)
class ControlLedger:
    key: str            # chart_of_accounts.system_account_key
    name: str           # the canonical name on the standard chart (services/coa_seed_service.STANDARD_COA)
    code: str           # its code on the standard chart
    pattern: str        # the ILIKE pattern the kernel searches an unkeyed chart with; "" where only the key is asked
    account_type: str   # the only account type that may carry the key
    what: str           # what the account is for, in a person's words
    also: tuple[str, ...] = ()   # another type it may honestly be kept as (accumulated depreciation as a liability)
    never: tuple[str, ...] = ()  # words, in small letters, that say a name matching the pattern is another ledger's
    tallys_name: str = ""  # what Tally calls it: a client's own ledger of exactly this name is the one, before the firm's shared ledger
    falls_to: str = ""  # the key of the ledger that takes this one's postings on a chart that keeps none for it


AR = ControlLedger("ar", "Trade Receivables", "1201", "%Trade Receivable%", "Asset", "what customers owe")
AP = ControlLedger("ap", "Trade Payables", "2001", "%Trade Payable%", "Liability", "what is owed to suppliers")
BANK = ControlLedger("bank", "Bank Account", "1101", "%Bank%", "Asset", "the bank account money is received into and paid from")
GST_INPUT = ControlLedger("gst_input", "GST Input Tax Credit", "1301", "%GST Input%", "Asset", "GST input tax credit", never=("cgst", "sgst", "igst"))
# One ledger per head (POST-B-176), seeded for a new firm beside the one above, which then takes only what records no head. Found by
# `phase2_journal_service.gst_input_ledger`, by key alone: no name pattern may lead a purchase to a ledger the GST tie-out does not count.
GST_INPUT_CGST = ControlLedger("gst_input_cgst", "Input CGST", "1303", "", "Asset", "CGST input credit", falls_to="gst_input")
GST_INPUT_SGST = ControlLedger("gst_input_sgst", "Input SGST", "1304", "", "Asset", "SGST input credit", falls_to="gst_input")
GST_INPUT_IGST = ControlLedger("gst_input_igst", "Input IGST", "1305", "", "Asset", "IGST input credit", falls_to="gst_input")
CESS_INPUT = ControlLedger("gst_cess_input", "Compensation Cess Input Credit", "1302", "%Compensation Cess Input%", "Asset",
                           "compensation cess input credit")
CESS_OUTPUT = ControlLedger("gst_cess_output", "Compensation Cess Payable", "2010", "%Compensation Cess Payable%", "Liability",
                            "compensation cess payable")
TDS_RECEIVABLE = ControlLedger("tds_receivable", "TDS Receivable", "1401", "%TDS Receivable%", "Asset",
                               "tax customers deducted, claimable against the client's own tax")
INVENTORY = ControlLedger("inventory", "Inventory", "1202", "%Inventor%", "Asset", "stock in hand")
COGS = ControlLedger("cogs", "Cost of Goods Sold", "5000", "%Cost of Goods Sold%", "Expense", "the cost of goods sold")
REVENUE = ControlLedger("revenue", "Sales Revenue", "4001", "%Sales%", "Revenue", "sales", never=("return",))
ROUND_OFF = ControlLedger("round_off", "Round Off", "5015", "%Round Off%", "Expense", "the rounding of an invoice total")

# ---- Found by name alone until migration 950 ------------------------------------------------------------------------------------------
GST_OUTPUT = ControlLedger("gst_output", "GST Output Tax Payable", "2002", "%GST Output%", "Liability", "output GST owed to the government",
                           never=("cgst", "sgst", "igst"))
GST_OUTPUT_CGST = ControlLedger("gst_cgst", "Output CGST", "", "%Output%CGST%", "Liability", "CGST owed on sales", falls_to="gst_output")
GST_OUTPUT_SGST = ControlLedger("gst_sgst", "Output SGST", "", "%Output%SGST%", "Liability", "SGST owed on sales", falls_to="gst_output")
GST_OUTPUT_IGST = ControlLedger("gst_igst", "Output IGST", "", "%Output%IGST%", "Liability", "IGST owed on sales", falls_to="gst_output")
TDS_PAYABLE = ControlLedger("tds_payable", "TDS Payable", "2003", "%TDS Payable%", "Liability",
                            "tax deducted from suppliers and not yet deposited", never=("salary",))
CASH = ControlLedger("cash", "Cash in Hand", "1001", "%Cash in Hand%", "Asset", "cash in hand", tallys_name="Cash")
OPENING_EQUITY = ControlLedger("opening_balance_equity", "Opening Balance Equity", "3004", "%Opening Balance Equity%", "Equity",
                               "the other side of an opening balance")
PURCHASES = ControlLedger("purchases", "Purchases", "5001", "%Purchase%", "Expense", "purchases", never=("return",), falls_to="general_expenses")
GENERAL_EXPENSES = ControlLedger("general_expenses", "General Expenses", "5006", "%Expense%", "Expense",
                                 "expenses with no ledger of their own")
DEPRECIATION = ControlLedger("depreciation_expense", "Depreciation Expense", "5003", "%Depreciation Expense%", "Expense", "depreciation charged")
BANK_CHARGES = ControlLedger("bank_charges", "Bank Charges", "5005", "%Bank Charge%", "Expense", "bank charges")
BAD_DEBTS = ControlLedger("bad_debts", "Bad Debts", "5401", "%Bad Debts%", "Expense", "money a customer will not pay")
DISCOUNT_ALLOWED = ControlLedger("discount_allowed", "Discount Allowed", "5411", "%Discount Allowed%", "Expense", "discount given at settlement")
DISCOUNT_RECEIVED = ControlLedger("discount_received", "Discount Received", "4111", "%Discount Received%", "Revenue",
                                  "discount a supplier gave at settlement")
# Stock lost or damaged went to whatever ledger was called a loss, which on the standard chart is Loss on Asset Disposal: the loss on
# selling a machine. It has a ledger of its own now (migration 950 adds it where a chart has none).
STOCK_WRITTEN_OFF = ControlLedger("stock_written_off", "Stock Write-offs", "5421", "%Write%off%", "Expense", "stock lost or damaged",
                                  falls_to="general_expenses")
STOCK_WRITTEN_DOWN = ControlLedger("stock_written_down", "Stock Write-downs", "", "%Write%down%", "Expense",
                                   "stock written down to what it will fetch", falls_to="stock_written_off")
OTHER_INCOME = ControlLedger("other_income", "Other Income", "4102", "%Other Income%", "Revenue", "other income")
STOCK_SURPLUS = ControlLedger("stock_surplus", "Miscellaneous Income", "", "%Miscellaneous Income%", "Revenue", "stock found on a count",
                              falls_to="other_income")
ASSET_PROFIT = ControlLedger("asset_disposal_profit", "Profit on Asset Disposal", "4901", "%Profit on Asset Disposal%", "Revenue",
                             "profit on selling a fixed asset")
ASSET_LOSS = ControlLedger("asset_disposal_loss", "Loss on Asset Disposal", "5901", "%Loss on Asset Disposal%", "Expense",
                           "loss on selling a fixed asset")
_NOT_A_COST = ("depreciation", "amortis")
ASSET_PLANT = ControlLedger("asset_plant", "Plant & Machinery", "1501", "%Plant & Machinery%", "Asset", "plant and machinery", never=_NOT_A_COST)
ASSET_FURNITURE = ControlLedger("asset_furniture", "Furniture & Fixtures", "1502", "%Furniture & Fixtures%", "Asset", "furniture and fixtures", never=_NOT_A_COST)
ASSET_COMPUTERS = ControlLedger("asset_computers", "Computers & Software", "1503", "%Computers & Software%", "Asset", "computers and IT equipment", never=_NOT_A_COST)
ASSET_VEHICLES = ControlLedger("asset_vehicles", "Vehicles", "1504", "%Vehicles%", "Asset", "vehicles", never=_NOT_A_COST)
ASSET_BUILDING = ControlLedger("asset_building", "Land & Building", "1505", "%Land & Building%", "Asset", "land and buildings", never=_NOT_A_COST)
ASSET_INTANGIBLE = ControlLedger("asset_intangible", "Intangible Assets", "1506", "%Intangible Assets%", "Asset", "intangible assets", never=_NOT_A_COST)
ASSET_OFFICE = ControlLedger("asset_office", "Office Equipment", "1508", "%Office Equipment%", "Asset", "office equipment", never=_NOT_A_COST)
CWIP = ControlLedger("cwip", "Capital Work-in-Progress", "1507", "%Capital Work-in-Progress%", "Asset", "assets under construction")
ACCUMULATED_DEPRECIATION = ControlLedger("accumulated_depreciation", "Accumulated Depreciation", "1590", SHARED_ACCUMULATED_PATTERN, "Asset",
                                         "depreciation charged so far", also=("Liability",))
ACCUMULATED_AMORTISATION = ControlLedger("accumulated_amortisation", "Accumulated Amortisation", "1591", OWN_ACCUMULATED_PATTERN, "Asset",
                                         "amortisation of intangible assets charged so far", also=("Liability",))
# Migration 149 gave these two to the firms there were then, and nothing gave them to a firm that came after it, so its first receipt in
# another currency at another rate was refused. On the standard chart now, and migration 950 adds them where they are missing.
FX_REALISED = ControlLedger("fx_realized", "Foreign Exchange Gain/Loss (Realized)", "9910", "%Foreign Exchange%", "Expense",
                            "exchange gain or loss on settlement")
FX_UNREALISED = ControlLedger("fx_unrealized", "Foreign Exchange Gain/Loss (Unrealized)", "9920", "%Foreign Exchange%", "Expense",
                              "exchange gain or loss on the year-end rate")

# Goods that have come and are not billed (POST-B-210, migration 985): the stock side and the owed side of a period end's entry, which the next day's takes back.
# Asked by key alone, and not the stock ledger itself: that one is held equal to the stock ledger's own rows, which know nothing of goods no bill has costed.
GOODS_BILL_AWAITED = ControlLedger("goods_bill_awaited", "Goods Received, Bill Awaited", "1203", "", "Asset", "stock received whose bill has not come")
GOODS_NOT_INVOICED = ControlLedger("goods_not_invoiced", "Goods Received Not Invoiced", "2015", "", "Liability", "what is owed for goods received and not billed")
GOODS_ACCRUAL: tuple[ControlLedger, ...] = (GOODS_BILL_AWAITED, GOODS_NOT_INVOICED)

# A fixed asset revalued or impaired (POST-B-222, migration 1002). What is written off for an impairment is kept with the asset's depreciation (AS 10 para 81(d)), so it
# has no ledger of its own here. RETAINED_EARNINGS is where a surplus goes once it is realised (AS 10 para 44).
REVALUATION_RESERVE = ControlLedger("revaluation_reserve", "Revaluation Reserve", "3005", "%Revaluation Reserve%", "Equity", "surplus on revaluing fixed assets")
ASSET_VALUE_LOSS = ControlLedger("asset_value_loss", "Impairment & Revaluation Loss on Assets", "5902", "%Impairment%Loss on Assets%", "Expense",
                                 "fixed assets written down to what can be recovered, or to a lower fair value", never=("reversed",))
ASSET_VALUE_LOSS_REVERSED = ControlLedger("asset_value_loss_reversed", "Impairment & Revaluation Loss Reversed", "4902", "%Impairment%Loss Reversed%", "Revenue",
                                          "an earlier write-down of fixed assets reversed")
RETAINED_EARNINGS = ControlLedger("retained_earnings", "Retained Earnings", "3002", "%Retained Earnings%", "Equity", "profits kept in the business")
ASSET_VALUE: tuple[ControlLedger, ...] = (REVALUATION_RESERVE, ASSET_VALUE_LOSS, ASSET_VALUE_LOSS_REVERSED, RETAINED_EARNINGS)
# Tax deducted at source under GST (POST-B-102, migration 1004): what a client deducted from its suppliers and owes with Form GSTR-7, and what its customers deducted, which waits in its
# electronic cash ledger. Their names hold neither "TDS Payable" nor "TDS Receivable", so a posting that finds an income-tax ledger by name cannot land on one of these.
GST_DEDUCTED = ControlLedger("gst_deducted_payable", "GST Deducted at Source Payable", "2016", "%GST Deducted at Source Payable%", "Liability",
                             "GST deducted from suppliers and owed to the government")
GST_DEDUCTED_BY_CUSTOMERS = ControlLedger("gst_deducted_by_customers", "GST Deducted by Customers", "1404", "%GST Deducted by Customers%", "Asset",
                                          "GST customers deducted, or an operator collected, for the client's cash ledger")
GST_AT_SOURCE: tuple[ControlLedger, ...] = (GST_DEDUCTED, GST_DEDUCTED_BY_CUSTOMERS)
# Income tax a client collected from its buyers and owes the Government (POST-A-590, migration 1018). Apart from "TDS Payable": the two are paid on challans and reported on
# statements of their own, and its name holds no other ledger's words.
TCS_PAYABLE = ControlLedger("tcs_payable", "TCS Payable", "2017", "%TCS Payable%", "Liability", "income tax collected from buyers and owed to the government")
#: The three seeded for a new firm only; an existing chart is not given them (the owner, 29-11-2026: no backfill).
GST_INPUT_BY_HEAD: tuple[ControlLedger, ...] = (GST_INPUT_CGST, GST_INPUT_SGST, GST_INPUT_IGST)
#: A chart's own choice; the standard chart keeps them together.
GST_OUTPUT_BY_HEAD: tuple[ControlLedger, ...] = (GST_OUTPUT_CGST, GST_OUTPUT_SGST, GST_OUTPUT_IGST)
#: Migration 827's list: what it stamped.
KEYED_BY_827: tuple[ControlLedger, ...] = (AR, AP, BANK, GST_INPUT, CESS_INPUT, CESS_OUTPUT, TDS_RECEIVABLE, INVENTORY, COGS, REVENUE,
                                           ROUND_OFF)
#: Everything a posting finds by a name on a chart nobody has keyed: migration 950's list, and what a CA may say a ledger is for.
ALL: tuple[ControlLedger, ...] = (
    *KEYED_BY_827, GST_OUTPUT, TDS_PAYABLE, CASH, OPENING_EQUITY, PURCHASES, GENERAL_EXPENSES, DEPRECIATION, BANK_CHARGES, BAD_DEBTS,
    DISCOUNT_ALLOWED, DISCOUNT_RECEIVED, STOCK_WRITTEN_OFF, OTHER_INCOME, ASSET_PROFIT, ASSET_LOSS, ASSET_PLANT, ASSET_FURNITURE,
    ASSET_COMPUTERS, ASSET_VEHICLES, ASSET_BUILDING, ASSET_INTANGIBLE, ASSET_OFFICE, CWIP, ACCUMULATED_DEPRECIATION, ACCUMULATED_AMORTISATION,
    FX_REALISED, FX_UNREALISED)
NOT_ON_THE_CHART: tuple[ControlLedger, ...] = (*GST_OUTPUT_BY_HEAD, STOCK_WRITTEN_DOWN, STOCK_SURPLUS)
_EVERY: tuple[ControlLedger, ...] = (*ALL, *GST_INPUT_BY_HEAD, *GOODS_ACCRUAL, *ASSET_VALUE, *GST_AT_SOURCE, TCS_PAYABLE, *NOT_ON_THE_CHART)
BY_KEY: Mapping[str, ControlLedger] = {ledger.key: ledger for ledger in _EVERY}
BY_CODE: Mapping[str, ControlLedger] = {ledger.code: ledger for ledger in (*ALL, *GST_INPUT_BY_HEAD, *GOODS_ACCRUAL, *ASSET_VALUE, *GST_AT_SOURCE, TCS_PAYABLE)}
#: The ledger a posting that names only a pattern means.
BY_PATTERN: Mapping[str, ControlLedger] = {ledger.pattern: ledger for ledger in (*ALL, *ASSET_VALUE, *GST_AT_SOURCE, TCS_PAYABLE, STOCK_WRITTEN_DOWN, STOCK_SURPLUS) if ledger.pattern}


def asked_for(pattern: str, system_key: Optional[str]) -> ControlLedger:
    """The ledger a posting means by the pattern and the key it passes; the key says more, so with one the pattern is this module's. A pattern outside the vocabulary is still looked for, by its words
    alone and with nothing to prefer; `tests/test_control_accounts_carry_a_key.py` holds that no posting passes one."""
    known = BY_KEY.get(system_key) if system_key else BY_PATTERN.get(pattern)
    if known:
        return known
    words = " ".join(p for p in pattern.split("%") if p)
    return ControlLedger(system_key or "", words, "", pattern, "", f'"{words}"')
