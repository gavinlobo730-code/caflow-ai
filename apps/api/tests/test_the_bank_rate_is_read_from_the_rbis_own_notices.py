"""MSMED section 16 interest takes the RBI Bank Rate from the RBI's own notices when no rate is typed (POST-A-596).

WHAT WAS MISSING
    `domain/income_tax/msmed_interest.py` refused the section 16 charge unless the CA typed the Bank Rate, so the MSME screen
    showed a dash for every late bill. Read on 8-12-2026: the Act (India Code, the central Act's own file, stored in
    docs/compliance/sources/msmed-act) does not define "bank rate"; section 16 charges "three times of the bank rate notified by
    the Reserve Bank". The RBI notifies each change in a notice headed "Change in Bank Rate", "with immediate effect"; the seven
    since 8 February 2023 are stored in docs/compliance/sources/rbi-bank-rate, each naming the one before it. The ledger line
    listed five changes and missed the sixth, 4 December 2026 (5.75% to 6.25%), which is why the notices were read again.

WHAT THIS HOLDS
    * every entry of the table is the rate its stored notice moved to, from the rate the entry before it holds, and each notice
      names the one before it, so no change is missing between 8 February 2023 and the day the table was checked;
    * a period inside one rate is charged at three times it and says which notice; a typed rate wins;
    * a period during which the RBI changed the rate, or one starting before the table, is not charged from the table: the
      reason names the rates, the total is a dash and not the sum of the rest;
    * a monthly rest ending after the day the notices were last read waits for the rate the CA records for the days since, and no
      figure stands for the amount or the total until then; what is known of it is said in words (POST-A-998). It was charged at
      the last rate held and called provisional until 2-1-2027.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from domain.income_tax import msmed_interest as m

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"


def _text(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def _amount(due_by, settled_on=None, principal=1_000_000):
    return m.LateAmount(bill_id="b1", bill_no="PB-1", vendor_name="Small Supplier", principal_paise=principal,
                        due_by=due_by, settled_on=settled_on)


def test_each_rate_is_the_one_its_notice_moved_to_and_the_chain_is_unbroken():
    history = m.BANK_RATE_HISTORY
    for i, change in enumerate(history):
        notice = _text(SOURCES / "rbi-bank-rate" / f"{change.effective_from.isoformat()}-change-in-bank-rate.txt")
        moved = re.search(r"from (\d+\.\d\d) per cent to (\d+\.\d\d) per cent with immediate effect", notice)
        assert moved, change
        assert round(float(moved.group(2)) * 100) == change.bank_rate_bps, change
        reference = change.notice.split(" of ")[0]
        assert all(part in notice for part in reference.split()), f"{change.notice} is not the stored notice"
        assert change.effective_from.strftime("%B %d, %Y") in notice
        if i:
            before = history[i - 1]
            assert round(float(moved.group(1)) * 100) == before.bank_rate_bps, "a change is missing between two notices"
            assert before.notice.split(" of ")[0].split()[1].lower() in notice.lower(), "the notice does not name the one before"
    assert [c.effective_from for c in history] == sorted(c.effective_from for c in history)
    assert history[-1].effective_from <= m.BANK_RATE_CHECKED_ON


def test_the_act_charges_three_times_the_notified_rate_and_does_not_define_it():
    act = _text(SOURCES / "msmed-act" / "msmed-act-2006.txt")
    assert "at three times of the bank rate notified by the Reserve Bank" in act
    assert "compound interest with monthly rests" in act
    assert "“bank rate” means" not in act and '"bank rate" means' not in act


def test_a_period_inside_one_rate_is_charged_from_the_table_and_a_typed_rate_wins():
    # due 1 July 2025: 2 July 2025 to 2 November 2025 is four rests, all at 5.75% (6 June to 4 December 2025).
    r = m.compute([_amount(date(2025, 7, 1), settled_on=date(2025, 11, 2))], financial_year="2025-26")
    row = r.amounts[0]
    assert (row.months, row.bank_rate_bps, row.annual_rate_bps, row.rate_source) == (4, 575, 1725, m.RATE_FROM_RBI_NOTICES)
    assert row.interest_paise == m.compound_interest_paise(1_000_000, 1725, 4)
    assert "RBI/2025-26/45" in row.reason
    assert (r.interest_paise, r.charged_rate_bps, r.bank_rate_source) == (row.interest_paise, 1725, m.RATE_FROM_RBI_NOTICES)
    assert m.BANK_RATE_FROM_THE_RBI in r.caveats and r.bank_rate_asked_since is None and not r.gaps

    typed = m.compute([_amount(date(2025, 7, 1), settled_on=date(2025, 11, 2))], financial_year="2025-26", bank_rate_bps=600)
    assert (typed.amounts[0].bank_rate_bps, typed.amounts[0].rate_source, typed.bank_rate_source) == (600, "recorded", "recorded")
    assert typed.interest_paise == m.compound_interest_paise(1_000_000, 1800, 4)
    assert m.BANK_RATE_FROM_THE_RBI not in typed.caveats


def test_a_change_during_the_period_charges_each_rest_at_the_rate_in_force_on_its_last_day():
    """POST-A-726 (15): the Calcutta High Court held the incidence is "at each
    monthly rest", the rates "fluctuating along with the RBI-notified rates"
    (V.K. Patel v. Simplex, 09-07-2024), and the Gauhati High Court agreed.
    Due 1-11-2025, settled 2-2-2026: three rests ending 1-12-2025 (5.75%),
    1-1-2026 (5.50%) and 1-2-2026 (5.50%), each tripled. Rs 5,000 grows by
    (1 + 17.25%/12)(1 + 16.5%/12)^2, which is Rs 212.32 rounded up."""
    inside = _amount(date(2025, 7, 1), settled_on=date(2025, 11, 2))
    spanning = m.LateAmount(bill_id="b2", bill_no="PB-2", vendor_name="Another Supplier", principal_paise=500_000,
                            due_by=date(2025, 11, 1), settled_on=date(2026, 2, 2))
    r = m.compute([inside, spanning], financial_year="2025-26")
    row = r.amounts[1]
    assert row.months == 3 and row.interest_paise == 21_232
    assert row.bank_rate_bps is None, "no single rate stands for the amount"
    assert "5.75% from 2 November 2025, 5.50% from 5 December 2025" in row.reason
    assert "each monthly rest is charged at three times the rate in force on its last day" in row.reason
    assert r.interest_paise == r.amounts[0].interest_paise + 21_232
    assert r.charged_rate_bps is None, "two rates were used, so no one rate is the year's"
    assert m.BANK_RATE_IS_NOT_HELD not in r.gaps


def test_one_rate_repeated_is_the_single_rate_compounding():
    assert m.compound_interest_at_rates_paise(1_000_000, [2025] * 7) == m.compound_interest_paise(1_000_000, 2025, 7)


def test_a_period_before_the_table_is_refused_and_a_change_on_the_last_rest_day_does_not_count():
    early = m.compute([_amount(date(2022, 12, 1), settled_on=date(2023, 3, 2))], financial_year="2022-23")
    assert early.amounts[0].interest_paise is None and "the table starts on 8 February 2023" in early.amounts[0].reason
    # 8 January 2025 + 1 month = 8 February 2025; the 7 February change falls inside, the 9 April one does not.
    edge = m.compute([_amount(date(2025, 3, 8), settled_on=date(2025, 4, 9))], financial_year="2024-25")
    assert edge.amounts[0].bank_rate_bps == 650 and edge.amounts[0].months == 1


def _rests(start: date, months: int) -> list[date]:
    return [m._add_months(start, k) - m.timedelta(days=1) for k in range(1, months + 1)]


def test_a_rest_after_the_day_the_notices_were_read_waits_for_the_rate_since_then():
    """Due 30 September 2026 and unpaid on 2 February 2027: four rests, ending 31 October and 30 November 2026 (5.75%), 31 December and
    31 January. The notices were read on 8 December, so two of the four wait."""
    known = m.LateAmount(bill_id="b0", bill_no="PB-0", vendor_name="Settled Supplier", principal_paise=500_000,
                         due_by=date(2025, 7, 1), settled_on=date(2025, 11, 2))
    late = _amount(date(2026, 9, 30))
    r = m.compute([known, late], financial_year="2026-27", as_at=date(2027, 2, 2))
    row = r.amounts[1]
    assert [d > m.BANK_RATE_CHECKED_ON for d in _rests(date(2026, 10, 1), 4)] == [False, False, True, True]
    assert (row.months, row.interest_paise, row.bank_rate_bps, row.rate_source) == (4, None, None, None)
    to_the_day = m.compound_interest_at_rates_paise(1_000_000, [1725, 1725])
    assert "2 of these 4 monthly rest(s) ended after that day" in row.reason
    assert f"For the 2 before it the interest is {m.rupee_text(to_the_day)}." in row.reason
    assert r.amounts[0].interest_paise and r.interest_paise is None, "the total is not the sum of the ones that are known"
    assert r.bank_rate_asked_since == m.BANK_RATE_CHECKED_ON.isoformat()
    assert m.BANK_RATE_SINCE_IS_NOT_READ in r.gaps and m.BANK_RATE_IS_NOT_HELD not in r.gaps


def test_the_rate_recorded_for_the_days_since_charges_those_rests_and_no_other():
    late = _amount(date(2026, 9, 30))
    r = m.compute([late], financial_year="2026-27", as_at=date(2027, 2, 2), bank_rate_since_bps=650)
    assert r.amounts[0].interest_paise == m.compound_interest_at_rates_paise(1_000_000, [1725, 1725, 1950, 1950]) == r.interest_paise
    assert "the RBI's notices to 8 December 2026, and the 6.50% recorded here after it" in r.amounts[0].reason
    assert m.BANK_RATE_SINCE_IS_RECORDED in r.caveats and not r.gaps and r.charged_rate_bps is None
    assert r.bank_rate_asked_since == m.BANK_RATE_CHECKED_ON.isoformat(), "the box stays, so the rate can be changed"
    # A period wholly after the day, and one whose notices give the same rate, each have one rate.
    after = m.compute([_amount(date(2026, 12, 31))], financial_year="2026-27", as_at=date(2027, 3, 5), bank_rate_since_bps=625)
    assert (after.amounts[0].months, after.amounts[0].bank_rate_bps, after.charged_rate_bps) == (2, 625, 1875)
    assert after.interest_paise == m.compound_interest_paise(1_000_000, 1875, 2)
    same = m.compute([_amount(date(2026, 12, 4))], financial_year="2026-27", as_at=date(2027, 2, 10), bank_rate_since_bps=625)
    assert (same.amounts[0].bank_rate_bps, same.interest_paise) == (625, m.compound_interest_paise(1_000_000, 1875, 2))


def test_the_rate_since_is_not_asked_where_nothing_turns_on_it():
    settled = _amount(date(2026, 9, 30), settled_on=date(2026, 12, 2))
    part = _amount(date(2026, 12, 20))
    for given in (None, 700):
        r = m.compute([settled, part], financial_year="2026-27", as_at=date(2027, 1, 5), bank_rate_since_bps=given)
        assert r.interest_paise == m.compound_interest_paise(1_000_000, 1725, 2) and not r.gaps
        assert r.bank_rate_asked_since is None and m.BANK_RATE_SINCE_IS_RECORDED not in r.caveats
    typed = m.compute([_amount(date(2026, 9, 30))], financial_year="2026-27", as_at=date(2027, 2, 2), bank_rate_bps=600)
    assert typed.interest_paise == m.compound_interest_paise(1_000_000, 1800, 4) and typed.bank_rate_asked_since is None


def test_a_part_month_needs_no_rate():
    r = m.compute([_amount(date(2022, 1, 1), settled_on=date(2022, 1, 20))], financial_year="2021-22")
    assert r.amounts[0].interest_paise == 0 and r.interest_paise == 0 and not r.gaps
