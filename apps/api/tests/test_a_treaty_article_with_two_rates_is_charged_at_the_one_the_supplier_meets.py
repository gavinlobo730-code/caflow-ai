"""A treaty article may give two rates, and a supplier says which it meets (POST-C-119, migration 918).

The table held one rate for a country and a nature of income, so Singapore's 10% and 15% on interest could not both be recorded and nothing
asked which a supplier met. What the two stored treaties say is offered beside the box and never withheld from."""
from __future__ import annotations

import inspect
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.tds import treaty_articles as ta
from domain.tds.section_195 import REFUSED_TREATY_RATE_NOT_CHOSEN, resolve_section_195
from domain.tds.section_195_rates import PAYEE_FOREIGN_COMPANY
from models.parties import VendorIn, VendorUpdateIn
from routers import tds as router
from services import vendor_tds
from services.treaty_rate_service import treaty_position

TREATIES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax" / "treaties"
BANK, OTHER = "A loan from a bank", "Any other interest"
ROW = {"firm_id": "F", "country_code": "SG", "nature": "interest", "rate_bps": 1000, "no_article": False, "article_ref": "Article 11(2)",
       "rate_condition": BANK, "second_rate_bps": 1500, "second_rate_condition": OTHER}
VENDOR = {"country_of_residence": "SG", "tds_applicable": True, "residential_status": "non_resident", "section_195_nature_of_income": "interest",
          "trc_on_file": True, "form_10f_on_file": True, "pan": "AAACS1234K", "non_resident_payee_class": PAYEE_FOREIGN_COMPANY}


class _DB:
    def __init__(self, *rows):
        self._rows, self._f, self.asked = list(rows), {}, None

    def table(self, name):
        assert name == "dtaa_treaty_rates"
        self._f = {}
        return self

    def select(self, columns):
        self.asked = columns
        return self

    def eq(self, column, value):
        self._f[column] = value
        return self

    def limit(self, *_):
        return self

    def execute(self):
        return type("R", (), {"data": [r for r in self._rows if all(r.get(k) == v for k, v in self._f.items())]})()


@pytest.mark.parametrize("met,rate", [(BANK, 1000), (OTHER, 1500), ("  any other   INTEREST ", 1500)])
def test_the_rate_is_the_one_the_supplier_meets(met, rate):
    got = treaty_position(_DB(ROW), "F", {**VENDOR, "treaty_rate_condition": met}, "interest")
    assert (got.rate_bps, got.choice_needed) == (rate, "")


@pytest.mark.parametrize("met", [None, "", "A loan from an insurer"])
def test_a_supplier_that_does_not_say_is_a_question_and_never_a_guess(met):
    got = treaty_position(_DB(ROW), "F", {**VENDOR, "treaty_rate_condition": met}, "interest")
    assert got.found and got.rate_bps is None
    assert "10%" in got.choice_needed and "15%" in got.choice_needed and BANK in got.choice_needed and OTHER in got.choice_needed
    assert ("no longer one of them" in got.choice_needed) is bool(met)


def test_an_article_with_one_rate_asks_nothing():
    row = {**ROW, "rate_condition": None, "second_rate_bps": None, "second_rate_condition": None}
    db = _DB(row)
    got = treaty_position(db, "F", VENDOR, "interest")
    assert (got.rate_bps, got.choice_needed) == (1000, "")
    assert {"rate_condition", "second_rate_bps", "second_rate_condition"} <= {c.strip() for c in db.asked.split(",")}


def test_a_rate_on_the_supplier_still_wins():
    got = treaty_position(_DB(ROW), "F", {**VENDOR, "treaty_rate_bps": 700}, "interest")
    assert (got.rate_bps, got.choice_needed) == (700, "")


def test_the_bill_is_refused_with_the_question_and_charged_once_it_is_answered():
    with pytest.raises(HTTPException) as refusal:
        vendor_tds.resolve_non_resident_tds(dict(VENDOR), 10_00_000_00, "2026-10-10", "F", _DB(ROW))
    assert refusal.value.status_code == 422 and "Choose which one this supplier meets" in refusal.value.detail
    for met, tax in ((BANK, 1_00_000_00), (OTHER, 1_50_000_00)):
        res = vendor_tds.resolve_non_resident_tds({**VENDOR, "treaty_rate_condition": met}, 10_00_000_00, "2026-10-10", "F", _DB(ROW))
        assert (res.basis, res.tds_paise) == ("treaty", tax)


def test_without_a_residency_certificate_no_treaty_question_is_asked():
    res = vendor_tds.resolve_non_resident_tds({**VENDOR, "trc_on_file": False}, 10_00_000_00, "2026-10-10", "F", _DB(ROW))
    assert res.applies and res.basis == "act"


def test_the_engine_names_its_own_refusal():
    res = resolve_section_195(amount_paise=100, nature="interest", payee_class=PAYEE_FOREIGN_COMPANY, trc_on_file=True, treaty_choice_needed="Which?",
                              fy="2026-27")
    assert (res.applies, res.refusal, res.refusal_detail) == (False, REFUSED_TREATY_RATE_NOT_CHOSEN, "Which?")
    assert "treaty_rate_condition" in vendor_tds.VENDOR_FIELDS_THAT_DECIDE_WITHHOLDING


# ── recording it ────────────────────────────────────────────────────────────────────────────────────────────────────────

TWO = dict(rate_bps=1000, no_article=False, rate_condition=BANK, second_rate_bps=1500, second_rate_condition=OTHER)


@pytest.mark.parametrize("over,words", [
    ({"second_rate_condition": " "}, "what each is for"), ({"rate_condition": None}, "what each is for"), ({"second_rate_bps": None}, "needs both"),
    ({"second_rate_bps": 1000}, "are the same"), ({"second_rate_bps": 10001}, "between 0% and 100%"),
    ({"second_rate_condition": BANK.upper()}, "same words"), ({"no_article": True, "rate_bps": None}, "no rates at all"),
    ({"rate_condition": "x" * 301}, "300 characters")])
def test_what_a_second_rate_cannot_say(over, words):
    assert words in ta.two_rates_problem(**{**TWO, **over})
    with pytest.raises(HTTPException) as refusal:
        router.upsert_treaty_rate(router.TreatyRateIn(country_code="SG", nature="interest", **{**TWO, **over}), user={"firm_id": "F", "id": "U"})
    assert refusal.value.status_code == 422


def test_one_rate_and_two_rates_are_both_recordable():
    assert ta.two_rates_problem(**TWO) is None
    assert ta.two_rates_problem(rate_bps=1000, no_article=False, rate_condition=None, second_rate_bps=None, second_rate_condition="") is None


def test_the_supplier_keeps_the_choice_and_can_clear_it():
    assert VendorIn(name="Lender", client_id="C", treaty_rate_condition="  Any other   interest ").treaty_rate_condition == OTHER
    assert "treaty_rate_condition" in VendorUpdateIn.CLEARABLE
    with pytest.raises(ValueError, match="300 characters"):
        VendorIn(name="Lender", client_id="C", treaty_rate_condition="x" * 301)


# ── what the two texts say ──────────────────────────────────────────────────────────────────────────────────────────────

def _article(text: str, number: int) -> str:
    start = text.index(f"\nARTICLE {number}\n")
    return " ".join(text[start:text.index(f"\nARTICLE {number + 1}\n", start)].split())


SG = (TREATIES / "singapore.txt").read_text(encoding="utf-8")
AE = (TREATIES / "united-arab-emirates-synthesised.txt").read_text(encoding="utf-8")


def test_singapores_articles_are_the_texts_own():
    dividends, interest, fees = _article(SG, 10), _article(SG, 11), _article(SG, 12)
    assert "10 per cent of the gross amount of the dividends if the beneficial owner is a company which owns at least 25 per cent" in dividends
    assert "15 per cent of the gross amount of the dividends in all other cases" in dividends
    assert "10 per cent of the gross amount of the interest if such interest is paid on a loan granted by a bank" in interest
    assert "(including an insurance company)" in interest and "15 per cent of the gross amount of the interest in all other cases" in interest
    assert "royalties or fees for technical services, the tax so charged shall not exceed 10 per cent" in fees
    held = {a.nature: (a.rate_bps, a.second_rate_bps) for a in ta.ARTICLES if a.country_code == "SG"}
    assert held == {"dividend": (1000, 1500), "interest": (1000, 1500), "royalty": (1000, None), "fees_for_technical_services": (1000, None)}


def test_the_uaes_articles_are_the_texts_own():
    dividends, interest, royalties = _article(AE, 10), _article(AE, 11), _article(AE, 12)
    assert "the tax so charged shall not exceed 10 per cent" in dividends
    assert "5 per cent of the gross amount of the interest if such interest is paid on a loan granted by a bank" in interest
    assert "12.5 per cent of the gross amount of the interest in all other cases" in interest and "the Central Bank of the other" in interest
    assert "shall not exceed 10 per cent of the gross amount of such royalties" in royalties
    assert "fees for technical services" not in AE.lower() and "technical service" not in royalties.lower()
    held = {a.nature: (a.rate_bps, a.second_rate_bps, a.no_article) for a in ta.ARTICLES if a.country_code == "AE"}
    assert held == {"dividend": (1000, None, False), "interest": (500, 1250, False), "royalty": (1000, None, False),
                    "fees_for_technical_services": (None, None, True)}


def test_every_article_read_could_be_recorded_as_it_stands():
    for a in ta.ARTICLES:
        assert ta.two_rates_problem(rate_bps=a.rate_bps, no_article=a.no_article, rate_condition=a.rate_condition,
                                    second_rate_bps=a.second_rate_bps, second_rate_condition=a.second_rate_condition) is None
        assert a.no_article == (a.rate_bps is None)


def test_long_term_bond_interest_is_interest_to_a_treaty():
    assert ta.article_for("sg", "interest_194lc") is ta.article_for("SG", "interest")
    assert {(r["country_code"], r["nature"]) for r in ta.held()} >= {("SG", "interest_194lc"), ("AE", "interest_194lc")}
    assert ta.article_for("CH", "royalty") is None and ta.article_for("SG", "ltcg_112") is None


def test_nothing_is_withheld_from_what_the_texts_say():
    """The list is for the CA to record. No withholding path imports it for a rate: only the word comparison is shared."""
    from services import treaty_rate_service
    assert treaty_position(_DB(), "F", VENDOR, "interest").found is False
    for module in (vendor_tds, treaty_rate_service):
        source = inspect.getsource(module)
        assert "article_for" not in source and "ARTICLES" not in source and "treaty_articles.held" not in source
