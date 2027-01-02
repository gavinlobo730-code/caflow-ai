"""The State somebody works in, asked of every employee (POST-A-996).

WHAT WAS WRONG. The employee form offered the ten States whose professional tax is built in, and "No Professional Tax" for anybody else. So for somebody in
Gujarat or Kerala nothing was deducted and nothing said so, the slabs a firm had recorded for that State could not be reached, and the State itself was not
kept: the Labour Welfare Fund of Delhi, Haryana or Goa reads the same column, and went missing with it.

THE RULE. Where they work is one question, asked of everybody, with every State and union territory in it. Whether professional tax is charged follows from the
answer, and the tick beside it is only for a person the State's Act leaves out. What is not worked out for that State is said on the form, on the run and at the
release, and a person whose State nobody recorded is named on the run.

`payroll_employees.pt_state` holds the answer. The name is from when only professional tax read it.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Collection, Iterable, Mapping, Optional

from domain.money_sentence import rupee_whole_text
from domain.payroll import greater_chennai, lwf, professional_tax as pt
from domain.payroll import half_yearly_professional_tax as half_yearly
from domain.payroll import yearly_professional_tax as yearly

#: Every State and union territory of India, by the code payroll keeps. The names are the professional-tax module's, so a State has one name.
STATES: dict[str, str] = {code: pt.state_name(code) for code in sorted(
    {*pt.LEVYING_STATES, *pt.NON_LEVYING_STATES, *pt.ENDED_STATES, *pt.UNSETTLED_STATES}, key=pt.state_name)}

#: Other codes and names the same place is written with in a file somebody kept elsewhere.
_ALSO_WRITTEN: dict[str, str] = {
    "TS": "TG", "OR": "OD", "ORISSA": "OD", "CT": "CG", "UT": "UK", "UA": "UK", "UTTARANCHAL": "UK", "PONDICHERRY": "PY", "NEW DELHI": "DL", "NCT OF DELHI": "DL",
    "DD": "DN", "DH": "DN", "DADRA AND NAGAR HAVELI": "DN", "DAMAN AND DIU": "DN", "ANDAMAN AND NICOBAR": "AN",
}


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^A-Z ]+", " ", text.upper().replace("&", " AND ")).split())


_CODES: dict[str, str] = {**{_plain(name): code for code, name in STATES.items()}, **_ALSO_WRITTEN, **{code: code for code in STATES}}


def code_of(text: object) -> Optional[str]:
    """The code of a State written as a code or in words, or None when it is not one."""
    return _CODES.get(_plain(str(text or "")))


def code_or_refuse(text: Optional[str]) -> Optional[str]:
    """For a door: a blank is not an answer and stays None, and anything else has to be a State. Raises ValueError with the sentence a person reads."""
    if not str(text or "").strip():
        return None
    code = code_of(text)
    if code is None:
        raise ValueError(f"{str(text).strip()!r} is not a State or union territory. Type its name, or its two-letter code such as MH or GJ.")
    return code


def charged_unless_said(pt_applicable: Optional[bool], state: Optional[str]) -> bool:
    """Whether the State's professional tax is this person's: what was said, and otherwise yes wherever a State is recorded."""
    return bool(state) if pt_applicable is None else pt_applicable


def gaps(emps: Iterable[Mapping[str, Any]]) -> list[str]:
    """One sentence for everybody on the run whose State nobody recorded. Somebody ticked for professional tax with no State has a sentence of their own."""
    names = [str(e.get("name") or "an employee") for e in emps if not str(e.get("pt_state") or "").strip() and not e.get("pt_applicable")]
    if not names:
        return []
    return [f"The State they work in is not recorded for {_some(names)}, so no professional tax and no Labour Welfare Fund was worked out for them, and whether any "
            "is owed is not known. Choose it on each employee's record, then rebuild this month."]


def _some(names: list[str]) -> str:
    shown, rest = names[:5], len(names) - 5
    return f"{', '.join(shown)} and {rest} more" if rest > 0 else names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


# ── what the form is told of each State ─────────────────────────────────────

WORKED_OUT, RECORDED, BY_TOWN, NONE, NOT_BUILT = "worked_out", "recorded", "by_town", "none", "not_built"
_IN_SETTINGS = "under Settings, Tax and statutory values"


def _rs(paise: int) -> str:
    return rupee_whole_text(paise, "Rs ")


def _up_to(paise: int) -> str:
    """A band that stops one paisa short of a round figure is the Act's "and above" read from below."""
    return f"below {_rs(paise + 1)}" if (paise + 1) % 100 == 0 else f"up to {_rs(paise)}"


def _monthly_words(bands: tuple[pt.PTBand, ...]) -> str:
    def tax(b: pt.PTBand) -> str:
        if b.misprinted_as:
            return f"nothing (the State's own print says {b.misprinted_as}, which cannot be meant)"
        february = f" ({_rs(b.february_paise)} in February)" if b.february_paise is not None else ""
        return (_rs(b.tax_paise) if b.tax_paise else "nil") + february
    return ", ".join([f"{tax(b)} {_up_to(b.up_to_paise)}" for b in bands if b.up_to_paise is not None] + [f"{tax(bands[-1])} above that"])


def _yearly_words(schedule: yearly.YearSchedule) -> str:
    if schedule.by == yearly.BY_TAXABLE_INCOME:
        return f"{_rs(schedule.bands[0].each_month_paise)} a month where the year's income is above what income tax leaves free"
    said = [f"{_rs(b.year_paise) if b.year_paise else 'nil'} {_up_to(b.up_to_paise)}" for b in schedule.bands if b.up_to_paise is not None]
    without = f" {schedule.without}" if schedule.without else ""
    return f"by the year's salary{without}: {', '.join(said)}, {_rs(schedule.bands[-1].year_paise)} a year above that, taken month by month"


def _half_yearly_words(schedule: half_yearly.HalfSchedule) -> str:
    said = [f"{_rs(tax) if tax else 'nil'} {_up_to(top)}" for top, tax in schedule.bands if top is not None]
    return (f"by the half-year's pay without house rent and travelling allowances: {', '.join(said)}, {_rs(schedule.bands[-1][1])} above that, taken in August and in "
            f"February from somebody who works there 60 days of the half-year")


def _left_out(code: str) -> str:
    """Who the State leaves out: said beside the tick, because nothing recorded says who they are."""
    return f" Untick it for {pt.WHO_IS_LEFT_OUT[code]}." if code in pt.WHO_IS_LEFT_OUT else ""


def _professional_tax(code: str, recorded: Collection[str], on: date) -> tuple[str, str]:
    name = STATES[code]
    if code == greater_chennai.STATE:
        return BY_TOWN, "Each city or town charges its own. Greater Chennai's is worked out here; for anywhere else nothing is deducted until your firm " \
                        f"records what the council charges, {_IN_SETTINGS}."
    if code in recorded:
        return RECORDED, f"Worked out from what your firm recorded for {name}, {_IN_SETTINGS}."
    if (end := pt.ended(code, on)) is not None:
        return NONE, f"None: {end.why}."
    if (held := pt.BUILT_IN_SCHEDULES.get(code)) is not None:
        now = next((s for s in reversed(held) if s.since <= on), held[0])
        words = _monthly_words(now.bands)
        women = f" For women: {_monthly_words(now.women)}." if now.women else ""
        return WORKED_OUT, f"{words[0].upper()}{words[1:]}, by the month's pay.{women}{_left_out(code)}"
    if (halves := half_yearly.HALF_SCHEDULES.get(code)) is not None:
        words = _half_yearly_words(halves[-1])
        return WORKED_OUT, f"{words[0].upper()}{words[1:]}.{_left_out(code)}"
    if code in yearly.YEAR_SCHEDULES:
        words = _yearly_words(yearly.YEAR_SCHEDULES[code][-1])
        return WORKED_OUT, f"{words[0].upper()}{words[1:]}."
    if code in pt.NON_LEVYING_STATES:
        return NONE, f"None: {pt.WHY_NONE[code]}."
    if code in pt.UNSETTLED_STATES:
        return NOT_BUILT, f"Not settled. {pt.WHAT_IS_UNSETTLED[code]}. Nothing is deducted, and each payroll run says so, until your firm records what it read, {_IN_SETTINGS}."
    held = f" {pt.WHAT_IS_HELD[code]}." if code in pt.WHAT_IS_HELD else ""
    return NOT_BUILT, f"{name} charges one and its amounts are not worked out here.{held} Nothing is deducted, and each payroll run says so, until your firm records them, " \
                      f"{_IN_SETTINGS}."


def _welfare_fund(code: str, acts: Mapping[str, lwf.Act], said: Mapping[str, dict]) -> tuple[str, str]:
    name = STATES[code]
    if code in acts:
        return (WORKED_OUT if code in lwf.ACTS else RECORDED), f"{said[code]['owed']} It is taken once Payroll, Setup says the Act reaches this client."
    if code in lwf.LEVYING_STATES:
        return NOT_BUILT, f"{name} is on our list as having one, and its amounts are not built in. Nothing is deducted, and each payroll run says so, until your firm records them, " \
                          f"{_IN_SETTINGS}."
    return NONE, f"{name} is not on our list of States with a fund. We have not read an official text that says it has none."


def for_the_form(*, recorded: Collection[str], acts: Mapping[str, lwf.Act], on: date) -> list[dict[str, Any]]:
    """Every State in words: what payroll works out there, and what it does not. `recorded` are the States whose slabs the firm recorded."""
    said = {s["state"]: s for s in lwf.for_the_screen(on, acts)}
    out = []
    for code, name in STATES.items():
        tax, tax_note = _professional_tax(code, recorded, on)
        fund, fund_note = _welfare_fund(code, acts, said)
        out.append({"code": code, "name": name, "professional_tax": {"status": tax, "note": tax_note},
                    "labour_welfare_fund": {"status": fund, "note": fund_note, "leaves_out": said[code]["leaves_out"] if code in said else []}})
    return out
