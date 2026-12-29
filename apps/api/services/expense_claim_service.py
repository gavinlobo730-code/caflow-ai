"""A client's claim kinds, its employees' claims with their bills, and flexible benefits (migration 987, POST-B-149).

`domain/payroll/claims` is the rule; this reads and writes the three tables, which only the API may touch: every read and write goes through the privileged client and names
the firm and the client. A claim is decided once: the write asks for the row still being `asked`, so two people deciding at once cannot both.

THE BILL IS A PRIVATE FILE in `{firm}/{client}/employee-claims/{employee}/`, stored before its claim is written and taken out again if the claim could not be, and opened
only through a link that lasts five minutes. It is kept with the claim whatever is decided: it is the detail the rule asks the employer to keep.

A CLAIM IS PAID WHEN A RELEASED PAYSLIP CARRIES IT. Nothing is written when a run is released; the state is read from the payslip's own lines, so a run taken back and made
again says so by itself, and an approved claim a payslip left out is shown as left out and can be moved to a later month.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping, Optional
from uuid import uuid4

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for, service_db_or_503
from core.ist_clock import fy_bounds, ist_today
from core.observability import capture_soft_failure
from core.storage_door import storage_folder
from core.uploads import AcceptedUpload, safe_path_segment
from domain.money_text import rupees_paise
from domain.payroll import claims
from domain.payroll.contribution_rate import month_words
from domain.payroll.run_status import PAYROLL_RELEASED
from domain.practice.obligation_csv import safe_cell

BUCKET, FOLDER, LINK_SECONDS = "Documents", "employee-claims", 300
NO_CLAIM = "That claim was not found."
NO_KIND = "That kind of claim was not found."
NO_EMPLOYEE = "Employee not found"
DECIDED = "This claim has just been decided by somebody else. Read it again."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _refuse(sentence: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=sentence)


# ── the kinds ─────────────────────────────────────────────────────────────

def claim_kinds(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """The client's kinds of claim, in the order they were made."""
    found = (privileged_for(db).table("payroll_claim_kinds").select(
        "id, name, nature, pf_wages, esi_wages, tax_free, is_flexible, needs_bill, month_limit_paise, year_limit_paise, is_active, created_at")
        .eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
    return sorted(found, key=lambda k: (str(k.get("created_at") or ""), str(k["id"])))


def _kind_of_client(db: Any, firm_id: str, client_id: str, kind_id: str) -> dict:
    found = next((k for k in claim_kinds(db, firm_id, client_id) if str(k["id"]) == str(kind_id)), None)
    if found is None:
        raise _refuse(NO_KIND, 404)
    return found


def _any_claim_of(db: Any, firm_id: str, client_id: str, kind_id: str) -> bool:
    return bool(privileged_for(db).table("payroll_claims").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("kind_id", kind_id).limit(1).execute().data)


def save_claim_kind(db: Any, *, firm_id: str, client_id: str, values: dict, user_id: Optional[str], kind_id: Optional[str] = None) -> dict:
    """Add a kind, or change one. What it is in law is fixed once somebody has claimed under it: the claims already paid were paid as that."""
    others = [k for k in claim_kinds(db, firm_id, client_id) if str(k["id"]) != str(kind_id)]
    was = _kind_of_client(db, firm_id, client_id, kind_id) if kind_id else None
    row = {**values, "name": " ".join(str(values.get("name") or "").split())}
    wrong = claims.kind_problems(row, [str(k["name"]) for k in others])
    if wrong:
        raise _refuse(" ".join(wrong))
    if was and (was["nature"], was["is_flexible"]) != (row["nature"], row["is_flexible"]) and _any_claim_of(db, firm_id, client_id, str(kind_id)):
        raise _refuse("Somebody has claimed under this kind, so what it is, and whether it comes out of the flexible benefit, no longer change. Add another kind instead.", 409)
    fields = {"name": row["name"], "nature": row["nature"], "pf_wages": row["pf_wages"], "esi_wages": row["esi_wages"], "tax_free": row["tax_free"],
              "is_flexible": row["is_flexible"], "needs_bill": row["needs_bill"], "month_limit_paise": row["month_limit_paise"], "year_limit_paise": row["year_limit_paise"],
              "is_active": row["is_active"], "updated_by": user_id}
    table = service_db_or_503("Saving a kind of claim").table("payroll_claim_kinds")
    if was is None:
        return (table.insert({"firm_id": firm_id, "client_id": client_id, "created_by": user_id, "name": fields["name"], "nature": fields["nature"], "pf_wages": fields["pf_wages"],
                              "esi_wages": fields["esi_wages"], "tax_free": fields["tax_free"], "is_flexible": fields["is_flexible"], "needs_bill": fields["needs_bill"],
                              "month_limit_paise": fields["month_limit_paise"], "year_limit_paise": fields["year_limit_paise"], "is_active": fields["is_active"],
                              "updated_by": user_id}).execute().data or [fields])[0]
    done = (table.update({"name": fields["name"], "nature": fields["nature"], "pf_wages": fields["pf_wages"], "esi_wages": fields["esi_wages"], "tax_free": fields["tax_free"],
                          "is_flexible": fields["is_flexible"], "needs_bill": fields["needs_bill"], "month_limit_paise": fields["month_limit_paise"],
                          "year_limit_paise": fields["year_limit_paise"], "is_active": fields["is_active"], "updated_by": user_id, "updated_at": _now()})
            .eq("id", kind_id).eq("firm_id", firm_id).eq("client_id", client_id).execute().data)
    return (done or [{**was, **fields}])[0]


def remove_claim_kind(db: Any, *, firm_id: str, client_id: str, kind_id: str) -> dict:
    kind = _kind_of_client(db, firm_id, client_id, kind_id)
    if _any_claim_of(db, firm_id, client_id, kind_id):
        raise _refuse(f"Somebody has claimed under {kind['name']}, so it stays on record. Switch it off instead.", 409)
    if any(str(kind_id) in (p.get("choices") or {}) for p in _plans(db, firm_id, client_id)):
        raise _refuse(f"Somebody's flexible benefit has a part under {kind['name']}. Take that out first, or switch the kind off.", 409)
    service_db_or_503("Removing a kind of claim").table("payroll_claim_kinds").delete().eq("id", kind_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    return kind


# ── reading ─────────────────────────────────────────────────────────────

def _claims_of(db: Any, firm_id: str, client_id: str, *, fy: Optional[str] = None, employee_ids: Optional[list[str]] = None) -> list[dict]:
    def read():
        q = privileged_for(db).table("payroll_claims").select(
            "id, employee_id, kind_id, spent_on, what, amount_paise, bill_path, bill_name, status, approved_paise, pay_month, asked_by_employee, decided_by, decided_by_employee_id, "
            "decided_at, decision_note, created_at").eq("firm_id", firm_id).eq("client_id", client_id)
        if fy:
            start, end = (str(d)[:10] for d in fy_bounds(fy))
            q = q.gte("spent_on", start).lte("spent_on", end)
        return q.in_("employee_id", employee_ids) if employee_ids is not None else q
    return fetch_all(read, "id", label="payroll_claims", strict=True) if employee_ids != [] else []


def _people(db: Any, firm_id: str, client_id: str) -> dict[str, dict]:
    return {str(p["id"]): p for p in fetch_all(lambda: privileged_for(db).table("payroll_employees").select("id, name, status, joining_date, reports_to_employee_id")
                                               .eq("firm_id", firm_id).eq("client_id", client_id), "id", label="claims.people", strict=True)}


def _person(db: Any, firm_id: str, client_id: str, employee_id: str) -> dict:
    found = (privileged_for(db).table("payroll_employees").select("id, name, status, joining_date, reports_to_employee_id").eq("firm_id", firm_id).eq("client_id", client_id)
             .eq("id", employee_id).limit(1).execute().data)
    if not found:
        raise _refuse(NO_EMPLOYEE, 404)
    return found[0]


def _plans(db: Any, firm_id: str, client_id: str, *, fy: Optional[str] = None, employee_id: Optional[str] = None) -> list[dict]:
    def read():
        q = privileged_for(db).table("payroll_flexible_plans").select(
            "id, employee_id, financial_year, total_paise, choices, choose_by, chosen_at, payout_month, payout_paise").eq("firm_id", firm_id).eq("client_id", client_id)
        q = q.eq("financial_year", fy) if fy else q
        return q.eq("employee_id", employee_id) if employee_id else q
    return fetch_all(read, "id", label="payroll_flexible_plans", strict=True)


def _released_lines(db: Any, firm_id: str, client_id: str, months: Iterable[str]) -> tuple[set[str], dict[str, set[str]]]:
    """The released ones of these months, and for each the ids its payslips' lines carry."""
    wanted = sorted({m for m in months if m})
    runs = ((privileged_for(db).table("payroll_runs").select("id, month, status").eq("firm_id", firm_id).eq("client_id", client_id).in_("month", wanted).execute().data) or []) if wanted else []
    by_run = {str(r["id"]): str(r["month"])[:7] for r in runs if r["status"] in PAYROLL_RELEASED}
    carried: dict[str, set[str]] = {m: set() for m in by_run.values()}
    for s in fetch_all_in(lambda: privileged_for(db).table("payroll_slips").select("id, run_id, one_time_lines"), "run_id", list(by_run), label="claims.payslips") if by_run else []:
        carried[by_run[str(s["run_id"])]].update(str(x["claim_id"]) for x in s.get("one_time_lines") or () if x.get("claim_id"))
    return set(carried), carried


def _state(row_id: str, month: Optional[str], carried: Mapping[str, set[str]]) -> str:
    if month not in carried:
        return "to_pay"
    return "paid" if row_id in carried[month] else "left_out"


def _shown(c: dict, kinds: Mapping[str, dict], people: Mapping[str, dict], carried: Mapping[str, set[str]]) -> dict:
    kind = kinds.get(str(c["kind_id"])) or {}
    who = people.get(str(c.get("decided_by_employee_id") or ""))
    return {"id": c["id"], "employee_id": c["employee_id"], "name": (people.get(str(c["employee_id"])) or {}).get("name"), "kind_id": c["kind_id"], "kind": kind.get("name"),
            "is_work": kind.get("nature") == "work", "spent_on": c["spent_on"], "what": c["what"], "amount_paise": int(c["amount_paise"]), "has_bill": bool(c.get("bill_path")),
            "bill_name": c.get("bill_name"), "status": c["status"], "approved_paise": c.get("approved_paise"), "pay_month": c.get("pay_month"),
            "pay_month_words": month_words(c["pay_month"]) if c.get("pay_month") else None,
            "payment": _state(str(c["id"]), c.get("pay_month"), carried) if c["status"] == "approved" else None, "decision_note": c.get("decision_note"),
            "decided_by_name": (who or {}).get("name"), "asked_by_employee": bool(c.get("asked_by_employee"))}


def _plan_shown(p: dict, mine: list[dict], kinds: Mapping[str, dict], people: Mapping[str, dict], carried: Mapping[str, set[str]]) -> dict:
    flexible = [c for c in mine if (kinds.get(str(c["kind_id"])) or {}).get("is_flexible")]
    live = [c for c in flexible if c["status"] in ("asked", "approved")]
    approved = [c for c in flexible if c["status"] == "approved"]
    used = {k: sum(int(c.get("approved_paise") or c["amount_paise"]) for c in live if str(c["kind_id"]) == k) for k in {str(c["kind_id"]) for c in live}}
    choices = {str(k): int(v) for k, v in (p.get("choices") or {}).items()}
    return {"id": p["id"], "employee_id": p["employee_id"], "name": (people.get(str(p["employee_id"])) or {}).get("name"), "financial_year": p["financial_year"],
            "total_paise": int(p["total_paise"]), "choose_by": p.get("choose_by"), "chosen": bool(p.get("chosen_at")),
            "parts": [{"kind_id": k, "kind": (kinds.get(k) or {}).get("name"), "chosen_paise": v, "claimed_paise": used.get(k, 0)} for k, v in choices.items()],
            "waiting": sum(c["status"] == "asked" for c in flexible), "approved_paise": sum(int(c["approved_paise"]) for c in approved),
            "left_paise": claims.unclaimed_paise(p, approved), "payout_month": p.get("payout_month"), "payout_paise": p.get("payout_paise"),
            "payout_words": month_words(p["payout_month"]) if p.get("payout_month") else None,
            "payment": _state(str(p["id"]), p.get("payout_month"), carried) if p.get("payout_month") else None}


def claims_of_a_year(db: Any, firm_id: str, client_id: str, fy: str, *, employee_ids: Optional[list[str]] = None) -> dict:
    """The claims for money spent in the year, waiting ones first and then the newest, and each person's flexible benefit with what is left of it."""
    kinds = {str(k["id"]): k for k in claim_kinds(db, firm_id, client_id)}
    people = _people(db, firm_id, client_id)
    rows = _claims_of(db, firm_id, client_id, fy=fy, employee_ids=employee_ids)
    plans = [p for p in _plans(db, firm_id, client_id, fy=fy) if employee_ids is None or str(p["employee_id"]) in employee_ids]
    _months, carried = _released_lines(db, firm_id, client_id, [*(c.get("pay_month") for c in rows), *(p.get("payout_month") for p in plans)])
    by_person: dict[str, list[dict]] = {}
    for c in rows:
        by_person.setdefault(str(c["employee_id"]), []).append(c)
    ordered = sorted(sorted(rows, key=lambda c: (str(c["spent_on"]), str(c.get("created_at") or "")), reverse=True), key=lambda c: c["status"] != "asked")
    return {"financial_year": fy, "claims": [_shown(c, kinds, people, carried) for c in ordered],
            "plans": sorted((_plan_shown(p, by_person.get(str(p["employee_id"]), []), kinds, people, carried) for p in plans), key=lambda p: str(p["name"] or ""))}


def who_reports_to(db: Any, firm_id: str, client_id: str, employee_id: str) -> list[str]:
    """The people whose claims this employee decides: the ones whose leave they decide."""
    return [i for i, p in _people(db, firm_id, client_id).items() if str(p.get("reports_to_employee_id") or "") == str(employee_id)]


def claims_waiting_for(db: Any, firm_id: str, client_id: str, employee_id: str) -> dict:
    """The claims of the colleagues who report to this employee that nobody has decided, of any year, oldest first. Nothing of anybody's pay."""
    people = _people(db, firm_id, client_id)
    team = [i for i, p in people.items() if str(p.get("reports_to_employee_id") or "") == str(employee_id)]
    if not team:
        return {"decides_for": 0, "waiting": []}
    kinds = {str(k["id"]): k for k in claim_kinds(db, firm_id, client_id)}
    asked = [c for c in _claims_of(db, firm_id, client_id, employee_ids=team) if c["status"] == "asked"]
    return {"decides_for": len(team), "waiting": [_shown(c, kinds, people, {}) for c in sorted(asked, key=lambda c: str(c.get("created_at") or c["spent_on"]))]}


def register_of_a_year(db: Any, firm_id: str, client_id: str, fy: str) -> dict:
    """The year's paid claims for money spent on the employer's work, with the certificate rule 3(7)(v) asks the employer to give (rule 15(5)(b) of the 2026 Rules)."""
    told = [c for c in claims_of_a_year(db, firm_id, client_id, fy)["claims"] if c["is_work"] and c["payment"] == "paid"]
    out = io.StringIO()
    sheet = csv.writer(out)
    sheet.writerow(["Employee", "Spent on", "What for", "Kind", "Claimed (Rs.)", "Paid (Rs.)", "Paid with the salary of", "Bill kept"])
    for c in sorted(told, key=lambda c: (str(c["name"] or ""), str(c["spent_on"]))):
        sheet.writerow([safe_cell(c["name"] or ""), c["spent_on"], safe_cell(c["what"]), safe_cell(c["kind"] or ""), rupees_paise(c["amount_paise"]).replace(",", ""),
                        rupees_paise(c["approved_paise"]).replace(",", ""), c["pay_month_words"], "Yes" if c["has_bill"] else "No"])
    sheet.writerow([])
    sheet.writerow([claims.CERTIFICATE])
    sheet.writerow(["For the employer:", "", "Name:", "", "Date:"])
    return {"rows": len(told), "file_name": f"work-expenses-{fy}.csv", "csv": out.getvalue()}


def one_claim(db: Any, firm_id: str, client_id: str, claim_id: str) -> dict:
    found = (privileged_for(db).table("payroll_claims").select(
        "id, employee_id, kind_id, spent_on, what, amount_paise, bill_path, bill_name, status, approved_paise, pay_month, asked_by_employee, decided_by, decided_by_employee_id, "
        "decided_at, decision_note, created_at").eq("id", claim_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    if not found:
        raise _refuse(NO_CLAIM, 404)
    return found[0]


# ── asking ───────────────────────────────────────────────────────────────

def _within_limits(db: Any, firm_id: str, client_id: str, kind: dict, employee_id: str, spent_on: date, amount_paise: int, *, but: Optional[str] = None) -> None:
    fy = claims.fy_of(spent_on)
    others = [c for c in _claims_of(db, firm_id, client_id, fy=fy, employee_ids=[str(employee_id)]) if str(c["kind_id"]) == str(kind["id"]) and str(c["id"]) != str(but)]
    plan = next(iter(_plans(db, firm_id, client_id, fy=fy, employee_id=str(employee_id))), None) if kind["is_flexible"] else None
    over = claims.over_a_limit(kind, spent_on=spent_on, amount_paise=amount_paise, others=others, plan=plan)
    if over:
        raise _refuse(over, 409)


def _folder(firm_id: str, client_id: str, employee_id: str):
    return storage_folder(BUCKET, firm_id, client_id, FOLDER, employee_id)


def make_claim(db: Any, *, firm_id: str, client_id: str, employee_id: str, kind_id: str, spent_on: date, amount_paise: int, what: str, bill: Optional[AcceptedUpload],
               user_id: Optional[str] = None) -> dict:
    """One claim, waiting to be decided. `user_id` is None when the employee makes it in the portal."""
    person, kind = _person(db, firm_id, client_id, employee_id), _kind_of_client(db, firm_id, client_id, kind_id)
    if not kind["is_active"]:
        raise _refuse(f"{kind['name']} is switched off.", 409)
    joined = date.fromisoformat(str(person["joining_date"])[:10]) if person.get("joining_date") else None
    wrong = claims.claim_problem(spent_on=spent_on, today=ist_today(), joined=joined, amount_paise=amount_paise, what=what)
    if wrong:
        raise _refuse(wrong)
    if kind["needs_bill"] and bill is None:
        raise _refuse(f"{kind['name']} needs the bill. Attach a photo or a PDF of it.")
    _within_limits(db, firm_id, client_id, kind, employee_id, spent_on, amount_paise)
    claim_id, path = str(uuid4()), None
    store = _folder(firm_id, client_id, employee_id) if bill else None
    if bill and store:
        path = "/".join([str(firm_id), safe_path_segment(str(client_id), field="client_id"), FOLDER, safe_path_segment(str(employee_id), field="employee_id"),
                         f"{claim_id}_{bill.storage_name}"])
        if getattr(store.upload(path, bill.content, bill.content_type), "error", None):
            raise _refuse("The bill could not be stored. Nothing was saved; try again.", 502)
    try:
        return (service_db_or_503("Saving a claim").table("payroll_claims").insert({
            "id": claim_id, "firm_id": firm_id, "client_id": client_id, "employee_id": employee_id, "kind_id": kind_id, "spent_on": spent_on.isoformat(), "what": what.strip(),
            "amount_paise": amount_paise, "bill_path": path, "bill_name": bill.display_name if bill else None, "status": "asked", "asked_by_employee": user_id is None,
            "updated_by": user_id}).execute().data or [{"id": claim_id, "status": "asked"}])[0]
    except Exception:
        if store and path:
            try:
                store.remove([path])
            except Exception as left:  # noqa: BLE001 - the first failure is the one the person is told
                capture_soft_failure(left, operation="expense_claims.take_out_again", firm_id=firm_id, employee_id=employee_id)
        raise


def claim_bill_link(db: Any, firm_id: str, client_id: str, claim: dict) -> str:
    if not claim.get("bill_path"):
        raise _refuse("This claim has no bill.", 404)
    signed = _folder(firm_id, client_id, str(claim["employee_id"])).create_signed_url(claim["bill_path"], LINK_SECONDS)
    url = (signed.get("signedURL") or signed.get("signedUrl")) if isinstance(signed, dict) else None
    if not url:
        raise _refuse("The bill could not be opened. Try again in a minute.", 502)
    return url


# ── deciding ─────────────────────────────────────────────────────────────

def _month_after(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y + m // 12}-{m % 12 + 1:02d}"


def next_open_month(db: Any, firm_id: str, client_id: str) -> str:
    """The first month from this one whose payroll is not released."""
    month = max(ist_today().isoformat()[:7], claims.FIRST_MONTH)
    released, _ = _released_lines(db, firm_id, client_id, [month, _month_after(month), _month_after(_month_after(month))])
    while month in released:
        month = _month_after(month)
    return month


def _month_that_can_pay(db: Any, firm_id: str, client_id: str, month: Optional[str]) -> str:
    if not month:
        return next_open_month(db, firm_id, client_id)
    wrong = claims.month_problem(month)
    if wrong:
        raise _refuse(wrong)
    if month in _released_lines(db, firm_id, client_id, [month])[0]:
        raise _refuse(f"The payroll of {month_words(month)} is released and keeps what it paid. Choose a later month, or take that release back first.", 409)
    return month


def _move_claim(row: dict, to: str, *, firm_id: str, client_id: str, **changed: Any) -> dict:
    """Write a decision onto a claim still standing as it was read. Whoever is second is told."""
    now = {**row, **changed}
    q = (service_db_or_503("Deciding a claim").table("payroll_claims").update({
        "status": to, "approved_paise": now.get("approved_paise"), "pay_month": now.get("pay_month"), "decided_by": now.get("decided_by"),
        "decided_by_employee_id": now.get("decided_by_employee_id"), "decided_at": now.get("decided_at"), "decision_note": now.get("decision_note"),
        "updated_by": changed.get("updated_by"), "updated_at": _now()})
         .eq("id", row["id"]).eq("firm_id", firm_id).eq("client_id", client_id).eq("status", row["status"]))
    q = q.eq("pay_month", row["pay_month"]) if row.get("pay_month") else q.is_("pay_month", "null")
    moved = q.execute().data or []
    if not moved:
        raise _refuse(DECIDED, 409)
    return moved[0]


def _note(text: Optional[str]) -> Optional[str]:
    return (text or "").strip() or None


def decide_claim(db: Any, *, firm_id: str, client_id: str, claim_id: str, approve: bool, approved_paise: Optional[int], pay_month: Optional[str], note: Optional[str],
                 user_id: Optional[str] = None, by_employee_id: Optional[str] = None) -> dict:
    row = one_claim(db, firm_id, client_id, claim_id)
    if row["status"] != "asked":
        raise _refuse("This claim has already been decided or withdrawn.", 409)
    change: dict[str, Any] = {"decided_by": user_id, "decided_by_employee_id": by_employee_id, "decided_at": _now(), "decision_note": _note(note), "updated_by": user_id}
    if not approve:
        if not _note(note):
            raise _refuse("Say why it is refused. The employee sees it.")
        return _move_claim(row, "refused", firm_id=firm_id, client_id=client_id, **change)
    paise = int(row["amount_paise"]) if approved_paise is None else approved_paise
    if not 0 < paise <= int(row["amount_paise"]):
        raise _refuse("Approve what was claimed or part of it. To give nothing, refuse it.")
    if paise < int(row["amount_paise"]) and not _note(note):
        raise _refuse("Say why only part of it is approved. The employee sees it.")
    kind = _kind_of_client(db, firm_id, client_id, str(row["kind_id"]))
    _within_limits(db, firm_id, client_id, kind, str(row["employee_id"]), date.fromisoformat(str(row["spent_on"])[:10]), paise, but=str(row["id"]))
    return _move_claim(row, "approved", firm_id=firm_id, client_id=client_id, approved_paise=paise, pay_month=_month_that_can_pay(db, firm_id, client_id, pay_month), **change)


def withdraw_claim(db: Any, *, firm_id: str, client_id: str, claim_id: str, employee_id: str) -> dict:
    """The person who asked takes it back, while nobody has decided it."""
    row = one_claim(db, firm_id, client_id, claim_id)
    if str(row["employee_id"]) != str(employee_id):
        raise _refuse(NO_CLAIM, 404)
    if row["status"] != "asked":
        raise _refuse("This claim has been decided. Ask your employer to cancel it.", 409)
    return _move_claim(row, "withdrawn", firm_id=firm_id, client_id=client_id)


def _refuse_a_paid_one(db: Any, firm_id: str, client_id: str, row_id: str, month: str) -> None:
    if row_id in _released_lines(db, firm_id, client_id, [month])[1].get(month, set()):
        raise _refuse(f"The released payslip of {month_words(month)} pays this. Take that release back first.", 409)


def cancel_claim(db: Any, *, firm_id: str, client_id: str, claim_id: str, note: Optional[str], user_id: Optional[str]) -> dict:
    """An approved claim that should not be paid."""
    row = one_claim(db, firm_id, client_id, claim_id)
    if row["status"] != "approved":
        raise _refuse("Only an approved claim is cancelled.", 409)
    if not _note(note):
        raise _refuse("Say why it is cancelled. The employee sees it.")
    _refuse_a_paid_one(db, firm_id, client_id, str(row["id"]), str(row["pay_month"]))
    if _kind_of_client(db, firm_id, client_id, str(row["kind_id"]))["is_flexible"]:
        fy = claims.fy_of(date.fromisoformat(str(row["spent_on"])[:10]))
        plan = next(iter(_plans(db, firm_id, client_id, fy=fy, employee_id=str(row["employee_id"]))), None)
        if plan and plan.get("payout_month"):           # what is left was counted with this claim in it
            raise _refuse(f"What was left of the flexible benefit for {fy} is set to be paid in {month_words(plan['payout_month'])}. Take that back first.", 409)
    return _move_claim(row, "cancelled", firm_id=firm_id, client_id=client_id, decided_by=user_id, decided_by_employee_id=None, decided_at=_now(), decision_note=_note(note),
                       updated_by=user_id)


def pay_claim_in(db: Any, *, firm_id: str, client_id: str, claim_id: str, pay_month: Optional[str], user_id: Optional[str]) -> dict:
    """Move an approved claim to another month: one the CA prefers, or the next where a released payslip left it out."""
    row = one_claim(db, firm_id, client_id, claim_id)
    if row["status"] != "approved":
        raise _refuse("Only an approved claim has a month.", 409)
    _refuse_a_paid_one(db, firm_id, client_id, str(row["id"]), str(row["pay_month"]))
    return _move_claim(row, "approved", firm_id=firm_id, client_id=client_id, pay_month=_month_that_can_pay(db, firm_id, client_id, pay_month), updated_by=user_id)


# ── the flexible benefit ────────────────────────────────────────────────

def _save_plan(db: Any, firm_id: str, client_id: str, employee_id: str, fy: str, total_paise: int, choices: Mapping[str, int]) -> tuple[Optional[dict], dict[str, int]]:
    """The plan as it stands and the choices to keep, once the rule has passed them."""
    was = next(iter(_plans(db, firm_id, client_id, fy=fy, employee_id=employee_id)), None)
    if was and was.get("payout_month"):
        raise _refuse(f"What was left of it is set to be paid in {month_words(was['payout_month'])}. Take that back first.", 409)
    kinds = {str(k["id"]): k for k in claim_kinds(db, firm_id, client_id) if k["is_flexible"]}
    kept = {str(k): int(v) for k, v in choices.items() if int(v)}
    claimed: dict[str, int] = {}
    for c in _claims_of(db, firm_id, client_id, fy=fy, employee_ids=[employee_id]):
        if str(c["kind_id"]) in kinds and c["status"] in ("asked", "approved"):
            claimed[str(c["kind_id"])] = claimed.get(str(c["kind_id"]), 0) + int(c.get("approved_paise") or c["amount_paise"])
    wrong = claims.plan_problem(total_paise, kept, kinds, claimed)
    if wrong:
        raise _refuse(wrong)
    return was, kept


def save_flexible_plan(db: Any, *, firm_id: str, client_id: str, employee_id: str, fy: str, total_paise: int, choices: Mapping[str, int], choose_by: Optional[date],
                       user_id: Optional[str]) -> dict:
    """The yearly sum, how it is divided, and until when the person may divide it themselves in the portal."""
    _person(db, firm_id, client_id, employee_id)
    was, kept = _save_plan(db, firm_id, client_id, employee_id, fy, total_paise, choices)
    done = (service_db_or_503("Saving a flexible benefit").table("payroll_flexible_plans").upsert({
        "firm_id": firm_id, "client_id": client_id, "employee_id": employee_id, "financial_year": fy, "total_paise": total_paise, "choices": kept,
        "choose_by": choose_by.isoformat() if choose_by else None, "chosen_at": (was or {}).get("chosen_at") or (_now() if kept else None), "updated_by": user_id,
        "updated_at": _now()}, on_conflict="employee_id,financial_year").execute().data)
    return (done or [{}])[0]


def choose_flexible_benefit(db: Any, *, firm_id: str, client_id: str, employee_id: str, fy: str, choices: Mapping[str, int]) -> dict:
    """The person divides their own benefit, until the day the practice set."""
    plan = next(iter(_plans(db, firm_id, client_id, fy=fy, employee_id=employee_id)), None)
    if plan is None:
        raise _refuse(f"No flexible benefit is recorded for you for {fy}.", 404)
    if not plan.get("choose_by") or ist_today() > date.fromisoformat(str(plan["choose_by"])[:10]):
        raise _refuse("The time to choose is over. Ask your employer to change it.", 409)
    _was, kept = _save_plan(db, firm_id, client_id, employee_id, fy, int(plan["total_paise"]), choices)
    done = (service_db_or_503("Saving your choice").table("payroll_flexible_plans").update({"choices": kept, "chosen_at": _now(), "updated_by": None, "updated_at": _now()})
            .eq("id", plan["id"]).eq("firm_id", firm_id).eq("client_id", client_id).is_("payout_month", "null").execute().data)
    if not done:
        raise _refuse("It has just been changed by your employer. Read it again.", 409)
    return done[0]


def pay_what_is_left(db: Any, *, firm_id: str, client_id: str, plan_id: str, pay_month: Optional[str], user_id: Optional[str]) -> dict:
    """Set the month that pays what was not claimed, or take that back (`pay_month` None). Refused while a claim on it still waits."""
    plan = next((p for p in _plans(db, firm_id, client_id) if str(p["id"]) == str(plan_id)), None)
    if plan is None:
        raise _refuse("That flexible benefit was not found.", 404)
    if plan.get("payout_month"):
        _refuse_a_paid_one(db, firm_id, client_id, str(plan["id"]), str(plan["payout_month"]))
    left = None
    if pay_month:
        kinds = {str(k["id"]) for k in claim_kinds(db, firm_id, client_id) if k["is_flexible"]}
        mine = [c for c in _claims_of(db, firm_id, client_id, fy=plan["financial_year"], employee_ids=[str(plan["employee_id"])]) if str(c["kind_id"]) in kinds]
        if any(c["status"] == "asked" for c in mine):
            raise _refuse("A claim on this benefit is still waiting. Decide it first.", 409)
        left = claims.unclaimed_paise(plan, [c for c in mine if c["status"] == "approved"])
        if left <= 0:
            raise _refuse("Nothing of it is left to pay.", 409)
        pay_month = _month_that_can_pay(db, firm_id, client_id, pay_month)
    (service_db_or_503("Paying what is left").table("payroll_flexible_plans").update({"payout_month": pay_month or None, "payout_paise": left, "updated_by": user_id, "updated_at": _now()})
     .eq("id", plan_id).eq("firm_id", firm_id).eq("client_id", client_id).execute())
    return {"payout_month": pay_month or None, "payout_paise": left}


# ── what payroll reads ──────────────────────────────────────────────────

def claim_rows_of_a_month(db: Any, firm_id: str, client_id: str, month: str, regimes: Mapping[str, str]) -> list[dict]:
    """The one-time rows this month's run pays for claims and for flexible benefits nobody claimed (`claims.rows_of_a_month`). Nothing is asked further where there is none."""
    due = fetch_all(lambda: privileged_for(db).table("payroll_claims").select("id, employee_id, kind_id, approved_paise").eq("firm_id", firm_id).eq("client_id", client_id)
                    .eq("status", "approved").eq("pay_month", month), "id", label="claims.of_a_month", strict=True)
    plans = fetch_all(lambda: privileged_for(db).table("payroll_flexible_plans").select("id, employee_id, financial_year, payout_paise").eq("firm_id", firm_id)
                      .eq("client_id", client_id).eq("payout_month", month), "id", label="claims.payouts", strict=True)
    if not due and not plans:
        return []
    kinds = {str(k["id"]): k for k in claim_kinds(db, firm_id, client_id)}
    return claims.rows_of_a_month(due, kinds, plans, regimes)
