"""The s.2(88) wage base: the 50% rule, and everything it must NOT disturb.

WHY THIS EXISTS

    Until 21-11-2025 the PF base was `basic + DA` and that was right. The Code
    on Social Security subsumed the EPF Act that day and adopts the Code on
    Wages §2(88) definition, which caps the listed exclusions at half of total
    remuneration and deems the excess to be wages.

    The failure this prevents is silent and it lands in somebody's provident
    fund: on a total of ₹28,000 split ₹10,000 basic / ₹18,000 HRA the base is
    ₹14,000 and not ₹10,000, so employee PF is ₹1,680 and not ₹1,200 — ₹480 a
    month understated on each side, with the employer short by the same again.

    Most of these tests are about what must NOT change: the ordinary salary
    structure, anyone above the ₹15,000 ceiling, and every month before
    commencement. A rule that fires when it should not would move money the
    other way, and that is just as wrong.
"""
from __future__ import annotations

from datetime import date

import pytest

from domain.payroll import wage_base
from services.payroll.slip_engine import _compute_slip


# ── the domain function ──────────────────────────────────────────────────────

GOVERNED = dict(fy_label="2025-26", month=12)   # December 2025


def test_the_documented_failure_case_is_now_computed_correctly():
    """₹28,000 as ₹10,000 basic + ₹18,000 HRA. Exclusions are 64% of total."""
    r = wage_base.compute(wage_components_paise=10_000_00,
                          excluded_components_paise=18_000_00, **GOVERNED)
    assert r.total_remuneration_paise == 28_000_00
    assert r.deemed_addback_paise == 4_000_00     # 18,000 - half of 28,000
    assert r.wages_paise == 14_000_00
    assert r.rule_applied is True
    assert r.addback_applies is True


def test_the_ordinary_structure_is_untouched():
    """basic 40% + HRA 20% + LTA 5% of ₹28,000: exclusions are 25%, well under."""
    r = wage_base.compute(
        wage_components_paise=(11_200 + 1_400 + 7_400) * 100,   # basic, medical, special
        excluded_components_paise=(5_600 + 2_400) * 100,        # HRA, LTA
        **GOVERNED)
    assert r.deemed_addback_paise == 0
    assert r.addback_applies is False
    # rule_applied says the PERIOD is governed; addback says it bit. Different
    # questions, and conflating them would hide the common case.
    assert r.rule_applied is True


def test_exactly_fifty_percent_does_not_add_back():
    """The proviso bites on EXCESS. Half is not excess."""
    r = wage_base.compute(wage_components_paise=10_000_00,
                          excluded_components_paise=10_000_00, **GOVERNED)
    assert r.deemed_addback_paise == 0
    assert r.wages_paise == 10_000_00


def test_one_paise_over_half_adds_back_one_paise():
    r = wage_base.compute(wage_components_paise=10_000_00,
                          excluded_components_paise=10_000_01, **GOVERNED)
    assert r.deemed_addback_paise == 1


# ── the period test ──────────────────────────────────────────────────────────

def test_a_month_before_commencement_reproduces_the_old_base_exactly():
    r = wage_base.compute(wage_components_paise=10_000_00,
                          excluded_components_paise=18_000_00,
                          fy_label="2025-26", month=10)     # October 2025
    assert r.rule_applied is False
    assert r.deemed_addback_paise == 0
    assert r.wages_paise == 10_000_00


def test_the_commencement_month_itself_is_governed():
    """The Codes commenced 21-11-2025, part-way through November.

    A month is paid as one thing; splitting it at the 21st would produce a wage
    base for a fortnight, which no return has a column for. The test is on the
    month END.
    """
    assert wage_base.rule_in_force("2025-26", 11) is True
    assert wage_base.rule_in_force("2025-26", 10) is False


def test_january_belongs_to_the_second_calendar_year_of_the_label():
    """FY 2025-26 runs Apr 2025 to Mar 2026, so month 1 is January 2026."""
    assert wage_base._last_day_of("2025-26", 1) == date(2026, 1, 31)
    assert wage_base._last_day_of("2025-26", 4) == date(2025, 4, 30)
    assert wage_base._last_day_of("2024-25", 2) == date(2025, 2, 28)   # non-leap
    assert wage_base._last_day_of("2023-24", 2) == date(2024, 2, 29)   # leap


@pytest.mark.parametrize("fy,month", [(None, 12), ("2025-26", None),
                                      ("", 12), ("2025-26", 0), ("2025-26", 13),
                                      ("nonsense", 12)])
def test_an_unknown_or_malformed_period_falls_back_to_the_old_rule(fy, month):
    """Not an exception, and not the new rule.

    A caller that cannot say which month it is computing must not have a rule
    applied to a period it may not govern — that would rewrite historic
    payslips. Falling back to the pre-Code base is the conservative answer.
    """
    assert wage_base.rule_in_force(fy, month) is False
    r = wage_base.compute(wage_components_paise=10_000_00,
                          excluded_components_paise=18_000_00,
                          fy_label=fy, month=month)
    assert r.wages_paise == 10_000_00


# ── the classification ───────────────────────────────────────────────────────

def test_medical_special_and_other_stay_on_the_wage_side():
    """Only HRA (clause f) and LTA (clause d) are excluded by name.

    A cash medical allowance is not clause (b), which is amenities in kind
    excluded by government order. A special allowance is not clause (e), which
    is about defraying expenses actually entailed by the job — and
    *RPFC v. Vivekananda Vidyamandir* (2019) held universally-paid allowances to
    be basic wages. Anything unclassified defaults to wages because that is the
    direction that cannot under-deduct.
    """
    emp = dict(basic_paise=10_000_00, hra_percent=0, da_percent=0,
               medical_paise=5_000_00, special_allowance_paise=8_000_00,
               other_allowances_paise=5_000_00,
               pf_applicable=True, esi_applicable=False, pt_applicable=False)
    slip = _compute_slip(emp, fy="2025-26", pt_month=12)
    # No exclusions at all, so nothing to add back and the base is everything.
    assert slip["pf_wages_addback_paise"] == 0
    assert slip["pf_wages_paise"] == 28_000_00


# ── end to end through the slip, which is where the money actually moves ─────

def _breaching_employee():
    """₹10,000 basic with HRA at 180% of it — the low-basic/high-allowance shape."""
    return dict(basic_paise=10_000_00, hra_percent=180, da_percent=0,
                pf_applicable=True, esi_applicable=False, pt_applicable=False)


def test_the_slip_deducts_the_higher_figure_for_a_governed_month():
    slip = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=12)
    assert slip["hra_paise"] == 18_000_00
    assert slip["pf_wages_paise"] == 14_000_00
    assert slip["pf_wages_addback_paise"] == 4_000_00
    assert slip["pf_wages_rule_applied"] is True
    assert slip["pf_employee_paise"] == 1_680_00        # 12% of 14,000, not 1,200


def test_the_same_employee_in_a_pre_code_month_is_unchanged():
    slip = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=10)
    assert slip["pf_wages_paise"] == 10_000_00
    assert slip["pf_wages_addback_paise"] == 0
    assert slip["pf_wages_rule_applied"] is False
    assert slip["pf_employee_paise"] == 1_200_00


def test_above_the_ceiling_the_add_back_changes_nothing():
    """₹15,000 is unchanged, and it is what bounds this whole problem.

    Basic alone already exceeds the ceiling, so `min(wages, 15000)` was giving
    the right answer before and gives the same one now.
    """
    emp = dict(basic_paise=40_000_00, hra_percent=180, da_percent=0,
               pf_applicable=True, esi_applicable=False, pt_applicable=False)
    governed = _compute_slip(emp, fy="2025-26", pt_month=12)
    before   = _compute_slip(emp, fy="2025-26", pt_month=10)
    assert governed["pf_employee_paise"] == before["pf_employee_paise"] == 1_800_00


def test_the_employer_side_moves_by_the_same_amount():
    """The under-deduction was on BOTH sides; so is the correction."""
    governed = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=12)
    before   = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=10)
    assert governed["pf_employee_paise"] - before["pf_employee_paise"] == 480_00
    assert governed["pf_employer_paise"] - before["pf_employer_paise"] == 480_00


def test_esi_follows_the_codes_wage_from_21_november_2025():
    """ESIC applies s.2(88) from 21-11-2025 (its circular of 11-12-2025) and rule 19(1) of the 2026 Central Rules
    charges ESI on "the wages payable" (POST-A-751). This test pinned ESI on gross until 18-12-2026, when the module
    called the reading unconfirmed.

    Basic Rs 10,000 and house rent Rs 10,000: the exclusions are exactly one-half, nothing is added back, and the
    wage is Rs 10,000. October 2025 is before the Code: ESI on gross, Rs 20,000.
    """
    emp = dict(basic_paise=10_000_00, hra_percent=100, da_percent=0,
               pf_applicable=False, esi_applicable=True, pt_applicable=False)
    governed = _compute_slip(emp, fy="2025-26", pt_month=12)
    before   = _compute_slip(emp, fy="2025-26", pt_month=10)
    assert before["esi_employee_paise"] == 150_00, "0.75% of Rs 20,000"
    assert governed["esi_employee_paise"] == 75_00, "0.75% of the s.2(88) wage of Rs 10,000"
    assert governed["esi_employer_paise"] == 325_00, "3.25% of Rs 10,000"


def _paid(kind, amount_paise, *, pf=False, esi=False):
    from domain.payroll.one_time_earnings import bundle
    return bundle([{"kind": kind, "amount_paise": amount_paise, "pf_wages": pf, "esi_wages": esi, "taxable": True}])


def test_a_commission_left_out_of_wages_counts_toward_the_one_half():
    """POST-A-524, the item's own example. Wages of 10,000 and house rent of 8,000 add back nothing; a commission of 6,000 in
    the same month makes the exclusions 14,000 against a half of 12,000, so 2,000 is deemed wages (s.2(88), first proviso)."""
    emp = dict(basic_paise=10_000_00, hra_percent=80, da_percent=0, pf_applicable=True, esi_applicable=True, pt_applicable=False)
    plain = _compute_slip(emp, fy="2026-27", pt_month=12)
    paid = _compute_slip(emp, fy="2026-27", pt_month=12, one_time=_paid("commission", 6_000_00))
    assert plain["pf_wages_addback_paise"] == 0 and plain["pf_employee_paise"] == 1_200_00
    assert paid["pf_wages_addback_paise"] == 2_000_00
    assert paid["pf_wages_paise"] == 12_000_00
    assert paid["pf_employee_paise"] == 1_440_00
    assert paid["esi_employee_paise"] == 90_00, "0.75% of the same s.2(88) wage"


@pytest.mark.parametrize("kind, counts", [
    ("commission", True), ("bonus", True), ("incentive", True), ("other", True),
    ("reimbursement", False),   # the Ministry's FAQs: no part of it
    ("ex_gratia", False),       # left out only when paid on termination, exclusion (k), which the proviso does not reach
    ("arrears", False),         # another month's pay
])
def test_which_payments_left_out_of_wages_count_toward_the_one_half(kind, counts):
    plain = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=12)
    paid = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=12, one_time=_paid(kind, 1_000_00))
    assert paid["pf_wages_addback_paise"] - plain["pf_wages_addback_paise"] == (500_00 if counts else 0)


def test_a_payment_counted_as_wages_is_not_also_counted_toward_the_one_half():
    plain = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=12)
    paid = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=12, one_time=_paid("incentive", 1_000_00, pf=True, esi=True))
    assert paid["pf_wages_addback_paise"] == plain["pf_wages_addback_paise"]
    assert paid["one_time_pf_wages_paise"] == 1_000_00


def test_a_row_that_is_wages_for_one_scheme_only_is_tested_for_each():
    """ESI wages and not PF wages: PF's base carries it as an exclusion, ESI's carries it as a wage and not as both."""
    emp = dict(basic_paise=10_000_00, hra_percent=80, da_percent=0, pf_applicable=True, esi_applicable=True, pt_applicable=False)
    slip = _compute_slip(emp, fy="2026-27", pt_month=12, one_time=_paid("commission", 6_000_00, esi=True))
    assert slip["pf_wages_paise"] == 12_000_00
    assert slip["esi_employee_paise"] == 120_00, "0.75% of 10,000 and the 6,000, with nothing added back"


def test_before_the_code_a_commission_moves_no_wage_base():
    plain = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=10)
    paid = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=10, one_time=_paid("commission", 6_000_00))
    assert paid["pf_employee_paise"] == plain["pf_employee_paise"]
    assert paid["pf_wages_addback_paise"] == 0


def test_a_recovered_commission_takes_its_share_of_the_add_back_away_again():
    """Amounts are signed. A recovery larger than the month's other exclusions leaves none, never a negative one."""
    plain = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=12)
    back = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=12, one_time=_paid("commission", -1_000_00))
    assert back["pf_wages_addback_paise"] == plain["pf_wages_addback_paise"] - 500_00
    gone = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=12, one_time=_paid("commission", -90_000_00))
    assert gone["pf_wages_addback_paise"] == 0


def test_the_month_and_the_excluded_payments_are_what_the_stored_answers_say():
    from pathlib import Path
    held = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"
    later = " ".join((held / "mole-compilation-of-faqs-four-labour-codes-and-central-rules-2026-10-25.txt").read_text().split())
    assert "24. Whether the 50% wage threshold Monthly is to be tested" in later
    march = " ".join((held / "mole-additional-faqs-on-labour-codes-2026-03-16.txt").read_text().split())
    assert "Overtime allowance payment forms a part of components" in march
    assert "statutory bonus are included for" in march


def test_arrears_of_basic_still_reach_the_pf_base_on_top():
    """`ot.pf_wages_paise` is added AFTER the §2(88) figure, as it always was."""
    from domain.payroll.one_time_earnings import Bundle

    slip = _compute_slip(_breaching_employee(), fy="2025-26", pt_month=12,
                         one_time=Bundle(total_paise=2_000_00, pf_wages_paise=2_000_00,
                                         taxable_paise=2_000_00, lines=({"kind": "arrears", "amount_paise": 2_000_00},)))
    # 14,000 from the wage base + 2,000 arrears, then the 15,000 ceiling bites.
    assert slip["pf_wages_paise"] == 14_000_00      # the §2(88) figure alone
    assert slip["pf_employee_paise"] == 1_800_00    # 12% of the capped 15,000


# ── The pre-commencement branch is EPF Act s.6, not a narrower s.2(88) ────────

def test_a_month_before_commencement_charges_pf_on_basic_and_da_only():
    """The claim this module's docstring made, now actually true.

    It said the pre-commencement branch "reproduces the old basic + DA
    exactly". It returned `wage_components_paise`, and routers/payroll.py had
    folded medical, special and other allowance into that — correctly, for
    s.2(88), which sweeps in everything that is not an enumerated exclusion.
    EPF Act s.6 named three things: "basic wages, dearness allowance and
    retaining allowance". So an October 2025 month on Rs 10,000 basic with
    Rs 2,000 medical and Rs 3,000 special computed PF on Rs 15,000 and
    deducted Rs 1,800 where s.6 gives Rs 1,200.

    That is a wrong figure on every historic month carrying an allowance, and
    it recomputes on demand rather than sitting still in a stored slip — so a
    payslip reprinted after commit 9239255 disagreed with the challan actually
    remitted.
    """
    r = wage_base.compute(
        wage_components_paise=15_000_00,        # basic 10,000 + medical 2,000 + special 3,000
        excluded_components_paise=0,
        pre_code_wages_paise=10_000_00,         # EPF Act s.6: basic + DA
        fy_label="2025-26", month=10,
    )
    assert r.rule_applied is False
    assert r.wages_paise == 10_000_00
    assert r.deemed_addback_paise == 0
    assert r.wages_paise * 12 // 100 == 1_200_00       # employee PF at 12%


def test_the_same_month_after_commencement_takes_the_whole_wage_side():
    """The fork is the point: s.2(88) DOES reach medical and special allowance,
    so the identical pay computes a larger base from 21-11-2025. Pinning both
    sides together is what stops the fix being read as "allowances never count"."""
    r = wage_base.compute(
        wage_components_paise=15_000_00,
        excluded_components_paise=0,
        pre_code_wages_paise=10_000_00,
        fy_label="2025-26", month=12,
    )
    assert r.rule_applied is True
    assert r.wages_paise == 15_000_00


def test_the_pre_code_figure_is_optional_and_falls_back():
    """A caller whose wage components genuinely ARE basic + DA need not pass it,
    which is what keeps every earlier call in this file reading the same."""
    r = wage_base.compute(wage_components_paise=10_000_00,
                          excluded_components_paise=18_000_00,
                          fy_label="2025-26", month=10)
    assert r.wages_paise == 10_000_00


def test_the_payroll_route_passes_the_section_6_base():
    """The defect was at the CALL SITE, so assert the call site, not only the
    function: routers/payroll.py::_pf_wage_base folds five components into the
    s.2(88) figure and must hand s.6 its own."""
    from services.payroll.contributions import _pf_wage_base

    r = _pf_wage_base(basic_paise=10_000_00, da_paise=0, hra_paise=0, lta_paise=0,
                      medical_paise=2_000_00, special_allowance_paise=3_000_00,
                      other_allowances_paise=0, fy="2025-26", month=10)
    assert r.wages_paise == 10_000_00, (
        "a pre-commencement month must charge PF on EPF Act s.6's basic + DA"
    )

    after = _pf_wage_base(basic_paise=10_000_00, da_paise=0, hra_paise=0, lta_paise=0,
                          medical_paise=2_000_00, special_allowance_paise=3_000_00,
                          other_allowances_paise=0, fy="2025-26", month=12)
    assert after.wages_paise == 15_000_00
