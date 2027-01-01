"""The statutory engines are held to worked examples the government itself published (POST-C-012).

Every other test of these engines was written by whoever wrote the engine, so both can hold the same misreading. Here the answer is the
publisher's: a CBIC circular, the accounting standards notified under the Companies Act, CBDT's circular on tax from salaries, EPFO's and the
Labour Ministry's answered questions, the State's own rules. Each case first finds the publisher's words and figures in the stored text, then
asks the engine. `docs/compliance/published-examples.md` lists the cases, and the rules for which no published example was found: those have
no independent check here, and are listed as such.

A DISAGREEMENT IS A FINDING, NEVER A CHANGED EXPECTATION. The figures below are the publisher's. The first run found one: before 01-09-2023 a
house the employer took on lease was valued at 10 per cent. of salary, and CBDT's Example 5 takes 15.
"""
from __future__ import annotations

import re
from datetime import date
from functools import lru_cache
from pathlib import Path

import pytest

from domain.compliance_engine import PT_MONTHLY, professional_tax_date_for_month, tds_deposit_due_date
from domain.gst.gstr3b_computer import CreditFromDistributors, ITCReversal, ImportOfGoods, PurchaseTransaction, SalesTransaction
from tests._an_empty_credit_ledger import compute_gstr3b
from domain.gst.section_18_6 import _remaining_life_months
from domain.income_tax.itr_engine import Deductions80C, HRADetails, ITRComputeRequest, ITREngine
from domain.payroll import perquisites
from domain.payroll.wage_base import code_wages
from domain.reporting import Account, InMemoryLedgerSource, JournalEntry, JournalLine, ReportingService
from domain.reporting.cash_flow import CashFlowFacts
from domain.reporting.earnings_per_share import ShareFacts, one_year
from domain.tds.interest import interest_on_late_deposit
from domain.tds.vocabulary import act_for_date
from services.payroll.contributions import _compute_pf

REPO = Path(__file__).resolve().parents[3]
SOURCES = REPO / "docs/compliance/sources"
REGISTER = REPO / "docs/compliance/published-examples.md"
RS = 100
#: What a scanned page's watermark leaves between the lines, a letter or two on a line of its own.
_WATERMARK = re.compile(r"^(e|od|aC|di|In)$")


@lru_cache(maxsize=None)
def text(name: str) -> str:
    lines = (SOURCES / name).read_text(encoding="utf-8").splitlines()
    return " ".join(" ".join(line.strip() for line in lines if not _WATERMARK.match(line.strip())).split())


def published(name: str, *words: str) -> None:
    """The publisher's own words, found in the stored text. A case whose words are not there is not a published example."""
    for w in words:
        assert " ".join(w.split()) in text(name), f"{name} does not say: {w}"


# ── GST: the order in which credit is used (CBIC Circular 98/17/2019, paragraph 5) ───────────────────────────────────────────────────────
def test_the_credit_pays_the_liability_as_circular_98_works_it():
    doc = "gst-notifications/circular-98-17-2019-gst.txt"
    published(doc, "Integrated tax 1000 1300", "Central tax 300 200", "Total 1600 1700",
              "Input tax Credit on account of Integrated tax has been completely exhausted", "(II) – In any order and in any proportion")
    r = compute_gstr3b([SalesTransaction("invoice", 0, 300 * RS, 300 * RS, 1000 * RS, 0, "taxable", False)],
                       [PurchaseTransaction(0, 200 * RS, 200 * RS, 1300 * RS, 0, False)], [])
    used = r.credit_applied
    # What both of the circular's options share: integrated tax first pays itself and is then used up, nothing is left to pay in cash, and
    # 100 of credit remains.
    assert used["igst"]["igst"] == 1000 * RS and r.closing_igst == 0
    assert sum(used["igst"].values()) == 1300 * RS
    assert (r.net_igst, r.net_cgst, r.net_sgst) == (0, 0, 0)
    assert r.closing_igst + r.closing_cgst + r.closing_sgst == 100 * RS
    # Central tax credit never pays State tax, nor the other way about.
    assert used["cgst"]["sgst"] == used["sgst"]["cgst"] == 0
    # The split between central and State tax is free ("in any proportion"); the circular's two options put 200 and 100 either way round, and
    # this engine halves it. The total of what each head is discharged by is the circular's.
    assert used["igst"]["cgst"] + used["igst"]["sgst"] == 300 * RS
    assert sum(used[c]["cgst"] for c in used) == sum(used[c]["sgst"] for c in used) == 300 * RS


# ── GST: Table 4 of GSTR-3B (CBIC Circular 170/02/2022, Annexure) ────────────────────────────────────────────────────────────────────────
def test_table_4_is_filled_as_circular_170_fills_it():
    doc = "gst-notifications/circular-170-02-2022-gst.txt"
    published(doc, "ITC on Import of goods 1,00,000", "ITC on other inward supplies 2,00,000 1,50,000 1,50,000 5,00,000",
              "Reversal of ITC as per 125,500 52,000 52,000", "2. Others 10,000 500 500", "(C) Net ITC Available (A)-(B) 2,64,500 122500 122500",
              "ITC on Inward Supplies from ISD 50,000", "Reversals under section 17(5) are not required to be shown")
    bills = [
        PurchaseTransaction(0, 0, 0, 50_000 * RS, 0, True, is_import_of_services=True),
        PurchaseTransaction(0, 25_000 * RS, 25_000 * RS, 0, 0, True),
        PurchaseTransaction(0, 1_50_000 * RS, 1_50_000 * RS, 2_00_000 * RS, 0, False, ineligible_igst_paise=50_000 * RS),   # Note 1
    ]
    r = compute_gstr3b(
        [], bills, [],
        reversals=[ITCReversal(75_500 * RS, 52_000 * RS, 52_000 * RS, reclaimable=False),                                    # Note 2
                   ITCReversal(10_000 * RS, 0, 0, reclaimable=True),                                                          # Note 3
                   ITCReversal(0, 500 * RS, 500 * RS, reclaimable=True)],                                                     # Note 4
        imports_of_goods=[ImportOfGoods(igst_paise=1_00_000 * RS, cess_paise=0)],
        itc_barred={"cgst": 10_000 * RS, "sgst": 10_000 * RS},                                                                # Note 5
        from_distributors=CreditFromDistributors(igst_paise=50_000 * RS))
    form = r.as_gstn_payload("27AABCU9603R1ZN", "2022-09")["itc_elg"]
    rows = {k: {x["ty"]: (x["iamt"], x["camt"], x["samt"]) for x in form[k]} for k in ("itc_avl", "itc_rev", "itc_inelg")}
    assert rows["itc_avl"]["IMPG"][0] == 1_00_000
    assert rows["itc_avl"]["IMPS"][0] == 50_000
    assert rows["itc_avl"]["ISRC"] == (0, 25_000, 25_000)
    assert rows["itc_avl"]["OTH"] == (2_00_000, 1_50_000, 1_50_000)
    assert rows["itc_rev"]["RUL"] == (1_25_500, 52_000, 52_000)
    assert rows["itc_rev"]["OTH"] == (10_000, 500, 500)
    assert rows["itc_avl"]["ISD"] == (50_000, 0, 0)       # Table 4(A)(4), taken in since POST-B-102
    net = form["itc_net"]
    assert (net["iamt"], net["camt"], net["samt"]) == (2_64_500, 1_22_500, 1_22_500)
    assert rows["itc_inelg"]["RUL"] == (0, 0, 0)          # 4(D)(1): section 17(5) is in 4(B)(1) and not here
    assert rows["itc_inelg"]["OTH"] == (0, 10_000, 10_000)


# ── GST: the useful life left in capital goods (CGST Rules, rule 44(1)(b), Illustration) ─────────────────────────────────────────────────
def test_four_years_six_months_and_fifteen_days_leave_five_months():
    published("gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt",
              "Capital goods have been in use for 4 years, 6 month and 15 days. The useful remaining life in months= 5 months ignoring a part of the month")
    assert _remaining_life_months(date(2020, 1, 1), date(2024, 7, 16)) == 5


# ── Accounting Standard 3: the cash flow statement (Illustration I) ──────────────────────────────────────────────────────────────────────
def _as_3():
    """The standard's own year, as journal entries. Every figure is in Rs '000 and is on its balance sheets, its statement of profit and loss,
    its "additional information" or its working notes; the one derived is purchases, 24,950, which is cost of sales less the fall in stock."""
    k = 1000 * RS
    accounts = [
        Account("bank", "1000", "Cash and bank", "Asset", "Bank", system_key="bank"),
        Account("sti", "1010", "Short-term investments", "Asset", "Bank"),                       # Note 1: a cash equivalent
        Account("ar", "1100", "Sundry debtors", "Asset", "Receivable", system_key="ar"),
        Account("intrec", "1150", "Interest receivable", "Asset", "Current Asset"),
        Account("stock", "1200", "Inventories", "Asset", "Inventory"),
        Account("lti", "1300", "Long-term investments", "Asset", "Non-Current Investment"),
        Account("fa", "1500", "Fixed assets", "Asset", "Fixed Asset"),
        Account("dep", "1599", "Accumulated Depreciation", "Asset", "Fixed Asset"),
        Account("ap", "2100", "Sundry creditors", "Liability", "Payable", system_key="ap"),
        Account("intpay", "2150", "Interest payable", "Liability", "Current Liability"),
        Account("taxpay", "2200", "Provision for tax", "Liability", "Tax"),
        Account("debt", "2500", "Long-term debt", "Liability", "Long-term Borrowings"),
        Account("cap", "3000", "Share capital", "Equity", "Capital"),
        Account("res", "3100", "Reserves", "Equity", "Retained"),
        Account("sales", "4000", "Sales", "Revenue", "Sales"),
        Account("intinc", "4100", "Interest income", "Revenue", "Other Income"),
        Account("divinc", "4110", "Dividend income", "Revenue", "Other Income"),
        Account("quake", "4200", "Insurance proceeds, earthquake", "Revenue", "Other Income"),
        Account("cogs", "5000", "Cost of sales", "Expense", "Cost of Goods Sold"),
        Account("admin", "5100", "Administrative and selling expenses", "Expense", "Operating Expense"),
        Account("depexp", "5200", "Depreciation", "Expense", "Depreciation"),
        Account("intexp", "5300", "Interest expense", "Expense", "Finance Cost"),
        Account("fx", "5400", "Foreign exchange loss", "Expense", "Other Expense"),
        Account("tax", "5500", "Income tax expense", "Expense", "Tax"),
    ]
    opening = [("bank", 25), ("sti", 135), ("ar", 1200), ("stock", 1950), ("lti", 2500), ("fa", 1910), ("dep", -1060),
               ("ap", -1890), ("intpay", -100), ("taxpay", -1000), ("debt", -1040), ("cap", -1250), ("res", -1380)]
    year = [
        [("ar", 30650), ("sales", -30650)],
        [("bank", 30150), ("ar", -30150)],                                # working note 1
        [("stock", 24950), ("ap", -24950)],
        [("cogs", 26000), ("stock", -26000)],
        [("admin", 910), ("ap", -910)],
        [("ap", 27600), ("bank", -27600)],                                # working note 2
        [("depexp", 450), ("dep", -450)],
        [("fa", 350), ("bank", -350)],                                    # (e)
        [("bank", 20), ("dep", 60), ("fa", -80)],                         # (f)
        [("intexp", 400), ("intpay", -400)],                              # (b)
        [("intpay", 270), ("bank", -270)],                                # working note 5
        [("bank", 200), ("intrec", 100), ("intinc", -300)],
        [("bank", 160), ("taxpay", 40), ("divinc", -200)],                # (d): 40 deducted at source, set against the tax payable
        [("tax", 300), ("taxpay", -300)],
        [("taxpay", 860), ("bank", -860)],                                # working note 3
        [("bank", 180), ("quake", -180)],
        [("bank", 250), ("cap", -250)],                                   # (a)
        [("bank", 250), ("debt", -250)],
        [("debt", 180), ("bank", -180)],                                  # working note 4
        [("res", 1200), ("bank", -1200)],                                 # (c)
        [("sti", 575), ("bank", -575)],                                   # between the two forms of cash: 135 + 575 - 40 = 670
        [("fx", 40), ("sti", -40)],                                       # (g)
    ]

    def entry(n, legs, day):
        return JournalEntry(id=f"je-{n}", entry_date=day, client_id="c", firm_id="f", entry_type="x",
                            lines=tuple(JournalLine(a, max(v, 0) * k, max(-v, 0) * k) for a, v in legs))
    entries = [entry(0, opening, "1995-12-31")] + [entry(i, legs, "1996-06-30") for i, legs in enumerate(year, 1)]
    return accounts, entries


def test_the_cash_flow_statement_is_the_standards_own():
    doc = "accounting-standards/as-3-15-18-23-from-the-2021-rules.txt"
    published(doc, "Net cash from operating activities 1,870", "Net cash from investing activities 30", "Net cash used in financing activities (1,150)",
              "Income taxes paid (860)", "Cash and cash equivalents 870 160", "Effect of exchange rate changes 40", "Interest paid (270)",
              "Purchase of fixed assets (350)", "Increase in sundry debtors (500)", "Decrease in sundry creditors (1,740)")
    accounts, entries = _as_3()
    closing = {a.id: 0 for a in accounts}
    for e in entries:
        assert sum(x.debit_paise for x in e.lines) == sum(x.credit_paise for x in e.lines), e
        for x in e.lines:
            closing[x.account_id] += (x.debit_paise - x.credit_paise) // (1000 * RS)
    # The entries above are the standard's year: they end on its closing balance sheet.
    assert (closing["bank"], closing["sti"], closing["ar"], closing["intrec"], closing["stock"], closing["lti"]) == (200, 670, 1700, 100, 900, 2500)
    assert (closing["fa"], closing["dep"], closing["ap"], closing["intpay"], closing["taxpay"], closing["debt"]) == (2180, -1450, -150, -230, -400, -1110)

    # (g) is a balance held in foreign currency restated at the closing rate, which this product's own revaluation posts and marks as such.
    restated = CashFlowFacts(revaluations=frozenset({entries[-1].id}))
    out = ReportingService(InMemoryLedgerSource(accounts=accounts, entries=entries, facts=restated)).cash_flow_statement("f", "c", "1996-01-01", "1996-12-31")
    k = 1000 * RS
    assert out["operating"]["total_paise"] == 1870 * k
    assert out["investing"]["total_paise"] == 30 * k
    assert out["financing"]["total_paise"] == -1150 * k
    assert out["income_tax_paid_paise"] == -860 * k
    assert out["exchange_effect_paise"] == -40 * k
    # The standard prints a net increase of 750 and then restates the 870 it closed on to 910; the same 40 is a line of its own here.
    assert (out["opening_cash_paise"], out["closing_cash_paise"]) == (160 * k, 870 * k)
    assert out["reconciles"] is True


# ── Accounting Standard 20: earnings per share (Illustrations III to VII) ────────────────────────────────────────────────────────────────
AS_20 = "accounting-standards/as-20-from-the-2021-rules.txt"


def test_a_bonus_issue_restates_the_year_before_as_illustration_iii_does():
    published(AS_20, "Net profit for the year 20X0 Rs. 18,00,000", "Net profit for the year 20X1 Rs. 60,00,000", "= Re. 1.00", "= Re. 0.30")
    facts = ShareFacts(weighted_average_shares=60_00_000, nominal_value_paise=10 * RS)
    assert one_year(60_00_000 * RS, facts)["basic_paise"] == 100
    before = ShareFacts(weighted_average_shares=20_00_000, nominal_value_paise=10 * RS)
    assert one_year(18_00_000 * RS, before, shares=60_00_000)["basic_paise"] == 30


def test_a_rights_issue_is_illustration_ivs_three_figures():
    published(AS_20, "Rs.11,00,000/5,00,000 shares Rs. 2.20", "Rs. 2.10", "Rs. 2.55", "(5,00,000 x 1.05 x 2/12)+ (6,00,000 x 10/12)")
    before = ShareFacts(weighted_average_shares=5_00_000, nominal_value_paise=10 * RS)
    assert one_year(11_00_000 * RS, before)["basic_paise"] == 220
    assert one_year(11_00_000 * RS, before, shares=5_00_000 * 105 // 100)["basic_paise"] == 210
    average = (5_00_000 * 105 * 2 // 100 + 6_00_000 * 10) // 12
    assert one_year(15_00_000 * RS, ShareFacts(average, 10 * RS))["basic_paise"] == 255


@pytest.mark.parametrize("words, profit, shares, more_shares, more_earnings, basic, diluted", [
    # V, convertible debentures: interest of 12,00,000 less 3,60,000 of tax comes back
    ("1,08,40,000/60,00,000 = Re. 1.81", 1_00_00_000, 50_00_000, 10_00_000, 12_00_000 - 3_60_000, 200, 181),
    # VI, options: 1,00,000 shares at 15 against a fair value of 20 are 25,000 for nothing
    ("Diluted earnings per share Rs. 12,00,000 5,25,000 Rs. 2.29", 12_00_000, 5_00_000, 25_000, 0, 240, 229),
    # VII, the options and the debentures; the preference shares are anti-dilutive and are left out
    ("Therefore, diluted earnings per share is Rs. 3.06", 1_00_00_000, 20_00_000, 20_000 + 40_00_000, 84_00_000, 500, 306),
])
def test_the_diluted_figure_is_the_standards(words, profit, shares, more_shares, more_earnings, basic, diluted):
    published(AS_20, words)
    got = one_year(profit * RS, ShareFacts(shares, 10 * RS, has_potential_shares=True, potential_shares=more_shares,
                                           potential_shares_earnings_paise=more_earnings * RS))
    assert (got["basic_paise"], got["diluted_paise"], got["diluted_is"]) == (basic, diluted, "diluted")


def test_the_preference_shares_of_illustration_vii_are_found_anti_dilutive():
    published(AS_20, "2,54,40,000 76,20,000 3.34", "the convertible preference shares are anti-dilutive and are ignored")
    after_the_two = ShareFacts(60_20_000, 10 * RS, has_potential_shares=True, potential_shares=16_00_000, potential_shares_earnings_paise=70_40_000 * RS)
    got = one_year(1_84_00_000 * RS, after_the_two)
    assert (got["diluted_is"], got["diluted_paise"]) == ("anti_dilutive", 306)


# ── Salary: house rent allowance and accommodation (CBDT Circular 17/2014, Annexure I) ───────────────────────────────────────────────────
CIRCULAR_17 = "income-tax/cbdt-circular-17-2014-salary-tds.txt"


@pytest.mark.parametrize("words, salary, received, rent, exempt", [
    ("(1,44,000-55,000) = 89,000", 5_50_000, 1_40_000, 1_44_000, 89_000),        # Example 4, Delhi
    ("(1,20,000- 50,000) :Rs. 70,000", 5_00_000, 1_80_000, 1_20_000, 70_000),    # Example 6, Delhi
])
def test_the_rent_allowance_exempt_is_the_circulars(words, salary, received, rent, exempt):
    published(CIRCULAR_17, words)
    assert HRADetails(salary * RS, received * RS, rent * RS, is_metro=True).exemption_paise() == exempt * RS


def test_a_leased_flat_is_valued_as_example_5_values_it():
    """Rs 8,40,000 of salary, a flat for ten months at a lease of Rs 3,60,000, Rs 60,000 recovered: Rs 1,05,000 less Rs 60,000. The rule was at
    15 per cent. until 01-09-2023 and is at 10 since, so the year decides which."""
    published(CIRCULAR_17, "Lower of (15% of salary for 10 months = Rs.1,05,000/-) and (actual rent paid= Rs 3,60,000) i.e. Rs. 1,05,000/-",
              "Less : Rent recovered Rs. 60000/- Rs 45,000")
    flat, _ = perquisites.value_accommodation(fy="2014-15", salary_for_rule_3_paise=8_40_000 * RS, population_lakh=160, months=10,
                                              employer_owns=False, actual_lease_rent_paise=3_60_000 * RS,
                                              rent_recovered_from_employee_paise=60_000 * RS)
    assert flat.value_paise == 45_000 * RS
    later, _ = perquisites.value_accommodation(fy="2025-26", salary_for_rule_3_paise=8_40_000 * RS, population_lakh=160, months=10,
                                               employer_owns=False, actual_lease_rent_paise=3_60_000 * RS)
    assert later.value_paise == 70_000 * RS                # 10 per cent. of ten months' salary, the rule in force now


# ── Provident fund: EPFO's table for October 2026 onwards (FAQs of September 2026, question 13) ──────────────────────────────────────────
@pytest.mark.parametrize("words, wages, pension, want", [
    ("₹ 10,000 ₹ 1,200 ₹ 833 ₹ 367 ₹ 50 ₹ 50", 10_000, True, (1200, 833, 367, 50, 50)),
    ("₹ 2,400 ₹ 1,666 ₹ 734 ₹ 100 ₹ 100", 20_000, True, (2400, 1666, 734, 100, 100)),
    ("₹ 3,000 ₹ 2,083 ₹ 917 ₹ 125 ₹ 125", 25_000, True, (3000, 2083, 917, 125, 125)),
    ("₹35,000 (Above ₹ 3000", 35_000, False, (3000, 0, 3000, 125, 125)),
])
def test_the_provident_fund_shares_are_epfos_table(words, wages, pension, want):
    published("labour-codes/epfo-faqs-wage-ceiling-25000-2026-09.txt", words)
    pf = _compute_pf(wages * RS, "2026-27", month=10, eps_eligible=pension)
    assert (pf["employee"], pf["employer_eps"], pf["employer_epf"], pf["edli"], pf["admin"]) == tuple(w * RS for w in want)


# ── The wages the labour codes count: the one-half test (Labour Ministry's answers, 25-10-2026, question 9) ──────────────────────────────
def test_ten_thousand_is_added_back_to_wages_as_the_ministry_works_it():
    doc = (SOURCES / "labour-codes/mole-compilation-of-faqs-four-labour-codes-and-central-rules-2026-10-25.txt").read_text(encoding="utf-8")
    # The page is two columns side by side: the answer is the right-hand one.
    asked = doc.index("9.    Explain the allowance rule with a Total remuneration")
    answer = " ".join(line[38:].strip() for line in doc[asked:].splitlines()[:16])
    for w in ("Total remuneration: ₹60,000 per month", "Allowances: ₹40,000", "₹10000 shall be added back to wages", "revised wages: ₹30,000"):
        assert w in answer, answer
    got = code_wages(wage_components_paise=20_000 * RS, excluded_components_paise=40_000 * RS)
    assert (got.deemed_addback_paise, got.wages_paise) == (10_000 * RS, 30_000 * RS)


# ── TDS: which Act, and the deposit for March (Income Tax Department's answered questions, 2026) ─────────────────────────────────────────
def test_the_departments_answers_on_the_change_of_act_and_on_march():
    doc = "income-tax/efiling-tds-compliance-faqs.txt"
    published(doc, "Professional fees credited in March, 2026 in books. However, payment is made in April, 2026.",
              "A company makes payment to a contractor on 28 March 2026.", "Interest income is credited in the account of payee on 31 March 2026",
              "is 30th April, 2026. In this situation, the TDS is deposited in May 2026 and this delay will attract interest liability @ 1.5% per month "
              "from the date of deduction to the date of actual payment")
    assert {act_for_date(d) for d in (date(2026, 3, 28), date(2026, 3, 31))} == {"1961"}
    assert act_for_date(date(2026, 4, 30)) == "2025"                 # question 19: April's salary, paid on 30 April 2026
    due = tds_deposit_due_date(2026, 3)
    assert due == date(2026, 4, 30)
    late = interest_on_late_deposit(tax_paise=10_000 * RS, deducted_on=date(2026, 3, 10), due_date=due, deposited_on=date(2026, 5, 5))
    # From the DEDUCTION and not from the due date: March, April and May, at 1.5 per cent. each.
    assert (late.applies, late.months, late.rate_bps_per_month, late.interest_paise) == (True, 3, 150, 450 * RS)


# ── Professional tax: Maharashtra's return (Rule 11(3) of the 1975 Rules, Illustration) ──────────────────────────────────────────────────
def test_aprils_salary_is_on_the_return_for_may():
    published("state-professional-tax/maharashtra-pt-rules-1975-india-code.txt",
              "This payment shall be shown in the return for May to be furnished on or before the 31st of May")
    assert professional_tax_date_for_month("MH", 2025, 4, PT_MONTHLY)["due_date"] == date(2025, 5, 31)
    assert professional_tax_date_for_month("MH", 2026, 4, PT_MONTHLY)["due_date"] == date(2026, 5, 15)     # the rule as amended on 28-02-2026


# ── Salary: the slabs, the rebate, the surcharge and the cess (CBDT Circular 24/2022, Annexure I) ─────────────────────────────────────
#: The circular is for 2022-23. The old regime's slabs, rebate (section 87A: Rs 12,500 to Rs 5 lakh), first two surcharge steps and cess are the
#: same in every year held here, so each year's own table is asked for the same answer.
CIRCULAR_24 = "income-tax/cbdt-circular-24-2022-salary-tds.txt"
_OLD_REGIME_YEARS = ("2023-24", "2024-25", "2025-26", "2026-27")


def _salary_tax(fy: str, salary: int, eighty_c: int, age: str = "", **more):
    return ITREngine().compute(ITRComputeRequest(
        fy=fy, use_new_regime=False, gross_salary_paise=salary * RS, s80c=Deductions80C(other_paise=eighty_c * RS),
        is_senior_citizen=age == "senior", is_very_senior_citizen=age == "very senior", **more))


@pytest.mark.parametrize("fy", _OLD_REGIME_YEARS)
@pytest.mark.parametrize("words, age, salary, eighty_c, income, tax, surcharge, cess, total", [
    # Example 1: under sixty
    ("Taxable Income 1,55,000 5,00,000 9,00,000 54,00,000 1,09,00,000", "", 2_50_000, 45_000, 1_55_000, 0, 0, 0, 0),
    ("* After rebate of Rs 12500 u/s 87A", "", 6_00_000, 50_000, 5_00_000, 0, 0, 0, 0),
    ("(A) Tax thereon Nil Nil* 92,500 14,32,500 30,82,500", "", 10_50_000, 1_00_000, 9_00_000, 92_500, 0, 3_700, 96_200),
    ("Surcharge 1,43,250 4,62,375", "", 55_50_000, 1_00_000, 54_00_000, 14_32_500, 1_43_250, 63_030, 16_38_780),
    ("Total tax payable Nil Nil 96,200 16,38,780 36,86,670", "", 1_10_50_000, 1_00_000, 1_09_00_000, 30_82_500, 4_62_375, 1_41_795, 36_86_670),
    # Example 7: sixty to eighty
    ("Taxable Income 3,80,000 7,00,000 11,00,000", "senior", 5_00_000, 70_000, 3_80_000, 0, 0, 0, 0),
    ("Total tax payable Nil 52,000 1,45,600", "senior", 8_50_000, 1_00_000, 7_00_000, 50_000, 0, 2_000, 52_000),
    ("Total tax payable Nil 52,000 1,45,600", "senior", 13_00_000, 1_50_000, 11_00_000, 1_40_000, 0, 5_600, 1_45_600),
    # Example 8: above eighty
    ("Taxable Income 4,20,000 6,80,000 11,00,000", "very senior", 5_50_000, 80_000, 4_20_000, 0, 0, 0, 0),
    ("Total tax payable Nil 37,440 1,35,200", "very senior", 8_50_000, 1_20_000, 6_80_000, 36_000, 0, 1_440, 37_440),
    ("Total tax payable Nil 37,440 1,35,200", "very senior", 13_00_000, 1_50_000, 11_00_000, 1_30_000, 0, 5_200, 1_35_200),
    # Example 5, from the salary with its perquisites on (they are valued by their own rule, above)
    ("9 Total Income 8,26,600 10 Tax Payable 77,820", "", 9_78_600, 1_02_000, 8_26_600, 77_820, 0, 3_113, 80_933),
])
def test_the_tax_on_a_salary_is_the_circulars(fy, words, age, salary, eighty_c, income, tax, surcharge, cess, total):
    published(CIRCULAR_24, words)
    r = _salary_tax(fy, salary, eighty_c, age)
    assert r.taxable_income_paise == income * RS
    # The circular prints a cess of 3,112.80 as 3,113; the engine keeps the paise.
    got = [r.tax_before_cess_paise, r.surcharge_paise, r.cess_paise]
    assert got[:2] == [tax * RS, surcharge * RS] and abs(got[2] - cess * RS) < RS
    assert abs(r.total_tax_paise - total * RS) < RS


@pytest.mark.parametrize("fy", _OLD_REGIME_YEARS)
def test_the_circulars_salary_with_rent_allowance_and_a_home_loan(fy):
    """Example 4 (Delhi: Rs 89,000 of rent allowance is exempt, Rs 15,288 to pay, "Rounded off to 15290") and Example 9 (a home of one's own:
    interest stops at Rs 2,00,000, section 80C at Rs 1,50,000, and the rebate takes the whole Rs 4,030). The last step of Example 4 is
    section 288B: the sum payable to the nearest Rs 10."""
    published(CIRCULAR_24, "5 Total Income 5,11,000 Tax payable 14700", "Total Income Tax payable 15288 Rounded off to 15290",
              "Interest on HDFC Loan (upto Rs. 2,00,000) 2,00,000 (-) 2,00,000", "Tax payable 4,030 Less : Rebate u/s 87A 4,030")
    # The example's own sum of the salary, 7,40,000, is 50,000 more than its three parts; the figure it goes on with is used here.
    four = _salary_tax(fy, 7_40_000, 90_000, hra=HRADetails(5_50_000 * RS, 1_40_000 * RS, 1_44_000 * RS, is_metro=True))
    assert (four.taxable_income_paise, four.tax_before_cess_paise, four.cess_paise) == (5_11_000 * RS, 14_700 * RS, 588 * RS)
    assert (four.total_tax_paise, four.net_payable_paise) == (15_288 * RS, 15_290 * RS)
    nine = _salary_tax(fy, 7_30_600, 1_77_900, home_loan_interest_24b_paise=2_05_000 * RS)
    assert (nine.taxable_income_paise, nine.rebate_87a_paise, nine.total_tax_paise) == (3_30_600 * RS, 4_030 * RS, 0)


# ── The new regime at nine incomes (the Finance Minister's speech of 01-02-2025, annexure) ────────────────────────────────────────────
SPEECH_2025 = "income-tax/budget-speech-2025-26-annexure-personal-tax.txt"


@pytest.mark.parametrize("words, income, tax_2024_25, tax_2025_26, rebate, after", [
    ("8 lac 30,000 20,000 10,000 20,000 30,000 0", 8_00_000, 30_000, 20_000, 20_000, 0),
    ("9 lac 40,000 30,000 10,000 30,000 40,000 0", 9_00_000, 40_000, 30_000, 30_000, 0),
    ("10 lac 50,000 40,000 10,000 40,000 50,000 0", 10_00_000, 50_000, 40_000, 40_000, 0),
    ("11 lac 65,000 50,000 15,000 50,000 65,000 0", 11_00_000, 65_000, 50_000, 50_000, 0),
    ("12 lac 80,000 60,000 20,000 60,000 80,000 0", 12_00_000, 80_000, 60_000, 60_000, 0),
    ("16 lac 1,70,000 1,20,000 50,000 0 50,000 1,20,000", 16_00_000, 1_70_000, 1_20_000, 0, 1_20_000),
    ("20 lac 2,90,000 2,00,000 90,000 0 90,000 2,00,000", 20_00_000, 2_90_000, 2_00_000, 0, 2_00_000),
    ("24 lac 4,10,000 3,00,000 1,10,000 0 1,10,000 3,00,000", 24_00_000, 4_10_000, 3_00_000, 0, 3_00_000),
    ("50 lac 11,90,000 10,80,000 1,10,000 0 1,10,000 10,80,000", 50_00_000, 11_90_000, 10_80_000, 0, 10_80_000),
])
def test_the_new_regimes_tax_is_the_budget_speechs(words, income, tax_2024_25, tax_2025_26, rebate, after):
    published(SPEECH_2025, words)

    def new_regime(fy):
        return ITREngine().compute(ITRComputeRequest(fy=fy, use_new_regime=True, other_income_paise=income * RS))

    before = new_regime("2024-25")
    assert (before.tax_before_cess_paise, before.rebate_87a_paise) == (tax_2024_25 * RS, 0)        # every one of the nine is above Rs 7 lakh
    # 2026-27 is on the same slabs and the same rebate (sections 202 and 156 of the 2025 Act).
    for fy in ("2025-26", "2026-27"):
        r = new_regime(fy)
        assert (r.rebate_87a_paise, r.tax_before_cess_paise) == (rebate * RS, after * RS)
        assert r.rebate_87a_paise + r.tax_before_cess_paise == tax_2025_26 * RS


# ── The register ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_register_names_every_case_and_every_file_it_names_is_held():
    register = REGISTER.read_text(encoding="utf-8")
    here = Path(__file__).read_text(encoding="utf-8")
    cases = [n for n in re.findall(r"^def (test_\w+)", here, re.M) if not n.startswith("test_the_" + "register")]
    assert len(cases) >= 14
    assert not [n for n in cases if f"`{n}`" not in register], "a case is not in docs/compliance/published-examples.md"
    named = re.findall(r"`((?:[\w-]+/)+[\w.-]+\.txt)`", register)
    assert len(named) > 12 and not [n for n in named if not (SOURCES / n).is_file()]
    for name in re.findall(r"`(test_\w+\.py)`", register):
        assert (REPO / "apps/api/tests" / name).is_file(), name
    # What has no published example says so, and is not left out.
    unheld = register.split("## Rules with no published example")[1]
    assert len(re.findall(r"^\| ", unheld, re.M)) > 12
