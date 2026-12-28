"""Form 3CD clause 40 from the books: what the CA has marked, and the ratios for the year and the one before it (POST-A-069, POST-A-750).

`domain/income_tax/form_3cd_clause_40` is the rule and says where each part of it was read. This reads what it is worked from: the Profit &
Loss through the reporting service (so the caller's scope applies), the stock ledger at the two ends of the year, the year's production runs
(`public.production_year_totals`, migration 869) and the client's marks. The marks are read and written on the privileged client, naming the
firm, after the route has asked whether the caller may see the client.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from domain.accounting import control_accounts
from domain.day_text import day_text
from domain.income_tax import form_3cd_clause_40 as c40
from domain.reporting import ratios
from domain.reporting.schedule_iii import classify
from services import stock_position_service

_logger = logging.getLogger("caflow.form_3cd")

NOTE = (
    "The Profit & Loss for each year (accrual basis, through the reporting service so the caller's scope applies), the stock ledger and the "
    "production runs. Turnover is the income under 'Revenue from operations'; gross profit is turnover less cost of sales; net profit is before "
    "tax; stock-in-trade is the closing stock of goods, without what production runs use; and material consumed to finished goods produced is by "
    "value, from the ledgers marked for this client. Each is taken as the ICAI Guidance Note on Tax Audit (Revised 2023, paragraphs 78.1 to 78.9) "
    "takes it. Where a figure could not be derived the value names it under 'gaps' and gives no number.")


# ── What the CA has marked ────────────────────────────────────────────────────

def _client(db, firm_id: str, client_id: str) -> dict:
    rows = (privileged_for(db).table("clients").select("id, clause_40_concern").eq("firm_id", firm_id).eq("id", client_id).limit(1)
            .execute().data)
    if not rows:
        raise HTTPException(status_code=404, detail="Client not found")
    return rows[0]


def _marks(db, firm_id: str, client_id: str) -> dict[str, str]:
    rows = fetch_all(lambda: (privileged_for(db).table("manufacturing_ledgers").select("id, account_id, part")
                              .eq("firm_id", firm_id).eq("client_id", client_id)), label="clause_40.marks")
    return {str(r["account_id"]): r["part"] for r in rows}


def _accounts(db, firm_id: str, client_id: str) -> list[dict]:
    """The client's own ledgers and the firm's shared ones."""
    return fetch_all(lambda: (privileged_for(db).table("chart_of_accounts")
                              .select("id, account_code, account_name, account_type, account_subtype, schedule_iii_mapping, system_account_key, is_active")
                              .eq("firm_id", firm_id).or_(f"client_id.eq.{client_id},client_id.is.null")), label="clause_40.accounts")


def _kind(account: dict) -> Optional[str]:
    """"cost" for an expense, "stock" for an asset, None for a ledger that is no part of the working."""
    said = str(account.get("account_type") or "").lower()
    return "cost" if said == "expense" else "stock" if said == "asset" else None


def _caption(account: dict) -> Optional[str]:
    return classify(account.get("account_type"), account.get("account_subtype"), account.get("schedule_iii_mapping"))[0]


#: Two ledgers this product keeps hold every kind of stock together, so no part of the working can be read off either.
_NOT_ONE_PART = {
    "inventory": "This ledger holds every kind of stock together. What production runs used and the stock in process are read from the stock records.",
    "cogs": "Cost of goods sold is the cost of what was sold, not of what was made, so it is no part of the value of goods produced.",
}


def _control_key(account: dict) -> str:
    """The key the posting kernel finds this ledger by. A chart nobody has keyed is found by the standard name, so that name answers too."""
    if account.get("system_account_key"):
        return str(account["system_account_key"])
    name = str(account.get("account_name") or "").strip().lower()
    return next((ledger.key for ledger in (control_accounts.INVENTORY, control_accounts.COGS) if ledger.name.lower() == name), "")


def _refusal(account: dict) -> Optional[str]:
    """Why a ledger can be no part of the working, or None. Of the assets only stock can be one."""
    kind, caption = _kind(account), _caption(account)
    if _control_key(account) in _NOT_ONE_PART:
        return _NOT_ONE_PART[_control_key(account)]
    if kind is None or (kind == "stock" and caption != "Inventories"):
        return "Only an expense ledger or a stock ledger can be a part of the cost of making goods."
    if caption == c40.DEPRECIATION_CAPTION:
        return "Depreciation is left out of the value of goods produced (ICAI Guidance Note on Tax Audit, paragraph 78.6)."
    if caption == c40.TAX_CAPTION:
        return "Tax on income is not a cost of making goods."
    return None


def setup(db, firm_id: str, client_id: str) -> dict:
    """What a screen offers to mark: the business, and each expense or stock ledger with the part the CA put it in."""
    concern = _client(db, firm_id, client_id).get("clause_40_concern")
    marks = _marks(db, firm_id, client_id)
    ledgers = [{"account_id": str(a["id"]), "account_code": a.get("account_code"), "account_name": a.get("account_name"), "kind": _kind(a),
                "part": marks.get(str(a["id"]))}
               for a in _accounts(db, firm_id, client_id)
               if str(a["id"]) in marks or (a.get("is_active") is not False and _refusal(a) is None)]
    ledgers.sort(key=lambda r: (r["kind"] == "stock", str(r["account_code"] or ""), str(r["account_name"] or "")))
    return {"concern": concern, "concerns": [{"code": k, "label": v} for k, v in c40.CONCERNS.items()],
            "parts": [{"code": k, "label": v, "of_stock": k in c40.STOCK_PARTS, "of_cost": k != c40.IN_PROCESS} for k, v in c40.PARTS.items()],
            "ledgers": ledgers}


def record_concern(db, *, firm_id: str, client_id: str, concern: Optional[str]) -> dict:
    """What the client's business is for clause 40, or None to take it back. Returns what was held before."""
    was = _client(db, firm_id, client_id)
    privileged_for(db).table("clients").update({"clause_40_concern": concern}).eq("firm_id", firm_id).eq("id", client_id).execute()
    return {"clause_40_concern": was.get("clause_40_concern")}


def record_ledger(db, *, firm_id: str, client_id: str, account_id: str, part: Optional[str], recorded_by: Optional[str]) -> dict:
    """Mark a ledger of this client's as a part of the working, or take the mark away with None. Returns what was held before."""
    account = next((a for a in _accounts(db, firm_id, client_id) if str(a["id"]) == str(account_id)), None)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    refused = _refusal(account) if part is not None else None
    if refused is None and part is not None:
        if _kind(account) == "stock" and part not in c40.STOCK_PARTS:
            refused = "A stock ledger can be raw materials, stores or stock in process. Wages and other expenses are expense ledgers."
        elif _kind(account) == "cost" and part == c40.IN_PROCESS:
            refused = "Stock in process is an asset. Choose the ledger that holds the stock, not an expense."
    if refused:
        raise HTTPException(status_code=422, detail=refused)
    was = _marks(db, firm_id, client_id).get(str(account_id))
    table = privileged_for(db).table("manufacturing_ledgers")
    if part is None:
        table.delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("account_id", account_id).execute()
    else:
        table.upsert({"firm_id": firm_id, "client_id": client_id, "account_id": account_id, "part": part, "created_by": recorded_by},
                     on_conflict="client_id,account_id").execute()
    return {"part": was}


# ── The two years ─────────────────────────────────────────────────────────────

def _window(fy: str) -> tuple[str, str]:
    first = int(str(fy)[:4])
    return f"{first}-04-01", f"{first + 1}-03-31"


def production_totals(db, firm_id: str, client_id: str, start: str, end: str) -> Optional[dict]:
    """The year's production runs in value, or None where they could not be read. With no database there are none."""
    if db is None:
        return {}
    try:
        out = privileged_for(db).rpc("production_year_totals", {"p_firm": firm_id, "p_client": client_id, "p_from": start, "p_to": end}).execute().data
        if isinstance(out, dict) and "materials" in out:
            return out
        raise ValueError(f"production_year_totals returned {type(out).__name__}, not totals")
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 40 production for %s %s..%s: %s", client_id, start, end, e)
        return None


def _stock_ledgers(db, reporting, firm_id: str, client_id: str, start: str, end: str, marks: dict, stock_ids: set) -> dict[str, tuple[int, int]]:
    """The balance at the two ends of the year of each stock ledger the CA has marked."""
    held = set(marks) & stock_ids
    if not held:
        return {}
    entered, _last = stock_position_service.ledgers_opened_in(privileged_for(db) if db is not None else None, firm_id, client_id, sorted(held), start, end)
    rows = {str(r["account_id"]): r for r in reporting.trial_balance(firm_id, client_id, end, start_date=start).get("lines") or []}

    def net(row: dict, debit: str, credit: str) -> int:
        return int(row.get(debit) or 0) - int(row.get(credit) or 0)
    return {a: (net(rows.get(a) or {}, "opening_debit_paise", "opening_credit_paise") + entered.get(a, 0),
                net(rows.get(a) or {}, "total_debit_paise", "total_credit_paise")) for a in held}


def _stock(position: Optional[dict], production: Optional[dict], concern: Optional[str], end: str) -> tuple[Optional[int], Optional[str]]:
    if position is None:
        return None, f"Closing stock as at {day_text(end)} could not be read from the stock ledger."
    if not position.get("items"):
        # An item with movements to the date is listed even where it nets to nil, so an EMPTY list means the stock ledger holds
        # nothing for this client, not that the closing stock is nil: stock kept only as a ledger balance (a trial-balance
        # import, a closing-stock journal) is not seen there, and a nil read off an empty ledger would be an unknown shown as 0.
        return None, (f"No item is kept in the stock ledger as at {day_text(end)}, so closing stock is not read from it (stock held only as a ledger balance "
                      "is not seen there) and no stock-in-trade ratio is given.")
    return c40.stock_in_trade(position, production, concern)


def stock_on(db, firm_id: str, client_id: str, day: str) -> Optional[dict]:
    try:
        return stock_position_service.position(privileged_for(db), firm_id, client_id, day)
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 40 stock for %s %s: %s", client_id, day, e)
        return None


def stock_at_the_opening(db, firm_id: str, client_id: str, start: str, end: str) -> Optional[dict]:
    """The stock the year opened with, what was entered as opening stock during it included; None where the stock ledger could not be read."""
    try:
        return stock_position_service.opening_position(privileged_for(db), firm_id, client_id, start, end)
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 40 opening stock for %s %s: %s", client_id, start, e)
        return None


def _year(db, reporting, firm_id: str, client_id: str, fy: str, concern: Optional[str], marks: dict, chart: dict) -> tuple[Optional[dict], Optional[str]]:
    """One year's five, or (None, why) where its ledger holds nothing or cannot be read."""
    start, end = _window(fy)
    try:
        pl = reporting.profit_loss(firm_id, client_id, start, end, basis="accrual")
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 40 P&L for %s %s: %s", client_id, fy, e)
        return None, f"The Profit & Loss for {fy} could not be read from the ledger."
    revenue = (pl.get("revenue") or {}).get("lines") or []
    below = (pl.get("operating_expenses") or {}).get("lines") or []
    costs = [*((pl.get("cost_of_sales") or {}).get("lines") or []), *below]
    if not revenue and not costs:
        return None, f"The ledger has no income or expense entry for {fy}, so there is nothing to compute the year's ratios from."

    turnover = sum(int(ln.get("amount_paise") or 0) for ln in revenue if ln.get("schedule_iii_caption") == "Revenue from operations")
    net_profit = pl.get("net_profit_paise")
    before_tax = None if net_profit is None else c40.net_profit_before_tax(int(net_profit), costs)
    out: dict = {"financial_year": fy, "turnover_paise": turnover}
    gaps = [] if turnover else [f"No income is posted under 'Revenue from operations' for {fy}, so no ratio to turnover exists for it."]
    if concern != c40.SERVICES:
        gross = turnover - int((pl.get("cost_of_sales") or {}).get("total_paise") or 0)
        out |= {"gross_profit_paise": gross, "gross_profit_to_turnover_bps": ratios.ratio_bps(gross, turnover)}
        said = c40.below_gross_profit(below, marks)
        gaps += [said] if said and concern == c40.MANUFACTURING else []
    out |= {"net_profit_before_tax_paise": before_tax, "net_profit_to_turnover_bps": None if before_tax is None else ratios.ratio_bps(before_tax, turnover)}
    if concern != c40.SERVICES:
        production, closing = production_totals(db, firm_id, client_id, start, end), stock_on(db, firm_id, client_id, end)
        stock, why = _stock(closing, production, concern, end)
        out |= {"stock_in_trade_paise": stock, "stock_to_turnover_bps": None if stock is None else ratios.ratio_bps(stock, turnover)}
        gaps += [why] if why else []
        if concern == c40.MANUFACTURING:
            opening = stock_at_the_opening(db, firm_id, client_id, start, end)
            stock_ids = {a for a, row in chart.items() if _kind(row) == "stock"}
            worked = (c40.material_ratio(lines=costs, marks=marks, names={a: row.get("account_name") for a, row in chart.items()},
                                         production=production, opening_position=opening, closing_position=closing,
                                         stocks=_stock_ledgers(db, reporting, firm_id, client_id, start, end, marks, stock_ids))
                      if opening is not None and closing is not None
                      else {"gaps": ["Material consumed to finished goods produced is not computed: the stock ledger could not be read."]})
            gaps += worked.pop("gaps")
            out |= worked
    return {**out, "gaps": gaps}, None


def answer(db, firm_id: str, client_id: str, financial_year: str, current_user: Optional[dict]) -> tuple[Optional[dict], str]:
    """Clause 40's value and the basis of it, or (None, why). A year with no ledger entry is named, never shown as nil."""
    if current_user is None:
        return None, "The caller's scope was not given, so the Profit & Loss could not be read for this clause."
    from routers.accounting import _reporting_service
    reporting = _reporting_service(current_user)
    concern = _client(db, firm_id, client_id).get("clause_40_concern") if db is not None else None
    marks = _marks(db, firm_id, client_id) if db is not None else {}
    chart = {str(a["id"]): a for a in _accounts(db, firm_id, client_id)} if concern == c40.MANUFACTURING else {}
    first = int(str(financial_year)[:4])
    prior = "%d-%02d" % (first - 1, first % 100)                  # the preceding year's label: 2025-26 -> 2024-25
    this, why_this = _year(db, reporting, firm_id, client_id, financial_year, concern, marks, chart)
    if this is None:
        return None, why_this or ""
    before, why_prior = _year(db, reporting, firm_id, client_id, prior, concern, marks, chart)
    gaps = [c40.NOT_STATED] if concern is None else [c40.NOT_ASKED[concern]] if concern in c40.NOT_ASKED else []
    gaps.append(c40.PRECEDING_YEAR if before is not None else why_prior or f"The preceding year, {prior}, could not be read.")
    return {"this_year": this, "preceding_year": before, "gaps": gaps}, NOTE
