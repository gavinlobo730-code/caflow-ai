"""Sub-centres, shared costs, budgets and balance sheets by cost centre (POST-B-182, migration 995).

This FETCHES and WRITES; `domain/accounting/cost_centre_split` works everything out. The year's lines are `cost_centre_service.allocation`'s, so what a centre's own lines come to is one
figure wherever it is shown. The three tables are the server's alone and every read and write names the firm and the client.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_fy_label
from domain.accounting import cost_centre as label
from domain.accounting import cost_centre_split as split
from domain.reporting.model import EXPENSE_TYPES, INCOME_TYPES
from services import cost_centre_service

_KINDS = {"Asset": split.ASSET, "Liability": split.LIABILITY, "Equity": split.EQUITY}


class NotPossible(ValueError):
    """A change that cannot be made, in words for the person who asked."""


class NotFound(LookupError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _kind(account_type: Optional[str]) -> str:
    return "income" if account_type in INCOME_TYPES else "expense" if account_type in EXPENSE_TYPES else _KINDS.get(str(account_type), split.ASSET)


# ── What is recorded ─────────────────────────────────────────────────────────

def centre_names(db: Any, firm_id: str, client_id: str) -> dict[str, str]:
    return {str(c["id"]): str(c.get("name") or c.get("code") or "Unnamed") for c in cost_centre_service.list_centres(db, firm_id, client_id, include_retired=True)}


def centre_parents(db: Any, firm_id: str, client_id: str) -> dict[str, str]:
    rows = fetch_all(lambda: privileged_for(db).table("cost_centre_parents").select("id, cost_centre_id, parent_id").eq("firm_id", firm_id).eq("client_id", client_id),
                     "id", label="cost_centre_parents", strict=True)
    return {str(r["cost_centre_id"]): str(r["parent_id"]) for r in rows}


def split_rules(db: Any, firm_id: str, client_id: str) -> list[dict]:
    rows = fetch_all(lambda: privileged_for(db).table("cost_centre_split_rules").select("id, account_id, from_month, basis, shares").eq("firm_id", firm_id)
                     .eq("client_id", client_id), "id", label="cost_centre_split_rules", strict=True)
    return sorted(rows, key=lambda r: (str(r["account_id"]), str(r["from_month"])))


def centre_budgets(db: Any, firm_id: str, client_id: str, fy: str) -> dict[tuple[str, str], int]:
    rows = fetch_all(lambda: privileged_for(db).table("cost_centre_budgets").select("id, cost_centre_id, account_id, budget_paise").eq("firm_id", firm_id)
                     .eq("client_id", client_id).eq("fy", fy), "id", label="cost_centre_budgets", strict=True)
    return {(str(r["cost_centre_id"]), str(r["account_id"])): int(r["budget_paise"]) for r in rows}


def income_and_expense_accounts(db: Any, firm_id: str, client_id: str) -> dict[str, dict]:
    """The accounts a cost can be shared or budgeted on: the client's own and the firm's, income and expense, by id."""
    own = fetch_all(lambda: privileged_for(db).table("chart_of_accounts").select("id, account_code, account_name, account_type").eq("firm_id", firm_id)
                    .eq("client_id", client_id).in_("account_type", ["Revenue", "Expense"]), "id", label="cost_centre.accounts", strict=True)
    shared = fetch_all(lambda: privileged_for(db).table("chart_of_accounts").select("id, account_code, account_name, account_type").eq("firm_id", firm_id)
                       .is_("client_id", "null").in_("account_type", ["Revenue", "Expense"]), "id", label="cost_centre.firm_accounts", strict=True)
    return {str(r["id"]): r for r in [*own, *shared]}


# ── Changes ──────────────────────────────────────────────────────────────────

def put_under(db: Any, *, firm_id: str, client_id: str, centre_id: str, parent_id: Optional[str], user_id: Optional[str]) -> dict:
    """Put a centre under another, or back at the top."""
    names, parents = centre_names(db, firm_id, client_id), centre_parents(db, firm_id, client_id)
    if centre_id not in names:
        raise NotFound("That cost centre was not found.")
    problem = split.parent_problem(centre_id, parent_id, parents, names)
    if problem:
        raise NotPossible(problem)
    own = privileged_for(db).table("cost_centre_parents")
    if parent_id is None:
        own.delete().eq("cost_centre_id", centre_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    else:
        own.upsert({"cost_centre_id": centre_id, "firm_id": firm_id, "client_id": client_id, "parent_id": parent_id, "updated_by": user_id, "updated_at": _now()},
                   on_conflict="cost_centre_id").execute()
    return {"cost_centre_id": centre_id, "parent_id": parent_id, "was_under": parents.get(centre_id)}


def share_a_cost(db: Any, *, firm_id: str, client_id: str, account_id: str, from_month: str, basis: str, shares: dict[str, int], user_id: Optional[str]) -> dict:
    account = income_and_expense_accounts(db, firm_id, client_id).get(account_id)
    if account is None:
        raise NotPossible("Choose an income or expense account of this client.")
    problem = split.rule_problem(basis=basis, shares=shares, known=centre_names(db, firm_id, client_id))
    if problem:
        raise NotPossible(problem)
    if any(str(r["account_id"]) == account_id and str(r["from_month"]) == from_month for r in split_rules(db, firm_id, client_id)):
        raise NotPossible(f"{account['account_name']} already has a rule from that month. Remove it first, or choose another month.")
    kept = {c: (b if basis == split.PERCENT else 0) for c, b in shares.items()}
    row = {"account_id": account_id, "from_month": from_month, "basis": basis, "shares": kept}
    saved = (privileged_for(db).table("cost_centre_split_rules").insert({
        "firm_id": firm_id, "client_id": client_id, "account_id": account_id, "from_month": from_month, "basis": basis, "shares": kept, "updated_by": user_id,
    }).execute().data) or [row]
    return saved[0]


def stop_sharing(db: Any, *, firm_id: str, client_id: str, rule_id: str) -> dict:
    row = next((r for r in split_rules(db, firm_id, client_id) if str(r["id"]) == str(rule_id)), None)
    if row is None:
        raise NotFound("That rule was not found.")
    privileged_for(db).table("cost_centre_split_rules").delete().eq("id", rule_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    return row


def set_centre_budget(db: Any, *, firm_id: str, client_id: str, centre_id: str, account_id: str, fy: str, budget_paise: Optional[int], user_id: Optional[str]) -> dict:
    """A year's budget of one centre for one account. None takes it away: no budget and a budget of nil are two different things."""
    if centre_id not in centre_names(db, firm_id, client_id):
        raise NotFound("That cost centre was not found.")
    if account_id not in income_and_expense_accounts(db, firm_id, client_id):
        raise NotPossible("Choose an income or expense account of this client.")
    was = centre_budgets(db, firm_id, client_id, fy).get((centre_id, account_id))
    own = privileged_for(db).table("cost_centre_budgets")
    if budget_paise is None:
        own.delete().eq("cost_centre_id", centre_id).eq("account_id", account_id).eq("fy", fy).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    else:
        own.upsert({"firm_id": firm_id, "client_id": client_id, "cost_centre_id": centre_id, "account_id": account_id, "fy": fy, "budget_paise": int(budget_paise),
                    "updated_by": user_id, "updated_at": _now()}, on_conflict="cost_centre_id,account_id,fy").execute()
    return {"cost_centre_id": centre_id, "account_id": account_id, "fy": fy, "budget_paise": budget_paise, "was_paise": was}


# ── The year ─────────────────────────────────────────────────────────────────

def _moves(own: label.Allocation) -> list[split.Move]:
    return [split.Move(line.cost_centre_id, line.account_id, line.account_kind, line.month,
                       line.credit_paise - line.debit_paise if line.account_kind == "income" else line.debit_paise - line.credit_paise)
            for line in label.income_and_expenditure_only(list(own.lines))]


def _sums(year: split.Year, centres: set[Optional[str]], kinds: dict[str, str]) -> dict[str, int]:
    out = {"income_paise": 0, "expense_paise": 0, "shared_paise": 0}
    for (centre, account), held in year.held.items():
        if centre in centres:
            out[f"{kinds.get(account, 'expense')}_paise"] += held.own + held.shared
            out["shared_paise"] += held.shared if kinds.get(account) == "expense" else 0
    return {**out, "result_paise": out["income_paise"] - out["expense_paise"]}


def year_by_centre(db: Any, firm_id: str, client_id: str, fy: str) -> dict[str, Any]:
    """Each centre from the top down: its own lines, its share of shared costs, its budget, and the total with the centres under it. The lines with no centre are the last row."""
    own = cost_centre_service.allocation(db, firm_id, client_id, fy)
    names, parents = centre_names(db, firm_id, client_id), centre_parents(db, firm_id, client_id)
    rules = [split.Rule(str(r["account_id"]), str(r["from_month"]), str(r["basis"]), {str(k): int(v) for k, v in (r.get("shares") or {}).items()}) for r in split_rules(db, firm_id, client_id)]
    budgets = centre_budgets(db, firm_id, client_id, fy)
    titles = {line.account_id: line.account_name for line in own.lines}
    kinds = {line.account_id: line.account_kind for line in own.lines}
    if budgets:
        for i, a in income_and_expense_accounts(db, firm_id, client_id).items():
            titles.setdefault(i, str(a["account_name"]))
            kinds.setdefault(i, _kind(a.get("account_type")))
    year = split.the_year(_moves(own), rules, titles)
    planned = split.against_budget(year, budgets, kinds)
    rows = []
    for centre, depth in split.in_order(names, parents):
        under = set(split.below(centre, parents))
        budgeted = [b for c in {centre, *under} for b in planned.get(c, []) if b["budget_paise"] is not None]
        rows.append({"cost_centre_id": centre, "name": names[centre], "parent_id": parents.get(centre), "depth": depth, "has_sub_centres": bool(under), **_sums(year, {centre}, kinds),
                     "with_sub_centres": _sums(year, {centre, *under}, kinds) if under else None,
                     "budget": _budget_total(budgeted),
                     "accounts": [{**b, "account_name": titles.get(b["account_id"], "Unnamed account"), "own_paise": _own(year, centre, b["account_id"]),
                                   "shared_paise": b["actual_paise"] - _own(year, centre, b["account_id"])} for b in planned.get(centre, [])]})
    return {"own": own, "rows": rows, "no_centre": {"name": label.UNALLOCATED, **_sums(year, {None}, kinds)} if any(c is None for c, _ in year.held) else None,
            "said": [*year.said, *([split.SHARES_NOTE] if rules else [])]}


def _own(year: split.Year, centre: str, account: str) -> int:
    held = year.held.get((centre, account))
    return held.own if held else 0


def _budget_total(rows: list[dict]) -> Optional[dict[str, int]]:
    """What was planned for a centre and those under it, and what the budgeted accounts came to. None where nothing is budgeted."""
    if not rows:
        return None
    def side(kind: str, key: str) -> int:
        return sum(int(r[key]) for r in rows if (r["kind"] == "income") == (kind == "income"))
    return {"income_budget_paise": side("income", "budget_paise"), "income_actual_paise": side("income", "actual_paise"),
            "expense_budget_paise": side("expense", "budget_paise"), "expense_actual_paise": side("expense", "actual_paise")}


# ── The balance sheet ────────────────────────────────────────────────────────

def balance_sheet_of_the_centres(db: Any, firm_id: str, client_id: str, as_at: date, under: Optional[str]) -> dict[str, Any]:
    """The centres directly under `under` (or at the top) as columns, each with everything below it, and one column for what is left: `under`'s own lines, or the lines with no centre."""
    names, parents = centre_names(db, firm_id, client_id), centre_parents(db, firm_id, client_id)
    if under is not None and under not in names:
        raise NotFound("That cost centre was not found.")
    start, _end = fy_bounds(ist_fy_label(as_at))
    found = privileged_for(db).rpc("cost_centre_standings", {"p_firm": firm_id, "p_client": client_id, "p_as_at": as_at.isoformat(), "p_year_start": start}).execute().data
    if not isinstance(found, list):
        raise RuntimeError("cost_centre_standings did not answer with a list")
    standings = [split.Standing(str(r["cost_centre_id"]) if r.get("cost_centre_id") else None, str(r["account_id"]), _kind(r.get("account_type")), int(r.get("net_paise") or 0),
                                int(r.get("earlier_paise") or 0)) for r in found]
    accounts = {str(r["account_id"]): r for r in found}
    order = [c for c, _depth in split.in_order(names, parents)]
    shown = [c for c in order if parents.get(c) == under] if under else [c for c in order if not split.path_up(c, parents)]
    columns: dict[Optional[str], set[Optional[str]]] = {c: {c, *split.below(c, parents)} for c in shown}
    rest: Optional[str] = under
    columns[rest] = {rest}
    cols = split.balance_columns(standings, columns)
    lines = []
    for account in sorted({a for c in cols for a in c.lines}, key=lambda a: (str(accounts[a].get("account_code") or ""), str(accounts[a].get("account_name") or ""))):
        amounts = [c.lines.get(account, 0) for c in cols]
        if any(amounts):
            lines.append({"account_id": account, "account_name": accounts[account].get("account_name"), "kind": _kind(accounts[account].get("account_type")), "amounts_paise": amounts,
                          "total_paise": sum(amounts)})
    title = f"{names[under]} itself" if under else label.UNALLOCATED
    return {"as_at": as_at.isoformat(), "under": under, "note": split.BALANCE_NOTE, "lines": lines, "columns": [{
        "cost_centre_id": c.centre, "name": title if c.centre == rest else names[str(c.centre)], "assets_paise": c.assets, "liabilities_and_capital_paise": c.owed,
        "result_of_earlier_years_paise": c.result_earlier, "result_of_the_year_paise": c.result_year, "owed_to_the_rest_paise": c.owed_to_the_rest_paise} for c in cols]}
