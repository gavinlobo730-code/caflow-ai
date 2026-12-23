"""
Module 9.0 / M2 — Server-side, authorization-scoped global search.

Replaces the previous client-side Supabase search (which was firm-scoped only and
disclosed any client's name/PAN/GSTIN to any staff member). Every result is
filtered through core.authz so a user can only discover entities for clients they
are authorized to access — an unassigned client never appears in results or
autocomplete.

And what a KIND of result needs is what its own screen needs (`KIND_NEEDS`, POST-B-287). The route asks for the client list alone, so
until 24-12-2026 a member a Partner had blocked from accounting still read the narrations of the journals by searching for them.
"""
import os
from fastapi import APIRouter, Depends, HTTPException, Query

from models.common import api_response
from core.permissions import can_user, rbac
from core.authz import can_see_lead, effective_client_ids, scope_query_to_leads, visible_lead_ids
from repositories.client_repository import client_repo
from core import db_provider
from core.observability import capture_soft_failure

router = APIRouter(prefix="/api/search", tags=["search"])

_USE_MOCK = not os.environ.get("SUPABASE_URL")


_db = db_provider.request_db

#: Each kind of result and the permission its own screen asks. A kind that is not here cannot be returned.
KIND_NEEDS = {
    "clients": ("client", "read"),
    "accounts": ("accounting", "read"),
    "journals": ("accounting", "read"),
    "leads": ("client", "read"),
    "engagements": ("engagement", "read"),
    "tasks": ("task", "read"),
    "documents": ("document", "read"),
    "dsc": ("dsc", "read"),
    "knowledge": ("knowledge", "read"),
}

#: How many of one kind a search answers with.
MOST_OF_A_KIND = 8


def _articles_found(current_user: dict, query: str) -> list[dict]:
    """The knowledge-base articles that hold every word, in the title or the current text, as the knowledge service lets this person read
    them: the firm's and a department's, and a client's where the client is theirs (the internal practice's are a Partner's)."""
    from services import knowledge_service
    if not can_user(current_user, *KIND_NEEDS["knowledge"]):
        return []
    try:
        found = knowledge_service.search_articles(current_user, query, every_scope=True)[:MOST_OF_A_KIND]
    except HTTPException:
        return []        # more words than an article search takes (its own refusal): the other kinds answer
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="search.knowledge", firm_id=current_user.get("firm_id"))
        return []
    out = []
    for a in found:
        client_id = a.get("client_id")
        where = "Client article" if client_id else (a.get("department") or "Firm article")
        out.append({
            "id": a.get("id"), "category": "knowledge", "title": a.get("title") or "—",
            "subtitle": where if "title" in (a.get("matched_in") or ["title"]) else f"{where} · in its text",
            "href": f"/clients/{client_id}/knowledge?article={a.get('id')}" if client_id else f"/knowledge?article={a.get('id')}",
        })
    return out


def _in_scope(eff, client_id) -> bool:
    """Assignment-scope gate. eff is None ⇒ firm-wide (no extra filter).
    Entities without a client association (client_id falsy) are always included
    for firm staff — they are firm-level resources, not client-scoped."""
    if eff is None:
        return True
    if not client_id:
        return True
    return str(client_id) in eff


# ── Leads (pipeline) — a Partner's all, anybody else's their own (core.authz.can_see_lead); a converted one by its client too ──
def _leads_found(current_user: dict, query: str, eff) -> list[dict]:
    """The pipeline's leads that hold the words."""
    firm_id, ql, results = current_user.get("firm_id"), query.lower(), []
    try:
        leads: list[dict] = []
        if _USE_MOCK or not firm_id:
            from routers.lifecycle import _MOCK_LEADS
            leads = [l for l in _MOCK_LEADS if l.get("firm_id") == firm_id]
        else:
            like = f"%{query}%"
            lr = (scope_query_to_leads(_db().table("leads")
                                       .select("id, company_name, contact_name, email, phone, stage, converted_client_id, assigned_to, created_by")
                                       .eq("firm_id", firm_id), current_user)
                  .or_(f"company_name.ilike.{like},contact_name.ilike.{like},"
                       f"email.ilike.{like},phone.ilike.{like}")
                  .limit(8).execute())
            leads = lr.data or []
        count = 0
        for l in leads:
            if not _in_scope(eff, l.get("converted_client_id")) or not can_see_lead(current_user, l):
                continue
            hay = " ".join(str(l.get(k, "")) for k in
                           ("company_name", "contact_name", "email", "phone")).lower()
            if ql in hay:
                results.append({
                    "id": l.get("id"),
                    "category": "leads",
                    "title": l.get("company_name") or l.get("contact_name") or "—",
                    "subtitle": l.get("stage") or l.get("email") or "",
                    "href": "/pipeline",
                })
                count += 1
            if count >= 8:
                break
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="search.leads", firm_id=firm_id)
    return results


# ── Engagement letters — by their client, or by their lead before there is one ──────
def _letters_found(current_user: dict, query: str, eff) -> list[dict]:
    """The engagement letters that hold the words."""
    firm_id, ql, results = current_user.get("firm_id"), query.lower(), []
    try:
        engagements: list[dict] = []
        if _USE_MOCK or not firm_id:
            from routers.engagement_letters import _MOCK_ENGAGEMENTS
            engagements = [e for e in _MOCK_ENGAGEMENTS if e.get("firm_id") == firm_id]
        else:
            like = f"%{query}%"
            er = (_db().table("engagements")
                  .select("id, title, engagement_number, recipient_name, status, client_id, lead_id")
                  .eq("firm_id", firm_id)
                  .or_(f"title.ilike.{like},engagement_number.ilike.{like},"
                       f"recipient_name.ilike.{like}")
                  .limit(8).execute())
            engagements = er.data or []
        leads_seen = visible_lead_ids(current_user, [e.get("lead_id") for e in engagements if not e.get("client_id")],
                                      None if _USE_MOCK else _db())
        count = 0
        for e in engagements:
            if not _in_scope(eff, e.get("client_id")):
                continue
            if leads_seen is not None and not e.get("client_id") and e.get("lead_id") and str(e["lead_id"]) not in leads_seen:
                continue   # a letter to a prospect follows the prospect
            hay = " ".join(str(e.get(k, "")) for k in
                           ("title", "engagement_number", "recipient_name")).lower()
            if ql in hay:
                num = e.get("engagement_number") or ""
                status = e.get("status") or ""
                subtitle = f"{status} · {num}".strip(" ·") if (status or num) else ""
                results.append({
                    "id": e.get("id"),
                    "category": "engagements",
                    "title": e.get("title") or num or "—",
                    "subtitle": subtitle,
                    "href": "/engagements",
                })
                count += 1
            if count >= 8:
                break
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="search.engagements", firm_id=firm_id)
    return results


def _what_this_person_may_open(current_user: dict, results: list[dict]) -> list[dict]:
    """The results whose kind's own screen is this person's to open (`KIND_NEEDS`)."""
    mine = {kind for kind, pair in KIND_NEEDS.items() if can_user(current_user, *pair)}
    return [r for r in results if r["category"] in mine]


@router.get("")
def global_search(
    q: str = Query("", description="Search query (min 2 chars)"),
    current_user: dict = Depends(rbac("client", "read")),
):
    """Authorization-scoped search across clients, accounts, journals, leads,
    engagements, tasks, documents, DSC records and knowledge-base articles, each only where its own screen is this person's to open."""
    query = (q or "").strip()
    if len(query) < 2:
        return api_response(True, {"results": []})

    firm_id = current_user.get("firm_id")
    eff = effective_client_ids(current_user)  # None ⇒ firm-wide (a Partner; a Manager is assignment-scoped, M3)
    ql = query.lower()
    results: list[dict] = []

    # ── Clients (internal practice client excluded via find_all default) ──────
    clients = client_repo.find_all(firm_id=firm_id)
    for c in clients:
        if eff is not None and str(c.get("id")) not in eff:
            continue
        hay = " ".join(str(c.get(k, "")) for k in ("client_name", "pan", "gstin")).lower()
        if ql in hay:
            results.append({
                "id": c.get("id"),
                "category": "clients",
                "title": c.get("client_name", "—"),
                "subtitle": c.get("gstin") or c.get("pan") or c.get("entity_type") or "",
                "href": f"/clients/{c.get('id')}/overview",
            })
        if len(results) >= 8:
            break

    # ── Accounts + journals (real DB only; scoped to authorized clients) ──────
    if not _USE_MOCK and firm_id:
        like = f"%{query}%"
        try:
            acc_q = (_db().table("chart_of_accounts")
                     .select("id, account_code, account_name, client_id")
                     .eq("firm_id", firm_id)
                     .or_(f"account_name.ilike.{like},account_code.ilike.{like}")
                     .limit(10).execute())
            for a in (acc_q.data or []):
                if eff is not None and a.get("client_id") and str(a["client_id"]) not in eff:
                    continue
                results.append({
                    "id": a.get("id"), "category": "accounts",
                    "title": a.get("account_name", "—"),
                    "subtitle": a.get("account_code", ""),
                    # Client-scoped accounting tab (its CoA view) is canonical —
                    # /accounting/chart-of-accounts was a retired stub, and even
                    # before that this href was never actually client-scoped.
                    "href": f"/clients/{a['client_id']}/accounting" if a.get("client_id") else "/accounting",
                })
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="search.accounts", firm_id=firm_id)
        try:
            jr_q = (_db().table("journal_entries")
                    .select("id, narration, entry_date, client_id")
                    .eq("firm_id", firm_id)
                    .ilike("narration", like)
                    .order("entry_date", desc=True).limit(10).execute())
            for j in (jr_q.data or []):
                if eff is not None and j.get("client_id") and str(j["client_id"]) not in eff:
                    continue
                results.append({
                    "id": j.get("id"), "category": "journals",
                    "title": j.get("narration", "Journal entry"),
                    "subtitle": j.get("entry_date", ""),
                    # Client-scoped accounting tab is canonical — /accounting/
                    # journal was a retired stub, and even before that this
                    # href was never actually client-scoped.
                    "href": f"/clients/{j['client_id']}/accounting" if j.get("client_id") else "/accounting",
                })
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="search.journals", firm_id=firm_id)

    results.extend(_leads_found(current_user, query, eff))
    results.extend(_letters_found(current_user, query, eff))

    # ── Tasks — firm-scoped via repo; assignment-scoped on client_id ───────────
    try:
        from repositories.task_repository import task_repo
        count = 0
        for t in task_repo.find_all(firm_id=firm_id):
            if not _in_scope(eff, t.get("client_id")):
                continue
            hay = " ".join(str(t.get(k, "")) for k in ("title", "description")).lower()
            if ql in hay:
                results.append({
                    "id": t.get("id"),
                    "category": "tasks",
                    "title": t.get("title") or "—",
                    "subtitle": t.get("status") or "",
                    "href": "/work",
                })
                count += 1
            if count >= 8:
                break
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="search.tasks", firm_id=firm_id)

    # ── Documents — firm-scoped via repo; assignment-scoped on client_id ───────
    try:
        from repositories.document_repository import document_repo
        count = 0
        # Three columns, not `*`: this read returns every document of the firm and runs on each search, and `*` carries the
        # extracted text of every one of them.
        for d in document_repo.find_all(firm_id=firm_id, columns="id, client_id, file_name, document_type"):
            if not _in_scope(eff, d.get("client_id")):
                continue
            hay = " ".join(str(d.get(k, "")) for k in ("file_name", "document_type")).lower()
            if ql in hay:
                results.append({
                    "id": d.get("id"),
                    "category": "documents",
                    "title": d.get("file_name") or "—",
                    "subtitle": d.get("document_type") or "",
                    "href": "/documents",
                })
                count += 1
            if count >= 8:
                break
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="search.documents", firm_id=firm_id)

    # ── DSC records — firm-level (no client association) ────────────────────────
    # Lazily imported & try/excepted so search still works if the repo is absent.
    try:
        from repositories.dsc_repository import dsc_repo
        count = 0
        for s in dsc_repo.find_all(firm_id=firm_id):
            hay = " ".join(str(s.get(k, "")) for k in ("holder_name", "pan")).lower()
            if ql in hay:
                expiry = s.get("expiry_date") or ""
                results.append({
                    "id": s.get("id"),
                    "category": "dsc",
                    "title": s.get("holder_name") or "—",
                    "subtitle": f"DSC · expires {expiry}".rstrip(" ") if expiry else "DSC",
                    "href": "/settings/dsc-tracker",
                })
                count += 1
            if count >= 8:
                break
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="search.dsc", firm_id=firm_id)

    results.extend(_articles_found(current_user, query))
    return api_response(True, {"results": _what_this_person_may_open(current_user, results)})
