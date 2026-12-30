"""A client's own groups of accounts, and the statements added up by them (POST-B-189, migration 996).

This FETCHES and WRITES; `domain/reporting/chart_groups` decides where a group may go and adds a statement up. The figures are the reporting engine's own for the same dates and basis, so a group's total
is the sum of lines the ordinary statement shows. Both tables are the server's alone and every read and write names the firm and the client.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Optional, Sequence

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from domain.reporting import ReportingService
from domain.reporting import chart_groups as rule

#: PostgREST puts an `in` list in the address, which has a length.
_CHUNK = 100
TRIAL_BALANCE, PROFIT_AND_LOSS, BALANCE_SHEET = "trial-balance", "profit-loss", "balance-sheet"
#: One read of the ledger a column. Two years by the month is the most a screen lays side by side.
MOST_COLUMNS = 25
_TB_FIGURES = ("opening_debit_paise", "opening_credit_paise", "period_debit_paise", "period_credit_paise", "total_debit_paise", "total_credit_paise")


class NotPossible(ValueError):
    """A change that cannot be made, in words for the person who asked."""


class GroupNotFound(LookupError):
    pass


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── What is recorded ─────────────────────────────────────────────────────────

def chart_groups_of(db: Any, firm_id: str, client_id: str) -> dict[str, rule.ChartGroup]:
    rows = fetch_all(lambda: privileged_for(db).table("chart_groups").select("id, name, kind, parent_id").eq("firm_id", firm_id).eq("client_id", client_id),
                     "id", label="chart_groups", strict=True)
    return {str(r["id"]): rule.ChartGroup(str(r["id"]), str(r["name"]), rule.kind_of(r["kind"]), str(r["parent_id"]) if r.get("parent_id") else None) for r in rows}


def group_of_each_account(db: Any, firm_id: str, client_id: str) -> dict[str, str]:
    rows = fetch_all(lambda: privileged_for(db).table("chart_group_accounts").select("id, account_id, group_id").eq("firm_id", firm_id).eq("client_id", client_id),
                     "id", label="chart_group_accounts", strict=True)
    return {str(r["account_id"]): str(r["group_id"]) for r in rows}


def chart_of(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """The accounts this client's books use: its own and the firm's."""
    own = fetch_all(lambda: privileged_for(db).table("chart_of_accounts").select(
        "id, account_code, account_name, account_type, account_subtype, parent_group, sub_group, is_active").eq("firm_id", firm_id).eq("client_id", client_id),
        "id", label="chart_groups.own", strict=True)
    shared = fetch_all(lambda: privileged_for(db).table("chart_of_accounts").select(
        "id, account_code, account_name, account_type, account_subtype, parent_group, sub_group, is_active").eq("firm_id", firm_id).is_("client_id", "null"),
        "id", label="chart_groups.firm", strict=True)
    return sorted([*own, *shared], key=lambda a: (str(a.get("account_code") or ""), str(a.get("account_name") or "")))


def for_the_screen(db: Any, firm_id: str, client_id: str) -> dict[str, Any]:
    groups, homes, chart = chart_groups_of(db, firm_id, client_id), group_of_each_account(db, firm_id, client_id), chart_of(db, firm_id, client_id)
    held: dict[str, int] = {}
    for a in chart:
        home = homes.get(str(a["id"]))
        if home:
            held[home] = held.get(home, 0) + 1
    return {
        "groups": [{"id": g.id, "name": g.name, "kind": g.kind, "parent_id": g.parent_id, "depth": depth, "accounts": held.get(g.id, 0)} for g, depth in rule.in_order(groups)],
        "accounts": [{"id": str(a["id"]), "account_code": a.get("account_code"), "account_name": a.get("account_name"), "kind": rule.kind_of(a.get("account_type")),
                      "is_active": a.get("is_active") is not False, "group_id": homes.get(str(a["id"]))} for a in chart],
        "kinds": rule.KIND_WORDS,
        # How many accounts the chart already says a heading of, and that are in no group: what the first set of groups would place.
        "from_headings": len([a for a in rule.from_headings(chart) if a not in homes]),
    }


# ── Changes ──────────────────────────────────────────────────────────────────

def add_a_group(db: Any, *, firm_id: str, client_id: str, name: str, kind: str, parent_id: Optional[str], user_id: Optional[str]) -> dict:
    groups = chart_groups_of(db, firm_id, client_id)
    problem = rule.problem_with(name, kind, parent_id, groups)
    if problem:
        raise NotPossible(problem)
    return (privileged_for(db).table("chart_groups").insert({"firm_id": firm_id, "client_id": client_id, "name": " ".join(name.split()), "kind": kind, "parent_id": parent_id, "made_by": "person",
                                                             "updated_by": user_id, "updated_at": _stamp()}).execute()).data[0]


def rename_or_move(db: Any, *, firm_id: str, client_id: str, group_id: str, name: str, parent_id: Optional[str], user_id: Optional[str]) -> tuple[dict, dict]:
    """The group as it was and as it is. Everything in it and under it goes with it."""
    groups = chart_groups_of(db, firm_id, client_id)
    if group_id not in groups:
        raise GroupNotFound("That group was not found.")
    was = groups[group_id]
    problem = rule.problem_with(name, was.kind, parent_id, groups, group_id)
    if problem:
        raise NotPossible(problem)
    privileged_for(db).table("chart_groups").update({"name": " ".join(name.split()), "parent_id": parent_id, "updated_by": user_id, "updated_at": _stamp()}).eq("id", group_id).eq(
        "firm_id", firm_id).eq("client_id", client_id).execute()
    return {"name": was.name, "parent_id": was.parent_id}, {"name": " ".join(name.split()), "parent_id": parent_id}


def take_away_a_group(db: Any, *, firm_id: str, client_id: str, group_id: str, user_id: Optional[str]) -> dict:
    """Remove one group. Its sub-groups and its accounts go to the group above it, or to none where it was at the top; no account and no entry is touched."""
    groups = chart_groups_of(db, firm_id, client_id)
    if group_id not in groups:
        raise GroupNotFound("That group was not found.")
    going = groups[group_id]
    rest = {k: g for k, g in groups.items() if k != group_id}
    for child in [g for g in groups.values() if g.parent_id == group_id]:
        problem = rule.problem_with(child.name, child.kind, going.parent_id, rest, child.id)
        if problem:
            raise NotPossible(f"{problem} Rename {child.name} first, then remove {going.name}.")
    own = privileged_for(db)
    own.table("chart_groups").update({"parent_id": going.parent_id, "updated_by": user_id, "updated_at": _stamp()}).eq("parent_id", group_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    if going.parent_id:
        own.table("chart_group_accounts").update({"group_id": going.parent_id, "updated_by": user_id, "updated_at": _stamp()}).eq("group_id", group_id).eq("firm_id", firm_id).eq(
            "client_id", client_id).execute()
    else:
        own.table("chart_group_accounts").delete().eq("group_id", group_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    own.table("chart_groups").delete().eq("id", group_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    return {"name": going.name, "kind": going.kind, "parent_id": going.parent_id}


def put_accounts_in(db: Any, *, firm_id: str, client_id: str, account_ids: Sequence[str], group_id: Optional[str], user_id: Optional[str]) -> int:
    """Put these accounts in a group, or in none. Each must be on this client's chart and of the group's kind."""
    chart = {str(a["id"]): a for a in chart_of(db, firm_id, client_id)}
    if any(a not in chart for a in account_ids):
        raise NotPossible("Choose the accounts from this client's own chart.")
    wanted = sorted(set(account_ids))
    if group_id is None:
        for at in range(0, len(wanted), _CHUNK):
            privileged_for(db).table("chart_group_accounts").delete().eq("firm_id", firm_id).eq("client_id", client_id).in_("account_id", wanted[at:at + _CHUNK]).execute()
        return len(wanted)
    groups = chart_groups_of(db, firm_id, client_id)
    if group_id not in groups:
        raise GroupNotFound("That group was not found.")
    group = groups[group_id]
    other = next((chart[a] for a in wanted if rule.kind_of(chart[a].get("account_type")) != group.kind), None)
    if other:
        raise NotPossible(f"{group.name} holds {rule.KIND_WORDS[group.kind].lower()}, and {other['account_name']} is one of the "
                          f"{rule.KIND_WORDS[rule.kind_of(other.get('account_type'))].lower()}.")
    _place(db, firm_id, client_id, dict.fromkeys(wanted, group_id), user_id)
    return len(wanted)


def _place(db: Any, firm_id: str, client_id: str, homes: Mapping[str, str], user_id: Optional[str]) -> None:
    each = sorted(homes.items())
    for at in range(0, len(each), _CHUNK):
        privileged_for(db).table("chart_group_accounts").upsert([{"firm_id": firm_id, "client_id": client_id, "account_id": a, "group_id": g, "updated_by": user_id, "updated_at": _stamp()}
                                                                 for a, g in each[at:at + _CHUNK]], on_conflict="client_id,account_id").execute()


def _place_by_names(db: Any, firm_id: str, client_id: str, paths: Mapping[str, tuple[str, tuple[str, ...]]], made_by: str, user_id: Optional[str]) -> dict[str, int]:
    """Put each account that is in no group where its path of names says, making the groups that are not there. {account: (kind, names from the top)}."""
    homes = group_of_each_account(db, firm_id, client_id)
    paths = {a: (kind, names[:rule.DEEPEST]) for a, (kind, names) in paths.items() if a not in homes and names}
    groups = chart_groups_of(db, firm_id, client_id)
    made = 0
    for kind, names in rule.missing_groups(dict.fromkeys(paths.values()), groups):
        parent = rule.found_at(kind, names[:-1], groups) if len(names) > 1 else None
        row = (privileged_for(db).table("chart_groups").insert({"firm_id": firm_id, "client_id": client_id, "name": " ".join(names[-1].split())[:rule.NAME_MAX], "kind": kind, "parent_id": parent,
                                                                "made_by": made_by, "updated_by": user_id, "updated_at": _stamp()}).execute()).data[0]
        groups[str(row["id"])] = rule.ChartGroup(str(row["id"]), str(row["name"]), kind, parent)
        made += 1
    placed = {a: g for a, (kind, names) in paths.items() for g in [rule.found_at(kind, names, groups)] if g}
    _place(db, firm_id, client_id, placed, user_id)
    return {"groups": made, "accounts": len(placed)}


def start_from_the_headings(db: Any, *, firm_id: str, client_id: str, user_id: Optional[str]) -> dict[str, int]:
    """A first set of groups from what the chart already says of each account. One already in a group stays where a person put it."""
    chart = chart_of(db, firm_id, client_id)
    kinds = {str(a["id"]): rule.kind_of(a.get("account_type")) for a in chart}
    return _place_by_names(db, firm_id, client_id, {a: (kinds[a], tuple(names)) for a, names in rule.from_headings(chart).items()}, "headings", user_id)


def bring_from_tally(db: Any, *, firm_id: str, client_id: str, paths: Mapping[str, Sequence[str]], user_id: Optional[str]) -> dict[str, int]:
    """The groups each imported ledger was under in Tally, all of them, from the top. {account: names}. An account is grouped by its own kind here, so a tax ledger Tally keeps with the liabilities and
    this chart holds as an asset has a group of the same name among the assets."""
    kinds = {str(a["id"]): rule.kind_of(a.get("account_type")) for a in chart_of(db, firm_id, client_id)}
    return _place_by_names(db, firm_id, client_id, {a: (kinds[a], tuple(names)) for a, names in paths.items() if a in kinds}, "tally", user_id)


def take_back_empty_tally_groups(db: Any, *, firm_id: str, client_id: str) -> int:
    """The groups an import made that nothing is in any more, the deepest first. One a person has put anything in or under stays."""
    rows = fetch_all(lambda: privileged_for(db).table("chart_groups").select("id, parent_id, made_by").eq("firm_id", firm_id).eq("client_id", client_id), "id", label="chart_groups.made_by", strict=True)
    used = set(group_of_each_account(db, firm_id, client_id).values())
    left, gone = {str(r["id"]): r for r in rows}, 0
    while True:
        parents = {str(r["parent_id"]) for r in left.values() if r.get("parent_id")}
        empty = [k for k, r in left.items() if r.get("made_by") == "tally" and k not in used and k not in parents]
        if not empty:
            return gone
        for at in range(0, len(empty), _CHUNK):
            privileged_for(db).table("chart_groups").delete().eq("firm_id", firm_id).eq("client_id", client_id).in_("id", empty[at:at + _CHUNK]).execute()
        for k in empty:
            left.pop(k)
        gone += len(empty)


# ── A statement by group ─────────────────────────────────────────────────────

def _lines(answer: Mapping[str, Any], what: str) -> list[dict]:
    if what == TRIAL_BALANCE:
        return list(answer.get("lines") or [])
    parts = [answer.get(k) for k in ("revenue", "cost_of_sales", "operating_expenses")] if what == PROFIT_AND_LOSS else [
        part for k in ("assets", "liabilities", "equity") for part in (answer.get(k) or [])]
    return [ln for part in parts if part for ln in part.get("lines") or []]


def _kind_on(line: Mapping[str, Any], what: str, revenue: set[str]) -> str:
    if line.get("account_type"):
        return rule.kind_of(line["account_type"])
    return ("Revenue" if str(line["account_id"]) in revenue else "Expense") if what == PROFIT_AND_LOSS else "Asset"


def grouped_statement(engine: ReportingService, db: Any, *, firm_id: str, client_id: str, what: str, windows: Iterable[tuple[Optional[str], Optional[str]]], basis: str) -> dict[str, Any]:
    """One statement as rows by group. Each window is a column of the profit and loss, or its end a column of the balance sheet; a trial balance has one, with its own six figures."""
    merged: dict[str, dict[str, Any]] = {}
    totals: list[dict[str, Any]] = []
    for n, (start, end) in enumerate(windows):
        answer = (engine.trial_balance(firm_id, client_id, end, basis=basis, start_date=start) if what == TRIAL_BALANCE else
                  engine.profit_loss(firm_id, client_id, start, end, basis=basis) if what == PROFIT_AND_LOSS else
                  engine.balance_sheet(firm_id, client_id, end, basis=basis))
        revenue = {str(ln["account_id"]) for ln in (answer.get("revenue") or {}).get("lines") or []}
        for ln in _lines(answer, what):
            row = merged.setdefault(str(ln["account_id"]), {"code": str(ln.get("account_code") or ""), "name": str(ln.get("account_name") or ""), "kind": _kind_on(ln, what, revenue), "figures": {}})
            row["figures"].update({k: int(ln.get(k) or 0) for k in _TB_FIGURES} if what == TRIAL_BALANCE else {str(n): int(ln.get("amount_paise", ln.get("balance_paise")) or 0)})
        totals.append(_totals(answer, what))
    lines = [rule.StatementLine(a, r["code"], r["name"], r["kind"], r["figures"]) for a, r in merged.items()]
    groups = chart_groups_of(db, firm_id, client_id) if db is not None else {}
    return {"statement": what, "basis": basis, "has_groups": bool(groups), "kinds": rule.KIND_WORDS, "totals": totals,
            "rows": rule.by_group(lines, groups, group_of_each_account(db, firm_id, client_id) if groups else {})}


def _totals(answer: Mapping[str, Any], what: str) -> dict[str, Any]:
    if what == TRIAL_BALANCE:
        summed = {k: sum(int(ln.get(k) or 0) for ln in answer.get("lines") or []) for k in _TB_FIGURES[:4]}
        return {**summed, "start_date": answer.get("start_date"), "as_of_date": answer.get("as_of_date"), "total_debit_paise": int(answer.get("total_debit_paise") or 0),
                "total_credit_paise": int(answer.get("total_credit_paise") or 0), "is_balanced": bool(answer.get("is_balanced")), "period_gap": answer.get("period_gap")}
    if what == PROFIT_AND_LOSS:
        spent = sum(int((answer.get(k) or {}).get("total_paise") or 0) for k in ("cost_of_sales", "operating_expenses"))
        return {"start_date": answer.get("start_date"), "end_date": answer.get("end_date"), "Revenue": int((answer.get("revenue") or {}).get("total_paise") or 0), "Expense": spent,
                "net_profit_paise": int(answer.get("net_profit_paise") or 0)}
    return {"as_of_date": answer.get("as_of_date"), "is_balanced": bool(answer.get("is_balanced")),
            **{kind: sum(int(part.get("total_paise") or 0) for part in answer.get(key) or []) for kind, key in (("Asset", "assets"), ("Liability", "liabilities"), ("Equity", "equity"))}}
