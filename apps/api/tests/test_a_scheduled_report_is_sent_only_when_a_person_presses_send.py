"""A prepared scheduled report is sent only when a person presses Send, to people it may go to as they are today (PRE-B-002, the
sender's third part: `services/scheduled_report_send_service.py`, `routers/scheduled_reports.py`).

THE RULES UNDER TEST
    * Send mails each recipient once, both prepared files attached, from the practice's name with replies to the practice, and
      records `sent` with who was reached, by whom and when, and an audit event naming the person by their sign-in id.
    * Nothing is mailed, and the run is untouched, when the practice's mail is switched off, when any recipient may not have it
      today (judged again at Send, whether the list is the schedule's or chosen at Send), when the mail service reports an address
      as bouncing, or when a prepared file cannot be read back.
    * A Send claims the run before it mails anybody: a second press while it is being sent is refused and mails nobody; a claim
      that has lapsed may be taken again.
    * A Send that reached some recipients and not others is `send_failed`, says who was not reached, and the next Send mails only
      those. Each message carries an idempotency key of the run and the address.
    * A run that is not waiting to be sent is refused in words that say what it is. Putting one aside records who and when.
    * The list narrows to the clients the caller reaches, never shows a storage key, and says when it stopped.
    * The tiers: listing is report:read, opening a file and Send are report:export, putting aside is report:write; a run in a client
      the caller does not reach is answered with the words of a run that does not exist; nothing but the route calls Send.
"""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException

from services import scheduled_report_send_service as X
from services import scheduled_report_service as S
from tests._schema_checked_db import SchemaCheckedDB

API = Path(__file__).resolve().parents[1]
FIRM, CLIENT, OTHER_CLIENT, SCHEDULE, RUN = "firm-1", "client-1", "client-2", "sched-1", "run-1"
NOW = datetime(2026, 10, 5, 6, 0, tzinfo=timezone.utc)
ACTOR = {"id": "user-1", "auth_user_id": "auth-1", "email": "partner@firm.in", "firm_id": FIRM}
PDF_KEY = f"{FIRM}/{CLIENT}/{S.FOLDER}/{SCHEDULE}/2026-09/trial_balance-2026-09.pdf"
XLSX_KEY = f"{FIRM}/{CLIENT}/{S.FOLDER}/{SCHEDULE}/2026-09/trial_balance-2026-09.xlsx"


def _run(**over) -> dict:
    return {"id": RUN, "firm_id": FIRM, "schedule_id": SCHEDULE, "client_id": CLIENT, "report_type": "trial_balance",
            "period_key": "2026-09", "period_label": "September 2026", "period_start": "2026-09-01", "period_end": "2026-09-30",
            "due_on": "2026-10-05", "status": S.PREPARED, "problem": None, "prepared_at": "2026-10-04T19:00:00+00:00",
            "files": [{"format": "pdf", "path": PDF_KEY, "filename": "Trial Balance.pdf", "media_type": "application/pdf",
                       "bytes": 9},
                      {"format": "xlsx", "path": XLSX_KEY, "filename": "Trial Balance.xlsx", "media_type": "x", "bytes": 8}],
            "send_started_at": None, "sent_to": [], "sent_by": None, "sent_at": None, "dismissed_by": None,
            "dismissed_at": None, "created_at": "2026-10-04T19:00:00+00:00", **over}


def _staff(email, **over) -> dict:
    return {"id": f"u-{email}", "firm_id": FIRM, "full_name": email.split("@")[0], "email": email, "is_active": True,
            "status": "active", "deleted_at": None, **over}


def _db(run=None, recipients=("ca@firm.in", "owner@client.in"), staff=None, contacts=None) -> SchemaCheckedDB:
    return SchemaCheckedDB({
        "scheduled_report_runs": [run if run is not None else _run()],
        "scheduled_reports": [{"id": SCHEDULE, "firm_id": FIRM, "client_id": CLIENT, "recipients": list(recipients)}],
        "users": staff if staff is not None else [_staff("ca@firm.in"), _staff("gone@firm.in", is_active=False)],
        "client_portal_users": contacts if contacts is not None else [
            {"id": "c-1", "firm_id": FIRM, "client_id": CLIENT, "name": "Owner", "email": "owner@client.in", "status": "active"}],
        "clients": [{"id": CLIENT, "firm_id": FIRM, "client_name": "Sharma & <Sons>", "legal_name": "Sharma And Sons LLP",
                     "email": "accounts@client.in"},
                    {"id": OTHER_CLIENT, "firm_id": FIRM, "client_name": None, "legal_name": "Other Ltd", "email": None}],
    })


class _Store:
    def __init__(self, fail=False):
        self.fail, self.read, self.signed = fail, [], []

    def download(self, path):
        if self.fail:
            raise RuntimeError("storage is down")
        self.read.append(path)
        return b"bytes of " + path.rsplit(".", 1)[-1].encode()

    def create_signed_url(self, path, expires_in):
        self.signed.append((path, expires_in))
        return {"signedURL": f"https://signed.example/{path}"}


class _Mail:
    def __init__(self, refuse=()):
        self.refuse, self.sent = set(refuse), []

    def __call__(self, to, subject, html, attachments, *, sender_name=None, reply_to=None, idempotency_key=None):
        self.sent.append({"to": to, "subject": subject, "html": html, "attachments": list(attachments),
                          "sender_name": sender_name, "reply_to": reply_to, "key": idempotency_key})
        return (to not in self.refuse), ("msg" if to not in self.refuse else None)


@pytest.fixture()
def audit(monkeypatch):
    from services import audit_service
    events = []
    monkeypatch.setattr(audit_service, "log_event", lambda *a, **k: events.append((a, k)))
    return events


def _send(db, *, mail=None, store=None, on=True, bouncing=(), requested=None, now=NOW):
    mail = mail if mail is not None else _Mail()
    store = store if store is not None else _Store()
    run = X.get_run(db, FIRM, RUN)
    result = X.send_run(db, FIRM, run, actor=ACTOR, now=now, requested=requested, store_for=lambda f, c: store,
                        mail_enabled=lambda: on, is_suppressed=lambda a: a in bouncing, send=mail,
                        practice_sender=lambda f: ("Mehta & Co", "office@mehta.in"))
    return result, mail, store


def _stored(db) -> dict:
    return db.rows["scheduled_report_runs"][0]


def _refused(fn, status):
    with pytest.raises(X.SendRefused) as e:
        fn()
    assert e.value.status_code == status, e.value.sentence
    return e.value.sentence


# ═══ Send ════════════════════════════════════════════════════════════════════════════════════════════════════════

def test_send_mails_each_recipient_both_files_and_records_who_sent_it_to_whom(audit):
    db = _db()
    result, mail, store = _send(db)
    assert result["status"] == S.SENT and result["not_reached"] == []
    assert [m["to"] for m in mail.sent] == ["ca@firm.in", "owner@client.in"]
    for m in mail.sent:
        assert [name for _, name in m["attachments"]] == ["Trial Balance.pdf", "Trial Balance.xlsx"]
        assert m["sender_name"] == "Mehta & Co" and m["reply_to"] == "office@mehta.in"
        assert m["key"] == f"scheduled-report-{RUN}-{m['to']}"
        assert "Sharma &amp; &lt;Sons&gt;" in m["html"] and "<Sons>" not in m["html"], "a client's name is escaped"
        assert "5 October 2026" in m["html"], "prepared at 19:00 UTC on the 4th is the 5th in India"
    assert store.read == [PDF_KEY, XLSX_KEY]
    row = _stored(db)
    assert row["status"] == S.SENT and row["sent_to"] == ["ca@firm.in", "owner@client.in"]
    assert row["sent_by"] == "user-1" and row["sent_at"] == NOW.isoformat() and row["problem"] is None
    ((args, kw),) = audit
    assert args[:4] == (FIRM, "scheduled_report_run", RUN, "scheduled_report.sent") and kw["actor_id"] == "auth-1"


def test_nothing_is_sent_while_the_practices_mail_is_switched_off(audit):
    db = _db()
    before = dict(_stored(db))
    mail, store = _Mail(), _Store()
    sentence = _refused(lambda: _send(db, mail=mail, store=store, on=False), 409)
    assert sentence == X.MAIL_OFF and "switched off" in sentence
    assert mail.sent == [] and store.read == [] and _stored(db) == before and audit == []


@pytest.mark.parametrize("recipients, requested, words", [
    (("ca@firm.in", "gone@firm.in"), None, "gone@firm.in belongs to a member of this firm who is not active"),
    (("ca@firm.in", "stranger@else.in"), None, "stranger@else.in is not someone this report may go to"),
    (("ca@firm.in",), ["ca@firm.in", "stranger@else.in"], "stranger@else.in is not someone this report may go to"),
    ((), None, "No recipient is chosen"),
])
def test_recipients_are_judged_again_at_send_and_one_problem_sends_nothing(audit, recipients, requested, words):
    db = _db(recipients=recipients)
    before = dict(_stored(db))
    mail = _Mail()
    sentence = _refused(lambda: _send(db, mail=mail, requested=requested), 422)
    assert words in sentence and sentence.endswith("Nothing was sent.")
    assert mail.sent == [] and _stored(db) == before


def test_a_list_chosen_at_send_replaces_the_schedules_own(audit):
    db = _db(recipients=("gone@firm.in",))
    result, mail, _ = _send(db, requested=["accounts@client.in"])
    assert result["status"] == S.SENT and [m["to"] for m in mail.sent] == ["accounts@client.in"]


def test_an_address_the_mail_service_reports_as_bouncing_is_refused(audit):
    db = _db()
    mail = _Mail()
    sentence = _refused(lambda: _send(db, mail=mail, bouncing={"owner@client.in"}), 422)
    assert "owner@client.in" in sentence and "bouncing" in sentence and mail.sent == []
    assert _stored(db)["status"] == S.PREPARED


def test_a_file_that_cannot_be_read_back_sends_nothing_and_leaves_the_run_alone(audit):
    db = _db()
    mail = _Mail()
    sentence = _refused(lambda: _send(db, mail=mail, store=_Store(fail=True)), 503)
    assert "nothing was sent" in sentence and mail.sent == [] and _stored(db)["status"] == S.PREPARED


def test_a_send_that_reaches_some_says_who_it_did_not_and_the_next_send_mails_only_them(audit):
    db = _db()
    result, mail, _ = _send(db, mail=_Mail(refuse={"owner@client.in"}))
    assert result["status"] == S.SEND_FAILED and result["sent_to"] == ["ca@firm.in"]
    row = _stored(db)
    assert row["status"] == S.SEND_FAILED and row["sent_to"] == ["ca@firm.in"] and row["sent_at"] is None
    assert "Not sent to owner@client.in" in row["problem"]
    assert audit[-1][0][3] == "scheduled_report.send_failed"

    again, mail2, _ = _send(db, now=NOW + timedelta(minutes=2))
    assert [m["to"] for m in mail2.sent] == ["owner@client.in"], "an address already reached is not mailed twice"
    assert again["status"] == S.SENT and _stored(db)["sent_to"] == ["ca@firm.in", "owner@client.in"]
    assert _stored(db)["problem"] is None


def test_a_second_press_while_it_is_being_sent_mails_nobody_and_a_lapsed_claim_may_be_taken(audit):
    db = _db(run=_run(status=S.SENDING, send_started_at=(NOW - timedelta(minutes=3)).isoformat(), sent_by="user-9"))
    mail = _Mail()
    sentence = _refused(lambda: _send(db, mail=mail), 409)
    assert "sending this report now" in sentence and mail.sent == [] and _stored(db)["sent_by"] == "user-9"

    lapsed = _db(run=_run(status=S.SENDING, send_started_at=(NOW - X.SEND_LEASE - timedelta(minutes=1)).isoformat()))
    result, mail, _ = _send(lapsed)
    assert result["status"] == S.SENT and len(mail.sent) == 2


def test_the_claim_is_taken_before_anybody_is_mailed(audit):
    db = _db()
    seen = []

    def mail(to, *a, **k):
        seen.append(_stored(db)["status"])
        return True, "m"
    _send(db, mail=mail)
    assert seen == [S.SENDING, S.SENDING]


@pytest.mark.parametrize("status, words", [
    (S.SENT, "already been sent"), (S.DISMISSED, "put aside"), (S.MISSED, "not prepared on its due day"),
    (S.PREPARE_FAILED, "could not be prepared"),
])
def test_a_run_not_waiting_to_be_sent_is_refused_in_words_that_say_what_it_is(audit, status, words):
    extra = {"files": [], "prepared_at": None, "problem": "x"} if status in (S.MISSED, S.PREPARE_FAILED) else {}
    if status == S.SENT:
        extra = {"sent_to": ["ca@firm.in"], "sent_at": NOW.isoformat()}
    if status == S.DISMISSED:
        extra = {"dismissed_at": NOW.isoformat()}
    db = _db(run=_run(status=status, **extra))
    mail = _Mail()
    assert words in _refused(lambda: _send(db, mail=mail), 409) and mail.sent == []


# ═══ Put aside ════════════════════════════════════════════════════════════════════════════════════════════════════

def test_putting_a_run_aside_records_who_and_when_and_a_sent_one_cannot_be(audit):
    db = _db()
    X.dismiss_run(db, FIRM, X.get_run(db, FIRM, RUN), actor=ACTOR, now=NOW)
    row = _stored(db)
    assert row["status"] == S.DISMISSED and row["dismissed_by"] == "user-1" and row["dismissed_at"] == NOW.isoformat()
    assert audit[-1][0][3] == "scheduled_report.dismissed" and audit[-1][1]["actor_id"] == "auth-1"
    assert "already put aside" in _refused(lambda: X.dismiss_run(db, FIRM, X.get_run(db, FIRM, RUN), actor=ACTOR, now=NOW), 409)

    sent = _db(run=_run(status=S.SENT, sent_to=["a@b.in"], sent_at=NOW.isoformat()))
    _refused(lambda: X.dismiss_run(sent, FIRM, X.get_run(sent, FIRM, RUN), actor=ACTOR, now=NOW), 409)


# ═══ The list and the files ═══════════════════════════════════════════════════════════════════════════════════════

def test_the_list_narrows_to_the_callers_clients_and_never_shows_a_storage_key():
    db = _db()
    db.rows["scheduled_report_runs"].append(_run(id="run-2", client_id=OTHER_CLIENT, period_key="2026-08"))
    every = X.list_runs(db, FIRM, allowed_client_ids=None)
    assert {r["id"] for r in every["runs"]} == {RUN, "run-2"} and every["has_more"] is False
    mine = X.list_runs(db, FIRM, allowed_client_ids={CLIENT})
    assert [r["id"] for r in mine["runs"]] == [RUN]
    assert X.list_runs(db, FIRM, allowed_client_ids=set())["runs"] == []
    assert X.list_runs(db, FIRM, allowed_client_ids={CLIENT}, client_id=OTHER_CLIENT)["runs"] == []
    (view,) = mine["runs"]
    assert view["client_name"] == "Sharma & <Sons>" and view["report_label"] and view["can_send"] and view["can_dismiss"]
    assert view["files"] == [{"format": "pdf", "filename": "Trial Balance.pdf", "bytes": 9},
                             {"format": "xlsx", "filename": "Trial Balance.xlsx", "bytes": 8}]
    assert S.FOLDER not in repr(view), "a storage key never reaches the screen"
    assert X.list_runs(db, FIRM, allowed_client_ids=None, limit=1)["has_more"] is True


def test_a_prepared_file_opens_through_a_short_link_to_its_own_key():
    store = _Store()
    out = X.open_file(_run(), "xlsx", firm_id=FIRM, store_for=lambda f, c: store)
    assert store.signed == [(XLSX_KEY, X.SIGNED_URL_SECONDS)] and out["url"].endswith(XLSX_KEY)
    assert out["filename"] == "Trial Balance.xlsx"
    _refused(lambda: X.open_file(_run(files=[]), "pdf", firm_id=FIRM, store_for=lambda f, c: store), 404)


# ═══ The route ════════════════════════════════════════════════════════════════════════════════════════════════════

def _route_tiers() -> dict[str, tuple[str, str]]:
    tree = ast.parse((API / "routers/scheduled_reports.py").read_text())
    tiers = {}
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        for d in fn.args.defaults + fn.args.kw_defaults:
            call = d.args[0] if isinstance(d, ast.Call) and d.args else None
            if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "rbac":
                tiers[fn.name] = tuple(a.value for a in call.args)
    return tiers


def test_every_state_has_the_screens_word_for_it():
    assert set(X.STATUS_LABELS) == set(S.RUN_STATUSES)


def test_the_routes_ask_the_tiers_a_report_download_asks():
    assert _route_tiers() == {"kinds": ("report", "read"), "recipients": ("report", "read"),
                              "list_runs": ("report", "read"), "open_file": ("report", "export"),
                              "send_run": ("report", "export"), "dismiss_run": ("report", "write"),
                              # The schedules (PRE-B-002's last part): read to list, write to make, switch and delete, the tier
                              # migration 261 gave the browser's writes to this table.
                              "list_schedules": ("report", "read"), "create_schedule": ("report", "write"),
                              "switch_schedule": ("report", "write"), "delete_schedule": ("report", "write")}


def test_a_run_in_a_client_the_caller_does_not_reach_reads_as_one_that_does_not_exist(monkeypatch):
    from uuid import uuid4

    import core.authz as authz
    import routers.scheduled_reports as route
    db = _db()
    monkeypatch.setattr(route.db_provider, "service_db", lambda: db)
    monkeypatch.setattr(authz, "can_access_client", lambda user, client_id: client_id != CLIENT)
    real = str(uuid4())
    db.rows["scheduled_report_runs"][0]["id"] = real
    answers = []
    for rid in (real, str(uuid4())):
        with pytest.raises(HTTPException) as e:
            route._run_for(ACTOR, rid)
        answers.append((e.value.status_code, e.value.detail))
    assert answers[0] == answers[1] == (404, X.NOT_FOUND)


def test_the_screen_is_told_what_may_be_scheduled_and_whether_mail_is_on(monkeypatch):
    import routers.scheduled_reports as route
    from domain.reporting import report_schedule as R
    from services import practice_mail_service
    monkeypatch.setattr(practice_mail_service, "mail_enabled", lambda: False)
    data = route.kinds(current_user=ACTOR)["data"]
    assert [k["id"] for k in data["kinds"]] == [k.id for k in R.REPORT_KINDS]
    assert data["mail"] == {"enabled": False, "sentence": X.MAIL_OFF} and data["how_it_works"] == R.HOW_IT_WORKS
    assert (data["min_day"], data["max_day"], data["max_recipients"]) == (R.MIN_DAY, R.MAX_DAY, R.MAX_RECIPIENTS)
    monkeypatch.setattr(practice_mail_service, "mail_enabled", lambda: True)
    assert route.kinds(current_user=ACTOR)["data"]["mail"] == {"enabled": True, "sentence": None}


def test_the_recipient_picker_offers_only_people_the_report_may_go_to(monkeypatch):
    from uuid import uuid4

    import core.authz as authz
    import routers.scheduled_reports as route
    db = _db()
    cid = str(uuid4())
    for table in ("client_portal_users", "clients"):
        for row in db.rows[table]:
            if row.get("client_id") == CLIENT or row.get("id") == CLIENT:
                row["client_id" if table == "client_portal_users" else "id"] = cid
    monkeypatch.setattr(route.db_provider, "service_db", lambda: db)
    monkeypatch.setattr(authz, "can_access_client", lambda user, client_id: True)
    offered = [r["address"] for r in route.recipients(client_id=cid, current_user=ACTOR)["data"]["recipients"]]
    assert offered == ["accounts@client.in", "ca@firm.in", "owner@client.in"], "an inactive member is not offered"
    monkeypatch.setattr(authz, "can_access_client", lambda user, client_id: False)
    with pytest.raises(HTTPException) as e:
        route.recipients(client_id=cid, current_user=ACTOR)
    assert e.value.status_code == 404


def test_nothing_but_the_route_calls_send():
    callers = set()
    for path in API.rglob("*.py"):
        if "tests" in path.parts or ".venv" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "send_run":
                callers.add(str(path.relative_to(API)))
    assert callers == {"routers/scheduled_reports.py"}


def test_the_people_read_for_the_recipient_rule_are_read_with_the_rules_own_fields():
    """`people_for` spells its two select lists out so the backend column check can read them; they must stay the fields
    `report_schedule` judges a recipient by, or the rule would judge a field nobody read as absent."""
    from domain.reporting import report_schedule as rs

    selects = {}
    tree = ast.parse((API / "services/scheduled_report_send_service.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "people_for")
    for node in ast.walk(fn):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "select"
                and isinstance(node.func.value, ast.Call) and node.func.value.args
                and isinstance(node.func.value.args[0], ast.Constant)):
            selects[node.func.value.args[0].value] = [c.strip() for c in node.args[0].value.split(",")]
    assert selects["users"] == list(rs.STAFF_FIELDS)
    assert selects["client_portal_users"] == ["id", *rs.CONTACT_FIELDS]
