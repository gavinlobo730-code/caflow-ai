"""An employee is told once, by a mail with no figure in it, that a released payslip is ready (POST-B-158, decided 1-12-2026).

    * Told: an employee who has signed in to the employee portal, has an address and has not opted out. Everybody else is named with
      why not, and gets nothing.
    * Once per release: pressing Send again, or a retry on another day, mails only who was missed. A run reopened and released again is
      a new release and is told again.
    * A mail that failed is shown as failed and is sent by the next press; an address the mail service has refused is said and left.
    * The mail names the EMPLOYER, answers to the employer, links to the portal and holds no figure.
    * The firm-wide switch governs it: off, nothing is sent, nothing is recorded and the screen says so.
    * The release sends in the background and never fails over a mail; a queued mail is asked about again before it goes.
    * The employee's own switch is a yes or a no about themselves, dated, and names nobody.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import BackgroundTasks, HTTPException
from pydantic import ValidationError

import routers.payroll as payroll
import routers.portal_employee as portal
import services.payslip_email_service as svc
from domain.payroll import payslip_email as rule
from models.payroll import EmployeePayslipEmailIn
from services import email_outbox_service as outbox
from services import email_service
from services import practice_mail_service as mail
from tests._schema_checked_db import SchemaCheckedDB

P = "00000000-0000-4000-8000-0000000158"
FIRM, CLIENT, RUN, DRAFT = f"{P}f1", f"{P}c1", f"{P}a1", f"{P}a2"
ASHA, BALU, CHITRA, DEV, ESHA = (f"{P}e{n}" for n in range(1, 6))
RELEASED = "2026-12-01T20:00:00+00:00"          # 2 December in India
TODAY = date(2026, 12, 3)
WRITER = {"id": f"{P}b1", "auth_user_id": "auth-w", "firm_id": FIRM, "role": "Partner", "email": "w@f.in"}


def _employee(eid, name, email, *, on=True, choice=None):
    return {"id": eid, "firm_id": FIRM, "client_id": CLIENT, "name": name, "employee_code": name[:3].upper(), "email": email,
            "portal_enabled": on, "auth_user_id": f"auth-{name}" if on else None, "payslip_email_enabled": choice}


class _World:
    def __init__(self, monkeypatch):
        self.sent: list[dict] = []
        self.fail: set[str] = set()
        self.today = TODAY
        self.db = SchemaCheckedDB({
            "payroll_runs": [{"id": RUN, "firm_id": FIRM, "client_id": CLIENT, "month": "2026-11", "status": "finalized", "finalized_at": RELEASED},
                             {"id": DRAFT, "firm_id": FIRM, "client_id": CLIENT, "month": "2026-12", "status": "draft", "finalized_at": None}],
            "payroll_slips": [{"id": f"s-{i}", "run_id": RUN, "employee_id": e} for i, e in enumerate((ASHA, BALU, CHITRA, DEV, ESHA), 1)],
            "payroll_employees": [_employee(ASHA, "Asha", "asha@w.in"), _employee(BALU, "Balu", "balu@w.in", choice=True),
                                  _employee(CHITRA, "Chitra", "chitra@w.in", choice=False), _employee(DEV, "Dev", "dev@w.in", on=False),
                                  _employee(ESHA, "Esha", None)],
            "clients": [{"id": CLIENT, "firm_id": FIRM, "client_name": "Acme Traders", "legal_name": "Acme Traders LLP", "email": "hr@acme.in"}],
        })
        monkeypatch.setattr(svc, "_USE_MOCK", False)
        monkeypatch.setattr(svc, "_db", lambda: self.db)
        monkeypatch.setattr(svc, "ist_today", lambda: self.today)
        monkeypatch.setattr(mail, "mail_enabled", lambda: self.on)
        monkeypatch.setattr(outbox, "queueing_enabled", lambda: False)
        self.on = True

        def _send(to, subject, html, *, sender_name=None, reply_to=None):
            self.sent.append({"to": to, "subject": subject, "html": html, "from": sender_name, "reply_to": reply_to})
            return to not in self.fail
        monkeypatch.setattr(email_service, "_send", _send)

        # The mail log is read by this service from the database and written by the mail door in mock mode: one list, seen by both.
        real = self.db.table

        def table(name):
            if name == "practice_email_log":
                self.db.rows[name] = [dict(r) for r in mail.MOCK_LOG]
            return real(name)
        self.db.table = table

    def states(self):
        return {r["name"]: r["state"] for r in svc.standing(FIRM, RUN)["rows"]}


@pytest.fixture()
def world(monkeypatch):
    mail.reset_mock_stores()
    outbox.set_store(outbox.MemoryOutboxStore())
    yield _World(monkeypatch)
    mail.reset_mock_stores()
    outbox.set_store(None)


def test_who_is_told_and_why_the_others_are_not(world):
    view = svc.standing(FIRM, RUN)
    assert {r["name"]: r["state"] for r in view["rows"]} == {
        "Asha": rule.NOT_EMAILED, "Balu": rule.NOT_EMAILED, "Chitra": rule.OPTED_OUT, "Dev": rule.NOT_ON_PORTAL, "Esha": rule.NO_ADDRESS}
    assert view["can_send"] is True and view["to_send"] == 2 and view["released_on"] == "2026-12-02", "the release's day is the Indian one"
    assert "@" not in str(view["rows"]), "an address is not on the screen"
    after = svc.send(FIRM, RUN)
    assert [m["to"] for m in world.sent] == ["asha@w.in", "balu@w.in"]
    assert after["counts"][rule.EMAILED] == 2 and after["can_send"] is False and "nobody left" in after["why_not"]


def test_the_mail_is_the_employers_links_to_the_portal_and_holds_no_figure(world):
    svc.send(FIRM, RUN)
    m = world.sent[0]
    assert (m["subject"], m["from"], m["reply_to"]) == ("Your payslip for November 2026 is ready", "Acme Traders", "hr@acme.in")
    assert "/portal/login" in m["html"] and "switch them off under Profile" in m["html"]
    assert "₹" not in m["html"] and "Rs" not in m["html"] and not any(w in m["html"].lower() for w in ("net pay", "gross", "salary"))


def test_nobody_gets_a_second_mail_for_one_release_and_a_new_release_tells_again(world):
    svc.send(FIRM, RUN)
    world.today = TODAY + timedelta(days=5)
    svc.send(FIRM, RUN)
    assert len(world.sent) == 2, "a press on another day mailed somebody twice"
    world.db.rows["payroll_runs"][0]["finalized_at"] = "2026-12-05T06:00:00+00:00"
    assert world.states()["Asha"] == rule.NOT_EMAILED
    svc.send(FIRM, RUN)
    assert [m["to"] for m in world.sent[2:]] == ["asha@w.in", "balu@w.in"]


def test_a_failed_mail_is_said_and_only_it_is_sent_again(world):
    world.fail = {"balu@w.in"}
    svc.send(FIRM, RUN)
    assert world.states()["Balu"] == rule.FAILED and world.states()["Asha"] == rule.EMAILED
    world.fail = set()
    world.today = TODAY + timedelta(days=1)
    svc.send(FIRM, RUN)
    assert [m["to"] for m in world.sent] == ["asha@w.in", "balu@w.in", "balu@w.in"] and world.states()["Balu"] == rule.EMAILED


def test_an_address_the_mail_service_refused_is_said_and_left(world):
    outbox.current_store().suppress("asha@w.in", "bounce", None)
    assert world.states()["Asha"] == rule.ADDRESS_REFUSED
    svc.send(FIRM, RUN)
    assert [m["to"] for m in world.sent] == ["balu@w.in"]


def test_the_switch_the_window_and_an_unreleased_run_send_nothing_and_say_why(world):
    world.on = False
    off = svc.send(FIRM, RUN)
    assert off["mail_on"] is False and off["why_not"] == svc.SWITCHED_OFF and off["counts"][rule.NOT_EMAILED] == 2
    world.on = True
    world.today = date(2026, 12, 2) + timedelta(days=rule.SEND_WITHIN_DAYS + 1)
    late = svc.send(FIRM, RUN)
    assert late["can_send"] is False and "02 Jan 2027" in late["why_not"]
    draft = svc.send(FIRM, DRAFT)
    assert draft["why_not"] == svc.NOT_RELEASED and draft["rows"] == []
    assert svc.standing("another-firm", RUN) is None and svc.send("another-firm", RUN) is None
    assert world.sent == [] and mail.MOCK_LOG == []


def test_a_second_press_while_the_first_is_sending_sends_nothing(world):
    svc._RUNNING.add(RUN)
    try:
        assert svc.send(FIRM, RUN)["why_not"] == svc.SENDING and world.sent == []
    finally:
        svc._RUNNING.discard(RUN)


def test_the_release_never_fails_over_a_mail(world, monkeypatch):
    def broken(*_a):
        raise RuntimeError("the database went away")
    monkeypatch.setattr(svc, "_load", broken)
    svc.announce_release(FIRM, RUN)
    assert svc._RUNNING == set()


def test_the_release_route_hands_the_run_to_the_background(monkeypatch):
    source = __import__("inspect").getsource(payroll.finalize_run)
    assert "background.add_task(payslip_email_service.announce_release, firm_id, run_id)" in source
    params = __import__("inspect").signature(payroll.finalize_run).parameters
    assert params["background"].default is None and "BackgroundTasks" in str(params["background"].annotation)
    assert BackgroundTasks().tasks == []


def test_a_queued_mail_is_asked_about_again_before_it_goes(world):
    row = {"firm_id": FIRM, "recipient_kind": "employee", "origin": outbox.ORIGIN_PRACTICE_NOTICE, "event_type": rule.EVENT, "to_address": "Asha@w.in"}
    assert outbox._gate(row, outbox.current_store()) is None
    world.db.rows["payroll_employees"][0]["payslip_email_enabled"] = False
    assert outbox._gate(row, outbox.current_store()) == ("cancelled", "preference_off")
    assert svc.still_wanted("another-firm", "asha@w.in") is False
    world.db.rows["payroll_employees"][1]["email"] = "axb@w.in"
    assert svc.still_wanted(FIRM, "a_b@w.in") is False, "an underscore in an address matched another employee's letter"


def test_the_routes_answer_for_a_run_in_reach_and_record_who_looked(world, monkeypatch):
    seen = []
    monkeypatch.setattr(payroll, "_db", lambda: world.db)
    monkeypatch.setattr(payroll, "assert_client_access", lambda *a, **k: None)
    monkeypatch.setattr(payroll.personal_data_access, "record", lambda user, **k: seen.append(k["route"]))
    assert payroll.payslip_emails(RUN, current_user=WRITER)["data"]["to_send"] == 2
    assert payroll.send_payslip_emails(RUN, current_user=WRITER)["data"]["counts"][rule.EMAILED] == 2
    assert seen == ["/api/payroll/runs/{run_id}/payslip-emails"] * 2
    with pytest.raises(HTTPException) as missing:
        payroll.payslip_emails("no-such-run", current_user=WRITER)
    assert missing.value.status_code == 404


def test_the_employees_own_switch_is_about_themselves_and_is_dated(world, monkeypatch):
    logged = []
    monkeypatch.setattr(portal, "_employee_db", lambda: world.db)
    monkeypatch.setattr(portal, "privileged_for", lambda db: db)
    monkeypatch.setattr(portal, "log_event", lambda *a, **k: logged.append((a, k)))
    me = {"employee_id": ASHA, "firm_id": FIRM, "client_id": CLIENT, "auth_user_id": "auth-Asha", "email": "asha@w.in"}
    first = portal.employee_me(employee=me)["data"]
    assert first["payslip_email"] == {"enabled": True, "chosen": False, "address": "asha@w.in", "mail_on": True}
    assert "email" not in first["employee"] and "payslip_email_enabled" not in first["employee"]
    off = portal.choose_payslip_email(EmployeePayslipEmailIn(enabled=False), employee=me)["data"]
    row = world.db.rows["payroll_employees"][0]
    assert off["enabled"] is False and off["chosen"] is True and row["payslip_email_enabled"] is False and row["payslip_email_chosen_at"]
    assert world.states()["Asha"] == rule.OPTED_OUT and world.states()["Balu"] == rule.NOT_EMAILED
    assert logged[0][0][3] == "payslip_email_choice" and logged[0][1]["new_data"] == {"enabled": False}
    for bad in ("false", 0, None):
        with pytest.raises(ValidationError):
            EmployeePayslipEmailIn(enabled=bad)
    with pytest.raises(HTTPException) as gone:
        portal.choose_payslip_email(EmployeePayslipEmailIn(enabled=True), employee={**me, "client_id": "another"})
    assert gone.value.status_code == 403
