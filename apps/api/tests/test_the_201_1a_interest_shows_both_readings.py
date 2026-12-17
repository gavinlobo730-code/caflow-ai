"""s.201(1A) interest is shown by the calendar, as TRACES charges it, and in 30-day periods, as the tribunals read it (POST-A-726 (3)).

ITAT Mumbai in UTI Mutual Fund v. DCIT CPC-TDS (01-07-2019, para 7.7): "month is to be interpreted as period of 30 days and not British
Calendar Month", with ITAT Delhi and Ahmedabad the same, following the Gujarat High Court in CIT v. Arvind Mills on rule 119A's
identical words. The same orders record that TRACES counts calendar months. So both figures, and the rulings named.
"""
from __future__ import annotations

from datetime import date

from domain.tds import interest


def test_a_period_count_is_thirty_day_periods_from_the_first_day():
    assert interest.months_in_30_day_periods(date(2025, 6, 15), date(2025, 7, 10)) == 1      # 26 days
    assert interest.months_in_30_day_periods(date(2025, 6, 1), date(2025, 6, 30)) == 1       # 30 days
    assert interest.months_in_30_day_periods(date(2025, 6, 1), date(2025, 7, 1)) == 2        # 31 days
    assert interest.months_in_30_day_periods(date(2025, 7, 1), date(2025, 6, 1)) == 0


def test_a_late_deposit_across_a_month_boundary_shows_both_figures():
    """Deducted 15 June, due 7 July, paid 10 July: two calendar months (June and July) but one 30-day period. On Rs 10,000 at 1.5%
    that is Rs 300 as TRACES charges it and Rs 150 as the rulings read the section."""
    r = interest.interest_on_late_deposit(tax_paise=10_000_00, deducted_on=date(2025, 6, 15), due_date=date(2025, 7, 7),
                                          deposited_on=date(2025, 7, 10))
    assert (r.months, r.interest_paise) == (2, 300_00)
    assert (r.months_by_rulings, r.interest_by_rulings_paise) == (1, 150_00)
    assert "as TRACES charges it" in r.reason and "UTI Mutual Fund" in r.reason and "1 instead of 2" in r.reason
    assert r.as_dict()["interest_by_rulings_paise"] == 150_00


def test_where_the_two_counts_agree_the_reason_says_so():
    r = interest.interest_on_late_deposit(tax_paise=10_000_00, deducted_on=date(2025, 6, 1), due_date=date(2025, 7, 7),
                                          deposited_on=date(2025, 7, 20))
    assert r.months == r.months_by_rulings == 2 and "the same count" in r.reason


def test_a_late_deduction_carries_the_second_figure_too():
    r = interest.interest_on_late_deduction(tax_paise=10_000_00, deductible_on=date(2025, 6, 25), deducted_on=date(2025, 7, 5))
    assert (r.months, r.months_by_rulings) == (2, 1)
    assert r.interest_by_rulings_paise == 100_00 and r.interest_paise == 200_00


def test_the_worksheet_carries_the_second_figure_and_its_note():
    from domain.tds import deposit_due
    assert "TRACES" in deposit_due.INTEREST_BY_RULINGS_NOTE and "Arvind Mills" in deposit_due.INTEREST_BY_RULINGS_NOTE
    line = deposit_due.SectionLine(section="194C", deductee_count=1, taxable_paise=0, tax_paise=10_000_00, deposited_paise=0,
                                   outstanding_paise=10_000_00, interest_paise=300_00, late_row_count=1,
                                   earliest_deduction_date=None, latest_deduction_date=None, interest_by_rulings_paise=150_00)
    sheet = deposit_due.Worksheet(month="2025-06", due_date=date(2025, 7, 7), as_at=date(2025, 7, 10), sections=(line,))
    d = sheet.as_dict()
    assert d["totals"]["interest_by_rulings_paise"] == 150_00
    assert d["totals"]["payable_paise"] == 10_300_00, "the payable figure stays the one TRACES will demand"
    assert d["interest_by_rulings_note"] == deposit_due.INTEREST_BY_RULINGS_NOTE
