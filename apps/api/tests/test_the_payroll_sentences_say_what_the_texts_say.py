"""Sentences of the payroll engine that were read against the stored texts and corrected (POST-A-732, the payroll pass, 25-12-2026).

Each test names the text and then the sentence, so a later edit that brings the old wording back fails beside the words that settle it.
The arrears relief and the house valuation are held in their own test files (test_arrears_section_89.py, test_perquisites.py).
"""
import re
from datetime import date
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
WEB = Path(__file__).resolve().parents[2] / "web"


def text(folder: str, pattern: str) -> str:
    return re.sub(r"\s+", " ", " ".join(p.read_text(encoding="utf-8") for p in sorted((SOURCES / folder).glob(pattern))))


def test_a_house_property_loss_under_the_new_regime_is_barred_by_sub_clause_ii_b():
    """Section 115BAC(2): "(ii) without set off of any loss,— ... (b) under the head "Income from house property" with any other head of
    income". The notice cited sub-clause (i), which is the list of deductions."""
    from domain.payroll import declarations as d
    act = text("income-tax", "ita-1961-pages-0*.txt")
    assert re.search(r'\(ii\) without set off of any loss,— \(a\) carried forward or depreciation from any earlier assessment year.{0,160}'
                     r'\(b\) under the head .Income from house property. with any other head of income', act)
    said = " ".join(d.notices(d.Declaration(employee_id="e", fy="2025-26", regime=d.REGIME_NEW, house_property_loss_declared_paise=1_00_000_00)))
    assert "§115BAC(2)(ii)(b) bars setting it against salary under the new regime" in said
    assert "§115BAC(2)(i) bars" not in said


def test_the_two_debits_of_payroll_cost_are_named_where_schedule_iii_names_them():
    """Schedule III, Division I, Part II, general instructions, paragraph 5(i)(a): "Employee Benefits Expense [showing separately
    (i) salaries and wages, (ii) contribution to provident and other funds, ...]". The sentence cited "Part II (a) and (b)", and (b) of
    that paragraph is depreciation."""
    from domain.payroll import department_cost as c
    schedule = text("companies-act", "companies-act-2013-schedule-iii.txt")
    assert ("(i) (a) Employee Benefits Expense [showing separately (i) salaries and wages, (ii) contribution to provident and other funds, "
            "(iii) expense on Employee Stock Option Scheme (ESOP) and Employee Stock Purchase Plan (ESPP), (iv) staff welfare expenses]. "
            "(b) Depreciation and amortisation expense;") in schedule
    assert "Schedule III Division I Part II, paragraph 5(i)(a): salaries and wages, and contribution to provident and other funds" in c.TWO_DEBITS
    assert "Part II (a) and (b)" not in c.TWO_DEBITS


def test_the_gratuity_wage_is_described_as_the_pay_recorded_here_and_not_as_the_whole_of_section_2_88():
    """Section 2(88) of the Code on Social Security leaves out eleven things, (a) to (k). House rent allowance is (f) and a travelling
    concession is in (d); the sentence used to say the Code's wages are "everything paid except" those two."""
    from domain.payroll import gratuity as g
    code = text("labour-codes", "code-on-social-security-2020.txt")
    wages = code[code.index('(88) "wages" means all remuneration'):][:2300]
    for clause in ("(d) any conveyance allowance or the value of any travelling concession;", "(f) house rent allowance;",
                   "(h) any overtime allowance;", "(i) any commission payable to the employee;",
                   "(a) any bonus payable under any law for the time being in force"):
        assert clause in wages, clause
    out = g.compute(basic_plus_da_paise=40_000_00, joining=date(2015, 4, 1), leaving=date(2026, 3, 31), code_wages_paise=50_000_00)
    said = " ".join(str(v) for v in vars(out).values())
    assert "Of the monthly pay recorded here they are everything except house rent allowance and travel concession" in said
    assert "They are everything paid except" not in said
    page = (WEB / "app" / "payroll" / "statutory" / "page.tsx").read_text(encoding="utf-8")
    assert "of the monthly pay recorded here, everything except house rent and travel concession" in re.sub(r"\s+", " ", page)


def test_the_ministrys_answer_on_incentives_is_quoted_as_it_reads():
    """Ministry of Labour, FAQs of 30-12-2025, question 3: "Performance based incentives, Employee Stock Option Plans (ESOPs), variable
    part of the component or reimbursement-based payments to the employee shall not be part of the wages". The sentence said
    "one-time payments", which the answer does not."""
    from domain.payroll import one_time_earnings as o
    faqs = text("labour-codes", "mole-faqs-on-labour-codes-2025-12-30.txt")
    assert ("Performance based incentives, Employee Stock Option Plans (ESOPs), variable part of the component or reimbursement-based "
            "payments to the employee shall not be part of the wages") in faqs
    assert "one-time" not in faqs.lower() and "one time" not in faqs.lower()
    reason = o.statutory_defaults("incentive", code_governs=True).reason
    assert "say performance-based incentives and the variable part of pay are not wages" in reason
    assert "one-time payments are not wages" not in reason


def test_the_twenty_persons_of_bonus_are_cited_to_the_code_that_now_holds_them():
    """Code on Wages, section 41(2): "the provisions of this Chapter shall apply to such establishment in which twenty or more persons
    are employed or were employed on any day during an accounting year". The register's sentence cited only "the Act ... (§1(3))", the
    1965 Act's section, for every year."""
    code = text("labour-codes", "code-on-wages-2019.txt")
    at = code.index("the provisions of this Chapter shall apply to such establishment in which twenty or more persons are employed or were "
                    "employed on any day during an accounting year")
    assert "41. (1) Nothing in this Chapter shall apply to" in code[at - 2600:at] and "CHAPTER V" in code[at:at + 260]
    source = (Path(__file__).resolve().parents[1] / "services" / "bonus_register_service.py").read_text(encoding="utf-8")
    said = re.sub(r'"\s*\n\s*"', "", source)
    assert ("Bonus reaches an establishment in which twenty or more persons are employed on any day of the accounting year "
            "(section 41(2) of the Code on Wages; section 1(3) of the Payment of Bonus Act 1965 before 21-11-2025)") in said
    assert "twenty or more persons (§1(3))" not in said


def test_the_leavers_screen_names_the_code_on_wages_for_the_bonus_a_dismissal_forfeits():
    """Code on Wages, section 29: "an employee shall be disqualified from receiving bonus under this Code, if he is dismissed from
    service for" fraud, riotous or violent behaviour, theft, misappropriation or sabotage, or conviction for sexual harassment. The
    Code repealed the Payment of Bonus Act 1965 from 21-11-2025, and the hint beside the kind of departure still named "§9 of the
    Bonus Act" alone."""
    code = text("labour-codes", "code-on-wages-2019.txt")
    assert re.search(r"29\. Notwithstanding anything contained in this Code, an employee shall be disqualified.{0,20}from receiving bonus under "
                     r"this Code, if he is dismissed from service for", code)
    drawer = re.sub(r"\s+", " ", (WEB / "components" / "payroll" / "EmployeeDrawer.tsx").read_text(encoding="utf-8"))
    assert "Section 29 of the Code on Wages (§9 of the Bonus Act before 21-11-2025) turns on dismissal" in drawer
    assert "> §9 of the Bonus Act turns on dismissal" not in drawer


def test_no_payroll_screen_says_a_chartered_accountant_must_authorise_or_submit_a_return():
    """No text held makes a chartered accountant the person who must authorise an employer's PF, ESI or salary-TDS return, or submit
    its challan. Two notices said so as if it were the law; the product's own rule is that it prepares and sends nothing."""
    for page in ("app/payroll/page.tsx", "app/payroll/statutory/page.tsx"):
        said = re.sub(r"\s+", " ", (WEB / page).read_text(encoding="utf-8"))
        assert "must be authorised by a qualified Chartered Accountant" not in said, page
        assert "submitted by a qualified Chartered Accountant" not in said, page
        assert "CA Review Required." in said, page
    assert "Nothing is sent to a portal from here." in (WEB / "app/payroll/page.tsx").read_text(encoding="utf-8")
    assert "nothing is submitted from here" in (WEB / "app/payroll/statutory/page.tsx").read_text(encoding="utf-8")
