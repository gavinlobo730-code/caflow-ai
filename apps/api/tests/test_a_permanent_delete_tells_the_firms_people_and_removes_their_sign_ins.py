"""A permanent delete tells the firm's people before and after, and removes their sign-ins (POST-A-701).

THE OWNER'S DESIGN (9-12-2026, IST), AS HELD HERE
    * WHO IS TOLD: everyone with a sign-in in that firm (its staff, the portal contacts and the employees who ACTIVATED a sign-in), once
      each; never a contact who never signed in, and never the client list's addresses.
    * THE THREE MAILS: asked for (the exact IST time it cannot happen before, and what to download first, naming only downloads that
      exist), confirmed (erased at an exact IST time, thirty minutes on, still stoppable), done (deleted, and whether the sign-in went).
    * A MAIL THAT FAILS DOES NOT STOP THE DELETE: it is counted and logged, never raised.
    * SIGN-INS: after the purge every account tied to the firm is deleted, except a platform administrator's and one still linked to a
      row that survived (a portal contact of another firm's client); those are told their sign-in was kept.
    * The router: asking mails the firm; a confirmation mails them and sets the timer; the end of a delete removes the sign-ins, tells
      each person and clears the sign-ins held on the request.
"""
from __future__ import annotations

import pytest

from services import firm_closure_notice as N
from tests.e2e_harness import FakeDB

FIRM, OTHER_FIRM = "f-701", "f-other"


@pytest.fixture()
def db():
    d = FakeDB()
    d.seed("users", {"id": "u1", "firm_id": FIRM, "auth_user_id": "a-staff", "email": "partner@firm.in", "full_name": "Asha"})
    d.seed("users", {"id": "u2", "firm_id": FIRM, "auth_user_id": None, "email": "invited@firm.in", "full_name": "Not joined"})
    d.seed("client_portal_users", {"id": "c1", "firm_id": FIRM, "auth_user_id": "a-contact", "email": "owner@client.in", "name": "Ravi"})
    d.seed("client_portal_users", {"id": "c2", "firm_id": FIRM, "auth_user_id": None, "email": "never@client.in", "name": "Never"})
    d.seed("payroll_employees", {"id": "e1", "firm_id": FIRM, "auth_user_id": "a-emp", "email": "emp@client.in", "name": "Meena"})
    d.seed("payroll_employees", {"id": "e2", "firm_id": FIRM, "auth_user_id": "a-staff", "email": "partner@firm.in", "name": "Asha"})
    d.seed("platform_admins", {"auth_user_id": "a-admin", "email": "owner@platform.in"})
    return d


def test_who_is_told_is_every_activated_sign_in_once_and_nobody_who_never_signed_in(db):
    told = {(p.auth_user_id, p.kind) for p in N.people(db, FIRM)}
    assert told == {("a-staff", N.STAFF), ("a-contact", N.CONTACT), ("a-emp", N.EMPLOYEE)}, told


def test_the_first_mail_says_the_time_in_ist_and_names_only_downloads_that_exist():
    person = N.Person("a-staff", "partner@firm.in", N.STAFF, "Asha")
    subject, body = N.requested_mail("Acme & Co", "4 December 2026, 14:30 IST", person)
    assert subject == "Acme & Co: the firm's account is to be permanently deleted"
    assert "4 December 2026, 14:30 IST" in body and "Acme &amp; Co" in body and "Dear Asha" in body
    assert "Take this client&#x27;s books with you" in body and "one client at a time" in body
    for kind, words in ((N.CONTACT, "client portal"), (N.EMPLOYEE, "payslip")):
        assert words in N.requested_mail("Acme", "x", N.Person("a", "b@c.in", kind))[1]


def test_the_second_mail_says_when_it_is_erased_and_that_it_can_still_be_stopped():
    subject, body = N.scheduled_mail("Acme", "4 December 2026, 15:00 IST", N.Person("a", "b@c.in", N.CONTACT))
    assert "thirty minutes" in subject and "4 December 2026, 15:00 IST" in body and "can still stop it" in body


def test_the_last_mail_says_whether_the_sign_in_went():
    person = N.Person("a", "b@c.in", N.CONTACT)
    assert "Your sign-in to it has been removed." in N.closed_mail("Acme", "x", person, sign_in_kept=False)[1]
    assert "still opens another firm" in N.closed_mail("Acme", "x", person, sign_in_kept=True)[1]


def test_a_mail_that_fails_is_counted_and_never_raised(monkeypatch):
    sent = []

    def send(to, subject, html):
        if to == "bad@x.in":
            raise RuntimeError("provider down")
        sent.append(to)
        return to != "refused@x.in"
    monkeypatch.setattr(N.email_service, "_send", send)
    everyone = [N.Person("1", "ok@x.in", N.STAFF), N.Person("2", "bad@x.in", N.STAFF), N.Person("3", "refused@x.in", N.STAFF)]
    told = N.tell(everyone, N.scheduled_mail, "Acme", "x")
    assert (told.sent, told.failed) == (1, 2) and sent == ["ok@x.in", "refused@x.in"]


def test_after_the_purge_an_account_that_opens_nothing_else_is_removed_and_the_others_are_kept(db):
    everyone = N.people(db, FIRM) + [N.Person("a-admin", "owner@platform.in", N.STAFF)]
    # The purge has run: the firm's rows are gone. The contact is ALSO a contact of another firm's client, which survives.
    for table in ("users", "client_portal_users", "payroll_employees"):
        db._tables[table] = [r for r in db.rows(table) if r.get("firm_id") != FIRM]
    db.seed("client_portal_users", {"id": "c9", "firm_id": OTHER_FIRM, "auth_user_id": "a-contact", "email": "owner@client.in"})
    remove, kept = N.sign_ins_to_remove(db, everyone)
    assert remove == ["a-emp", "a-staff"] and kept == ["a-admin", "a-contact"]


def test_removing_a_sign_in_that_the_auth_service_refuses_is_counted_and_not_raised():
    class Admin:
        def __init__(self):
            self.deleted = []

        def delete_user(self, uid):
            if uid == "stuck":
                raise RuntimeError("refused")
            self.deleted.append(uid)

    class Client:
        def __init__(self):
            self.auth = type("A", (), {})()
            self.auth.admin = Admin()
    client = Client()
    assert N.remove_sign_ins(client, ["a", "stuck", "b"]) == (2, 1)
    assert client.auth.admin.deleted == ["a", "b"]


def test_the_router_removes_the_sign_ins_tells_each_person_and_forgets_them(monkeypatch, db):
    import routers.platform as plat
    from services import platform_purge_request_service as R
    held = [p.__dict__ for p in N.people(db, FIRM)]
    db.seed("platform_purge_requests", {"id": "req-1", "target_firm_id": FIRM, "firm_name": "Acme", "status": "running",
                                        "sign_ins": held})
    for table in ("users", "client_portal_users", "payroll_employees"):
        db._tables[table] = [r for r in db.rows(table) if r.get("firm_id") != FIRM]
    mails, removed = [], []
    monkeypatch.setattr(N.email_service, "_send", lambda to, subject, html: mails.append((to, html)) or True)
    monkeypatch.setattr(N, "remove_sign_ins", lambda _db, accounts: (removed.extend(accounts) or (len(list(accounts)), 0)))
    monkeypatch.setattr(R, "get", lambda _db, rid: db.rows("platform_purge_requests")[0])
    out = plat._tell_closed_and_remove_sign_ins(db, "req-1", "Acme")
    assert sorted(removed) == ["a-contact", "a-emp", "a-staff"] and out["sign_ins_kept"] == 0
    assert sorted(to for to, _ in mails) == ["emp@client.in", "owner@client.in", "partner@firm.in"]
    assert all("has been removed" in html for _, html in mails)
    assert db.rows("platform_purge_requests")[0]["sign_ins"] is None, "the request keeps no address of the people it removed"


def test_asking_for_a_delete_mails_the_firm_and_a_confirmation_mails_them_and_sets_the_timer():
    import ast
    import inspect
    import routers.platform as plat
    src = inspect.getsource(plat.request_purge)
    assert "_tell_the_firm" in src and "requested_mail" in src
    confirm = inspect.getsource(plat.confirm_purge_request)
    assert "scheduled=" in confirm and "_after_scheduling" in confirm
    after = inspect.getsource(plat._after_scheduling)
    assert "scheduled_mail" in after and "_wait_then_begin" in after
    tree = ast.parse(inspect.getsource(plat._carry_out))
    assert any(isinstance(n, ast.Name) and n.id == "_tell_closed_and_remove_sign_ins" for n in ast.walk(tree))
