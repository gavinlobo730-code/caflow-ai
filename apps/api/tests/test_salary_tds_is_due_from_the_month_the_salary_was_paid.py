"""Tax on salary is deducted when the salary is PAID, so its deposit is dated from the payment month (POST-A-466).

Section 192(1) of the 1961 Act ("shall, at the time of payment, deduct") and section 392(1) of the 2025 Act ("this deduction shall be
made at the time of such payment"); Rule 30(2) of the 1962 Rules and rule 218(2) of the 2026 Rules: "(a) on or before 30th day of
April where the income or amount is credited or paid in the month of March; and (b) in any other case, on or before seven days from
the end of the month in which (i) the deduction is made". Read 18-12-2026 (IST) from the stored texts.

The calendar keyed the deposit on the WAGE month with the date from that month, so November's salary paid on 1 December was shown due
on 7 December (the law says 7 January), and a challan paid on 5 January was counted late and closed nothing.
"""
from __future__ import annotations

from datetime import date

import pytest

from domain import compliance_engine as ce
from domain.compliance import dates_in_force
from repositories.compliance_records_repository import compliance_records_repo
from services import compliance_obligation_service as cos
from services import tds_salary_deposit_closes_obligation as closer
from tests import stores

FY = "2026-27"


# ── the rule ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("wage, paid_on, due", [
    ((2026, 11), None, date(2026, 12, 7)),               # no payment recorded: the wage month's own date, the earliest
    ((2026, 11), date(2026, 11, 30), date(2026, 12, 7)),  # paid within the month: the same date
    ((2026, 11), date(2026, 12, 1), date(2027, 1, 7)),    # paid on 1 December: deducted in December, due 7 January
    ((2026, 11), date(2027, 1, 15), date(2027, 2, 7)),    # paid two months late: due from January
    ((2027, 2), date(2027, 3, 2), date(2027, 4, 30)),     # February's salary paid in March: (a) "paid in the month of March"
    ((2027, 3), date(2027, 3, 31), date(2027, 4, 30)),    # March's salary paid in March: 30 April
    ((2027, 3), date(2027, 4, 1), date(2027, 4, 30)),     # March's salary paid in April: the open reading keeps 30 April
    ((2026, 12), date(2026, 11, 28), date(2026, 12, 7)),  # paid in advance, in November: deducted in November
])
def test_the_deposit_is_due_from_the_month_the_salary_was_paid(wage, paid_on, due):
    assert ce.salary_tds_deposit_due_date(*wage, paid_on) == due


def test_march_salary_paid_after_march_names_the_other_reading_and_nothing_else_does():
    assert ce.salary_tds_deposit_open_reading(2027, 3, date(2027, 4, 1)) == date(2027, 5, 7)
    assert ce.salary_tds_deposit_open_reading(2027, 3, date(2027, 5, 3)) == date(2027, 6, 7)
    assert ce.salary_tds_deposit_open_reading(2027, 3, date(2027, 3, 31)) is None
    assert ce.salary_tds_deposit_open_reading(2027, 3, None) is None
    assert ce.salary_tds_deposit_open_reading(2026, 11, date(2026, 12, 1)) is None   # (b) settles every other month


def test_the_date_in_force_is_the_rule_with_any_recorded_extension():
    assert dates_in_force.salary_tds_deposit(2026, 11, date(2026, 12, 1)) == date(2027, 1, 7)
    assert dates_in_force.salary_tds_deposit(2026, 11, None) == dates_in_force.tds_deposit(2026, 11, "TDS_SALARY_DEPOSIT")


# ── the calendar ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _due(specs, otype, start):
    return next(s["due_date"] for s in specs if s["obligation_type"] == otype and s["period_start"] == start)


def test_the_calendar_is_generated_from_the_payment_where_one_is_recorded():
    specs = cos._payroll_obligations(FY, {"2026-11": date(2026, 12, 1)})
    assert _due(specs, "TDS_SALARY_DEPOSIT", "2026-11-01") == "2027-01-07"
    assert _due(specs, "TDS_SALARY_DEPOSIT", "2026-10-01") == "2026-11-07"     # no payment recorded for October
    # EPF and ESI are contributions for the wages of a month and keep their own dates
    assert _due(specs, "EPF_DEPOSIT", "2026-11-01") == _due(cos._payroll_obligations(FY), "EPF_DEPOSIT", "2026-11-01")
    assert _due(specs, "ESI_DEPOSIT", "2026-11-01") == _due(cos._payroll_obligations(FY), "ESI_DEPOSIT", "2026-11-01")
    assert cos._payroll_obligations(FY) == cos._payroll_obligations(FY, {})


def test_an_engagement_reads_the_payment_days_only_for_payroll():
    assert cos._salary_paid_on_for("GST Compliance", "C1", "F1", FY) == {}


@pytest.fixture
def calendar():
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    yield
    stores.COMPLIANCE_RECORDS_ROWS.clear()


def _record(start="2026-11-01", due="2026-12-07", status="Not Started", **extra):
    return compliance_records_repo.create({
        "firm_id": "F1", "client_id": "C1", "compliance_type": "Payroll", "obligation_type": "TDS_SALARY_DEPOSIT",
        "period_label": f"TDS on salary {start}", "period_start": start, "period_end": start[:8] + "30", "due_date": due,
        "status": status, **extra})


def test_recording_the_payment_moves_the_open_obligation_and_taking_it_back_moves_it_back(calendar):
    rec = _record()
    moved = cos.redate_salary_deposit_obligation("F1", "C1", "2026-11", date(2026, 12, 1))
    assert moved == {"id": rec["id"], "obligation_type": "TDS_SALARY_DEPOSIT", "due_date": "2027-01-07"}
    assert compliance_records_repo.find_by_id(rec["id"])["due_date"] == "2027-01-07"
    cos.redate_salary_deposit_obligation("F1", "C1", "2026-11", None)
    assert compliance_records_repo.find_by_id(rec["id"])["due_date"] == "2026-12-07"
    # a payment within the month moves nothing
    assert cos.redate_salary_deposit_obligation("F1", "C1", "2026-11", date(2026, 11, 30)) is None


def test_a_filed_obligation_keeps_the_date_it_was_filed_against(calendar):
    rec = _record(status="Filed")
    assert cos.redate_salary_deposit_obligation("F1", "C1", "2026-11", date(2026, 12, 1)) is None
    assert compliance_records_repo.find_by_id(rec["id"])["due_date"] == "2026-12-07"


def test_an_extended_obligation_has_its_rule_date_moved_and_the_extensions_applied_again(calendar):
    rec = _record(due="2026-12-20", statutory_due_date="2026-12-07", due_date_extension_id="EXT1")
    cos.redate_salary_deposit_obligation("F1", "C1", "2026-11", date(2026, 12, 1))
    row = compliance_records_repo.find_by_id(rec["id"])
    # The extension reached the old date and not the new one, so it is dropped (838) and the rule's date is the one owed.
    assert row["due_date"] == "2027-01-07" and row["statutory_due_date"] is None


def test_another_clients_obligation_is_not_moved(calendar):
    rec = _record()
    assert cos.redate_salary_deposit_obligation("F1", "C2", "2026-11", date(2026, 12, 1)) is None
    assert compliance_records_repo.find_by_id(rec["id"])["due_date"] == "2026-12-07"


# ── the closer ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _challan(day, tax=10_000_00, cid="ch1"):
    return {"id": cid, "payment_date": day, "challan_no": "00001", "tds_paise": tax, "surcharge_paise": 0, "minor_head": "200"}


def test_a_challan_paid_by_the_payment_months_date_closes_the_month():
    due = ce.salary_tds_deposit_due_date(2026, 11, date(2026, 12, 1))
    d = closer.decide(today=date(2027, 1, 10), due=due, month_start=date(2026, 11, 1), what="X", deducted_paise=10_000_00,
                      challans=[_challan("2027-01-05")])
    assert d.filed_on == date(2027, 1, 5)
    # the wage month's date, which the closer used, counted the same challan late and closed nothing
    old = closer.decide(today=date(2027, 1, 10), due=date(2026, 12, 7), month_start=date(2026, 11, 1), what="X",
                        deducted_paise=10_000_00, challans=[_challan("2027-01-05")])
    assert old.filed_on is None


def test_march_salary_paid_in_april_names_both_readings_and_closes_on_neither_alone():
    paid_on = date(2027, 4, 2)
    d = closer.decide(today=date(2027, 5, 10), due=ce.salary_tds_deposit_due_date(2027, 3, paid_on), month_start=date(2027, 3, 1),
                      what="TDS deposit (salary) March 2027 obligation", deducted_paise=10_000_00,
                      challans=[_challan("2027-05-05")], open_due=ce.salary_tds_deposit_open_reading(2027, 3, paid_on))
    assert d.filed_on is None
    assert "30 Apr 2027" in d.sentence and "07 May 2027" in d.sentence
    assert "rule 218(2)(a)" in d.sentence and "under (b)" in d.sentence and "the CA's to say" in d.sentence
    # a challan by 30 April is on time on either reading and closes the month
    ok = closer.decide(today=date(2027, 5, 10), due=date(2027, 4, 30), month_start=date(2027, 3, 1), what="X",
                       deducted_paise=10_000_00, challans=[_challan("2027-04-28")], open_due=date(2027, 5, 7))
    assert ok.filed_on == date(2027, 4, 28)


def test_a_challan_after_both_dates_does_not_mention_the_open_reading():
    d = closer.decide(today=date(2027, 6, 10), due=date(2027, 4, 30), month_start=date(2027, 3, 1), what="X",
                      deducted_paise=10_000_00, challans=[_challan("2027-06-01")], open_due=date(2027, 5, 7))
    assert d.filed_on is None and "open on this month" not in d.sentence


# ── the payroll calendars that know no payment say so ───────────────────────────────────────────────────────────────────────

def test_both_payroll_calendars_say_their_salary_date_assumes_payment_within_the_month():
    import routers.compliance as rc
    assert rc.SALARY_PAID_LATER.startswith("The TDS on salary date is for salary paid within the month it is for.")
    src = open(rc.__file__, encoding="utf-8").read()
    assert src.count("SALARY_PAID_LATER,") == 2


def test_the_payment_and_the_reversal_both_redate_the_deposit():
    import inspect

    from services.payroll import run_release
    assert "_redate_the_salary_deposit(run, payment_date)" in inspect.getsource(run_release.disburse_run)
    assert "_redate_the_salary_deposit(run, None)" in inspect.getsource(run_release._reverse_a_claimed_run)
