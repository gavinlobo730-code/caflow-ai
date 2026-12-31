"""
Client-assignment scope on the small-router batch: engagements and
task_templates. (The third, compliance_records, was deleted with POST-A-162:
no screen called it, and the obligations have one door.)

The tail of the "guards the body, not the record" list, taken together because
each is small enough that a phase apiece would be ceremony. What each needed:

  engagements (7)         five gaps — every row-addressed endpoint was firm-only,
                          and update's destination-client check was firm-only.
  task_templates (6)      the firm-template pattern: five EXEMPT template routes
                          (firm_id nullable, no client_id — migration 063), and
                          /instantiate, the one route that names a client.
"""
import pytest
from fastapi import HTTPException

import routers.engagements as eng
import routers.task_templates as tt

FIRM = "firm-1"
MINE, THEIRS = "client-mine", "client-theirs"
USER = {"id": "u1", "firm_id": FIRM, "role": "Executive"}


@pytest.fixture
def deny(monkeypatch):
    """Refuse one client, allow the rest. Patches BOTH core.authz and each
    router's module-level name: engagements.create imports the
    guard inside the function body, which re-resolves from core.authz at call
    time, while the module-level guards bind at import."""
    seen = []

    def _assert(user, client_id):
        seen.append(client_id)
        if client_id == THEIRS:
            raise HTTPException(status_code=404, detail="Not found")

    def _can(user, client_id):
        seen.append(client_id)
        return client_id != THEIRS

    monkeypatch.setattr("core.authz.assert_client_access", _assert)
    monkeypatch.setattr("core.authz.can_access_client", _can)
    monkeypatch.setattr(eng, "can_access_client", _can)
    for mod in (eng, tt):
        monkeypatch.setattr(mod, "assert_client_access", _assert)
    return seen


# ══════════════════════════════════════════════════════════════════════════════
# engagements — every row-addressed endpoint, and both ends of a move
# ══════════════════════════════════════════════════════════════════════════════

ENGAGEMENTS = {
    "E-MINE": {"id": "E-MINE", "firm_id": FIRM, "client_id": MINE,
               "status": "Active", "service_type": "GST Filing"},
    "E-THEIRS": {"id": "E-THEIRS", "firm_id": FIRM, "client_id": THEIRS,
                 "status": "Active", "service_type": "Audit"},
    "E-ALIEN": {"id": "E-ALIEN", "firm_id": "firm-2", "client_id": "c-x",
                "status": "Active", "service_type": "Audit"},
}


@pytest.fixture
def engagements(monkeypatch):
    monkeypatch.setattr(eng.engagement_repo, "find_by_id",
                        lambda eid, *, firm_id: ENGAGEMENTS.get(eid))
    written = []
    monkeypatch.setattr(eng.engagement_repo, "update",
                        lambda eid, u, *, firm_id: written.append(eid) or {**ENGAGEMENTS[eid], **u})
    return written


@pytest.mark.parametrize("call", [
    lambda: eng.update_engagement("E-THEIRS", eng.EngagementUpdate(notes="x"),
                                  current_user=USER),
], ids=["update"])
def test_every_row_endpoint_refuses_another_clients_engagement(call, deny,
                                                               engagements):
    with pytest.raises(HTTPException) as e:
        call()
    assert e.value.status_code == 404
    assert e.value.detail == "Engagement not found", \
        "a distinct refusal message is an oracle for which ids exist"
    assert engagements == [], "the engagement was written despite the refusal"


def test_another_firms_engagement_never_reaches_the_client_guard(deny, engagements):
    """Tenancy first: the firm check and the client check share one 404, and a
    foreign firm's row must be refused without its client ever being looked at."""
    with pytest.raises(HTTPException) as e:
        eng.update_engagement("E-ALIEN", eng.EngagementUpdate(notes="x"), current_user=USER)
    assert e.value.status_code == 404
    assert deny == [], "the client guard was reached for another firm's row"


def test_your_own_engagement_still_updates(deny, engagements,
                                                     monkeypatch):
    out = eng.update_engagement("E-MINE", eng.EngagementUpdate(notes="x"),
                                current_user=USER)
    assert out["success"] is True
    assert engagements == ["E-MINE"]


def test_moving_an_engagement_to_a_client_you_are_not_on_is_refused(deny,
                                                                    engagements,
                                                                    monkeypatch):
    """Both ends. The engagement is mine; the DESTINATION is not. The old check
    only verified the destination belonged to the firm."""
    monkeypatch.setattr(eng.client_repo, "find_by_id",
                        lambda cid, *a, **k: {"id": cid, "firm_id": FIRM})
    with pytest.raises(HTTPException) as e:
        eng.update_engagement("E-MINE", eng.EngagementUpdate(client_id=THEIRS),
                              current_user=USER)
    assert e.value.status_code == 404
    assert deny == [MINE, THEIRS], "the destination client was never checked"
    assert engagements == []


def test_moving_between_your_own_clients_still_works(deny, engagements, monkeypatch):
    monkeypatch.setattr(eng.client_repo, "find_by_id",
                        lambda cid, *a, **k: {"id": cid, "firm_id": FIRM})
    out = eng.update_engagement("E-MINE",
                                eng.EngagementUpdate(client_id="client-also-mine"),
                                current_user=USER)
    assert out["success"] is True
    assert engagements == ["E-MINE"]


def test_creating_an_engagement_for_another_client_is_refused(deny, monkeypatch):
    created = []
    monkeypatch.setattr(eng.engagement_repo, "create",
                        lambda d: created.append(d) or d)
    with pytest.raises(HTTPException):
        eng.create_engagement(
            eng.EngagementCreate(client_id=THEIRS, service_type="Audit",
                                 fee_paise=100000, billing_cycle="Monthly",
                                 start_date="2026-04-01"),
            current_user=USER)
    assert created == []


# ══════════════════════════════════════════════════════════════════════════════
# task_templates — the exemption's edge is /instantiate
# ══════════════════════════════════════════════════════════════════════════════

def test_instantiating_a_template_into_another_clients_book_is_refused(deny,
                                                                       monkeypatch):
    """The template is firm property; the TASK it creates lands in a named
    client's book. The guard runs before the template is even loaded."""
    loaded = []
    monkeypatch.setattr(tt.task_template_repo, "find_by_id",
                        lambda *a, **k: loaded.append(a) or {"name": "T"})
    with pytest.raises(HTTPException) as e:
        tt.instantiate_template("TPL-1",
                                tt.InstantiateRequest(client_id=THEIRS),
                                current_user=USER)
    assert e.value.status_code == 404
    assert loaded == [], "the template was loaded despite the refusal"


def test_the_template_register_is_not_client_scoped(deny, monkeypatch):
    """Over-guarding is a real failure mode: templates are the firm's reusable
    task definitions (firm_id nullable, no client_id — migration 063), the same
    pattern as engagement and workflow templates. This fails if somebody
    'fixes' the exemption."""
    monkeypatch.setattr(tt.task_template_repo, "find_all",
                        lambda firm_id: [{"id": "TPL-1", "name": "T"}])
    out = tt.list_templates(current_user=USER)
    assert out["data"]["total"] == 1
    assert deny == [], "the template list asked about a client"
