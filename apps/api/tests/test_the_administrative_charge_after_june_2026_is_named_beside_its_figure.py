"""The EPF administrative charge after the 1952 Scheme was superseded on 29-06-2026 (POST-A-726 point 17, POST-A-523).

THE RULES UNDER TEST
    * S.O. 2011(E) of 21-05-2018 (stored) fixed 0.50% of pay with a Rs 500 minimum a month per establishment, and Rs 75 for one with
      no contributory member, under paragraphs 30 and 39 of the 1952 Scheme. The 2026 Scheme superseded that Scheme on 29-06-2026 and
      leaves the percentage to the Central Government (paragraphs 28(2), 29(1)); no notification under it has been read. So:
    * for the wage months June to August 2026 (the supersession falls in June), the PF hand-off names the open point beside the
      administrative charge figure, where the CA compares it with the challan the portal raises; a month before names nothing, and nor
      does one from September 2026, for which EPFO's own FAQs state the same charge and minimum (POST-A-906);
    * the run keeps computing the 2018 figures and is NOT held for a reason on this account (it would hold every run of every client
      of those months while the figure reaches no return);
    * the figure's note states the 2018 figures and the Rs 75 minimum for a month with no contributory member, which nothing posts;
      an empty run still computes nothing.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import routers.payroll as pr
from domain.payroll import handoff as h
from domain.payroll.statutory import ADMIN_CHARGE_SCHEME_SUPERSEDED_ON, ADMIN_CHARGE_STATED_FROM, admin_charge_caveat, admin_charge_for_establishment

STORED = "S.O. 2011(E) of 21-05-2018"
ECR_TOTALS = {"members": 5, "gross_wages": 2_00_000, "epf_wages": 1_80_000, "eps_wages": 1_80_000, "epf_contribution": 21_600,
              "eps_contribution": 15_000}


def _admin_note(month: str) -> str:
    panel = h.epf_obligation(
        wage_month=month, due_date="2026-10-15", establishment_code="MHBAN0012345000", identity_gaps=[], file_totals=ECR_TOTALS,
        edli_paise=90_000, admin_paise=50_000, problems=[], filable=True, filename="ECR.txt", blocking_months=[],
        sequence_note=None, required_returns=["regular"], return_type_reason=None, interest_note=None, recorded=None)
    figure = next(f for f in panel.confirm if f.label.startswith("Administrative charges"))
    return figure.note


def test_the_open_point_is_named_from_the_month_the_scheme_was_superseded_in():
    assert ADMIN_CHARGE_SCHEME_SUPERSEDED_ON.isoformat() == "2026-06-29"
    for month in ("2026-06", "2026-07", "2026-08"):
        sentence = admin_charge_caveat(month)
        assert sentence and STORED in sentence and "29-06-2026" in sentence and "paragraph 29(1)" in sentence, month
        assert "check its figure" in sentence, "the CA is told where the charge is raised"
    # From the wage month September 2026 EPFO's own FAQs state the charge and its minimum (POST-A-906), so nothing is left to say.
    for month in ("2026-05", "2025-04", "2018-06", "2026-09", "2026-10", "2027-03", "2028-01"):
        assert admin_charge_caveat(month) is None, month
    for unreadable in (None, "", "2026", "June-26"):
        assert admin_charge_caveat(unreadable) is None


def test_the_faqs_that_settle_the_charge_say_what_the_product_uses():
    text = (Path(__file__).resolve().parents[3] / "docs/compliance/sources/labour-codes/epfo-faqs-wage-ceiling-25000-2026-09.txt").read_text()
    assert ADMIN_CHARGE_STATED_FROM == (2026, 9)
    flat = " ".join(text.split())
    assert "(0.50% of ₹17,333.33)" in flat and "₹500" in flat and "₹75" in flat


def test_the_hand_off_names_it_beside_the_figure_from_june_to_august_2026_only():
    named = _admin_note("2026-08")
    assert STORED in named and "no text read settles" in named
    for month in ("2026-05", "2026-09", "2026-10"):
        assert STORED not in _admin_note(month) and "no text read settles" not in _admin_note(month), month
    for note in (named, _admin_note("2026-05"), _admin_note("2026-10")):
        assert "S.O. 2011(E) of 2018" in note and "₹75 minimum" in note and "which nothing here posts" in note
        assert "Subject to the ₹500-per-establishment minimum." not in note


def test_the_run_is_not_held_for_it():
    import inspect
    src = inspect.getsource(pr)
    assert "admin_charge_caveat" not in src and "admin_charge_gap" not in src, (
        "the open point is a caveat beside the figure, not a run gap every release would have to answer")


def test_an_empty_run_still_computes_nothing_and_the_floor_is_the_2018_one():
    assert admin_charge_for_establishment(0) == 0
    assert admin_charge_for_establishment(18_000) == 50_000
    assert admin_charge_for_establishment(60_000) == 60_000


@pytest.mark.parametrize("month", ["2026-06", "2026-08"])
def test_the_caveat_is_the_registrys_sentence_word_for_word(month):
    assert admin_charge_caveat(month) in _admin_note(month)


def _warnings(month: str) -> list[str]:
    return h.epf_obligation(
        wage_month=month, due_date="2026-10-15", establishment_code="MHBAN0012345000", identity_gaps=[], file_totals=ECR_TOTALS,
        edli_paise=90_000, admin_paise=50_000, problems=[], filable=True, filename="ECR.txt", blocking_months=[],
        sequence_note=None, required_returns=["regular"], return_type_reason=None, interest_note=None, recorded=None).warnings


def test_the_2026_schemes_late_fee_is_named_on_every_panel_and_not_computed():
    """The fee turns on when a return is FILED, which the panel cannot know, so it is said from the Scheme's date on every panel."""
    for month in ("2026-05", "2026-10"):
        assert h.EPF_LATE_FEE in _warnings(month), month
    assert "From 29 June 2026" in h.EPF_LATE_FEE and "₹500 for each day" in h.EPF_LATE_FEE
    assert "paragraph 29(2)" in h.EPF_LATE_FEE and "not computed" in h.EPF_LATE_FEE
