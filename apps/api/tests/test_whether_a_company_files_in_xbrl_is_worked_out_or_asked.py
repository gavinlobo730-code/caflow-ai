"""Whether a company files Form AOC-4 XBRL (POST-B-256): rule 3 of the XBRL Rules 2015 as substituted by G.S.R. 1372(E) of 6-11-2017.

THE RULE UNDER TEST
    * any ONE of the four classes puts a company in: listed or an Indian subsidiary of a listed company; paid-up capital of five crore rupees or above; turnover of one
      hundred crore rupees or above; required to follow Ind AS. "Or above" takes the limit itself in;
    * a non-banking financial company, a housing finance company and a company in banking or insurance is exempt whatever else it is; a power company is not, since 2017;
    * what is not known is asked for and never read as no, and what is known to put it in is not hidden by what is not known;
    * the taxonomy is Annexure II for the Accounting Standards and II-A for Ind AS.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.xbrl_engine as X
from domain.mca import xbrl_class as R
from services import xbrl_class_service as S
from tests.e2e_harness import FakeDB, wire_e2e

FY = "2025-26"
SMALL = dict(listed_or_subsidiary=False, business="none", paid_up_capital_paise=1_00_00_000_00, turnover_paise=20_00_00_000_00, follows_ind_as=False)


def _decide(fy: str = FY, **over) -> dict:
    return R.decide(R.Facts(**{**SMALL, **over}), fy)


def test_a_small_unlisted_company_on_the_accounting_standards_files_the_ordinary_form():
    got = _decide()
    assert got["must_file"] is False and got["taxonomy"] is None and got["needed"] == []
    assert "none of the four classes" in got["words"]


@pytest.mark.parametrize("over, limb", [
    ({"listed_or_subsidiary": True}, "(i)"), ({"paid_up_capital_paise": R.CAPITAL_PAISE}, "(ii)"), ({"turnover_paise": R.TURNOVER_PAISE}, "(iii)"),
    ({"follows_ind_as": True, "ind_as_by_choice": False}, "(iv)")])
def test_any_one_class_is_enough_and_the_limit_itself_is_in(over, limb):
    got = _decide(**over)
    assert got["must_file"] is True and f"by limb {limb} of the rule" in got["words"]


@pytest.mark.parametrize("over", [{"paid_up_capital_paise": R.CAPITAL_PAISE - 1}, {"turnover_paise": R.TURNOVER_PAISE - 1}])
def test_a_paisa_under_the_limit_is_out(over):
    assert _decide(**over)["must_file"] is False


def test_the_limits_are_the_rules_own():
    assert (R.CAPITAL_PAISE, R.TURNOVER_PAISE) == (5 * 10**7 * 100, 100 * 10**7 * 100)


@pytest.mark.parametrize("business", ["nbfc", "housing_finance", "banking", "insurance"])
def test_an_exempt_business_is_out_whatever_else_it_is(business):
    got = _decide(business=business, listed_or_subsidiary=True, paid_up_capital_paise=R.CAPITAL_PAISE * 10)
    assert got["must_file"] is False and "which the rule exempts" in got["words"]


def test_the_power_sector_is_not_among_the_exempt_since_2017():
    assert set(R.EXEMPT_BUSINESSES) == {"nbfc", "housing_finance", "banking", "insurance"}


def test_a_class_that_is_met_is_said_even_while_the_business_is_not_known():
    got = _decide(paid_up_capital_paise=R.CAPITAL_PAISE, business=None)
    assert got["must_file"] is None and "by limb (ii)" in got["words"] and got["needed"] == [R.ASKED["business"]]


def test_a_class_that_is_met_does_not_wait_for_the_others():
    assert _decide(paid_up_capital_paise=R.CAPITAL_PAISE, turnover_paise=None, listed_or_subsidiary=None, follows_ind_as=None)["must_file"] is True


@pytest.mark.parametrize("over, asks", [
    ({"listed_or_subsidiary": None}, "listed"), ({"paid_up_capital_paise": None}, "capital"), ({"turnover_paise": None}, "turnover"), ({"follows_ind_as": None}, "ind_as"),
    ({"follows_ind_as": True}, "ind_as_choice")])
def test_what_is_not_known_is_asked_for_and_is_not_a_no(over, asks):
    got = _decide(**over)
    assert got["must_file"] is None and got["needed"] == [R.ASKED[asks]]


def test_a_company_on_ind_as_by_choice_is_not_in_by_that_limb_and_still_uses_the_ind_as_taxonomy_if_another_puts_it_in():
    assert _decide(follows_ind_as=True, ind_as_by_choice=True)["must_file"] is False
    got = _decide(follows_ind_as=True, ind_as_by_choice=True, turnover_paise=R.TURNOVER_PAISE)
    assert got["taxonomy"]["annexure"] == "Annexure II-A" and got["taxonomy"]["made_here"] is False


def test_a_company_on_the_accounting_standards_uses_the_taxonomy_a_file_here_is_made_in():
    got = _decide(turnover_paise=R.TURNOVER_PAISE)
    assert got["taxonomy"]["annexure"] == "Annexure II" and got["taxonomy"]["made_here"] is True


def test_a_year_before_the_rule_as_it_stands_is_not_worked_out():
    got = _decide("2016-17", turnover_paise=R.TURNOVER_PAISE)
    assert got["must_file"] is None and got["limbs"] == [] and "since 7 November 2017" in got["words"]
    assert _decide("2017-18", turnover_paise=R.TURNOVER_PAISE)["must_file"] is True


# ── the facts and the route ──────────────────────────────────────────────────────────

FIRM, CLIENT = "00000000-0000-4000-8000-0000000000f1", "00000000-0000-4000-8000-0000000000c1"
PARTNER = {"id": "u-1", "auth_user_id": "a-1", "firm_id": FIRM, "role": "Partner", "email": "p@example.test"}


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()
    wire_e2e(monkeypatch, fake, [X])
    fake.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Sharma Foods", "entity_type": "Private Limited", "accounting_framework": "as", "ind_as_from_fy": None})
    books = {"share": 6_00_00_000_00, "revenue": 30_00_00_000_00}
    monkeypatch.setattr(S, "generate_financial_statements", lambda *_a: {
        "balance_sheet": {"equity_and_liabilities": {"share_capital": books["share"]}, "assets": {}},
        "profit_loss": {"income": {"revenue_from_operations": books["revenue"]}, "expenses": {"purchases": books["revenue"]}}})
    fake.books = books
    return fake


def _get(fy: str = FY) -> dict:
    return X.read_filing_class(client_id=CLIENT, financial_year=fy, current_user=PARTNER)["data"]


def _put(fy: str = FY, **over) -> dict:
    return X.record_filing_class(X.FilingClassIn(client_id=CLIENT, financial_year=fy, **over), current_user=PARTNER)["data"]


def test_the_capital_and_the_turnover_come_from_the_years_statements_and_the_rest_is_asked(db):
    got = _get()
    assert [x["holds"] for x in got["limbs"]] == [None, True, False, False] and got["must_file"] is None
    assert got["capital_from"] == "books" and got["answered_for"] is None
    assert _put(business="none")["must_file"] is True


def test_an_answer_is_used_for_later_years_until_another_is_given_and_never_for_an_earlier_one(db):
    _put("2024-25", listed_or_subsidiary=False, business="nbfc")
    assert _get("2025-26")["must_file"] is False and _get("2025-26")["answered_for"] == "2024-25"
    assert _get("2023-24")["answered_for"] is None
    _put("2025-26", listed_or_subsidiary=False, business="none")
    assert _get("2025-26")["must_file"] is True and _get("2024-25")["must_file"] is False
    _put("2025-26", business="banking")
    assert len(db.rows("xbrl_filing_classes")) == 2, "a second answer for the year is the same row"
    assert [r["entity_type"] for r in db.rows("audit_log")] == ["xbrl_filing_class"] * 3


def test_a_year_with_nothing_in_the_books_is_not_known_and_the_companys_record_gives_its_capital(db):
    db.books.update(share=0, revenue=0)
    assert [x["holds"] for x in _get()["limbs"]][1:3] == [None, None]
    db.seed("mca_companies", {"id": "m1", "firm_id": FIRM, "client_id": CLIENT, "is_active": True, "paid_up_capital_paise": 7_00_00_000_00})
    got = _get()
    assert got["limbs"][1]["holds"] is True and got["capital_from"] == "record"


def test_a_record_and_a_balance_sheet_on_different_sides_of_the_limit_are_said(db):
    db.seed("mca_companies", {"id": "m1", "firm_id": FIRM, "client_id": CLIENT, "is_active": True, "paid_up_capital_paise": 1_00_00_000_00})
    assert "₹1,00,00,000" in _get()["capital_differs"] and "₹6,00,00,000" in _get()["capital_differs"]
    db.books["share"] = 2_00_00_000_00
    assert _get()["capital_differs"] is None


def test_the_standards_are_the_clients_own_record_for_that_year(db):
    db.rows("clients")[0].update(accounting_framework="ind_as", ind_as_from_fy="2025-26")
    db.books["share"] = 1_00_00_000_00
    _put("2024-25", listed_or_subsidiary=False, business="none", ind_as_by_choice=False)
    assert _get("2025-26")["must_file"] is True and _get("2024-25")["must_file"] is False


def test_a_client_that_is_no_company_is_refused_and_nothing_is_kept(db):
    db.rows("clients")[0]["entity_type"] = "LLP"
    with pytest.raises(HTTPException) as e:
        _put(business="none")
    assert e.value.status_code == 422 and db.rows("xbrl_filing_classes") == []
