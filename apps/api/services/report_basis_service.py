"""The basis a client's Trial Balance, Profit and Loss and Balance Sheet open on: accrual or cash (POST-B-187).

One default per client, which any one report may still leave; a client whose CA has never chosen opens on accrual, as every client did
before. It decides what a report SHOWS FIRST and nothing else: the books are kept on accrual, and no return, ageing, year end or tax
working asks it.

WHAT THE LAW SAYS OF THE CASH VIEW, from the texts stored under docs/compliance/sources. A company's books of account "shall be kept on
accrual basis" (Companies Act 2013 s.128(1)), so its statutory accounts cannot be this view. Business income is "computed in accordance
with either cash or mercantile system of accounting regularly employed by the assessee" (Income-tax Act 1961 s.145(1); 2025 Act s.276(1)),
and a tax audit report states which (Form 3CD clause 13(a); Form 26 clause 15(a)). Which method a client employs is not recorded here, so
the second is a question put to the CA, never an answer.
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException

from core.db_provider import privileged_for
from domain.day_text import day_text
from services import carried_over_voucher_service

DEFAULT = "accrual"
BASES = ("accrual", "cash")

COMPANY_NOTE = ("This client is a company: its books must be kept on the accrual basis (Companies Act 2013, section 128(1)), so its "
                "statutory accounts cannot be on this view.")
AUDIT_NOTE = ("This client has an audit engagement. A tax audit report states the method of accounting the client regularly employs, cash "
              "or mercantile (Form 3CD clause 13; Form 26 clause 15 from tax year 2026-27), and its business income is computed by that method "
              "(Income-tax Act 1961, section 145(1); 2025 Act, section 276(1)). Use cash only if that is the method.")


def cash_notes(entity_type: Optional[str], has_audit: bool, old_books: Optional[tuple[str, str]] = None) -> list[str]:
    """What a CA is told when this client is shown, or set to open, on cash. `old_books`: the days the vouchers brought in from Tally run between."""
    from services.compliance_obligation_service import is_companies_act_company
    said = [COMPANY_NOTE] if is_companies_act_company(entity_type) else []
    if has_audit:
        said.append(AUDIT_NOTE)
    if old_books:
        first, last = (day_text(d) for d in old_books)
        said.append(f"The vouchers of {first} to {last} came from the client's old books, and which receipt or payment settled which bill is not worked out "
                    f"for them. On this view a sale or purchase of those on credit counts on the day it was made, and what was still to be paid shows as "
                    f"an advance.")
    return said


def _client(db, firm_id: str, client_id: str) -> dict:
    rows = db.table("clients").select("id, entity_type, report_basis").eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data
    if not rows:
        raise HTTPException(status_code=404, detail="Client not found")
    return rows[0]


def read(db, *, firm_id: str, client_id: str) -> dict:
    from services.compliance_obligation_service import has_active_audit_engagement
    row = _client(db, firm_id, client_id)
    return {
        "client_id": client_id,
        "default_basis": row.get("report_basis") or DEFAULT,
        # Whether somebody chose it, or it is the product's own starting point.
        "is_chosen": bool(row.get("report_basis")),
        "cash_notes": cash_notes(row.get("entity_type"), has_active_audit_engagement(client_id, firm_id),
                                 carried_over_voucher_service.span(db, firm_id, client_id)),
    }


def choose(db, *, firm_id: str, client_id: str, basis: str) -> dict:
    """Record the client's default, returning what `read` would and what it was before (`was`, for the edit log)."""
    was = _client(db, firm_id, client_id).get("report_basis")
    privileged_for(db).table("clients").update({"report_basis": basis}).eq("firm_id", firm_id).eq("id", client_id).execute()
    return {**read(db, firm_id=firm_id, client_id=client_id), "was": was}
