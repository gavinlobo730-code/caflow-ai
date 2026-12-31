"""POST-B-145: the ESI wage limit is Rs 25,000 a month for an employee recorded as a person with disability.

ESIC's Coverage page (reviewed 04-04-2025, stored): "Rs.21,000/- per month (Rs.25,000/- per month in the case of Persons with
Disability)". Payroll asked Rs 21,000 of everybody, so one paid between the two was left out of ESI and nothing said so. The page is
older than the Code on Social Security and no text under the Code states the higher limit, so the run names each person it decides.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from domain.payroll import esi_disability as ed
from domain.payroll.statutory import RATES_BY_FY
from tests import seams
from services.payroll import contributions, slip_engine

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"
FY = "2026-27"


def _text(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def _emp(**kw):
    return {**dict(id="E1", name="Meera", basic_paise=23_000_00, da_percent=0, hra_percent=0, pf_applicable=False,
                   esi_applicable=True, pt_applicable=False), **kw}


def _slip(emp, month=11, **kw):
    return slip_engine._compute_slip(emp, fy=FY, pt_month=month, **kw)


# ── the texts ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_esics_page_states_both_limits_and_the_registry_holds_them():
    assert ("effective from 01.01.2017, is Rs.21,000/- per month (Rs.25,000/- per month in the case of Persons with Disability)"
            in _text("esic-coverage-page-reviewed-2025-04-04.txt"))
    for fy, rates in RATES_BY_FY.items():
        assert (rates.esi.wage_ceiling_paise, rates.esi.disability_wage_ceiling_paise) == (21_000_00, 25_000_00), fy


def test_what_is_left_open_is_what_the_texts_leave_open():
    """The sentence on the run rests on three facts. If a text that settles it is stored, this is where that shows."""
    rules = _text("social-security-central-rules-gsr-344e-2026-05-08.txt")
    assert "State Insurance (Central) Rules, 1950" in rules and "in supersession of" in rules
    assert "25,000" not in rules, "the Central Rules now state the figure: read it and settle the open point"
    answers = _text("mole-compilation-of-faqs-four-labour-codes-and-central-rules-2026-10-25.txt")
    assert "The wage ceiling of Rs. 21000 has" in answers


# ── the month's contribution ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("basic, disabled, covered", [
    (21_000_00, False, True), (21_000_01, False, False),
    (21_000_01, True, True), (25_000_00, True, True), (25_000_01, True, False),
])
def test_the_limit_is_asked_at_the_rupee(basic, disabled, covered):
    slip = _slip(_emp(basic_paise=basic, person_with_disability=disabled))
    assert (slip["esi_employee_paise"] > 0) is covered and (slip["esi_employer_paise"] > 0) is covered


def test_both_shares_are_charged_on_the_whole_wage():
    slip = _slip(_emp(person_with_disability=True))
    assert (slip["esi_employee_paise"], slip["esi_employer_paise"]) == (173_00, 748_00)  # 0.75% and 3.25% of 23,000, each up to a rupee


def test_a_recorded_date_of_relief_says_the_same_and_the_employers_share_is_still_relieved():
    slip = _slip(_emp(esi_disability_relief_from="2026-10-01"))
    assert slip["esi_employee_paise"] == 173_00 and slip["esi_employer_paise"] == 0


def test_nobody_is_covered_because_nothing_was_recorded():
    assert not ed.recorded(_emp()) and not ed.recorded(_emp(person_with_disability=False, esi_disability_relief_from=None))
    assert _slip(_emp())["esi_employee_paise"] == 0


def test_an_employee_not_in_esi_is_not_brought_in_by_the_record():
    assert _slip(_emp(esi_applicable=False, person_with_disability=True))["esi_employee_paise"] == 0


# ── what the run says ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _gap(emp, slip, earlier=False, fy=FY, month=11):
    return contributions._esi_higher_limit_gap(emp, slip, earlier, fy, month)


def test_the_run_names_the_person_only_the_higher_limit_keeps_in():
    emp = _emp(person_with_disability=True)
    (said,) = _gap(emp, _slip(emp))
    assert said.startswith("Meera: ESI is charged on a wage of ₹23,000")
    assert "₹25,000, not ₹21,000" in said and "04 Apr 2025" in said and "check it with ESIC" in said


def test_it_says_nothing_where_the_higher_limit_decides_nothing():
    within = _emp(basic_paise=20_000_00, person_with_disability=True)
    assert _gap(within, _slip(within)) == []
    out = _emp(basic_paise=26_000_00, person_with_disability=True)
    assert _gap(out, _slip(out)) == []
    ordinary = _emp()
    assert _gap(ordinary, _slip(ordinary, esi_covered_at_period_start=True)) == []


def test_it_is_said_once_a_contribution_period_and_not_of_a_month_before_the_code():
    emp = _emp(person_with_disability=True)
    slip = _slip(emp)
    assert _gap(emp, slip, earlier=True) == []
    assert _gap(emp, slip, fy="2025-26", month=10) == [] and len(_gap(emp, slip, fy="2025-26", month=11)) == 1


def test_the_draft_and_the_release_both_ask_it():
    src = seams.joined("payroll")
    assert src.count("gaps.extend(_esi_higher_limit_gap(") == 2
    assert '"esi_applicable, esi_disability_relief_from, person_with_disability, lwf_left_out_as")' in src, "the release reads the recorded fact"


def test_a_one_off_payment_is_judged_against_the_persons_own_limit():
    slip = {"pf_wages_rule_applied": True, "esi_employee_paise": 1, "pf_wages_paise": 24_000_00}
    assert contributions._esi_one_off_gap(_emp(person_with_disability=True), slip, False, FY) == []
    assert len(contributions._esi_one_off_gap(_emp(), slip, False, FY)) == 1


# ── recording it ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_two_doors_take_it_and_a_date_of_relief_records_it():
    from models.payroll import EmployeeIn, EmployeeUpdateIn
    new = EmployeeIn(client_id="C1", name="Meera", basic_paise=1, esi_disability_relief_from="2026-10-01")
    assert new.person_with_disability is True
    edit = EmployeeUpdateIn(esi_disability_relief_from="2026-10-01")
    assert edit.model_dump(exclude_unset=True)["person_with_disability"] is True
    assert "person_with_disability" not in EmployeeUpdateIn(name="Meera").model_dump(exclude_unset=True), "an edit of a name says nothing of it"
    assert EmployeeIn(client_id="C1", name="Meera", basic_paise=1).person_with_disability is False
    for model in (lambda **k: EmployeeIn(client_id="C1", name="Meera", basic_paise=1, **k), EmployeeUpdateIn):
        with pytest.raises(ValueError, match="only for an employee with a disability"):
            model(esi_disability_relief_from="2026-10-01", person_with_disability=False)


def test_the_import_file_may_say_it_and_leaves_it_alone_when_it_does_not():
    from domain.payroll import employee_import as imp
    assert ("person_with_disability", False) in imp.COLUMNS
    assert imp.COLUMN_FIELDS["person_with_disability"] == ("person_with_disability",)
