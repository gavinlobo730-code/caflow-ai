"""Which return form a client may use, and the create door that refuses one they may not (POST-C-073).

Rule 12(1) of the Income-tax Rules 1962 for assessment year 2026-27 and rule 164 of the Income-tax Rules 2026 for tax year 2026-27, both stored under
docs/compliance/sources/income-tax. Each case below is a client's facts and the form the rule sends them to.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.income_tax import form_eligibility as FE
from domain.income_tax.itr_json import ITR_FORMS
from services import itr_form_service as svc

ITS_CLIENTS = {"firm-form-check": ["c1"]}

AY, TY = "2025-26", "2026-27"            # the financial years whose returns are assessment year 2026-27 and tax year 2026-27
SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax"
SCHEMAS = Path(FE.__file__).parent / "schemas"


def computed(*, business=0, presumptive=None, total=10_00_000_00, stcg=0, ltcg=0, ltcg_other=0, losses=(), resident=True) -> dict:
    return {"income": {"taxable_income_paise": total},
            "inputs": {"business_income_paise": business, "presumptive_income_paise": presumptive, "capital_gains_stcg_paise": stcg,
                       "capital_gains_ltcg_paise": ltcg, "capital_gains_ltcg_other_paise": ltcg_other, "brought_forward_losses": list(losses),
                       "is_resident": resident}}


SALARIED, SHOP, TRADER = computed(), computed(presumptive=6_00_000_00), computed(business=8_00_000_00)


def best(entity_type, fy, computation=SALARIED, true=(), checked=True):
    return svc.check(entity_type, fy, computation, true, checked).recommended


@pytest.mark.parametrize("fy", [AY, TY])
@pytest.mark.parametrize("entity_type,computation,true,form", [
    ("Individual", SALARIED, (), "ITR-1"),
    ("Individual", computed(ltcg=1_25_000_00), (), "ITR-1"),                       # the box both forms have, to the paisa
    ("Individual", computed(ltcg=1_25_000_01), (), "ITR-2"),
    ("Individual", computed(stcg=1_00), (), "ITR-2"),
    ("Individual", computed(ltcg_other=1_00), (), "ITR-2"),
    ("Individual", computed(total=50_00_000_00), (), "ITR-1"),                     # "exceeding fifty lakh rupees"
    ("Individual", computed(total=50_00_000_01), (), "ITR-2"),
    ("Individual", computed(resident=False), (), "ITR-2"),
    ("Individual", computed(losses=[{"head": "house_property"}]), (), "ITR-2"),
    ("Individual", SALARIED, ("abroad",), "ITR-2"),
    ("Individual", SALARIED, ("director",), "ITR-2"),
    ("Individual", SALARIED, ("unlisted_shares",), "ITR-2"),
    ("Individual", SALARIED, ("over_two_houses",), "ITR-2"),
    ("Individual", SALARIED, ("agricultural_income",), "ITR-2"),
    ("Individual", SALARIED, ("shared_with_spouse",), "ITR-2"),
    ("Individual", SALARIED, ("tds_in_anothers_name",), "ITR-2"),
    ("Individual", SALARIED, ("foreign_tax_relief",), "ITR-2"),
    ("Individual", SALARIED, ("other_source_expenses",), "ITR-2"),
    ("Individual", SALARIED, ("lottery_or_races",), "ITR-2"),
    ("Individual", SALARIED, ("cash_withdrawal_tds",), "ITR-2"),
    ("Individual", SALARIED, ("startup_shares_deferred",), "ITR-2"),
    ("Individual", SHOP, (), "ITR-4"),
    ("Individual", TRADER, (), "ITR-3"),
    ("Proprietorship", SHOP, (), "ITR-4"),
    ("Proprietorship", TRADER, (), "ITR-3"),
    ("Proprietorship", SHOP, ("director",), "ITR-3"),
    ("Proprietorship", SHOP, ("losses",), "ITR-3"),
    ("Proprietorship", computed(presumptive=51_00_000_00, total=51_00_000_00), (), "ITR-3"),
    ("HUF", SALARIED, (), "ITR-2"),                                                # ITR-1 is an individual's alone
    ("HUF", SHOP, (), "ITR-4"),
    ("HUF", TRADER, (), "ITR-3"),
    ("Partnership", SHOP, (), "ITR-4"),
    ("Partnership", SHOP, ("over_two_houses",), "ITR-5"),
    ("Partnership", TRADER, (), "ITR-5"),
    ("LLP", SHOP, (), "ITR-5"),                                                    # "other than limited liability partnership firm"
    ("AOP", TRADER, (), "ITR-5"),
    ("BOI", SALARIED, (), "ITR-5"),
    ("Private Limited", TRADER, (), "ITR-6"),
    ("Section 8", TRADER, ("exempt_return",), "ITR-7"),
    ("Section 8", TRADER, (), "ITR-6"),
    ("Trust", None, ("exempt_return",), "ITR-7"),
    ("Trust", None, (), "ITR-5"),
    ("Society", None, (), "ITR-5"),
])
def test_the_form_the_rule_sends_these_facts_to(entity_type, fy, computation, true, form):
    assert best(entity_type, fy, computation, true) == form


@pytest.mark.parametrize("entity_type,computation,code,form,ay,ty", [
    # Rule 12(1)(ca) has no line for an expense against other sources; rule 164(6)(e) has.
    ("Proprietorship", SHOP, "other_source_expenses", "ITR-4", FE.FITS, FE.RULED_OUT),
    # Rule 12 names section 115BBE alone; rule 164(3)(n) and (6)(o) name every special rate.
    ("Individual", SALARIED, "special_rate_income", "ITR-1", FE.FITS, FE.RULED_OUT),
    ("Individual", SALARIED, "unexplained_income", "ITR-1", FE.RULED_OUT, FE.FITS),
    # Neither rule shuts ITR-4 to these two.
    ("Proprietorship", SHOP, "cash_withdrawal_tds", "ITR-4", FE.FITS, FE.FITS),
    ("Proprietorship", SHOP, "lottery_or_races", "ITR-4", FE.FITS, FE.FITS),
])
def test_where_the_two_rules_differ(entity_type, computation, code, form, ay, ty):
    assert svc.check(entity_type, AY, computation, (code,), True).of(form).status == ay
    assert svc.check(entity_type, TY, computation, (code,), True).of(form).status == ty


def test_an_unanswered_question_is_neither_a_yes_nor_a_no():
    result = svc.check("Individual", AY, SALARIED)
    one = result.of("ITR-1")
    assert one.status == FE.NOT_TOLD and "director" in one.unanswered and "unlisted_shares" in one.unanswered
    assert result.of("ITR-2").status == FE.FITS
    # The longer form is not recommended over a simpler one nobody has ruled out.
    assert result.recommended is None
    # What the computation holds is not asked.
    assert not {"business", "over_50_lakh", "big_or_other_gain"} & set(one.unanswered)
    assert "special_rate_income" not in one.unanswered and "unexplained_income" in one.unanswered


def test_with_no_computation_its_facts_are_asked_and_the_record_outranks_an_answer():
    asked = svc.check("Individual", AY, None).of("ITR-1").unanswered
    assert {"business", "over_50_lakh", "big_or_other_gain"} <= set(asked)
    # The computation has business income: ticking nothing and confirming the rest does not take it away.
    assert svc.check("Individual", AY, TRADER, (), True).of("ITR-1").status == FE.RULED_OUT


def test_a_firm_is_not_asked_what_only_an_individual_can_be():
    asked = set(svc.check("Partnership", AY, SHOP).of("ITR-4").unanswered)
    assert "director" in asked and not {"shared_with_spouse", "startup_shares_deferred"} & asked


def test_a_year_whose_conditions_are_not_held_says_so_and_rules_out_by_the_person_alone():
    result = svc.check("Individual", "2024-25", computed(total=90_00_000_00), ("director",), True)
    assert result.rule is None and result.note == FE.CONDITIONS_NOT_HELD
    assert result.of("ITR-1").status == FE.NOT_TOLD
    assert result.of("ITR-6").status == FE.RULED_OUT
    assert svc.check("Private Limited", "2024-25", None).note is None


def test_no_entity_type_is_not_a_trust():
    assert svc.check(None, AY) is None and svc.check("Something else", AY) is None
    assert svc.check("Trust", AY) is not None


# ── The texts ────────────────────────────────────────────────────────────────

def test_the_two_years_and_the_limits_are_in_the_stored_rules():
    old = re.sub(r"\s+", " ", (SOURCES / "income-tax-rules-1962-part-3.txt").read_text(encoding="utf-8"))
    new = re.sub(r"\s+", " ", (SOURCES / "income-tax-rules-2026-pages-101-200.txt").read_text(encoding="utf-8"))
    assert "relating to the assessment year commencing [on the 1st day of April, 94[2026] shall" in old
    assert "relating to the tax year commencing on the 1st April, 2026, shall be in accordance with the provisions of this rule" in new
    assert old.count("total income, exceeding fifty lakh rupees") == 2 and new.count("total income, exceeding fifty lakh rupees") == 2
    assert new.count("long-term capital gains under section 198 not exceeding Rs. 125000") == 2
    for name in ("ITR1_2026_Main_V1.1.json", "ITR4_2026_Main_V1.1.json"):
        schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
        assert schema["definitions"]["LTCG112A"]["properties"]["LongCap112A"]["maximum"] * 100 == FE.SMALL_GAIN_PAISE


def test_the_forms_are_the_seven_the_product_prepares():
    assert tuple(FE.FORMS) == tuple(ITR_FORMS)


# ── The door ─────────────────────────────────────────────────────────────────

@pytest.fixture()
def a_client(monkeypatch):
    kind = {"entity_type": "Private Limited", "computation": None}
    monkeypatch.setattr(svc, "_entity_type", lambda firm, client: kind["entity_type"])
    monkeypatch.setattr(svc, "_computation", lambda firm, snap: kind["computation"])
    return kind


def _create(form, **extra):
    from routers.itr_workspace import CreateFilingRequest, create_filing
    user = {"id": "u1", "firm_id": "firm-form-check", "role": "Partner", "auth_user_id": "a1"}
    return create_filing(CreateFilingRequest(client_id="c1", financial_year=extra.pop("financial_year", AY),
                                             assessment_year=extra.pop("assessment_year", "2026-27"), itr_form=form, **extra), current_user=user)


def test_the_create_door_refuses_a_form_that_is_ruled_out_and_names_the_one_that_fits(a_client):
    with pytest.raises(HTTPException) as refused:
        _create("ITR-3")
    assert refused.value.status_code == 422
    assert refused.value.detail == ("ITR-3 is for an individual or a Hindu undivided family. This client is a company. ITR-6 is the form that fits.")
    assert _create("ITR-6")["success"]


def test_the_create_door_says_when_a_question_is_open_and_refuses_on_the_answer(a_client):
    a_client.update(entity_type="Individual", computation=SALARIED)
    made = _create("ITR-1")["data"]
    assert any("have not been answered" in w for w in made["statutory_warnings"])
    a_client.update(entity_type="Individual")
    assert "statutory_warnings" not in _create("ITR-1", form_facts_checked=True)["data"]
    with pytest.raises(HTTPException) as refused:
        _create("ITR-1", form_facts=["director"], form_facts_checked=True)
    assert "was a director of a company" in refused.value.detail and "ITR-2" in refused.value.detail


def test_an_unknown_fact_is_refused_at_the_door():
    with pytest.raises(ValueError):
        _create("ITR-1", form_facts=["left_handed"])


def test_the_screen_is_served_every_open_question_whatever_has_been_answered(a_client):
    a_client.update(entity_type="Individual", computation=SALARIED)
    before = svc.check_for_client("f", "c", AY)
    after = svc.check_for_client("f", "c", AY, true_of_the_client=["director"], rest_checked=True)
    one = lambda r: next(f for f in r["forms"] if f["form"] == "ITR-1")          # noqa: E731
    assert one(before)["questions"] == one(after)["questions"] and one(before)["status"] == "not_told" and one(after)["status"] == "ruled_out"
    assert after["recommended"] == "ITR-2"
    a_client.update(entity_type=None)
    assert svc.check_for_client("f", "c", AY) == {"rule": None, "recommended": None, "note": svc.NO_ENTITY_TYPE, "forms": []}
