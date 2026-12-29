"""The payroll ledger accounts: one vocabulary, and the one rule that picks an account for a client.

Every payroll writer (the accrual, a leaver's settlement, the salary disbursement) and every payroll reader (the 24Q tie-out
against "TDS Payable - Salary", the salary challan's link to the ledger, the ESI and professional-tax remittance's link) names
its accounts through this module and finds them through `services/payroll_ledger_accounts.resolve`, which asks `choose` below.
Before it each of them carried its own spelling (an ILIKE pattern in the posting, an exact name in the 24Q tie-out and the
challan register, another ILIKE in the remittance register), so a renamed account could be found by one and missed by another,
and the accrual and its readers could look at two different accounts without anything saying so (POST-A-083).

THE KEY IS THE DECISION, THE NAME IS THE FALLBACK. `chart_of_accounts.system_account_key` carries one of the keys below
(migration 640 stamps it where exactly one firm-level active account matched and no client-level one did; a new firm's chart
is seeded with it). An account found by its key is found after a rename. An unkeyed chart is still served by the pattern the
posting has always used, with one change: two accounts at the same level that both match it, neither named exactly as the
standard chart names it, are refused with both names (below), where the old `limit(1)` posted to whichever came back first. A
chart of that shape that finalises today is refused until one is renamed or deactivated; production was not counted for it.

WHICH ROW, IN ORDER: the client's own row carrying the key, a firm-level row carrying the key, the client's own row matching
the pattern, a firm-level row matching the pattern. Another client's row is never a candidate (migration 360's trigger would
refuse it on a journal line anyway). Within one step, two candidates are not resolved by an unordered `limit(1)`: two
carrying the key cannot exist (migration 640's unique index), and of two matching the pattern the one whose name IS the
canonical name wins, or the lookup is refused with both names, because a coin toss between two payables is how a liability
is credited to one account and cleared from another.

The keys are prefixed `payroll_` so they cannot collide with the control-account keys of migration 092 (`tds_payable`, which
that migration stamped on BOTH TDS accounts, is the reason the salary account needs a key of its own).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from domain.accounting import ledger_choice


@dataclass(frozen=True)
class PayrollLedger:
    key: str        # chart_of_accounts.system_account_key
    name: str       # the canonical name on the standard chart (coa_seed_service.STANDARD_COA)
    code: str       # its code on the standard chart
    pattern: str    # the ILIKE pattern an unkeyed chart is still searched with (the posting's own, unchanged)
    what: str       # what the account is for, in a person's words
    account_type: str = ""   # the only type of account that may be it


SALARIES_EXPENSE = PayrollLedger("payroll_salaries_expense", "Salaries Expense", "5002", "%Salaries Expense%",
                                 "salaries and wages (the gross pay debited on a payroll accrual)", "Expense")
EMPLOYER_CONTRIBUTION = PayrollLedger("payroll_employer_contribution", "Contribution to Provident and Other Funds", "5016",
                                      "%Contribution to Provident%",
                                      "the employer's PF, EDLI, EPF administration charge, ESI, Labour Welfare Fund and NPS", "Expense")
NET_SALARY_PAYABLE = PayrollLedger("payroll_net_salary_payable", "Net Salary Payable", "2008", "%Net Salary Payable%",
                                   "net pay owed to employees", "Liability")
PF_PAYABLE = PayrollLedger("payroll_pf_payable", "PF Payable", "2005", "%PF Payable%",
                           "provident fund contributions owed to the EPFO", "Liability")
ESI_PAYABLE = PayrollLedger("payroll_esi_payable", "ESI Payable", "2006", "%ESI Payable%",
                            "ESI contributions owed to the ESIC", "Liability")
PT_PAYABLE = PayrollLedger("payroll_pt_payable", "PT Payable", "2007", "%PT Payable%",
                           "professional tax deducted and not yet paid", "Liability")
LWF_PAYABLE = PayrollLedger("payroll_lwf_payable", "Labour Welfare Fund Payable", "2011", "%Labour Welfare Fund Payable%",
                            "Labour Welfare Fund contributions owed to a State's Labour Welfare Board", "Liability")
OWN_DEDUCTIONS_PAYABLE = PayrollLedger("payroll_own_deductions_payable", "Employee Deductions Payable", "2012", "%Employee Deductions Payable%",
                                       "what was deducted under the client's own pay heads and is owed to whoever it is for", "Liability")
NPS_PAYABLE = PayrollLedger("payroll_nps_payable", "NPS Payable", "2013", "%NPS Payable%",
                            "the employer's National Pension System contributions not yet paid into the employees' accounts", "Liability")
GRATUITY_PROVISION = PayrollLedger("payroll_gratuity_provision", "Provision for Gratuity", "2014", "%Provision for Gratuity%",
                                   "gratuity owed to the staff at a year end and not yet payable", "Liability")
GRATUITY_EXPENSE = PayrollLedger("payroll_gratuity_expense", "Gratuity Expense", "5017", "%Gratuity Expense%",
                                 "gratuity the staff earned in the year", "Expense")
TDS_PAYABLE_SALARY = PayrollLedger("payroll_tds_payable_salary", "TDS Payable - Salary", "2004", "%TDS Payable - Salary%",
                                   "tax deducted from salary and not yet deposited", "Liability")
EMPLOYEE_LOANS = PayrollLedger("payroll_employee_loans", "Employee Loans & Advances", "1240", "%Employee Loans%",
                               "loans and advances given to employees and recovered from pay", "Asset")

ALL: tuple[PayrollLedger, ...] = (SALARIES_EXPENSE, EMPLOYER_CONTRIBUTION, NET_SALARY_PAYABLE, PF_PAYABLE, ESI_PAYABLE,
                                  PT_PAYABLE, LWF_PAYABLE, OWN_DEDUCTIONS_PAYABLE, NPS_PAYABLE, GRATUITY_PROVISION, GRATUITY_EXPENSE,
                                  TDS_PAYABLE_SALARY, EMPLOYEE_LOANS)
BY_KEY: Mapping[str, PayrollLedger] = {ledger.key: ledger for ledger in ALL}
BY_CODE: Mapping[str, PayrollLedger] = {ledger.code: ledger for ledger in ALL}

#: The statutory dues among them: the year-end TDS-and-statutory schedule tab lists these whatever they are called.
STATUTORY_LIABILITY_KEYS = frozenset({NET_SALARY_PAYABLE.key, PF_PAYABLE.key, ESI_PAYABLE.key, PT_PAYABLE.key, LWF_PAYABLE.key,
                                      TDS_PAYABLE_SALARY.key})

#: The choice itself, shared with the posting kernel's other ledgers since POST-B-174 (`domain/accounting/ledger_choice.py`).
BY_KEY_VIA, BY_NAME_VIA = ledger_choice.BY_KEY_VIA, ledger_choice.BY_NAME_VIA
Resolved = ledger_choice.Resolved
PayrollLedgerError = ledger_choice.LedgerError
PayrollLedgerMissing = ledger_choice.LedgerMissing
PayrollLedgerAmbiguous = ledger_choice.LedgerAmbiguous
choose = ledger_choice.choose


def missing_sentence(ledger: PayrollLedger) -> str:
    return (f'No active ledger for {ledger.what} was found in this client\'s chart of accounts: the product looks for the '
            f'account marked as the payroll "{ledger.name}" ledger, or one whose name contains "{ledger.pattern.strip("%")}". '
            f'Add or reactivate it before this is posted.')
