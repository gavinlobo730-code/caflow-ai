"""The formula of a client's own pay head: kept from a salary month, taken away, and tried on the client's people first (POST-B-153, migration 994).

`domain/payroll/pay_formula` is the language and `domain/payroll/pay_heads` works a person's amount out; the reads are `pay_head_service.formulas`. Only the API may touch
`payroll_pay_head_formulas`, and every read and write names the firm and the client.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import HTTPException

from core.db_provider import service_db_or_503
from domain.payroll import pay_formula, pay_heads
from domain.payroll.contribution_rate import month_words
from services import pay_head_service


def _checked(db: Any, firm_id: str, client_id: str, head_id: str, formula: str) -> tuple[dict, str]:
    """The head and the formula as it is kept, or a refusal in words."""
    head = pay_head_service.one_head(db, firm_id, client_id, head_id)
    text = " ".join(formula.split())
    try:
        twice = pay_formula.counts_days(text) and bool(head.get("follows_attendance", True))
    except pay_formula.FormulaError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    if twice:
        raise HTTPException(status_code=422, detail=pay_formula.CUT_TWICE)
    return head, text


def _people_by_formula(db: Any, firm_id: str, client_id: str, head_id: str) -> list[dict]:
    return [r for r in pay_head_service.amounts(db, firm_id, client_id) if str(r["head_id"]) == str(head_id) and r.get("amount_paise") is None]


def keep_a_head_formula(db: Any, *, firm_id: str, client_id: str, head_id: str, formula: str, from_month: str, user_id: Optional[str]) -> dict:
    head, text = _checked(db, firm_id, client_id, head_id, formula)
    if any(str(f["head_id"]) == str(head_id) and str(f["from_month"]) == from_month for f in pay_head_service.formulas(db, firm_id, client_id)):
        raise HTTPException(status_code=409, detail=f"{head['name']} already has a formula from {month_words(from_month)}. Remove it first, or choose a later month.")
    people = [str(r["employee_id"]) for r in _people_by_formula(db, firm_id, client_id, head_id)]
    pay_head_service.refuse_a_released_month(db, firm_id, client_id, people, from_month, "The formula cannot start in that month.")
    row = {"firm_id": firm_id, "client_id": client_id, "head_id": head_id, "from_month": from_month, "formula": text}
    kept = (service_db_or_503("Saving a formula").table("payroll_pay_head_formulas").insert({
        "firm_id": firm_id, "client_id": client_id, "head_id": head_id, "from_month": from_month, "formula": text, "updated_by": user_id}).execute().data) or [row]
    return kept[0]


def take_a_head_formula_away(db: Any, *, firm_id: str, client_id: str, formula_id: str) -> dict:
    """Take a formula away. Refused where it would leave somebody's amount with nothing to be worked out by, or where a released month was paid by it."""
    known = pay_head_service.formulas(db, firm_id, client_id)
    row = next((f for f in known if str(f["id"]) == str(formula_id)), None)
    if row is None:
        raise HTTPException(status_code=404, detail="That formula was not found.")
    left = [f for f in known if f is not row]
    people = _people_by_formula(db, firm_id, client_id, str(row["head_id"]))
    if any(str(row["head_id"]) not in pay_heads.formula_in_force(left, str(r["from_month"])) for r in people):
        raise HTTPException(status_code=409, detail="Somebody's amount is worked out by this formula. End it for them or give them an amount first, or write the formula that takes over.")
    pay_head_service.refuse_a_released_month(db, firm_id, client_id, [str(r["employee_id"]) for r in people], str(row["from_month"]), "The formula cannot be removed.")
    service_db_or_503("Removing a formula").table("payroll_pay_head_formulas").delete().eq("id", formula_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    return row


def try_a_head_formula(db: Any, *, firm_id: str, client_id: str, head_id: str, formula: str, people: list[dict]) -> dict:
    """What the formula gives each of `people`, whose rows carry the pay in force. Nothing is saved. A full month's figure, before any deduction limit."""
    head, text = _checked(db, firm_id, client_id, head_id, formula)
    out = []
    for p in people:
        paise, problem = pay_formula.work_out(text, pay_formula.pay_of(p), most_paise=pay_heads.MOST_A_MONTH_PAISE)
        out.append({"employee_id": p.get("id"), "name": p.get("name"), "amount_paise": paise, "problem": problem or None})
    return {"head": head["name"], "formula": text, "people": sorted(out, key=lambda r: str(r["name"] or "").lower()), "total_paise": sum(r["amount_paise"] for r in out)}
