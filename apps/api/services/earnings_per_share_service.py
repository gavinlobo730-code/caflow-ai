"""What a company states for its earnings per share, and the two lines at the foot of its Division I statement of profit and loss
(migration 915, POST-C-151).

`domain/reporting/earnings_per_share` is the rule; this reads and writes `client_equity_shares`, which only the API may touch: every read
and write here goes through the privileged client whatever client the caller holds, and names the firm and the client. Every route asks
whether the caller may see the client before it comes here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from core.db_provider import privileged_for, service_db_or_503
from core.ist_clock import fy_bounds, ist_fy_label
from domain.reporting import earnings_per_share as eps

ONLY_A_COMPANY = "Earnings per share is for a company with a share capital. If this client is a company, correct its entity type first."


def year_before(fy: str) -> str:
    return f"{int(fy[:4]) - 1}-{fy[2:4]}"


def facts(db, firm_id: str, client_id: str, fys: list[str]) -> dict[str, dict]:
    """The recorded facts by financial year. A failed read raises: it is not "none recorded"."""
    rows = (privileged_for(db).table("client_equity_shares")
            .select("financial_year, weighted_average_shares, nominal_value_paise, preference_dividend_paise, has_potential_shares, "
                    "potential_shares, potential_shares_earnings_paise, prior_weighted_average_shares, prior_potential_shares, note, updated_at")
            .eq("firm_id", firm_id).eq("client_id", client_id).in_("financial_year", fys).execute().data) or []
    return {str(r["financial_year"]): r for r in rows}


def view(db, *, firm_id: str, client_id: str, is_company: bool, fy: str) -> dict:
    """What the form opens with: this year's facts and last year's, each None where nothing is recorded."""
    if not is_company:
        return {"client_id": client_id, "financial_year": fy, "is_company": False, "facts": None, "last_year": None}
    held = facts(db, firm_id, client_id, [fy, year_before(fy)])
    return {"client_id": client_id, "financial_year": fy, "is_company": True, "facts": held.get(fy), "last_year": held.get(year_before(fy))}


def record(db, *, firm_id: str, client_id: str, is_company: bool, fy: str, values: Optional[dict], recorded_by: Optional[str]
           ) -> tuple[Optional[dict], Optional[dict]]:
    """Record one year's facts, or take them back with `values=None`. Returns (what is held now, what was held before)."""
    if not is_company:
        raise HTTPException(status_code=422, detail=ONLY_A_COMPANY)
    store = service_db_or_503("Recording a company's shares")
    was = facts(store, firm_id, client_id, [fy]).get(fy)
    if values is None:
        if was:
            store.table("client_equity_shares").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("financial_year", fy).execute()
        return None, was
    store.table("client_equity_shares").upsert({
        "firm_id": firm_id, "client_id": client_id, "financial_year": fy,
        "weighted_average_shares": values["weighted_average_shares"], "nominal_value_paise": values["nominal_value_paise"],
        "preference_dividend_paise": values.get("preference_dividend_paise") or 0, "has_potential_shares": values.get("has_potential_shares"),
        "potential_shares": values.get("potential_shares"), "potential_shares_earnings_paise": values.get("potential_shares_earnings_paise"),
        "prior_weighted_average_shares": values.get("prior_weighted_average_shares"), "prior_potential_shares": values.get("prior_potential_shares"),
        "note": values.get("note"), "recorded_by": recorded_by, "updated_at": datetime.now(timezone.utc).isoformat(),
    }, on_conflict="client_id,financial_year").execute()
    return facts(store, firm_id, client_id, [fy]).get(fy), was


def block(db, *, firm_id: str, client_id: str, fy_start: str, fy_end: str, profit_after_tax_paise: int,
          prior_profit_after_tax_paise: Optional[int]) -> dict:
    """The block one Division I statement prints. `gap` says what is missing where it cannot be worked out."""
    fy = ist_fy_label(str(fy_end)[:10])
    start, end = (str(d)[:10] for d in fy_bounds(fy))
    if str(fy_start)[:10] != start or str(fy_end)[:10] != end:
        return {**eps.statement(0, None), "gap": eps.A_WHOLE_YEAR, "financial_year": fy}
    held = facts(db, firm_id, client_id, [fy, year_before(fy)])
    return {**eps.statement(profit_after_tax_paise, eps.ShareFacts.of(held.get(fy)), prior_profit_after_tax_paise=prior_profit_after_tax_paise,
                            prior_facts=eps.ShareFacts.of(held.get(year_before(fy)))), "financial_year": fy}
