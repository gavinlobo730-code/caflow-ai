"""Property, rent, a large contract and a virtual digital asset: the tax a payer deducts with a statement of its own (POST-A-592).

Every figure is worked by hand from the section named beside it. The texts are in docs/compliance/sources/income-tax; `domain/tds/challan_statement.py` says which.
"""
from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from domain import compliance_engine as ce
from domain.tds import challan_statement as rule
from domain.tds import challan_statement_form as form
from models.challan_statement import ChallanStatementIn

LAKH = 1_00_000 * 100
TODAY = date(2026, 12, 29)
ON = date(2026, 8, 15)


def paid(**more):
    return {"name": "Asha Rao", "pan_state": "valid", "pan": "ABCPR1234K", "share_bps": 10_000, **more}


def prepare(kind, facts, *payees, on=ON, deducted_on="same", entity="Individual", today=TODAY, **more):
    return rule.prepare(kind=kind, event_on=on, deducted_on=on if deducted_on == "same" else deducted_on, facts=facts, payees=payees, entity_type=entity, today=today, **more)


def house(price, stamp, **more):
    return {"property_type": "building", "consideration_paise": price * LAKH, "stamp_value_paise": stamp * LAKH, "mode": "lumpsum", **more}


# ── property: section 194-IA; section 393(1) [Table: Sl. No. 3(i)] ─────────────────

def test_the_tax_is_one_per_cent_of_the_higher_of_the_price_and_the_stamp_value():
    assert prepare(rule.PROPERTY, house(80, 90), paid(paid_paise=80 * LAKH))["tax_paise"] == 90_000 * 100
    assert prepare(rule.PROPERTY, house(80, 70), paid(paid_paise=80 * LAKH))["tax_paise"] == 80_000 * 100


@pytest.mark.parametrize("price, stamp, taxed", [(49, 49, False), (49, 50, True), (50, 40, True)])
def test_nothing_is_deducted_only_where_both_are_less_than_fifty_lakh(price, stamp, taxed):
    assert bool(prepare(rule.PROPERTY, house(price, stamp), paid(paid_paise=price * LAKH))["tax_paise"]) is taxed


def test_two_sellers_are_taxed_on_their_shares_and_the_limit_is_the_whole_property():
    """The proviso to sub-section (2): the consideration is the aggregate paid by all the buyers to all the sellers."""
    got = prepare(rule.PROPERTY, house(60, 60), paid(paid_paise=36 * LAKH, share_bps=6000), paid(name="Ravi", paid_paise=24 * LAKH, share_bps=4000))
    assert [p["tax_paise"] for p in got["payees"]] == [36_000 * 100, 24_000 * 100]


def test_a_buyer_deducts_on_the_clients_share_alone():
    got = prepare(rule.PROPERTY, house(80, 100, client_share_bps=5000), paid(paid_paise=40 * LAKH))
    assert got["tax_paise"] == 50_000 * 100
    assert any("Each buyer" in n for n in got["notes"])


def test_agricultural_land_bears_nothing():
    assert prepare(rule.PROPERTY, house(90, 90, property_type="agricultural"), paid(paid_paise=90 * LAKH))["tax_paise"] == 0


def test_a_company_buying_property_files_it_too():
    """Section 194-IA(1) says "any person, being a transferee"."""
    assert prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH), entity="Private Limited")["refused"] is None


def test_a_higher_stamp_value_across_instalments_is_the_cas_choice():
    """The section takes the higher of the sum and the stamp value at each payment and does not say how the second falls across instalments."""
    asked = prepare(rule.PROPERTY, house(80, 100, mode="first"), paid(paid_paise=20 * LAKH))
    assert asked["tax_paise"] is None and "Choose one" in asked["asks"][0]
    assert [w["tax_paise"] for w in asked["payees"][0]["ways"]] == [20_000 * 100, 25_000 * 100]
    assert prepare(rule.PROPERTY, house(80, 100, mode="first", stamp_method="at_the_last"), paid(paid_paise=20 * LAKH))["tax_paise"] == 20_000 * 100
    assert prepare(rule.PROPERTY, house(80, 100, mode="first", stamp_method="in_proportion"), paid(paid_paise=20 * LAKH))["tax_paise"] == 25_000 * 100


@pytest.mark.parametrize("method, before", [("at_the_last", 60_000), ("in_proportion", 75_000)])
def test_either_way_the_instalments_come_to_one_per_cent_of_the_stamp_value(method, before):
    last = prepare(rule.PROPERTY, house(80, 100, mode="last", stamp_method=method), paid(paid_paise=20 * LAKH, previous_paise=60 * LAKH))
    assert before * 100 + last["tax_paise"] == 1_00_000 * 100


def test_an_instalment_is_taxed_on_what_is_paid_where_the_stamp_value_is_not_higher():
    assert prepare(rule.PROPERTY, house(80, 70, mode="subsequent"), paid(paid_paise=20 * LAKH, previous_paise=20 * LAKH))["tax_paise"] == 20_000 * 100


# ── rent: section 194-IB; Sl. No. 2(i) ────────────────────────────────

def flat(month, year=None, **more):
    return {"over_the_limit": False, "year_rent_paise": (year or month * 12) * 100, "highest_month_rent_paise": month * 100, "last_month_rent_paise": month * 100, **more}


@pytest.mark.parametrize("on, bps", [(date(2024, 9, 30), 500), (date(2024, 10, 1), 200), (date(2026, 12, 1), 200)])
def test_rent_bears_five_per_cent_to_30_september_2024_and_two_from_then(on, bps):
    got = prepare(rule.RENT, flat(60_000), paid(), on=on)
    assert got["payees"][0]["rate_bps"] == bps and got["tax_paise"] == 60_000 * 12 * bps // 100


def test_rent_of_exactly_fifty_thousand_a_month_bears_nothing():
    assert prepare(rule.RENT, flat(50_000), paid())["tax_paise"] == 0
    assert prepare(rule.RENT, flat(50_001), paid())["tax_paise"] > 0


def test_a_landlord_with_no_pan_is_never_taxed_more_than_the_last_months_rent():
    """Section 194-IB(4); section 397(2)(e). 20% of 7,20,000 is 1,44,000 and the last month's rent is 60,000."""
    got = prepare(rule.RENT, flat(60_000), paid(pan_state="missing", pan=None))
    assert got["tax_paise"] == 60_000 * 100 and "397(2)(e)" in got["payees"][0]["why"]


def test_who_the_tenant_is_has_to_be_said():
    facts = flat(60_000)
    facts.pop("over_the_limit")
    assert any("in the year before" in a for a in prepare(rule.RENT, facts, paid())["asks"])
    assert prepare(rule.RENT, flat(60_000, over_the_limit=True), paid())["refused"]
    assert "Only an individual or a HUF" in prepare(rule.RENT, flat(60_000), paid(), entity="Private Limited")["refused"]


# ── contractor, broker, professional: section 194M; Sl. No. 6(ii) ─────────────────

def test_nothing_until_the_years_payments_pass_fifty_lakh_and_then_the_whole():
    said = {"must_deduct_otherwise": False}
    assert prepare(rule.CONTRACT, said, paid(paid_paise=25 * LAKH, earlier_paise=25 * LAKH))["tax_paise"] == 0
    assert prepare(rule.CONTRACT, said, paid(paid_paise=26 * LAKH, earlier_paise=25 * LAKH))["tax_paise"] == 51 * LAKH * 2 // 100
    assert prepare(rule.CONTRACT, said, paid(paid_paise=26 * LAKH, earlier_paise=25 * LAKH, earlier_taxed_paise=25 * LAKH))["tax_paise"] == 26 * LAKH * 2 // 100


def test_a_payer_who_must_deduct_under_the_ordinary_sections_is_sent_there():
    assert "Deductions tab" in prepare(rule.CONTRACT, {"must_deduct_otherwise": True}, paid(paid_paise=60 * LAKH))["refused"]


# ── virtual digital asset: section 194S; Sl. No. 8(vi) with section 393(4) [12.C(a)] ────────

def test_an_asset_bears_one_per_cent_once_the_years_price_passes_fifty_thousand():
    said = {"over_the_limit": False}
    assert prepare(rule.ASSET, said, paid(cash_paise=50_000 * 100))["tax_paise"] == 0
    assert prepare(rule.ASSET, said, paid(cash_paise=10_000 * 100, exchange_paise=40_001 * 100))["tax_paise"] == 50_001
    assert "1 July 2022" in prepare(rule.ASSET, said, paid(cash_paise=60_000 * 100), on=date(2022, 6, 30))["refused"]


# ── a seller who is a non-resident: section 393(2) [Sl. No. 17], Schedule E ─────────────

def test_a_non_residents_property_takes_the_rate_the_ca_types_and_begins_on_1_october_2026():
    assert "Before 1 October 2026" in prepare(rule.PROPERTY_NON_RESIDENT, house(80, 80), paid(paid_paise=80 * LAKH, rate_bps=1495), on=date(2026, 9, 30))["refused"]
    on = date(2026, 10, 5)
    assert "Type the rate" in prepare(rule.PROPERTY_NON_RESIDENT, house(80, 80), paid(paid_paise=80 * LAKH), on=on)["asks"][0]
    got = prepare(rule.PROPERTY_NON_RESIDENT, house(80, 80), paid(paid_paise=80 * LAKH, taxable_paise=20 * LAKH, rate_bps=1495), on=on)
    assert got["tax_paise"] == 20 * LAKH * 1495 // 10_000 and got["schedule"] == "Schedule E"


# ── the rate, the Act, the days ─────────────────────────────────────

@pytest.mark.parametrize("state", ["missing", "inoperative"])
def test_no_working_pan_is_twenty_per_cent_and_outranks_a_certificate(state):
    got = prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH, pan_state=state, certificate_no="C1", certificate_rate_bps=50))
    assert got["payees"][0]["rate_bps"] == 2000


def test_a_certificate_lowers_a_contract_of_the_old_act_and_not_a_property():
    """Section 197(1) names section 194M and neither 194-IA nor 194-IB; section 395(1) of the 2025 Act names none and reaches all."""
    old, new = date(2025, 6, 1), date(2026, 6, 1)
    cert = {"certificate_no": "C1", "certificate_rate_bps": 50}
    assert prepare(rule.CONTRACT, {"must_deduct_otherwise": False}, paid(paid_paise=60 * LAKH, **cert), on=old)["payees"][0]["rate_bps"] == 50
    refused = prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH, **cert), on=old)
    assert refused["payees"][0]["rate_bps"] == 100 and "does not reach" in refused["asks"][0]
    assert prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH, **cert), on=new)["payees"][0]["rate_bps"] == 50


def test_the_day_of_the_payment_decides_the_form():
    """The Department's questions on TDS compliance, Q9: an event to 31 March 2026 stays on the old Act's form."""
    before = prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH), on=date(2026, 3, 31))
    after = prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH), on=date(2026, 4, 1))
    assert (before["form"], before["certificate"]["form"], before["schedule"]) == ("Form 26QB", "Form 16B", None)
    assert (after["form"], after["certificate"]["form"], after["schedule"]) == ("Form 141", "Form 132", "Schedule B")
    assert "section 194-IA" == before["section"] and "3(i)" in after["section"]


@pytest.mark.parametrize("deducted, due", [(date(2026, 8, 1), date(2026, 9, 30)), (date(2027, 1, 31), date(2027, 3, 2)), (date(2028, 1, 5), date(2028, 3, 1)),
                                           (date(2026, 3, 31), date(2026, 4, 30)), (date(2027, 2, 10), date(2027, 3, 30))])
def test_the_statement_is_due_thirty_days_after_the_month_ends(deducted, due):
    assert ce.tds_challan_statement_due_date(deducted) == due


def test_the_certificate_is_due_fifteen_days_after_the_statement_is():
    assert prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH))["certificate"]["due_date"] == "2026-10-15"


def test_a_payment_before_april_2022_is_refused_in_words():
    assert "1 April 2022" in prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH), on=date(2022, 3, 31))["refused"]


# ── being late ─────────────────────────────────────────────────

def test_paying_in_time_costs_nothing():
    late = prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH), paid_on=date(2026, 9, 30), filed_on=date(2026, 9, 30))["late"]
    assert late["parts"] == [] and late["interest_paise"] == late["fee_paise"] == 0


def test_one_day_late_costs_three_months_of_interest_and_a_days_fee():
    """Deducted 15 August, due 30 September, paid 1 October: August, September and October at 1.5% (section 398(3)), and Rs 200 (section 427)."""
    late = prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH), paid_on=date(2026, 10, 1), filed_on=date(2026, 10, 1))["late"]
    assert late["interest_paise"] == 80_000 * 100 * 3 * 15 // 1000 and late["fee_paise"] == 200 * 100


def test_deducting_late_costs_one_per_cent_a_month_first():
    late = prepare(rule.PROPERTY, house(80, 80), paid(paid_paise=80 * LAKH), deducted_on=date(2026, 9, 10), paid_on=date(2026, 10, 30), filed_on=date(2026, 10, 30))["late"]
    assert [p["what"] for p in late["parts"]] == ["Deducted late"] and late["interest_paise"] == 80_000 * 100 * 2 // 100


def test_the_fee_never_passes_the_tax():
    late = prepare(rule.PROPERTY, house(50, 50), paid(paid_paise=50 * LAKH), on=date(2024, 4, 10), paid_on=date(2024, 5, 30), filed_on=date(2026, 12, 1))["late"]
    assert late["fee_paise"] == 50_000 * 100


# ── the boxes ──────────────────────────────────────────────────

def _boxes(kind, facts, *payees, on=ON):
    return form.boxes(kind=kind, facts=facts, payees=payees, prepared=prepare(kind, facts, *payees, on=on), client={"name": "Meera Shah", "pan": "ABCPS1234L"}, event_on=on, deducted_on=on)


def test_the_boxes_carry_the_forms_own_numbers_and_an_empty_one_stays_empty():
    parts = _boxes(rule.PROPERTY, house(80, 90), paid(paid_paise=80 * LAKH))
    rows = {(r["number"], r["label"]): r["value"] for p in parts for r in p["rows"]}
    assert rows[("7(G)", "Amount on which tax is liable to be deducted")] == "₹90,00,000.00"
    assert rows[("7(H)", "Amount of tax deducted at source")] == "₹90,000.00"
    assert rows[("2", "Date of agreement")] is None
    assert parts[-1]["title"].startswith("Part C")


def test_a_form_nobody_read_is_given_no_numbers():
    assert {r["number"] for p in _boxes(rule.PROPERTY, house(80, 90), paid(paid_paise=80 * LAKH), on=date(2026, 3, 1)) for r in p["rows"]} == {None}


@pytest.mark.parametrize("kind, facts, person", [
    (rule.RENT, flat(60_000), {}), (rule.CONTRACT, {"must_deduct_otherwise": False}, {"paid_paise": 60 * LAKH}),
    (rule.ASSET, {"over_the_limit": False}, {"cash_paise": 60_000 * 100}), (rule.PROPERTY_NON_RESIDENT, house(80, 80), {"paid_paise": 80 * LAKH, "rate_bps": 1300, "status_code": "02"})])
def test_every_kind_has_its_schedule(kind, facts, person):
    titles = [p["title"] for p in _boxes(kind, facts, paid(**person), on=date(2026, 11, 2))]
    assert any(t.startswith(rule.KINDS[kind].schedule) for t in titles)


# ── companies apart from others ─────────────────────────────────────

@pytest.mark.parametrize("on, pans, asked", [
    (date(2026, 8, 15), ("ABCCS1234K", "ABCPR1234K"), True), (date(2026, 8, 15), ("ABCCS1234K", "ABCCT1234K"), False), (date(2026, 8, 15), ("ABCPR1234K", "ABCFT1234K"), False),
    (date(2026, 8, 15), ("ABCCS1234K", None), False), (date(2026, 3, 15), ("ABCCS1234K", "ABCPR1234K"), False)])
def test_form_141_takes_companies_and_others_on_separate_forms(on, pans, asked):
    people = [paid(name=n, pan=p, pan_state="valid" if p else "missing", share_bps=5000, paid_paise=40 * LAKH) for n, p in zip(("Shreyas Ltd", "Asha Rao"), pans, strict=True)]
    said = prepare(rule.PROPERTY, house(80, 80), *people, on=on)
    assert any("separate forms (its note 4)" in a and "Shreyas Ltd" in a for a in said["asks"]) is asked


# ── what a person may type ─────────────────────────────────────────

def _typed(**more):
    base = {"kind": "property", "event_on": "2026-08-15", "facts": {"consideration_paise": 1, "stamp_value_paise": 1}, "payees": [{"name": "A", "pan_state": "missing", "paid_paise": 1}]}
    return ChallanStatementIn(statement={**base, **more})


@pytest.mark.parametrize("change, words", [
    ({"payees": [{"name": "A", "pan_state": "missing", "paid_paise": 1, "share_bps": 5000}]}, "come to 50%"),
    ({"facts": {"client_share_bps": 5000}}, "come to 50%"),
    ({"payees": [{"name": "A", "pan_state": "valid", "paid_paise": 1}]}, "Type A's PAN"),
    ({"payees": [{"name": "A", "pan_state": "valid", "pan": "ABCDE12345", "paid_paise": 1}]}, "PAN"),
    ({"deducted_on": "2026-08-14"}, "before that day"),
    ({"payees": [{"name": "A", "pan_state": "missing", "paid_paise": 1, "previous_paise": 5}]}, "no earlier instalments"),
])
def test_what_cannot_be_is_refused_in_words(change, words):
    with pytest.raises(ValidationError, match=words):
        _typed(**change)


def test_a_blank_is_nothing_said():
    assert _typed(facts={"property_address": "  "}).statement.facts.property_address is None
