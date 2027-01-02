"""What it cost to sell a capital asset comes off its price, and is asked for where nobody has said (POST-A-998).

S.48(i) of the Income-tax Act 1961 deducts "expenditure incurred wholly and exclusively in connection with such transfer" from "the full value of the
consideration", and s.50AA(ii) the same for the assets it reaches (ss.72(1)(a) and 76(3) of the 2025 Act). Nothing held the figure and nothing asked, so every gain
was worked as if selling cost nothing: a gain, a tax and, for s.54F, a net consideration too high by it.

Read in docs/compliance/sources/income-tax/: ita-1961-pages-0201-0300.txt (ss.48, 50AA, 54F), ita-1961-pages-0401-0500.txt (s.115BBH), income-tax-act-2025.txt.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import routers.income_tax as it
import services.capital_gain_exemption_service as cgx
from core.auth import get_current_user
from domain.income_tax import capital_gains_engine as cg
from models import income_tax_requests as requests
from tests import seams
from tests.e2e_harness import FakeDB

L = 1_00_000_00
SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"
#: Every kind of asset the engine taxes, with a sale on each side of 23-07-2024, and what else the tax on it turns on.
SAID = {"is_listed_security": True, "is_zero_coupon_bond": False, "fmv_31_01_2018_paise": 0, "assessee_type": "resident_individual_huf"}
KINDS = ["equity", "equity_shares", "mutual_funds", "property", "bonds", "other", "unlisted", "gold", "debt_mf"]


def _gain(asset_type: str, sold: date, spent, *, bought=date(2015, 6, 1), cost=10 * L, price=40 * L, **more):
    return cg.compute_capital_gains(asset_type, bought, sold, cost, price, transfer_expense_paise=spent, **{**SAID, **more})


def test_the_words_it_rests_on_are_the_acts():
    act = re.sub(r"\s+", " ", (SOURCES / "ita-1961-pages-0201-0300.txt").read_text(encoding="utf-8"))
    assert "expenditure incurred wholly and exclusively in connection with such transfer" in act
    assert "no deduction shall be allowed in computing the income chargeable under the head \u201cCapital gains\u201d in respect of any sum paid on account of securities transaction tax" in act \
        or re.search(r"no deduction shall be allowed in computing the income chargeable under the head .Capital gains. in respect of any (amount|sum) paid on account of securities transaction tax", act)


@pytest.mark.parametrize("asset_type", KINDS)
@pytest.mark.parametrize("sold", [date(2024, 6, 3), date(2025, 6, 2)])
def test_every_gain_is_lower_by_it_and_the_tax_is_the_lower_gains(asset_type, sold):
    nothing, spent = (_gain(asset_type, sold, x) for x in (0, 50_000_00))
    assert nothing.gain_paise - spent.gain_paise == 50_000_00
    assert cg.section_48_gain_paise(nothing, sold) - cg.section_48_gain_paise(spent, sold) == 50_000_00, "the indexed gain too"
    assert nothing.indexed_cost_paise == spent.indexed_cost_paise, "the second proviso to s.48 indexes the two costs of clause (ii) and not this"
    assert spent.transfer_expense_paise == 50_000_00 and spent.is_long_term == nothing.is_long_term
    if nothing.tax_liability_paise is not None:
        assert spent.tax_liability_paise < nothing.tax_liability_paise
        same = _gain(asset_type, sold, 0, price=40 * L - 50_000_00)
        assert spent.tax_liability_paise == same.tax_liability_paise, "the tax on a price lower by what was spent"


@pytest.mark.parametrize("asset_type", KINDS)
def test_it_is_asked_and_there_is_no_figure_until_it_is_said(asset_type):
    with pytest.raises(cg.GainNotKnown) as asked:
        _gain(asset_type, date(2025, 6, 2), None)
    (question,) = asked.value.questions
    assert question.startswith("What did selling it cost") and "Enter 0 if nothing was spent" in question and "securities transaction tax, which is never deducted" in question


def test_the_question_names_the_section_that_takes_it_off():
    for asset_type, bought, section in (("gold", date(2015, 6, 1), "S.48(i)"), ("debt_mf", date(2023, 6, 1), "S.50AA(ii)")):
        with pytest.raises(cg.GainNotKnown, match=re.escape(section)):
            _gain(asset_type, date(2025, 6, 2), None, bought=bought)


def test_a_crypto_asset_is_not_asked_and_what_was_typed_is_said_not_to_count():
    """S.115BBH(2)(a): "no deduction in respect of any expenditure (other than cost of acquisition, if any)"."""
    plain = _gain("vda", date(2025, 6, 2), None, bought=date(2024, 6, 1))
    typed = _gain("vda", date(2025, 6, 2), 50_000_00, bought=date(2024, 6, 1))
    assert plain.gain_paise == typed.gain_paise == 30 * L and plain.tax_liability_paise == typed.tax_liability_paise == 9 * L
    assert plain.transfer_expense_paise is None and typed.transfer_expense_paise is None
    assert "so what selling it cost was not taken off" in typed.note and "not taken off" not in plain.note


def test_a_sale_can_become_a_loss_by_what_it_cost():
    assert _gain("gold", date(2025, 6, 2), 2 * L, price=11 * L).gain_paise == -1 * L


def test_the_deemed_cost_of_an_old_share_is_still_limited_by_the_full_price():
    """S.55(2)(ac)(ii)(B) compares with "the full value of consideration", which is the price before anything is taken off it."""
    r = _gain("equity_shares", date(2025, 6, 2), 1 * L, cost=10 * L, price=30 * L, fmv_31_01_2018_paise=50 * L)
    assert r.cost_of_acquisition_paise == 30 * L and r.gain_paise == -1 * L


# ── section 54F ──────────────────────────────────────────────────────────────

def _entry(**kw) -> dict:
    return {"asset_type": "gold", "purchase_date": "2015-06-01", "sale_date": "2025-06-02", "purchase_cost_paise": 10 * L, "improvement_cost_paise": 0,
            "sale_value_paise": 50 * L, "transfer_expense_paise": 2 * L, "gain_type": "LTCG", "transferred_asset_nature": "other", **kw}


def test_section_54f_is_apportioned_on_what_is_left_of_the_price(monkeypatch):
    """Its Explanation: "net consideration" is the full value "as reduced by any expenditure incurred wholly and exclusively in connection with such transfer"."""
    monkeypatch.setattr(cgx.cos, "itr_profile_for", lambda client_id, firm_id=None: ("Individual", False))
    claim = {"id": "r1", "section": "54F", "cost_paise": 24 * L, "acquisition_kind": "purchase", "acquisition_date": "2025-09-01", "other_residential_houses_owned": 0}
    r = cgx.exemption_for_entry(_entry(), [claim], client_id="C1")
    assert r.gain_paise == 38 * L and r.total_exemption_paise == 19 * L          # 38 x 24 / 48, and not 40 x 24 / 50
    assert not any("is not recorded, so the full value has been used" in c for c in r.caveats)
    waiting = cgx.exemption_for_entry(_entry(transfer_expense_paise=None), [claim], client_id="C1")
    assert waiting.gain_paise is None and waiting.total_exemption_paise == 0 and any("What did selling it cost" in g for g in waiting.gaps)


# ── the register ─────────────────────────────────────────────────────────────

USER = {"id": "u1", "firm_id": "F1", "role": "Partner", "email": "p@f1.test"}


@pytest.fixture
def register(monkeypatch):
    db = FakeDB()
    db.seed("clients", {"id": "C1", "firm_id": "F1", "entity_type": "Individual"})
    seams.put(monkeypatch, "income_tax", "_db", lambda: db)
    seams.put(monkeypatch, "income_tax", "assert_client_access", lambda *a, **k: None)
    seams.put(monkeypatch, "income_tax", "can_access_client", lambda *a, **k: True)
    app = FastAPI()
    app.include_router(it.router)
    app.dependency_overrides[get_current_user] = lambda: USER
    return db, TestClient(app)


BODY = {"client_id": "C1", "asset_description": "Ring", "asset_type": "gold", "purchase_date": "2015-06-01", "sale_date": "2025-06-02",
        "purchase_cost_paise": 10 * L, "sale_value_paise": 40 * L}


def test_it_is_kept_on_the_entry_and_an_entry_without_it_is_refused_in_words(register):
    db, client = register
    refused = client.post("/api/income-tax/capital-gains", json=BODY)
    assert refused.status_code == 422 and "What did selling it cost" in refused.json()["detail"] and db.rows("capital_gains") == []
    saved = client.post("/api/income-tax/capital-gains", json={**BODY, "transfer_expense_paise": 50_000_00}).json()["data"]
    assert saved["gain_paise"] == 29_50_000_00 and db.rows("capital_gains")[0]["transfer_expense_paise"] == 50_000_00
    assert client.post("/api/income-tax/capital-gains", json={**BODY, "transfer_expense_paise": -1}).status_code == 422


def test_an_entry_saved_before_the_question_is_answered_on_its_own_row(register):
    db, client = register
    db.seed("capital_gains", {**_entry(), "id": "G1", "firm_id": "F1", "client_id": "C1", "asset_description": "Ring", "transfer_expense_paise": None, "assessee_type": "other"})
    (listed,) = client.get("/api/income-tax/capital-gains", params={"client_id": "C1"}).json()["data"]
    assert listed["gain_paise"] is None and listed["questions"][0].startswith("What did selling it cost")
    answered = client.put("/api/income-tax/capital-gains/G1/selling-cost", json={"transfer_expense_paise": 0}).json()["data"]
    assert answered["gain_paise"] == 40 * L and answered["questions"] == []
    row = db.rows("capital_gains")[0]
    assert row["transfer_expense_paise"] == 0 and row["assessee_type"] == "other", "no other fact of the row moves"
    back = client.put("/api/income-tax/capital-gains/G1/selling-cost", json={"transfer_expense_paise": None}).json()["data"]
    assert back["gain_paise"] is None and back["questions"]
    assert client.put("/api/income-tax/capital-gains/G1/selling-cost", json={}).status_code == 422, "a body that says nothing takes nothing back"
    assert client.put("/api/income-tax/capital-gains/NONE/selling-cost", json={"transfer_expense_paise": 0}).status_code == 404


def test_another_firms_entry_is_not_answered(register):
    db, _ = register
    db.seed("capital_gains", {**_entry(), "id": "G2", "firm_id": "F2", "client_id": "C9", "transfer_expense_paise": None})
    with pytest.raises(HTTPException) as refused:
        it.record_the_cost_of_selling("G2", requests.CapitalGainSellingCostIn(transfer_expense_paise=0), USER)
    assert refused.value.status_code == 404 and db.rows("capital_gains")[0]["transfer_expense_paise"] is None


def test_what_selling_a_block_cost_has_a_door_of_its_own(register):
    db, client = register
    db.seed("income_tax_asset_blocks", {"id": "B1", "firm_id": "F1", "client_id": "C1", "financial_year": "2025-26", "block_key": "P&M 15%", "rate_percent": 15,
                                        "opening_wdv_paise": 5 * L, "assets_remain": True, "notes": "kept", "transfer_expense_paise": None})
    body = {"client_id": "C1", "financial_year": "2025-26", "block_key": "P&M 15%"}
    assert client.put("/api/income-tax/section-32/blocks/selling-cost", json={**body, "transfer_expense_paise": 25_000_00}).status_code == 200
    row = db.rows("income_tax_asset_blocks")[0]
    assert (row["transfer_expense_paise"], row["assets_remain"], row["notes"]) == (25_000_00, True, "kept")
    assert client.put("/api/income-tax/section-32/blocks/selling-cost", json=body).status_code == 422
    assert client.put("/api/income-tax/section-32/blocks/selling-cost", json={**body, "block_key": "Other", "transfer_expense_paise": 0}).status_code == 404
