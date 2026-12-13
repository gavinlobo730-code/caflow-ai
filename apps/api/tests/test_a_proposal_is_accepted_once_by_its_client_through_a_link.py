"""POST-A-201 (first slice): a proposal goes to the client as a link, and the client reads it and accepts or declines it ONCE.

  * the link is made by staff and shown once; the server keeps only its hash, and a new link stops the earlier one working;
  * the public page shows the proposal and nothing internal, and notes the first open;
  * acceptance needs the name typed and the explicit consent, keeps who, when, from where and in what browser, and happens once;
  * a declined, accepted or expired proposal cannot be answered again, and an answered one gets no new link;
  * a token in the stored form, or one too short, opens nothing;
  * a proposal "valid for 30 days" is valid until the Indian day thirty days on, worked out by the server.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from domain.engagement import sign_token as token_form

_USER = {"auth_user_id": "u-partner", "id": "u-partner", "firm_id": "firm-1", "email": "p@test.example", "role": "Partner"}


@pytest.fixture
def client(monkeypatch):
    from main import app
    from core.auth import get_current_user
    import routers.lifecycle as lc
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.test")
    monkeypatch.setattr(lc, "_db", lambda: None)
    import core.db_provider as dbp
    monkeypatch.setattr(dbp, "service_db_or_none", lambda: None)
    saved = list(lc._MOCK_PROPOSALS)
    lc._MOCK_PROPOSALS.clear()
    app.dependency_overrides[get_current_user] = lambda: _USER
    try:
        yield TestClient(app), lc
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        lc._MOCK_PROPOSALS[:] = saved


def _new(client, **extra):
    body = {"title": "Statutory audit FY 2026-27", "description": "Audit of the books and the report.",
            "total_value_paise": 15000000, **extra}
    r = client.post("/api/lifecycle/proposals", json=body)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _token_of(link: str) -> str:
    return link.split("?t=", 1)[1]


def test_the_link_is_shown_once_kept_as_a_hash_and_a_new_one_stops_the_old(client):
    c, lc = client
    p = _new(c)
    first = c.post(f"/api/lifecycle/proposals/{p['id']}/link").json()["data"]
    assert first["status"] == "Sent" and first["link"].startswith("https://app.example.test/proposal/?t=")
    t1 = _token_of(first["link"])
    row = next(x for x in lc._MOCK_PROPOSALS if x["id"] == p["id"])
    assert row["sign_token"] == token_form.stored_form(t1) and t1 not in str(row)
    assert c.get(f"/api/public/proposals/{t1}").status_code == 200
    second = c.post(f"/api/lifecycle/proposals/{p['id']}/link").json()["data"]
    t2 = _token_of(second["link"])
    assert c.get(f"/api/public/proposals/{t1}").status_code == 404
    assert c.get(f"/api/public/proposals/{t2}").status_code == 200


def test_the_public_page_shows_the_proposal_and_nothing_internal(client):
    c, lc = client
    p = _new(c)
    t = _token_of(c.post(f"/api/lifecycle/proposals/{p['id']}/link").json()["data"]["link"])
    view = c.get(f"/api/public/proposals/{t}").json()["data"]
    assert view["title"] == "Statutory audit FY 2026-27" and view["fee_paise"] == 15000000 and view["status"] == "Sent"
    assert not {"id", "firm_id", "sign_token", "accepted_ip", "lead_id", "client_id"} & set(view)
    assert next(x for x in lc._MOCK_PROPOSALS if x["id"] == p["id"])["viewed_at"]


def test_acceptance_needs_the_name_and_the_consent_and_happens_once(client):
    c, lc = client
    p = _new(c)
    t = _token_of(c.post(f"/api/lifecycle/proposals/{p['id']}/link").json()["data"]["link"])
    assert c.post(f"/api/public/proposals/{t}/accept", json={"name": "", "consent": True}).status_code == 422
    assert c.post(f"/api/public/proposals/{t}/accept", json={"name": "Meera Shah", "consent": False}).status_code == 422
    ok = c.post(f"/api/public/proposals/{t}/accept", json={"name": "Meera Shah", "consent": True}, headers={"user-agent": "Phone"})
    assert ok.status_code == 200 and ok.json()["data"]["status"] == "Accepted"
    row = next(x for x in lc._MOCK_PROPOSALS if x["id"] == p["id"])
    assert row["accepted_by_name"] == "Meera Shah" and row["accepted_at"] and row["accepted_user_agent"] == "Phone"
    assert c.post(f"/api/public/proposals/{t}/accept", json={"name": "Meera Shah", "consent": True}).status_code == 409
    assert c.post(f"/api/public/proposals/{t}/decline", json={}).status_code == 409
    assert c.post(f"/api/lifecycle/proposals/{p['id']}/link").status_code == 409


def test_a_declined_proposal_keeps_its_reason_and_cannot_be_accepted(client):
    c, lc = client
    p = _new(c)
    t = _token_of(c.post(f"/api/lifecycle/proposals/{p['id']}/link").json()["data"]["link"])
    assert c.post(f"/api/public/proposals/{t}/decline", json={"reason": "Fee too high"}).json()["data"]["status"] == "Rejected"
    assert next(x for x in lc._MOCK_PROPOSALS if x["id"] == p["id"])["rejected_reason"] == "Fee too high"
    assert c.post(f"/api/public/proposals/{t}/accept", json={"name": "M", "consent": True}).status_code == 409


def test_a_proposal_past_its_validity_cannot_be_answered(client):
    from core.ist_clock import ist_today
    c, lc = client
    p = _new(c, valid_until=(ist_today() - timedelta(days=1)).isoformat())
    t = _token_of(c.post(f"/api/lifecycle/proposals/{p['id']}/link").json()["data"]["link"])
    assert c.get(f"/api/public/proposals/{t}").json()["data"]["expired"] is True
    assert c.post(f"/api/public/proposals/{t}/accept", json={"name": "M", "consent": True}).status_code == 410


def test_a_stored_form_or_a_short_token_opens_nothing(client):
    c, lc = client
    p = _new(c)
    t = _token_of(c.post(f"/api/lifecycle/proposals/{p['id']}/link").json()["data"]["link"])
    assert c.get(f"/api/public/proposals/{token_form.stored_form(t)}").status_code == 404
    assert c.get("/api/public/proposals/short").status_code == 404


def test_valid_for_days_is_worked_out_by_the_server_as_the_indian_day(client):
    from core.ist_clock import ist_today
    c, _lc = client
    p = _new(c, valid_days=30)
    assert p["valid_until"] == (ist_today() + timedelta(days=30)).isoformat()


def test_the_clients_answer_goes_into_the_firms_audit_log(client, monkeypatch):
    """An acceptance and a decline through the link each leave an audit event naming the proposal, its new status and the channel,
    as the engagement letter's signing does; nobody signed in made either, so no auth id is claimed."""
    import services.audit_service as audit
    seen: list[dict] = []
    monkeypatch.setattr(audit, "log_event", lambda *a, **k: seen.append({"args": a, **k}))
    c, _lc = client
    first, second = _new(c), _new(c)
    t1 = _token_of(c.post(f"/api/lifecycle/proposals/{first['id']}/link").json()["data"]["link"])
    t2 = _token_of(c.post(f"/api/lifecycle/proposals/{second['id']}/link").json()["data"]["link"])
    seen.clear()
    assert c.post(f"/api/public/proposals/{t1}/accept", json={"name": "Meera Shah", "consent": True}).status_code == 200
    assert c.post(f"/api/public/proposals/{t2}/decline", json={"reason": "Fee too high"}).status_code == 200
    answers = [(e["args"][1], e["args"][2], e["new_data"]["status"], e["actor_id"], e["metadata"]["channel"]) for e in seen
               if e["args"][1] == "proposal"]
    assert answers == [("proposal", first["id"], "Accepted", None, "public_link"),
                       ("proposal", second["id"], "Rejected", None, "public_link")]
