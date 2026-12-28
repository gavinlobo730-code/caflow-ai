"""A client is reminded of a coming deadline only where the firm chose that kind and switched its rule on (POST-B-322, decided by the owner on 9-12-2026).

Document requests could be chased by a firm's own rule; a filing that falls due could not, so a client who had not sent the month's papers heard of the 20th from
nobody. One mail a client a day lists everything due for a reminder, and each deadline keeps its own count.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import HTTPException

import services.client_deadline_reminder_service as deadlines
import services.client_reminder_service as svc
import services.portal_notice_service as notices
import services.practice_mail_service as mail
from domain.compliance_names import OBLIGATION_NAMES
from domain.practice import deadline_reminder as rule_of
from services import email_service
from tests.e2e_harness import FakeDB

FIRM, USER = "firm-1", {"firm_id": "firm-1", "id": "u1"}
DUE = date(2026, 7, 20)


# ── the arithmetic ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("today, sent, due_now, next_on", [
    (date(2026, 7, 10), [], False, date(2026, 7, 13)),
    (date(2026, 7, 13), [], True, date(2026, 7, 13)),
    (date(2026, 7, 16), [], True, date(2026, 7, 16)),                                    # the run of the 13th was missed: late and not lost
    (date(2026, 7, 13), [date(2026, 7, 13)], False, date(2026, 7, 19)),
    (date(2026, 7, 19), [date(2026, 7, 13)], True, date(2026, 7, 19)),
    (date(2026, 7, 19), [], True, date(2026, 7, 19)),                                    # one mail and not two
    (date(2026, 7, 20), [date(2026, 7, 13), date(2026, 7, 19)], False, None),
    (date(2026, 7, 21), [], False, None),                                                # past: not for a rule to say
])
def test_each_day_chosen_is_one_reminder_and_a_missed_run_sends_it_late(today, sent, due_now, next_on):
    st = rule_of.state(DUE, sent, today, [7, 1])
    assert (st.due_today, st.next_on, st.reminders_sent) == (due_now, next_on, len(sent))


def test_every_kind_the_calendar_can_hold_is_offered_once_or_left_out_with_a_reason():
    offered = [k for _, group in rule_of.KIND_GROUPS for k in group]
    assert len(offered) == len(set(offered)) and set(offered) | set(rule_of.NOT_OFFERED) == set(OBLIGATION_NAMES)
    assert all(k["name"] == OBLIGATION_NAMES[k["kind"]] for g in rule_of.offered() for k in g["kinds"])


@pytest.mark.parametrize("kinds, days, words", [
    (["GSTR3B"], [0], "each from 1 to 30"), (["GSTR3B"], [31], "each from 1 to 30"), (["GSTR3B"], [9, 7, 3, 1], "one to 3 days"),
    (["TDS"], [7], "not a deadline"), (["anything"], [7], "not a deadline"),
])
def test_a_rule_that_cannot_be_kept_is_refused_in_words(kinds, days, words):
    assert words in (rule_of.check_rule(kinds, days) or "")
    with pytest.raises(HTTPException) as refused:
        svc.save_reminder_rule(USER, automatic_on=True, chase_every_days=7, chase_at_most=3, message=None, deadline_kinds=kinds, deadline_days_before=days, deadline_message=None)
    assert refused.value.status_code == 422


# ── the run ──────────────────────────────────────────────────────────────────

@pytest.fixture
def books(monkeypatch):
    db = FakeDB()
    for client, more in (("c1", {}), ("c2", {}), ("own", {"is_internal": True}), ("gone", {"deleted_at": "2026-01-01"})):
        db.seed("clients", {"id": client, "firm_id": FIRM, "client_name": client.upper(), "is_internal": False, "deleted_at": None, **more})
    svc.reset_mock_stores()
    mail.MOCK_LOG.clear()
    monkeypatch.setattr(deadlines, "_db", lambda: db)
    monkeypatch.setattr(mail, "mail_enabled", lambda: True)
    monkeypatch.setattr(mail, "practice_sender", lambda firm: ("Shah & Co", "shah@x.test"))
    monkeypatch.setattr(notices, "_active_contacts", lambda firm, client: [] if client == "c2" else [{"email": f"{client}@x.test", "name": "Meera"}])
    db.mails = []
    monkeypatch.setattr(email_service, "_send", lambda to, subject, html, **k: db.mails.append((to, subject, html)) or True)
    return db


def _owe(db, i, kind="GSTR3B", due=DUE, client="c1", status="In Progress", label=None, **more):
    db.seed("compliance_records", {"id": i, "firm_id": FIRM, "client_id": client, "obligation_type": kind, "period_label": label, "due_date": due.isoformat(), "status": status,
                                   "deleted_at": None, **more})


def _rule(on=True, kinds=("GSTR3B", "EPF_DEPOSIT"), days=(7, 1), words=None):
    svc.save_reminder_rule(USER, automatic_on=on, chase_every_days=7, chase_at_most=3, message=None, deadline_kinds=list(kinds), deadline_days_before=list(days), deadline_message=words)


def _run(db, day):
    out = svc.run_reminders(FIRM, day)
    for r in mail.MOCK_LOG:                                                               # the log the standing reads back
        if r["event_type"] == "deadline_reminder" and not any(x["id"] == r["id"] for x in db.rows("practice_email_log")):
            db.seed("practice_email_log", {**r, "sent_for_date": day.isoformat()})
    return out


def test_one_mail_lists_what_is_due_for_a_reminder_that_day_and_each_deadline_keeps_its_count(books, monkeypatch):
    _owe(books, "g", label="GSTR-3B June 2026")
    _owe(books, "p", "EPF_DEPOSIT", due=DUE)
    _owe(books, "later", due=DUE + timedelta(days=5))
    _owe(books, "not-chosen", "GSTR1")
    _rule(words="Please send <your> papers.\nThank you")
    monkeypatch.setattr(notices, "ist_today", lambda: DUE - timedelta(days=7))
    out = _run(books, DUE - timedelta(days=7))
    assert out["deadlines"] == {"deadlines_due": 2, "clients_reminded": 1, "emailed": 1, "reached_nobody": 0}
    ((to, subject, html),) = books.mails
    assert to == "c1@x.test" and subject == "2 filings are due soon"
    assert "GSTR-3B June 2026" in html and "EPF contribution" in html and "Please send &lt;your&gt; papers.<br>Thank you" in html
    assert _run(books, DUE - timedelta(days=7))["deadlines"]["deadlines_due"] == 0 and len(books.mails) == 1
    monkeypatch.setattr(notices, "ist_today", lambda: DUE - timedelta(days=1))
    _run(books, DUE - timedelta(days=1))
    assert len(books.mails) == 2
    standing = {s["id"]: s for s in deadlines.deadline_standing(FIRM, svc.reminder_rule(FIRM), DUE - timedelta(days=1))}
    assert standing["g"]["reminders_sent"] == 2 and standing["g"]["next_on"] is None and standing["later"]["next_on"] == (DUE + timedelta(days=4)).isoformat()


@pytest.mark.parametrize("on, kinds", [(False, ("GSTR3B",)), (True, ())])
def test_nothing_goes_until_a_kind_is_chosen_and_the_one_switch_is_on(books, on, kinds):
    _owe(books, "g")
    _rule(on=on, kinds=kinds)
    _run(books, DUE - timedelta(days=7))
    assert books.mails == []


def test_a_firm_that_never_wrote_a_rule_chose_no_deadline():
    svc.reset_mock_stores()
    assert svc.reminder_rule("another")["deadline_kinds"] == [] and svc.reminder_rule("another")["automatic_on"] is False


def test_a_done_deadline_the_practices_own_and_a_deleted_clients_are_not_reminded_and_a_client_with_no_contact_is_counted(books):
    for i, more in enumerate(({"status": "Filed"}, {"status": "Completed"}, {"status": "Not Required"}, {"client": "own"}, {"client": "gone"}, {"deleted_at": "2026-07-01"},
                              {"due": DUE - timedelta(days=30)})):
        _owe(books, f"x{i}", **more)
    _owe(books, "nobody", client="c2")
    _rule()
    assert _run(books, DUE - timedelta(days=7))["deadlines"] == {"deadlines_due": 1, "clients_reminded": 0, "emailed": 0, "reached_nobody": 1}
    assert books.mails == []


def test_the_log_names_the_filing_and_is_narrowed_to_the_callers_clients(books):
    _owe(books, "g", label="GSTR-3B June 2026")
    _rule()
    _run(books, DUE - timedelta(days=7))
    (row,) = deadlines.deadline_reminder_log(FIRM)
    assert (row["request_title"], row["client_name"], row["to"]) == ("GSTR-3B June 2026", "C1", "c1@x.test")
    assert deadlines.deadline_reminder_log(FIRM, {"c2"}) == [] and deadlines.deadline_standing(FIRM, svc.reminder_rule(FIRM), DUE - timedelta(days=9), {"c2"}) == []


def test_a_screen_that_does_not_know_of_deadlines_leaves_them_as_they_are_and_an_empty_choice_clears_them(books):
    _rule(words="Please send them.")
    svc.save_reminder_rule(USER, automatic_on=True, chase_every_days=5, chase_at_most=2, message=None)
    kept = svc.reminder_rule(FIRM)
    assert (kept["deadline_kinds"], kept["deadline_days_before"], kept["deadline_message"]) == (["EPF_DEPOSIT", "GSTR3B"], [7, 1], "Please send them.")
    _rule(kinds=())
    assert svc.reminder_rule(FIRM)["deadline_kinds"] == []
