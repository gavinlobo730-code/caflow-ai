"""The central list of due-date extensions, and the one call that moves the obligations an extension covers (POST-B-324,
migration 803).

WHAT THE OWNER DECIDED (29-11-2026)
    One list, kept by the product for every firm; each entry names its notification; an extension moves the due date for every
    client it covers in every firm, and a firm cannot change a statutory date itself. The list ships EMPTY and an entry goes in only
    from a notification that was read. So nothing here holds a date of its own: every extended date is one a person recorded.

WHO
    Claude records an entry in the repository, from the notification read in full (domain/compliance/due_date_extensions.py,
    POST-A-653, the owner's decision of 6 to 7 December 2026); `sync_from_repository` writes it here when the API starts. The
    platform pages read the list and no longer write it; every firm's members read it. The table and the function are the API's alone (migration 803 grants a signed-in session
    nothing), so this module uses the service-role client.

WHERE THE DATE IS MOVED
    In the database, by `public.apply_due_date_extensions`: after an entry is recorded or withdrawn (every firm, that obligation
    type), and after a client's obligations are generated (that client), so a new obligation for a covered period is born with the
    extended date. Mock mode has no list, so nothing is moved.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from core import db_provider
from domain import compliance_engine as ce
from domain.gst.gstin import VALID_STATE_CODES

log = logging.getLogger("caflow.due_date_extensions")

#: Every obligation type the compliance calendar generates (services/compliance_obligation_service), and so the types an
#: extension may name. A test holds this to what the generator writes, so a new type cannot be generated and never be extendable.
EXTENDABLE_OBLIGATION_TYPES: frozenset[str] = frozenset({
    "GSTR1", "GSTR3B", "PMT06", "GSTR9", "GSTR9C", "CMP08", "GSTR4", "GSTR5", "GSTR6", "GSTR7", "GSTR8",
    "TDS24Q", "TDS26Q", "TDS27Q", "TDS27EQ", "TDS_NON_SALARY_DEPOSIT", "TDS_SALARY_DEPOSIT", "TDS_CHALLAN_STATEMENT",
    "EPF_DEPOSIT", "ESI_DEPOSIT", "ESI_FORM_8B", "LABOUR_ANNUAL_RETURN",
    "ITR", "TAX_AUDIT", "ADVANCE_TAX",
    "MCA_ADT1", "MCA_AOC4", "MCA_MGT7", "LLP_FORM_8", "LLP_FORM_11",
    "PT_MH_DEPOSIT", "PT_MH_YEARLY_DEPOSIT", "PT_KA_DEPOSIT", "PT_KA_RETURN", "PT_WB_DEPOSIT", "PT_WB_RETURN", "PT_TN_CHENNAI_DEPOSIT",
    "PT_JH_DEPOSIT", "PT_MP_DEPOSIT", "PT_MP_RETURN", "PT_PB_RETURN", "PT_TR_DEPOSIT",
    *ce.LWF_OBLIGATION_TYPES.values(),
})

class ExtensionRefused(ValueError):
    """An entry that cannot be recorded, with the sentence a person reads."""


def problem_with(*, obligation_type: str, covers_from: date, covers_to: date, state_codes: Optional[list[str]],
                 extended_due_date: date, notification: str, notification_date: date, read_from: str, today: date) -> Optional[str]:
    """What is wrong with an entry, in words, or None. The database's checks hold the same shapes as a second lock."""
    if obligation_type not in EXTENDABLE_OBLIGATION_TYPES:
        return ("That is not an obligation the calendar keeps. It is one of: "
                + ", ".join(sorted(EXTENDABLE_OBLIGATION_TYPES)) + ".")
    if covers_to < covers_from:
        return "The last period it covers cannot be before the first."
    if state_codes is not None:
        if not state_codes:
            return "Name at least one state, or leave the states out for an extension that applies everywhere."
        bad = [s for s in state_codes if s not in VALID_STATE_CODES]
        if bad:
            return f"These are not state codes: {', '.join(bad)}. A state is its two-digit GST code (27 for Maharashtra)."
    if notification_date > today:
        return "The notification's date cannot be after today."
    if extended_due_date < covers_from:
        return "The extended due date cannot be before the first period it covers begins."
    if not 3 <= len(notification.strip()) <= 300:
        return "Cite the notification: its number and the authority that issued it."
    if not 3 <= len(read_from.strip()) <= 500:
        return "Say what was read to record it: the notification itself, where it was published and when it was read."
    return None


def _db():
    return db_provider.service_db_or_none()


def listing(*, include_withdrawn: bool) -> list[dict]:
    """The list, newest recorded first. Mock mode has none."""
    db = _db()
    if db is None:
        return []
    q = db.table("due_date_extensions").select(
        "id, obligation_type, covers_from, covers_to, state_codes, extended_due_date, notification, notification_date, "
        "read_from, recorded_by_email, recorded_at, withdrawn_at, withdrawn_by_email, withdrawn_reason, extends_from")
    if not include_withdrawn:
        q = q.is_("withdrawn_at", None)
    return list((q.order("recorded_at", desc=True).order("id").limit(500).execute().data) or [])


def apply(obligation_type: Optional[str] = None, *, firm_id: Optional[str] = None, client_id: Optional[str] = None) -> int:
    """Move the obligations the live extensions cover (and put back the ones none covers any more); how many changed."""
    db = _db()
    if db is None:
        return 0
    moved = db.rpc("apply_due_date_extensions", {"p_obligation_type": obligation_type, "p_firm_id": firm_id,
                                                 "p_client_id": client_id}).execute().data
    return int(moved or 0)


def apply_for_client(firm_id: str, client_id: str) -> int:
    """After a client's obligations are generated: a new obligation for a covered period takes the extended date at once."""
    return apply(None, firm_id=firm_id, client_id=client_id)


def _key(obligation_type: str, covers_from: str, covers_to: str, states, extended: str, notification: str,
         extends_from: Optional[str] = None) -> tuple:
    return (obligation_type, str(covers_from)[:10], str(covers_to)[:10], tuple(sorted(states)) if states else None,
            str(extended)[:10], " ".join(notification.split()), str(extends_from)[:10] if extends_from else None)


def sync_from_repository(when: str) -> dict:
    """Make the database's list the repository's (POST-A-653): record each entry `domain.compliance.due_date_extensions` holds
    that the list lacks, withdraw each live row the repository no longer holds (kept, with when and why), and move the
    obligations of every type touched, in every firm. Run when the API starts, so a deploy applies a new entry. Returns the counts;
    mock mode does nothing."""
    from domain.compliance.due_date_extensions import EXTENSIONS, RECORDED_BY
    db = _db()
    if db is None:
        return {"recorded": 0, "withdrawn": 0, "moved": 0}
    wanted = {_key(e.obligation_type, e.covers_from.isoformat(), e.covers_to.isoformat(), e.state_codes,
                   e.extended_due_date.isoformat(), e.notification,
                   e.extends_from.isoformat() if e.extends_from else None): e for e in EXTENSIONS}
    live = (db.table("due_date_extensions").select(
        "id, obligation_type, covers_from, covers_to, state_codes, extended_due_date, notification, extends_from")
        .is_("withdrawn_at", None).limit(1000).execute().data) or []
    have = {_key(r["obligation_type"], r["covers_from"], r["covers_to"], r.get("state_codes"), r["extended_due_date"],
                 r["notification"], r.get("extends_from")): r for r in live}
    touched: set[str] = set()
    recorded = withdrawn = 0
    for key, e in wanted.items():
        if key in have:
            continue
        db.table("due_date_extensions").insert({
            "obligation_type": e.obligation_type, "covers_from": e.covers_from.isoformat(),
            "covers_to": e.covers_to.isoformat(), "state_codes": list(e.state_codes) if e.state_codes else None,
            "extended_due_date": e.extended_due_date.isoformat(), "notification": e.notification,
            "notification_date": e.notification_date.isoformat(),
            "read_from": f"{e.source}, read {e.read_on.isoformat()}", "recorded_by_email": RECORDED_BY,
            "extends_from": e.extends_from.isoformat() if e.extends_from else None,
        }).execute()
        recorded += 1
        touched.add(e.obligation_type)
    for key, row in have.items():
        if key in wanted:
            continue
        db.table("due_date_extensions").update({
            "withdrawn_at": when, "withdrawn_by_email": RECORDED_BY,
            "withdrawn_reason": "No longer in the repository's table of extensions (domain/compliance/due_date_extensions.py).",
        }).eq("id", row["id"]).is_("withdrawn_at", None).execute()
        withdrawn += 1
        touched.add(row["obligation_type"])
    moved = sum(apply(t) for t in sorted(touched))
    if recorded or withdrawn:
        log.info("due-date extensions synced from the repository: %d recorded, %d withdrawn, %d obligations moved",
                 recorded, withdrawn, moved)
    return {"recorded": recorded, "withdrawn": withdrawn, "moved": moved}
