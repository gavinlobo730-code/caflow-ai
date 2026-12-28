"""An appraisal's increment carried into the firm's own payroll as the member's salary from its date (POST-A-589).

The Partner decided the figure; `domain/payroll/increment` works it into the heads of the pay. What is written is an ordinary salary revision (migration 300),
the row a payroll run already reads, and the appraisal keeps which one it was (migration 960), so the same increment is never added twice.

THE FIRM'S OWN PAYROLL IS A PARTNER'S ALONE (guardrail G4), and the route asks that before anything here is read. What stands in the way is an answer in words
and not an error, because each has something the Partner does next: link the member to their employee, record their pay, switch payroll on.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from fastapi import HTTPException

from core.db_errors import error_code
from core.db_paging import fetch_all
from core.db_provider import privileged_for
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.payroll import increment as rule
from domain.payroll.salary_structure import percent_of
from domain.tds.provisions import provision
from services import practice_staff_link_service, voluntary_pf_service
from services.audit_service import log_event

_HEADS = (("Basic", "basic_paise"), ("HRA", "hra_percent"), ("Dearness allowance", "da_percent"), ("LTA", "lta_paise"), ("Medical", "medical_paise"),
          ("Special allowance", "special_allowance_paise"), ("Other allowances", "other_allowances_paise"))

NOT_LINKED = ("This member is not linked to an employee in the firm's own payroll. Link them under My practice, Payroll, on the employee's own record, then come "
              "back here.")
PAYROLL_OFF = "Payroll is not switched on for the firm's own practice, so there is no salary to change."
NO_INCREMENT = "This appraisal has no increment."
ALREADY = "This increment is already in the firm's payroll, from {day}."


def _month(m: str) -> str:
    return date(int(m[:4]), int(m[5:7]), 1).strftime("%B %Y")


def _months(ms: list[str]) -> str:
    said = [_month(m) for m in ms]
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"


def _in_heads(pay: dict) -> list[dict]:
    basic = int(pay.get("basic_paise") or 0)
    return [{"head": label, "paise": percent_of(basic, pay.get(column)) if column.endswith("_percent") else int(pay.get(column) or 0)} for label, column in _HEADS]


def _appraisal(db: Any, firm_id: str, member_id: str, financial_year: str) -> dict:
    rows = (db.table("team_appraisals").select("id, increment_monthly_paise, increment_effective_from, salary_revision_id")
            .eq("firm_id", firm_id).eq("member_id", member_id).eq("financial_year", financial_year).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="No appraisal is recorded for this member for that year.")
    return rows[0]


def _revisions(db: Any, firm_id: str, client_id: str, employee_id: str) -> list[dict]:
    return fetch_all(lambda: privileged_for(db).table("payroll_salary_revisions").select(
        "id, effective_from, basic_paise, hra_percent, da_percent, lta_paise, medical_paise, special_allowance_paise, other_allowances_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("employee_id", employee_id), "id", label="appraisal_increment.revisions", strict=True)


def _notes(effective: date, increment_paise: int, released: list[str], later: Optional[str]) -> list[str]:
    said = []
    first = rule.first_month_paid(effective)
    if effective.day != 1:
        said.append(f"Payroll pays a month at the salary in force on its first day, so this is first paid for {_month(first)}. What is owed for the days from "
                    f"{day_text(effective)} is arrears.")
    short = rule.paid_at_the_old_pay(released, effective)
    if short:
        whole = [m for m in short if m >= first]
        said.append(f"The payroll of {_months(short)} is released at the old salary and stays as it was paid. What {'it was' if len(short) == 1 else 'they were'} short is "
                    f"arrears{f', {rupee_text(increment_paise * len(whole))} at full attendance' + (' besides those days' if len(whole) != len(short) else '') if whole else ''}: add it as "
                    f"Arrears to the next run. Arrears are provident fund wages and salary of the month they are paid in, and the relief for tax on them is "
                    f"{provision('arrears_relief', event_date=effective)}.")
    if later:
        said.append(f"A later revision is already recorded from {day_text(later)}. It sets the whole salary again, so this increment ends on that day unless a new "
                    f"revision is recorded there too.")
    return said


def plan(db: Any, firm_id: str, member_id: str, financial_year: str) -> dict:
    """What carrying the increment would do: the pay before and after by head and what to know first, or why it cannot be done yet."""
    appraisal = _appraisal(db, firm_id, member_id, financial_year)
    amount, day = int(appraisal.get("increment_monthly_paise") or 0), str(appraisal.get("increment_effective_from") or "")[:10]
    answer: dict = {"why_not": None, "in_payroll": bool(appraisal.get("salary_revision_id")), "increment_paise": amount, "effective_from": day or None, "employee": None,
                    "before": [], "after": [], "before_total_paise": 0, "after_total_paise": 0, "notes": [], "client_id": None}
    if answer["in_payroll"]:
        return {**answer, "why_not": ALREADY.format(day=day_text(day))}
    if not amount or not day:
        return {**answer, "why_not": NO_INCREMENT}
    roster = practice_staff_link_service.roster(db, firm_id)
    answer["client_id"] = roster["practice_client_id"]
    who = next((e for e in roster["employees"] if str(e.get("staff_user_id") or "") == str(member_id)), None)
    if who is None:
        return {**answer, "why_not": NOT_LINKED}
    if not roster["payroll_enabled"]:
        return {**answer, "why_not": PAYROLL_OFF}
    client_id, employee_id = roster["practice_client_id"], str(who["id"])
    master = (privileged_for(db).table("payroll_employees").select(
        "id, name, basic_paise, hra_percent, da_percent, lta_paise, medical_paise, special_allowance_paise, other_allowances_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", employee_id).limit(1).execute().data or [{}])[0]
    recorded = _revisions(db, firm_id, client_id, employee_id)
    of_the_day = next((r for r in recorded if str(r["effective_from"])[:10] == day), None)
    revisions = [r for r in recorded if r is not of_the_day]
    before = rule.pay_on(master, revisions, day)
    try:
        after = rule.raised(before, amount)
    except rule.CannotBeRaised as why:
        return {**answer, "why_not": str(why)}
    # One that holds exactly this was recorded by a click that stopped before the appraisal was marked. Any other is somebody's own.
    if of_the_day and any(Decimal(str(of_the_day.get(h) or 0)) != Decimal(str(after.get(h) or 0)) for h in rule.HEADS):
        return {**answer, "why_not": f"Another salary revision from {day_text(day)} is already recorded for {who.get('name')}, and one day has one salary. Change the day this "
                                     f"increment takes effect, or leave the revision as the one that counts."}
    effective = date.fromisoformat(day)
    released = voluntary_pf_service.released_months(db, firm_id, client_id, employee_id, since=day[:7])
    return {**answer, "employee": {"id": employee_id, "name": who.get("name")}, "before": _in_heads(before), "after": _in_heads(after),
            "before_total_paise": rule.monthly_paise(before), "after_total_paise": rule.monthly_paise(after),
            "notes": _notes(effective, amount, released, rule.later_revision(revisions, day)), "heads": after,
            "recorded_id": of_the_day["id"] if of_the_day else None}


def _record(db: Any, firm_id: str, worked: dict, revision_id: str, reason: str, user_id: Optional[str]) -> None:
    heads = worked["heads"]
    try:
        privileged_for(db).table("payroll_salary_revisions").insert({
            "id": revision_id, "firm_id": firm_id, "client_id": worked["client_id"], "employee_id": worked["employee"]["id"], "effective_from": worked["effective_from"],
            "basic_paise": heads["basic_paise"], "hra_percent": heads["hra_percent"] or 0, "da_percent": heads["da_percent"] or 0, "lta_paise": heads["lta_paise"],
            "medical_paise": heads["medical_paise"], "special_allowance_paise": heads["special_allowance_paise"], "other_allowances_paise": heads["other_allowances_paise"],
            "reason": reason, "created_by": user_id}).execute()
    except Exception as refused:
        if error_code(refused) != "23505":
            raise
        raise HTTPException(status_code=409, detail="This was recorded a moment ago. Open the appraisal again to see it.") from refused


def carry(db: Any, firm_id: str, member_id: str, financial_year: str, *, current_user: dict) -> dict:
    """Record the revision and mark the appraisal with it. One employee has one revision a day (the table's unique key), so of two clicks one adds it and the
    other is told; a click that stopped between the two is finished by the next."""
    worked = plan(db, firm_id, member_id, financial_year)
    if worked["why_not"]:
        raise HTTPException(status_code=409, detail=worked["why_not"])
    revision_id, employee_id = worked["recorded_id"] or str(uuid.uuid4()), worked["employee"]["id"]
    if not worked["recorded_id"]:
        _record(db, firm_id, worked, revision_id, f"Increment decided in the appraisal for FY {financial_year}", current_user.get("id"))
    db.table("team_appraisals").update({"salary_revision_id": revision_id}).eq("firm_id", firm_id).eq("member_id", member_id).eq("financial_year", financial_year).execute()
    log_event(firm_id, "payroll_salary_revision", revision_id, "create", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              old_data={"monthly_paise": worked["before_total_paise"]},
              new_data={"monthly_paise": worked["after_total_paise"], "effective_from": worked["effective_from"], "from_the_appraisal_for": financial_year, "employee_id": employee_id})
    return {"revision_id": revision_id, "effective_from": worked["effective_from"], "employee": worked["employee"], "after_total_paise": worked["after_total_paise"],
            "notes": worked["notes"]}
