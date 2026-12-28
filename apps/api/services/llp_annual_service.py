"""An LLP's partners, and its Form 8 and Form 11 prepared from them and the books (POST-A-614).

The rules are `domain/mca/llp_form_8.py`, `llp_form_11.py` and `llp_filing.py`; this reads what they are given and keeps what a CA says. Every table is read and written
with the server's own client, naming the firm and the client: the router has asked whether the person may open this client before it calls.

FORM 8 IS THE YEAR-END STATEMENTS, not a second reading of the ledger, so it is refused where they are (a balance sheet that does not balance) and agrees with them to
the paisa where they are not. THE CONTRIBUTION RECEIVED is the partners' record's on both forms, so MCA's instruction that the two agree is kept by having one figure.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here files: the CA files on the MCA portal and records the SRN.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_today, preceding_fy
from domain.mca import llp_filing, llp_form_8, llp_form_11
from domain.money_sentence import rupee_text
from services.compliance_obligation_service import normalise_entity_type
from services.year_end_financial_service import generate_financial_statements

NOT_AN_LLP = "LLP Form 8 and Form 11 are for a client recorded as an LLP. This client is recorded as {kind}."


def the_llp(db: Any, firm_id: str, client_id: str) -> dict:
    """The client's row, where it is an LLP."""
    row = (db.table("clients").select("id, client_name, legal_name, entity_type, pan").eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data or [None])[0]
    if row is None:
        raise HTTPException(status_code=404, detail="Client not found")
    if normalise_entity_type(row.get("entity_type")) != "llp":
        raise HTTPException(status_code=422, detail=NOT_AN_LLP.format(kind=row.get("entity_type") or "no kind of business"))
    return row


# ── the partners ─────────────────────────────────────────────────────────────

def llp_partners(db: Any, firm_id: str, client_id: str) -> list[dict]:
    """Every partner recorded, those who left among them, designated partners first."""
    rows = fetch_all(lambda: privileged_for(db).table("llp_partners").select("*").eq("firm_id", firm_id).eq("client_id", client_id).is_("removed_at", "null"), label="llp.partners")
    return sorted(rows, key=lambda p: (bool(p.get("ceased_on")), not p.get("designated"), str(p.get("appointed_on") or ""), str(p.get("name") or "").lower()))


def _llp_partner(db: Any, firm_id: str, client_id: str, partner_id: str) -> dict:
    rows = (privileged_for(db).table("llp_partners").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("id", partner_id).is_("removed_at", "null").limit(1)
            .execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="That partner was not found.")
    return rows[0]


def add_partner(db: Any, firm_id: str, client_id: str, values: dict, user_id: Optional[str]) -> dict:
    _refuse_the_same_number(db, firm_id, client_id, values, None)
    row = {"id": str(uuid4()), "firm_id": firm_id, "client_id": client_id, **values, "created_by": user_id, "updated_by": user_id}
    done = privileged_for(db).table("llp_partners").insert(row).execute().data
    return (done or [row])[0]


def change_partner(db: Any, firm_id: str, client_id: str, partner_id: str, values: dict, user_id: Optional[str]) -> tuple[dict, dict]:
    """(as it was, as it is)."""
    before = _llp_partner(db, firm_id, client_id, partner_id)
    _refuse_the_same_number(db, firm_id, client_id, values, partner_id)
    change = {**values, "updated_by": user_id, "updated_at": _llp_stamp()}
    done = (privileged_for(db).table("llp_partners").update(change).eq("firm_id", firm_id).eq("client_id", client_id).eq("id", partner_id).is_("removed_at", "null")
            .execute().data) or []
    if not done:
        raise HTTPException(status_code=404, detail="That partner was not found.")
    return before, done[0]


def remove_partner(db: Any, firm_id: str, client_id: str, partner_id: str, user_id: Optional[str]) -> dict:
    """For a row typed by mistake. A partner who left is changed, with the day, and stays on the year's return."""
    before = _llp_partner(db, firm_id, client_id, partner_id)
    (privileged_for(db).table("llp_partners").update({"removed_at": _llp_stamp(), "removed_by": user_id}).eq("firm_id", firm_id).eq("client_id", client_id).eq("id", partner_id)
     .is_("removed_at", "null").execute())
    return before


def _refuse_the_same_number(db: Any, firm_id: str, client_id: str, values: dict, but: Optional[str]) -> None:
    number = str(values.get("identifier") or "").strip().upper()
    if not number:
        return
    for p in llp_partners(db, firm_id, client_id):
        if str(p.get("id")) != str(but or "") and str(p.get("identifier") or "").strip().upper() == number and not p.get("ceased_on") and not values.get("ceased_on"):
            raise HTTPException(status_code=409, detail=f"{p.get('name')} is already recorded with that number.")


def _llp_stamp() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── what the CA said ─────────────────────────────────────────────────────────

def llpin(db: Any, firm_id: str, client_id: str) -> Optional[str]:
    rows = (privileged_for(db).table("client_statutory_identity").select("llpin").eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    return rows[0].get("llpin") if rows else None


def keep_llpin(db: Any, firm_id: str, client_id: str, value: Optional[str], user_id: Optional[str]) -> Optional[str]:
    kept = (value or "").strip().upper() or None
    (privileged_for(db).table("client_statutory_identity")
     .upsert({"firm_id": firm_id, "client_id": client_id, "llpin": kept, "updated_by": user_id, "updated_at": _llp_stamp()}, on_conflict="firm_id,client_id").execute())
    return kept


def _llp_papers(db: Any, firm_id: str, client_id: str, form: str) -> dict[str, dict]:
    """What was said for this form, year by year."""
    rows = fetch_all(lambda: privileged_for(db).table("llp_form_papers").select("id, financial_year, answers").eq("firm_id", firm_id).eq("client_id", client_id).eq("form", form),
                     label="llp.papers")
    return {str(r["financial_year"]): dict(r.get("answers") or {}) for r in rows}


def keep_answers(db: Any, firm_id: str, client_id: str, form: str, financial_year: str, answers: dict, user_id: Optional[str]) -> None:
    (privileged_for(db).table("llp_form_papers")
     .upsert({"firm_id": firm_id, "client_id": client_id, "financial_year": financial_year, "form": form, "answers": answers, "updated_by": user_id, "updated_at": _llp_stamp()},
             on_conflict="client_id,financial_year,form").execute())


def _lines_said(papers: dict[str, dict], financial_year: str) -> dict[str, str]:
    """The line of the form an account was put on, this year or in the last year somebody said: a loan does not turn unsecured on 1 April."""
    out: dict[str, str] = {}
    for year in sorted(y for y in papers if y <= financial_year):
        out.update(papers[year].get("account_lines") or {})
    return out


# ── the two forms ────────────────────────────────────────────────────────────

def _year(financial_year: str) -> tuple[date, date]:
    start, end = fy_bounds(financial_year)
    return date.fromisoformat(start), date.fromisoformat(end)


def _llp_statements(db: Any, firm_id: str, client_id: str, financial_year: str) -> dict:
    start, end = fy_bounds(financial_year)
    try:
        return generate_financial_statements(db, client_id, firm_id, start, end, with_accounts=True)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def _llp_accounts(db: Any, firm_id: str, *statements: dict) -> dict[str, dict]:
    """The names and return heads of every account in these statements."""
    ids = sorted({str(a["account_id"]) for s in statements for a in s.get("accounts") or [] if a.get("balance_paise")})
    rows = fetch_all_in(lambda: privileged_for(db).table("chart_of_accounts").select("id, account_name, itr_head").eq("firm_id", firm_id), "id", ids,
                        label="llp.accounts") if ids else []
    return {str(r["id"]): r for r in rows}


def _llp_accounts_named(statements: dict, chart: dict[str, dict]) -> list[dict]:
    out = []
    for a in statements.get("accounts") or []:
        row = chart.get(str(a["account_id"]), {})
        out.append({**a, "name": row.get("account_name") or "An account no longer on the chart", "itr_head": row.get("itr_head")})
    return out


def _received_at(rows: list[dict], papers: dict[str, dict], financial_year: str) -> tuple[Optional[int], Optional[int]]:
    """(agreed, received) by the partners of the last day of the year, or None where one of them is not recorded."""
    start, end = _year(financial_year)
    built = llp_form_11.build(rows, start=start, end=end, turnover_paise=None, answers=papers.get(financial_year) or {})
    return built["obligation_paise"], built["received_paise"]


def _column(statements: dict, accounts: list[dict], chosen: dict[str, str], received: Optional[int]) -> llp_form_8.Column:
    sheet = statements["balance_sheet"]
    return llp_form_8.column(accounts, chosen=chosen, total_liabilities_paise=int(sheet["total_equity_and_liabilities_paise"]), total_assets_paise=int(sheet["total_assets_paise"]),
                             profit_after_tax_paise=int(sheet["profit_for_the_year_paise"]), contribution_received_paise=received)


def _turnover(column: llp_form_8.Column) -> int:
    return column.lines.get("turnover", 0)


def form_8(db: Any, firm_id: str, client_id: str, financial_year: str, on: Optional[date] = None) -> dict:
    """The Statement of Account and Solvency of one year, this year and the one before, with what is still to be said."""
    client = the_llp(db, firm_id, client_id)
    papers, said_11, people = _llp_papers(db, firm_id, client_id, "form_8"), _llp_papers(db, firm_id, client_id, "form_11"), llp_partners(db, firm_id, client_id)
    mine, before_year = papers.get(financial_year) or {}, preceding_fy(financial_year)
    now, before = _llp_statements(db, firm_id, client_id, financial_year), _llp_statements(db, firm_id, client_id, before_year)
    chart, chosen = _llp_accounts(db, firm_id, now, before), _lines_said(papers, financial_year)
    agreed, received = _received_at(people, said_11, financial_year)
    _, received_before = _received_at(people, said_11, before_year)
    accounts_now, accounts_before = _llp_accounts_named(now, chart), _llp_accounts_named(before, chart)
    first = not any(int(a.get("balance_paise") or 0) for a in accounts_before)
    columns = [_column(now, accounts_now, chosen, received), _column(before, accounts_before, chosen, 0 if first else received_before)]
    turnover, turnover_before = _turnover(columns[0]), _turnover(columns[1])
    by_id = {str(a["account_id"]): a for a in [*accounts_before, *accounts_now]}
    small = llp_filing.is_small(agreed, 0 if first else turnover_before)
    return {
        "client": {"id": client["id"], "name": client.get("legal_name") or client.get("client_name"), "pan": client.get("pan"), "llpin": llpin(db, firm_id, client_id)},
        "financial_year": financial_year, "as_at": fy_bounds(financial_year)[1], "year_before": before_year, "first_statement": first,
        "lines": [{"key": ln.key, "label": ln.label, "side": ln.side, "now_paise": columns[0].lines.get(ln.key, 0), "before_paise": columns[1].lines.get(ln.key, 0)} for ln in llp_form_8.LINES],
        "accounts": [{"account_id": p.account_id, "name": p.name, "paise": p.paise, "year": year, "line": p.line, "chosen": p.chosen, "asks": p.asks,
                      "choices": llp_form_8.choices_for(by_id[p.account_id])} for year, p in [*((financial_year, p) for p in columns[0].placed), *((before_year, p) for p in _only_last_year(columns))]],
        "totals": [_totals(c) for c in columns],
        "contribution": {"agreed_paise": agreed, "received_paise": received, "received_before_paise": 0 if first else received_before},
        "turnover_kinds": [{"key": k, "label": label} for k, label in llp_form_8.TURNOVER_KINDS],
        "answers": mine, "gaps": _form_8_gaps(columns, mine, received, None if first else received_before, first, turnover, turnover_before),
        "said": llp_form_8.said_of(columns), "audit": llp_filing.audit(turnover, agreed), "appropriation": [
            llp_form_8.appropriation(columns[0].profit_paise, mine.get("to_partners_paise")), llp_form_8.appropriation(columns[1].profit_paise, mine.get("to_partners_before_paise"))],
        **_filing("form_8", financial_year, agreed, small, on), "form_version": llp_form_8.FORM_VERSION,
    }


def _only_last_year(columns: list[llp_form_8.Column]) -> list[llp_form_8.Placed]:
    """The accounts that wait for a line and stand in the year before alone: without them the form's second column could never be finished."""
    now = {p.account_id for p in columns[0].placed}
    return [p for p in columns[1].placed if p.line is None and p.account_id not in now]


def _totals(c: llp_form_8.Column) -> dict:
    return {"liabilities_paise": c.total_liabilities_paise, "assets_paise": c.total_assets_paise, "equity_paise": c.equity_paise, "profit_after_tax_paise": c.profit_paise,
            "profit_before_tax_paise": c.profit_paise + c.tax_paise, "tax_paise": c.tax_paise}


def _form_8_gaps(columns: list[llp_form_8.Column], said: dict, received: Optional[int], received_before: Optional[int], first: bool, turnover: int, turnover_before: int) -> list[str]:
    out = []
    waiting = [p for p in columns[0].placed if p.line is None]
    if waiting:
        out.append("Say which line of the form each of these is on: " + ", ".join(p.name for p in waiting) + ".")
    waiting_before = [p.name for p in _only_last_year(columns)]
    if waiting_before:
        out.append("These were in the books last year and wait for a line too: " + ", ".join(waiting_before) + ".")
    if received is None:
        out.append("What each partner's contribution received was on the last day of the year is not recorded, so contribution cannot be taken apart from reserves and surplus. Record it under "
                   "Partners.")
    else:
        in_the_books = columns[0].equity_paise - columns[0].profit_paise
        if received > in_the_books:
            out.append(f"The partners' record says {rupee_text(received)} was received, and apart from this year's profit the books hold {rupee_text(in_the_books)} in the partners' accounts. Check "
                       "that every contribution is in the books, unless losses of earlier years or drawings explain it.")
    if received_before is None and not first:
        out.append("The same is not recorded for the year before, which the form's second column asks.")
    for amount, kinds, which in ((turnover, said.get("turnover") or {}, "this year's"), (turnover_before, said.get("turnover_before") or {}, "last year's")):
        if amount and not any(v is not None for v in kinds.values()):
            out.append(f"Say how {which} turnover divides into goods made, goods bought and sold, and services, here and exported.")
        problem = llp_form_8.turnover_problem(amount, kinds)
        if problem:
            out.append(problem)
    if said.get("to_partners_paise") is None:
        out.append("Say how much of the year's profit went to the partners' accounts. The rest went to reserves and surplus.")
    if said.get("has_contingent") is None:
        out.append("Say whether there is any contingent liability.")
    if said.get("able_to_pay") is None:
        out.append("The designated partners declare whether the LLP is able to pay its debts in full as they fall due. That is theirs to say.")
    if said.get("charges_filed") is None:
        out.append("Say whether every charge created, changed or satisfied has been filed up to this year.")
    return out


def form_11(db: Any, firm_id: str, client_id: str, financial_year: str, on: Optional[date] = None) -> dict:
    """The annual return of one year."""
    client = the_llp(db, firm_id, client_id)
    start, end = _year(financial_year)
    papers = _llp_papers(db, firm_id, client_id, "form_11")
    mine = papers.get(financial_year) or {}
    income = _llp_statements(db, firm_id, client_id, financial_year)["profit_loss"]["income"]
    turnover = int(income.get("revenue_from_operations") or 0)
    before = int(_llp_statements(db, firm_id, client_id, preceding_fy(financial_year))["profit_loss"]["income"].get("revenue_from_operations") or 0)
    built = llp_form_11.build(llp_partners(db, firm_id, client_id), start=start, end=end, turnover_paise=turnover, answers=mine)
    return {
        "client": {"id": client["id"], "name": client.get("legal_name") or client.get("client_name"), "pan": client.get("pan"), "llpin": llpin(db, firm_id, client_id)},
        "financial_year": financial_year, "from": start.isoformat(), "to": end.isoformat(), **built, "answers": mine,
        **_filing("form_11", financial_year, built["obligation_paise"], llp_filing.is_small(built["obligation_paise"], before), on),
    }


def _filing(form: llp_filing.LlpForm, financial_year: str, agreed: Optional[int], small: Optional[bool], on: Optional[date]) -> dict:
    filed_on = on or ist_today()
    cost = llp_filing.cost(form, financial_year, filed_on, contribution_paise=agreed, small=small)
    return {"due_date": llp_filing.due_date(form, financial_year).isoformat(), "small": small, "cost": cost, "penalty": llp_filing.penalty(form, cost["days_late"]),
            "steps": list(llp_filing.STEPS), "before": llp_filing.BEFORE[form]}
