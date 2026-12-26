"""Which standards a client's statements follow, and the Division II statements of one that follows Ind AS (POST-B-342).

THE FRAMEWORK IS A FACT THE CA STATES (`clients.accounting_framework`, with the first year it applies to, `ind_as_from_fy`). Which companies
must follow Ind AS turns on net worth, listing and group; none of it is held, so nothing here infers it, and a client nobody has asked about
is shown in Division I with that said.

WHERE IT IS ASKED: the Schedule III report and its files (`schedule_iii`), the year-end statements and their PDF (`on_year_end`), and the
return's Part A (`services/itr_books_schedules_service`). The layout is `domain/reporting/ind_as`; the figures are the year-end engine's.

Every read is on the privileged client, names the firm, and comes after the route has asked whether the caller may see the client.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import HTTPException

from core import db_provider
from core.db_paging import fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_fy_label
from domain.reporting import ind_as
from domain.reporting.schedule_iii import round_to_unit

ACCOUNTING_STANDARDS, IND_AS = "as", "ind_as"

ONLY_A_COMPANY = ("Ind AS is for companies: Schedule III Division II is drawn up under the Companies (Indian Accounting Standards) Rules, 2015. "
                  "If this client is a company, correct its entity type first.")
NOT_STATED = ("Nobody has recorded which standards this company follows, so its statements are in the Division I form (Accounting Standards). "
              "If it follows Ind AS, record that here.")
A_WHOLE_YEAR = "Division II statements are for a whole financial year, 1 April to 31 March. Choose a financial year."


def _client(db, firm_id: str, client_id: str) -> dict:
    rows = (db.table("clients").select("id, entity_type, accounting_framework, ind_as_from_fy")
            .eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data)
    if not rows:
        raise HTTPException(status_code=404, detail="Client not found")
    return rows[0]


def follows_ind_as(client: dict, fy: str) -> bool:
    """Whether this client's statements for the year follow Ind AS: it says so, and the year is not before its first."""
    first = client.get("ind_as_from_fy")
    return client.get("accounting_framework") == IND_AS and bool(first) and fy >= str(first)


def view(client: dict, fy: Optional[str] = None) -> dict:
    """What a screen shows of it. `applies` is for one year, where the screen is about one."""
    from services.compliance_obligation_service import is_companies_act_company
    company = is_companies_act_company(client.get("entity_type"))
    framework = client.get("accounting_framework")
    return {"client_id": client["id"], "framework": framework, "ind_as_from_fy": client.get("ind_as_from_fy"), "is_company": company,
            "applies": follows_ind_as(client, fy) if fy else None,
            "note": NOT_STATED if company and framework is None else None}


def read(db, *, firm_id: str, client_id: str) -> dict:
    return view(_client(db, firm_id, client_id))


def for_return(firm_id: str, client_id: str, fy: str) -> Optional[dict]:
    """What is recorded of the client's standards for the year a return is for, or None where there is no database."""
    db = db_provider.service_db_or_none()
    return view(_client(db, firm_id, client_id), fy) if db is not None else None


def record(db, *, firm_id: str, client_id: str, framework: Optional[str], from_fy: Optional[str]) -> tuple[dict, dict]:
    """Record it, returning (what `read` now answers, what was held before). None takes the statement back."""
    was = _client(db, firm_id, client_id)
    if framework == IND_AS:
        if not view(was)["is_company"]:
            raise HTTPException(status_code=422, detail=ONLY_A_COMPANY)
        if not from_fy:
            raise HTTPException(status_code=422, detail="Say the first financial year whose statements follow Ind AS.")
    fields = {"accounting_framework": framework, "ind_as_from_fy": from_fy if framework == IND_AS else None}
    held = {k: was.get(k) for k in fields}
    (privileged_for(db).table("clients").update({"accounting_framework": fields["accounting_framework"],
                                                 "ind_as_from_fy": fields["ind_as_from_fy"]})
     .eq("firm_id", firm_id).eq("id", client_id).execute())
    return read(db, firm_id=firm_id, client_id=client_id), held


def chosen_line(line: str, account_type: Optional[str]) -> Optional[str]:
    """The Division II line a CA put an account on, or None for "" (back to the rule). An account stays on its own statement: a balance sheet
    account shown in the profit and loss account would stop the two from agreeing."""
    if not line:
        return None
    in_pl = str(account_type or "").lower() in ("revenue", "income", "expense")
    if (ind_as.LINE_BY_CODE[line].statement == ind_as.PROFIT_LOSS) != in_pl:
        raise HTTPException(status_code=422, detail=(
            "That line is on the other statement. An income or expense account can only be shown in the statement of profit and loss, "
            "and an asset, liability or equity account only on the balance sheet."))
    return line


# ── The Division II statements ────────────────────────────────────────────────

def _chart(db, firm_id: str, statements: list[dict]) -> dict[str, dict]:
    ids = sorted({a["account_id"] for st in statements for a in st.get("accounts") or []})
    if not ids:
        return {}
    rows = fetch_all_in(
        lambda: (db.table("chart_of_accounts").select("id, client_id, account_code, account_name, account_subtype, ind_as_line")
                 .eq("firm_id", firm_id)),
        "id", ids, key="id", label="ind_as_service.chart")
    return {r["id"]: r for r in rows}


def _has_figures(statements: dict) -> bool:
    return any(int(a.get("balance_paise") or 0) for a in statements.get("accounts") or [])


def _statements(db, firm_id: str, client_id: str, fy_start: str, fy_end: str) -> dict:
    from services.year_end_financial_service import generate_financial_statements
    try:
        return generate_financial_statements(db, client_id, firm_id, fy_start, fy_end, with_accounts=True)
    except ValueError as exc:
        # The engine refuses a ledger whose balance sheet does not balance, and says why in its own sentence.
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def placed_year(db, *, firm_id: str, client_id: str, fy_start: str, fy_end: str) -> ind_as.Placed:
    """One year's balances on Division II's lines, for the return's Part A."""
    st = _statements(db, firm_id, client_id, fy_start, fy_end)
    return ind_as.place_year(st, _chart(db, firm_id, [st]))


def division_ii(db, *, firm_id: str, client_id: str, fy: str) -> dict:
    """The Division II balance sheet and statement of profit and loss for one client and year, with the year before beside it."""
    fy_start, fy_end = (str(d)[:10] for d in fy_bounds(fy))
    before = f"{int(fy[:4]) - 1}-{fy[2:4]}"
    p_start, p_end = (str(d)[:10] for d in fy_bounds(before))
    now, was = _statements(db, firm_id, client_id, fy_start, fy_end), _statements(db, firm_id, client_id, p_start, p_end)
    chart = _chart(db, firm_id, [now, was])
    prior = ind_as.place_year(was, chart) if _has_figures(was) else None
    return ind_as.build(ind_as.place_year(now, chart), prior, fy_start=fy_start, fy_end=fy_end,
                        prior_period={"fy_start": p_start, "fy_end": p_end} if prior else None)


def _year_of(start: Optional[str], end: Optional[str]) -> str:
    """The financial year a statement's period names. With no period it is the current one, as the report's own default is."""
    if not end:
        return ist_fy_label()
    fy = ist_fy_label(str(end)[:10])
    if start and str(start)[:10] != str(fy_bounds(fy)[0])[:10]:
        raise HTTPException(status_code=422, detail=A_WHOLE_YEAR)
    return fy


def schedule_iii(svc, *, firm_id: str, client_id: Optional[str], start: Optional[str], end: Optional[str]) -> dict:
    """The Schedule III statements in the form this client's standards call for: Division II for a year that follows Ind AS, Division I for
    every other, with `framework` saying which and why. The all-clients view adds unrelated companies together and stays in Division I."""
    from services import earnings_per_share_service, trade_payables_split_service
    db: Any = db_provider.service_db_or_none() if client_id else None
    if db is None or not client_id:
        return trade_payables_split_service.on_schedule_iii(svc.schedule_iii(firm_id, client_id, start, end), firm_id, client_id)
    client = _client(db, firm_id, client_id)
    is_ind_as = client.get("accounting_framework") == IND_AS and follows_ind_as(client, _year_of(None, end))
    doc = (division_ii(db, firm_id=firm_id, client_id=client_id, fy=_year_of(start, end)) if is_ind_as
           else svc.schedule_iii(firm_id, client_id, start, end))
    doc = trade_payables_split_service.on_schedule_iii(doc, firm_id, client_id)
    out = {**doc, "framework": view(client, _year_of(None, end))}
    if is_ind_as or not out["framework"]["is_company"]:
        return out
    # Part II, item XVI, for a company in Division I (POST-C-151). Division II's own is Ind AS 33, which `ind_as.NOT_PREPARED` says is not done.
    period, pl, prior = doc["period"], doc["profit_and_loss"], bool((doc.get("comparatives") or {}).get("present"))
    return {**out, "earnings_per_share": earnings_per_share_service.block(
        db, firm_id=firm_id, client_id=client_id, fy_start=period["fy_start"], fy_end=period["fy_end"],
        profit_after_tax_paise=int(pl["profit_after_tax_paise"]),
        prior_profit_after_tax_paise=int(pl.get("profit_after_tax_prior_paise") or 0) if prior else None)}


def _round_parts(doc: dict, unit: str) -> None:
    """Trade payables' two parts in the statement's unit, (B) being the rest of the rounded caption so the parts add up to it."""
    for sec in doc["balance_sheet"]["equity_and_liabilities"]:
        for line in sec["lines"]:
            parts = line.get("parts") or []
            if len(parts) != 2:
                continue
            for key, out in (("paise", "rounded"), ("prior_paise", "prior_rounded")):
                a = parts[0].get(key)
                parts[0][out] = None if a is None else round_to_unit(int(a), unit)
                parts[1][out] = None if a is None else line[out] - parts[0][out]


def on_year_end(statements: dict, firm_id: str, client_id: str) -> dict:
    """The year-end statements with `framework`, and with `division_ii` where the year follows Ind AS: the same ledger in Division II's form
    and in the unit the statements are printed in. The Division I figures stay beside it, because the notes and the ratios are drawn from
    them."""
    from services import earnings_per_share_service, trade_payables_split_service
    fy_end = str(statements.get("fy_end") or "")[:10]
    db = db_provider.service_db_or_none()
    if db is None or not fy_end:
        return statements
    client = _client(db, firm_id, client_id)
    fy = _year_of(None, fy_end)
    out = {**statements, "framework": view(client, fy)}
    if not follows_ind_as(client, fy):
        if not out["framework"]["is_company"]:
            return out
        before = statements.get("comparatives")
        return {**out, "earnings_per_share": earnings_per_share_service.block(
            db, firm_id=firm_id, client_id=client_id, fy_start=statements["fy_start"], fy_end=fy_end,
            profit_after_tax_paise=int(statements["profit_loss"]["profit_after_tax_paise"]),
            prior_profit_after_tax_paise=int(before["profit_loss"]["profit_after_tax_paise"]) if before else None)}
    doc = trade_payables_split_service.on_schedule_iii(division_ii(db, firm_id=firm_id, client_id=client_id, fy=fy), firm_id, client_id)
    rounding = statements.get("rounding") or {}
    if rounding.get("unit"):
        ind_as.with_rounding(doc, rounding["unit"], rounding["label"])
        _round_parts(doc, rounding["unit"])
    return {**out, "division_ii": doc}


#: Division II's ageing schedule for trade receivables has six rows where Division I has four (Schedule III, Division II, note on trade
#: receivables): the doubtful ones are apart as having a significant increase in credit risk and as credit impaired.
AGEING_KINDS = {"code": "ind_as_credit_risk", "message": (
    "This company follows Ind AS, and Division II takes doubtful trade receivables in two kinds: those with a significant increase in credit "
    "risk and those that are credit impaired. The books record only that one is doubtful, so the doubtful rows are for the CA to split.")}


def on_ageing(schedule: dict, firm_id: str, client_id: str, as_of: Optional[str] = None) -> dict:
    """The Schedule III ageing schedules, saying for a company that follows Ind AS which rows its Division splits further."""
    framework = for_return(firm_id, client_id, _year_of(None, as_of))
    if not (framework and framework["applies"]):
        return schedule
    return {**schedule, "gaps": [*(schedule.get("gaps") or []), AGEING_KINDS]}
