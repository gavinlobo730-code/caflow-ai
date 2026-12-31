"""A company's XBRL file is its year-end statements, both years, in MCA's names and periods (POST-C-170).

WHAT WAS WRONG
    Nothing on the screen could put a figure in a package, so every check failed; and a file made over the API put a balance sheet over a year
    instead of at its last day, gave no figure for the year before, dropped the paise and named no taxonomy.

The file these functions write was read against MCA's own taxonomy files with an open-source XBRL processor (Arelle 2.49, 26-12-2026): valid, with
every total agreeing with its parts, and a copy with one wrong name and one wrong total was refused for both. The taxonomy is the ICAI's and is
not in the repository, so that run is not a test here."""
from __future__ import annotations

from xml.etree import ElementTree

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import core.permissions as permissions
import routers.xbrl_engine as xe
from core.auth import get_current_user
from domain.income_tax import xbrl_instance as xi
from domain.income_tax.xbrl_taxonomy import taxonomy_for
from services import xbrl_package_service as svc
from tests import stores

ITS_CLIENTS = {"firm-1": ["c1"]}

T = taxonomy_for(None)
NS = {"x": "http://www.xbrl.org/2003/instance", "g": T.namespace, "c": T.company_namespace}
USER = {"id": "u1", "firm_id": "firm-1", "auth_user_id": "u1", "email": "e@f.test", "role": "Partner"}
CIN = "U28110MH2020PTC123456"


def _books(k: int) -> dict:
    profit = 50_00_000_50 * k + 1_000_00 - 30_00_000_00 - 5_00_000_00 - 1_00_000_00 - 2_00_000_00 - 10_000_00 - 45_000_00
    return {"share_capital": 10_00_000_00, "reserves_and_surplus": profit, "trade_payables": 3_00_000_00, "tangible_assets": 8_00_000_00,
            "intangible_assets": 1_00_000_00, "cash_and_bank": 10_00_000_00 + profit + 3_00_000_00 - 9_00_000_00,
            "revenue_from_operations": 50_00_000_50 * k, "other_income": 1_000_00, "cost_of_materials_consumed": 30_00_000_00,
            "employee_benefit_expense": 5_00_000_00, "depreciation_and_amortisation": 1_00_000_00, "other_expenses": 2_00_000_00,
            "exceptional": -10_000_00, "current_tax": 50_000_00, "deferred_tax": -5_000_00}


ANSWERS = {"revenue_products": {"current": 80_00_000_00, "previous": 40_00_000_00}, "revenue_services": {"current": 20_00_000_00, "previous": 10_00_000_00},
           "revenue_other_operating": {"current": 1_00, "previous": 50}, "csr": {"current": 10_000_00, "previous": 0},
           "amortisation": {"current": 20_000_00, "previous": 20_000_00}}
COMPANY = xi.Company("Demo Fabrication Works Private Limited", CIN, "ABCCD1234F", "Plot 4, MIDC, Pune 411001", "2020-06-01")
EPS = {"current": {"basic": 1234, "diluted": 1234}, "previous": {"basic": -55, "diluted": -55}}


def _year(**over) -> xi.Year:
    return xi.Year(**{**dict(financial_year="2025-26", start="2025-04-01", end="2026-03-31", previous_start="2024-04-01", previous_end="2025-03-31",
                             books={"current": _books(2), "previous": _books(1)}, answers=ANSWERS, company=COMPANY, per_share=EPS), **over})


def _facts(text: str) -> dict[tuple[str, str], str]:
    root = ElementTree.fromstring(text)
    return {(el.tag.split("}")[1], el.get("contextRef")): el.text for el in root if el.get("contextRef")}


# ── the file ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_balance_sheet_figure_is_at_a_day_and_a_profit_figure_over_the_year_each_beside_last_years():
    facts = _facts(xi.write(_year(), T))
    assert facts[("ShareCapital", "currentYearEnd")] == facts[("ShareCapital", "previousYearEnd")] == "1000000.00"
    assert facts[("RevenueFromOperations", "currentYear")] == "10000001.00" and facts[("RevenueFromOperations", "previousYear")] == "5000000.50"
    amounts = {name for name, when in facts if when.startswith("current")}
    lines = {ln.name for ln in T.lines}
    assert all((name, when.replace("current", "previous")) in facts for name, when in facts if when.startswith("current") and name in lines)
    assert lines & amounts == {ln.name for ln in T.lines} - {"MoneyReceivedAgainstShareWarrants", "DeferredTaxLiabilitiesNet", "OtherLongTermLiabilities",
                                                             "OtherCurrentLiabilities", "TangibleAssetsCapitalWorkInProgress", "DeferredTaxAssetsNet",
                                                             "IntangibleAssetsUnderDevelopmentOrWorkInProgress", "OtherNoncurrentAssets",
                                                             "OtherCurrentAssets", "PurchasesOfStockInTrade"}


def test_the_contexts_the_unit_the_schema_and_the_company_are_what_the_format_asks_for():
    text = xi.write(_year(), T)
    root = ElementTree.fromstring(text)
    periods = {c.get("id"): [p.text for p in c.find("x:period", NS)] for c in root.findall("x:context", NS)}
    assert periods == {"currentYear": ["2025-04-01", "2026-03-31"], "currentYearEnd": ["2026-03-31"],
                       "previousYear": ["2024-04-01", "2025-03-31"], "previousYearEnd": ["2025-03-31"]}
    assert {c.find("x:entity/x:identifier", NS).text for c in root.findall("x:context", NS)} == {CIN}
    assert 'xlink:href="in-ci-ent-2016-03-31.xsd"' in text and 'xmlns:iso4217="http://www.xbrl.org/2003/iso4217"' in text
    facts = _facts(text)
    assert facts[("NameOfCompany", "currentYear")] == COMPANY.name and facts[("CorporateIdentityNumber", "currentYear")] == CIN
    assert facts[("DateOfEndOfReportingPeriod", "previousYear")] == "2025-03-31" and ("NameOfCompany", "previousYear") not in facts
    assert facts[("BasicEarningPerEquityShare", "currentYear")] == "12.34" and facts[("BasicEarningPerEquityShare", "previousYear")] == "-0.55"
    assert "in-bse-fin" not in text


def test_no_paisa_is_rounded_away_and_the_totals_are_their_parts():
    held = xi.figures(_year(), T)
    for when, books in (("current", _books(2)), ("previous", _books(1))):
        row = held[when]
        for ln in T.lines:
            if ln.parts:
                assert row[ln.code] == sum(sign * row[p] for p, sign in ln.parts), ln.code
        assert row["assets"] == row["equity_and_liabilities"]
        assert row["profit_for_period"] == books["reserves_and_surplus"], "the profit is the books' own"
        assert row["csr"] + row["other_expenses"] == books["other_expenses"]
        assert row["amortisation"] + row["depreciation"] == books["depreciation_and_amortisation"]


def test_the_statements_answer_is_read_line_by_line_and_a_charge_is_turned():
    def period(k):
        b = _books(k)
        return {"balance_sheet": {"equity_and_liabilities": {c: b[c] for c in ("share_capital", "reserves_and_surplus", "trade_payables")},
                                  "assets": {c: b[c] for c in ("tangible_assets", "intangible_assets", "cash_and_bank")}},
                "profit_loss": {"income": {c: b[c] for c in ("revenue_from_operations", "other_income")},
                                "expenses": {c: b[c] for c in ("cost_of_materials_consumed", "employee_benefit_expense", "depreciation_and_amortisation", "other_expenses")},
                                "exceptional_items_paise": 10_000_00, "current_tax_paise": 50_000_00, "deferred_tax_paise": -5_000_00}}
    assert xi.from_statements({**period(2), "comparatives": period(1)}) == {"current": _books(2), "previous": _books(1)}
    assert xi.from_statements({**period(2), "comparatives": None})["previous"] is None


# ── what is asked, and what is missing or wrong ─────────────────────────────────────────────────────────────────────────

def test_a_whole_year_has_nothing_missing_and_nothing_wrong():
    assert xi.missing(_year()) == [] and xi.errors(_year(), T) == []


def test_what_the_books_do_not_hold_is_asked_and_never_shown_as_nil():
    year = _year(answers={})
    asked = {q["key"]: [y["when"] for y in q["years"]] for q in xi.questions(year)}
    assert asked == {k: ["current", "previous"] for k in ANSWERS}
    assert len(xi.missing(year)) == 10 and all("is not stated" in m for m in xi.missing(year))
    shown = {row["code"]: row["current_paise"] for row in xi.written(year, T)}
    assert not {"revenue_products", "csr", "depreciation", "amortisation"} & set(shown)
    assert shown["revenue_from_operations"] == _books(2)["revenue_from_operations"], "the total is the books' whether or not it is divided"
    assert shown["profit_for_period"] == _books(2)["reserves_and_surplus"]


def test_a_company_with_no_intangible_asset_is_not_asked_about_amortisation_nor_one_with_no_revenue_about_its_parts():
    bare = {k: {**_books(n), "intangible_assets": 0, "revenue_from_operations": 0} for k, n in (("current", 2), ("previous", 1))}
    assert [q["key"] for q in xi.questions(_year(books=bare, answers={}))] == ["csr"]


def test_no_earlier_year_is_a_gap_unless_the_company_was_incorporated_in_this_one():
    only = {"current": _books(2), "previous": None}
    assert [m for m in xi.missing(_year(books=only)) if "2024-25" in m]
    new = xi.Company(**{**vars(COMPANY), "incorporated_on": "2025-07-01"})
    assert xi.missing(_year(books=only, company=new)) == []
    facts = _facts(xi.write(_year(books=only, company=new), T))
    assert not [k for k in facts if k[1].startswith("previous")]


@pytest.mark.parametrize("over,words", [
    ({"cin": None}, "CIN is not recorded"), ({"cin": "U28110MH2020"}, "not 21 characters"), ({"pan": ""}, "PAN is not recorded"),
    ({"registered_office": None}, "registered office"), ({"name": None}, "name is not recorded")])
def test_the_companys_own_particulars_are_mandatory(over, words):
    assert any(words in m for m in xi.missing(_year(company=xi.Company(**{**vars(COMPANY), **over}))))


def test_earnings_per_share_not_worked_out_is_said_in_the_statements_words():
    assert "Say how many shares." in xi.missing(_year(per_share={}, per_share_gap="Say how many shares."))


@pytest.mark.parametrize("answers,words", [
    ({"revenue_products": {"current": 1, "previous": 40_00_000_00}}, "add up to"), ({"csr": {"current": 3_00_000_00, "previous": 0}}, "corporate social responsibility than"),
    ({"amortisation": {"current": 2_00_000_00, "previous": 0}}, "as amortisation than")])
def test_an_answer_that_does_not_fit_the_books_is_named_with_both_figures(answers, words):
    found = xi.errors(_year(answers={**ANSWERS, **answers}), T)
    assert len(found) == 1 and words in found[0] and "₹" in found[0] and "FY 2025-26" in found[0]


def test_a_figure_mcas_rules_take_no_negative_for_and_a_sheet_that_does_not_balance_are_errors():
    books = {"current": {**_books(2), "trade_payables": -5_00}, "previous": _books(1)}
    said = " ".join(xi.errors(_year(books=books), T))
    assert "Trade payables is" in said and "total assets are" in said


def test_a_year_before_the_taxonomy_is_refused():
    assert any("from FY 2014-15 on" in e for e in xi.errors(_year(financial_year="2013-14"), T))


# ── the package, over the API ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def client(monkeypatch):
    stores.XBRL_PACKAGES.clear()
    held = {"books": {"current": _books(2), "previous": _books(1)}}

    def read(db, *, firm_id, client_id, financial_year, answers):
        return _year(financial_year=financial_year, answers=answers, books=held["books"])
    monkeypatch.setattr(svc, "_read", read)
    monkeypatch.setattr(permissions, "can_user", lambda user, resource, action: True)
    monkeypatch.setattr(xe, "assert_client_access", lambda user, client_id: None)
    monkeypatch.setattr(xe, "can_access_client", lambda user, client_id: True)
    monkeypatch.setattr(xe.timeline_service, "log", lambda *a, **k: None)
    app = FastAPI()
    app.include_router(xe.router)
    app.dependency_overrides[get_current_user] = lambda: USER
    api = TestClient(app)
    api.held = held
    yield api
    stores.XBRL_PACKAGES.clear()


def _make(client) -> dict:
    made = client.post("/api/xbrl/packages", json={"client_id": "c1", "financial_year": "2025-26"})
    assert made.status_code == 200, made.text
    return made.json()["data"]


def test_a_package_is_made_with_the_books_figures_checked_and_written(client):
    package = _make(client)
    url = f"/api/xbrl/packages/{package['id']}"
    assert {r["code"]: r["current_paise"] for r in package["lines"]}["assets"] == xi.figures(_year(), T)["current"]["assets"]
    assert client.post(f"{url}/generate-xml").status_code == 409, "a file before the check"
    assert client.post(f"{url}/review").status_code == 409, "a review before the check"
    first = client.post(f"{url}/validate").json()["data"]
    assert first["status"] == "validation_failed" and len(first["missing_tags"]) == 10 and first["may_make_file"] is False
    kept = client.put(f"{url}/data", json={"answers": ANSWERS}).json()["data"]
    assert kept["status"] == "draft" and all(y["paise"] is not None for q in kept["questions"] for y in q["years"])
    assert client.post(f"{url}/validate").json()["data"]["status"] == "validated"
    made = client.post(f"{url}/generate-xml").json()["data"]
    assert made["file_name"] == f"{CIN}-2025-26.xml" and made["ca_review_required"] is True and "not the whole filing" in made["not_carried"]
    assert _facts(made["xbrl_xml"])[("Assets", "currentYearEnd")]
    assert client.post(f"{url}/review").json()["data"]["status"] == "reviewed"
    assert client.post(f"{url}/generate-xml").status_code == 200 and client.get(url).json()["data"]["status"] == "reviewed", "making the file undid the review"


def test_a_file_is_refused_once_the_books_have_moved_and_made_again_after_a_check(client):
    package = _make(client)
    url = f"/api/xbrl/packages/{package['id']}"
    client.put(f"{url}/data", json={"answers": ANSWERS})
    client.post(f"{url}/validate")
    client.held["books"] = {"current": {**_books(2), "other_income": 1_001_00, "cash_and_bank": _books(2)["cash_and_bank"] + 1_00,
                                        "reserves_and_surplus": _books(2)["reserves_and_surplus"] + 1_00}, "previous": _books(1)}
    refused = client.post(f"{url}/generate-xml")
    assert refused.status_code == 409 and refused.json()["detail"] == svc.BOOKS_MOVED
    assert client.post(f"{url}/validate").json()["data"]["status"] == "validated"
    assert _facts(client.post(f"{url}/generate-xml").json()["data"]["xbrl_xml"])[("OtherIncome", "currentYear")] == "1001.00"


def test_stating_something_new_makes_it_a_draft_again_and_drops_the_file(client):
    package = _make(client)
    url = f"/api/xbrl/packages/{package['id']}"
    client.put(f"{url}/data", json={"answers": ANSWERS})
    client.post(f"{url}/validate")
    client.post(f"{url}/generate-xml")
    client.post(f"{url}/review")
    client.put(f"{url}/data", json={"answers": {"csr": {"current": 0, "previous": 0}}})
    kept = stores.XBRL_PACKAGES[package["id"]]
    assert (kept["status"], kept["xbrl_xml"], kept["reviewed_by"]) == ("draft", None, None)
    assert kept["notes_json"]["answers"]["revenue_products"] == ANSWERS["revenue_products"], "the other answers were lost"


@pytest.mark.parametrize("answers,status", [({"csr": {"current": -1}}, 422), ({"csr": {"current": 1.5}}, 422), ({"share_capital": {"current": 1}}, 422)])
def test_a_figure_of_the_books_cannot_be_typed_nor_an_amount_that_is_not_one(client, answers, status):
    package = _make(client)
    assert client.put(f"/api/xbrl/packages/{package['id']}/data", json={"answers": answers}).status_code == status


def test_a_version_not_held_is_refused_and_nothing_is_stored_and_the_notice_is_never_stored(client):
    refused = client.post("/api/xbrl/packages", json={"client_id": "c1", "financial_year": "2025-26", "taxonomy_version": "MCA_2023"})
    assert refused.status_code == 422 and stores.XBRL_PACKAGES == {}
    package = _make(client)
    assert "has been run through MCA's" in package["taxonomy_notice"] and "taxonomy_notice" not in stores.XBRL_PACKAGES[package["id"]]
    assert client.get("/api/xbrl/packages", params={"client_id": "c1"}).json()["data"][0]["taxonomy_notice"] == package["taxonomy_notice"]
    stores.XBRL_PACKAGES[package["id"]]["taxonomy_version"] = "MCA_2023"
    assert client.get(f"/api/xbrl/packages/{package['id']}").status_code == 422


# ── reading the books and the record ────────────────────────────────────────────────────────────────────────────────────

class _Rows:
    def __init__(self, tables): self.tables = tables
    def table(self, name): self._name, self._f = name, {}; return self
    def select(self, *_a, **_k): return self
    def eq(self, k, v): self._f[k] = v; return self
    def limit(self, *_a): return self
    def execute(self): return type("R", (), {"data": [r for r in self.tables[self._name] if all(r.get(k, v) == v for k, v in self._f.items())]})()


def test_the_cin_is_the_clients_one_company_and_two_companies_are_not_a_guess():
    company = {"company_name": "Demo Private Limited", "cin": CIN, "incorp_date": "2020-06-01", "registered_office": "Pune", "is_active": True}
    client_row = {"id": "c1", "firm_id": "f1", "legal_name": "Demo", "pan": "ABCCD1234F"}
    one = svc._company(_Rows({"clients": [client_row], "mca_companies": [company]}), "f1", "c1")
    assert (one.name, one.cin, one.pan) == ("Demo Private Limited", CIN, "ABCCD1234F")
    two = svc._company(_Rows({"clients": [client_row], "mca_companies": [company, {**company, "cin": "U1"}]}), "f1", "c1")
    assert (two.name, two.cin) == ("Demo", None)


def test_books_that_do_not_balance_are_refused_in_the_statements_own_words(monkeypatch):
    def refuse(*_a, **_k):
        raise ValueError("Balance Sheet does not balance: Difference=₹1.00.")
    monkeypatch.setattr(svc, "generate_financial_statements", refuse)
    with pytest.raises(HTTPException) as said:
        svc.create(firm_id="f1", client_id="c1", financial_year="2025-26", created_by="u1")
    assert said.value.status_code == 422 and "does not balance" in said.value.detail


def test_with_no_database_a_package_still_opens_and_says_what_it_lacks():
    stores.XBRL_PACKAGES.clear()
    package = svc.create(firm_id="f1", client_id="c1", financial_year="2025-26", created_by="u1")
    checked = svc.check(svc.find("f1", package["id"]))
    assert checked["status"] == "validation_failed" and any("CIN" in m for m in checked["missing_tags"])
    assert svc.find("another-firm", package["id"]) is None
    stores.XBRL_PACKAGES.clear()
