"""The nightly books check finds a supplier nobody marked for TDS who nears, or passes, a TDS limit (POST-A-090, the last part), and stays
quiet on the ordinary case. The limits are `domain/tds/section_rates`'s, so nothing here writes one that the rate table does not hold."""
from __future__ import annotations

from datetime import date

import pytest

import services.reconciliation_service as rs
from core.brand import PRODUCT_NAME
from domain.tds import nothing_withheld as nw
from domain.tds import section_rates as sr
from services import tds_nothing_withheld_service as svc
from tests.e2e_harness import FakeDB

FIRM, CLIENT = "FIRM-A", "CLI-A"
AS_OF = date(2026, 11, 16)
FY = "2026-27"
PROFESSIONAL = sr.tds_rates_for(FY).sections["194J"].aggregate_threshold_paise
RENT = sr.tds_rates_for(FY).sections["194I"].single_threshold_paise
CONTRACT_ONE = sr.tds_rates_for(FY).sections["194C"].single_threshold_paise
CONTRACT_YEAR = sr.tds_rates_for(FY).sections["194C"].aggregate_threshold_paise


# ── what a ledger's name says ────────────────────────────────────────────────

@pytest.mark.parametrize("name, section", [
    ("Office Rent", "194I"), ("Professional Fees Paid", "194J"), ("Legal & Professional Charges", "194J"), ("Audit Fees", "194J"),
    ("Commission Paid", "194H"), ("Brokerage", "194H"), ("Interest on Loans", "194A"), ("Job Work Charges", "194C"),
    ("Labour Contract Charges", "194C"), ("Freight Inward", "194C"), ("Advertisement Expenses", "194C"),
    # A levy, a provision and a bank's charge are none of them, and neither is a name that says nothing or two things.
    ("Professional Tax", None), ("Interest on GST", None), ("Bank Commission", None), ("Interest on Bank Loan", None),
    ("Current Account Charges", None), ("Repairs and Maintenance", None), ("Office Expenses", None), ("Commission and Professional Fees", None),
    ("", None), (None, None),
])
def test_a_ledgers_name_says_one_kind_of_payment_or_none(name, section):
    assert nw.section_for_ledger(name) == section


# ── against the books ────────────────────────────────────────────────────────

@pytest.fixture
def books(monkeypatch):
    from core import db_provider
    db = FakeDB()
    monkeypatch.setattr(db_provider, "privileged_for", lambda d: d)
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "entity_type": "Private Limited"})
    for account_id, name, kind in (("A-FEES", "Professional Fees Paid", "Expense"), ("A-RENT", "Office Rent", "Expense"), ("A-JOB", "Job Work Charges", "Expense"),
                                   ("A-MISC", "Office Expenses", "Expense"), ("A-INT", "Interest on Loans", "Expense"), ("A-INC", "Rent Received", "Revenue")):
        db.seed("chart_of_accounts", {"id": account_id, "firm_id": FIRM, "client_id": None, "account_name": name, "account_type": kind})

    class Books:
        n = 0

        def vendor(self, vendor_id="V1", **over):
            db.seed("vendors", {"id": vendor_id, "firm_id": FIRM, "client_id": CLIENT, "name": "Sharma and Co", "pan": None, "is_active": True, "tds_applicable": False, "tds_section": None,
                                "residential_status": "resident", "interest_threshold_class": None, "interest_payee_institution": None, **over})

        def bill(self, paise, account="A-FEES", on="2026-08-10", vendor_id="V1", **over):
            self.n += 1
            bill_id = f"B{self.n}"
            db.seed("purchase_bills", {"id": bill_id, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": vendor_id, "bill_date": on, "taxable_amount_paise": paise, "tds_section": None,
                                       "tds_paise": 0, "tds_advance_adjusted_paise": 0, "rent_month_from": None, "rent_month_count": None, "is_opening": False, "status": "received",
                                       "deleted_at": None, **over})
            db.seed("purchase_bill_lines", {"id": f"L{self.n}", "bill_id": bill_id, "expense_account_id": account, "taxable_amount_paise": paise})

        def find(self, as_of=AS_OF):
            return svc.find(db, firm_id=FIRM, client_id=CLIENT, as_of=as_of)

    b = Books()
    b.db = db
    return b


def test_a_bill_in_dollars_counts_in_rupees(books):
    """Its lines are kept in dollars: a fee of USD 1,000 is Rs. 83,500 against the limit, not Rs. 1,000."""
    books.vendor()
    books.bill(83_500_00, txn_currency="USD", txn_taxable=1_000_00)
    books.db.table("purchase_bill_lines").update({"taxable_amount_paise": 1_000_00}).eq("bill_id", "B1").execute()
    (x,) = books.find()
    assert x.amount_paise == 83_500_00 and x.level == ("over" if 83_500_00 > PROFESSIONAL else "near")


def test_fees_past_the_years_limit_with_nothing_withheld_are_found(books):
    books.vendor()
    books.bill(PROFESSIONAL // 2 + 100)
    books.bill(PROFESSIONAL // 2 + 100, on="2026-09-10")
    (x,) = books.find()
    assert (x.section, x.level, x.amount_paise) == ("194J", "over", PROFESSIONAL + 200)
    assert x.summary == ("Sharma and Co: ₹50,002 in FY 2026-27, above the year's limit of ₹50,000, with no TDS deducted (booked to Professional Fees Paid, which "
                         "reads as s.393(1) of the Income-tax Act 2025 (§194J)). If TDS applies it is overdue, and 30% of the expense may not be deductible for "
                         "income tax.")
    assert x.also_could_be == f"It may also be that the payment is not of that kind, or that the tax was deducted and recorded outside {PRODUCT_NAME}."


def test_a_year_close_to_the_limit_is_said_before_it_is_passed(books):
    books.vendor()
    books.bill(PROFESSIONAL * nw.NEAR_PERCENT // 100)
    (x,) = books.find()
    assert x.level == "near" and "close to the year's limit" in x.summary and "overdue" not in x.summary


def test_the_ordinary_supplier_is_left_alone(books):
    books.vendor()
    books.bill(PROFESSIONAL * nw.NEAR_PERCENT // 100 - 100)              # not near
    books.bill(PROFESSIONAL * 9, account="A-MISC")                        # the ledger does not say what it is
    books.bill(PROFESSIONAL * 9, status="draft")                          # credited to nobody yet
    books.bill(PROFESSIONAL * 9, status="cancelled")
    books.bill(PROFESSIONAL * 9, on="2025-08-10")                         # another year
    books.bill(PROFESSIONAL * 9, is_opening=True)                         # brought over: its TDS was the old books'
    books.vendor("V2", tds_applicable=True, tds_section="194J")           # the engine deals with a marked supplier on every bill
    books.bill(PROFESSIONAL * 9, vendor_id="V2")
    books.vendor("V3", residential_status="non_resident")                 # s.195 has no limit
    books.bill(PROFESSIONAL * 9, vendor_id="V3")
    assert books.find() == []


def test_two_records_of_one_person_are_one_year(books):
    half = PROFESSIONAL // 2 + 100
    books.vendor("V1", pan="ABCPK1234L")
    books.vendor("V2", pan="ABCPK1234L")
    books.bill(half, vendor_id="V1")
    books.bill(half, vendor_id="V2")
    (x,) = books.find()
    assert x.amount_paise == 2 * half


def test_two_suppliers_with_no_pan_are_two_people(books):
    books.vendor("V1")
    books.vendor("V2")
    books.bill(PROFESSIONAL // 2 + 100, vendor_id="V1")
    books.bill(PROFESSIONAL // 2 + 100, vendor_id="V2")
    assert books.find() == []


def test_what_was_bought_for_cash_is_each_sellers_own_and_adds_up_to_no_ones_year(books):
    """The one supplier for purchases made for cash stands for many sellers (POST-A-952): the year's limit is each one's, and one bill is one of them."""
    books.vendor("V1", name="Cash purchases")
    for _ in range(6):
        books.bill(CONTRACT_ONE, account="A-JOB")
    assert 6 * CONTRACT_ONE > CONTRACT_YEAR and books.find() == []
    books.bill(CONTRACT_ONE + 100, account="A-JOB", on="2026-10-01")
    (x,) = books.find()
    assert x.amount_paise == CONTRACT_ONE + 100 and "one bill of" in x.summary


def test_one_contract_bill_past_the_single_limit_is_found_and_a_small_one_is_not(books):
    books.vendor()
    books.bill(CONTRACT_ONE, account="A-JOB")
    assert books.find() == []
    books.bill(CONTRACT_ONE + 100, account="A-JOB", on="2026-10-01")
    (x,) = books.find()
    assert (x.section, x.amount_paise) == ("194C", CONTRACT_ONE + 100) and "one bill of" in x.summary and 2 * CONTRACT_ONE < CONTRACT_YEAR


def test_rent_is_measured_by_the_month_it_is_for(books):
    books.vendor()
    for month in ("06", "07", "08"):
        books.bill(RENT, account="A-RENT", on=f"2026-{month}-05")          # at the limit each month, and far past it in the year
    assert books.find() == []
    # One bill for a quarter is three months' rent, and is within the limit for each of them.
    books.bill(3 * RENT, account="A-RENT", on="2026-09-05", rent_month_from="2026-09-01", rent_month_count=3)
    assert books.find() == []
    books.bill(100, account="A-RENT", on="2026-08-20")
    (x,) = books.find()
    assert x.section == "194I" and "for August 2026, above the limit of ₹50,000 a month" in x.summary


def test_the_section_on_the_suppliers_own_record_is_used_whatever_the_ledger_is_called(books):
    books.vendor(tds_section="194J(B)")
    books.bill(PROFESSIONAL + 100, account="A-MISC")
    (x,) = books.find()
    assert x.section == "194J(B)" and "the supplier's record names" in x.summary


def test_tax_already_withheld_from_the_person_silences_it(books):
    books.vendor()
    books.bill(PROFESSIONAL + 100)
    assert len(books.find()) == 1
    # A deduction typed on the TDS screen for the same supplier under the same section.
    books.db.seed("tds_deductions", {"id": "T1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "V1", "section": "194J", "transaction_date": "2026-08-10",
                                     "payment_amount_paise": PROFESSIONAL + 100, "tds_paise": 5_000_00, "financial_year": FY, "deductee_pan": None, "deleted_at": None})
    assert books.find() == []


def test_what_the_old_books_credited_this_year_counts(books):
    books.vendor()
    books.bill(PROFESSIONAL // 2)
    assert books.find() == []
    books.db.seed("vendor_tds_carried_in", {"id": "C1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "V1", "financial_year": FY, "section": "194J",
                                            "credited_paise": PROFESSIONAL, "tds_paise": 0, "up_to": "2026-07-31"})
    (x,) = books.find()
    assert x.amount_paise == PROFESSIONAL + PROFESSIONAL // 2


def test_interest_to_a_named_institution_is_left_alone(books):
    books.vendor(interest_payee_institution="banking_company")
    books.vendor("V2")
    books.bill(9_00_000_00, account="A-INT", vendor_id="V1")
    assert books.find() == []
    books.bill(9_00_000_00, account="A-INT", vendor_id="V2")
    assert [x.section for x in books.find()] == ["194A"]


def test_a_senior_citizens_deposit_has_the_limit_recorded_for_it(books):
    klass = sr.THRESHOLD_CLASS_BANK_DEPOSIT_SENIOR
    own = sr.tds_rates_for(FY).sections["194A"].class_thresholds_paise[klass]
    books.vendor(interest_threshold_class=klass)
    books.bill(own * nw.NEAR_PERCENT // 100 - 100, account="A-INT")
    assert books.find() == []
    books.bill(own, account="A-INT", on="2026-10-01")
    assert books.find()[0].level == "over"


def test_a_directors_fee_has_no_limit_and_says_so(books):
    books.vendor(tds_section=sr.DIRECTOR_FEE_KEY)
    books.bill(1_000_00, account="A-MISC")
    (x,) = books.find()
    assert x.level == "over" and "which has no limit below which TDS is not due" in x.summary


def test_an_individual_payer_is_told_the_client_may_not_have_to_deduct(books):
    books.db.rows("clients")[0]["entity_type"] = "Proprietorship"
    books.vendor()
    books.bill(PROFESSIONAL + 100)
    assert "an individual or a Hindu undivided family whose turnover" in books.find()[0].also_could_be


def test_in_april_the_year_just_ended_is_checked_too(books):
    assert nw.years_to_check(date(2027, 4, 30)) == ["2026-27", "2027-28"]
    assert nw.years_to_check(date(2027, 5, 1)) == ["2027-28"]
    books.vendor()
    books.bill(PROFESSIONAL + 100, on="2027-03-20")
    assert len(books.find(as_of=date(2027, 4, 5))) == 1
    assert books.find(as_of=date(2027, 5, 5)) == []


def test_a_client_with_no_such_ledger_reads_no_bill(books, monkeypatch):
    for row in books.db.rows("chart_of_accounts"):
        row["account_name"] = "Office Expenses"
    books.vendor()
    real, read = books.db.table, []
    monkeypatch.setattr(books.db, "table", lambda name: (read.append(name), real(name))[1])
    assert books.find() == [] and set(read) == {"chart_of_accounts", "vendors"}


def test_the_nightly_check_files_it_as_a_warning_with_its_innocent_reading(books, monkeypatch):
    monkeypatch.setattr("core.ist_clock.ist_today", lambda: AS_OF)
    books.vendor()
    books.bill(PROFESSIONAL + 100)
    assert rs.check_tds_limits_with_nothing_withheld in rs._CHECKS and nw.KIND in rs.HEURISTIC_CHECKS
    (f,) = rs.check_tds_limits_with_nothing_withheld(books.db, FIRM, CLIENT, {})
    assert (f["check_name"], f["severity"], f["amount_paise"]) == (nw.KIND, "warning", PROFESSIONAL + 100)
    assert f["details"] == {"section": "194J", "financial_year": FY, "level": "over", "innocent_reading": f["details"]["innocent_reading"]}
    assert set(nw.NOT_CHECKED) <= set(rs.check_catalogue()["not_checked"])
