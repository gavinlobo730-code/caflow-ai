"""POST-A-763: the waivers, caps and lower rates CBIC notified for GST returns filed late for July 2017 to May 2021.

Every figure below is worked by hand from the notification named beside it (stored under docs/compliance/sources/gst-notifications/),
never from the module. Fees are the combined central and State figure, twice the notification's own.
"""
from __future__ import annotations

from datetime import date

import pytest

from domain.compliance import dates_in_force
from domain.gst import late_relief
from domain.gst.late_filing import interest_on_late_return, late_fee

CRORE = 1_00_00_000_00
SMALL, LARGE = 4 * CRORE, 6 * CRORE
LAKH = 1_00_000_00


def _fee(kind, period, filed, *, due=None, nil=False, turnover=SMALL, state="27", quarterly=False):
    due = due or date(period.year + (period.month == 12), period.month % 12 + 1, 11 if kind == "gstr1" else 20)
    fy = period.year if period.month >= 4 else period.year - 1
    return late_fee(return_type=kind, financial_year=f"{fy}-{str(fy + 1)[2:]}", due_date=due, filed_on=filed, is_nil_return=nil,
                    tax_period_start=period, quarterly=quarterly, aggregate_turnover_paise=turnover, state_code=state)


@pytest.mark.parametrize("period,filed,waived", [
    # 75/2018: July 2017 to September 2018, filed 22-12-2018 to 31-03-2019.
    (date(2018, 4, 1), date(2018, 12, 21), False), (date(2018, 4, 1), date(2018, 12, 22), True),
    (date(2018, 4, 1), date(2019, 3, 31), True), (date(2018, 4, 1), date(2019, 4, 1), False),
    (date(2018, 10, 1), date(2019, 1, 5), False),
    # 74/2019 with 04/2020: July 2017 to November 2019, filed 19-12-2019 to 17-01-2020.
    (date(2019, 11, 1), date(2020, 1, 17), True), (date(2019, 11, 1), date(2020, 1, 18), False), (date(2017, 7, 1), date(2019, 12, 19), True),
    # 53/2020's table: March to June 2020 by 10-07, 24-07, 28-07 and 05-08-2020.
    (date(2020, 3, 1), date(2020, 7, 10), True), (date(2020, 3, 1), date(2020, 7, 11), False),
    (date(2020, 4, 1), date(2020, 7, 24), True), (date(2020, 5, 1), date(2020, 7, 28), True), (date(2020, 6, 1), date(2020, 8, 5), True),
    (date(2020, 6, 1), date(2020, 8, 6), False),
])
def test_the_gstr1_fee_is_waived_on_the_days_the_notifications_name(period, filed, waived):
    fee = _fee("gstr1", period, filed)
    assert (fee.fee_paise == 0) is waived and bool(fee.reliefs) is waived


def test_a_gstr1_quarter_of_2020_has_its_own_date():
    jan_mar = date(2020, 1, 1)
    assert _fee("gstr1", jan_mar, date(2020, 7, 17), due=date(2020, 4, 30), quarterly=True).fee_paise == 0
    assert _fee("gstr1", jan_mar, date(2020, 7, 18), due=date(2020, 4, 30), quarterly=True).fee_paise > 0
    # The January MONTH is in no notification.
    assert _fee("gstr1", jan_mar, date(2020, 7, 1)).fee_paise > 0


def test_the_gstr1_of_april_and_may_2021_was_due_on_the_26th_and_the_quarter_was_not():
    """12/2021 and 17/2021: "the tax period April, 2021 and May, 2021 ... till the twenty-sixth day of the month succeeding"."""
    assert dates_in_force.gstr1(2021, 4) == date(2021, 5, 26) == dates_in_force.gstr1(2021, 4, clock="late_fee")
    assert dates_in_force.gstr1(2021, 5) == date(2021, 6, 26)
    assert dates_in_force.gstr1(2021, 3) == date(2021, 4, 11) and dates_in_force.gstr1(2021, 6) == date(2021, 7, 11)
    assert dates_in_force.gstr1(2021, 4, "quarterly") == date(2021, 7, 13)


@pytest.mark.parametrize("period,filed,turnover,state,nil,expected", [
    # 76/2018 itself: July 2017 to September 2018 filed by 31-03-2019 from 22-12-2018.
    (date(2018, 9, 1), date(2019, 3, 31), SMALL, "27", False, 0),
    # 52/2020: July 2017 to January 2020 filed 01-07 to 30-09-2020: Rs 250 of central tax, nil where none is payable.
    (date(2019, 4, 1), date(2020, 7, 1), LARGE, "27", False, 500_00), (date(2019, 4, 1), date(2020, 7, 1), LARGE, "27", True, 0),
    # 32/2020: February to April 2020 above Rs 5 crore by 24-06-2020; the day after, 57/2020's Rs 250.
    (date(2020, 3, 1), date(2020, 6, 24), LARGE, "27", False, 0), (date(2020, 3, 1), date(2020, 6, 25), LARGE, "27", False, 500_00),
    # 52/2020 by State: April 2020 by 06-07 (Maharashtra, 27) and 09-07-2020 (Delhi, 07).
    (date(2020, 4, 1), date(2020, 7, 6), SMALL, "27", False, 0), (date(2020, 4, 1), date(2020, 7, 9), SMALL, "07", False, 0),
    (date(2020, 4, 1), date(2020, 9, 30), SMALL, "27", False, 500_00), (date(2020, 4, 1), date(2020, 9, 30), SMALL, "27", True, 0),
    # 09/2021 with 19/2021: 15 days above Rs 5 crore; 60, 45 and 30 at or below. March 2021 is due 20-04-2021.
    (date(2021, 3, 1), date(2021, 5, 5), LARGE, "27", False, 0), (date(2021, 3, 1), date(2021, 5, 10), LARGE, "27", False, 5 * 50_00),
    (date(2021, 3, 1), date(2021, 5, 31), SMALL, "27", False, 0), (date(2021, 5, 1), date(2021, 7, 25), SMALL, "27", False, 5 * 50_00),
    # 19/2021 and 33/2021: July 2017 to April 2021 filed 01-06 to 30-11-2021: Rs 500 of central tax, Rs 250 where none is payable.
    (date(2020, 12, 1), date(2021, 6, 1), SMALL, "27", False, 1_000_00), (date(2020, 12, 1), date(2021, 11, 30), SMALL, "27", True, 500_00),
])
def test_the_gstr3b_fee_follows_the_notifications(period, filed, turnover, state, nil, expected):
    fee = _fee("gstr3b", period, filed, turnover=turnover, state=state, nil=nil)
    assert fee.fee_paise == expected and fee.reliefs


def test_a_period_no_notification_names_keeps_the_ordinary_fee():
    fee = _fee("gstr3b", date(2023, 6, 1), date(2023, 8, 1))
    assert fee.fee_paise == 12 * 50_00 and fee.reliefs == ()


def test_an_unrecorded_turnover_gives_no_fee_and_names_what_is_missing():
    """March 2021 filed on 31-05-2021, 41 days late: nothing up to Rs 5 crore, 26 days' fee above it. The larger was shown until POST-A-998."""
    fee = _fee("gstr3b", date(2021, 3, 1), date(2021, 5, 31), turnover=None)
    assert fee["refused"] is True and "fee_paise" not in fee and fee["days"] == 41
    assert "between ₹0 and ₹1,300" in fee["reason"] and "turnover of the year before, which is not recorded" in fee["reason"]
    assert "State" not in fee["reason"], "the State is recorded, so it is not asked for"


def test_no_tax_period_supplied_is_asked_for_and_never_guessed():
    fee = late_fee(return_type="gstr3b", financial_year="2020-21", due_date=date(2020, 5, 20), filed_on=date(2020, 6, 24))
    assert fee["refused"] is True and "Give the tax period" in fee["reason"]
    on_time = late_fee(return_type="gstr3b", financial_year="2020-21", due_date=date(2020, 5, 20), filed_on=date(2020, 5, 20))
    assert on_time.fee_paise == 0, "a return filed in time owes nothing whichever month it is for"


def test_the_interest_of_a_2020_month_waits_for_the_state_and_the_turnover_only_where_it_turns_on_them():
    """April 2020, due 20-05-2020 and filed on 08-07-2020. Up to Rs 5 crore it is nil to 06-07-2020 in Maharashtra and to 09-07-2020 in Delhi."""
    def charge(turnover, state):
        return interest_on_late_return(due_date=date(2020, 5, 20), filed_on=date(2020, 7, 8), cash_payable_paise=1_00_000_00, period_start=date(2020, 4, 1),
                                       preceding_turnover_paise=turnover, state_code=state)
    assert charge(SMALL, "07").interest_paise == 0 and charge(SMALL, "27").interest_paise > 0
    no_state = charge(SMALL, None)
    assert no_state.interest_paise is None and "the registration's State" in no_state.gap and "turnover" not in no_state.gap
    no_size = charge(None, "27")
    assert no_size.interest_paise is None and "turnover of the year before" in no_size.gap and "State" not in no_size.gap
    assert charge(LARGE, None).interest_paise == charge(LARGE, "27").interest_paise, "above Rs 5 crore the State changes nothing"


@pytest.mark.parametrize("period,due,filed,turnover,state,quarterly,expected", [
    # 31/2020 and 51/2020, up to Rs 5 crore in Maharashtra, March 2020: nil to 03-07-2020 and 9% to 30-09-2020 (89 days), then 18%.
    (date(2020, 3, 1), date(2020, 4, 20), date(2020, 7, 3), SMALL, "27", False, [(74, 0)]),
    (date(2020, 3, 1), date(2020, 4, 20), date(2020, 10, 20), SMALL, "27", False, [(74, 0), (89, 900), (20, 1800)]),
    # In Delhi the same month is nil to 05-07-2020.
    (date(2020, 3, 1), date(2020, 4, 20), date(2020, 7, 6), SMALL, "07", False, [(76, 0), (1, 900)]),
    # Above Rs 5 crore: nil for 15 days, 9% to 24-06-2020.
    (date(2020, 3, 1), date(2020, 4, 20), date(2020, 7, 4), LARGE, "27", False, [(15, 0), (50, 900), (10, 1800)]),
    # 08/2021 and 18/2021, March 2021: 9% for 15 days above; nil for 15 then 9% for 45 at or below.
    (date(2021, 3, 1), date(2021, 4, 20), date(2021, 5, 10), LARGE, "27", False, [(15, 900), (5, 1800)]),
    (date(2021, 3, 1), date(2021, 4, 20), date(2021, 6, 29), SMALL, "27", False, [(15, 0), (45, 900), (10, 1800)]),
    (date(2021, 5, 1), date(2021, 6, 20), date(2021, 7, 25), SMALL, "27", False, [(15, 0), (15, 900), (5, 1800)]),
    # The January to March 2021 quarter, due 22-04-2021 in Maharashtra: as March, whatever turnover is recorded.
    (date(2021, 1, 1), date(2021, 4, 22), date(2021, 5, 12), None, "27", True, [(15, 0), (5, 900)]),
])
def test_the_interest_runs_at_the_rate_of_each_day(period, due, filed, turnover, state, quarterly, expected):
    c = interest_on_late_return(due_date=due, filed_on=filed, cash_payable_paise=LAKH, period_start=period, quarterly=quarterly,
                                preceding_turnover_paise=turnover, state_code=state)
    assert [(s["days"], s["rate_bps"]) for s in c.steps] == expected
    owed = sum(LAKH * days * bps for days, bps in expected)
    assert c.interest_paise == -(-owed // (10_000 * 365))          # paise, rounded up once and not once a step
    assert sum(s["days"] for s in c.steps) == c.days


@pytest.mark.parametrize("period,due", [(date(2020, 5, 1), date(2020, 6, 20)), (date(2020, 8, 1), date(2020, 9, 20)),
                                        (date(2021, 6, 1), date(2021, 7, 20)), (date(2020, 1, 1), date(2020, 2, 20))])
def test_a_month_or_a_class_outside_the_tables_bears_18_percent_throughout(period, due):
    """31/2020 names February to April 2020 above Rs 5 crore, and no table names January or August 2020 or June 2021."""
    c = interest_on_late_return(due_date=due, filed_on=date(due.year, due.month, 28), cash_payable_paise=LAKH, period_start=period,
                                preceding_turnover_paise=LARGE, state_code="27")
    assert c.steps == () and c.interest_paise == -(-LAKH * 1800 * 8 // (10_000 * 365)) and c.caveats == []


def test_every_class_the_client_can_be_in_is_asked():
    assert len(late_relief.possible_classes(None, None)) == 4
    assert late_relief.possible_classes(5 * CRORE, "27") == [late_relief.PayerClass(True, "X")]          # "up to rupees 5 crores"
    assert late_relief.possible_classes(5 * CRORE + 1, "07") == [late_relief.PayerClass(False, "Y")]


# ── The return itself ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _result(**k):
    """A built return with the set-off already run: the tax payable, the credit against it and what is left to pay in cash."""
    from domain.gst.gstr3b_computer import GSTR3BResult, _set_off
    from tests._an_empty_credit_ledger import EMPTY
    r = GSTR3BResult(**k)
    _set_off(r, EMPTY)
    return r


def test_the_return_file_declares_the_interest_the_screen_shows():
    """A quarterly filer's April to June 2025 return, due 22-07-2025 in Maharashtra and filed on 30-07-2025: eight days. The file once worked
    its own from the MONTHLY 20 May and declared 71 days of it; it takes the screen's figure and has none of its own (POST-A-998)."""
    from domain.gst.gstr3b_computer import _interest_5_1
    from services.gst_return_service import late_filing_block
    r, filed = _result(outward_taxable_igst=LAKH), date(2025, 7, 30)
    block = late_filing_block(r, "042025", filed, frequency="quarterly", state_code="27", aggregate_turnover_paise=SMALL)
    assert block["days_late"] == 8 and block["interest_total_paise"] == -(-LAKH * 1800 * 8 // (10_000 * 365))
    by_head = {c["head"]: c["interest_paise"] for c in block["interest_by_head"]}
    assert _interest_5_1(by_head) == {"iamt": 395, "camt": 0, "samt": 0, "csamt": 0}      # 394.52
    assert set(_interest_5_1(None).values()) == {0}


def test_the_build_hands_the_file_the_screens_own_interest():
    """The one place the file is made with a filing date passes the block's figures. Read off the source because the two agree by accident
    for a monthly filer of an ordinary month, which is what a fixture would be."""
    import ast
    import inspect
    from services import gst_return_service as S
    calls = [n for n in ast.walk(ast.parse(inspect.getsource(S))) if isinstance(n, ast.Call)
             and getattr(n.func, "attr", "") == "as_gstn_payload"]
    assert calls and all(any(k.arg == "interest_by_head" for k in c.keywords) for c in calls)


@pytest.mark.parametrize("result,nil", [
    ({"outward_taxable_igst": LAKH}, True),                                  # an inter-State supplier: no CENTRAL tax is payable
    ({"outward_taxable_cgst": LAKH, "outward_taxable_sgst": LAKH, "itc_cgst": LAKH, "itc_sgst": LAKH}, False),
    ({"rcm_cgst": LAKH, "rcm_sgst": LAKH}, False),
    ({}, True),
])
def test_a_return_is_nil_when_no_central_tax_is_payable_before_credit(result, nil):
    """19/2021 and 76/2018: "where the total amount of central tax payable in the said return is nil". Rs 20 a day against Rs 50."""
    from services.gst_return_service import late_filing_block
    block = late_filing_block(_result(**result), "062025", date(2025, 7, 25), frequency="monthly", state_code="27",
                               aggregate_turnover_paise=SMALL)
    assert block["late_fee"]["is_nil_return"] is nil and block["late_fee"]["fee_paise"] == 5 * (20_00 if nil else 50_00)


# ── The browser drive speaks the server's answer, word for word ───────────────

@pytest.mark.parametrize("name,period,filed_on,cash", [
    ("APRIL_2021", "042021", date(2021, 7, 20), None),
    ("JUNE_2025", "062025", date(2025, 7, 30), None),
    ("JUNE_2025_WITH_CASH", "062025", date(2025, 7, 30), {"igst": 0, "cgst": 40_000_00, "sgst": 0, "cess": 0}),
])
def test_the_drives_answers_are_the_servers(name, period, filed_on, cash):
    import json
    import re
    from pathlib import Path

    from domain.gst.gstr3b_computer import GSTR3BResult, _set_off
    from domain.money_text import rupees_paise
    from services.gst_return_service import late_filing_block
    from tests._an_empty_credit_ledger import EMPTY

    drive = Path(__file__).resolve().parents[3] / "apps" / "web" / "scripts" / "drive" / "scenarios" / "lateGstr3b.mjs"
    held = re.search(rf"^const {name} = (\{{.*\}});$", drive.read_text(encoding="utf-8"), re.M)
    assert held, f"{name} is no longer a one-line constant in {drive.name}"
    r = GSTR3BResult(outward_taxable_cgst=1_00_000_00, outward_taxable_sgst=1_00_000_00)
    _set_off(r, EMPTY)
    block = late_filing_block(r, period, filed_on, frequency="monthly", state_code="27", aggregate_turnover_paise=3_00_00_000_00, cash_in_ledger=cash)
    assert json.loads(held.group(1)) == json.loads(json.dumps(block))
    shown = json.loads(re.search(r"^const TOTAL_SHOWN = (\{.*\});$", drive.read_text(encoding="utf-8"), re.M).group(1))
    assert shown[name] == "₹" + rupees_paise(block["interest_total_paise"])
