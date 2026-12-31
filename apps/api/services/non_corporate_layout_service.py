"""A partnership firm's, an LLP's or a proprietorship's final accounts in the practice layout (POST-B-173).

The layout is `domain/reporting/non_corporate.build_layout`; this reads what it needs: the client's entity type, the year's
statements with their per-account balances (`generate_financial_statements(..., with_accounts=True)`, the one implementation
behind every year-end output, so the figures are those statements' figures), and the names of the accounts. It runs on the
privileged client after the route has asked the caller's access to the client, the shape `document_register_service` uses,
and every read here carries the firm.
"""
from __future__ import annotations

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all_in
from core.ist_clock import fy_bounds
from domain.reporting.non_corporate import KIND_OF_ENTITY, build_layout, layout_kind

NOT_THIS_LAYOUT = (
    "This layout is for a partnership firm, an LLP or a proprietorship. A company's statements are the Schedule III ones, "
    "under Reports, Financial statements; for any other kind of client record its entity type first.")


def _account_names(db, firm_id: str, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}

    def query():
        return db.table("chart_of_accounts").select("id, account_name").eq("firm_id", firm_id)

    rows = fetch_all_in(query, "id", ids, key="id", label="non_corporate_layout_service.account_names")
    return {r["id"]: r.get("account_name") or "" for r in rows}


def layout(firm_id: str, client_id: str, fy: str) -> dict:
    """The layout for one client and financial year, or a 422 naming why this client does not take it."""
    fy_start, fy_end = fy_bounds(fy)
    db = db_provider.service_db()
    res = (db.table("clients").select("entity_type").eq("firm_id", firm_id).eq("id", client_id)
           .maybe_single().execute())
    row = getattr(res, "data", None) or {}
    if not row:
        raise HTTPException(status_code=404, detail="Client not found")
    entity_type = row.get("entity_type")
    if layout_kind(entity_type) is None:
        raise HTTPException(status_code=422, detail=NOT_THIS_LAYOUT)
    from services.year_end_financial_service import generate_financial_statements
    try:
        st = generate_financial_statements(db, client_id, firm_id, fy_start, fy_end, with_accounts=True)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    names = _account_names(db, firm_id, [a["account_id"] for a in st.get("accounts") or []])

    kind = layout_kind(entity_type)
    assert kind is not None and entity_type in KIND_OF_ENTITY
    out = build_layout(
        kind, st.get("accounts") or [], names,
        profit_after_tax_paise=int((st.get("profit_loss") or {}).get("profit_after_tax_paise") or 0),
        surplus_brought_forward_paise=int((st.get("balance_sheet") or {}).get("surplus_brought_forward_paise") or 0),
        closing_entry_dates=st.get("closing_entry_dates") or [],
    )
    return {"client_id": client_id, "financial_year": fy, "from": fy_start, "to": fy_end, "entity_type": entity_type, **out}
