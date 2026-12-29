"""Whether a client files its statements in XBRL: the facts, and what the CA says of the ones no ledger holds (POST-B-256, migration 986).

`domain/mca/xbrl_class` is the rule. This reads the year's capital and turnover from the year-end statements, the standards from the client's own record
(`services/ind_as_service`), and the CA's answers, a row a year; a year with none of its own uses the newest before it and says so. Every caller has asked whether
the person may see the client before it comes here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for
from core.ist_clock import fy_bounds
from domain.mca import xbrl_class
from services import ind_as_service
from services.audit_service import log_event
from services.year_end_financial_service import generate_financial_statements

NOT_A_COMPANY = "Only a company files in XBRL. Check this client's entity type if it is one."
CAPITAL_DIFFERS = ("The company's record on the MCA screen gives its paid-up capital as {record} and the year's balance sheet gives {books}. They fall on different sides "
                   "of the limit, so check which is right.")


def _statement_figures(db, firm_id: str, client_id: str, financial_year: str) -> tuple[Optional[int], Optional[int]]:
    """The year's share capital and revenue from operations. A year with nothing in its ledger is not known, and so is a company with no capital in it."""
    start, end = (str(d)[:10] for d in fy_bounds(financial_year))
    try:
        told = generate_financial_statements(db, client_id, firm_id, start, end)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    sheet, result = told["balance_sheet"], told["profit_loss"]
    capital = int(sheet["equity_and_liabilities"].get("share_capital") or 0)
    moved = any(int(v or 0) for part in ("income", "expenses") for v in result[part].values())
    return capital or None, int(result["income"].get("revenue_from_operations") or 0) if moved else None


def _recorded_capital(db, firm_id: str, client_id: str) -> Optional[int]:
    """The client's one active company's paid-up capital. The column starts at nothing, so nothing is not known."""
    rows = (privileged_for(db).table("mca_companies").select("paid_up_capital_paise").eq("firm_id", firm_id).eq("client_id", client_id).eq("is_active", True)
            .execute().data) or []
    return int(rows[0].get("paid_up_capital_paise") or 0) or None if len(rows) == 1 else None


def _answers(db, firm_id: str, client_id: str, financial_year: str) -> Optional[dict]:
    rows = (privileged_for(db).table("xbrl_filing_classes").select("financial_year, listed_or_subsidiary, business, ind_as_by_choice, updated_at")
            .eq("firm_id", firm_id).eq("client_id", client_id).lte("financial_year", financial_year).order("financial_year", desc=True).limit(1).execute().data)
    return rows[0] if rows else None


def filing_class_of(db, *, firm_id: str, client_id: str, financial_year: str) -> dict[str, Any]:
    standards = ind_as_service.read(privileged_for(db), firm_id=firm_id, client_id=client_id)
    if not standards["is_company"]:
        raise HTTPException(status_code=422, detail=NOT_A_COMPANY)
    first = standards.get("ind_as_from_fy")
    follows = None if standards["framework"] is None else standards["framework"] == ind_as_service.IND_AS and bool(first) and financial_year >= str(first)
    said = _answers(db, firm_id, client_id, financial_year) or {}
    books, turnover = _statement_figures(db, firm_id, client_id, financial_year)
    record = _recorded_capital(db, firm_id, client_id)
    facts = xbrl_class.Facts(listed_or_subsidiary=said.get("listed_or_subsidiary"), business=said.get("business"), paid_up_capital_paise=books or record,
                             turnover_paise=turnover, follows_ind_as=follows, ind_as_by_choice=said.get("ind_as_by_choice"))
    differs = None
    if books and record and (books >= xbrl_class.CAPITAL_PAISE) != (record >= xbrl_class.CAPITAL_PAISE):
        differs = CAPITAL_DIFFERS.format(record=xbrl_class.rupee_whole_text(record), books=xbrl_class.rupee_whole_text(books))
    return {**xbrl_class.decide(facts, financial_year), "financial_year": financial_year, "follows_ind_as": follows,
            "answers": {k: said.get(k) for k in ("listed_or_subsidiary", "business", "ind_as_by_choice")}, "answered_for": said.get("financial_year"),
            "businesses": [{"value": k, "label": v[2:] if v.startswith("a ") else v} for k, v in xbrl_class.EXEMPT_BUSINESSES.items()],
            "capital_from": "books" if books else "record" if record else None, "capital_differs": differs}


def record_filing_class(db, *, firm_id: str, client_id: str, financial_year: str, answers: dict, user: dict) -> dict[str, Any]:
    """Keep the CA's answers for the year, and what the rule then gives."""
    filing_class_of(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year)      # a client that is no company is refused before anything is written
    was = _answers(db, firm_id, client_id, financial_year)
    fields = {k: answers.get(k) for k in ("listed_or_subsidiary", "business", "ind_as_by_choice")}
    done = (privileged_for(db).table("xbrl_filing_classes").upsert({"firm_id": firm_id, "client_id": client_id, "financial_year": financial_year, "recorded_by": user["id"],
            "updated_at": datetime.now(timezone.utc).isoformat(), "listed_or_subsidiary": fields["listed_or_subsidiary"], "business": fields["business"], "ind_as_by_choice": fields["ind_as_by_choice"]},
            on_conflict="client_id,financial_year").execute().data)
    log_event(firm_id, "xbrl_filing_class", str((done or [{}])[0].get("id") or client_id), "update", actor_id=user.get("auth_user_id"), actor_email=user.get("email"),
              old_data=was, new_data={**fields, "financial_year": financial_year}, metadata={"client_id": client_id})
    return filing_class_of(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year)
