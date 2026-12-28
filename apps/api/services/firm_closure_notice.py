"""A permanent delete tells the firm's people before and after, and removes their sign-ins (POST-A-701, the owner's design of 9-12-2026).

WHO IS TOLD
    Everyone with a sign-in in that firm: its staff (a `users` row of the firm with a sign-in account and an address), the client-portal
    contacts of its clients who ACTIVATED a sign-in (`client_portal_users.auth_user_id` set), and its employees who activated the
    employee portal (`payroll_employees.auth_user_id` set). NEVER every address in the client list: a demo firm holds made-up addresses
    that may belong to strangers, and a contact who never signed in has nothing here to lose.

THREE MAILS
    1. When the delete is ASKED FOR: the firm will be deleted permanently, not before the exact IST time the wait ends, and what to
       download first. The mail names only downloads that exist today: a Partner's four exports of what the firm holds
       (Settings, Data export), a client contact's invoices and statement on the client portal, an employee's payslips on
       the employee portal.
    2. When it is CONFIRMED: the firm is erased at an exact IST time, thirty minutes on, and can still be stopped by the platform
       administrators until then.
    3. When it is DONE: the firm has been deleted, and the person's sign-in has been removed (or kept, where it still opens something
       else, and then the mail says so).

A MAIL THAT FAILS DOES NOT STOP THE DELETE, the way `platform_notice` decided for the platform's own alarms: the locks are the wait,
the second confirmation and the thirty minutes; a mail provider that is down must not keep a firm's data alive or half-delete it. Each
failure is logged with the count, never the address.

SIGN-INS
    After the delete, every sign-in account tied to the firm is deleted, except a platform administrator's and one still linked to
    something that survives (today only possible on the client portal, where one login may be a contact of clients of two firms); for
    those only the deleted firm's link went, with the purge. How long the notice must be for a real firm, and whether the law sets one,
    is for the lawyer (POST-B-259); 24 hours until then, since no real firm uses the product.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

import html
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Optional

from core.db_provider import privileged_for
from services import email_service

_logger = logging.getLogger("caflow.platform")

STAFF, CONTACT, EMPLOYEE = "staff", "contact", "employee"

#: What each kind of person can take with them before the delete, in a person's words: only what exists today.
WHAT_TO_DOWNLOAD = {
    STAFF: ("A Partner of the firm can take what the firm holds: open Settings, then Data export, and prepare the books, the payroll, the "
            "documents and the edit log. Each is ready to download when it has been prepared, and is deleted with the firm."),
    CONTACT: "You can download any invoice or statement you need from the client portal.",
    EMPLOYEE: "You can download any payslip you need from the employee portal.",
}


@dataclass(frozen=True)
class Person:
    """One sign-in tied to the firm: who to tell, and which account to remove afterwards."""
    auth_user_id: str
    email: str
    kind: str
    name: str = ""


@dataclass
class Told:
    """How a round of mail went: counts only (an address is never logged)."""
    sent: int = 0
    failed: int = 0
    skipped: list[str] = field(default_factory=list)


def people(db, firm_id: str) -> list[Person]:
    """Every sign-in tied to the firm, one entry per account (a person who is both staff and an employee is told once, as staff)."""
    out: dict[str, Person] = {}
    staff = (db.table("users").select("auth_user_id, email, full_name")
             .eq("firm_id", firm_id).execute().data or [])
    for row in staff:
        _add(out, row.get("auth_user_id"), row.get("email"), STAFF, row.get("full_name"))
    contacts = (db.table("client_portal_users").select("auth_user_id, email, name")
                .eq("firm_id", firm_id).execute().data or [])
    for row in contacts:
        _add(out, row.get("auth_user_id"), row.get("email"), CONTACT, row.get("name"))
    employees = (privileged_for(db).table("payroll_employees").select("auth_user_id, email, name")
                 .eq("firm_id", firm_id).execute().data or [])
    for row in employees:
        _add(out, row.get("auth_user_id"), row.get("email"), EMPLOYEE, row.get("name"))
    return list(out.values())


def _add(out: dict[str, Person], auth_user_id: object, email: object, kind: str, name: object) -> None:
    """Only an ACTIVATED sign-in with an address, and the first kind seen for an account wins (staff, then contact, then employee)."""
    auth, mail = str(auth_user_id or "").strip(), str(email or "").strip()
    if auth and mail and auth not in out:
        out[auth] = Person(auth_user_id=auth, email=mail, kind=kind, name=str(name or "").strip())


def _greeting(person: Person) -> str:
    return f"<p>Dear {html.escape(person.name)},</p>" if person.name else "<p>Hello,</p>"


def requested_mail(firm_name: str, not_before_words: str, person: Person) -> tuple[str, str]:
    """The first mail: the subject and the body."""
    firm = html.escape(firm_name)
    body = (f"{_greeting(person)}<p>The {PRODUCT_NAME} account of <b>{firm}</b> has been asked to be <b>deleted permanently</b>, with all of "
            f"its data. It will not be deleted before <b>{html.escape(not_before_words)}</b> (India time), and a platform administrator "
            "must confirm it again after then; you will be told when that happens.</p>"
            f"<p>Before then: {html.escape(WHAT_TO_DOWNLOAD[person.kind])}</p>"
            "<p>If you did not expect this, reply to this mail or speak to the firm.</p>")
    return f"{firm_name}: the firm's account is to be permanently deleted", body


def scheduled_mail(firm_name: str, erase_words: str, person: Person) -> tuple[str, str]:
    """The second mail, at the confirmation."""
    firm = html.escape(firm_name)
    body = (f"{_greeting(person)}<p>The permanent delete of <b>{firm}</b> has been confirmed. The firm and all of its data will be erased "
            f"at <b>{html.escape(erase_words)}</b> (India time), thirty minutes from now. A platform administrator can still stop it "
            "until then.</p>"
            f"<p>{html.escape(WHAT_TO_DOWNLOAD[person.kind])}</p>")
    return f"{firm_name}: the firm is erased in thirty minutes", body


def closed_mail(firm_name: str, done_words: str, person: Person, *, sign_in_kept: bool) -> tuple[str, str]:
    """The third mail, after the delete."""
    firm = html.escape(firm_name)
    sign_in = ("Your sign-in has been kept, because it still opens another firm's records; it no longer opens this firm's."
               if sign_in_kept else "Your sign-in to it has been removed.")
    body = (f"{_greeting(person)}<p>The {PRODUCT_NAME} account of <b>{firm}</b> was permanently deleted at "
            f"<b>{html.escape(done_words)}</b> (India time), with all of its data. {sign_in}</p>")
    return f"{firm_name}: the firm's account has been closed", body


def tell(everyone: Iterable[Person], make, *args, **kwargs) -> Told:
    """Send one mail to each person, built by `make(..., person)`. A failure is counted and logged, and never raised."""
    told = Told()
    for person in everyone:
        try:
            subject, body = make(*args, person, **kwargs)
            if email_service._send(person.email, subject, body):
                told.sent += 1
            else:
                told.failed += 1
        except Exception:                                    # noqa: BLE001 — counted and logged; a mail never stops the delete
            told.failed += 1
            _logger.exception("a firm-closure mail could not be built or sent")
    if told.failed:
        _logger.error("firm-closure mail: %d of %d not sent", told.failed, told.sent + told.failed)
    return told


def sign_ins_to_remove(db, everyone: Iterable[Person]) -> tuple[list[str], list[str]]:
    """After the purge: (accounts to delete, accounts kept). An account is KEPT when it is a platform administrator's, or still
    linked to a row that survived the purge (a staff row of another firm, a portal contact of another firm's client, an employee of
    another firm). Read after the purge, so whatever is left is not this firm's."""
    accounts = sorted({p.auth_user_id for p in everyone})
    if not accounts:
        return [], []
    keep: set[str] = set()
    admins = db.table("platform_admins").select("auth_user_id").in_("auth_user_id", accounts).execute().data or []
    keep |= {str(r["auth_user_id"]) for r in admins if r.get("auth_user_id")}
    for table in ("users", "client_portal_users", "payroll_employees"):
        rows = _still_linked(db, table, accounts)
        keep |= {str(r["auth_user_id"]) for r in rows if r.get("auth_user_id")}
    return [a for a in accounts if a not in keep], sorted(keep)


def _still_linked(db, table: str, accounts: list[str]) -> list[dict]:
    """One literal query per table, so the column guard can read each. ACROSS EVERY FIRM ON PURPOSE, and only after the purge: the
    question is whether the account still opens anything anywhere, and the deleted firm's rows are gone by then, so whatever answers is
    another firm's (tests/fixtures/firm_scope_allowlist.txt names these three)."""
    if table == "users":
        return db.table("users").select("auth_user_id").in_("auth_user_id", accounts).execute().data or []
    if table == "client_portal_users":
        return db.table("client_portal_users").select("auth_user_id").in_("auth_user_id", accounts).execute().data or []
    return privileged_for(db).table("payroll_employees").select("auth_user_id").in_("auth_user_id", accounts).execute().data or []


def remove_sign_ins(db, accounts: Iterable[str]) -> tuple[int, int]:
    """Delete each sign-in account through the auth service's admin door: (removed, not removed). A refusal is counted and logged,
    never raised: the firm is gone either way, and an account left behind opens nothing (its firm's rows are deleted and its
    closed-account marker answers it)."""
    removed = failed = 0
    for account in accounts:
        try:
            db.auth.admin.delete_user(account)
            removed += 1
        except Exception:                                    # noqa: BLE001 — counted and logged; the purge has committed
            failed += 1
            _logger.exception("a sign-in account of a deleted firm could not be removed")
    return removed, failed


def ist_words_now(now: Optional[datetime] = None) -> str:
    from core.ist_clock import ist_now
    from services.platform_purge_request_service import ist_words
    return ist_words(now or ist_now())
