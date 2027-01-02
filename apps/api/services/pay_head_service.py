"""A client's own pay heads and what each of its employees has of them (migration 967, POST-A-086).

`domain/payroll/pay_heads` is the rule; this reads and writes `payroll_pay_heads` and `payroll_employee_pay_heads`, which only the API may touch: every read and
write goes through the privileged client whatever client the caller holds, and names the firm and the client. A failed read raises: a month is not paid on "no pay
heads" because the database was away.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for, service_db_or_503
from core.ist_clock import ist_today
from domain.payroll import pay_formula, pay_heads
from domain.payroll.contribution_rate import month_words

_RELEASED = ("finalized", "paid")


# ── reads ────────────────────────────────────────────────────────────────────

def heads(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """The client's heads, the oldest first: that is the order deductions are taken in."""
    found = (privileged_for(db).table("payroll_pay_heads").select(
        "id, name, side, nature, pf_wages, esi_wages, taxable, follows_attendance, carries_forward, is_active, created_at")
        .eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
    return sorted(found, key=lambda h: (str(h.get("created_at") or ""), str(h["id"])))


def amounts(db: Any, firm_id: str, client_id: str, employee_id: Optional[str] = None) -> list[dict]:
    """Every amount recorded for the client's employees, or for one of them, the earliest first."""
    def query():
        q = (privileged_for(db).table("payroll_employee_pay_heads").select("id, employee_id, head_id, amount_paise, from_month, last_month")
             .eq("firm_id", firm_id).eq("client_id", client_id))
        return q.eq("employee_id", employee_id) if employee_id else q
    return sorted(fetch_all(query, "id", label="payroll_employee_pay_heads", strict=True), key=lambda r: str(r["from_month"]))


def formulas(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """The formulas recorded for the client's heads (migration 994), the earliest first."""
    return sorted(fetch_all(lambda: privileged_for(db).table("payroll_pay_head_formulas").select("id, head_id, from_month, formula").eq("firm_id", firm_id)
                            .eq("client_id", client_id), "id", label="payroll_pay_head_formulas", strict=True), key=lambda r: str(r["from_month"]))


def heads_with_their_formulas(db: Any, firm_id: str, client_id: str) -> list[dict]:
    texts = formulas(db, firm_id, client_id)
    return [{**h, "formulas": [f for f in texts if str(f["head_id"]) == str(h["id"])]} for h in heads(db, firm_id, client_id)]


def _by_formula(rows: list[dict]) -> bool:
    """Whether anybody's amount is worked out and not typed. The formulas are read only then."""
    return any(r.get("amount_paise") is None for r in rows)


def _left_over(db: Any, firm_id: str, client_id: str, month: str) -> dict[str, dict[str, int]]:
    """What the released months of the year before `month` could not take of a deduction. A draft has taken nothing, so it leaves nothing over."""
    since = f"{int(month[:4]) - 1}{month[4:]}"
    runs = (privileged_for(db).table("payroll_runs").select("id, month").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(_RELEASED)).gte("month", since).lt("month", month).execute().data) or []
    by_id = {str(r["id"]): str(r["month"])[:7] for r in runs}
    if not by_id:
        return {}
    slips = fetch_all(lambda: privileged_for(db).table("payroll_slips").select("id, run_id, employee_id, own_heads").in_("run_id", list(by_id)),
                      "id", label="pay_heads.left_over", strict=True)
    return pay_heads.left_over((by_id[str(s["run_id"])], s) for s in slips)


def held_for(db: Any, firm_id: str, client_id: str, month: str) -> dict[str, list[pay_heads.Held]]:
    """{employee: the heads that count in `month`}, what an earlier month could not take of a deduction included."""
    known = {str(h["id"]): h for h in heads(db, firm_id, client_id)}
    if not known:
        return {}
    given = amounts(db, firm_id, client_id)
    texts = pay_heads.formula_in_force(formulas(db, firm_id, client_id), month) if _by_formula(given) else {}
    rows: dict[str, list[dict]] = {}
    for r in given:
        rows.setdefault(str(r["employee_id"]), []).append(r)
    owed = _left_over(db, firm_id, client_id, month) if any(h["side"] == pay_heads.DEDUCTION for h in known.values()) else {}
    out = {e: pay_heads.held_from(rows.get(e, ()), known, month, owed.get(e), texts) for e in {*rows, *owed}}
    return {e: held for e, held in out.items() if held}


def put_on_all(db: Any, firm_id: str, client_id: str, month: str, employees: list[dict]) -> list[dict]:
    """The employees with this month's heads on their rows, which is where every computation reads them (`pay_heads.held_by`)."""
    held = held_for(db, firm_id, client_id, month)
    return [pay_heads.put_on(e, held.get(str(e.get("id")))) for e in employees]


def put_on_a_roster(db: Any, firm_id: str, month: str, employees: list[dict]) -> list[dict]:
    """`put_on_all` for a list that may span clients. The earnings alone are read by it, so nothing is asked of the earlier payslips."""
    clients = {str(e["client_id"]) for e in employees if e.get("client_id")}
    if not clients:
        return employees
    known: dict[str, dict] = {}
    for h in fetch_all(lambda: privileged_for(db).table("payroll_pay_heads").select(
            "id, client_id, name, side, nature, pf_wages, esi_wages, taxable, follows_attendance, carries_forward, created_at")
            .eq("firm_id", firm_id).eq("side", pay_heads.EARNING), "id", label="pay_heads.roster", strict=True):
        if str(h["client_id"]) in clients:
            known[str(h["id"])] = h
    if not known:
        return employees
    given = [r for r in fetch_all(lambda: privileged_for(db).table("payroll_employee_pay_heads").select("id, employee_id, head_id, amount_paise, from_month, last_month")
                                  .eq("firm_id", firm_id), "id", label="pay_heads.roster_amounts", strict=True) if str(r["head_id"]) in known]
    texts = pay_heads.formula_in_force(fetch_all(lambda: privileged_for(db).table("payroll_pay_head_formulas").select("id, head_id, from_month, formula").eq("firm_id", firm_id),
                                                 "id", label="pay_heads.roster_formulas", strict=True), month) if _by_formula(given) else {}
    rows: dict[str, list[dict]] = {}
    for r in given:
        rows.setdefault(str(r["employee_id"]), []).append(r)
    return [pay_heads.put_on(e, pay_heads.held_from(rows.get(str(e.get("id")), ()), known, month, None, texts)) for e in employees]


def for_the_screen(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """Each head, how many people have it this month, and whether it was ever given to anybody (one that was is switched off, not removed)."""
    month = ist_today().isoformat()[:7]
    by_person: dict[str, list[dict]] = {}
    for r in amounts(db, firm_id, client_id):
        by_person.setdefault(str(r["employee_id"]), []).append(r)
    now = [head for rows in by_person.values() for head in pay_heads.in_force(rows, month)]
    given = {str(r["head_id"]) for rows in by_person.values() for r in rows}
    return [{**h, "people": now.count(str(h["id"])), "ever_given": str(h["id"]) in given} for h in heads_with_their_formulas(db, firm_id, client_id)]


# ── a head ───────────────────────────────────────────────────────────────────

def one_head(db: Any, firm_id: str, client_id: str, head_id: str) -> dict:
    found = next((h for h in heads(db, firm_id, client_id) if str(h["id"]) == str(head_id)), None)
    if found is None:
        raise HTTPException(status_code=404, detail="That pay head was not found.")
    return found


def _clean(values: dict, taken: list[str]) -> dict:
    name = " ".join(str(values.get("name") or "").split())
    side = str(values.get("side") or "")
    follows, carries = values.get("follows_attendance", True), values.get("carries_forward", True)
    row: dict[str, Any] = {"name": name, "side": side, "nature": str(values.get("nature") or ""), "pf_wages": bool(values.get("pf_wages")), "esi_wages": bool(values.get("esi_wages")),
           "taxable": bool(values.get("taxable", True)), "follows_attendance": follows is not False, "carries_forward": carries is not False}
    wrong = pay_heads.problems(name=name, side=side, nature=row["nature"], pf_wages=row["pf_wages"], esi_wages=row["esi_wages"], taxable=row["taxable"], taken=taken)
    if unsaid := pay_heads.not_said(side, follows, carries):
        wrong.append(unsaid)
    if wrong:
        raise HTTPException(status_code=422, detail=" ".join(wrong))
    return row


def add_head(db: Any, *, firm_id: str, client_id: str, values: dict, user_id: Optional[str]) -> dict:
    row = _clean(values, [str(h["name"]) for h in heads(db, firm_id, client_id)])
    saved = (service_db_or_503("Saving a pay head").table("payroll_pay_heads").insert({
        "firm_id": firm_id, "client_id": client_id, "name": row["name"], "side": row["side"], "nature": row["nature"], "pf_wages": row["pf_wages"],
        "esi_wages": row["esi_wages"], "taxable": row["taxable"], "follows_attendance": row["follows_attendance"], "carries_forward": row["carries_forward"],
        "is_active": True, "updated_by": user_id}).execute().data) or [row]
    return saved[0]


def change_head(db: Any, *, firm_id: str, client_id: str, head_id: str, values: dict, user_id: Optional[str]) -> dict:
    """Change what a head is called or counts for. It holds for every month worked out from now on; a released payslip keeps its own line."""
    was = one_head(db, firm_id, client_id, head_id)
    row = _clean({**was, **values, "side": was["side"]}, [str(h["name"]) for h in heads(db, firm_id, client_id) if str(h["id"]) != str(head_id)])
    is_active = bool(values.get("is_active", was["is_active"]))
    if row["follows_attendance"] and any(str(f["head_id"]) == str(head_id) and pay_formula.counts_days(str(f["formula"])) for f in formulas(db, firm_id, client_id)):
        raise HTTPException(status_code=422, detail=pay_formula.CUT_TWICE)
    (service_db_or_503("Changing a pay head").table("payroll_pay_heads").update({
        "name": row["name"], "nature": row["nature"], "pf_wages": row["pf_wages"], "esi_wages": row["esi_wages"], "taxable": row["taxable"],
        "follows_attendance": row["follows_attendance"], "carries_forward": row["carries_forward"], "is_active": is_active, "updated_by": user_id, "updated_at": _now(),
    }).eq("id", head_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
    return {**was, **row, "is_active": is_active}


def remove_head(db: Any, *, firm_id: str, client_id: str, head_id: str) -> dict:
    """Take away a head nobody ever had. One somebody had is switched off instead, so what a released month paid can still be traced to it."""
    head = one_head(db, firm_id, client_id, head_id)
    if any(str(r["head_id"]) == str(head_id) for r in amounts(db, firm_id, client_id)):
        raise HTTPException(status_code=409, detail=f"{head['name']} has been given to somebody, so it is switched off and not removed. End it for the people who have "
                                                    "it, then switch it off.")
    service_db_or_503("Removing a pay head").table("payroll_pay_heads").delete().eq("id", head_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    return head


# ── a person's amount ────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _month_after(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y + m // 12}-{m % 12 + 1:02d}"


def _released_with_a_payslip(db: Any, firm_id: str, client_id: str, employee_ids: list[str], since: str) -> dict[str, str]:
    """{employee: the last released month from `since` they have a payslip in}."""
    runs = (privileged_for(db).table("payroll_runs").select("id, month").eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(_RELEASED)).gte("month", since).execute().data) or []
    by_id = {str(r["id"]): str(r["month"])[:7] for r in runs}
    if not by_id:
        return {}
    out: dict[str, str] = {}
    wanted = set(employee_ids)
    for s in fetch_all(lambda: privileged_for(db).table("payroll_slips").select("id, run_id, employee_id").in_("run_id", list(by_id)), "id",
                       label="pay_heads.released", strict=True):
        who, month = str(s["employee_id"]), by_id[str(s["run_id"])]
        if who in wanted and month > out.get(who, ""):
            out[who] = month
    return out


def refuse_a_released_month(db: Any, firm_id: str, client_id: str, employee_ids: list[str], since: str, what: str) -> None:
    held = _released_with_a_payslip(db, firm_id, client_id, employee_ids, since)
    if held:
        raise HTTPException(status_code=409, detail=f"{what} The payroll of {month_words(max(held.values()))} is released and keeps what it paid, so choose a later "
                                                    "month or take that release back first.")


def give(db: Any, *, firm_id: str, client_id: str, head_id: str, employee_ids: list[str], amount_paise: Optional[int], from_month: str, last_month: Optional[str],
         user_id: Optional[str]) -> dict:
    """Give a head to one or more employees from a month, at an amount or, with none, by the head's own formula. It takes over from one of the same head that began earlier
    (`pay_heads.in_force`)."""
    head = one_head(db, firm_id, client_id, head_id)
    wrong = pay_heads.amount_problems(amount_paise=amount_paise, from_month=from_month, last_month=last_month)
    if wrong:
        raise HTTPException(status_code=422, detail=" ".join(wrong))
    if not head["is_active"]:
        raise HTTPException(status_code=422, detail=f"{head['name']} is switched off. Switch it on before giving it to anybody.")
    if amount_paise is None and str(head_id) not in pay_heads.formula_in_force(formulas(db, firm_id, client_id), from_month):
        raise HTTPException(status_code=422, detail=f"{head['name']} has no formula for {month_words(from_month)}. Give an amount, or write its formula first.")
    refuse_a_released_month(db, firm_id, client_id, employee_ids, from_month, "This cannot start in that month.")
    store = service_db_or_503("Giving a pay head")
    wanted = set(employee_ids)
    if any(str(r["head_id"]) == str(head_id) and str(r["employee_id"]) in wanted and str(r["from_month"]) == from_month for r in amounts(store, firm_id, client_id)):
        raise HTTPException(status_code=409, detail=f"An amount of {head['name']} from {month_words(from_month)} is already recorded for "
                                                    f"{'this employee' if len(wanted) == 1 else 'one of them'}. Remove it first.")
    store.table("payroll_employee_pay_heads").insert([{
        "firm_id": firm_id, "client_id": client_id, "employee_id": e, "head_id": head_id, "amount_paise": amount_paise, "from_month": from_month,
        "last_month": last_month, "updated_by": user_id} for e in employee_ids]).execute()
    return {"given": len(employee_ids)}


def employees_of_client(db: Any, firm_id: str, client_id: str, employee_ids: list[str]) -> set[str]:
    """Which of these are employees of this client of this firm. The caller answers 404 for the rest, in the words `employee_of_client` uses."""
    found = fetch_all(lambda: privileged_for(db).table("payroll_employees").select("id").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                      label="pay_heads.employees", strict=True)
    return {str(e["id"]) for e in found} & {str(i) for i in employee_ids}


def _amount(db: Any, firm_id: str, client_id: str, amount_id: str) -> dict:
    found = next((r for r in amounts(db, firm_id, client_id) if str(r["id"]) == str(amount_id)), None)
    if found is None:
        raise HTTPException(status_code=404, detail="That amount was not found.")
    return found


def end(db: Any, *, firm_id: str, client_id: str, amount_id: str, last_month: str, user_id: Optional[str]) -> dict:
    """The last month a person has it."""
    row = _amount(db, firm_id, client_id, amount_id)
    if not pay_heads.is_month(last_month) or last_month < str(row["from_month"]):
        raise HTTPException(status_code=422, detail="Say the last salary month, not before the month it started.")
    refuse_a_released_month(db, firm_id, client_id, [str(row["employee_id"])], _month_after(last_month), "It cannot end then.")
    (service_db_or_503("Ending a pay head").table("payroll_employee_pay_heads").update({"last_month": last_month, "updated_by": user_id, "updated_at": _now()})
     .eq("id", amount_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
    return {**row, "last_month": last_month}


def take_away(db: Any, *, firm_id: str, client_id: str, amount_id: str) -> dict:
    """Take away an amount recorded by mistake. Refused once a released month could hold it: that one is ended."""
    row = _amount(db, firm_id, client_id, amount_id)
    refuse_a_released_month(db, firm_id, client_id, [str(row["employee_id"])], str(row["from_month"]), "It cannot be removed.")
    (service_db_or_503("Removing a pay head's amount").table("payroll_employee_pay_heads").delete().eq("id", amount_id).eq("firm_id", firm_id)
     .eq("client_id", client_id).execute())
    return row
