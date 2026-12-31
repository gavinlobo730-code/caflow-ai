"""A client's saved Section 80 deductions plan is read and saved through the API (POST-B-014, the owner's decision of 1-12-2026).

WHAT WAS WRONG
    The Section 80 Deductions Planner saved `tax_planning_records` with an upsert straight over PostgREST, under migration 261's
    role tier and nothing else: `rbac()` never ran, the person's own permission grid (migration 403) was never asked, the client
    the row named was whatever the browser sent, and the API audited nothing.

WHAT THIS MODULE DOES
    `save_plan` writes the one plan of a client and financial year (the table is UNIQUE(firm_id, client_id, financial_year),
    migration 014): it changes the plan already saved, or saves a new one. `get_plan` reads it back. The figures are what the
    screen sends, every one a whole number of paise not below nil; the regime and the tax are the server's own computation
    (`/api/income-tax/compute`, which the planner calls first), recorded as the plan's working, never recomputed here.

WHO, AND WHAT IS RECORDED
    The routes ask `income_tax:read` to read and `income_tax:write` to save (Executive and above, migration 261's tier) and
    whether the caller reaches the client. Writes go through the privileged client labelled with the person
    (`core.db_provider.privileged_for`), so the table's audit trigger records them as that person.
"""
from __future__ import annotations

from typing import Mapping, Optional
from uuid import uuid4

from datetime import datetime, timezone

#: The figures a plan holds, every one paise.
AMOUNTS = ("gross_income_paise", "ppf_paise", "elss_paise", "lic_paise", "nsc_paise", "home_loan_principal_paise",
           "tuition_fees_paise", "other_80c_paise", "hra_paise", "nps_80ccd_paise", "health_insurance_80d_paise",
           "home_loan_interest_24b_paise", "other_deductions_paise", "tax_paise")


def get_plan(db, firm_id: str, client_id: str, financial_year: str) -> Optional[dict]:
    res = (db.table("tax_planning_records").select(
        "id, client_id, financial_year, gross_income_paise, ppf_paise, elss_paise, lic_paise, nsc_paise, "
        "home_loan_principal_paise, tuition_fees_paise, other_80c_paise, hra_paise, nps_80ccd_paise, "
        "health_insurance_80d_paise, home_loan_interest_24b_paise, other_deductions_paise, regime, tax_paise, created_at, "
        "updated_at").eq("firm_id", firm_id).eq("client_id", client_id)
           .eq("financial_year", financial_year).limit(1).execute())
    rows = getattr(res, "data", None) or []
    return dict(rows[0]) if rows else None


def save_plan(db, writer, firm_id: str, *, client_id: str, financial_year: str, fields: Mapping) -> dict:
    """Save the client's plan for the year: change the one already saved, or save a new one. Returns the plan as stored."""
    figures: dict = {k: int(fields.get(k) or 0) for k in AMOUNTS}
    figures["regime"] = fields.get("regime") or "new"
    figures["updated_at"] = datetime.now(timezone.utc).isoformat()   # an instant, not a day
    existing = get_plan(db, firm_id, client_id, financial_year)
    if existing:
        res = (writer.table("tax_planning_records").update({
            "gross_income_paise": figures["gross_income_paise"], "ppf_paise": figures["ppf_paise"],
            "elss_paise": figures["elss_paise"], "lic_paise": figures["lic_paise"], "nsc_paise": figures["nsc_paise"],
            "home_loan_principal_paise": figures["home_loan_principal_paise"],
            "tuition_fees_paise": figures["tuition_fees_paise"], "other_80c_paise": figures["other_80c_paise"],
            "hra_paise": figures["hra_paise"], "nps_80ccd_paise": figures["nps_80ccd_paise"],
            "health_insurance_80d_paise": figures["health_insurance_80d_paise"],
            "home_loan_interest_24b_paise": figures["home_loan_interest_24b_paise"],
            "other_deductions_paise": figures["other_deductions_paise"], "regime": figures["regime"],
            "tax_paise": figures["tax_paise"], "updated_at": figures["updated_at"],
        }).eq("firm_id", firm_id).eq("id", existing["id"]).execute())
        written = getattr(res, "data", None) or []
        if not written:
            raise RuntimeError("the saved plan was not changed")
        return {**existing, **figures, **dict(written[0])}
    row = {"id": str(uuid4()), "firm_id": firm_id, "client_id": client_id, "financial_year": financial_year, **figures}
    try:
        inserted = (writer.table("tax_planning_records").insert({
            "id": row["id"], "firm_id": firm_id, "client_id": client_id, "financial_year": financial_year,
            "gross_income_paise": figures["gross_income_paise"], "ppf_paise": figures["ppf_paise"],
            "elss_paise": figures["elss_paise"], "lic_paise": figures["lic_paise"], "nsc_paise": figures["nsc_paise"],
            "home_loan_principal_paise": figures["home_loan_principal_paise"],
            "tuition_fees_paise": figures["tuition_fees_paise"], "other_80c_paise": figures["other_80c_paise"],
            "hra_paise": figures["hra_paise"], "nps_80ccd_paise": figures["nps_80ccd_paise"],
            "health_insurance_80d_paise": figures["health_insurance_80d_paise"],
            "home_loan_interest_24b_paise": figures["home_loan_interest_24b_paise"],
            "other_deductions_paise": figures["other_deductions_paise"], "regime": figures["regime"],
            "tax_paise": figures["tax_paise"], "updated_at": figures["updated_at"],
        }).execute().data) or []
    except Exception as exc:                                    # noqa: BLE001 - two first saves at once: the second changes the first
        if ("23505" in str(exc) or "duplicate key" in str(exc)) and get_plan(db, firm_id, client_id, financial_year):
            return save_plan(db, writer, firm_id, client_id=client_id, financial_year=financial_year, fields=fields)
        raise
    return {**row, **dict((inserted or [row])[0])}
