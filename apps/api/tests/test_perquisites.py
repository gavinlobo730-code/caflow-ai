"""
Perquisites — valued under Rule 3 of the Income-tax Rules 1962 to FY 2025-26 and Rule 15 of the Income-tax Rules 2026 after it.
"""
import re
from pathlib import Path

import pytest

from domain.payroll import perquisites as P
from domain.payroll import sbi_loan_rates as SBI

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
OLD, NEW = "2025-26", "2026-27"

SALARY = 10_00_000 * 100      # Rule 3's "salary", not gross and not §17(1)


# ── Rule 3(1): accommodation ─────────────────────────────────────────────────

def test_the_2023_rates_apply_from_2024_25():
    """Notification 65/2023 of 18-08-2023 substituted 15/10/7.5 per cent on
    25-lakh and 10-lakh thresholds with 10/7.5/5 on 40-lakh and 15-lakh ones,
    taken from the 2011 census. A payroll still on the old table over-values the
    perquisite by half."""
    for pop, expected_bps in ((50, 1000), (20, 750), (5, 500)):
        p, _ = P.value_accommodation(fy="2025-26", salary_for_rule_3_paise=SALARY,
                                     population_lakh=pop)
        assert p.value_paise == SALARY * expected_bps // 10000, pop


def test_a_year_before_the_amendment_uses_the_old_table():
    """The rates are FY-versioned rather than constants, so a valuation for a
    closed year is done at the rates that applied to it."""
    p, _ = P.value_accommodation(fy="2022-23", salary_for_rule_3_paise=SALARY,
                                 population_lakh=50)
    assert p.value_paise == SALARY * 1500 // 10000
    assert "pre-2023 rates" in p.note


def test_the_transition_year_is_flagged_rather_than_guessed():
    """The notification took effect on 01-09-2023, part way through FY 2023-24.
    A full-year valuation needs apportioning, and silently choosing one table
    would be a decision nobody made."""
    _, gaps = P.value_accommodation(fy="2023-24", salary_for_rule_3_paise=SALARY,
                                    population_lakh=50)
    assert any("01-09-2023" in g and "apportioning" in g for g in gaps)


def test_the_table_held_is_the_one_from_1_september_2023_and_an_earlier_years_rates_say_they_were_not_read():
    """The stored rule 3(1) carries Table I as substituted "by the IT (Eighteenth Amdt.) Rules, 2023, w.e.f. 1-9-2023": 10%, 7.5% and
    5% by the 2011 census. The rule before it is held only as CBDT's Circular 17/2014 states it for FY 2014-15, so an earlier year's
    answer says that, and the transition year's sentence names the amending Rules the stored text names (it named a notification number nobody had read)."""
    rules = re.sub(r"\s+", " ", " ".join(
        f.read_text(encoding="utf-8") for f in sorted((SOURCES / "income-tax").glob("income-tax-rules-1962-part-*.txt"))))
    table = rules[rules.index("(1) The value of residential accommodation provided by the employer"):][:2600]
    assert "Substituted by the IT (Eighteenth Amdt.) Rules, 2023, w.e.f. 1-9-2023" in rules
    assert "(i) 10% of salary in cities having" in table and "population exceeding 40 lakhs" in table and "as per 2011 census" in table
    assert "(ii) 7.5% of salary in cities having" in table and "(iii) 5% of salary in other areas" in table
    assert "15% of salary" not in table and "2001 census" not in table

    _, old = P.value_accommodation(fy="2022-23", salary_for_rule_3_paise=SALARY, population_lakh=50)
    assert any("as CBDT's Circular 17/2014 states the rule for FY 2014-15" in g and "2001 census" in g for g in old)
    _, mid = P.value_accommodation(fy="2023-24", salary_for_rule_3_paise=SALARY, population_lakh=50)
    assert any("The Income-tax (Eighteenth Amendment) Rules, 2023 substituted" in g for g in mid)
    assert not any("Notification 65/2023" in g for g in mid)
    _, now = P.value_accommodation(fy="2025-26", salary_for_rule_3_paise=SALARY, population_lakh=50)
    assert not any("Circular 17/2014" in g for g in now)
    dear, leased = P.value_accommodation(fy="2022-23", salary_for_rule_3_paise=SALARY, population_lakh=50,
                                      employer_owns=False, actual_lease_rent_paise=60_000 * 100)
    assert any("The 15% of salary used for a leased house for a year before 01-09-2023" in g for g in leased)
    assert dear.value_paise == min(60_000 * 100, SALARY * 1500 // 10000)
    circular = re.sub(r"\s+", " ", (SOURCES / "income-tax/cbdt-circular-17-2014-salary-tds.txt").read_text(encoding="utf-8"))
    assert "The prescribed rate is 15% of the salary or the actual amount of lease rental payable by the employer, whichever is lower" in circular
    assert "1 Exceeds 25 lakh 15% of salary 2 Exceeds 10 lakhs but does not exceed 25 lakhs 10% of salary 3 For other places 7.5 % of salary" in circular
    lease = rules[rules.index("(b) where the accommodation is taken"):][:420]
    assert "Actual amount of lease rental paid or" in lease and "payable by the employer or 10% of" in lease and "salary, whichever is lower" in lease


def test_leased_accommodation_is_the_lower_of_rent_and_ten_percent():
    cheap, _ = P.value_accommodation(
        fy="2025-26", salary_for_rule_3_paise=SALARY, population_lakh=50,
        employer_owns=False, actual_lease_rent_paise=60_000 * 100)
    assert cheap.value_paise == 60_000 * 100          # the rent is lower

    dear, _ = P.value_accommodation(
        fy="2025-26", salary_for_rule_3_paise=SALARY, population_lakh=50,
        employer_owns=False, actual_lease_rent_paise=6_00_000 * 100)
    assert dear.value_paise == SALARY * 1000 // 10000  # 10% of salary is lower


def test_rent_paid_by_the_employee_reduces_the_value():
    p, _ = P.value_accommodation(
        fy="2025-26", salary_for_rule_3_paise=SALARY, population_lakh=50,
        rent_recovered_from_employee_paise=40_000 * 100)
    assert p.value_paise == SALARY * 1000 // 10000 - 40_000 * 100


def test_part_year_accommodation_is_apportioned():
    p, _ = P.value_accommodation(fy="2025-26", salary_for_rule_3_paise=SALARY,
                                 population_lakh=50, months=6)
    assert p.value_paise == (SALARY * 6 // 12) * 1000 // 10000


# ── Rule 3(2): motor car ─────────────────────────────────────────────────────

def test_the_car_table_is_a_monthly_figure_not_a_percentage():
    small, _ = P.value_motor_car(fy=OLD, engine_litres=1.4)
    assert small.value_paise == 1_800 * 100 * 12

    large, _ = P.value_motor_car(fy=OLD, engine_litres=2.0)
    assert large.value_paise == 2_400 * 100 * 12


def test_the_threshold_is_1_6_litres():
    assert P.value_motor_car(fy=OLD, engine_litres=1.6)[0].value_paise == 1_800 * 100 * 12
    assert P.value_motor_car(fy=OLD, engine_litres=1.61)[0].value_paise == 2_400 * 100 * 12


def test_who_bears_the_running_costs_changes_the_figure():
    employer, _ = P.value_motor_car(fy=OLD, engine_litres=1.4, employer_bears_running_costs=True)
    employee, _ = P.value_motor_car(fy=OLD, engine_litres=1.4, employer_bears_running_costs=False)
    assert employer.value_paise == 1_800 * 100 * 12
    assert employee.value_paise == 600 * 100 * 12


def test_a_driver_adds_nine_hundred_a_month():
    with_driver, _ = P.value_motor_car(fy=OLD, engine_litres=2.0, with_driver=True)
    assert with_driver.value_paise == (2_400 + 900) * 100 * 12


def test_wholly_official_use_is_nil_but_conditional():
    p, _ = P.value_motor_car(fy=OLD, wholly_official=True)
    assert p.value_paise == 0
    assert "records" in p.note


@pytest.mark.parametrize("given,asked", [
    ({}, ["running and maintenance expenditure for the year", "the car's actual cost"]),
    ({"running_expenditure_paise": 1_00_000_00}, ["the car's actual cost"]),
    ({"actual_cost_paise": 10_00_000_00}, ["running and maintenance expenditure for the year"]),
])
def test_wholly_personal_use_is_refused_not_guessed_where_a_figure_is_missing(given, asked):
    """Sl. No. 1(b) needs the actual running expenditure and the car's actual cost, and each missing one is asked for by name."""
    item, gaps = P.value_motor_car(fy=OLD, wholly_personal=True, **given)
    assert item is None and len(gaps) == 1
    assert all(a in gaps[0].split("Enter ")[1] for a in asked) and gaps[0].split("Enter ")[1].count(" and the car") == (len(asked) - 1)


@pytest.mark.parametrize("fy,rule", [(OLD, "Rule 3(2) Sl. No. 1(b)"), (NEW, "Rule 15(3) Table II Sl. No. 1(b)")])
def test_a_wholly_private_car_is_what_it_cost_to_run_plus_wear_less_what_was_charged(fy, rule):
    """Rs 96,000 of running plus 10% a year of Rs 12,00,000 for nine months (Rs 90,000), less Rs 24,000 charged; both Rules read the same."""
    p, gaps = P.value_motor_car(fy=fy, wholly_personal=True, months=9, running_expenditure_paise=96_000_00,
                                actual_cost_paise=12_00_000_00, amount_recovered_paise=24_000_00)
    assert p.value_paise == (96_000 + 90_000 - 24_000) * 100 and p.rule == rule
    assert "₹90,000.00" in p.note and gaps == []
    # nil spent is an answer, and the value never goes below nothing
    assert P.value_motor_car(fy=fy, wholly_personal=True, running_expenditure_paise=0, actual_cost_paise=0, amount_recovered_paise=5_00)[0].value_paise == 0


def test_a_private_car_the_employee_runs_is_not_in_the_table():
    item, gaps = P.value_motor_car(fy=OLD, wholly_personal=True, employer_bears_running_costs=False,
                                   running_expenditure_paise=0, actual_cost_paise=12_00_000_00)
    assert item is None and "no line" in gaps[0]


@pytest.mark.parametrize("fy,monthly", [(OLD, 1_800), (NEW, 5_000)])
def test_what_the_employee_pays_does_not_reduce_the_part_use_figure(fy, monthly):
    """THE DEFECT: it was subtracted, and "as reduced by any amount charged from the employee" stands beside 1(b) alone."""
    p, gaps = P.value_motor_car(fy=fy, engine_litres=1.4, amount_recovered_paise=12_000_00)
    assert p.value_paise == monthly * 12 * 100
    assert any("was not taken off" in g for g in gaps)


# ── Rule 3(7)(i): concessional loan ──────────────────────────────────────────

def test_the_loan_is_valued_at_the_sbi_rate_less_what_was_charged():
    p, _ = P.value_concessional_loan(
        fy=OLD,
        maximum_monthly_outstanding_paise=5_00_000 * 100,
        sbi_rate_bps_on_first_day=890,
        interest_actually_charged_paise=10_000 * 100)
    assert p.value_paise == 5_00_000 * 100 * 890 // 10000 - 10_000 * 100


def test_a_missing_sbi_rate_refuses_the_valuation():
    """The rate is published annually and is not derivable. Guessing it would
    put an invented figure in someone's Form 16."""
    item, gaps = P.value_concessional_loan(
        fy=OLD,
        maximum_monthly_outstanding_paise=5_00_000 * 100,
        sbi_rate_bps_on_first_day=None)
    assert item is None
    assert any("STATE BANK OF INDIA" in g for g in gaps)


def test_twenty_thousand_or_less_is_outside_the_charge():
    p, _ = P.value_concessional_loan(
        fy=OLD,
        maximum_monthly_outstanding_paise=20_000 * 100,
        sbi_rate_bps_on_first_day=890)
    assert p.value_paise == 0


def test_a_loan_for_a_specified_disease_is_outside_the_charge():
    p, _ = P.value_concessional_loan(
        fy=OLD,
        maximum_monthly_outstanding_paise=5_00_000 * 100,
        sbi_rate_bps_on_first_day=890, for_specified_disease=True)
    assert p.value_paise == 0
    assert "rule 3A" in p.note


# ── Rule 3(7)(iii) and (iv): the small ones ──────────────────────────────────

def test_meals_are_exempt_to_fifty_rupees_each():
    p = P.value_meals(fy=OLD, meals_provided=200, cost_per_meal_paise=80 * 100)
    assert p.value_paise == 30 * 100 * 200

    assert P.value_meals(fy=OLD, meals_provided=200, cost_per_meal_paise=45 * 100).value_paise == 0


def test_gifts_are_nil_below_the_limit_and_the_whole_amount_once_they_reach_it():
    """The rule's value is "the sum equal to the amount of such gift", nil where the aggregate is "below" the limit: a threshold,
    not a deduction. So ₹5,000 exactly is charged, and as to the whole of it."""
    assert P.value_gifts(fy=OLD, total_gifts_paise=4_999 * 100).value_paise == 0
    assert P.value_gifts(fy=OLD, total_gifts_paise=5_000 * 100).value_paise == 5_000 * 100
    whole = P.value_gifts(fy=OLD, total_gifts_paise=6_000 * 100)
    assert whole.value_paise == 6_000 * 100
    assert "₹1,000" in whole.note                       # the other figure is stated, not chosen


def test_charging_only_the_excess_of_gifts_is_the_cas_choice_and_says_what_the_rule_says():
    p = P.value_gifts(fy=OLD, total_gifts_paise=6_000 * 100, only_the_excess=True)
    assert p.value_paise == 1_000 * 100
    assert "₹6,000" in p.note and "as chosen" in p.note


# ── From FY 2026-27: rule 15 of the Income-tax Rules 2026 ─────────────────────

@pytest.mark.parametrize("kw, monthly", [
    (dict(engine_litres=1.4), 5_000), (dict(engine_litres=2.0), 7_000),
    (dict(engine_litres=1.4, employer_bears_running_costs=False), 2_000),
    (dict(engine_litres=2.0, employer_bears_running_costs=False), 3_000),
    (dict(engine_litres=1.4, with_driver=True), 8_000), (dict(engine_litres=2.0, with_driver=True), 10_000),
])
def test_the_2026_car_table(kw, monthly):
    p, _ = P.value_motor_car(fy=NEW, **kw)
    assert p.value_paise == monthly * 100 * 12
    assert p.rule == "Rule 15(3)"


def test_an_electric_car_is_with_the_smaller_engines_only_from_2026():
    new, gaps = P.value_motor_car(fy=NEW, engine_litres=2.0, is_electric=True)
    assert (new.value_paise, gaps) == (5_000 * 100 * 12, [])
    old, gaps = P.value_motor_car(fy=OLD, engine_litres=2.0, is_electric=True)
    assert old.value_paise == 2_400 * 100 * 12
    assert any("electric" in g for g in gaps)


def test_the_2026_loan_meal_and_gift_limits():
    def loan(fy, rupees):
        return P.value_concessional_loan(fy=fy, maximum_monthly_outstanding_paise=rupees * 100, sbi_rate_bps_on_first_day=890)[0]
    assert loan(NEW, 2_00_000).value_paise == 0 and "₹2,00,000" in loan(NEW, 2_00_000).note
    assert loan(NEW, 2_00_001).value_paise > 0
    assert loan(OLD, 2_00_000).value_paise > 0                    # the 1962 limit is ₹20,000
    assert P.value_meals(fy=NEW, meals_provided=10, cost_per_meal_paise=250 * 100).value_paise == 50 * 100 * 10
    assert P.value_gifts(fy=NEW, total_gifts_paise=14_999 * 100).value_paise == 0
    assert P.value_gifts(fy=NEW, total_gifts_paise=15_000 * 100).value_paise == 15_000 * 100


def test_the_disease_rule_and_every_reference_are_the_years_own():
    p, _ = P.value_concessional_loan(fy=NEW, maximum_monthly_outstanding_paise=5_00_000 * 100,
                                     sbi_rate_bps_on_first_day=890, for_specified_disease=True)
    assert "rule 18" in p.note
    acc, _ = P.value_accommodation(fy=NEW, salary_for_rule_3_paise=SALARY, population_lakh=50)
    assert (acc.value_paise, acc.rule) == (SALARY // 10, "Rule 15(2)")
    assert "Cost Inflation Index" in acc.note                     # the cap for a second year is said, not worked out
    assert "Rule 15(5)" in P.loan_notice(NEW) and "₹2,00,000" in P.loan_notice(NEW)
    assert "Rule 3(7)(i)" in P.loan_notice(OLD) and "₹20,000" in P.loan_notice(OLD)


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_figures_are_the_stored_rules():
    new = _flat("income-tax/income-tax-rules-2026-pages-001-100.txt")
    for words in ("Rs. 5,000 (plus Rs. 3,000, if chauffeur", "Rs. 7,000 (plus Rs. 3,000, if chauffeur",
                  "Rs. 2,000 (plus Rs. 3,000, if chauffeur", "Rs. 3,000 (plus Rs. 3,000, if chauffeur",
                  "exceeding Rs. 2,00,000 in the aggregate", "exceed Rs. 200 per meal", "is below Rs. 15,000 in",
                  "1.6 litres or the motor car is an electric vehicle"):
        assert words in new, words
    old = _flat("income-tax/income-tax-rules-1962-part-1.txt")
    for words in ("Rs. 1,800 (plus Rs. 900, if chauffeur", "Rs. 2,400 (plus Rs. 900, if chauffeur",
                  "does not exceed fifty rupees per meal", "is below five thousand rupees in the aggregate"):
        assert words in old, words


# ── What SBI published for the first day of the year (POST-A-761) ─────────────

@pytest.mark.parametrize("fy, said", [("2026-27", ("Home loan 7.25%", "Personal loan 10.00% to 15.00%", "1 April 2026")),
                                      ("2025-26", ("Home loan 8.25%", "Personal loan 10.30% to 15.30%", "1 April 2025"))])
def test_a_loan_with_no_rate_lists_what_sbi_published_for_the_year_and_chooses_none(fy, said):
    item, gaps = P.value_concessional_loan(fy=fy, maximum_monthly_outstanding_paise=5_00_000 * 100, sbi_rate_bps_on_first_day=None)
    assert item is None
    for words in said:
        assert words in gaps[0]


def test_a_year_sbis_table_is_not_transcribed_for_is_said():
    assert "are not held here" in SBI.rates_sentence("2023-24")
    assert "%" not in SBI.rates_sentence("2023-24")


def test_every_sbi_figure_is_in_the_stored_page():
    """Each figure of the table, against the stored copy of the page it was read from, inside that year's own part of it."""
    text = (SOURCES / "sbi" / "interest-rates-perquisite-calculation-2026-12-22.txt").read_text(encoding="utf-8")
    for fy, rates in SBI.RATES_BY_FY.items():
        part = text.split(f"== AS ON 1 APRIL {fy[:4]} ==")[1].split("== AS ON")[0]
        for r in rates:
            assert f"{r.low_bps / 100:.2f}%" in part and f"{r.high_bps / 100:.2f}%" in part, (fy, r)
