"""The day a wage month's salary was paid, read off the books (POST-A-466).

Tax on salary is deducted at the time of payment (section 192(1) of the 1961 Act, section 392(1) of the 2025 Act), so the deposit
the calendar keeps for a wage month is dated from the month the salary was PAID (`compliance_engine.salary_tds_deposit_due_date`).
The day is the entry date of the run's salary disbursement entry (`payroll_runs.disbursement_journal_entry_id`), which is the payment
date the Partner gave when marking the run paid. `payroll_runs.paid_at` is NOT it: that is when the payment was recorded, and a
payment made on the 1st and recorded on the 3rd was made on the 1st.

A run marked paid outside the product (finalised here, paid at the bank and never recorded as paid) has no such day, and the answer
is absent rather than guessed: the calendar keeps the wage month's own date, the earliest the law can set.

Both reads name the firm and use the privileged client, as every payroll read of the API does (the signed-in role holds no grant on
the payroll tables, migration 549).
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from core.db_provider import privileged_for, service_db_or_none


def salary_paid_on_by_month(firm_id: str, client_id: str, months: Optional[Iterable[str]] = None, *, db=None) -> dict[str, date]:
    """{wage month 'YYYY-MM': the day its salary was paid} for the client's runs marked paid, limited to `months` where given.
    Empty in mock mode and where nothing was paid."""
    reader = privileged_for(db) if db is not None else service_db_or_none()
    if reader is None or not firm_id or not client_id:
        return {}
    wanted = None if months is None else sorted({str(m)[:7] for m in months})
    if wanted == []:
        return {}
    q = (reader.table("payroll_runs").select("month, status, disbursement_journal_entry_id")
         .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "paid"))
    if wanted is not None:
        q = q.in_("month", wanted)
    runs = [r for r in (q.execute().data or []) if r.get("disbursement_journal_entry_id")]
    if not runs:
        return {}
    ids = sorted({str(r["disbursement_journal_entry_id"]) for r in runs})
    entries = (reader.table("journal_entries").select("id, entry_date").eq("firm_id", firm_id).eq("client_id", client_id)
               .in_("id", ids).execute().data) or []
    day = {}
    for e in entries:
        try:
            day[str(e["id"])] = date.fromisoformat(str(e.get("entry_date") or "")[:10])
        except ValueError:
            # Not a date: an entry date is a DATE column and always reads back as ISO text, so this is an absent value. The month
            # then keeps its own date, which is the earliest the law can set, never a later one.
            continue
    out: dict[str, date] = {}
    for r in runs:
        d = day.get(str(r["disbursement_journal_entry_id"]))
        if d is not None:
            out[str(r["month"])[:7]] = d
    return out


def salary_paid_on(firm_id: str, client_id: str, wage_month: str, *, db=None) -> Optional[date]:
    """The day one wage month's salary was paid, or None where no payment is recorded."""
    return salary_paid_on_by_month(firm_id, client_id, [wage_month], db=db).get(str(wage_month)[:7])
