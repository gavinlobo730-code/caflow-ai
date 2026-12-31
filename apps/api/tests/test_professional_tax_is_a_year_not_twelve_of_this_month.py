"""
The §16(iii) professional-tax deduction in the §192 projection.

IT Act §16(iii) allows a deduction for "any sum paid by the assessee on account
of a tax on employments within the meaning of clause (2) of article 276 of the
Constitution". It is the YEAR's professional tax — what will actually be paid —
and no state this codebase models can be taken as levying the same amount in
every month of it (Maharashtra and Karnataka charge more in February, and West
Bengal's rates changed inside FY 2026-27: its own test file). Tamil Nadu, whose
half-yearly levy first showed the defect below, was modelled until 17-12-2026,
when the sweep found no text behind its amounts (POST-A-732).

WHAT WAS WRONG, AND WHY IT SURVIVED A ROUND OF FIXES
    routers/payroll.py projected the deduction as `pt * months_in_year`, this
    month's professional tax times the months employed. An earlier pass changed
    it from `pt * 12` to `pt * months_in_year` while fixing a different defect
    in the same statement. For a full-year employee `months_in_year` IS 12, so
    the arithmetic is bit-for-bit what it was, on exactly the case this file
    measures. Reading the diff, or the commit, scores it closed. Only running it
    says otherwise, which is why every assertion below is a NUMBER.

Every figure here is arrived at from the state Act and the FY 2025-26 rates,
not read back off the implementation.
"""

from services.payroll.pt_schedule import _annual_pt_paise, _compute_pt
from services.payroll.slip_engine import _compute_slip

FY = "2025-26"


def _pt_year(state, gross_paise, *, run_month, months=12, gender=None,
             run_month_gross_paise=None):
    return _annual_pt_paise(
        monthly_gross_paise=gross_paise,
        run_month_gross_paise=run_month_gross_paise if run_month_gross_paise is not None else gross_paise,
        state=state, gender=gender, firm_slabs=None, on=None,
        run_month=run_month, months_employed_in_fy=months,
    )


# ── Tamil Nadu is not computed: nil, and a reported gap ─────────────────────

def test_tamil_nadu_deducts_nothing_and_says_so():
    """Its amounts were marked pending confirmation in the code, and each local
    body sets its own. It is a levying state whose slabs a firm records."""
    from domain.payroll import professional_tax as pt
    from services.payroll.slip_gaps import _statutory_gaps
    for code in ("TN",):
        assert code not in pt.MODELLED_STATES and code in pt.LEVYING_STATES
        assert _compute_pt(50_000 * 100, code, month=9) == 0
        assert _pt_year(code, 50_000 * 100, run_month=9) == 0
        gaps = _statutory_gaps({"name": "Asha", "pt_applicable": True, "pt_state": code})
        assert any("NOTHING has been deducted" in g for g in gaps), gaps


def test_a_joiner_is_charged_only_the_months_they_were_here_for():
    """months_employed_in_fy counts inclusively from the joining month to March,
    so an October joiner's employed months are Oct-Mar, February included."""
    assert _pt_year("MH", 50_000 * 100, run_month=10, months=6) == 5 * 200_00 + 300_00
    # A January joiner (Jan, Feb, Mar).
    assert _pt_year("MH", 50_000 * 100, run_month=1, months=3) == 2 * 200_00 + 300_00
    # Somebody whose joining date falls after this year ends owes nothing.
    assert _pt_year("MH", 50_000 * 100, run_month=1, months=0) == 0


# ── Maharashtra: eleven months at ₹200 and February at ₹300 ─────────────────

def test_maharashtra_february_differential_totals_the_statutory_cap():
    """Maharashtra Act 1975, Schedule I: the >₹10,000 tier pays ₹300 in
    February and ₹200 in the other eleven months, so the year totals the ₹2,500
    cap Article 276(2) sets. `pt * 12` gave ₹3,600 in February and ₹2,400 in
    every other month — neither of which is ₹2,500."""
    assert _compute_pt(50_000 * 100, "MH", month=2) == 300_00
    assert _compute_pt(50_000 * 100, "MH", month=7) == 200_00
    assert _pt_year("MH", 50_000 * 100, run_month=2) == 2_500 * 100
    assert _pt_year("MH", 50_000 * 100, run_month=7) == 2_500 * 100
    assert len({_pt_year("MH", 50_000 * 100, run_month=m) for m in range(1, 13)}) == 1


def test_a_maharashtra_woman_under_the_ceiling_is_exempt_all_year():
    """W.e.f. 01-04-2023 a woman earning ≤ ₹25,000 a month pays nil, and nil
    twelve times is nil — the sum must not manufacture a February charge."""
    assert _pt_year("MH", 20_000 * 100, run_month=2, gender="female") == 0
    assert _pt_year("MH", 20_000 * 100, run_month=2, gender="male") == 200_00 * 11 + 300_00


# ── A state this file does not model ─────────────────────────────────────────

def test_an_unmodelled_state_still_deducts_nothing_and_projects_nothing():
    """An unset or unrecognised state returns 0 rather than falling back to any
    one state's rate; _statutory_gaps is what names it. Summing twelve zeroes
    must not change that."""
    assert _pt_year("DL", 50_000 * 100, run_month=7) == 0
    assert _pt_year(None, 50_000 * 100, run_month=7) == 0


# ── The run month's own gross, and the other eleven months' ─────────────────

def test_the_bonus_month_does_not_project_its_slab_across_the_year():
    """The run month is taken at its actual gross — the state Acts levy on
    "salary or wage" with none of the EPF/ESI exclusions — and every other
    month at the recurring gross. Projecting the bonus month's slab across the
    year would overstate a §16(iii) deduction, and overstating a deduction
    under-withholds, which §192(1) makes the employer answerable for."""
    # Karnataka: ₹20,000 recurring is nil; ₹20,000 + a ₹40,000 bonus is ₹200.
    assert _compute_pt(20_000 * 100, "KA", month=7) == 0
    assert _compute_pt(60_000 * 100, "KA", month=7) == 200_00
    year = _pt_year("KA", 20_000 * 100, run_month=7, run_month_gross_paise=60_000 * 100)
    assert year == 200_00, "one month at the bonus slab, eleven at nil"


# ── End to end, through the slip the payroll run actually produces ──────────

def _mh_employee():
    # ₹50,000 basic, no HRA/DA, so gross is ₹50,000: the top Maharashtra tier,
    # ₹300 in February and ₹200 in the other months.
    return {"id": "e", "basic_paise": 50_000 * 100, "hra_percent": 0,
            "da_percent": 0, "pf_applicable": False, "esi_applicable": False,
            "pt_applicable": True, "pt_state": "MH"}


def test_the_withholding_no_longer_moves_with_the_month_of_the_run():
    """THE MEASUREMENT PAY-17 NAMED, on a Maharashtra employee at ₹50,000:
    `pt * 12` claimed ₹3,600 of §16(iii) in February and ₹2,400 in the other
    months, so the same pay was withheld differently by month (the Tamil Nadu
    case PAY-17 first measured moved six-fold).

    The deduction only bites on the OLD regime: §115BAC(2) allows §16(ia) and
    nothing else from section 16, so a new-regime employee gets no §16(iii) at
    all and their withholding was already flat.
    """
    from domain.payroll import declarations as D
    old = D.Declaration(employee_id="e", fy=FY, regime="old")

    tds = {m: _compute_slip(_mh_employee(), fy=FY, pt_month=m,
                            months_employed_in_fy=12,
                            declaration=old)["tds_paise"]
           for m in range(1, 13)}
    assert len(set(tds.values())) == 1, (
        f"the same pay withheld differently by month of run: {tds}")


def test_the_february_slip_still_deducts_the_february_amount():
    """The projection changed; the DEDUCTION did not. Maharashtra's ₹300 is
    still taken in February and ₹200 in the other months, and §16(iii) allows
    what is actually paid."""
    feb = _compute_slip(_mh_employee(), fy=FY, pt_month=2, months_employed_in_fy=12)
    oct_ = _compute_slip(_mh_employee(), fy=FY, pt_month=10, months_employed_in_fy=12)
    assert feb["pt_paise"] == 300_00
    assert oct_["pt_paise"] == 200_00


# ── Karnataka: a February differential from 01-04-2025 (Act 33 of 2025) ─────
# The Act as substituted: "(i) Rs.200-00 per month (except for the month of
# February); (ii) Rs.300-00 for the month of February", for a salary of
# "Rs. 25,000-00 and above", "with effect from the first day of April, 2025".

from datetime import date as _date


def test_karnataka_charges_300_in_february_from_fy_2025_26():
    assert _compute_pt(50_000 * 100, "KA", month=2, on=_date(2026, 2, 28)) == 300_00
    assert _compute_pt(50_000 * 100, "KA", month=7, on=_date(2025, 7, 31)) == 200_00


def test_karnataka_february_2025_is_still_the_flat_200():
    """February 2025 falls in FY 2024-25, before the amendment."""
    assert _compute_pt(50_000 * 100, "KA", month=2, on=_date(2025, 2, 28)) == 200_00


def test_karnataka_year_is_2500_and_below_25000_is_nil():
    assert _pt_year("KA", 50_000 * 100, run_month=7) == 2_500_00
    assert _pt_year("KA", 50_000 * 100, run_month=7, months=6) == 5 * 200_00 + 300_00
    assert _compute_pt(24_999 * 100, "KA", month=2, on=_date(2026, 2, 28)) == 0
    assert _compute_pt(25_000 * 100, "KA", month=2, on=_date(2026, 2, 28)) == 300_00
