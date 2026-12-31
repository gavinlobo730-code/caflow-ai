"""A brought-forward loss records the amount assessed with the order that assessed it (POST-A-367 item (1), migration 856).

Form 3CD clause 32(a) column (7) asks "Amounts as assessed (give reference to relevant order)", and the ICAI Guidance Note on Tax Audit
(Revised 2023), para 62.1, quantifies each loss "as per return and assessment orders read with appellate orders" (cited by paragraph).
This pins the door that records it: the amount and the order go together or not at all; a negative amount, a missing order and an
over-long order are refused in words; an amount above the amount returned is kept and said; the audit entry is written before the
store; nothing the computation offers changes; a change landing underneath is refused; and the route asks the compute tier and the
loss's own client. Runs in mock mode; the table's own checks are test_856_..._pg.py.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from services import bf_loss_service as svc
from tests import stores

L = 1_00_000_00
FIRM = "F1"
CLIENT = "client-mine"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "a1", "email": "ca@example.in", "role": "Partner"}
ORDER = "s.143(3) order dated 12-03-2026"


@pytest.fixture()
def world(monkeypatch):
    stores.BROUGHT_FORWARD_LOSSES.clear()
    log = []
    monkeypatch.setattr(svc, "_write_audit_or_refuse", lambda **kw: log.append(("audit", kw)))
    real = svc.workspace.store_bf_loss_assessment

    def store(firm_id, loss_id, before, amount, ref):
        log.append(("store", loss_id))
        return real(firm_id, loss_id, before, amount, ref)

    monkeypatch.setattr(svc.workspace, "store_bf_loss_assessment", store)
    yield log
    stores.BROUGHT_FORWARD_LOSSES.clear()


def stored(**extra):
    stores.BROUGHT_FORWARD_LOSSES["L1"] = {"id": "L1", "firm_id": FIRM, "client_id": CLIENT, "loss_type": "business", "assessment_year": "2024-25",
                          "original_amount_paise": 10 * L, "utilized_amount_paise": 0, "remaining_amount_paise": 10 * L,
                          "utilisations": {}, "assessed_amount_paise": None, "assessment_order_reference": None, **extra}
    return stores.BROUGHT_FORWARD_LOSSES["L1"]


def test_an_amount_and_its_order_are_recorded_after_the_audit_entry_and_change_nothing_offered(world):
    stored()
    out = svc.record_assessment(USER, "L1", 8 * L, f"  {ORDER}  ", "assessment order received")
    assert [step for step, _ in world] == ["audit", "store"]
    audit = world[0][1]
    assert audit["change"] == "assessment_recorded" and audit["reason"] == "assessment order received"
    assert audit["requested"]["assessed_amount_paise"] == 8 * L and audit["requested"]["held_assessed_amount_paise"] is None
    row = stores.BROUGHT_FORWARD_LOSSES["L1"]
    assert (row["assessed_amount_paise"], row["assessment_order_reference"]) == (8 * L, ORDER)
    assert (row["utilized_amount_paise"], row["remaining_amount_paise"]) == (0, 10 * L), "an assessment moved what a year is offered"
    assert out["state"] == svc.WRITTEN and "still the loss as returned less what earlier years used" in out["message"]


@pytest.mark.parametrize("amount, order, fragment", [
    (8 * L, None, "together with the order that assessed it"),
    (8 * L, "   ", "together with the order that assessed it"),
    (None, ORDER, "together with the order that assessed it"),
    (-1, ORDER, "cannot be below nothing"),
    (8 * L, "x" * 201, "too long"),
])
def test_an_amount_without_its_order_and_the_other_refusals_write_nothing(world, amount, order, fragment):
    stored()
    with pytest.raises(svc.UseRefused) as seen:
        svc.record_assessment(USER, "L1", amount, order, "assessment order received")
    assert fragment in seen.value.sentence and seen.value.status == 422
    assert world == [] and stores.BROUGHT_FORWARD_LOSSES["L1"]["assessed_amount_paise"] is None


def test_a_reason_is_required(world):
    stored()
    with pytest.raises(svc.UseRefused) as seen:
        svc.record_assessment(USER, "L1", 8 * L, ORDER, "  ")
    assert "Say why" in seen.value.sentence and world == []


def test_an_amount_above_the_amount_returned_is_kept_and_said(world):
    stored()
    out = svc.record_assessment(USER, "L1", 12 * L, "ITAT order dated 01-06-2026", "appeal allowed")
    assert out["state"] == svc.WRITTEN and "is more than the ₹10,00,000.00 returned; check the order" in out["message"]


def test_clearing_takes_both_off_and_the_same_answer_twice_changes_nothing(world):
    stored(assessed_amount_paise=8 * L, assessment_order_reference=ORDER)
    same = svc.record_assessment(USER, "L1", 8 * L, ORDER, "checked")
    assert same["state"] == svc.UNCHANGED and world == []
    out = svc.record_assessment(USER, "L1", None, None, "entered against the wrong loss")
    assert out["state"] == svc.WRITTEN and world[0][1]["change"] == "assessment_cleared"
    assert (stores.BROUGHT_FORWARD_LOSSES["L1"]["assessed_amount_paise"], stores.BROUGHT_FORWARD_LOSSES["L1"]["assessment_order_reference"]) == (None, None)


def test_a_change_that_lands_underneath_is_refused(world, monkeypatch):
    """Another person records a different assessment between this request's read and its write: the write matches nothing and the
    answer says the record changed, rather than writing over theirs."""
    stored()

    def audit_then_someone_else_writes(**kw):
        world.append(("audit", kw))
        stores.BROUGHT_FORWARD_LOSSES["L1"].update(assessed_amount_paise=5 * L, assessment_order_reference="another order")

    monkeypatch.setattr(svc, "_write_audit_or_refuse", audit_then_someone_else_writes)
    with pytest.raises(svc.UseRefused) as seen:
        svc.record_assessment(USER, "L1", 8 * L, ORDER, "assessment order received")
    assert seen.value.status == 409 and "changed while this was being saved" in seen.value.sentence
    assert stores.BROUGHT_FORWARD_LOSSES["L1"]["assessment_order_reference"] == "another order"


@pytest.fixture()
def client(monkeypatch):
    import routers.itr_workspace as itr
    app = FastAPI()
    app.include_router(itr.router)
    app.dependency_overrides[get_current_user] = lambda: {**USER, "role": "Partner"}
    monkeypatch.setattr(itr, "_assert_bf_loss_scope", lambda user, loss_id: None)
    monkeypatch.setattr(svc, "_write_audit_or_refuse", lambda **kw: None)
    stores.BROUGHT_FORWARD_LOSSES.clear()
    yield TestClient(app)
    stores.BROUGHT_FORWARD_LOSSES.clear()


def test_the_route_records_and_refuses_in_words(client):
    stored()
    ok = client.post("/api/itr/bf-losses/L1/assessment", json={"assessed_amount_paise": 8 * L, "assessment_order_reference": ORDER,
                                                             "reason": "order received"})
    assert ok.status_code == 200 and ok.json()["data"]["assessed_amount_paise"] == 8 * L, ok.text
    refused = client.post("/api/itr/bf-losses/L1/assessment", json={"assessed_amount_paise": 8 * L, "reason": "order received"})
    assert refused.status_code == 422 and "together with the order" in refused.json()["detail"]
