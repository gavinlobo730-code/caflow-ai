"""A State that stopped charging professional tax is a nil, not a deduction the run missed (POST-C-146).

Payroll named Chhattisgarh and Odisha as States "whose slabs are not built in", so a client with staff there was told a deduction was missed that is not
due. Chhattisgarh exempted everyone from 01-04-2011; Odisha repealed its Act from 01-04-2026, so a wage month before that is still a gap. Each date is
held here to the State's own stored text.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from domain.payroll import firm_rates, professional_tax as pt
from routers.payroll import _compute_pt, _states_pt_is_deducted_in, _statutory_gaps
from services import compliance_obligation_service as ob

TEXTS = Path(__file__).resolve().parents[3] / "docs/compliance/sources/state-professional-tax"
MARCH, APRIL = date(2026, 3, 31), date(2026, 4, 30)
STAFF = {"name": "Asha", "pt_applicable": True}


def _slabs(state: str, since: str) -> list[dict]:
    return [{"state": state, "effective_from": since, "from_paise": 0, "to_paise": None, "amount_paise": 200_00}]


@pytest.mark.parametrize("state,words", [
    ("CG", ("exempts from the operation of all the provisions of the said Adhiniyam", "with effect from 01-04-2011")),
    ("OD", ("It shall be deemed to have come into force with effect from the 1st day of April, 2026", "Odisha Ordinance 2 of 2026")),
])
def test_the_day_is_the_states_own_text(state, words):
    said = " ".join((TEXTS / pt.ENDED_STATES[state].text).read_text(encoding="utf-8").split())
    for w in words:
        assert w in said or w.replace("Adhiniyam", "") in said, w


def test_odisha_is_a_gap_before_the_repeal_and_a_nil_after():
    before, after = pt.classify_state("OD", MARCH), pt.classify_state("OD", APRIL)
    assert before.is_gap and "NOTHING has been deducted" in before.note
    assert not after.is_gap and "since 01 Apr 2026" in after.note and "Ordinance 2 of 2026" in after.note
    assert not pt.classify_state("OD").is_gap, "no date is current law"
    assert "OD" in pt.levying_states(MARCH) and "OD" not in pt.levying_states(APRIL)


def test_chhattisgarh_is_a_nil_in_every_month():
    assert not pt.classify_state("CG", date(2025, 4, 30)).is_gap and "CG" not in pt.LEVYING_STATES
    assert "since 01 Apr 2011" in pt.classify_state("CG").note and pt.state_name("CG") == "Chhattisgarh"


def test_the_run_and_the_calendar_say_nothing_is_missed():
    assert [g for g in _statutory_gaps({**STAFF, "pt_state": "OD"}, set(), APRIL) if "rofessional" in g] == []
    assert [g for g in _statutory_gaps({**STAFF, "pt_state": "OD"}, set(), MARCH) if "rofessional" in g]
    for fy, named in (("2026-27", False), ("2025-26", True)):
        _specs, said = ob._professional_tax_obligations(fy, [ob.PtState("OD"), ob.PtState("GJ")])
        assert ("Odisha" in " ".join(said)) is named and "Gujarat" in " ".join(said)


def test_slabs_a_firm_recorded_before_the_repeal_stop_and_the_run_says_so():
    old = _slabs("OD", "2024-04-01")
    assert _compute_pt(50_000_00, "OD", month=3, firm_slabs=old, on=MARCH) == 200_00
    assert _compute_pt(50_000_00, "OD", month=4, firm_slabs=old, on=APRIL) == 0
    assert firm_rates.slabs_of_a_tax_that_ended(old, MARCH) == []
    assert "are not used from 01 Apr 2026" in firm_rates.slabs_of_a_tax_that_ended(old, APRIL)[0]


def test_slabs_recorded_from_a_later_day_are_used_because_the_firm_has_read_something_newer():
    new = _slabs("OD", "2027-01-01")
    assert _compute_pt(50_000_00, "OD", month=1, firm_slabs=new, on=date(2027, 1, 31)) == 200_00
    assert firm_rates.slabs_of_a_tax_that_ended(new, date(2027, 1, 31)) == []


def test_punjabs_gap_names_its_own_act_and_who_pays_it():
    act = " ".join((TEXTS / "punjab-state-development-tax-act-2018.txt").read_text(encoding="utf-8").split())
    assert "Senior citizens shall, however, be exempted" in act and "only if they are income tax payees" in act and "Rs. 200/- per month" in act
    note = pt.classify_state("PB").note
    assert pt.classify_state("PB").is_gap and "State Development Tax Act 2018" in note and "₹200 a month" in note and "senior citizen" in note


def test_a_certificate_is_asked_for_only_where_tax_is_deducted():
    """The sentence reads "is being deducted for employees in ...": it was said of a State whose slabs nobody holds, and would have been of Odisha."""
    staff = [{**STAFF, "pt_state": s} for s in ("KA", "gj", "OD", "AS", "")] + [{"pt_state": "MH", "pt_applicable": False}]
    assert _states_pt_is_deducted_in(staff, {"AS"}) == {"KA", "AS"}
