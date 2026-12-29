"""A client's own look for its own invoices: kept, read for the page and the mail, and shown on a sample (POST-B-207).

THE CALLER HAS ASKED whether the person may act on the client. The bank account is read under the firm AND the client, so an id of another client's account prints nothing.
A look that cannot be read costs the invoice its look and never the invoice: every particular the law asks for is on the page without it.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for
from core.observability import capture_soft_failure
from core.storage_door import storage_folder
from core.uploads import AcceptedUpload, safe_path_segment
from domain.branding import client_invoice as rule
from services.audit_service import log_event

_logger = logging.getLogger(__name__)
BUCKET, FOLDER = "Documents", "invoice-logo"
LOGO_TYPES = ("png", "jpg", "jpeg", "webp")
LOGO_MAX_BYTES = 2_000_000

THE_PRACTICE = "The practice's own invoices take their look from Settings, under Branding, Invoice settings and Invoice templates."


def held_look(db: Any, firm_id: str, client_id: str) -> dict:
    return ((privileged_for(db).table("client_invoice_looks")
             .select("id, logo_path, tagline, accent_colour, bank_account_id, upi_id, footer_text, mail_opening, updated_at")
             .eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute()).data or [{}])[0]


def _accounts_to_pay_into(db: Any, firm_id: str, client_id: str) -> list[dict]:
    return (privileged_for(db).table("bank_accounts").select("id, bank_name, account_no, ifsc, is_active")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("is_active", True).order("bank_name").execute()).data or []


def _the_client(db: Any, firm_id: str, client_id: str) -> dict:
    return ((privileged_for(db).table("clients").select("id, legal_name, client_name, is_internal").eq("firm_id", firm_id).eq("id", client_id).limit(1).execute()).data or [{}])[0]


def _refuse_the_practice(db: Any, firm_id: str, client_id: str) -> None:
    if _the_client(db, firm_id, client_id).get("is_internal"):
        raise HTTPException(status_code=422, detail=THE_PRACTICE)


def _logo_folder(firm_id: str, client_id: str):
    return storage_folder(BUCKET, firm_id, client_id, FOLDER)


def _logo_bytes(firm_id: str, client_id: str, look: Mapping[str, Any]) -> Optional[bytes]:
    if not look.get("logo_path"):
        return None
    try:
        return _logo_folder(firm_id, client_id).download(str(look["logo_path"]))
    except Exception as gone:  # noqa: BLE001 - an invoice without its logo is still the invoice
        capture_soft_failure(gone, operation="client_invoice_look.logo", firm_id=firm_id, client_id=client_id)
        return None


def branding_for(db: Any, firm_id: str, client: Mapping[str, Any]) -> dict:
    """What `build_sales_invoice_pdf` prints of the client's own, or {} where it keeps nothing or it could not be read."""
    client_id = str(client.get("id") or "")
    try:
        look = held_look(db, firm_id, client_id)
        account = next((a for a in _accounts_to_pay_into(db, firm_id, client_id) if str(a["id"]) == str(look["bank_account_id"])), None) if look.get("bank_account_id") else None
    except Exception as unread:  # noqa: BLE001 - see the module's own words
        capture_soft_failure(unread, operation="client_invoice_look.read", firm_id=firm_id, client_id=client_id)
        return {}
    return rule.branding_of(look, account, holder=str(client.get("legal_name") or client.get("client_name") or ""), logo=_logo_bytes(firm_id, client_id, look))


def wording_of(db: Any, firm_id: str, client_id: str, values: Mapping[str, Any]) -> Optional[str]:
    """The client's own opening for the mail that carries an invoice, as HTML, or None for the usual words."""
    try:
        return rule.opening_of(held_look(db, firm_id, client_id), values)
    except Exception as unread:  # noqa: BLE001 - the mail goes in its usual words
        capture_soft_failure(unread, operation="client_invoice_look.wording", firm_id=firm_id, client_id=client_id)
        return None


def look_for_the_screen(db: Any, firm_id: str, client_id: str) -> dict[str, Any]:
    client, look = _the_client(db, firm_id, client_id), held_look(db, firm_id, client_id)
    accounts = _accounts_to_pay_into(db, firm_id, client_id)
    chosen = look.get("bank_account_id")
    return {
        "look": {k: look.get(k) for k in ("tagline", "accent_colour", "bank_account_id", "upi_id", "footer_text", "mail_opening")}, "has_logo": bool(look.get("logo_path")),
        "accounts": [{"id": a["id"], "label": rule.account_label(a), "has_ifsc": bool(a.get("ifsc"))} for a in accounts],
        "account_switched_off": bool(chosen) and all(str(a["id"]) != str(chosen) for a in accounts),
        "fields": [{"name": name, "label": label} for name, label in rule.MAIL_FIELDS.items()], "practice": THE_PRACTICE if client.get("is_internal") else None,
    }


def keep_look(db: Any, current_user: dict, client_id: str, said: dict[str, Optional[str]]) -> dict[str, Any]:
    firm_id = str(current_user.get("firm_id") or "")
    _refuse_the_practice(db, firm_id, client_id)
    row = {k: rule.tidy(v) for k, v in said.items()}
    problem = rule.look_problem(row)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    if row.get("bank_account_id") and all(str(a["id"]) != row["bank_account_id"] for a in _accounts_to_pay_into(db, firm_id, client_id)):
        raise HTTPException(status_code=422, detail="Choose one of this client's own bank accounts that is in use.")
    before = held_look(db, firm_id, client_id)
    privileged_for(db).table("client_invoice_looks").upsert({
        "firm_id": firm_id, "client_id": client_id, "tagline": row.get("tagline"), "accent_colour": row.get("accent_colour"), "bank_account_id": row.get("bank_account_id"),
        "upi_id": row.get("upi_id"), "footer_text": row.get("footer_text"), "mail_opening": row.get("mail_opening"), "updated_by": current_user.get("id"),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }, on_conflict="client_id").execute()
    log_event(firm_id, "client_invoice_look", client_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={k: before.get(k) for k in row}, new_data=row, metadata={"client_id": client_id})
    return look_for_the_screen(db, firm_id, client_id)


def keep_logo(db: Any, current_user: dict, client_id: str, logo: Optional[AcceptedUpload]) -> dict[str, Any]:
    """Store the logo, or take it away. The new file is in place before the row names it, and the old one goes only after."""
    firm_id = str(current_user.get("firm_id") or "")
    _refuse_the_practice(db, firm_id, client_id)
    before, store, path = held_look(db, firm_id, client_id).get("logo_path"), _logo_folder(firm_id, client_id), None
    if logo:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
        path = "/".join([firm_id, safe_path_segment(client_id, field="client_id"), FOLDER, f"{stamp}_{logo.storage_name}"])
        if getattr(store.upload(path, logo.content, logo.content_type), "error", None):
            raise HTTPException(status_code=502, detail="The logo could not be stored. Nothing was changed; try again.")
    privileged_for(db).table("client_invoice_looks").upsert({
        "firm_id": firm_id, "client_id": client_id, "logo_path": path, "updated_by": current_user.get("id"), "updated_at": datetime.now(timezone.utc).isoformat(),
    }, on_conflict="client_id").execute()
    log_event(firm_id, "client_invoice_look", client_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"logo": bool(before)}, new_data={"logo": bool(path)}, metadata={"client_id": client_id})
    if before and before != path:
        try:
            store.remove([before])
        except Exception as left:  # noqa: BLE001 - the look is saved; a file nothing names is reported, not told to the person
            capture_soft_failure(left, operation="client_invoice_look.old_logo", firm_id=firm_id, client_id=client_id)
    return look_for_the_screen(db, firm_id, client_id)
