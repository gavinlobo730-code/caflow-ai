"""The years a client opted out of the new tax regime, or withdrew that option, kept once (POST-B-130; migration 871).

WHY IT IS KEPT. With income from business or profession the option carries forward from the year it is made, may be withdrawn once, and is
closed after that (Income-tax Act 1961 s.115BAC(6); from tax year 2026-27, s.202(4) of the 2025 Act, which s.536(2)(f) carries it into). So
this year's answer turns on earlier years, and the printed ITR-3 asks for the acknowledgement of each Form 10-IEA. The screen used to ask for
the years each time and forget them.

IT IS THE CA'S RECORD, AND NOTHING SETS IT. An employee's regime intimation to an employer governs what the employer withholds and "would not
amount to exercising option in terms of sub-section (6) of section 115BAC" (CBDT Circular 04/2023), so payroll never writes here.

`domain/income_tax/regime_election.py` is the rule. This reads and writes the rows, on the server's own client, naming the firm: no signed-in
session holds a privilege on the table.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import HTTPException

from core.ist_clock import ist_fy_label, ist_today
from core.db_paging import fetch_all
from core.db_provider import privileged_for
from domain.income_tax import regime_election as rule
from services.compliance_obligation_service import fy_end_year



def recorded_elections(db, firm_id: str, client_id: str) -> list[dict]:
    """The client's recorded years, in time order."""
    if db is None:
        return []
    rows = fetch_all(lambda: (privileged_for(db).table("regime_elections").select("id, financial_year, action, form_10iea_filed_on, form_10iea_acknowledgement, created_at").eq("firm_id", firm_id).eq("client_id", client_id)),
                     label="regime_elections")
    return sorted(rows, key=lambda r: str(r.get("financial_year")))


def as_elections(rows: list[dict]) -> list[rule.PriorElection]:
    return [rule.PriorElection(fy=str(r["financial_year"]), action=r["action"],
                               form_filed_on=date.fromisoformat(str(r["form_10iea_filed_on"])[:10]) if r.get("form_10iea_filed_on") else None)
            for r in rows]


def on_screen(rows: list[dict]) -> dict:
    """The recorded years with their words, and the years that can be recorded with whether Form 10-IEA is used for each."""
    first, last = int(rule.FIRST_YEAR[:4]), int(ist_fy_label()[:4])
    return {
        "recorded": [{"id": str(r["id"]), "financial_year": r["financial_year"], "action": r["action"], "words": rule.ACTION_WORDS.get(r["action"], r["action"]),
                      "form_10iea_filed_on": r.get("form_10iea_filed_on"), "form_10iea_acknowledgement": r.get("form_10iea_acknowledgement")}
                     for r in rows],
        "actions": [{"code": k, "label": v} for k, v in rule.ACTION_WORDS.items()],
        "years": [{"financial_year": ist_fy_label(date(y, 4, 1)), "form_10iea": not rule.under_the_2025_act(y + 1)} for y in range(last, first - 1, -1)],
    }


def _refused_form(financial_year: str, action: str, filed_on: Optional[date], acknowledgement: Optional[str]) -> Optional[str]:
    """What is wrong with the form's particulars for this year, or None."""
    given = filed_on is not None or bool(acknowledgement)
    if action == "none_before":
        return "No option was made, so there is no Form 10-IEA to record. Leave its date and acknowledgement empty." if given else None
    if rule.under_the_2025_act(fy_end_year(financial_year)):
        return ("From tax year 2026-27 the option is made and withdrawn in the return itself (Income-tax Rules 2026, rule 136), so there is no Form 10-IEA. "
                "Leave its date and acknowledgement empty.") if given else None
    if filed_on is None:
        return "Enter the date Form 10-IEA was filed. It decides whether the option counts, and the return asks for the form."
    if filed_on > ist_today():
        return "The date Form 10-IEA was filed has not come yet. Record it once the form is filed."
    if filed_on < date(int(financial_year[:4]), 4, 1):
        return f"Form 10-IEA for FY {financial_year} cannot have been filed before that year began. Check the date or the year."
    return None


def record_election(db, *, firm_id: str, client_id: str, financial_year: str, action: str, form_10iea_filed_on: Optional[date],
           form_10iea_acknowledgement: Optional[str], recorded_by: Optional[str]) -> Optional[dict]:
    """Record one year, in place of anything recorded for it. Returns what was held before."""
    if financial_year > ist_fy_label():
        raise HTTPException(status_code=422, detail=f"FY {financial_year} has not begun, so nothing can be recorded for it yet.")
    refused = _refused_form(financial_year, action, form_10iea_filed_on, form_10iea_acknowledgement)
    if refused:
        raise HTTPException(status_code=422, detail=refused)
    rows = recorded_elections(db, firm_id, client_id)
    was = next((r for r in rows if r["financial_year"] == financial_year), None)
    after = [r for r in as_elections(rows) if r.fy != financial_year] + [rule.PriorElection(fy=financial_year, action=action)]     # type: ignore[arg-type]
    problem = rule.history_problem(after)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    privileged_for(db).table("regime_elections").upsert({
        "firm_id": firm_id, "client_id": client_id, "financial_year": financial_year, "action": action,
        "form_10iea_filed_on": form_10iea_filed_on.isoformat() if form_10iea_filed_on else None,
        "form_10iea_acknowledgement": form_10iea_acknowledgement or None, "created_by": recorded_by,
    }, on_conflict="client_id,financial_year").execute()
    return was


def remove_election(db, *, firm_id: str, client_id: str, financial_year: str) -> dict:
    """Take a year off the record. Returns the row as it stood."""
    was = next((r for r in recorded_elections(db, firm_id, client_id) if r["financial_year"] == financial_year), None)
    if was is None:
        raise HTTPException(status_code=404, detail=f"Nothing is recorded for FY {financial_year}.")
    privileged_for(db).table("regime_elections").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("financial_year", financial_year).execute()
    return was
