"""What a firm publishes about a person's data rights, the one period the Rules set, and a request made on a portal (POST-B-261).

THE RULES UNDER TEST (DPDP Rules 2025, G.S.R. 846(E) of 13-11-2025, read 18-12-2026; in force 13-05-2027 by rule 1(4))
    * The firm's notice is its own words: the means of making a request and the details that identify the person (rule 14(1)), the
      contact who answers questions (rule 9), and a grievance period of one to ninety days (rule 14(3): "not exceeding ninety days").
      Only the firm's `admin` pair writes it.
    * A grievance received on or after 13-05-2027 may not be answered later than the ninetieth day after its receipt, and one recorded
      with no day takes the firm's published period, or the ninetieth day, saying which. Before that day, and for every other kind
      (access, correction, erasure, nomination carry no period in the Act or the Rules), the answer-by day is the firm's own or none.
    * Both portals show the firm's notice, or say it has published nothing. The client portal also takes a request, which lands in the
      firm's register, received today, against the person's company, at the address they sign in with, with the door it came through;
      who is asking comes from the principal alone, and the audit log is told the kind and the door, never the person's words.
    * The employee portal takes the same request with the same form (POST-A-760, the owner's decision of 19-12-2026): it lands in the
      firm's register against the EMPLOYER, and the employee is told who receives it, because they may think they are writing to their
      employer.
"""
from __future__ import annotations

import inspect
from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import routers.data_protection as D
import routers.portal_employee as PE
import routers.portal_self as PS
import services.data_rights_service as S
from core.permissions import can_user
from domain.dpdp import rights_notice as RN

FIRM = "00000000-0000-4000-8000-0000000026f1"
PARTNER = {"id": "00000000-0000-4000-8000-0000000026a1", "auth_user_id": "auth-p", "firm_id": FIRM, "role": "Partner",
           "email": "p@dp.in"}
CLIENT = "00000000-0000-4000-8000-0000000026c1"
PORTAL = {"portal": True, "client_id": CLIENT, "firm_id": FIRM, "portal_contact_id": "pc-1", "email": "owner@co.in",
          "name": "K. Owner", "role": "PortalClient"}
EMPLOYEE = {"portal": True, "employee": True, "employee_id": "e-1", "client_id": CLIENT, "firm_id": FIRM, "name": "S. Worker",
            "email": "worker@co.in", "auth_user_id": "auth-e", "role": "PortalEmployee"}
IN_FORCE = date(2027, 5, 13)
AFTER = date(2027, 6, 1)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for rows in D._MOCK.values():
        rows.clear()
    events = []
    monkeypatch.setattr(D, "log_event", lambda *a, **k: events.append((a, k)))
    monkeypatch.setattr(S, "log_event", lambda *a, **k: events.append((a, k)))
    monkeypatch.setattr(D, "assert_client_access", lambda user, cid, **k: None)
    yield events
    for rows in D._MOCK.values():
        rows.clear()


def _today(monkeypatch, day: date) -> None:
    monkeypatch.setattr(S, "ist_today", lambda: day)
    monkeypatch.setattr(PS, "ist_today", lambda: day)
    monkeypatch.setattr(PE, "ist_today", lambda: day)


def _publish(days: int = 30, **over) -> dict:
    body = dict(request_means="Write to privacy@firm.in, or use the form on your portal.",
                identifying_particulars="The email address you sign in with.", questions_contact="A. Partner, privacy@firm.in",
                grievance_days=days)
    body.update(over)
    return D.save_notice(D.NoticeIn(**body), current_user=PARTNER)["data"]


def _grievance(received: date, respond_by: date | None = None) -> dict:
    return D.record_request(D.RequestIn(kind="grievance", requester_name="R. Person", about="no answer to my access request",
                                        received_on=received, respond_by=respond_by), current_user=PARTNER)["data"]


# ── the notice ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_firm_publishes_its_own_words_and_a_grievance_period_of_one_to_ninety_days():
    empty = D.read_notice(current_user=PARTNER)["data"]
    assert empty["notice"] is None and empty["in_force_from"] == "2027-05-13" and empty["max_grievance_days"] == 90
    saved = _publish(45)["notice"]
    assert saved["grievance_days"] == 45 and saved["questions_contact"] == "A. Partner, privacy@firm.in"
    assert D.read_notice(current_user=PARTNER)["data"]["notice"]["request_means"].startswith("Write to privacy@firm.in")
    assert _publish(90)["notice"]["grievance_days"] == 90, "ninety is the limit, and allowed"
    for days in (0, 91):
        with pytest.raises(ValidationError):
            _publish(days)


@pytest.mark.parametrize("fields, words", [
    (dict(means=" ", particulars=None, contact="x", grievance_days=30), "Say how a person makes a request"),
    (dict(means="x", particulars=None, contact=" ", grievance_days=30), "rule 9"),
    (dict(means="x", particulars=None, contact="x", grievance_days=91), "may not exceed ninety days"),
    (dict(means="x", particulars=None, contact="x", grievance_days=True), "from 1 to 90"),
])
def test_a_notice_that_misses_what_the_rules_ask_is_refused_in_words(fields, words):
    assert words in RN.notice_problem(**fields)


def test_only_the_firms_admin_pair_reads_and_writes_the_notice():
    assert can_user(PARTNER, "firm", "admin") and not can_user({**PARTNER, "role": "Executive"}, "firm", "admin")
    for fn in (D.read_notice, D.save_notice):
        assert 'rbac("firm", "admin")' in inspect.getsource(fn), fn.__name__


# ── the one period the Rules set ────────────────────────────────────────────────────────────────────────────────────────

def test_a_grievance_received_once_the_rule_applies_is_answered_within_ninety_days(monkeypatch):
    _today(monkeypatch, AFTER + timedelta(days=5))
    with pytest.raises(HTTPException) as e:
        _grievance(AFTER, respond_by=AFTER + timedelta(days=91))
    assert e.value.status_code == 422 and "within ninety days" in e.value.detail and "30 Aug 2027" in e.value.detail
    made = _grievance(AFTER, respond_by=AFTER + timedelta(days=90))
    assert made["respond_by"] == (AFTER + timedelta(days=90)).isoformat() and made["respond_by_note"] is None


def test_a_grievance_given_no_day_takes_the_published_period_or_the_ninetieth_day_and_says_which(monkeypatch):
    _today(monkeypatch, AFTER)
    unpublished = _grievance(AFTER)
    assert unpublished["respond_by"] == "2027-08-30" and "published no period" in unpublished["respond_by_note"]
    _publish(30)
    published = _grievance(AFTER)
    assert published["respond_by"] == "2027-07-01" and "published period of 30 days" in published["respond_by_note"]


def test_before_the_rule_applies_and_for_every_other_kind_the_day_stays_the_firms(monkeypatch):
    _today(monkeypatch, AFTER)
    _publish(30)
    before = _grievance(IN_FORCE - timedelta(days=1))
    assert before["respond_by"] is None and before["respond_by_note"] is None
    late_by_choice = _grievance(IN_FORCE - timedelta(days=1), respond_by=IN_FORCE + timedelta(days=200))
    assert late_by_choice["respond_by"] == (IN_FORCE + timedelta(days=200)).isoformat(), "no rule binds it yet"
    for kind in ("access", "correction", "erasure", "nomination", "consent_withdrawn"):
        made = D.record_request(D.RequestIn(kind=kind, requester_name="R", about="x", received_on=AFTER), current_user=PARTNER)["data"]
        assert made["respond_by"] is None, kind
        far = D.record_request(D.RequestIn(kind=kind, requester_name="R", about="x", received_on=AFTER,
                                           respond_by=AFTER + timedelta(days=200)), current_user=PARTNER)["data"]
        assert far["respond_by"] == (AFTER + timedelta(days=200)).isoformat(), kind


def test_changing_a_grievances_day_past_ninety_is_refused(monkeypatch):
    _today(monkeypatch, AFTER)
    made = _grievance(AFTER)
    with pytest.raises(HTTPException) as e:
        D.change_request(made["id"], D.RequestChange(respond_by=AFTER + timedelta(days=95)), current_user=PARTNER)
    assert e.value.status_code == 422 and "within ninety days" in e.value.detail


# ── a request made on a portal ──────────────────────────────────────────────────────────────────────────────────────────

def test_a_portal_shows_the_firms_words_or_says_nothing_is_published(monkeypatch):
    _today(monkeypatch, AFTER)
    for view in (PS.portal_data_rights(portal=PORTAL)["data"], PE.employee_data_rights(employee=EMPLOYEE)["data"]):
        assert view["published"] is False and "has not yet published" in view["sentence"] and view["in_force"] is True
    _publish(21)
    for view in (PS.portal_data_rights(portal=PORTAL)["data"], PE.employee_data_rights(employee=EMPLOYEE)["data"]):
        assert view["published"] is True and view["grievance_days"] == 21 and "within 21 days" in view["sentence"]
        assert view["questions_contact"] == "A. Partner, privacy@firm.in"


def test_a_request_made_on_the_client_portal_lands_in_the_register_as_the_principal_with_its_door(monkeypatch, _fresh):
    _today(monkeypatch, AFTER)
    _publish(30)
    sent = PS.portal_data_request(PS.PortalDataRequestIn(kind="grievance", about="my ledger shows a wrong address"),
                                  portal=PORTAL)["data"]
    assert sent["received_on"] == AFTER.isoformat() and sent["respond_by"] == "2027-07-01" and sent["status"] == "open"
    rows = {r["id"]: r for r in D.list_requests(status=None, limit=50, offset=0, current_user=PARTNER)["data"]["rows"]}
    a = rows[sent["id"]]
    assert (a["raised_through"], a["client_id"], a["requester_contact"], a["requester_name"]) == (
        "client_portal", CLIENT, "owner@co.in", "K. Owner")
    assert a["created_by"] is None, "a portal person has no member row to be recorded as"
    told = [k["new_data"] for a_, k in _fresh if a_[3] == "portal_request"]
    assert told == [{"kind": "grievance", "door": "client_portal", "client_id": CLIENT}], "the person's words are never told"


def test_a_request_made_on_the_employee_portal_lands_against_the_employer_and_says_who_receives_it(monkeypatch, _fresh):
    _today(monkeypatch, AFTER)
    _publish(30)
    view = PE.employee_data_rights(employee=EMPLOYEE)["data"]
    assert "the firm that runs your employer's payroll" in view["goes_to"] and "your employer" in view["goes_to"]
    assert PS.portal_data_rights(portal=PORTAL)["data"]["goes_to"] is None, "a client writes to its own firm: nothing to explain"
    sent = PE.employee_data_request(PE.PortalDataRequestIn(kind="correction", about="my date of joining is wrong"), employee=EMPLOYEE)["data"]
    assert (sent["received_on"], sent["respond_by"], sent["status"]) == (AFTER.isoformat(), None, "open")
    rows = {r["id"]: r for r in D.list_requests(status=None, limit=50, offset=0, current_user=PARTNER)["data"]["rows"]}
    row = rows[sent["id"]]
    assert (row["raised_through"], row["client_id"], row["requester_contact"], row["requester_name"], row["created_by"]) == (
        "employee_portal", CLIENT, "worker@co.in", "S. Worker", None)
    told = [(k["new_data"], k["actor_id"]) for a_, k in _fresh if a_[3] == "portal_request"]
    assert told == [({"kind": "correction", "door": "employee_portal", "client_id": CLIENT}, "auth-e")], "the person's words are never told"


def test_both_portals_take_the_same_kinds_of_request():
    assert PE.PortalDataRequestIn is PS.PortalDataRequestIn
    assert "takes no request" not in RN.IN_FORCE_NOTE + RN.EMPLOYEE_FIDUCIARY_OPEN


def test_a_staff_recorded_request_is_the_firms_door(monkeypatch):
    _today(monkeypatch, AFTER)
    made = D.record_request(D.RequestIn(kind="access", requester_name="R", about="x", received_on=AFTER), current_user=PARTNER)
    row = D.list_requests(status=None, limit=50, offset=0, current_user=PARTNER)["data"]["rows"][0]
    assert row["id"] == made["data"]["id"] and row["raised_through"] == "firm"


def test_who_is_asking_is_never_a_parameter_and_a_request_speaks_the_registers_words():
    for route in (PS.portal_data_rights, PS.portal_data_request, PE.employee_data_rights, PE.employee_data_request):
        params = set(inspect.signature(route).parameters)
        assert not params & {"firm_id", "client_id", "employee_id", "contact_id"}, route.__name__
    with pytest.raises(ValidationError):
        PS.PortalDataRequestIn(kind="deletion", about="x")
    with pytest.raises(ValidationError):
        PS.PortalDataRequestIn(kind="access", about="")
