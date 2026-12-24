"""A fixed deposit's maturity amount is the receipt's, or what the deposit's own terms give, or not known (POST-A-266, part 1).

WHAT WAS WRONG
    The Loans and Fixed Deposits screen filled a blank maturity amount by raising the whole term to a power of a year in the browser. That is
    annual compounding with a fractional last period, which is no bank's rule: Rs 1,00,000 at 7% for a year is Rs 1,07,000 that way and
    Rs 1,07,185.90 compounded quarterly, and a deposit that pays its interest out returns Rs 1,00,000. Nothing asked which it was.

WHAT IS HELD
    * the arithmetic is exact decimal, rounded half up to the paisa once, against figures worked by hand here;
    * a term the answer turns on and nobody stated is refused in words that name it, never defaulted;
    * the record keeps the terms, takes the receipt's amount as typed over them, and holds no amount where neither was given;
    * an amount a page opened before the change worked out for itself is not kept.
"""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest
from fastapi.testclient import TestClient

from domain.loans.deposit_maturity import TermNeeded, work_out
from services import loans_and_deposits_service as LD

pytestmark = pytest.mark.usefixtures("dev_header_auth")

LAKH = 1_00_000_00
SEVEN = Decimal("7.00")
APR_26, APR_27 = date(2026, 4, 1), date(2027, 4, 1)


def _whole(x: Decimal) -> int:
    return int(x.quantize(Decimal(1), rounding=ROUND_HALF_UP))


@pytest.mark.parametrize("months,expected", [
    # 1,00,000 x 1.07
    (12, 1_07_000_00),
    # 1,00,000 x 1.035^2 = 1,07,122.50
    (6, 1_07_122_50),
    # 1,00,000 x 1.0175^4 = 1,07,185.9031...
    (3, 1_07_185_90),
    # 1,00,000 x (1 + 0.07/12)^12 = 1,07,229.0080...
    (1, 1_07_229_01),
])
def test_a_year_compounded_at_each_rest(months, expected):
    out = work_out(LAKH, SEVEN, APR_26, APR_27, interest_terms="compounded", compounding_months=months)
    assert (out.amount_paise, out.whole_periods, out.days_left) == (expected, 12 // months, 0)


def test_interest_paid_out_returns_the_principal_and_nothing_more():
    out = work_out(LAKH, SEVEN, APR_26, APR_27, interest_terms="paid_out")
    assert out.amount_paise == LAKH and "principal comes back" in out.worked


def test_simple_interest_on_each_day_count():
    """2028 is a leap year: 1 January 2028 to 1 January 2029 is 366 days."""
    start, end = date(2028, 1, 1), date(2029, 1, 1)
    on_365 = work_out(LAKH, SEVEN, start, end, interest_terms="at_maturity", days_left="simple_365")
    actual = work_out(LAKH, SEVEN, start, end, interest_terms="at_maturity", days_left="simple_actual")
    assert on_365.amount_paise == LAKH + _whole(Decimal(7_000_00) * 366 / 365) == 1_07_019_18
    assert actual.amount_paise == 1_07_000_00
    # Across the year end each part is on its own year's days: 184 of 2027's 365 and 91 of 2028's 366 (1 July 2027 to 1 April 2028).
    split = work_out(LAKH, SEVEN, date(2027, 7, 1), date(2028, 4, 1), interest_terms="at_maturity", days_left="simple_actual")
    assert split.amount_paise == LAKH + _whole(Decimal(7_000_00) * (Decimal(184) / 365 + Decimal(91) / 366))


def test_the_days_after_the_last_whole_quarter_are_paid_as_stated():
    """1 April 2026 to 15 May 2027 is four quarters (to 1 April 2027) and 44 days."""
    end = date(2027, 5, 15)
    after_a_year = Decimal(LAKH) * Decimal("1.0175") ** 4
    said = {d: work_out(LAKH, SEVEN, APR_26, end, interest_terms="compounded", compounding_months=3, days_left=d)
            for d in ("simple_365", "simple_actual", "none")}
    assert {(o.whole_periods, o.days_left) for o in said.values()} == {(4, 44)}
    assert said["none"].amount_paise == _whole(after_a_year)
    assert said["simple_365"].amount_paise == _whole(after_a_year * (1 + Decimal("0.07") * 44 / 365)) == said["simple_actual"].amount_paise
    assert said["simple_365"].worked == "Compounded for 4 whole quarters, then simple interest on a 365-day year for 44 days."


def test_a_deposit_shorter_than_one_period_has_no_whole_one():
    out = work_out(LAKH, SEVEN, date(2026, 4, 1), date(2026, 5, 16), interest_terms="compounded", compounding_months=3, days_left="simple_365")
    assert (out.whole_periods, out.days_left, out.amount_paise) == (0, 45, LAKH + _whole(Decimal(7_000_00) * 45 / 365))


def test_a_deposit_made_on_a_months_last_day_keeps_its_day():
    """31 January to 31 July 2026 is two whole quarters: 30 April is the first rest and 31 July the second, not 30 July and a day."""
    out = work_out(LAKH, SEVEN, date(2026, 1, 31), date(2026, 7, 31), interest_terms="compounded", compounding_months=3)
    assert (out.whole_periods, out.days_left) == (2, 0)


@pytest.mark.parametrize("over,words", [
    ({"interest_terms": "compounded"}, "how often the interest is added"),
    ({"interest_terms": "paid_out", "compounding_months": 3}, "Only interest that is added"),
    ({"interest_terms": "at_maturity"}, "what year the days are counted on"),
    ({"interest_terms": "at_maturity", "days_left": "none"}, "what year the days are counted on"),
    ({"interest_terms": "compounded", "compounding_months": 3, "maturity": date(2027, 4, 2)}, "runs 1 day past its last whole quarter"),
    ({"interest_terms": "compounded", "compounding_months": 2}, "every month, quarter, half-year or year"),
    ({"interest_terms": "cumulative"}, "how the interest is paid"),
    ({"interest_terms": "paid_out", "maturity": APR_26}, "after start date"),
])
def test_a_term_the_answer_turns_on_is_asked_for_and_never_defaulted(over, words):
    args = {"maturity": APR_27, "interest_terms": "compounded", **over}
    maturity = args.pop("maturity")
    with pytest.raises(TermNeeded) as e:
        work_out(LAKH, SEVEN, APR_26, maturity, **args)
    assert words in str(e.value)


# ═══ What is recorded ══════════════════════════════════════════════════════════

FIRM, CLIENT = "firm-1", "client-1"


def _record(**over) -> dict:
    from tests._schema_checked_db import SchemaCheckedDB
    db = SchemaCheckedDB({"clients": [{"id": CLIENT, "firm_id": FIRM, "client_name": "Alpha Pvt Ltd"}], "fixed_deposits": []})
    fields = {"client_id": CLIENT, "bank_name": "State Bank of India", "principal_paise": LAKH, "interest_rate_percent": SEVEN,
              "start_date": APR_26, "maturity_date": APR_27, "tds_applicable": True, **over}
    LD.record_deposit(db, db, FIRM, fields)
    [row] = db.rows["fixed_deposits"]
    return row


def test_the_amount_is_worked_out_from_the_terms_and_the_terms_are_kept():
    row = _record(interest_terms="compounded", compounding_months=3)
    assert (row["maturity_amount_paise"], row["maturity_amount_is_estimate"]) == (1_07_185_90, True)
    assert (row["interest_terms"], row["compounding_months"], row["days_left_terms"]) == ("compounded", 3, None)


def test_the_receipts_amount_is_kept_as_typed_whatever_the_terms_give():
    row = _record(interest_terms="compounded", compounding_months=3, maturity_amount_paise=1_07_186_00)
    assert (row["maturity_amount_paise"], row["maturity_amount_is_estimate"]) == (1_07_186_00, False)


def test_with_neither_the_amount_is_not_known():
    row = _record()
    assert row["maturity_amount_paise"] is None and row["maturity_amount_is_estimate"] is True and row["interest_terms"] is None


def test_an_amount_an_older_page_worked_out_for_itself_is_not_kept():
    row = _record(maturity_amount_paise=1_07_000_00, maturity_amount_is_estimate=True)
    assert row["maturity_amount_paise"] is None


def test_terms_that_do_not_settle_the_amount_are_refused_and_nothing_is_written():
    with pytest.raises(LD.RecordRefused) as e:
        _record(interest_terms="compounded")
    assert e.value.status_code == 422 and "how often the interest is added" in e.value.sentence


def test_the_route_answers_what_the_record_would_hold_and_refuses_in_words():
    from main import app
    c = TestClient(app)
    h = {"X-User-Email": "exec@test.com", "X-User-Role": "executive", "X-Firm-ID": "firm-1"}
    ask = {"principal_paise": LAKH, "annual_rate_bps": 700, "start_date": "2026-04-01", "maturity_date": "2027-04-01",
           "interest_terms": "compounded", "compounding_months": 3}
    r = c.get("/api/accounting/fixed-deposits/maturity", params=ask, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["maturity_amount_paise"] == _record(interest_terms="compounded", compounding_months=3)["maturity_amount_paise"]
    refused = c.get("/api/accounting/fixed-deposits/maturity", params={**ask, "maturity_date": "2027-05-15"}, headers=h)
    assert refused.status_code == 422 and "44 days past its last whole quarter" in str(refused.json())
