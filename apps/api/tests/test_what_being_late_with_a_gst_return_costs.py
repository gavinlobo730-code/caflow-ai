"""GST-21 — §50 interest and the §47 late fee.

Every late GSTR-3B the product prepared carried nil interest and nil late fee:
`gstr3b_computer` hardcoded Table 5.1 to zeros and `services/filing_demo/
gstr3b.py` said so in its own text. The CA computed both by hand.

What these pin is the split between what is COMPUTED and what is REFUSED. The
interest rates are in the Act; the late-fee rates are notified figures, computed
for the years whose notifications were read and refused (with the range that IS
held, derived from the table) for the rest, because a fee written from memory is
a number a CA would pay over.
"""
import re
from datetime import date

import pytest

import domain.gst.late_filing as lf

from domain.gst.late_filing import (
    DAYS_IN_YEAR, GAP_LATE_FEE_RATES_NOT_HELD, LATE_FEE_RATES, SECTION_47_1_STATUTORY_CAP_PAISE, SECTION_47_1_STATUTORY_PER_DAY_PAISE,
    SECTION_50_1_RATE_BPS, SECTION_50_3_CEILING_BPS,
    SECTION_50_3_NOTIFIED_RATE_BPS, GAP_SECTION_50_3_RATE_NOT_HELD,
    days_late, interest_on_late_return, interest_on_undeclared_tax,
    interest_on_wrongly_availed_credit, late_fee,
)


# ── the rates ────────────────────────────────────────────────────────────────

def test_section_50_1_and_section_50_3_are_both_18_and_the_ceiling_is_not_the_rate():
    """§50(1) is 18%, notified by 13/2017-CT, and §50(3) is 18% too.

    §50(3) HAS BEEN CORRECTED FOUR TIMES. The module stated 24%, then refused,
    then stated 18%, then (18-09-2026) 24% again after reading s.111,
    9/2022-CT and 13/2017-CT. That last reading struck s.116 out because
    9/2022-CT does not commence it. The Act was read whole on 19-12-2026:

      * **s.111** delegates the rate with a ceiling: "not exceeding twenty-four
        per cent. as may be notified".
      * **s.116(1) with the Sixth Schedule** amends Notification 13/2017 itself:
        "against serial number 2, in column (3), for the figures "24", the
        figures "18" shall be substituted", with effect from 1st July, 2017.
      * **s.1(2)** leaves only "sections 100 to 114" to a notified date, so
        s.116 was law on assent and never needed 9/2022-CT.

    VERIFIED is True, and that is a claim about PROVENANCE: the primary
    documents were read, and the test below reads the stored copies again."""
    assert SECTION_50_1_RATE_BPS == 1800
    assert SECTION_50_3_CEILING_BPS == 2400          # "not exceeding 24%"
    assert SECTION_50_3_NOTIFIED_RATE_BPS == 1800    # 13/2017-CT as s.116 rewrote it
    assert lf.SECTION_50_3_RATE_VERIFIED is True
    for cite in ("s.111", "s.116", "Sixth Schedule", "13/2017", "not exceeding twenty-four"):
        assert cite in lf.SECTION_50_3_RATE_SOURCE
    assert DAYS_IN_YEAR == 365


def test_the_18_is_what_the_stored_act_and_notification_print():
    """The rate against the texts, so a fifth correction starts from them."""
    from pathlib import Path
    held = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
    act = " ".join((held / "gst-notifications" / "finance-act-2022-gazette.txt").read_text().split())
    assert "sections 100 to 114 shall come into force" in act
    schedule = act[act.rindex("THE SIXTH SCHEDULE"):]
    schedule = schedule[:schedule.index("THE SEVENTH SCHEDULE")]
    # The table's three columns run together in the extracted text, so the words are asked for in order and not as one sentence.
    assert re.search(r"661 ?\(E\).*serial number 2, in column \(3\).*for the figures “24”, the figures “18”", schedule), schedule
    assert "1st July, 2017" in schedule


# ── §50(1) on a late return ──────────────────────────────────────────────────

def test_interest_runs_on_the_cash_payable_and_not_the_gross():
    """Rule 88B(1). A taxpayer whose credit ledger covered the whole liability
    owes NO interest however late the return is — which is why the base is
    `cash_payable_paise` and not the output tax."""
    c = interest_on_late_return(due_date=date(2025, 7, 20), filed_on=date(2025, 9, 4),
                                cash_payable_paise=0)
    assert c.interest_paise == 0
    assert c.days == 46


def test_the_arithmetic_is_days_over_365():
    # ₹1,00,000 × 18% × 46/365 = ₹2,268.49…
    c = interest_on_late_return(due_date=date(2025, 7, 20), filed_on=date(2025, 9, 4),
                                cash_payable_paise=1_00_000_00)
    assert c.days == 46
    assert c.interest_paise == 2_268_50   # rounded UP to the paise


def test_interest_rounds_up_because_the_taxpayer_owes_it():
    """Understating a sum somebody OWES leaves them short and a residual demand
    follows. ESI rounds up for the same reason; the GST discount floors,
    because there understating the DISCOUNT cannot under-declare tax. Each
    takes the direction that is safe for whoever carries the liability."""
    c = interest_on_late_return(due_date=date(2025, 7, 20), filed_on=date(2025, 7, 21),
                                cash_payable_paise=1_00_00)   # ₹100, one day
    # ₹100 × 18% × 1/365 = ₹0.0493… → 5 paise, not 4.
    assert c.interest_paise == 5


def test_a_return_filed_on_time_costs_nothing():
    c = interest_on_late_return(due_date=date(2025, 7, 20), filed_on=date(2025, 7, 20),
                                cash_payable_paise=1_00_000_00)
    assert c.days == 0 and c.interest_paise == 0


def test_a_return_filed_early_is_not_negative():
    c = interest_on_late_return(due_date=date(2025, 7, 20), filed_on=date(2025, 7, 10),
                                cash_payable_paise=1_00_000_00)
    assert c.days == 0 and c.interest_paise == 0


def test_one_day_late_is_one_day():
    """The portal counts days, not months. Getting this in months would be the
    §201(1A) arithmetic, which is a different section and thirty times wrong
    here — see domain/tds/interest.py."""
    assert days_late(date(2025, 7, 20), date(2025, 7, 21)) == 1


def test_the_basis_cites_rule_88b_1():
    c = interest_on_late_return(due_date=date(2025, 7, 20), filed_on=date(2025, 9, 4),
                                cash_payable_paise=1_00_000_00)
    assert "88B(1)" in c.basis and "cash" in c.basis.lower()


def test_a_2020_period_with_no_turnover_or_state_recorded_gives_no_figure_and_asks():
    """The lower rates of 2020 are held since POST-A-763 and turn on the preceding year's turnover and the State. With neither recorded
    the answer is between two figures and neither is given (POST-A-998); the largest was shown until then."""
    c = interest_on_late_return(due_date=date(2020, 5, 20), filed_on=date(2020, 9, 1),
                                cash_payable_paise=1_00_000_00,
                                period_start=date(2020, 4, 1))
    assert c.interest_paise is None and c.days == 104
    assert "aggregate turnover of the year before" in c.gap and "the registration's State" in c.gap and "between ₹" in c.gap


def test_an_ordinary_period_carries_no_such_caveat():
    c = interest_on_late_return(due_date=date(2025, 7, 20), filed_on=date(2025, 9, 4),
                                cash_payable_paise=1_00_000_00,
                                period_start=date(2025, 6, 1))
    assert c.caveats == []


# ── Rule 88B(2) — the other case ─────────────────────────────────────────────

def test_undeclared_tax_bears_interest_on_the_whole_amount():
    """Rule 88B(1)'s cash-only relief reaches tax DECLARED in a late return.
    Tax that comes out of a §73/§74 proceeding gets none of it."""
    c = interest_on_undeclared_tax(due_date=date(2025, 7, 20), paid_on=date(2025, 9, 4),
                                   tax_paise=1_00_000_00)
    assert c.interest_paise == 2_268_50
    assert "88B(2)" in c.basis and "WHOLE" in c.basis


# ── §50(3) — wrongly availed credit ──────────────────────────────────────────

def test_credit_availed_but_never_utilised_is_refused_not_charged(monkeypatch):
    """Rule 88B(3) charges on credit wrongly availed AND UTILISED. Substituting
    the availed figure would charge a taxpayer who owes nothing, at the higher
    of the two rates."""
    import domain.gst.late_filing as lf
    monkeypatch.setattr(lf, "SECTION_50_3_NOTIFIED_RATE_BPS", 1800)
    out = lf.interest_on_wrongly_availed_credit(
        utilised_on=None, reversed_on=None, utilised_paise=None,
        availed_paise=5_00_000_00)
    assert out["refused"] is True
    assert "utilised" in out["reason"].lower()
    assert "₹5,00,000" in out["reason"], "the refusal names the figure it did NOT charge"


def test_a_recorded_utilisation_is_now_CHARGED_and_carries_its_source():
    """Every fact §50(3) needs is stated, so it computes — and the answer says
    which notification produced the figure.

    The caveat travels ON the charge rather than living in a comment, because
    the sub-section still prints twenty-four (its ceiling) and the notification
    as first issued said 24: a reader who knows either would take an unexplained
    18% for a mistake."""
    c = interest_on_wrongly_availed_credit(
        utilised_on=date(2025, 5, 10), reversed_on=date(2025, 8, 10),
        utilised_paise=1_00_000_00)
    assert not isinstance(c, dict), "with the rate held this is a charge, not a refusal"
    assert c.rate_bps == 1800
    assert c.caveats, "the source must not be dropped"
    caveat = " ".join(c.caveats)
    assert "13/2017" in caveat, "the notification that fixes the rate is named"
    assert "s.116" in caveat, "and the section that rewrote it"
    assert "ceiling, not the rate" in caveat, "the 24 still in the sub-section is explained"
    assert "concessional" not in caveat, (
        "the 2020/2021 provisos of 13/2017 speak of a person who fails to PAY tax, which is s.50(1); none reaches s.50(3)")


def test_the_rate_can_be_withdrawn_again_and_the_refusal_still_works():
    """The constant stays Optional deliberately. A later reader who finds 18%
    wrong must be able to set it back to None and get a REFUSAL rather than a
    wrong figure — which is the behaviour this module had, for good reason, and
    which would rot unexercised if nothing tested it."""
    import domain.gst.late_filing as lf_
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(lf_, "SECTION_50_3_NOTIFIED_RATE_BPS", None)
        out = lf_.interest_on_wrongly_availed_credit(
            utilised_on=date(2025, 5, 10), reversed_on=date(2025, 8, 10),
            utilised_paise=1_00_000_00)
        assert out["refused"] is True
        assert out["gap"] == GAP_SECTION_50_3_RATE_NOT_HELD
        assert out["ceiling_bps"] == 2400
        # And the rate refusal still comes BEFORE the missing facts: with no
        # rate there is nothing to compute however complete the facts are, so
        # asking for a utilisation date first sends the CA to fetch something
        # that changes nothing.
        no_facts = lf_.interest_on_wrongly_availed_credit(
            utilised_on=None, reversed_on=None, utilised_paise=None,
            availed_paise=5_00_000_00)
        assert no_facts["gap"] == GAP_SECTION_50_3_RATE_NOT_HELD


def test_the_engine_works_the_moment_the_rate_is_written_in(monkeypatch):
    """The gap is data, not a missing implementation — the same property
    LATE_FEE_RATES has. At 18% the arithmetic is ₹1,00,000 × 18% × 92/365,
    rounded UP because interest is owed."""
    import domain.gst.late_filing as lf
    monkeypatch.setattr(lf, "SECTION_50_3_NOTIFIED_RATE_BPS", 1800)
    c = lf.interest_on_wrongly_availed_credit(
        utilised_on=date(2025, 5, 10), reversed_on=date(2025, 8, 10),
        utilised_paise=1_00_000_00)
    assert c.rate_bps == 1800
    assert c.days == 92
    assert c.interest_paise == 4_536_99
    assert "18% per annum" in c.basis, "the basis must state the rate it used"


@pytest.mark.parametrize("missing", ["utilised_paise", "utilised_on", "reversed_on"])
def test_each_missing_fact_is_named(missing, monkeypatch):
    kw = dict(utilised_on=date(2025, 5, 10), reversed_on=date(2025, 8, 10),
              utilised_paise=1_00_000_00)
    kw[missing] = None
    # With the rate held, the FACTS become the reason again.
    import domain.gst.late_filing as lf
    monkeypatch.setattr(lf, "SECTION_50_3_NOTIFIED_RATE_BPS", 1800)
    out = lf.interest_on_wrongly_availed_credit(**kw)
    assert out["refused"] is True
    assert "utilised" in out["reason"].lower()


# ── §47 — the notified fee, and what it still refuses ────────────────────────

def test_the_notified_ladder_is_held_exactly():
    """Each figure is pinned EXACTLY here, which is what makes a later silent
    edit visible. `verified=True` is a claim about PROVENANCE and not about
    confidence: the notifications were read on 18-09-2026 (what each settled is
    in docs/compliance/sources/gst-notifications/README.md), and a rate stated
    from anywhere else must stay False."""
    r = LATE_FEE_RATES[("gstr3b", "2025-26")]
    assert r.per_day_paise == 50_00              # ₹25 CGST + ₹25 SGST
    assert r.nil_return_per_day_paise == 20_00   # ₹10 + ₹10
    assert r.nil_cap_paise == 500_00
    assert [(b.upto_paise, b.cap_paise) for b in r.turnover_caps] == [
        (1_50_00_000_00, 2_000_00),   # ≤ ₹1.5 crore
        (5_00_00_000_00, 5_000_00),   # ₹1.5 crore – ₹5 crore
        (None,          10_000_00),   # above ₹5 crore
    ]
    assert r.verified is True, (
        "a True here is a claim that the notification itself was read; these "
        "were, on 18-09-2026 — a rate added from a secondary source must say False"
    )
    assert "19/2021" in r.source


def test_gstr1_has_its_own_row_rather_than_inheriting_gstr3b():
    """20/2021 is a different notification from 19/2021. They happen to carry
    the same ladder, and deriving one from the other would hide the day they
    stop doing so."""
    assert "20/2021" in LATE_FEE_RATES[("gstr1", "2025-26")].source
    assert "19/2021" in LATE_FEE_RATES[("gstr3b", "2025-26")].source


def test_the_cap_is_banded_by_turnover_and_the_per_day_rate_is_not():
    """The asymmetry is the reason this is not one number. ₹50 a day is charged
    to everyone; only the ceiling moves."""
    r = LATE_FEE_RATES[("gstr3b", "2025-26")]
    assert r.cap_for(1_00_00_000_00) == 2_000_00     # ₹1 crore
    assert r.cap_for(1_50_00_000_00) == 2_000_00     # exactly ₹1.5 crore — INCLUSIVE
    assert r.cap_for(1_50_00_000_01) == 5_000_00     # a paisa over
    assert r.cap_for(5_00_00_000_00) == 5_000_00     # exactly ₹5 crore — INCLUSIVE
    assert r.cap_for(5_00_00_000_01) == 10_000_00


def test_an_unrecorded_turnover_gives_a_fee_only_where_every_cap_comes_to_the_same_one():
    """46 days at ₹50 is ₹2,300, over the ₹2,000 cap and under the other two: two answers, so no figure (POST-A-998; the lowest cap was taken
    until then). 40 days is ₹2,000, which no cap changes, so that one is given though nobody recorded a turnover."""
    out = late_fee(return_type="gstr3b", financial_year="2025-26",
                   due_date=date(2025, 7, 20), filed_on=date(2025, 9, 4))
    assert out["refused"] is True and out["code"] == lf.GAP_LATE_FEE_WAITS_FOR_A_FACT and out["days"] == 46 and "fee_paise" not in out
    assert "between ₹2,000 and ₹2,300" in out["reason"] and "not recorded on its GST settings" in out["reason"]
    forty = late_fee(return_type="gstr3b", financial_year="2025-26", due_date=date(2025, 7, 20), filed_on=date(2025, 8, 29))
    assert (forty.days, forty.fee_paise, forty.capped) == (40, 2_000_00, False)


def test_a_recorded_turnover_gives_the_fee():
    out = late_fee(return_type="gstr3b", financial_year="2025-26",
                   due_date=date(2025, 7, 20), filed_on=date(2025, 9, 4),
                   aggregate_turnover_paise=9_00_00_000_00)
    assert out.fee_paise == 46 * 50_00         # ₹2,300, well under the ₹10,000 cap
    assert out.capped is False
    assert out.cap_paise == 10_000_00


def test_a_nil_return_has_its_own_rate_AND_its_own_cap_and_is_not_banded():
    """A taxpayer with nothing to declare has the same ₹500 ceiling whatever
    their size, so a nil return is answered with no turnover recorded."""
    for turnover in (None, 9_00_00_000_00):
        out = late_fee(return_type="gstr3b", financial_year="2025-26",
                       due_date=date(2025, 7, 20), filed_on=date(2025, 9, 4),
                       is_nil_return=True, aggregate_turnover_paise=turnover)
        assert out.fee_paise == 500_00         # 46 × ₹20 = ₹920, capped at ₹500
        assert out.cap_paise == 500_00
    

def test_every_answer_carries_the_source_and_the_grading():
    out = late_fee(return_type="gstr3b", financial_year="2025-26",
                   due_date=date(2025, 7, 20), filed_on=date(2025, 9, 4),
                   aggregate_turnover_paise=1_00_00_000_00)
    assert out.caveats, "an [S]-graded figure must never be presented bare"
    joined = " ".join(out.caveats)
    assert "read off the notification" in joined, (
        "the source travels on the answer — and it says READ OFF now, which is "
        "a claim about provenance rather than about confidence"
    )
    assert "portal computes the fee itself" in joined, (
        "the portal is authoritative for this figure, and saying so is what "
        "makes it safe to state at all"
    )


def test_a_year_before_the_2021_ladder_IS_NOW_COMPUTED_at_the_2018_figures():
    """This asserted a REFUSAL until 18-09-2026 and now asserts a figure.

    The refusal was right for as long as 4/2018 and 76/2018 had not been read:
    they govern the earlier periods, they carry different caps, and charging
    those years at the 2021 ladder would be a rate that was not in force. Both
    were read on 18-09-2026 (what each settled is in
    docs/compliance/sources/gst-notifications/README.md), and what they say is that
    the PER-DAY RATE NEVER MOVED — ₹25 central tax, ₹10 for a nil return, the
    same figures 2021 kept. What 2021 added was the turnover-banded ceiling and
    the ₹500 nil cap.

    So the fork is entirely in the CAP, and an earlier year takes §47(1)'s own
    ₹5,000 under each Act because neither 2018 notification sets one."""
    out = late_fee(return_type="gstr3b", financial_year="2019-20",
                   due_date=date(2019, 7, 20), filed_on=date(2019, 9, 4), tax_period_start=date(2019, 6, 1))
    assert not isinstance(out, dict), "the 2018 ladder is held; this computes"
    assert out.days == 46
    assert out.fee_paise == 46 * 50_00
    assert out.cap_paise == 10_000_00, (
        "neither 4/2018 nor 76/2018 notifies a cap, so §47(1)'s own applies — "
        "NOT the 2021 ladder's ₹2,000, which did not exist yet"
    )
    assert "76/2018" in out.source


def test_a_nil_return_before_2021_has_no_five_hundred_rupee_cap():
    """The ₹500 nil ceiling is 19/2021's. Reading it back onto 2019 would cap a
    fee at a twentieth of what was chargeable."""
    out = late_fee(return_type="gstr3b", financial_year="2019-20",
                   due_date=date(2019, 7, 20), filed_on=date(2021, 1, 1), tax_period_start=date(2019, 6, 1),
                   is_nil_return=True)
    assert out.cap_paise == 10_000_00
    assert out.fee_paise == 10_000_00, "530 days at ₹20 is well past the cap"


def test_april_and_may_2021_are_inside_the_year_and_outside_the_notification():
    """19/2021 and 20/2021 run from the tax period JUNE 2021, and the rate table
    is keyed on a FINANCIAL year — so two months of FY 2021-22 belong to the
    earlier ladder. This is the one place the key is coarser than the
    notification, and the module says so rather than quietly rounding.

    A caller who names the period gets the right answer; one who does not is asked
    for it (POST-A-998); the banded cap was applied until then."""
    stated = late_fee(return_type="gstr3b", financial_year="2021-22",
                      due_date=date(2021, 5, 20), filed_on=date(2022, 1, 1),
                      tax_period_start=date(2021, 4, 1), aggregate_turnover_paise=1_00_00_000_00)
    assert stated.cap_paise == 10_000_00, "April 2021 is the 2018 ladder"

    unsaid = late_fee(return_type="gstr3b", financial_year="2021-22",
                      due_date=date(2021, 5, 20), filed_on=date(2022, 1, 1))
    assert unsaid["refused"] is True and "which month or quarter" in unsaid["reason"]

    june = late_fee(return_type="gstr3b", financial_year="2021-22",
                    due_date=date(2021, 7, 20), filed_on=date(2022, 1, 1),
                    tax_period_start=date(2021, 6, 1), aggregate_turnover_paise=1_00_00_000_00)
    assert june.cap_paise == 2_000_00, "June 2021 is the first banded period"


def test_the_statutory_figure_is_recorded_and_used_only_where_it_governs():
    """§47(1)'s ₹200 a day is still never a fallback — every monthly year from
    2017-18 is now held, so there is nothing to fall back FROM.

    §47(2)'s is different and IS used: 7/2023's table stops at ₹20 crore of
    aggregate turnover, so a taxpayer above it was never given a reduction and
    the statute is simply what applies to them. Using the statutory figure
    where the statute governs is not the same thing as using it where a
    notification exists and has not been read."""
    assert SECTION_47_1_STATUTORY_PER_DAY_PAISE == 200_00
    assert SECTION_47_1_STATUTORY_CAP_PAISE == 10_000_00
    assert lf.SECTION_47_2_STATUTORY_PER_DAY_PAISE == 200_00
    assert lf.SECTION_47_2_STATUTORY_CAP_BPS == 50

    top = lf.GSTR9_FEE_BANDS[-1]
    assert top.upto_aggregate_paise is None
    assert top.per_day_paise == lf.SECTION_47_2_STATUTORY_PER_DAY_PAISE
    assert top.cap_bps_of_state_turnover == lf.SECTION_47_2_STATUTORY_CAP_BPS


def test_the_monthly_ladder_now_covers_every_year_the_fee_has_existed():
    """There is no monthly year left to refuse. GSTR-1 and GSTR-3B did not
    exist before July 2017 and neither did §47's charge on them."""
    for rt in ("gstr1", "gstr3b"):
        for fy in ("2017-18", "2018-19", "2019-20", "2020-21",
                   "2021-22", "2026-27"):
            assert (rt, fy) in lf.LATE_FEE_RATES, f"{rt} {fy} is not held"
    assert lf.LATE_FEE_FIRST_HELD_FY == "2017-18"
    assert lf.LATE_FEE_BANDED_FROM_FY == "2021-22"


def test_the_annual_fee_is_its_own_sub_section_with_its_own_shape():
    """§47(2) is not a fourth row of the monthly table and could not be.

    Its ceiling is a PERCENTAGE of turnover in the State, so there is no
    cap_paise to write down without a figure about the taxpayer — and it is a
    DIFFERENT turnover from the one that picks the band, which is CGST §2(6)
    aggregate turnover, PAN-level and all-India. `client_gst_turnover` holds
    the second and nothing holds the first."""
    out = late_fee(return_type="gstr9", gstr9c_required=False, financial_year="2025-26",
                   due_date=date(2026, 12, 31), filed_on=date(2027, 1, 15),
                   aggregate_turnover_paise=2 * lf._CRORE)
    assert out["refused"] is True and out["days"] == 15 and "fee_paise" not in out
    assert out["code"] == lf.GAP_STATE_TURNOVER_NOT_HELD
    # ₹25 + ₹25 a day up to ₹5 crore, which the State's turnover can only lower: said, and not given as the fee (POST-A-998).
    assert "is ₹750, or 0.02 per cent of this client's turnover in this State" in out["reason"]


def test_the_annual_fee_with_no_turnover_recorded_names_the_three_rates_and_picks_none():
    out = late_fee(return_type="gstr9", gstr9c_required=False, financial_year="2025-26", due_date=date(2026, 12, 31), filed_on=date(2027, 1, 15))
    assert out["refused"] is True and "₹50, ₹100 or ₹200 a day" in out["reason"] and "between ₹750 and ₹3,000" in out["reason"]
    in_time = late_fee(return_type="gstr9", gstr9c_required=False, financial_year="2025-26", due_date=date(2026, 12, 31), filed_on=date(2026, 12, 31))
    assert in_time.fee_paise == 0


@pytest.mark.parametrize("required,said", [(None, "is not stated"), (True, "not recorded as furnished")])
def test_the_annual_fee_waits_for_the_gstr9c(required, said):
    """The fee runs to the day the return is complete (Circular 246/03/2025-GST, para 3.3), so with the GSTR-9C open its end is not known."""
    out = late_fee(return_type="gstr9", gstr9c_required=required, financial_year="2025-26", due_date=date(2026, 12, 31), filed_on=date(2026, 12, 20),
                   aggregate_turnover_paise=6 * lf._CRORE, state_turnover_paise=6 * lf._CRORE)
    assert out["refused"] is True and said in out["reason"]


def test_the_annual_cap_applies_once_the_state_turnover_is_given():
    """0.02 per cent under each Act — 4 basis points combined."""
    out = late_fee(return_type="gstr9", gstr9c_required=False, financial_year="2025-26",
                   due_date=date(2026, 12, 31), filed_on=date(2027, 12, 31),
                   aggregate_turnover_paise=2 * lf._CRORE,
                   state_turnover_paise=1 * lf._CRORE)
    assert out.cap_paise == 4_000_00, "0.04% of ₹1 crore"
    assert out.fee_paise == 4_000_00
    assert out.capped is True


def test_the_annual_bands_are_the_notifications_own_ladder():
    """₹25 a day to ₹5 crore, ₹50 a day to ₹20 crore, and above that the
    notification gives no reduction at all."""
    def fee(agg):
        return late_fee(return_type="gstr9", gstr9c_required=False, financial_year="2025-26",
                        due_date=date(2026, 12, 31), filed_on=date(2027, 1, 1),
                        aggregate_turnover_paise=agg, state_turnover_paise=100 * lf._CRORE).fee_paise
    assert fee(5 * lf._CRORE) == 1 * 50_00, "the band is INCLUSIVE at ₹5 crore"
    assert fee(6 * lf._CRORE) == 1 * 100_00
    assert fee(25 * lf._CRORE) == 1 * 200_00


def test_an_annual_year_before_the_notification_still_REFUSES():
    """7/2023 says nothing about FY 2021-22 and earlier except through its own
    amnesty proviso, so a year before it is refused rather than charged at a
    ladder that did not reach it."""
    out = late_fee(return_type="gstr9", gstr9c_required=False, financial_year="2021-22",
                   due_date=date(2022, 12, 31), filed_on=date(2024, 1, 15))
    assert out["refused"] is True
    assert out["code"] == GAP_LATE_FEE_RATES_NOT_HELD
    assert "7/2023" in out["reason"]
    assert "fee_paise" not in out


def test_the_2023_amnesty_window_is_honoured_and_has_closed():
    """The proviso caps FY 2017-18 to 2021-22 at ₹10,000 under each Act if the
    return was FURNISHED between 1 April and 30 June 2023. It is asked before
    the bands because it REPLACES them, and it needs no turnover at all."""
    inside = late_fee(return_type="gstr9", gstr9c_required=False, financial_year="2019-20",
                      due_date=date(2021, 3, 31), filed_on=date(2023, 5, 1))
    assert inside.fee_paise == 20_000_00
    assert inside.capped is True
    assert any("1 April and 30 June 2023" in c for c in inside.caveats)

    outside = late_fee(return_type="gstr9", gstr9c_required=False, financial_year="2019-20",
                       due_date=date(2021, 3, 31), filed_on=date(2023, 7, 1))
    assert outside["refused"] is True, "a day past the window and it is gone"


def test_an_unknown_return_type_is_still_refused_rather_than_defaulted():
    """No fee is held for CMP-08 or GSTR-6, nor for GSTR-4 before FY 2021-22, so each is refused (GSTR-4, GSTR-7 and
    GSTR-8 are held from 6-12-2026, POST-A-603). Falling back to the 3B ladder would charge one anyway."""
    for rt, fy in (("cmp08", "2025-26"), ("gstr6", "2025-26"), ("gstr4", "2020-21")):
        out = late_fee(return_type=rt, financial_year=fy,
                       due_date=date(2026, 12, 31), filed_on=date(2027, 1, 15))
        assert isinstance(out, dict) and out["refused"] is True, rt


@pytest.mark.parametrize("return_type, financial_year", [
    ("gstr3b", "2027-28"),   # a year AFTER the table: the sentence used to say the figures were "held from FY 2017-18"
    ("gstr1", "2016-17"),    # a year BEFORE it
    ("gstr4", "2020-21"),    # a return held only from a later year
    ("gstr6", "2025-26"),
])
def test_the_refusal_names_the_range_the_table_actually_holds(return_type, financial_year):
    """The refusal's sentence is what a CA reads on Table 5.1 beside a late return, and it used to say the notified
    figures "are held from FY 2017-18 (Notifications 19/2021 and 20/2021); an earlier period is governed by
    4/2018 and 76/2018". That was wrong three ways for the same refusal: 4/2018 and 76/2018 ARE held (from 2017-18),
    19/2021 and 20/2021 do not start there, and a year after the table (2027-28) is not "an earlier period" at all.

    It is built from the table's own first and last year now, and from the first year of the annual fee, so adding
    a year to `LATE_FEE_RATES` moves the sentence with it and no edit can leave it naming a range the table has
    stopped matching."""
    held = sorted({fy for (_rt, fy) in LATE_FEE_RATES})
    out = late_fee(return_type=return_type, financial_year=financial_year,
                   due_date=date(2030, 1, 1), filed_on=date(2030, 1, 15))
    assert isinstance(out, dict) and out["refused"] is True
    assert out["code"] == GAP_LATE_FEE_RATES_NOT_HELD
    reason = out["reason"]
    assert f"FY {held[0]} to FY {held[-1]}" in reason, reason
    assert f"from FY {lf.GSTR9_FEE_FIRST_HELD_FY}" in reason, reason
    assert "earlier period" not in reason, reason
    # the statutory figure stays a named non-fallback: charging it is four times the notified fee
    assert "NOT used as a fallback" in reason


def test_the_refusal_range_moves_when_the_table_grows(monkeypatch):
    """Proves the sentence is DERIVED rather than a constant that happens to equal today's table: add a year and the
    refusal for the year after it names the new last year."""
    template = LATE_FEE_RATES[("gstr3b", "2025-26")]
    monkeypatch.setitem(lf.LATE_FEE_RATES, ("gstr3b", "2027-28"), template)
    out = late_fee(return_type="gstr3b", financial_year="2030-31",
                   due_date=date(2031, 7, 20), filed_on=date(2031, 8, 1))
    assert "to FY 2027-28" in out["reason"], out["reason"]


# ── the wiring: Table 5.1 and the service ────────────────────────────────────

def _result():
    """One intra-state sale AND a purchase, so the CASH payable is strictly
    less than the gross output tax.

    The purchase is what makes these tests able to see the Rule 88B(1)
    distinction at all. A first draft had no purchases, so
    `cash_payable_cgst == outward_taxable_cgst` and the mutation that charges
    interest on the GROSS passed every assertion — the negative control caught
    the test, not the code.
    """
    from domain.gst.gstr3b_computer import (
        PurchaseTransaction, SalesTransaction,
    )
    from tests._an_empty_credit_ledger import compute_gstr3b
    sale = SalesTransaction(transaction_type="sales_invoice",
                            taxable_amount_paise=20_00_000_00,
                            cgst_paise=1_80_000_00, sgst_paise=1_80_000_00,
                            igst_paise=0, cess_paise=0,
                            supply_type="taxable", is_reverse_charge=False)
    purchase = PurchaseTransaction(taxable_amount_paise=10_00_000_00,
                                   cgst_paise=90_000_00, sgst_paise=90_000_00,
                                   igst_paise=0, cess_paise=0,
                                   is_reverse_charge=False)
    return compute_gstr3b([sale], [purchase], [])


def test_the_fixture_can_tell_cash_from_gross():
    """The assertion that makes the two below mean something."""
    r = _result()
    assert r.cash_payable_cgst == 90_000_00
    assert r.outward_taxable_cgst == 1_80_000_00


def test_table_5_1_stays_zeros_without_a_filing_date():
    """A return being PREPARED has no filing date, and computing against today
    would give the form a figure that changes every day it is not filed."""
    p = _result().as_gstn_payload("27AAAAA0000A1Z2", "062026")
    assert p["intr_ltfee"]["intr_details"] == {"iamt": 0, "camt": 0, "samt": 0, "csamt": 0}


def test_table_5_1_carries_interest_once_the_date_is_known():
    from datetime import date as _d
    from services.gst_return_service import late_filing_block
    block = late_filing_block(_result(), "062026", _d(2026, 9, 4))
    p = _result().as_gstn_payload("27AAAAA0000A1Z2", "062026", interest_by_head={c["head"]: c["interest_paise"] for c in block["interest_by_head"]})
    intr = p["intr_ltfee"]["intr_details"]
    # Due 20 July 2026, filed 4 September 2026 = 46 days, on ₹90,000 each side.
    assert intr["camt"] == 2_042 and intr["samt"] == 2_042
    assert intr["iamt"] == 0, "no IGST liability, so no IGST interest"


def test_the_late_fee_cell_stays_zero_whatever_is_passed():
    """The portal works the fee out itself (GSTR-3B manual, 5.1), in the utility's own block: `ltfee_details`, with the two heads s.47 charges."""
    p = _result().as_gstn_payload("27AAAAA0000A1Z2", "062026", interest_by_head={"cgst": 1_00})
    assert p["intr_ltfee"]["ltfee_details"] == {"camt": 0, "samt": 0}


def test_the_service_block_is_absent_until_a_date_is_given():
    from services.gst_return_service import late_filing_block
    out = late_filing_block(_result(), "062026", None)
    assert out["available"] is False and "filing date" in out["reason"]


def test_the_service_block_names_the_due_date_and_the_days():
    from datetime import date as _d
    from services.gst_return_service import late_filing_block
    out = late_filing_block(_result(), "062026", _d(2026, 9, 4), aggregate_turnover_paise=1_00_00_000_00)
    assert out["available"] is True
    assert out["due_date"] == "2026-07-20"     # 20th of the following month
    assert out["days_late"] == 46
    # ₹90,000 × 18% × 46/365 = ₹2,041.64…, rounded UP to ₹2,041.65 per head.
    # Table 5.1 shows ₹2,042 because the FORM is in whole rupees (§170, half up)
    # — the paise figure here is the one the working is checked against.
    assert out["interest_total_paise"] == 2 * 2_041_65
    # FY 2026-27 is inside the held ladder, so the fee is now COMPUTED. It was
    # a refusal until the notified figures were written in.
    assert out["late_fee"].get("refused") is not True
    assert out["late_fee"]["fee_paise"] == 2_000_00   # 46 x Rs50, capped
    # With no turnover recorded the interest stands and the fee asks for it.
    unsaid = late_filing_block(_result(), "062026", _d(2026, 9, 4))
    assert unsaid["interest_total_paise"] == out["interest_total_paise"] and unsaid["late_fee"]["refused"] is True


def test_the_late_fee_is_keyed_on_the_return_periods_own_financial_year():
    """March 2026's 3B is due on 20 April 2026, which falls in FY 2026-27 — so
    keying off the DUE date would look up the wrong year's notification on
    every March return, the one month a firm files late most often."""
    from datetime import date as _d
    from services.gst_return_service import late_filing_block
    out = late_filing_block(_result(), "032026", _d(2026, 6, 15))
    assert out["due_date"] == "2026-04-20"
    assert out["late_fee"]["financial_year"] == "2025-26"


def test_a_malformed_period_does_not_raise():
    from datetime import date as _d
    from services.gst_return_service import late_filing_block
    assert late_filing_block(_result(), "not-a-period", _d(2026, 9, 4))["available"] is False


@pytest.mark.parametrize("spelling", ["cmp08", "CMP-08"])
def test_cmp_08_shows_no_late_fee_and_says_why(spelling):
    """POST-A-765. Section 47(1) charges returns; Rule 62(1)(i) makes CMP-08 a statement of tax paid. Both read from the stored texts."""
    from pathlib import Path
    held = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
    act = " ".join((held / "gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt").read_text().split())
    assert "required under section 39 or section 45 2 [or section 52 ] by the due date shall pay a late fee" in act
    rules = " ".join((held / "gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt").read_text().split())
    assert "containing the details of payment of self-assessed tax in FORM GST CMP-08" in rules
    out = late_fee(return_type=spelling, financial_year="2026-27", due_date=date(2026, 7, 18), filed_on=date(2026, 8, 1))
    assert out["refused"] is True and out["code"] == "no_late_fee_found_for_cmp08" and out["days"] == 14
    assert "fee_paise" not in out and "GSTR-4" in out["reason"] and "section 50(1)" in out["reason"]
