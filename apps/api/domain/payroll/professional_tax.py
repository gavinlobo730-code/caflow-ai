"""
Professional tax: which states levy it, which are modelled, and which are not.

THE BUG THIS EXISTS TO CLOSE

_compute_pt looked its state code up in a dict of slab tables and returned 0 for
anything it did not find. Four states were modelled then — Maharashtra, Tamil
Nadu, Karnataka, West Bengal (MODELLED_STATES says which are now) — so an
employee whose pt_state is "GJ", "TG", "KL" or a dozen others was silently
deducted NOTHING, on a payroll run the CA had
explicitly marked pt_applicable.

That is the same shape as every other fault found in this codebase this week: a
lookup that falls back instead of failing, producing a confidently wrong number
with nothing to show it was wrong. PT is a state levy under Article 276 with the
employer liable to deduct and deposit it, so the shortfall is the employer's,
with interest and penalty, and it surfaces at assessment.

THREE ANSWERS, NOT TWO

    LEVIES + modelled      -> the amount
    DOES NOT LEVY          -> zero, and zero is CORRECT
    anything else          -> zero, and zero is a GAP that must be visible

The third case is the point. Silently returning zero for Gujarat and for Delhi
is the same number meaning two opposite things — "nothing is due" and "something
is due and we did not compute it". They are separated here so the second can be
reported.

WHY THE UNMODELLED STATES ARE NOT JUST FILLED IN

Each state sets its own slabs by its own notification, and they move
independently. Writing twenty slab tables from memory would put twenty
confidently wrong numbers into people's payslips, which is worse than a gap
somebody can see. The states below are the ones whose tables were verified
against the Act; the rest are named as levying PT so the system SAYS it cannot
compute them.

Adding a state is: verify its current slabs against the state notification, add
the table, move it out of the unmodelled set. That is a human step, like the ITR
schemas — see CLAUDE.md's annual-maintenance section.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from domain.day_text import day_text

# ── Who levies it ────────────────────────────────────────────────────────────
# Article 276(2) caps professional tax at ₹2,500 per person per year, but
# whether it is levied at all is each state's choice.

LEVYING_STATES: dict[str, str] = {
    "AP": "Andhra Pradesh", "AS": "Assam", "BR": "Bihar",
    "CG": "Chhattisgarh", "GJ": "Gujarat", "JH": "Jharkhand",
    "KA": "Karnataka", "KL": "Kerala", "MP": "Madhya Pradesh",
    "MH": "Maharashtra", "MN": "Manipur", "ML": "Meghalaya",
    "MZ": "Mizoram", "NL": "Nagaland", "OD": "Odisha",
    "PY": "Puducherry", "PB": "Punjab", "SK": "Sikkim",
    "TN": "Tamil Nadu", "TG": "Telangana", "TR": "Tripura",
    "WB": "West Bengal",
}

NON_LEVYING_STATES: dict[str, str] = {
    "DL": "Delhi", "HR": "Haryana", "UP": "Uttar Pradesh",
    "UK": "Uttarakhand", "RJ": "Rajasthan", "HP": "Himachal Pradesh",
    "JK": "Jammu & Kashmir", "LA": "Ladakh", "CH": "Chandigarh",
    "AN": "Andaman & Nicobar Islands", "LD": "Lakshadweep",
    "AR": "Arunachal Pradesh",
}

# Read off the state's own text and covered by tests: Maharashtra's schedules
# and Karnataka's Act as amended are stored under
# docs/compliance/sources/state-professional-tax/. Everything else in
# LEVYING_STATES is a gap, deliberately. Tamil Nadu and West Bengal were here
# until 17-12-2026 (POST-A-732): Tamil Nadu's amounts were marked "pending CA
# confirmation" in the code itself, and West Bengal's had no text behind them.
# West Bengal is back since its Act, its Schedule of 2014 and the Schedule that
# replaced it from 01-10-2026 were read (POST-A-884, 25-12-2026). Tamil Nadu is
# a levying state whose slabs a firm records in Settings.
MODELLED_STATES = frozenset({"MH", "KA", "WB"})


# ── West Bengal ─────────────────────────────────────────────────────────────
# The West Bengal State Tax on Professions, Trades, Callings and Employments
# Act, 1979. Section 3(2A) (inserted by the West Bengal Finance Act 2026, in
# force from 01-10-2026) charges the persons the Schedule names at its rate,
# and serial 1 of Part A is "Employees earning monthly salary or wages".
# Section 4 has the employer deduct it before the salary is paid.
#
# Both tables read "not exceeding", so each upper limit belongs to its band.

#: Notification 1607-F.T. of 16-09-2026, N.B. (1): serial 1 of Part A "will come
#: into force with effect from 01.10.2026".
WB_SCHEDULE_OF_2026_FROM = date(2026, 10, 1)
#: The Schedule effective from 01-04-2014 (Notification 440-L of 11-03-2014), in
#: the Department's copy, whose last note takes the Rs 8,501 to Rs 10,000 band to
#: nil from 01-08-2016. An earlier month is not computed.
WB_SCHEDULE_OF_2014_AS_HELD_FROM = date(2016, 8, 1)

_WB_BANDS_2026 = ((20_000_00, 0), (30_000_00, 100_00), (50_000_00, 140_00), (1_00_000_00, 170_00), (None, 208_00))
_WB_BANDS_2014 = ((10_000_00, 0), (15_000_00, 110_00), (25_000_00, 130_00), (40_000_00, 150_00), (None, 200_00))


def west_bengal_monthly_tax(salary_paise: int, on: date | None) -> int:
    """One month's tax on a West Bengal salary, by the Schedule in force on `on` (the wage month's end). No date is current law.

    WHO IS OUTSIDE IT IS RECORDED AND NEVER INFERRED: a person employed for not more than 180 days in the year (section 2(f)), a
    person with a disability who is not liable to income tax and has the certificate, a member of the defence forces and the Border
    Security Force on active duty (Part B). The CA unticks professional tax for each, as for a person who gives the certificate of section 4's second proviso."""
    if on is not None and on < WB_SCHEDULE_OF_2014_AS_HELD_FROM:
        return 0
    bands = _WB_BANDS_2014 if on is not None and on < WB_SCHEDULE_OF_2026_FROM else _WB_BANDS_2026
    return next(tax for ceiling, tax in bands if ceiling is None or salary_paise <= ceiling)


def west_bengal_older_schedule_gap(on: date) -> str:
    """What a run for a month before 01-10-2026 says about the table it used, or "" from that month on.

    The table is held only in a copy the Department published, whose last change is of August 2016, so nothing held here shows that no
    notification moved it in the ten years after."""
    if on >= WB_SCHEDULE_OF_2026_FROM:
        return ""
    if on < WB_SCHEDULE_OF_2014_AS_HELD_FROM:
        return (f"West Bengal professional tax for a month before {day_text(WB_SCHEDULE_OF_2014_AS_HELD_FROM)} is not built in, so "
                f"NOTHING has been deducted for its employees.")
    return ("West Bengal professional tax for this month was worked out from the State's older rates (nil up to ₹10,000 a month, then "
            "₹110, ₹130, ₹150 and ₹200), which are held in a copy whose last change is of August 2016. Check that no later notification "
            f"changed them before {day_text(WB_SCHEDULE_OF_2026_FROM)}, when the present rates began.")


def west_bengal_perquisite_gap(*, cash_paise: int, perquisites_of_the_year_paise: int, on: date) -> str:
    """The sentence for an employee whose recorded perquisites could move them up a band, or "".

    Section 2(j): "salary" or "wage" "includes perquisites, and profits in lieu of salary, as defined in section 17 of the Income-tax
    Act". A perquisite is recorded here as a YEAR's value and the band is read on a MONTH's salary, so which month it belongs to is not
    known: the tax is read against the cash pay, and the run says so. Silent where the answer cannot change, that is where even the
    whole year's perquisites in this one month would leave the same tax."""
    if perquisites_of_the_year_paise <= 0:
        return ""
    if west_bengal_monthly_tax(cash_paise + perquisites_of_the_year_paise, on) == west_bengal_monthly_tax(cash_paise, on):
        return ""
    return ("West Bengal counts perquisites in the salary its professional tax is read against, and this month's tax was read against the "
            "cash pay alone, because the perquisites on record are a year's value and not a month's. Check whether the pay with them "
            "falls in a higher band.")


@dataclass(frozen=True)
class PTResult:
    """What PT came to, and whether that number can be trusted."""
    amount_paise: int
    modelled: bool
    note: str = ""

    @property
    def is_gap(self) -> bool:
        """True when the zero means "not computed", not "nothing due"."""
        return not self.modelled and self.amount_paise == 0


def classify_for_employee(pt_applicable, state: str | None) -> PTResult:
    """The EMPLOYEE-level question, which is not the state-level one.

    `classify_state("")` answers "no state set, nothing withheld, not a gap",
    and that is right as a statement about a state code: PT is withheld only
    where somebody has said which state's law applies, and most employees in
    the product have no PT at all.

    It is the wrong answer once the CA has ticked `pt_applicable` (PAY-05).
    That tick says this employee owes professional tax; leaving the state blank
    then means nothing is withheld, month after month, with no gap raised and
    nothing on the payslip to show it (who is liable for what was not deducted
    is each state's own Act, not read here: the owner's list, S9). A blank state
    beside a tick is the same
    class of silence the module was written to end: a zero that means "not
    computed" wearing the face of a zero that means "nothing due".

    Kept as a second function rather than a change to `classify_state`, because
    the state-level answer is relied on elsewhere and is pinned by
    `tests/test_pt_lwf_state_coverage.py` — the two questions genuinely have
    different answers and one function cannot give both.
    """
    if not pt_applicable:
        # Not a PT employee. Whatever the state says, nothing is due and
        # nothing is missing.
        return PTResult(0, modelled=True, note="Professional tax does not apply to this employee.")
    if not (state or "").strip():
        return PTResult(
            0, modelled=False,
            note=("Professional tax is marked as applying to this employee, but no "
                  "state is recorded — so nothing is withheld and nothing can be. "
                  "Professional tax is set by each STATE, so which one decides both "
                  "the slab and whether anything is due at all. "
                  "Set the employee's professional tax state, or untick it."))
    return classify_state(state)


def classify_state(state: str | None) -> PTResult:
    """Decide which of the three answers a state code deserves.

    Returns the amount as 0 in every case — the caller computes the real figure
    for a modelled state. This exists to separate a correct zero from a
    dangerous one.
    """
    code = (state or "").strip().upper()

    if not code:
        # No state on the employee. Not a gap: PT is only withheld where the CA
        # has said which state's law applies, and saying nothing is a choice.
        return PTResult(0, modelled=True, note="No state set; no professional tax withheld.")

    if code in NON_LEVYING_STATES:
        return PTResult(0, modelled=True,
                        note=f"{NON_LEVYING_STATES[code]} does not levy professional tax.")

    if code in MODELLED_STATES:
        return PTResult(0, modelled=True, note="")

    if code in LEVYING_STATES:
        return PTResult(0, modelled=False, note=(
            f"{LEVYING_STATES[code]} is listed here as levying professional tax and "
            f"its slabs are not built in, so NOTHING has been deducted. That is a gap "
            f"in this run, not a finding that nothing is due. Check the state's "
            f"current notification and record its slabs in Settings, under Tax and "
            f"statutory values."))

    return PTResult(0, modelled=False, note=(
        f"State code {code!r} is not recognised, so it cannot be told apart from a "
        f"state that levies professional tax. Nothing has been deducted. Use a "
        f"two-letter code from the list this module carries."))
