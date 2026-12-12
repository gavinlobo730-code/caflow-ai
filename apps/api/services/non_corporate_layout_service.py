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


def _sample_statements() -> dict:
    """Mock mode (no database): one small partnership year, so the screen can be drawn and its arithmetic tested."""
    accounts = [
        {"account_id": "acc-sales", "schedule_line": "revenue_from_operations", "balance_paise": 50_00_000_00, "opening_paise": 0,
         "fy_debit_paise": 0, "fy_credit_paise": 50_00_000_00},
        {"account_id": "acc-purchases", "schedule_line": "purchases_of_stock_in_trade", "balance_paise": 30_00_000_00,
         "opening_paise": 0, "fy_debit_paise": 30_00_000_00, "fy_credit_paise": 0},
        {"account_id": "acc-stock", "schedule_line": "changes_in_inventories", "balance_paise": -2_00_000_00, "opening_paise": 0,
         "fy_debit_paise": 0, "fy_credit_paise": 2_00_000_00},
        {"account_id": "acc-rent", "schedule_line": "other_expenses", "balance_paise": 4_80_000_00, "opening_paise": 0,
         "fy_debit_paise": 4_80_000_00, "fy_credit_paise": 0},
        {"account_id": "acc-salary", "schedule_line": "employee_benefit_expense", "balance_paise": 6_00_000_00,
         "opening_paise": 0, "fy_debit_paise": 6_00_000_00, "fy_credit_paise": 0},
        {"account_id": "acc-int-cap", "schedule_line": "finance_costs", "balance_paise": 1_20_000_00, "opening_paise": 0,
         "fy_debit_paise": 1_20_000_00, "fy_credit_paise": 0},
        {"account_id": "acc-remun", "schedule_line": "other_expenses", "balance_paise": 3_00_000_00, "opening_paise": 0,
         "fy_debit_paise": 3_00_000_00, "fy_credit_paise": 0},
        {"account_id": "acc-cap-a", "schedule_line": "share_capital", "balance_paise": 10_00_000_00,
         "opening_paise": 8_00_000_00, "fy_debit_paise": 0, "fy_credit_paise": 2_00_000_00},
        {"account_id": "acc-cap-b", "schedule_line": "share_capital", "balance_paise": 6_00_000_00,
         "opening_paise": 6_00_000_00, "fy_debit_paise": 0, "fy_credit_paise": 0},
        {"account_id": "acc-draw-a", "schedule_line": "reserves_and_surplus", "balance_paise": -1_50_000_00,
         "opening_paise": 0, "fy_debit_paise": 1_50_000_00, "fy_credit_paise": 0},
    ]
    names = {
        "acc-sales": "Sales", "acc-purchases": "Purchases", "acc-stock": "Change in Stock", "acc-rent": "Rent",
        "acc-salary": "Salaries and Wages", "acc-int-cap": "Interest on Partners' Capital", "acc-remun": "Partners' Remuneration",
        "acc-cap-a": "A. Mehta Capital Account", "acc-cap-b": "R. Shah Capital Account", "acc-draw-a": "A. Mehta Drawings",
    }
    income = 50_00_000_00
    expense = 30_00_000_00 - 2_00_000_00 + 4_80_000_00 + 6_00_000_00 + 1_20_000_00 + 3_00_000_00
    return {
        "accounts": accounts, "names": names,
        "profit_loss": {"profit_after_tax_paise": income - expense},
        "balance_sheet": {"surplus_brought_forward_paise": 0},
        "closing_entry_dates": [],
    }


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
    db = db_provider.service_db_or_none()
    if db is None:
        entity_type = "Partnership"
        st = _sample_statements()
        names = st["names"]
    else:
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
