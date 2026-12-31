"""GSTR-9 and GSTR-9C: the year put together from its own returns, with the CA's figures for the rows those do not give."""

from __future__ import annotations


import logging
from datetime import datetime
from typing import Optional
from fastapi import HTTPException
from models.common import api_response
from core.authz import assert_client_access
from core.ist_clock import ist_today
from domain.validators import validate_gstin
from services.audit_service import log_event
from services.timeline_service import timeline_service
from services.period_validation_service import period_validation_service
from models.fy import FYLabel
from models.gst_workspace_requests import GSTR9FromWorkingIn, GSTR9In, GSTR9WorkingIn
from services.gst_workspace import return_desk

_logger = logging.getLogger("caflow.gst_workspace")


def compute_gstr9(*, client_id: str, financial_year: FYLabel, gstin: Optional[str], current_user: dict):
    """The annual return's working, consolidated from the year's own returns.

    CGST Act s.44 with Rule 80(1): the annual return consolidates the financial
    year's GSTR-1 and GSTR-3B, and the portal opens FORM GSTR-9 once every one
    of them is furnished. So this reads twenty-four header rows and their stored
    payloads — never a year of transactions — and says which months are
    outstanding rather than presenting eleven months as twelve.

    `gstin` selects the REGISTRATION (GST-20): a client may hold several, each
    files its own annual return, and omitting it means the primary.

    The CA's own figures for the rows the monthly returns do not carry
    (POST-A-630) are the year's GSTR-9 draft's, if it holds any; POST
    /gstr9/working takes them typed.

    Writes nothing and transmits nothing.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    return _gstr9_working(current_user, client_id, financial_year, gstin, None)


def _gstr9_working(current_user: dict, client_id: str, financial_year: str, gstin: Optional[str],
                   sent: Optional[dict]) -> dict:
    """The year's working, built with the figures sent or, none sent, the year's draft's own (POST-A-630), saying which."""
    from services import gstr9_service
    from core.supabase_client import get_supabase
    from services import client_gst_registration_service as regs
    from services import late_credit_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    registration = regs.resolve(db, firm_id, client_id, gstin)
    if sent is not None:
        figures, source = sent, "sent"
    else:
        figures = gstr9_service.saved_figures(db, firm_id, client_id, financial_year, registration.gstin)
        source = "saved draft" if figures else "none"
    working = gstr9_service.build(db, firm_id, client_id, financial_year=financial_year,
                                  gstin=registration.gstin, inputs=gstr9_service.inputs_from(figures))
    books_say = late_credit_service.beside_the_figures(db, firm_id, client_id, financial_year, registration.gstin)
    return api_response(True, {**working, "figures": figures or {}, "figures_from": source,
                               "figure_rows": gstr9_service.figure_rows(financial_year, working, figures, books_say)})


def compute_gstr9_with_figures(*, data: GSTR9WorkingIn, current_user: dict):
    """The annual return's working with the CA's own figures for the rows the monthly returns do not carry (POST-A-630).

    The same working as GET /gstr9/compute (CGST Act s.44 with Rule 80(1); the form of Notification 13/2025-Central Tax from FY
    2024-25), built with Table 6B's split into inputs, capital goods and input services, 8C, and from FY 2024-25 6A1 and 8H1,
    each by tax head. Figures sent are used; none sent, the year's GSTR-9 draft's own are, if it holds any; and `figures_from`
    says which. A figure not stated stays a named gap, never a nil. Writes nothing and transmits nothing: it is a POST only
    because the figures travel in the body.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, data.client_id)
    return _gstr9_working(current_user, data.client_id, data.financial_year, data.gstin,
                          data.figures.stored() if data.figures is not None else None)


def compute_gstr9c(*, client_id: str, financial_year: FYLabel, gstin: Optional[str], current_user: dict):
    """FORM GSTR-9C for one financial year — the audited-books reconciliation
    a registered person above the notified turnover files alongside GSTR-9
    (CGST s.44, Rule 80(3), GST-25). Built from the CA-recorded reconciling
    figures under `/api/gstr9c/*` plus the already-built GSTR-9 for the same
    registration and year.

    `gstin` selects the registration (GST-20); omitting it means the primary.

    `threshold_table` and `self_certification_from_fy` on the response are
    REFERENCE ONLY — see domain/gst/gstr9c.py — this endpoint never places a
    client in a band or decides whether the form is required.

    Reads and writes nothing but this request.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import gstr9c_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    try:
        return gstr9c_service.gstr9c_statement(
            db, firm_id, client_id, financial_year, gstin)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def save_gstr9(*, data: GSTR9In, current_user: dict):
    """
    Save GSTR-9 annual return draft.
    CGST Act §44: Annual return to be filed by 31st December following FY end.
    All amounts in integer paise.
    """
    try:
        firm_id   = current_user.get("firm_id")
        client_id = data.client_id
        # task #231 audit finding: the existing "F4 fix" below only scoped
        # the update-if-exists lookup by firm_id — it stopped a cross-firm
        # OVERWRITE of an existing draft, but a first-time save for another
        # firm's client_id still inserted unchecked. Close that too.
        assert_client_access(current_user, client_id)
        fy        = data.financial_year  # e.g. "2025-26"
        gstin     = data.gstin.strip().upper()
        err = validate_gstin(gstin)
        if err:
            raise HTTPException(status_code=422, detail=err)

        # CGST Act §44 — GSTR-9 is annual; use April 1 of the FY for period validation
        fy_start_year = int(fy.split("-")[0]) if fy else ist_today().year
        period_validation_service.validate_posting_date(firm_id or "", f"{fy_start_year}-04-01")

        payload = {
            "firm_id":              firm_id,
            "client_id":            client_id,
            "financial_year":       fy,
            "period":               f"FY{fy}",
            "return_type":          "gstr9",
            "gstin":                gstin,
            "status":               "draft",
            "payload_json":         data.payload_json,
            "summary_json":         data.summary_json,
            "total_taxable_paise":  data.total_taxable_paise,
            "total_igst_paise":     data.total_igst_paise,
            "total_cgst_paise":     data.total_cgst_paise,
            "total_sgst_paise":     data.total_sgst_paise,
            "total_tax_paise":      data.total_tax_paise,
            "created_at":           datetime.utcnow().isoformat(),
        }

        db = return_desk._return_writer()
        # CGST Act §44: GSTR-9 unique per client, registration and FY. F4 fix: also scope by
        # firm_id -- without it, a firm that merely knew/guessed another
        # firm's client_id could overwrite that firm's existing annual return
        # draft via this same "update if exists" path.
        # And by the registration (POST-A-756): each GSTIN files its own annual return, so a second registration's save must not
        # replace the first's draft.
        existing = (db.table("gstr1_returns").select("id, status").eq("client_id", client_id)
                    .eq("financial_year", fy).eq("return_type", "gstr9").eq("gstin", gstin)
                    .eq("firm_id", firm_id).limit(1).execute())
        if existing.data:
            # A filed annual return is not rewritten (CGST §44): the save below writes `draft` over whatever the
            # row held, so a submitted GSTR-9 came back as an unfiled draft with its ARN still on the row.
            prior = existing.data[0]
            if prior.get("status") == "submitted":
                raise HTTPException(
                    status_code=422,
                    detail=f"GSTR-9 for {fy} has already been filed and cannot be changed.")
            refusal = return_desk._approval_needed_to_change(current_user, prior)
            if refusal:
                raise HTTPException(status_code=403, detail=refusal)
            # New figures are not the ones that were approved.
            payload["ca_approved_by"] = None
            payload["ca_approved_at"] = None
            # Update existing draft
            upd = db.table("gstr1_returns").update(payload).eq("id", existing.data[0]["id"]).execute()
            rec = upd.data[0] if upd.data else {**payload, "id": existing.data[0]["id"]}
        else:
            ins = db.table("gstr1_returns").insert(payload).execute()
            rec = ins.data[0] if ins.data else payload

        log_event(
            firm_id or "", "gstr9_return", rec.get("id", ""),
            "create", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"), new_data=rec,
        )
        timeline_service.log(
            client_id, "gst", "GSTR-9 Draft Saved",
            f"Annual return draft for FY {fy} saved",
            "info", firm_id=firm_id or "",
            entity_type="gstr9_return", entity_id=rec.get("id", ""),
            actor_id=current_user.get("auth_user_id"),
        )
        return rec
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("save_gstr9: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from e


#: The row of the working the draft's headline figures are read from: GSTR-9 Table 4N, "Supplies and advances on which tax is to be
#: paid (H + M above)", the year's taxable outward supplies and the tax on them, as the notified form names it.
GSTR9_HEADLINE_ROW = "4N"


def save_gstr9_working(*, data: GSTR9FromWorkingIn, current_user: dict):
    """Save the year's annual return working as its draft, built HERE from the year's own returns (CGST Act s.44 with Rule 80(1)).

    The draft is never figures a screen sends: the server builds the working (`gstr9_service.build`, the same one the working tab
    shows) and stores it, with the headline figures read off Table 4N. It is refused, in words naming the months, while any month of
    the year lacks a furnished GSTR-1 or GSTR-3B, because the portal opens GSTR-9 only once every one is furnished and eleven months
    saved as twelve would be a wrong return. Saving again replaces an unfiled draft, as `save_gstr9` does, and a filed one is not
    rewritten. Nothing is transmitted.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, data.client_id)
    from core.supabase_client import get_supabase
    from services import client_gst_registration_service as regs
    from services import gstr9_service
    db = get_supabase()
    firm_id = current_user.get("firm_id")
    registration = regs.resolve(db, firm_id, data.client_id, data.gstin)
    figures = data.figures.stored() if data.figures is not None else gstr9_service.saved_figures(
        db, firm_id, data.client_id, data.financial_year, registration.gstin)
    working = gstr9_service.build(db, firm_id, data.client_id, financial_year=data.financial_year, gstin=registration.gstin,
                                  inputs=gstr9_service.inputs_from(figures))
    if not working.get("is_complete"):
        # The months outstanding, in the builder's own words for each return.
        import re as _re
        said = " ".join(str(g) for g in (working.get("gaps") or []))
        outstanding = " ".join(_re.findall(r"GSTR-(?:1|3B) outstanding: [^.]*\.", said))
        raise HTTPException(status_code=422, detail=(
            f"The GSTR-9 for {data.financial_year} cannot be saved yet: the portal opens it only once every month's GSTR-1 and "
            f"GSTR-3B are furnished. {outstanding}".strip()))
    headline = next((r for r in (working.get("tables") or {}).get("4", []) if r.get("code") == GSTR9_HEADLINE_ROW), None) or {}
    igst, cgst, sgst, cess = (int(headline.get(k) or 0) for k in ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise"))
    return save_gstr9(data=GSTR9In(
        client_id=data.client_id, financial_year=data.financial_year, gstin=registration.gstin,
        payload_json={"tables": working.get("tables"), "hsn": working.get("hsn"), "hsn_inward": working.get("hsn_inward"), "months": working.get("months")},
        summary_json={"headline_row": GSTR9_HEADLINE_ROW, "gaps": working.get("gaps") or [], "source": working.get("source"),
                      # The CA's annual figures the draft was built with (POST-A-630), read back by the working on the next visit.
                      "ca_figures": figures or {}},
        total_taxable_paise=int(headline.get("txval_paise") or 0), total_igst_paise=igst, total_cgst_paise=cgst,
        total_sgst_paise=sgst, total_tax_paise=igst + cgst + sgst + cess), current_user=current_user)


def get_gstr9(*, client_id: str, financial_year: FYLabel, gstin: Optional[str] = None, current_user: dict):
    """
    Retrieve saved GSTR-9 draft for a client, a registration and a financial year.
    CGST Act §44: Annual return filed by 31st December following FY end, by each
    registered person, so each GSTIN has its own (migration 390 keys the store on
    it). With no GSTIN named, a client with drafts for several registrations is
    answered with the main registration's (POST-A-756).
    """
    assert_client_access(current_user, client_id)
    wanted = gstin.strip().upper() if gstin else None
    try:

        from core.supabase_client import get_supabase
        db = get_supabase()
        # F4 fix: scope by firm_id too -- otherwise any firm that knew/guessed
        # another firm's client_id could read that firm's annual return draft.
        query = (
            db.table("gstr1_returns")
            .select("*")
            .eq("client_id", client_id)
            .eq("financial_year", financial_year)
            .eq("return_type", "gstr9")
            .eq("firm_id", current_user.get("firm_id"))
        )
        if wanted:
            query = query.eq("gstin", wanted)
        rows = query.limit(50).execute().data or []
        if not wanted and len(rows) > 1:
            from services import client_gst_registration_service as regs
            main = regs.resolve(db, current_user.get("firm_id"), client_id, None).gstin
            rows = [r for r in rows if r.get("gstin") == main]
        return rows[0] if rows else None
    except HTTPException:
        raise
    except Exception as e:
        _logger.error("get_gstr9: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from e
