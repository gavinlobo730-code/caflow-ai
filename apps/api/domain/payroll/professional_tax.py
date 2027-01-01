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

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from domain.day_text import day_text
from domain.payroll import greater_chennai
from domain.payroll import yearly_professional_tax as yearly

# ── Who levies it ────────────────────────────────────────────────────────────
# Article 276(2) caps professional tax at ₹2,500 per person per year, but
# whether it is levied at all is each state's choice.

LEVYING_STATES: dict[str, str] = {
    "AP": "Andhra Pradesh", "AS": "Assam", "BR": "Bihar",
    "GJ": "Gujarat", "JH": "Jharkhand",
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

#: On neither list, because nothing was read either way (POST-A-996): a run there says so and never that none is charged.
UNREAD_STATES: dict[str, str] = {"DN": "Dadra & Nagar Haveli and Daman & Diu", "GA": "Goa"}


@dataclass(frozen=True)
class PTEnded:
    """A state that charged the tax and stopped: `since` is the first day nothing is charged, `why` the text that says so (POST-C-146)."""
    name: str
    since: date
    why: str
    text: str


#: Read off each state's own text, stored under docs/compliance/sources/state-professional-tax/. Odisha stays in LEVYING_STATES because a wage month
#: before April 2026 is charged. Its Repeal Bill of 22-09-2026 carries the Ordinance on from the same day; whether it is an Act yet is not held, so the
#: sentence names the Ordinance.
ENDED_STATES: dict[str, PTEnded] = {
    "CG": PTEnded("Chhattisgarh", date(2011, 4, 1), "the State exempted everyone from its Act (Notification F-10/22/2011)",
                  "chhattisgarh-pt-exemption-notification-f-10-22-2011.txt"),
    "OD": PTEnded("Odisha", date(2026, 4, 1), "the State repealed its Act of 2000 (Odisha Ordinance 2 of 2026)",
                  "odisha-pt-repeal-bill-2026-09-22.txt"),
}

def ended(state: str | None, on: date | None = None) -> PTEnded | None:
    """The state's tax if it had ended by `on` (no date is current law), or None."""
    end = ENDED_STATES.get((state or "").strip().upper())
    return end if end is not None and (on is None or end.since <= on) else None


def state_name(code: str) -> str:
    """The state's name in a sentence, whether or not it still charges the tax."""
    end = ENDED_STATES.get(code)
    return LEVYING_STATES.get(code) or (end.name if end else NON_LEVYING_STATES.get(code) or UNREAD_STATES.get(code, code))


def levying_states(on: date | None = None) -> dict[str, str]:
    """The states that charge the tax on `on`; no date is current law."""
    return {code: name for code, name in LEVYING_STATES.items() if ended(code, on) is None}


# ── The built-in rates, as data with the day each began ─────────────────────
# Read off the state's own text, stored under
# docs/compliance/sources/state-professional-tax/, and covered by tests that
# quote it. Everything else in LEVYING_STATES is a gap, deliberately. Tamil Nadu
# and West Bengal were taken out on 17-12-2026 (POST-A-732) because no text was
# held behind their amounts; West Bengal is back since its Act and both its
# Schedules were read (POST-A-884, 25-12-2026), and Tamil Nadu, where each local
# body sets the tax, has no schedule here: Greater Chennai's is `greater_chennai`
# (POST-A-885), and any other council's is a slab the firm records in Settings.
#
# A CHANGE OF RATES IS ONE MORE PTSchedule IN THE STATE'S LIST (POST-C-124): a
# month is always worked at the rates in force on its last day, so an entry added
# later restates no month before it. A month before a state's first entry is not
# computed and says so (`held_rates_gap`).


@dataclass(frozen=True)
class PTBand:
    """One row of a state's Schedule. `up_to_paise` belongs to its own band (the Acts read "not exceeding"); None is the open top."""
    up_to_paise: int | None
    tax_paise: int
    #: Where February's instalment differs, so that twelve of them make the year's figure.
    february_paise: int | None = None


@dataclass(frozen=True)
class PTSchedule:
    since: date
    bands: tuple[PTBand, ...]
    text: str
    #: The bands for women, where the state has different ones.
    women: tuple[PTBand, ...] | None = None


_MH_TOP = PTBand(None, 200_00, february_paise=300_00)
#: Notification 1607-F.T. of 16-09-2026, N.B. (1): serial 1 of Part A "will come into force with effect from 01.10.2026".
WB_SCHEDULE_OF_2026_FROM = date(2026, 10, 1)

BUILT_IN_SCHEDULES: dict[str, tuple[PTSchedule, ...]] = {
    # The Maharashtra State Tax on Professions, Trades, Callings and Employments Act, 1975, Schedule I, serial 1, in the Department's own
    # list of rate schedules. Rs 2,500 a year is paid as Rs 200 a month and Rs 300 in February.
    "MH": (
        PTSchedule(date(2015, 4, 1), (PTBand(7_500_00, 0), PTBand(10_000_00, 175_00), _MH_TOP),
                   women=(PTBand(10_000_00, 0), _MH_TOP), text="maharashtra-pt-rate-schedules.txt"),
        PTSchedule(date(2023, 4, 1), (PTBand(7_500_00, 0), PTBand(10_000_00, 175_00), _MH_TOP),
                   women=(PTBand(25_000_00, 0), _MH_TOP), text="maharashtra-pt-rate-schedules.txt"),
    ),
    # The Karnataka Tax on Professions, Trades, Callings and Employments Act, 1976, Schedule, serial 1: "Rs. 25,000-00 and above", so the
    # nil band ends one paisa below it. Substituted by Act 14 of 2023 from 01-04-2023; Act 33 of 2025 added February's Rs 300 from 01-04-2025.
    "KA": (
        PTSchedule(date(2023, 4, 1), (PTBand(25_000_00 - 1, 0), PTBand(None, 200_00)),
                   text="karnataka-pt-act-1976-as-amended-to-act-22-of-2026.txt"),
        PTSchedule(date(2025, 4, 1), (PTBand(25_000_00 - 1, 0), PTBand(None, 200_00, february_paise=300_00)),
                   text="karnataka-pt-act-1976-as-amended-to-act-22-of-2026.txt"),
    ),
    # The West Bengal State Tax on Professions, Trades, Callings and Employments Act, 1979. Section 3(2A), from 01-10-2026, charges the
    # persons the Schedule names at its rate, and serial 1 of Part A is "Employees earning monthly salary or wages". The older table is the
    # Schedule effective from 01-04-2014 in the Department's copy, whose last note takes the Rs 8,501 to Rs 10,000 band to nil from
    # 01-08-2016. WHO IS OUTSIDE THE TAX IS RECORDED AND NEVER INFERRED: a person employed for not more than 180 days in the year (section
    # 2(f)), a person with a disability who is not liable to income tax and has the certificate, and a member of the defence forces or the
    # Border Security Force on active duty (Part B). The CA unticks professional tax for each.
    "WB": (
        PTSchedule(date(2016, 8, 1), (PTBand(10_000_00, 0), PTBand(15_000_00, 110_00), PTBand(25_000_00, 130_00),
                                      PTBand(40_000_00, 150_00), PTBand(None, 200_00)), text="west-bengal-pt-schedule-from-2014-04-01.txt"),
        PTSchedule(WB_SCHEDULE_OF_2026_FROM, (PTBand(20_000_00, 0), PTBand(30_000_00, 100_00), PTBand(50_000_00, 140_00),
                                              PTBand(1_00_000_00, 170_00), PTBand(None, 208_00)),
                   text="west-bengal-1607-ft-2026-09-16-new-schedule.txt"),
    ),
    # Andhra Pradesh and Telangana: the First Schedule of the 1987 Act, serial 1, the same three rows in each State's own copy: "Up to 15,000" nil, "From
    # 15,001 to 20,000" 150 a month, "Above 20,000" 200. Neither copy prints the day the Schedule began, so `since` is the first April after a change the copy
    # carries: Andhra Pradesh's holds the amendments up to Act 42 of 2020, Telangana's is the State's file of 19-02-2019.
    "AP": (PTSchedule(date(2021, 4, 1), (PTBand(15_000_00, 0), PTBand(20_000_00, 150_00), PTBand(None, 200_00)), text="andhra-pradesh-pt-act-1987.txt"),),
    "TG": (PTSchedule(date(2019, 4, 1), (PTBand(15_000_00, 0), PTBand(20_000_00, 150_00), PTBand(None, 200_00)), text="telangana-pt-act-1987.txt"),),
    # Tripura: Notification F.II-1(7)-TAX/99(P-I) of 25-07-2018, serial 1, from its publication that day, on "monthly gross income". The corrigendum of
    # 30-10-2018 begins the second row at Rs 7,501, so Rs 7,500 is nil.
    "TR": (PTSchedule(date(2018, 7, 25), (PTBand(7_500_00, 0), PTBand(15_000_00, 150_00), PTBand(None, 208_00)), text="tripura-pt-rates-2018-07-25.txt"),),
}

#: The states a run works out by itself. Three of them charge by the year and are in `yearly_professional_tax`.
MODELLED_STATES = frozenset(BUILT_IN_SCHEDULES) | frozenset(yearly.YEAR_SCHEDULES)
#: The states whose Act leaves bonus out of the salary a month is read against ("does not include bonus in any form and on any account or gratuity", section
#: 2(m) of the 1987 Act in both). Karnataka's counts it (section 2(j)), West Bengal's says nothing of it, and Maharashtra's definition is not held.
BONUS_IS_NOT_SALARY = frozenset({"AP", "TG"})

#: How a payroll record may say that an employee is a woman. Any other value, and none, is the general band: an exemption nobody has
#: substantiated is not granted, because it would under-withhold.
_FEMALE_TOKENS = frozenset({"f", "female", "woman", "women", "w"})


def bonus_in(one_time_lines: Iterable[Mapping] | None) -> int:
    """The bonus among one payslip's one-time payments, by the kind each was recorded as. Gratuity is never one of them: it is paid by the settlement."""
    return sum(int(x.get("amount_paise") or 0) for x in one_time_lines or () if str(x.get("kind") or "").strip().lower() == "bonus")


def _schedule_on(state: str, on: date | None) -> PTSchedule | None:
    """The state's rates in force on `on`; no date is current law, and a day before the first entry has none."""
    held = BUILT_IN_SCHEDULES.get(state, ())
    return next((s for s in reversed(held) if on is None or s.since <= on), None)


def monthly_tax(state: str, salary_paise: int, *, month: int | None = None, on: date | None = None, gender: str | None = None) -> int:
    """One month's professional tax in a state whose rates are built in: `on` is the wage month's last day, `month` its number (1-12).

    Nought where nothing is due and also where no rates are held for that day; `held_rates_gap` tells the second from the first."""
    schedule = _schedule_on(state, on)
    if schedule is None:
        return 0
    woman = (gender or "").strip().lower() in _FEMALE_TOKENS
    bands = schedule.women if woman and schedule.women is not None else schedule.bands
    band = next(b for b in bands if b.up_to_paise is None or salary_paise <= b.up_to_paise)
    february = (month if month is not None else (on.month if on is not None else None)) == 2
    return band.february_paise if february and band.february_paise is not None else band.tax_paise


def held_rates_gap(state: str, on: date) -> str:
    """What a run says about the rates it used for this state and month, or "" where there is nothing to say.

    A month before the first rates held is not computed. West Bengal's rates before 01-10-2026 are held only in a copy the Department
    published, whose last change is of August 2016, so nothing held here shows that no notification moved them in the ten years after."""
    name = LEVYING_STATES[state]
    held = BUILT_IN_SCHEDULES.get(state) or yearly.YEAR_SCHEDULES[state]
    if held[0].since > on:
        return (f"{name} professional tax for a month before {day_text(held[0].since)} is not built in, so "
                f"NOTHING has been deducted for its employees.")
    if state != "WB" or on >= WB_SCHEDULE_OF_2026_FROM:
        return ""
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
    if monthly_tax("WB", cash_paise + perquisites_of_the_year_paise, on=on) == monthly_tax("WB", cash_paise, on=on):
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


def classify_for_employee(pt_applicable, state: str | None, on: date | None = None, local_body: str | None = None) -> PTResult:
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
                  "Choose the State they work in on the employee's record, or untick it."))
    if (state or "").strip().upper() == greater_chennai.STATE:
        # In Tamil Nadu the city or town charges it, so the state code alone answers nothing (POST-A-885). What the Corporation's own tax
        # comes to, and what is missing to say so, is the run's question: it turns on last year's pay.
        if local_body == greater_chennai.GREATER_CHENNAI:
            return PTResult(0, modelled=True, note="Greater Chennai's professional tax is taken from the pay of August and January.")
        return PTResult(0, modelled=False, note=greater_chennai.SOMEWHERE_ELSE if local_body == greater_chennai.ELSEWHERE
                        else greater_chennai.WHERE_NOT_SAID)
    return classify_state(state, on)


def classify_state(state: str | None, on: date | None = None) -> PTResult:
    """Decide which of the three answers a state code deserves, on the wage month's last day (no date is current law).

    Returns the amount as 0 in every case — the caller computes the real figure
    for a modelled state. This exists to separate a correct zero from a
    dangerous one.
    """
    code = (state or "").strip().upper()

    if not code:
        # No state on the employee. Not a gap: PT is only withheld where the CA
        # has said which state's law applies, and saying nothing is a choice.
        return PTResult(0, modelled=True, note="No state set; no professional tax withheld.")

    if (end := ended(code, on)) is not None:
        return PTResult(0, modelled=True, note=f"{end.name} has charged no professional tax since {day_text(end.since)}: {end.why}.")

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

    if code in UNREAD_STATES:
        return PTResult(0, modelled=False, note=(
            f"Whether {UNREAD_STATES[code]} charges professional tax has not been read here, so NOTHING has been deducted and nothing says that "
            f"nothing is due. Ask there, and if it is charged record its slabs in Settings, under Tax and statutory values."))

    return PTResult(0, modelled=False, note=(
        f"State code {code!r} is not recognised, so it cannot be told apart from a "
        f"state that levies professional tax. Nothing has been deducted. Use a "
        f"two-letter code from the list this module carries."))
