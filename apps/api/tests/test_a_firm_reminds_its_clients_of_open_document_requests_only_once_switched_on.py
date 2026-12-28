"""A firm reminds its clients of documents it asked for only once it has set its own rule and switched it on (POST-B-322, slice 1).

THE OWNER'S RULE (9-12-2026, IST)
    Nothing goes to a client by itself until a firm sets its own rule and switches it on. Every automatic mail goes in the firm's
    name through the practice mail door and the deployment's mail switch, each one is in a log the firm can read, and one switch
    stops them all.

THE RULES HELD HERE
    * A firm with no rule, or with its rule off, mails nobody, however old its open requests are.
    * Switched on, an open request is first reminded `every_days` after the Indian day it was asked for, then every `every_days`
      after the last reminder, and at most `at_most` times; a run made twice in one day reminds once; a fulfilled request never.
    * The deployment's mail switch off: the run says so and sends nothing.
    * The mail opens with the firm's own words where it wrote some, always carries the request, the day it was asked for, its due
      date and the sign-in link, and has a fixed subject.
    * The log lists what the rule sent, with the client and the request, narrowed to the caller's clients.
    * Only whoever holds `firm:admin` reads or writes the rule.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from domain import portal_service
from domain.practice import document_chase as chase
from services import client_reminder_service as svc
from services import email_service, portal_notice_service
from services import practice_mail_service as mail

FIRM, CLIENT, OTHER_CLIENT = "firm-322", "client-322-a", "client-322-b"
PARTNER = {"firm_id": FIRM, "id": "u-322", "auth_user_id": "a-322", "role": "Partner", "email": "p@f.test"}

#: What the deadline half of the run answers for a firm that has chosen no deadline (POST-B-322, the deadline half).
NO_DEADLINES = {"deadlines_due": 0, "clients_reminded": 0, "emailed": 0, "reached_nobody": 0}


@pytest.fixture
def world(monkeypatch):
    svc.reset_mock_stores()
    portal_service.reset_mock_stores()
    mail.MOCK_LOG.clear()
    monkeypatch.setenv("PRACTICE_MAIL_ENABLED", "true")
    monkeypatch.setattr(portal_notice_service, "_active_contacts",
                        lambda firm, client: [{"email": f"{client}@client.test", "name": "Meera"}] if client != "no-contact" else [])
    sent: list[dict] = []

    def fake_send(to, contact_name, firm_name, title, asked_on, due_date, login_url, firm_message, **kw):
        sent.append({"to": to, "title": title, "asked_on": asked_on, "due_date": due_date, "message": firm_message, **kw})
        return True
    monkeypatch.setattr(email_service, "send_document_request_chase", fake_send)
    monkeypatch.setattr(mail, "practice_sender", lambda firm: ("Shah & Co", "office@shah.test"))
    today = {"d": date(2026, 12, 13)}

    def set_today(d: date):
        today["d"] = d
    for mod in (svc, portal_notice_service, mail):
        monkeypatch.setattr(mod, "ist_today", lambda: today["d"])
    yield type("W", (), {"sent": sent, "set_today": staticmethod(set_today)})
    svc.reset_mock_stores()
    portal_service.reset_mock_stores()
    mail.MOCK_LOG.clear()


def _request(created_at: str, *, client: str = CLIENT, status: str = "pending", title: str = "Bank statement Apr-Sep",
             due_date: str | None = "2026-12-20") -> dict:
    row = {"id": f"req-{len(portal_service._MOCK_DOC_REQUESTS) + 1}", "firm_id": FIRM, "client_id": client, "title": title,
           "description": None, "due_date": due_date, "is_urgent": False, "status": status, "fulfilled_at": None,
           "created_at": created_at}
    portal_service._MOCK_DOC_REQUESTS.append(row)
    return row


def _switch_on(every: int = 7, at_most: int = 3, message: str | None = None):
    return svc.save_reminder_rule(PARTNER, automatic_on=True, chase_every_days=every, chase_at_most=at_most, message=message)


def test_the_rule_counts_from_the_day_asked_then_from_the_last_reminder_and_stops_at_the_most():
    asked = date(2026, 12, 1)
    assert chase.state(asked, [], date(2026, 12, 7), every_days=7, at_most=3).due_today is False
    st = chase.state(asked, [], date(2026, 12, 8), every_days=7, at_most=3)
    assert st.due_today and st.next_due_on == date(2026, 12, 8)
    st = chase.state(asked, [date(2026, 12, 8), date(2026, 12, 8)], date(2026, 12, 14), every_days=7, at_most=3)
    assert st.reminders_sent == 1 and st.next_due_on == date(2026, 12, 15) and not st.due_today
    st = chase.state(asked, [date(2026, 12, 8), date(2026, 12, 15), date(2026, 12, 22)], date(2027, 1, 30), every_days=7, at_most=3)
    assert st.next_due_on is None and not st.due_today


def test_a_firm_with_no_rule_or_its_rule_off_mails_nobody(world):
    _request("2026-10-01T05:00:00+00:00")
    assert svc.run_reminders(FIRM) == {"automatic_on": False, "due": 0, "reminded": 0, "emailed": 0, "reached_nobody": 0}
    svc.save_reminder_rule(PARTNER, automatic_on=False, chase_every_days=1, chase_at_most=10, message=None)
    assert svc.run_reminders(FIRM)["automatic_on"] is False
    assert world.sent == [] and mail.MOCK_LOG == []


def test_switched_on_an_open_request_is_reminded_once_a_day_and_at_most_the_rules_number(world):
    _switch_on(every=7, at_most=2)
    _request("2026-12-01T20:00:00+00:00")                 # 02 Dec in India: the rule counts from the Indian day
    _request("2026-12-01T05:00:00+00:00", status="fulfilled")
    world.set_today(date(2026, 12, 8))
    assert svc.run_reminders(FIRM)["due"] == 0                      # 7 days after 2 Dec is 9 Dec
    world.set_today(date(2026, 12, 9))
    assert svc.run_reminders(FIRM) == {"automatic_on": True, "due": 1, "reminded": 1, "emailed": 1, "reached_nobody": 0,
                                           "deadlines": NO_DEADLINES}
    assert svc.run_reminders(FIRM)["reminded"] == 0                 # the same day again: once
    world.set_today(date(2026, 12, 16))
    assert svc.run_reminders(FIRM)["reminded"] == 1
    world.set_today(date(2026, 12, 30))
    assert svc.run_reminders(FIRM)["due"] == 0                      # two reminders was the most
    assert len(world.sent) == 2 and {s["title"] for s in world.sent} == {"Bank statement Apr-Sep"}
    assert world.sent[0]["asked_on"] == "02 Dec 2026" and world.sent[0]["sender_name"] == "Shah & Co"
    assert world.sent[0]["reply_to"] == "office@shah.test"


def test_a_request_whose_client_has_no_contact_reaches_nobody_and_is_counted_so(world):
    _switch_on(every=1)
    _request("2026-12-01T05:00:00+00:00", client="no-contact")
    assert svc.run_reminders(FIRM) == {"automatic_on": True, "due": 1, "reminded": 0, "emailed": 0, "reached_nobody": 1,
                                           "deadlines": NO_DEADLINES}


def test_the_deployments_mail_switch_off_sends_nothing_and_says_so(world, monkeypatch):
    _switch_on(every=1)
    _request("2026-12-01T05:00:00+00:00")
    monkeypatch.setenv("PRACTICE_MAIL_ENABLED", "false")
    assert svc.run_reminders(FIRM)["mail_switched_off"] is True and world.sent == []


def test_the_rule_is_refused_in_words_outside_its_bounds_and_the_words_are_trimmed(world):
    for every, at_most, words in ((0, 3, "every 1 to 60 days"), (61, 3, "every 1 to 60 days"), (7, 0, "1 to 10 times"),
                                  (7, 11, "1 to 10 times"), (True, 3, "every 1 to 60 days")):
        with pytest.raises(HTTPException) as caught:
            svc.save_reminder_rule(PARTNER, automatic_on=True, chase_every_days=every, chase_at_most=at_most, message=None)
        assert words in caught.value.detail
    with pytest.raises(HTTPException):
        svc.save_reminder_rule(PARTNER, automatic_on=True, chase_every_days=7, chase_at_most=3, message="x" * 1001)
    assert _switch_on(message="   ")["message"] is None
    assert _switch_on(message="  Please send it this week.  ")["message"] == "Please send it this week."


def test_the_mail_opens_with_the_firms_words_and_always_carries_the_request(monkeypatch):
    seen = {}
    monkeypatch.setattr(email_service, "_send", lambda to, subject, html, **kw: seen.update(subject=subject, html=html) or True)
    email_service.send_document_request_chase("c@x.test", "Meera", "Shah & Co", "Form 16 <2025>", "02 Dec 2026", "20 Dec 2026",
                                              "https://portal.test", "Please send it\nthis week.", sender_name="Shah & Co")
    assert seen["subject"] == "Reminder: Shah & Co is waiting for Form 16 <2025>"
    assert "Please send it<br>this week." in seen["html"]
    assert "Form 16 &lt;2025&gt;" in seen["html"] and "02 Dec 2026" in seen["html"] and "20 Dec 2026" in seen["html"]
    assert "https://portal.test" in seen["html"] and "switched on automatic reminders" in seen["html"]
    email_service.send_document_request_chase("c@x.test", "", "Shah & Co", "PAN", "02 Dec 2026", None, "https://portal.test", None)
    assert "is still waiting for a document it asked you for" in seen["html"] and "Needed by" not in seen["html"]


def test_the_log_lists_what_the_rule_sent_narrowed_to_the_callers_clients(world):
    _switch_on(every=1)
    _request("2026-12-01T05:00:00+00:00", title="Bank statement")
    _request("2026-12-01T05:00:00+00:00", client=OTHER_CLIENT, title="Rent receipts")
    svc.run_reminders(FIRM)
    every = svc.reminder_log(FIRM)
    assert {r["request_title"] for r in every} == {"Bank statement", "Rent receipts"}
    assert all(r["status"] == "sent" and r["sent_for_date"] == "2026-12-13" for r in every)
    mine = svc.reminder_log(FIRM, {CLIENT})
    assert [r["request_title"] for r in mine] == ["Bank statement"]
    standing = svc.reminder_standing(FIRM, client_ids={OTHER_CLIENT})
    assert [s["title"] for s in standing] == ["Rent receipts"] and standing[0]["reminders_sent"] == 1
    assert standing[0]["next_due_on"] == "2026-12-14"


@pytest.mark.parametrize("role, status", [("Partner", 200), ("Manager", 403), ("Executive", 403)])
def test_only_who_holds_firm_admin_reads_or_writes_the_rule(world, dev_header_auth, role, status):
    from main import app
    client = TestClient(app, raise_server_exceptions=False)
    h = {"X-User-Role": role, "X-Firm-Id": FIRM, "X-User-Id": f"{role}-1"}
    assert client.get("/api/client-reminders", headers=h).status_code == status
    r = client.put("/api/client-reminders/rule", headers=h,
                   json={"automatic_on": True, "chase_every_days": 7, "chase_at_most": 3, "message": None})
    assert r.status_code == status, r.text
