"""A customer of a client, added once: the same GSTIN or PAN answers with the one already there."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional
from domain.gst.gstin import problem_with as gstin_problem
from fastapi import HTTPException
from pydantic import ValidationError as PydanticValidationError
from domain.party_duplicates import possible_duplicates, same_party_sentence
from models.common import api_response
from models.parties import CustomerIn
from core.authz import assert_client_access
from core.exceptions import refuse_after_rollback
from services.audit_service import log_event
from services.timeline_service import timeline_service
from core.ist_clock import ist_fy_label
from core.observability import capture_posting_failure
from core.db_provider import privileged_for

_logger = logging.getLogger("caflow.customers")


def _norm(v: Optional[str]) -> str:
    """Normalise an identifier for comparison (trim + upper). GSTIN/PAN are
    canonically uppercase, so case never distinguishes two real records."""
    return (v or "").strip().upper()


def _match_existing(candidates: list[dict], gstin: str, pan: str) -> Optional[dict]:
    """Master-data duplicate detection.

    Match priority (CAFLOW customer-module spec):
      1) GSTIN — CGST Act §25: a GSTIN uniquely identifies a registration.
      2) PAN   — IT Act §139A: identifies the entity, used only when no GSTIN.
    Only ACTIVE customers block creation: a previously deactivated namesake must
    never prevent re-creating the customer. Returns the matched row or None.
    """
    if gstin:
        for c in candidates:
            if c.get("is_active", True) and _norm(c.get("gstin")) == gstin:
                return c
        return None
    if pan:
        for c in candidates:
            if c.get("is_active", True) and _norm(c.get("pan")) == pan:
                return c
    return None


def add_customer(data: CustomerIn, current_user: dict) -> dict:
    """Add one customer to a client, or answer with the one already there under the same GSTIN or PAN."""
    try:
        # task #231 audit finding: client_id was never checked against the
        # caller's firm — a customer could be created stamped with the
        # caller's OWN firm_id but pointing at ANOTHER firm's client_id,
        # corrupting that firm's customer list and, if opening_balance_paise
        # was set, leaking that firm's real opening balances into a journal
        # the caller's own firm can post (see opening_balance_service's
        # _fetch_masters, now also firm-scoped as defense-in-depth).
        assert_client_access(current_user, data.client_id)
        payload = data.model_dump()
        payload["firm_id"] = current_user.get("firm_id")
        payload["is_active"] = True
        payload["created_at"] = datetime.now(timezone.utc).isoformat()
        data = payload

        # ── Duplicate guard (master-data integrity) ─────────────────────────
        # Never silently create a second customer that matches an existing active
        # one by GSTIN (preferred) or PAN for the same client. Re-importing the
        # same file must NOT create duplicates. When a match is found we return
        # the EXISTING record flagged duplicate=True (no insert), so the caller
        # can report it as "already exists / skipped".
        gstin = _norm(data.get("gstin"))
        pan = _norm(data.get("pan"))
        # Shape AND check digit (CGST Act s.25). The shape alone accepts every
        # transposition inside the PAN, and a customer's GSTIN is what puts the
        # supply into THEIR GSTR-2B — get it wrong and the recipient never sees
        # the credit, correctable only by an amendment inside the s.37(3)
        # window. Caught here, it costs a keystroke.
        problem = gstin_problem(gstin)
        if problem:
            raise HTTPException(status_code=422, detail=problem)
        client_id = data.get("client_id")
        firm_id = data.get("firm_id")

        from core.supabase_client import get_supabase
        db = get_supabase()
        # ONE read serves both questions — the GSTIN/PAN guard and the PUR-32
        # name resemblance ask the same population, so a second query would be
        # a second cross-region round trip for rows already in hand.
        active_resp = (
            db.table("customers")
            .select("*")
            .eq("client_id", client_id)
            .eq("firm_id", firm_id)
            .eq("is_active", True)
            .execute()
        )
        active_customers = active_resp.data or []
        if gstin or pan:
            existing = _match_existing(active_customers, gstin, pan)
            if existing:
                return api_response(True, {**existing, "duplicate": True,
                                  "duplicate_reason": same_party_sentence("customer", existing, gstin, pan)})
        # PUR-32. The customer is created exactly as asked; a name is not an
        # identifier — see domain/party_duplicates.
        resemblances = possible_duplicates(data.get("name"), active_customers)
        from services.opening_balance_service import refuse_an_undated_opening
        refuse_an_undated_opening(db, firm_id, client_id, data.get("opening_balance_paise"), data.get("opening_balance_date"))

        resp = privileged_for(db).table("customers").insert(data).execute()
        customer = resp.data[0] if resp.data else data
        customer_id = customer.get("id", "")

        # Auto-sync opening balances to the GL — no manual "post" step. Only when an
        # opening balance was actually entered. Idempotent regenerate; if it fails we
        # roll back the just-created customer so the books never go partial.
        if int(data.get("opening_balance_paise") or 0) != 0:
            try:
                from services.opening_balance_service import post_opening_balances, AR
                # journal_entries.created_by FKs to public.users.id (the INTERNAL id),
                # NOT the Supabase auth id. current_user carries both — use "id".
                post_opening_balances(firm_id, client_id, created_by=current_user.get("id"),
                                      scope=frozenset({AR}))
            except Exception as sync_err:
                _logger.error("create_customer opening-balance sync failed; rolling back: %s", sync_err)
                try:
                    privileged_for(db).table("customers").delete().eq("id", customer_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
                except Exception as swallowed:
                    capture_posting_failure(swallowed, operation="customer.create_rollback", firm_id=firm_id, customer_id=customer_id)
                # a deliberate refusal (a closed year) keeps its own status and sentence; the customer is rolled back first
                refuse_after_rollback(sync_err, "Unable to save customer. Please try again.")

        log_event(
            data["firm_id"], "customer", customer_id,
            "create", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"), new_data=customer,
        )
        timeline_service.log_timeline_event(
            client_id=data.get("client_id", ""),
            firm_id=data.get("firm_id", ""),
            financial_year=ist_fy_label(),
            category="accounting",
            event_type="customer_created",
            title=f"Customer {data.get('name', '')} added",
            description="New customer added to the system.",
            severity="info",
            entity_type="customer",
            entity_id=customer_id,
            actor_id=current_user.get("auth_user_id"),
            actor_name=current_user.get("email"),
        )
        return api_response(True, {
            **customer,
            "possible_duplicates": [d.as_dict() for d in resemblances]})
    except HTTPException:
        raise
    except PydanticValidationError as e:
        # Surface specific field-level validation errors to the caller
        msgs = "; ".join(
            err["msg"] for err in e.errors()
        )
        _logger.warning("create_customer validation: %s", msgs)
        raise HTTPException(status_code=422, detail=msgs) from e
    except Exception as e:
        err_str = str(e)
        _logger.error("create_customer: %s", err_str)
        # Surface DB constraint violations (duplicate GSTIN, missing FK, etc.)
        if "duplicate" in err_str.lower() or "unique" in err_str.lower():
            raise HTTPException(status_code=409, detail="A customer with this GSTIN already exists.") from e
        if "foreign key" in err_str.lower() or "violates" in err_str.lower():
            raise HTTPException(status_code=422, detail="Invalid client reference. Please refresh and try again.") from e
        raise HTTPException(status_code=500, detail="Unable to complete customer operation. Please try again.") from e
