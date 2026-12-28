"""What follows from an accepted proposal once its engagement letter is signed (POST-A-201, second slice).

  1. The proposal is accepted, and its letter is drafted (`routers/engagement_letters.write_letter_from_proposal`). Nobody is engaged yet.
  2. The letter is signed, by the client through its link or recorded by the practice, and names a client. `start_work` then records the
     engagement and makes the billing schedule the Partner's terms describe. A letter to a lead waits for the lead to become a client.
  3. The schedule prepares draft invoices on its days; issuing one is still a person's act.

THE BILLING IS A PARTNER'S. The terms are a table of their own (`proposal_billing_terms`, migration 951), written only by a caller who may write
the practice's billing, because a proposal itself may be written by anybody who may write a client. No terms: nothing is billed, and the
practice sets the schedule up by hand as before.

ONCE. The terms are claimed (`started_at`) before the schedule is made, so a letter signed in two windows, or signed and then converted, bills
once. A schedule that could not be made gives its claim back and is said.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from core import db_provider
from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from domain.day_text import day_text
from domain.practice import proposal_terms
from repositories.user_repository import user_repo
from services import billing_service, email_service, practice_mail_service

#: How the sentence of a schedule that was made begins.
BILLING_STARTS = "Billing starts on"
COULD_NOT_BILL = "The billing schedule could not be made from the proposal. Set it up in My practice, Billing."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def mail_the_link(firm_id: str, proposal: dict, to: Optional[str], link: Optional[str]) -> tuple[bool, str]:
    """(sent, what to tell the CA) for a link just made. Nothing is sent while the practice's own mail is switched off, and it says so."""
    address = str(to or "").strip()
    if not address:
        return False, ""
    if not link:
        return False, "It was not mailed: the app's address is not set on this server."
    if not practice_mail_service.mail_enabled():
        return False, "It was not mailed: this server's own mail is switched off. Copy the link and send it yourself."
    try:
        from email_validator import validate_email
        validate_email(address, check_deliverability=False)
    except Exception:                                             # noqa: BLE001
        return False, f"It was not mailed: {address} is not an email address."
    name, reply_to = practice_mail_service.practice_sender(firm_id)
    until = str(proposal.get("valid_until") or "")[:10]
    sent = email_service.send_proposal_link(address, practice_name=name or "Your Chartered Accountant", title=str(proposal.get("title") or "Fee proposal"), link=link,
                                            valid_until=day_text(until) if until else None, sender_name=name, reply_to=reply_to)
    return (True, f"It was mailed to {address}.") if sent else (False, f"It could not be mailed to {address}. Copy the link and send it yourself.")


def _who_to_tell(firm_id: str, proposal: dict) -> list[dict]:
    """The staff of the client it was made to, else the member who wrote it, else the Partners: an answer never lands on nobody, and one about
    a client goes only to somebody who can open that client."""
    if proposal.get("client_id"):
        return practice_mail_service.staff_for_client(firm_id, proposal["client_id"])
    wrote = user_repo.find_by_auth_user_id(str(proposal["created_by"]), firm_id=firm_id) if proposal.get("created_by") else None
    if wrote and wrote.get("is_active") is not False:
        return [wrote]
    return [p for p in user_repo.find_all(firm_id=firm_id, role="Partner") if p.get("is_active") is not False]


def tell_the_firm(proposal: dict, *, accepted: bool) -> int:
    """An in-app notice to whoever follows the proposal, when its client answers it. Never raises: the answer is recorded already."""
    from repositories.notifications_repository import notifications_repo
    told, number, firm_id = 0, proposal.get("proposal_no") or "A proposal", proposal["firm_id"]
    agreed = proposal.get("accepted_option") or {}
    body = (f"{proposal.get('accepted_by_name') or 'The client'} accepted {proposal.get('title')}: {proposal_terms.fee_words(agreed.get('fee_paise'), agreed.get('how_often'))}. "
            "Its engagement letter is drafted; read it and send it for signature." if accepted else
            f"{proposal.get('title')} was declined{': ' + str(proposal['rejected_reason']) if proposal.get('rejected_reason') else '.'}")
    try:
        for person in _who_to_tell(firm_id, proposal):
            notifications_repo.create({
                "firm_id": firm_id, "user_id": person["id"], "client_id": proposal.get("client_id"), "type": "status_changed",
                "title": f"{number} was {'accepted' if accepted else 'declined'}", "body": body[:1000], "severity": "high" if accepted else "medium",
                "action_url": "/pipeline", "metadata": {"proposal_id": str(proposal["id"])}, "is_read": False, "is_archived": False,
            }, db=db_provider.service_db_or_none())
            told += 1
    except Exception as failed:                                   # noqa: BLE001
        capture_soft_failure(failed, operation="proposal_follow_on.tell_the_firm", firm_id=firm_id, proposal_id=proposal.get("id"))
    return told


def set_billing_terms(db: Any, *, firm_id: str, proposal_id: str, service_id: str, sac_code: str, gst_rate: float, set_by: Optional[str]) -> None:
    """Keep how an accepted proposal is billed. The caller has been asked whether they may write the practice's billing."""
    db.table("proposal_billing_terms").insert({"proposal_id": proposal_id, "firm_id": firm_id, "service_id": service_id, "sac_code": sac_code, "gst_rate": gst_rate,
                                               "set_by": set_by}).execute()


def what_became_of(db: Any, firm_id: str, proposals: list[dict], *, with_billing: bool) -> list[dict]:
    """Each proposal with the letter written from it and, for a caller who may read the practice's billing, whether terms are kept and when the
    billing started. For rows the caller has already been let see."""
    ids = [str(p["id"]) for p in proposals]
    if db is None or not ids:
        return [{**p, "letter": None, "billing": None} for p in proposals]
    letters = {str(e["proposal_id"]): {"id": e["id"], "number": e.get("engagement_number"), "status": e.get("status")} for e in (
        db.table("engagements").select("id, proposal_id, engagement_number, status").eq("firm_id", firm_id).eq("is_deleted", False).in_("proposal_id", ids).execute().data or [])}
    terms = {str(t["proposal_id"]): {"started_at": t.get("started_at")} for t in (
        db.table("proposal_billing_terms").select("proposal_id, started_at").eq("firm_id", firm_id).in_("proposal_id", ids).execute().data or [])} if with_billing else {}
    return [{**p, "letter": letters.get(str(p["id"])), "billing": terms.get(str(p["id"]))} for p in proposals]


def _service_type(db: Any, firm_id: str, letter: dict) -> str:
    """What the engagement is for: the letter template's own service, else the letter's title. The conversion of a lead asks the same."""
    if letter.get("template_id"):
        rows = db.table("engagement_templates").select("service_type").eq("id", letter["template_id"]).eq("firm_id", firm_id).limit(1).execute().data or []
        if rows and rows[0].get("service_type"):
            return rows[0]["service_type"]
    return str(letter.get("title") or "").strip() or "General"


def _record_the_engagement(db: Any, firm_id: str, letter: dict, accepted: dict) -> bool:
    """The practice's record of what it is engaged for. False where one already names this letter."""
    if db.table("fee_engagements").select("id").eq("firm_id", firm_id).eq("engagement_letter_id", letter["id"]).limit(1).execute().data:
        return False
    db.table("fee_engagements").insert({
        "firm_id": firm_id, "client_id": letter["client_id"], "service_type": _service_type(db, firm_id, letter), "fee_paise": int(letter.get("fee_amount_paise") or 0),
        "billing_cycle": proposal_terms.BILLING_CYCLE.get(str(accepted.get("how_often") or ""), "Monthly"), "status": "Active",
        "start_date": str(letter.get("start_date") or "")[:10] or ist_today().isoformat(), "engagement_letter_id": letter["id"],
        "notes": f"From the signed engagement letter {letter.get('engagement_number') or ''}".strip()}).execute()
    return True


def _start_billing(db: Any, firm_id: str, letter: dict, accepted: dict) -> Optional[str]:
    """Make the schedule the Partner's terms describe, once. The sentence of what was done, or None where there is nothing to do."""
    what = proposal_terms.billing_terms(accepted)
    if what is None:
        return None
    if letter.get("fee_amount_paise"):
        # THE SIGNED LETTER IS THE AGREEMENT: a fee the CA changed in the draft is the fee billed, how often stays the proposal's.
        what["amount_paise"] = int(letter["fee_amount_paise"])
    claimed = (db.table("proposal_billing_terms").update({"started_at": _now(), "updated_at": _now()}).eq("proposal_id", letter["proposal_id"]).eq("firm_id", firm_id)
               .is_("started_at", "null").execute().data or [])
    if not claimed:
        return None
    terms = claimed[0]
    first_day = str(letter.get("start_date") or "")[:10] or ist_today().isoformat()
    try:
        made = billing_service.create_schedule(firm_id, {
            **what, "client_id": letter["client_id"], "service_id": terms["service_id"], "sac_code": terms["sac_code"], "gst_rate": float(terms["gst_rate"]),
            "next_run_date": first_day, "engagement_letter_id": letter["id"]}, terms.get("set_by"))
    except Exception as failed:                                   # noqa: BLE001
        capture_soft_failure(failed, operation="proposal_follow_on.start_billing", firm_id=firm_id, proposal_id=letter["proposal_id"])
        db.table("proposal_billing_terms").update({"started_at": None, "updated_at": _now()}).eq("proposal_id", letter["proposal_id"]).eq("firm_id", firm_id).execute()
        return COULD_NOT_BILL
    db.table("proposal_billing_terms").update({"schedule_id": made["id"], "updated_at": _now()}).eq("proposal_id", letter["proposal_id"]).eq("firm_id", firm_id).execute()
    return (f"{BILLING_STARTS} {day_text(first_day)}: {proposal_terms.fee_words(what['amount_paise'], what['cadence'])}, as draft invoices in My practice, Billing.")


def start_work(firm_id: str, letter: dict, *, engagement_recorded: bool = False) -> list[str]:
    """Start what a signed letter agreed, where it came from an accepted proposal and names a client. The sentences of what was done.

    Never raises: the letter is signed whatever becomes of this, and what could not be done is said."""
    if letter.get("status") != "Signed" or not letter.get("proposal_id") or not letter.get("client_id"):
        return []
    db = db_provider.service_db_or_none()
    if db is None:
        return []
    said: list[str] = []
    try:
        rows = db.table("proposals").select("id, accepted_option").eq("id", letter["proposal_id"]).eq("firm_id", firm_id).limit(1).execute().data or []
        accepted = (rows[0].get("accepted_option") if rows else None) or {}
        if not engagement_recorded and _record_the_engagement(db, firm_id, letter, accepted):
            said.append("The engagement is recorded for the client.")
        billed = _start_billing(db, firm_id, letter, accepted)
        if billed:
            said.append(billed)
    except Exception as failed:                                   # noqa: BLE001
        capture_soft_failure(failed, operation="proposal_follow_on.start_work", firm_id=firm_id, engagement_id=letter.get("id"))
        said.append("What the proposal agreed could not be started by itself. Record the engagement and its billing by hand.")
    return said
