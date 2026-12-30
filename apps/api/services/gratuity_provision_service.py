"""Gratuity owed at a client's year end: what is recorded, the entry prepared for it, and the refusal to finalise a year that is silent (POST-B-163, migration 979).

`domain/payroll/gratuity_provision` is the rule. This reads who was on the payroll, what the ledger says and what became of the entry, and keeps the one answer a
client gives for a year. The figure itself is worked in the route, beside the payroll functions that decide a person's wages.

Everything here goes through the privileged client and names the firm and the client: `gratuity_provisions` and the payroll tables are the API's alone.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Iterable, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import ist_fy_label, ist_today
from domain.accounting import journal_source as JS
from domain.payroll import gratuity_provision as G
from domain.payroll import ledger_accounts as PL
from domain.reporting.fixed_asset_movement import fy_end_for_label
from services import payroll_ledger_accounts, year_lock_service
from services.audit_service import log_event
from services.fixed_asset_accumulated_ledger import ledger_credit_balance, ledger_monthly_credit

_logger = logging.getLogger("caflow.gratuity_provision")

_OPEN_TO_CHANGE = ("draft",)
_WITH_A_REVIEWER = ("pending_review", "approved")


def last_ended_year(today: Optional[date] = None) -> str:
    """The financial year that ended most recently, on the Indian calendar."""
    d = today or ist_today()
    return ist_fy_label(date(d.year - 1, d.month, 1))


def year_end_of(financial_year: str) -> date:
    return date.fromisoformat(str(fy_end_for_label(financial_year))[:10])


# ── reading ─────────────────────────────────────────────────────

def employees_and_leavers(db: Any, firm_id: str, client_id: Optional[str] = None) -> tuple[list[dict], dict[str, str]]:
    """Everybody the payroll has held, and the leaving date of each recorded settlement. One client's, or the whole firm's for the register."""
    def people():
        q = privileged_for(db).table("payroll_employees").select("*").eq("firm_id", firm_id)
        return q.eq("client_id", client_id) if client_id else q

    def settled():
        q = privileged_for(db).table("payroll_settlements").select("id, employee_id, leaving_date").eq("firm_id", firm_id).is_("later_payment_on", "null")
        return q.eq("client_id", client_id) if client_id else q
    left = {str(r["employee_id"]): str(r["leaving_date"])[:10] for r in fetch_all(settled, label="gratuity_provision.leavers")}
    return fetch_all(people, label="gratuity_provision.employees"), left


def _answers(db: Any, firm_id: str, financial_year: str, client_id: Optional[str] = None) -> dict[str, dict]:
    def query():
        q = privileged_for(db).table("gratuity_provisions").select("*").eq("firm_id", firm_id).eq("financial_year", financial_year)
        return q.eq("client_id", client_id) if client_id else q
    return {str(r["client_id"]): r for r in fetch_all(query, label="gratuity_provisions")}


def _entries(db: Any, firm_id: str, answers: Iterable[dict]) -> tuple[dict[str, dict], set[str]]:
    """({adjustment id: its row}, the ids whose posted journal still stands). A reversed or deleted entry provides for nothing."""
    ids = [str(a["adjustment_id"]) for a in answers if a.get("adjustment_id")]
    if not ids:
        return {}, set()
    found = {str(r["id"]): r for r in fetch_all_in(
        lambda: privileged_for(db).table("year_end_adjustments").select("id, status, journal_entry_id, engagement_id").eq("firm_id", firm_id), "id", ids,
        label="gratuity_provision.adjustments")}
    journals = {str(r["journal_entry_id"]): i for i, r in found.items() if r.get("status") == "posted" and r.get("journal_entry_id")}
    live = fetch_all_in(
        lambda: (privileged_for(db).table("journal_entries").select("id, is_reversed, deleted_at").eq("firm_id", firm_id)), "id", list(journals),
        label="gratuity_provision.journals") if journals else []
    return found, {journals[str(j["id"])] for j in live if not j.get("is_reversed") and not j.get("deleted_at")}


def _placed(financial_year: str, people: int, answer: Optional[dict], entries: dict[str, dict], standing: set[str]) -> G.Position:
    entry = str((answer or {}).get("adjustment_id") or "")
    return G.position(financial_year, year_end_of(financial_year), people=people, row=answer, adjustment=entries.get(entry), entry_stands=entry in standing)


def where_it_stands(db: Any, firm_id: str, client_id: str, financial_year: str) -> tuple[G.Position, Optional[dict]]:
    employees, left = employees_and_leavers(db, firm_id, client_id)
    there, _unsure = G.on_the_roll(employees, left, year_end_of(financial_year))
    answer = _answers(db, firm_id, financial_year, client_id).get(str(client_id))
    entries, standing = _entries(db, firm_id, [answer] if answer else [])
    return _placed(financial_year, len(there), answer, entries, standing), answer


def _staff_twin(db: Any, firm_id: str, financial_year: str, client_ids: Optional[list[str]]) -> dict[str, int]:
    """`clients_with_staff_at_a_year_end` (migration 979) for a run with no database. It reads every employee, so production never comes here on purpose."""
    ends = year_end_of(financial_year)
    months = (f"{ends.year - 1}-04", f"{ends.year}-03")
    kept_here = {str(r["client_id"]) for r in fetch_all(
        lambda: privileged_for(db).table("year_end_engagements").select("id, client_id").eq("firm_id", firm_id).eq("financial_year", financial_year),
        label="gratuity_provision.year_ends")}
    kept_here |= {str(r["client_id"]) for r in fetch_all(
        lambda: privileged_for(db).table("payroll_runs").select("id, client_id").eq("firm_id", firm_id).gte("month", months[0]).lte("month", months[1]),
        label="gratuity_provision.payroll_runs")}
    employees, left = employees_and_leavers(db, firm_id)
    there, _unsure = G.on_the_roll(employees, left, ends)
    people: dict[str, int] = defaultdict(int)
    for e in there:
        if str(e.get("client_id")) in kept_here and (client_ids is None or str(e.get("client_id")) in client_ids):
            people[str(e.get("client_id"))] += 1
    return dict(people)


def clients_with_staff(db: Any, firm_id: str, financial_year: str, client_ids: Optional[Iterable[str]] = None, *, or_count_here: bool = True) -> dict[str, int]:
    """Client -> how many were on its payroll on the last day of the year, for the clients whose year was kept here: a year end was opened for it or payroll was run
    in it. A client taken on after the year was closed elsewhere is asked nothing. `or_count_here` False: a database that cannot answer raises, and no employee is
    read (the hub, which reads no rows it does not need)."""
    asked = None if client_ids is None else sorted(str(c) for c in client_ids)
    if asked == []:
        return {}
    try:
        rows = privileged_for(db).rpc("clients_with_staff_at_a_year_end",
                                      {"p_firm_id": firm_id, "p_financial_year": financial_year, "p_client_ids": asked}).execute().data
        return {str(r["client_id"]): int(r["people"]) for r in rows}
    except Exception as e:                                        # noqa: BLE001
        if not or_count_here:
            raise
        _logger.warning("clients_with_staff_at_a_year_end %s %s: %s; counting them here", firm_id, financial_year, e)
        return _staff_twin(db, firm_id, financial_year, asked)


def clients_that_are_silent(db: Any, firm_id: str, financial_year: str, *, only: Optional[Iterable[str]] = None,
                            leave_out: Iterable[str] = (), or_count_here: bool = True) -> list[tuple[str, G.Position]]:
    """For the firm's dashboard and its risk register: every client whose ended year was kept here, has staff and has no gratuity answer that stands, unless that year
    is already closed."""
    people = clients_with_staff(db, firm_id, financial_year, only, or_count_here=or_count_here)
    if not people:
        return []
    firm = (privileged_for(db).table("firms").select("locked_financial_years").eq("id", firm_id).limit(1).execute().data or [{}])[0]
    if financial_year in (firm.get("locked_financial_years") or []):
        return []
    closed = year_lock_service.clients_with_the_year_closed(privileged_for(db), firm_id, financial_year)
    answers = _answers(db, firm_id, financial_year)
    entries, standing = _entries(db, firm_id, answers.values())
    placed = ((c, _placed(financial_year, people[c], answers.get(c), entries, standing)) for c in sorted(set(people) - closed - {str(x) for x in leave_out}))
    return [(c, at) for c, at in placed if at.state in G.ASKS]


def refuse_a_silent_year(db: Any, firm_id: str, client_id: str, financial_year: str) -> None:
    """A year is not finalised while its gratuity is neither provided for nor answered."""
    placed, _ = where_it_stands(db, firm_id, client_id, financial_year)
    if placed.state in G.ASKS:
        raise HTTPException(status_code=409, detail=G.cannot_be_finalised(financial_year, placed.said))


# ── recording ───────────────────────────────────────────────────

def _ledgers(db: Any, firm_id: str, client_id: str) -> tuple[payroll_ledger_accounts.Resolved, payroll_ledger_accounts.Resolved]:
    try:
        return (payroll_ledger_accounts.resolve(db, firm_id=firm_id, client_id=client_id, ledger=PL.GRATUITY_PROVISION),
                payroll_ledger_accounts.resolve(db, firm_id=firm_id, client_id=client_id, ledger=PL.GRATUITY_EXPENSE))
    except PL.PayrollLedgerError as cannot:
        raise HTTPException(status_code=422, detail=cannot.sentence) from cannot


def in_the_ledger(db: Any, firm_id: str, client_id: str, financial_year: str) -> tuple[int, str]:
    """(what the provision ledger says on the last day of the year, its name)."""
    provision, _expense = _ledgers(db, firm_id, client_id)
    held = ledger_credit_balance(db, firm_id, client_id, provision.id, year_end_of(financial_year).isoformat())
    if held is None:
        raise HTTPException(status_code=503, detail="What the books already carry for gratuity could not be read. Try again.")
    return held, provision.account_name


def moved_in_the_year(db: Any, firm_id: str, client_id: str, fy_start: str, fy_end: str) -> tuple[int, Optional[str]]:
    """(what the provision ledger grew by between two month ends, its name), or (0, None) where the chart has none. Raises where it could not be read.

    Off the LEDGER and not off the prepared entry, so gratuity paid straight out of the provision counts too. A balance brought in when the client's books were
    moved here is no movement of the year and is left out."""
    found = payroll_ledger_accounts.resolve(db, firm_id=firm_id, client_id=client_id, ledger=PL.GRATUITY_PROVISION, required=False)
    if found is None:
        return 0, None
    months = ledger_monthly_credit(db, firm_id, client_id, found.id)
    if months is None:
        raise ValueError("the provision's monthly balances were not read")
    brought_in = [str(r["id"]) for r in fetch_all(
        lambda: (db.table("journal_entries").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
                 .in_("source_type", [JS.OPENING, JS.TRIAL_BALANCE_IMPORT]).is_("deleted_at", "null").gte("entry_date", fy_start).lte("entry_date", fy_end)),
        label="gratuity_provision.opening_entries")]
    lines = fetch_all_in(lambda: db.table("journal_lines").select("id, debit_paise, credit_paise").eq("account_id", found.id), "journal_entry_id", brought_in,
                         label="gratuity_provision.opening_lines") if brought_in else []
    moved = sum(net for month, net in months if fy_start[:7] <= month[:7] <= fy_end[:7])
    return moved - sum(int(ln.get("credit_paise") or 0) - int(ln.get("debit_paise") or 0) for ln in lines), found.account_name


def _stamped() -> str:
    return datetime.now(timezone.utc).isoformat()


def _old_entry(db: Any, firm_id: str, answer: Optional[dict]) -> Optional[dict]:
    """The entry the earlier answer prepared, where it can still be changed. One a reviewer already has is theirs to reject first."""
    entries, _ = _entries(db, firm_id, [answer] if answer else [])
    held = entries.get(str((answer or {}).get("adjustment_id") or ""))
    if held and held["status"] in _WITH_A_REVIEWER:
        raise HTTPException(status_code=409, detail="The gratuity entry already prepared for this year is with a reviewer. Reject it in Adjustments, then record this again.")
    return held if held and held["status"] in _OPEN_TO_CHANGE else None


def _prepare_the_entry(db: Any, engagement: dict, basis: str, entry: int, held: Optional[dict], actor: dict) -> Optional[str]:
    """The year-end adjustment for this answer: the draft already there with new figures, a new one, or none where there is nothing to post."""
    firm_id, client_id, year = engagement["firm_id"], engagement["client_id"], str(engagement["financial_year"])
    store = privileged_for(db).table("year_end_adjustments")
    if entry == 0:
        if held:
            store.delete().eq("id", held["id"]).eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "draft").execute()
        return None
    provision, expense = _ledgers(db, firm_id, client_id)
    debit, credit = (expense.id, provision.id) if entry > 0 else (provision.id, expense.id)
    words = G.narration(year, basis, entry)
    if held:
        kept = (store.update({"amount_paise": abs(entry), "debit_account_id": debit, "credit_account_id": credit, "description": words, "updated_at": _stamped()})
                .eq("id", held["id"]).eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "draft").execute().data) or []
        if not kept:
            raise HTTPException(status_code=409, detail="The gratuity entry already prepared for this year has just changed. Open it in Adjustments and try again.")
        return str(held["id"])
    made = (store.insert({
        "engagement_id": engagement["id"], "firm_id": firm_id, "client_id": client_id, "adjustment_type": "provision", "description": words,
        "amount_paise": abs(entry), "debit_account_id": debit, "credit_account_id": credit, "adjustment_date": year_end_of(year).isoformat(),
        "status": "draft", "created_by": actor.get("auth_user_id")}).execute().data) or []
    if not made:
        raise HTTPException(status_code=503, detail="The gratuity entry could not be prepared. Try again.")
    return str(made[0]["id"])


def record_provision(db: Any, engagement: dict, values: dict, actor: dict, *, working: Optional[G.Working] = None) -> dict:
    """Keep the client's answer for the year of this engagement and prepare the entry it asks for. `working`: payroll's figure, for the formula basis."""
    firm_id, client_id, year = engagement["firm_id"], engagement["client_id"], str(engagement["financial_year"])
    wrong = G.problems(values, year_end_of(year))
    if wrong:
        raise HTTPException(status_code=422, detail=" ".join(wrong))
    before = _answers(db, firm_id, year, client_id).get(str(client_id))
    held = _old_entry(db, firm_id, before)
    basis, none = values["basis"], values["basis"] == G.NOT_PROVIDED
    if basis == G.FORMULA and working is None:
        raise HTTPException(status_code=422, detail="Payroll's own figure was not worked out, so it cannot be recorded.")
    payrolls = working if basis == G.FORMULA else None
    obligation = None if none else payrolls.earned_paise if payrolls else int(values["obligation_paise"])
    fund = 0 if none else int(values.get("fund_paise") or 0)
    ledger = None if none else in_the_ledger(db, firm_id, client_id, year)[0]
    entry = None if obligation is None or ledger is None else G.entry_paise(obligation, fund, ledger)
    adjustment_id = _prepare_the_entry(db, engagement, basis, entry or 0, held, actor)
    by_an_actuary = basis == G.ACTUARY
    saved = (privileged_for(db).table("gratuity_provisions").upsert({
        "firm_id": firm_id, "client_id": client_id, "financial_year": year, "basis": basis, "obligation_paise": obligation, "fund_paise": fund, "ledger_paise": ledger,
        "entry_paise": entry, "people": len(payrolls.people) if payrolls else None, "payable_now_paise": payrolls.payable_now_paise if payrolls else None,
        "valued_by": str(values["valued_by"]).strip() if by_an_actuary else None, "valued_on": values["valued_on"].isoformat() if by_an_actuary else None,
        "reason": (values.get("reason") or "").strip() or None, "adjustment_id": adjustment_id, "recorded_by": actor.get("id"), "updated_at": _stamped(),
    }, on_conflict="client_id,financial_year").execute().data) or []
    if not saved:
        raise HTTPException(status_code=503, detail="The gratuity answer could not be recorded. Try again.")
    log_event(firm_id, "gratuity_provision", str(saved[0]["id"]), "update" if before else "create", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
              old_data=before, new_data=saved[0], metadata={"client_id": client_id, "financial_year": year})
    return saved[0]


def withdraw_provision(db: Any, engagement: dict, actor: dict) -> dict:
    """Take the answer away again, with the entry it prepared, while that entry has gone nowhere. One already posted is reversed or recorded again, not withdrawn."""
    firm_id, client_id, year = engagement["firm_id"], engagement["client_id"], str(engagement["financial_year"])
    before = _answers(db, firm_id, year, client_id).get(str(client_id))
    if not before:
        raise HTTPException(status_code=404, detail="No gratuity answer is recorded for this year.")
    entries, _ = _entries(db, firm_id, [before])
    held = _old_entry(db, firm_id, before)
    if (entries.get(str(before.get("adjustment_id") or "")) or {}).get("status") == "posted":
        raise HTTPException(status_code=409, detail="The gratuity entry for this year is posted. Record the right figure instead: the difference is prepared as a new entry.")
    if held:
        privileged_for(db).table("year_end_adjustments").delete().eq("id", held["id"]).eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "draft").execute()
    privileged_for(db).table("gratuity_provisions").delete().eq("id", before["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    log_event(firm_id, "gratuity_provision", str(before["id"]), "delete", actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"), old_data=before,
              metadata={"client_id": client_id, "financial_year": year})
    return {"withdrawn": 1}
