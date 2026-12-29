"""CGST Rule 42: the common credit on inputs and input services attributable to exempt supplies and non-business use (POST-B-093).

Read from the CGST Rules as consolidated to 26-12-2022 (`docs/compliance/sources/gst-notifications/`). Held here:
  * C1 = T - (T1 + T2 + T3), C2 = C1 - T4, D1 = (E/F) x C2, D2 = 5% of C2 only where common inputs are partly non-business,
    C3 = C2 - (D1 + D2), and the reversal is D1 + D2, head by head (42(1)(l));
  * a worked example, by hand from the rule's formulas;
  * T1 to T4 are taken as declared (42(1)(g)) and refused when they cannot be parts of T; F of nil is refused and says what the
    second proviso to 42(1)(i) asks for; E above F is refused;
  * the annual true-up (42(2)): a further reversal and the credit back are each head's difference, and the section 50(1) interest runs
    from 1 April of the next year to the payment;
  * the two routes: E and F from the books unless sent (both or neither), refusals in words, nothing written.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException

from domain.gst import late_filing, rule_42
from domain.gst.rule_42 import Declared


def _all(d: Declared) -> dict:
    return {"igst": d, "cgst": Declared(t=0), "sgst": Declared(t=0)}


def test_a_worked_example_by_hand():
    # T 1,00,000; T1 5,000; T2 10,000; T3 5,000 -> C1 80,000; T4 30,000 -> C2 50,000; E/F = 2,00,000 / 10,00,000 = 1/5 -> D1 10,000;
    # partly non-business -> D2 = 5% of 50,000 = 2,500; C3 = 50,000 - 12,500 = 37,500; the reversal is 12,500 (rupees, in paise below).
    w = rule_42.compute(_all(Declared(t=1_00_000_00, t1=5_000_00, t2=10_000_00, t3=5_000_00, t4=30_000_00)),
                        exempt_paise=2_00_000_00, total_turnover_paise=10_00_000_00, non_business_common=True)
    h = w.heads["igst"]
    assert (h.c1, h.c2, h.d1, h.d2, h.c3, h.reversal) == (80_000_00, 50_000_00, 10_000_00, 2_500_00, 37_500_00, 12_500_00)
    assert w.reversal_total_paise == 12_500_00


def test_d2_applies_only_where_common_inputs_are_partly_non_business():
    w = rule_42.compute(_all(Declared(t=1_000_00, t4=0)), exempt_paise=0, total_turnover_paise=1_000_00, non_business_common=False)
    assert (w.heads["igst"].d1, w.heads["igst"].d2, w.heads["igst"].reversal) == (0, 0, 0)


def test_each_head_is_worked_separately():
    w = rule_42.compute({"igst": Declared(t=100_00), "cgst": Declared(t=300_00), "sgst": Declared(t=300_00)},
                        exempt_paise=1, total_turnover_paise=2, non_business_common=False)
    assert {k: v.d1 for k, v in w.heads.items()} == {"igst": 50_00, "cgst": 150_00, "sgst": 150_00}


def test_rounding_is_to_the_paisa_half_up():
    w = rule_42.compute(_all(Declared(t=1)), exempt_paise=1, total_turnover_paise=2, non_business_common=False)
    assert w.heads["igst"].d1 == 1, "half a paisa rounds up"


@pytest.mark.parametrize("d,words", [
    (Declared(t=100, t1=50, t2=40, t3=20), "T1 + T2 + T3 is more than T"),
    (Declared(t=100, t1=50, t4=60), "T4 is more than C1"),
    (Declared(t=-1), "negative"),
])
def test_declared_figures_that_cannot_be_parts_of_t_are_refused(d, words):
    with pytest.raises(rule_42.Rule42Error) as e:
        rule_42.compute(_all(d), exempt_paise=0, total_turnover_paise=1, non_business_common=False)
    assert words in str(e.value)


def test_no_turnover_is_refused_and_names_the_proviso():
    with pytest.raises(rule_42.Rule42Error) as e:
        rule_42.compute(_all(Declared(t=100)), exempt_paise=0, total_turnover_paise=0, non_business_common=False)
    assert "second proviso to Rule 42(1)(i)" in str(e.value) and "last tax period" in str(e.value)
    with pytest.raises(rule_42.Rule42Error):
        rule_42.compute(_all(Declared(t=100)), exempt_paise=5, total_turnover_paise=4, non_business_common=False)


def test_the_true_up_is_each_heads_difference_and_interest_runs_from_1_april():
    final = rule_42.compute(_all(Declared(t=12_00_000_00)), exempt_paise=1, total_turnover_paise=4, non_business_common=False)
    out = rule_42.true_up(final, {"igst": 2_00_000_00, "cgst": 0, "sgst": 0})
    assert (out["igst"].final_paise, out["igst"].further_reversal_paise, out["igst"].credit_back_paise) == (3_00_000_00, 1_00_000_00, 0)
    back = rule_42.true_up(final, {"igst": 3_50_000_00})
    assert (back["igst"].further_reversal_paise, back["igst"].credit_back_paise) == (0, 50_000_00)
    charge = late_filing.interest_on_rule_42_true_up(further_reversal_paise=1_00_000_00, financial_year_end=date(2026, 3, 31),
                                                    paid_on=date(2026, 4, 30))
    assert charge.days == 30 and charge.rate_bps == 1800 and charge.interest_paise == 1_47_946  # 1,00,000 x 18% x 30/365, rounded up
    assert "1 April of the next financial year" in charge.basis


def test_the_caveats_say_what_is_not_modelled():
    w = rule_42.compute(_all(Declared(t=1)), exempt_paise=0, total_turnover_paise=1, non_business_common=False)
    assert any("real-estate" in c for c in w.caveats)
    assert not any("by hand" in c for c in w.caveats), "what the Explanation takes out is recorded and taken out since POST-B-111"


# ── the routes ───────────────────────────────────────────────────────────────

CALLER = {"id": "u1", "firm_id": "F1", "role": "Partner", "auth_user_id": "a1", "email": "p@firm.test"}


def _declared():
    from models.gst_rule_42 import Rule42Declared, Rule42Head
    return Rule42Declared(igst=Rule42Head(t=1_00_000_00, t4=50_000_00), cgst=Rule42Head(t=0), sgst=Rule42Head(t=0))


def test_the_period_route_takes_e_and_f_when_sent_and_refuses_one_alone(monkeypatch):
    import routers.gst_workspace as gw
    from models.gst_rule_42 import Rule42PeriodIn
    monkeypatch.setattr(gw, "assert_client_access", lambda *a, **k: None)
    out = gw.rule42_inputs(Rule42PeriodIn(client_id="C1", period="062026", declared=_declared(), non_business_common=False,
                                          exempt_turnover_paise=1, total_turnover_paise=4), CALLER)
    assert out["success"] and out["data"]["heads"]["igst"]["d1"] == 12_500_00 and out["data"]["turnover_source"] == "supplied"
    with pytest.raises(HTTPException) as e:
        gw.rule42_inputs(Rule42PeriodIn(client_id="C1", period="062026", declared=_declared(), non_business_common=False,
                                        exempt_turnover_paise=1), CALLER)
    assert e.value.status_code == 422 and "both" in e.value.detail


def test_the_period_route_reads_e_and_f_from_the_books(monkeypatch):
    import routers.gst_workspace as gw
    from models.gst_rule_42 import Rule42PeriodIn
    from services import gst_return_service
    monkeypatch.setattr(gw, "assert_client_access", lambda *a, **k: None)
    monkeypatch.setattr(gw, "_USE_MOCK", False)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: object())
    monkeypatch.setattr("services.gst_exempt_turnover_service.recorded", lambda *_a: {})
    monkeypatch.setattr(gst_return_service, "outward_turnover", lambda *a, **k: {"exempt_paise": 1, "total_paise": 2})
    out = gw.rule42_inputs(Rule42PeriodIn(client_id="C1", period="062026", declared=_declared(), non_business_common=False), CALLER)
    assert out["data"]["turnover_source"] == "books" and out["data"]["heads"]["igst"]["d1"] == 25_000_00


def test_how_the_books_measured_f_is_said_on_the_answer(monkeypatch):
    """POST-A-055: F counts the client's own outward reverse-charge supplies,
    and the turnover working says so. The Rule 42 answer carries that sentence
    as the Rule 43 one does, so a fraction the CA reads is never measured in a
    way it does not state."""
    import routers.gst_workspace as gw
    from models.gst_rule_42 import Rule42PeriodIn
    from services import gst_return_service
    monkeypatch.setattr(gw, "assert_client_access", lambda *a, **k: None)
    monkeypatch.setattr(gw, "_USE_MOCK", False)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: object())
    monkeypatch.setattr("services.gst_exempt_turnover_service.recorded", lambda *_a: {})
    monkeypatch.setattr(gst_return_service, "outward_turnover", lambda *a, **k: {
        "exempt_paise": 1, "total_paise": 2, "caveats": ["the turnover sentence"]})
    out = gw.rule42_inputs(Rule42PeriodIn(client_id="C1", period="062026", declared=_declared(), non_business_common=False), CALLER)
    assert "the turnover sentence" in out["data"]["caveats"]


def test_the_year_route_says_the_further_reversal_the_interest_and_the_return(monkeypatch):
    import routers.gst_workspace as gw
    from models.gst_rule_42 import Rule42YearIn
    monkeypatch.setattr(gw, "assert_client_access", lambda *a, **k: None)
    out = gw.rule42_true_up(Rule42YearIn(client_id="C1", financial_year="2025-26", declared=_declared(), non_business_common=False,
                                         reversed_igst_paise=10_000_00, reversed_cgst_paise=0, reversed_sgst_paise=0,
                                         exempt_turnover_paise=1, total_turnover_paise=4, paid_on="2026-04-30"), CALLER)
    data = out["data"]
    assert data["further_reversal_paise"] == 2_500_00 and data["credit_back_paise"] == 0
    assert data["interest"]["days"] == 30 and data["by_return"] == "the return for September 2026"
