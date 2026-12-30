"""
Firm master Chart-of-Accounts seeding (Batch 3.1 hardening).

Per the Migration-057 architecture (One Firm → One Master COA; clients share the
firm COA, client_id = NULL), this seeds the standard Schedule III CA-practice
chart for a firm. It is invoked during firm onboarding so that posting
(journal_for_sales_invoice / receipt / credit-note / purchase / payroll / assets)
can always resolve its accounts via phase2_journal_service._find_account.

Account NAMES are chosen to match the ILIKE patterns used by the posting engine
(e.g. '%Trade Receivable%', '%Sales%', '%GST Output%', '%Bank%'). Idempotent:
if the firm already has any firm-wide account, seeding is skipped.
"""
import os
import logging
from typing import Optional
from core import db_provider
from domain.payroll import ledger_accounts as payroll_ledgers
from domain.accounting import control_accounts

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.coa_seed")


_db = db_provider.request_db


# (account_code, account_name, account_type, account_subtype)
#
# CANONICAL Chart of Accounts (Phase 3.3A, Part E) — the SINGLE source of truth
# used by firm onboarding (POST /api/onboarding/firm), the onboarding seed
# endpoint (POST /api/onboarding/seed-coa), and — transitively, since clients
# share the firm CoA — the internal practice client. The frontend no longer
# carries its own list. Names align with phase2_journal_service._find_account
# ILIKE patterns (so posting always resolves); income accounts use the
# production "Revenue" type (the reporting model also accepts "Income"). It is a
# CA-practice superset so a firm's own books need no extra accounts.
#
# account_subtype ALSO drives Schedule III Balance Sheet/P&L presentation
# grouping — apps/web/app/clients/[id]/accounting/page.tsx's bsBucket()/
# plBucket() substring-scan account_subtype.lower() for keywords like
# "inventor", "payable", "long term", "salary", "depreciation" (see migration
# 197). A subtype that doesn't contain the keyword its account's own Schedule
# III line needs silently falls into a generic "Other ..." bucket instead —
# the money still posts to the right ACCOUNT, only the statement PRESENTATION
# is wrong, so this is easy to miss without a firm's Balance Sheet in front of
# you. Adding/renaming a subtype here must be checked against bsBucket()/
# plBucket() (and their duplicate in domain/reporting/schedule_iii.py) —
# there is no shared/enforced vocabulary between the two.
STANDARD_COA: list[tuple[str, str, str, str]] = [
    # ── Assets ──
    ("1001", "Cash in Hand",                 "Asset", "Cash"),
    ("1002", "Petty Cash",                   "Asset", "Cash"),
    ("1101", "Bank Account",                 "Asset", "Bank"),          # %Bank%
    ("1201", "Trade Receivables",            "Asset", "Receivable"),    # %Trade Receivable%
    ("1202", "Inventory",                    "Asset", "Inventory"),     # %Inventor% (domain/inventory_service.py)
    ("1203", "Goods Received, Bill Awaited", "Asset", "Inventory"),     # goods_bill_awaited (POST-B-210)
    # Input tax by head (POST-B-176): each purchase, note and bank charge debits its own head's ledger, found by key. 1301 stays for
    # credit whose head nobody records (stock written off), and is the only one a firm seeded before has.
    ("1301", "GST Input Tax Credit",         "Asset", "Tax"),           # %GST Input%
    ("1303", "Input CGST",                   "Asset", "Tax"),           # gst_input_cgst
    ("1304", "Input SGST",                   "Asset", "Tax"),           # gst_input_sgst
    ("1305", "Input IGST",                   "Asset", "Tax"),           # gst_input_igst
    # GST (Compensation to States) Act 2017 s.11(2), proviso: credit of this
    # cess "shall be utilised only towards payment of cess". Its own asset,
    # never folded into GST Input — a set-off the electronic credit ledger
    # will not perform must not be performed in the books. The NAME avoids
    # the substring "GST Input" deliberately: _find_account's ILIKE fallback
    # for the CGST/SGST/IGST heads is "%GST Input%" with .limit(1) and no
    # ordering, so a cess account matching it could be returned for a CGST
    # lookup on any chart without per-head accounts — which is every chart
    # this list seeds. Migration 374 backfills it for existing firms.
    ("1302", "Compensation Cess Input Credit", "Asset", "Tax"),         # gst_cess_input
    ("1401", "TDS Receivable",               "Asset", "Tax"),
    ("1402", "Advance Tax Paid",             "Asset", "Tax"),
    ("1403", "Prepaid Expenses",             "Asset", "Current Asset"),
    ("1404", "GST Deducted by Customers",    "Asset", "Tax"),           # gst_deducted_by_customers (POST-B-102)
    ("1501", "Plant & Machinery",            "Asset", "Fixed Asset"),   # %Plant & Machinery%
    ("1502", "Furniture & Fixtures",         "Asset", "Fixed Asset"),   # %Furniture & Fixtures%
    ("1503", "Computers & Software",         "Asset", "Fixed Asset"),   # %Computers & Software%
    ("1504", "Vehicles",                     "Asset", "Fixed Asset"),   # %Vehicles%
    ("1505", "Land & Building",              "Asset", "Fixed Asset"),   # %Land & Building%
    ("1506", "Intangible Assets",            "Asset", "Intangible Asset"),  # %Intangible Assets% — subtype drives Schedule III "Intangible assets" (migration 208)
    # %Capital Work-in-Progress% — the account every CWIP addition debits
    # (services/cwip_service). CODE 1507, NOT the 1504 migration 397 chose:
    # 1504 is Vehicles on this very list, so 397's `ON CONFLICT DO NOTHING`
    # seed skipped every firm onboarded through here and every CWIP posting
    # then failed to find its account (migration 425 repairs those firms).
    # The SUBTYPE is load-bearing — schedule_iii.classify buckets on it.
    ("1507", "Capital Work-in-Progress",     "Asset", "Capital Work-in-Progress"),
    # %Office Equipment% — the ledger an asset of category "Office Equipment"
    # is debited to (domain/fixed_assets/asset_ledger). It was in the posting
    # engine's map and NOT on this chart, so for every firm onboarded through
    # the product `POST /api/fixed-assets` with that category failed to find
    # its account and answered 500 (migration 482 repairs the firms that
    # exist). Same subtype as the other tangible asset ledgers, which is what
    # puts it under Property, Plant and Equipment in Schedule III. 1508 and not
    # a number inside 1501-1506: those six are taken by what this list already
    # seeded and every firm onboarded since holds them.
    ("1508", "Office Equipment",             "Asset", "Fixed Asset"),   # %Office Equipment%
    ("1590", "Accumulated Depreciation",     "Asset", "Fixed Asset"),   # %Accumulated Depreciation%
    # %Accumulated Amortisation% — the ledger an intangible asset's accumulated amortisation can be kept in, beside its cost ledger
    # (POST-A-345, migration 553 seeds it for the firms that exist). NOTHING POSTS TO IT YET: stage 1 of 3 adds the ledger and the
    # asset's pointer to it. The SUBTYPE is load-bearing twice: `schedule_iii.classify` tests "intangible" first, so it sits on the
    # same Schedule III line as Intangible Assets above, and it contains "fixed", which is what keeps the cash-flow statement
    # treating it as investing as the shared ledger is today ("Intangible Asset", the cost ledger's own subtype, would make an
    # amortisation entry a working-capital movement and the statement stop reconciling). The name contains neither "Intangible
    # Assets" nor "Accumulated Depreciation", so neither pattern the engine already searches can find it.
    ("1591", "Accumulated Amortisation",     "Asset", "Intangible Fixed Asset"),   # %Accumulated Amortisation%
    # Advances to employees recovered from pay. The payroll accrual credits it when a run recovers an advance; migration 301
    # added it to the charts that existed then and nothing put it on the chart a new firm is given, so a firm onboarded since
    # could not finalise a run that recovers one (POST-A-083). Code and subtype are 301's.
    ("1240", "Employee Loans & Advances",    "Asset", "Current Asset"),            # payroll_employee_loans
    # ── Liabilities ──
    ("2001", "Trade Payables",               "Liability", "Payable"),           # %Trade Payable%
    ("2002", "GST Output Tax Payable",       "Liability", "Current Liability"),  # %GST Output%
    # The outward half of the cess. Same reasoning as 1302, and the same
    # reason the name avoids "GST Output".
    ("2011", "Labour Welfare Fund Payable",  "Liability", "Current Liability"),  # payroll_lwf_payable
    ("2012", "Employee Deductions Payable",  "Liability", "Current Liability"),  # payroll_own_deductions_payable
    ("2013", "NPS Payable",                  "Liability", "Current Liability"),  # payroll_nps_payable
    ("2014", "Provision for Gratuity",       "Liability", "Long-term Provisions"),  # payroll_gratuity_provision
    ("2015", "Goods Received Not Invoiced",  "Liability", "Payable"),            # goods_not_invoiced (POST-B-210)
    ("2016", "GST Deducted at Source Payable", "Liability", "Current Liability"),  # gst_deducted_payable (POST-B-102)
    ("2010", "Compensation Cess Payable",    "Liability", "Current Liability"),  # gst_cess_output
    ("2003", "TDS Payable",                  "Liability", "Current Liability"),  # %TDS Payable%
    ("2004", "TDS Payable - Salary",         "Liability", "Current Liability"),  # %TDS Payable - Salary%
    ("2005", "PF Payable",                   "Liability", "Current Liability"),  # %PF Payable%
    ("2006", "ESI Payable",                  "Liability", "Current Liability"),  # %ESI Payable%
    ("2007", "PT Payable",                   "Liability", "Current Liability"),  # %PT Payable%
    ("2008", "Net Salary Payable",           "Liability", "Current Liability"),  # %Net Salary Payable%
    ("2009", "Income Tax Payable",           "Liability", "Current Liability"),
    ("2101", "Short Term Loan",              "Liability", "Short Term Loan"),
    ("2201", "Long Term Loan",               "Liability", "Long Term Loan"),
    # ── Equity ──
    ("3001", "Capital Account",              "Equity", "Capital"),
    ("3002", "Retained Earnings",            "Equity", "Reserves & Surplus"),
    ("3003", "Drawings Account",             "Equity", "Capital"),
    ("3004", "Opening Balance Equity",       "Equity", "Capital"),  # contra for opening-balance journals
    # A fixed asset revalued or impaired (POST-B-222, migration 1002 adds the three to existing charts).
    ("3005", "Revaluation Reserve",          "Equity", "Reserves & Surplus"),
    # ── Revenue ──
    ("4001", "Sales Revenue",                "Revenue", "Revenue"),     # %Sales%
    ("4002", "Professional Fees",            "Revenue", "Professional Fees"),
    ("4003", "Audit Fees",                   "Revenue", "Professional Fees"),
    ("4004", "GST Consultancy Fees",         "Revenue", "Professional Fees"),
    ("4005", "Income Tax Consultancy Fees",  "Revenue", "Professional Fees"),
    ("4006", "ROC Filing Fees",              "Revenue", "Professional Fees"),
    ("4101", "Interest Income",              "Revenue", "Other Income"),
    ("4102", "Other Income",                 "Revenue", "Other Income"),
    ("4111", "Discount Received",            "Revenue", "Other Income"), # %Discount Received% (POST-B-172, migration 826)
    ("4901", "Profit on Asset Disposal",     "Revenue", "Other Income"), # %Profit on Asset Disposal%
    ("4902", "Impairment & Revaluation Loss Reversed", "Revenue", "Other Income"),  # asset_value_loss_reversed
    # ── Expenses ──
    ("5000", "Cost of Goods Sold",           "Expense", "Cost of Goods Sold"), # %Cost of Goods Sold% (domain/inventory_service.py)
    ("5001", "Purchases",                    "Expense", "Purchases"),         # %Purchase%
    ("5002", "Salaries Expense",             "Expense", "Salary"),            # %Salaries Expense%
    ("5003", "Depreciation Expense",         "Expense", "Depreciation"),      # %Depreciation Expense%
    ("5004", "Office Rent",                  "Expense", "Overhead"),
    ("5005", "Bank Charges",                 "Expense", "Bank Charges"),
    ("5006", "General Expenses",             "Expense", "Overhead"),           # %Expense% fallback
    ("5007", "Software Subscriptions",       "Expense", "Overhead"),
    ("5008", "Electricity & Utilities",      "Expense", "Overhead"),
    ("5009", "Internet & Telephone",         "Expense", "Overhead"),
    ("5010", "Travel & Conveyance",          "Expense", "Overhead"),
    ("5011", "Professional Fees Paid",       "Expense", "Professional"),
    ("5012", "Office Supplies & Stationery", "Expense", "Overhead"),
    ("5013", "Staff Welfare",                "Expense", "Staff Welfare"),
    ("5014", "Interest on Loans",            "Expense", "Finance Cost"),
    ("5015", "Round Off",                    "Expense", "Overhead"),           # %Round Off% (invoice round-off; migration 174)
    # Schedule III Part II presents Employee Benefits Expense split into
    # (a) salaries and wages, (b) contribution to provident and other funds,
    # (c) share based payments and (d) staff welfare. The payroll accrual used
    # to debit one Salaries Expense line for gross AND the employer's PF/ESI,
    # which made (b) nil on every payroll client's note (PAY-25). The subtype
    # carries "Employee" so domain/reporting/schedule_iii.py buckets it under
    # the same caption as 5002 — the caption total is unchanged, only the
    # note's sub-split. Migration 375 backfills it for existing firms.
    ("5016", "Contribution to Provident and Other Funds", "Expense", "Employee Benefits"),  # %Contribution to Provident%
    ("5017", "Gratuity Expense",             "Expense",   "Employee Benefits"),  # payroll_gratuity_expense
    # A receipt that settles an invoice short writes the rest off, books-only (POST-B-172, migration 826 adds both to existing charts).
    ("5401", "Bad Debts",                    "Expense", "Other Expense"),      # %Bad Debts%
    ("5411", "Discount Allowed",             "Expense", "Other Expense"),      # %Discount Allowed%
    # Stock lost or damaged (POST-B-174, migration 950 adds it to existing charts). It went to Loss on Asset Disposal, the first ledger
    # named as a loss: the loss on selling a machine.
    ("5421", "Stock Write-offs",             "Expense", "Other Expense"),      # %Write%off%
    ("5901", "Loss on Asset Disposal",       "Expense", "Other Expense"),      # %Loss on Asset Disposal%
    ("5902", "Impairment & Revaluation Loss on Assets", "Expense", "Other Expense"),   # asset_value_loss
    # One net account each, a debit a loss and a credit a gain. Migration 149 gave them to the firms of its day only.
    ("9910", "Foreign Exchange Gain/Loss (Realized)",   "Expense", "Finance Costs"),   # fx_realized
    ("9920", "Foreign Exchange Gain/Loss (Unrealized)", "Expense", "Finance Costs"),   # fx_unrealized
]


def standard_key(code: str, name: str) -> Optional[str]:
    """The system_account_key a standard-chart row is seeded with: the payroll ledgers' keys (POST-A-083) and the control accounts'
    the posting kernel asks for (POST-B-174, domain/accounting/control_accounts), so a firm onboarded from today finds its
    receivable, payable, bank, GST, stock and sales ledgers by key after a rename. Every other row stays unkeyed."""
    ledger = payroll_ledgers.BY_CODE.get(code)
    if ledger and ledger.name == name:
        return ledger.key
    control = control_accounts.BY_CODE.get(code)
    return control.key if control and control.name == name else None


def firm_has_coa(firm_id: str) -> bool:
    if _USE_MOCK:
        return True  # mock posting is a no-op; treat as present
    res = (
        _db().table("chart_of_accounts").select("id", count="exact")
        .eq("firm_id", firm_id).is_("client_id", None).limit(1).execute()
    )
    return bool(res.count and res.count > 0)


def seed_firm_coa(firm_id: str) -> dict:
    """Idempotently seed the firm-wide master CoA. Skips if the firm already has
    firm-wide accounts. Returns {seeded, skipped}."""
    if not firm_id:
        return {"seeded": 0, "skipped": True, "reason": "no firm_id"}
    if _USE_MOCK:
        return {"seeded": 0, "skipped": True, "mock": True}
    if firm_has_coa(firm_id):
        return {"seeded": 0, "skipped": True, "reason": "already seeded"}

    rows = [{
        "firm_id": firm_id, "client_id": None,
        "account_code": code, "account_name": name,
        "account_type": atype, "account_subtype": asub, "is_active": True,
        "system_account_key": standard_key(code, name),
        # Unbilled dues go on a line of their own in the trade payables ageing (Schedule III), so the ledger that holds them says so.
        "unbilled_dues_side": "payable" if code == control_accounts.GOODS_NOT_INVOICED.code else None,
    } for (code, name, atype, asub) in STANDARD_COA]
    # ON CONFLICT-safe: re-running is guarded by firm_has_coa above; insert is a
    # single batch for the firm.
    db_provider.privileged_for(_db()).table("chart_of_accounts").insert(rows).execute()
    _logger.info("Seeded %d firm-wide CoA accounts for firm %s", len(rows), firm_id)
    return {"seeded": len(rows), "skipped": False}
