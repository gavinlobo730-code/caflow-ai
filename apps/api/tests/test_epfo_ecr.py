"""
The EPFO Electronic Challan cum Return.

ECR 2.0 is a text file, one line per member, eleven `#~#`-separated fields in
whole rupees:

    UAN, MEMBER_NAME, GROSS_WAGES, EPF_WAGES, EPS_WAGES, EDLI_WAGES,
    EPF_CONTRI_REMITTED, EPS_CONTRI_REMITTED, EPF_EPS_DIFF_REMITTED,
    NCP_DAYS, REFUND_OF_ADVANCES

THE ONE ROW WORTH KNOWING BY HEART

An employee on ₹15,000 PF wages and ₹25,000 gross, present all month:

    …#~#25000#~#15000#~#15000#~#15000#~#1800#~#1250#~#550#~#0#~#0

Column 7 is the EMPLOYEE's ₹1,800 alone, column 8 the employer's pension share
₹1,250, and column 9 the employer's PF share ₹550, which is column 7 less
column 8. That is EPFO's own sample (User Manual for the Re-engineered ECR,
v3.0, page 8: `...#~#15000#~#15000#~#15000#~#15000#~#1800#~#1250#~#550#~#0#~#0`)
and its return statement (page 10: EE 1,800, EPS 1,250, ER 550). Until
19-11-2026 this file pinned 2,350 / 1,250 / 1,100, the employee's share and the
employer's PF half added together in column 7 (POST-A-517); the portal takes
account 1 as the employee column plus the employer column, so that line would
have come to 3,450 for a member whose account-1 share is 2,350.

WHAT THIS MODULE DOES NOT DO, AND WHY THAT IS THE POINT

It computes nothing. Every figure is read off the payslip that was finalised and
posted to the ledger, so the return and the books cannot disagree. The only
derived field is the EPF−EPS difference, which EPFO asks for explicitly.

THE REFUSALS MATTER AS MUCH AS THE FILE

The portal rejects a malformed batch after upload, by which time the CA has lost
the round trip. Each rule below is checked here and named per member instead.
"""
from __future__ import annotations

import pytest

from domain.payroll.ecr import build_ecr, ECRMember, DELIMITER

CEILING = 15_000_00          # paise
R = 100


def _slip(**over) -> dict:
    base = dict(
        employee_id="e1",
        basic_paise=15_000_00, da_paise=0, gross_paise=25_000_00,
        pf_employee_paise=1_800_00,
        pf_employer_paise=1_800_00,
        pf_employer_eps_paise=1_250_00,
        pf_employer_epf_paise=550_00,
        lop_days=0,
    )
    base.update(over)
    return base


def _emp(**over) -> dict:
    base = dict(id="e1", name="Asha Kumar", uan="100200300400",
                pf_applicable=True, eps_eligible=True)
    base.update(over)
    return base


def _build(slips=None, emps=None, days=30):
    slips = slips or [_slip()]
    emps = emps or [_emp()]
    return build_ecr(slips=slips, employees_by_id={e["id"]: e for e in emps},
                     days_in_month=days, wage_ceiling_for=lambda _wages: CEILING)


# ── the canonical line ───────────────────────────────────────────────────────

def test_the_reference_line_is_exactly_right():
    f = _build()
    assert f.problems == []
    assert f.to_text() == DELIMITER.join([
        "100200300400", "ASHA KUMAR", "25000", "15000", "15000", "15000",
        "1800", "1250", "550", "0", "0",
    ])


def test_epfos_own_sample_line_is_reproduced_exactly():
    """The sample line printed on page 8 of EPFO's User Manual for the Re-engineered ECR (v3.0), figure for figure."""
    f = _build([_slip(gross_paise=15_000_00)],
               [_emp(name="Nitesh", uan="100257274743")])
    assert f.problems == []
    assert f.to_text() == "100257274743#~#NITESH#~#15000#~#15000#~#15000#~#15000#~#1800#~#1250#~#550#~#0#~#0"


def test_column_7_is_the_employees_contribution_alone_and_column_9_is_column_7_less_column_8():
    """EPFO's layout: 7 Employee PF Contribution, 8 Employer EPS Contribution, 9 Employer PF Contribution. Putting the
    employee's share and the employer's PF half together in column 7 (2,350 for this member) was the mistake."""
    parts = _build().to_text().split(DELIMITER)
    assert parts[6] == "1800"
    assert parts[7] == "1250"
    assert parts[8] == "550"
    assert int(parts[8]) == int(parts[6]) - int(parts[7])


def test_the_difference_field_is_epf_minus_eps():
    m = ECRMember(uan="1", name="X", gross_wages=25000, epf_wages=15000,
                  eps_wages=15000, edli_wages=15000, epf_contribution=1800,
                  eps_contribution=1250, ncp_days=0)
    assert m.epf_eps_difference == 550
    assert m.employer_epf_contribution == 550


def test_a_slip_whose_employer_epf_half_is_not_column_7_less_column_8_is_refused_by_name():
    """The file derives the employer's PF share from the employee's, so a slip whose two halves differ cannot be declared
    without the file and the ledger saying different things. Here the employer's total is 1,700 against the employee's 1,800."""
    f = _build([_slip(pf_employer_paise=1_700_00, pf_employer_eps_paise=1_250_00,
                      pf_employer_epf_paise=450_00)])
    assert f.members == []
    assert any("Asha Kumar" in p and "employer PF share of 550" in p and "hold 450" in p for p in f.problems), f.problems
    assert not f.is_filable


def test_wages_are_capped_at_the_ceiling_but_gross_is_not():
    """Gross wages are the real gross — EPFO wants what the member was paid.
    Only the three statutory wage fields take the ceiling."""
    f = _build([_slip(basic_paise=40_000_00, gross_paise=60_000_00)])
    parts = f.to_text().split(DELIMITER)
    assert parts[2] == "60000"                      # gross, uncapped
    assert parts[3] == parts[4] == parts[5] == "15000"


# ── EPS exclusion ────────────────────────────────────────────────────────────

def test_a_member_outside_the_pension_scheme_files_zero_eps_wages():
    """EPS 1995 para 6 as amended by GSR 609(E): joined on or after 01-09-2014
    above the ceiling, so the whole employer share is EPF. Claiming EPS WAGES
    against a nil EPS CONTRIBUTION is a line the portal rejects."""
    f = _build([_slip(pf_employer_eps_paise=0, pf_employer_epf_paise=1_800_00)],
               [_emp(eps_eligible=False)])
    assert f.problems == []
    parts = f.to_text().split(DELIMITER)
    assert parts[4] == "0", "EPS wages must be nil when there is no EPS contribution"
    assert parts[7] == "0"
    assert parts[6] == "1800"        # the employee's share alone
    assert parts[8] == "1800"        # the whole employer share is EPF: column 7 less a nil pension share


# ── what it refuses ──────────────────────────────────────────────────────────

def test_a_member_without_a_uan_is_refused_by_name():
    f = _build(emps=[_emp(uan=None)])
    assert f.members == []
    assert any("Asha Kumar" in p and "UAN" in p for p in f.problems), f.problems
    assert not f.is_filable


@pytest.mark.parametrize("bad", ["1234", "10020030040A", "1002003004000"])
def test_a_uan_that_is_not_twelve_digits_is_refused(bad):
    f = _build(emps=[_emp(uan=bad)])
    assert f.members == []
    assert any("12 digits" in p for p in f.problems), f.problems


def test_a_split_that_does_not_reconcile_is_refused():
    """The check that catches a slip written before migration 295, where both
    halves default to zero — which would otherwise file a nil contribution
    against a real employer payment."""
    f = _build([_slip(pf_employer_eps_paise=0, pf_employer_epf_paise=0)])
    assert f.members == []
    assert any("does not equal" in p for p in f.problems), f.problems


def test_more_non_contributory_days_than_the_month_has_is_refused():
    f = _build([_slip(lop_days=31)], days=30)
    assert f.members == []
    assert any("31 non-contributory days in a 30-day month" in p for p in f.problems)


def test_absent_all_month_but_contributing_is_refused():
    """EPFO's own rule: NCP equal to the days in the month means no
    contribution can be shown."""
    f = _build([_slip(lop_days=30)], days=30)
    assert f.members == []
    assert any("absent the whole month" in p for p in f.problems), f.problems


def test_absent_all_month_with_no_contribution_is_accepted():
    f = _build([_slip(lop_days=30, pf_employee_paise=0, pf_employer_paise=0,
                      pf_employer_eps_paise=0, pf_employer_epf_paise=0)], days=30)
    assert f.problems == []
    assert f.to_text().split(DELIMITER)[9] == "30"


def test_a_non_contributory_employee_is_left_off_entirely():
    """The ECR is a return of contributions. Someone who is not a PF member is
    not a nil row on it — they are absent."""
    f = _build([_slip(pf_employee_paise=0, pf_employer_paise=0,
                      pf_employer_eps_paise=0, pf_employer_epf_paise=0)],
               [_emp(pf_applicable=False)])
    assert f.members == []
    assert f.problems == []          # not an error, just not a member


# ── the file as a whole ──────────────────────────────────────────────────────

def test_one_bad_member_makes_the_whole_file_unfilable():
    """A partial upload is worse than none: the portal takes the batch, and the
    missing member is discovered a quarter later."""
    f = _build([_slip(), _slip(employee_id="e2")],
               [_emp(), _emp(id="e2", name="Bad One", uan=None)])
    assert len(f.members) == 1
    assert not f.is_filable


def test_totals_are_reported_for_the_challan():
    f = _build([_slip(), _slip(employee_id="e2")],
               [_emp(), _emp(id="e2", name="Second")])
    t = f.totals()
    assert t["members"] == 2
    assert t["eps_contribution"] == 2500        # column 8: 1250 x 2
    assert t["epf_contribution"] == 3600        # column 7: 1800 x 2
    assert t["employer_epf_contribution"] == 1100   # column 9: 550 x 2
    assert t["account_1_contribution"] == 4700  # columns 7 and 9, what the portal raises as account 1: 2350 x 2


def test_a_name_carrying_the_delimiter_cannot_shift_the_columns():
    """Found by this test. "Odd#~#Name" produced a twelfth field, so every
    column after the name moved by one and the wages landed in the contribution
    columns — a well-formed line carrying the wrong numbers, which the portal
    would happily accept."""
    f = _build(emps=[_emp(name="Odd#~#Name")])
    line = f.to_text()
    assert line.count(DELIMITER) == 10, "eleven fields means exactly ten delimiters"
    assert line.split(DELIMITER)[1] == "ODD NAME"
    assert line.split(DELIMITER)[2] == "25000", "gross must still be in field 3"


@pytest.mark.parametrize("raw,expect", [
    ("Odd#~#Name", "ODD NAME"),
    ("Two\nLines", "TWO LINES"),
    ("Carriage\rReturn", "CARRIAGE RETURN"),
    ("  spaced   out  ", "SPACED OUT"),
    ("Hash#Only", "HASH ONLY"),
])
def test_names_are_sanitised_without_being_second_guessed(raw, expect):
    f = _build(emps=[_emp(name=raw)])
    assert f.to_text().split(DELIMITER)[1] == expect


def test_a_newline_in_a_name_cannot_split_one_member_into_two():
    """The file is one line per member; a name with a newline in it would make
    the second half a malformed extra row."""
    f = _build(emps=[_emp(name="Two\nLines")])
    assert len(f.to_text().splitlines()) == 1


# ── the wage base the contribution was actually deducted on ──────────────────
#
# The one figure on this file that MUST tie to the contribution beside it is
# EPF_WAGES, and this module used to re-derive it as `basic + DA` while the
# payroll run deducted on the Code on Social Security base — its §2(88)
# definition of wages, which caps the listed exclusions at half of total
# remuneration and deems the excess to be wages (domain/payroll/wage_base.py,
# stored on the slip by migration 334).
#
# The module's own comment two lines above the derivation already said to read
# the stored figure and not re-derive; only the code disagreed.

from services.payroll.slip_engine import _compute_slip            # noqa: E402

LOW_BASIC = dict(id="e1", name="Asha Kumar", uan="100200300400",
                 pf_applicable=True, eps_eligible=True,
                 basic_paise=10_000_00, hra_percent=180, da_percent=0,
                 esi_applicable=False, pt_applicable=False)


def _line_for(emp: dict, *, fy: str, month: int) -> list[str]:
    """One employee's ECR line, built from the slip the run would post."""
    slip = _compute_slip(emp, fy=fy, pt_month=month)
    slip["employee_id"] = emp["id"]
    f = build_ecr(slips=[slip], employees_by_id={emp["id"]: emp},
                  days_in_month=31, wage_ceiling_for=lambda _wages: CEILING)
    assert f.problems == []
    return f.to_text().split(DELIMITER)


def test_the_file_declares_the_base_the_contribution_was_deducted_on():
    """₹10,000 basic + ₹18,000 HRA, December 2026: the §2(88) base is ₹14,000.

    Declaring ₹10,000 of EPF wages beside EPS of ₹1,166 claims a pension rate of
    11.66% where EPFO validates 8.33%. The portal either rejects the line or
    accepts a false wage declaration, and the second is the worse outcome —
    nothing on the challan would look wrong.
    """
    fields = _line_for(LOW_BASIC, fy="2026-27", month=12)
    assert fields[3] == "14000", "EPF wages"
    assert fields[4] == "14000", "EPS wages"
    assert fields[5] == "14000", "EDLI wages"
    assert fields[7] == "1166", "EPS contribution"
    # 8.33% of the declared wages, which is the arithmetic EPFO runs.
    assert int(fields[7]) == int(fields[4]) * 833 // 10000


def test_a_month_before_the_labour_codes_is_untouched():
    """The Codes commenced 21-11-2025. October 2025 is still EPF Act §6, and
    this change must not restate a single historic line."""
    fields = _line_for(dict(LOW_BASIC, hra_percent=0), fy="2025-26", month=10)
    assert fields[3] == "10000"
    assert fields[7] == "833"


def test_a_slip_written_before_the_column_existed_falls_back_to_basic_plus_da():
    """Migration 334 deliberately did not backfill: those rows were computed on
    basic + DA and the return states what was remitted."""
    old = _slip()
    old.pop("pf_wages_paise", None)
    assert "pf_wages_paise" not in old
    f = _build([old])
    assert f.problems == []
    assert f.to_text().split(DELIMITER)[3] == "15000"      # basic 15,000 + DA 0


def test_a_stored_base_of_zero_is_not_read_as_a_missing_one():
    """`or 0` on a stored figure would make 0 and NULL the same value, and they
    are not: NULL is "this slip predates the column"."""
    f = _build([_slip(pf_wages_paise=0, pf_employee_paise=0, pf_employer_paise=0,
                      pf_employer_eps_paise=0, pf_employer_epf_paise=0)])
    assert f.problems == []
    assert f.to_text().split(DELIMITER)[3] == "0"


def test_arrears_recorded_as_pf_wages_still_add_on_top_of_the_stored_base():
    """`one_time_pf_wages_paise` (migration 331) is added after the §2(88)
    figure, exactly as the run adds it — and the ceiling still bounds the
    result."""
    f = _build([_slip(basic_paise=8_000_00, pf_wages_paise=12_000_00,
                      one_time_pf_wages_paise=2_000_00)])
    assert f.to_text().split(DELIMITER)[3] == "14000"
    capped = _build([_slip(pf_wages_paise=14_000_00,
                           one_time_pf_wages_paise=5_000_00)])
    assert capped.to_text().split(DELIMITER)[3] == "15000"
