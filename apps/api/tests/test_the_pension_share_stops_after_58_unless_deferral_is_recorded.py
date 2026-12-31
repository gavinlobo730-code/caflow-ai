"""The employer's pension share stops after the month of the 58th birthday unless the member's deferral is recorded (POST-A-521).

THE TEXTS, quoted below from the stored copies: the Code on Social Security 2020 s.2(82) proviso, superannuation is "fifty-eight years"
for Chapter III; the Employees' Pension Scheme, 2026 para 12(9), a member who has attained it "may be allowed to defer the age of drawing
pension ... but not beyond sixty years of age" and "at their option, may be allowed to continue contributions"; EPFO's revamped-ECR FAQ
11, pension contribution "is not admissible beyond the age of 58 years, unless the employer has" flagged the member.

WHAT IS HELD: the share is due before the 58th birthday's month and not after it, unless the deferral is recorded, and then until the
60th's month and not after; the birthday month itself is named on the run (no text settles it) and computed in full, as before.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain.payroll import pension_age as pa

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"
BORN = date(1968, 6, 15)               # 58 on 15 June 2026, 60 on 15 June 2028


def _text(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def test_the_texts_say_what_the_rule_holds():
    assert "Provided that for the purposes of Chapter III, the age of superannuation shall be fifty-eight years" in _text(
        "code-on-social-security-2020.txt")
    eps = _text("eps-scheme-2026-gsr-527e-2026-06-29.txt")
    assert "may be allowed to defer the age of drawing pension later than the age of superannuation, but not beyond sixty years of age" in eps
    assert "the member, at their option, may be allowed to continue contributions" in eps
    faq = _text("epfo-revamped-ecr-faqs-2025-10-08.txt")
    assert "is not admissible beyond the age of 58 years, unless the employer has" in faq
    assert (pa.SUPERANNUATION_AGE, pa.DEFERRAL_LIMIT_AGE) == (58, 60)


@pytest.mark.parametrize("ym,deferred,state", [
    ((2026, 5), False, pa.DUE),
    ((2026, 6), False, pa.BIRTHDAY_MONTH),
    ((2026, 7), False, pa.NOT_DUE),
    ((2027, 3), False, pa.NOT_DUE),
    ((2026, 7), True, pa.DUE),
    ((2028, 5), True, pa.DUE),
    ((2028, 6), True, pa.BIRTHDAY_MONTH),
    ((2028, 7), True, pa.NOT_DUE),
])
def test_the_share_by_month(ym, deferred, state):
    got, sentence = pa.pension_share(BORN, ym[0], ym[1], deferred)
    assert got == state
    assert (sentence is not None) == (state == pa.BIRTHDAY_MONTH)


def test_an_unknown_date_of_birth_decides_nothing():
    assert pa.pension_share(None, 2026, 7, False) == (pa.DUE, None)
    assert pa.pension_share("not a date", 2026, 7, False) == (pa.DUE, None)


def test_a_29_february_birthday_is_named():
    state, sentence = pa.pension_share("1968-02-29", 2026, 2, False)
    assert state == pa.BIRTHDAY_MONTH and "29 February" in sentence


def _emp(**kw):
    return {"id": "E1", "name": "Ravi", "pf_applicable": True, "eps_eligible": True, "date_of_birth": BORN.isoformat(),
            "eps_deferred_to_60": False, **kw}


def test_a_slip_after_the_birthday_month_carries_no_pension_share_and_with_deferral_it_does():
    from services.payroll import contributions
    after, _ = contributions._pf_for_slip(_emp(), 15_000_00, "2026-27", 8)        # August 2026
    assert after["employer_eps"] == 0 and after["employer"] > 0 and after["employer_epf"] == after["employer"]
    kept, _ = contributions._pf_for_slip(_emp(eps_deferred_to_60=True), 15_000_00, "2026-27", 8)
    assert kept["employer_eps"] > 0
    june, _ = contributions._pf_for_slip(_emp(), 15_000_00, "2026-27", 6)         # the birthday month: in full, as before
    assert june["employer_eps"] > 0
    before, _ = contributions._pf_for_slip(_emp(), 15_000_00, "2026-27", 5)
    assert before["employer_eps"] == june["employer_eps"]


def test_the_run_names_the_birthday_month_once_per_member():
    from services.payroll import contributions
    gaps = contributions._pension_age_gaps([_emp(), _emp(id="E2", name="Asha", date_of_birth="1990-01-01"),
                                      _emp(id="E3", name="Not in PF", pf_applicable=False)], "2026-06")
    assert len(gaps) == 1 and gaps[0].startswith("Ravi: ") and "turns 58" in gaps[0]
    assert contributions._pension_age_gaps([_emp()], "2026-07") == []
