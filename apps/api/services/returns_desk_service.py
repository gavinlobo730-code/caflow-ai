"""One return for every client of the caller, with where each stands (POST-B-328). Reads only: every change is made by the module's own door, one return at a time.

THREE PAGES, ONE SHAPE. A GST return has a row for each REGISTRATION that files it, a TDS statement a row for each statement of the quarter, a company form a row for each company of
the client. A row begins from what the client IS (a registration, a company) or from what has been recorded (a saved return, a deduction in the quarter), and the compliance calendar
is laid beside it: a return nobody put on the calendar is listed and says so, because a page that listed only the calendar would hide exactly the client somebody forgot.

WHOSE. The caller's clients, by the same rule as every firm list (`effective_client_ids`), and never the firm's own practice. The rows are read with the server's own client, naming
the firm, and dropped here unless their client is one of those.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Iterable, Optional, Sequence

from core.authz import effective_client_ids, filter_by_client
from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.exceptions import ValidationError
from core.ist_clock import fy_bounds, ist_day_iso, ist_today
from domain.compliance import dates_in_force
from domain.compliance import returns_desk as desk
from domain.gst import registrations as reg
from domain.gst import return_period
from domain.practice.compliance_overdue import is_overdue
from domain.tds import vocabulary
from domain.tds.section_rates import quarter_dates
from services import mca_filing_closes_obligation as mca
from services.gst_filing_record_service import FILING_TYPE_GSTR1, FILING_TYPE_GSTR3B

GSTR1, GSTR3B = "gstr1", "gstr3b"
#: The name each GST return is known by, its obligation on the calendar, and what it is filed under in `filings`.
GST_FORMS = {GSTR1: ("GSTR-1", "GSTR1", FILING_TYPE_GSTR1), GSTR3B: ("GSTR-3B", "GSTR3B", FILING_TYPE_GSTR3B)}
QUARTERS = ("Q1", "Q2", "Q3", "Q4")
#: Each quarterly statement: its key in the store, what it is about, its obligation, and whether it is built here from the books.
STATEMENTS = {"24Q": (vocabulary.SALARY, "TDS24Q", True), "26Q": (vocabulary.RESIDENT_NON_SALARY, "TDS26Q", True),
              "27Q": (vocabulary.NON_RESIDENT, "TDS27Q", True), "27EQ": (vocabulary.TCS, "TDS27EQ", False)}
#: Each yearly form with the Registrar, by the obligation it answers: the forms a filing of it may be made on.
YEARLY_FORMS = {"MCA_AOC4": ("AOC-4",), "MCA_MGT7": ("MGT-7", "MGT-7A"), "MCA_ADT1": ("ADT-1",), "LLP_FORM_11": ("LLP-11",), "LLP_FORM_8": ("LLP-8",)}

#: Rows a screen asks for at once. The counts are always the whole page's.
DEFAULT_PAGE, MAX_PAGE = 200, 500
#: What a build left out of the file is not kept with the return, so a kept draft that lists no error says this.
LEFT_OUT = "The last build left something out of the file. Prepare it again, or open the return, to see what."


# ── what every page reads ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _the_callers_clients(db, current_user: dict) -> dict[str, dict]:
    """The caller's live clients by id, without the firm's own practice."""
    rows = fetch_all(lambda: privileged_for(db).table("clients").select(
        "id, firm_id, client_name, legal_name, entity_type, gstin, state_code, gst_filing_frequency, gst_registration_date, gst_registration_end_date, "
        "gst_registration_type, composition_category")
        .eq("firm_id", current_user["firm_id"]).eq("is_internal", False).is_("deleted_at", "null").neq("status", "archived"), label="returns_desk.clients")
    return {str(c["id"]): c for c in filter_by_client(current_user, rows, key="id")}


def _of(make_query: Callable[[], Any], clients: dict[str, dict], current_user: dict, label: str) -> list[dict]:
    """The rows of these clients. A member who sees some clients asks for those clients' rows; one who sees all asks once."""
    if effective_client_ids(current_user) is None:
        rows = fetch_all(make_query, label=label)
    else:
        rows = fetch_all_in(make_query, "client_id", sorted(clients), label=label)
    return [r for r in rows if str(r.get("client_id")) in clients]


def _calendar(db, current_user: dict, clients: dict[str, dict], kinds: Sequence[str], period_end: str) -> dict[tuple[str, str], dict]:
    """{(client, obligation type): its row} for the period ending on this day."""
    rows = _of(lambda: privileged_for(db).table("compliance_records")
               .select("id, client_id, obligation_type, period_start, period_end, status, due_date, filed_date, acknowledgement_no")
               .eq("firm_id", current_user["firm_id"]).in_("obligation_type", list(kinds)).eq("period_end", period_end).is_("deleted_at", "null"),
               clients, current_user, "returns_desk.calendar")
    return {(str(r["client_id"]), r["obligation_type"]): r for r in rows}


def _said(problems: Any) -> list[str]:
    """What a build found, as sentences: the stores keep a list of sentences or of `{message, …}`."""
    items = problems if isinstance(problems, list) else []
    return [str(p.get("message") or p.get("detail") or p) if isinstance(p, dict) else str(p) for p in items if p]


def _row(client: dict, *, key: str, form: str, form_label: str, identifiers: Iterable[Optional[str]], known_as: Iterable[Optional[str]], saved: Optional[dict],
         obligation: Optional[dict], due_date: Optional[str], reference: Optional[str], filed_on: Optional[str], figures: Sequence[Optional[int]], notes: list[str],
         prepares: bool, approves: bool, left_out: Optional[str] = None, **more: Any) -> dict:
    """One line of a page. `figures` are paise, in the order the page names them; None is not known, and is never shown as nil."""
    standing = desk.standing_of((saved or {}).get("status"), (obligation or {}).get("status"), to_look_at=len(notes) + bool(left_out))
    if standing.only_on_the_calendar and obligation:
        reference, filed_on = obligation.get("acknowledgement_no"), obligation.get("filed_date")
    due = (obligation or {}).get("due_date") or due_date
    open_still = standing.state not in (desk.FILED, desk.NOT_OWED)
    return {
        "key": key, "client_id": str(client["id"]), "client_name": client.get("client_name") or client.get("legal_name"),
        "known_as": [n for n in dict.fromkeys([client.get("client_name"), client.get("legal_name"), *known_as]) if n],
        "identifiers": [i for i in identifiers if i], "form": form, "form_label": form_label, "forms": [form], "return_id": (saved or {}).get("id"),
        "state": standing.state, "state_label": desk.STATE_WORDS[standing.state], "only_on_the_calendar": standing.only_on_the_calendar,
        "steps": desk.steps_open(standing.state, prepares=prepares, approves=approves), "figures": list(figures), "notes": notes, "left_out": left_out,
        "due_date": due, "overdue": bool(open_still and due and is_overdue({"status": (obligation or {}).get("status"), "due_date": due}, ist_today())),
        "on_the_calendar": obligation is not None, "reference": reference if standing.state == desk.FILED else None,
        "filed_on": filed_on if standing.state == desk.FILED else None, **more,
    }


def _page(rows: list[dict], *, state: Optional[str] = None, search: Optional[str] = None, limit: int = DEFAULT_PAGE, offset: int = 0, **more: Any) -> dict:
    """The part of the rows a screen asked for, with the counts of all of them. `search` keeps the rows holding every word of it."""
    if state is not None and state not in desk.STATE_WORDS:
        raise ValidationError("state", f"Unknown state '{state}'. One of: {', '.join(desk.STATE_WORDS)}.")
    rows = sorted(rows, key=lambda r: (str(r["client_name"] or "").casefold(), r["key"]))
    words = str(search or "").casefold().split()
    shown = [r for r in rows if (state is None or r["state"] == state) and all(w in " ".join([*r["known_as"], *r["identifiers"], r["form_label"]]).casefold() for w in words)]
    limit, offset = max(1, min(int(limit), MAX_PAGE)), max(0, int(offset))
    return {**more, "counts": desk.count_by_state(rows), "state_labels": desk.STATE_WORDS, "total": len(rows), "matching": len(shown), "limit": limit, "offset": offset,
            "rows": shown[offset:offset + limit]}


# ── GSTR-1 and GSTR-3B ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _rupees_to_paise(value: Any) -> Optional[int]:
    """The builder's summary writes rupees with two decimals."""
    try:
        return int((Decimal(str(value)) * 100).to_integral_value())
    except (InvalidOperation, TypeError):
        # A summary without the figure: it is not known here, and is shown as not known.
        return None


def _gstr1_figures(saved: Optional[dict]) -> list[Optional[int]]:
    totals = ((saved or {}).get("summary_json") or {}).get("totals_rupees") or {}
    taxes = [_rupees_to_paise(totals.get(h)) for h in ("igst", "cgst", "sgst")]
    return [_rupees_to_paise(totals.get("taxable")), None if None in taxes else sum(t or 0 for t in taxes)]


def _gstr3b_figures(saved: Optional[dict]) -> list[Optional[int]]:
    return [saved.get(c) for c in ("tax_liability_paise", "itc_claimed_paise", "cash_payable_paise")] if saved else [None, None, None]


def _saved_gst(db, current_user: dict, clients: dict[str, dict], form: str, periods: list[str]) -> list[dict]:
    firm_id = current_user["firm_id"]
    if form == GSTR1:
        # The store holds the annual return too (migration 053): a row before that column says nothing and is a GSTR-1.
        return [r for r in _of(lambda: privileged_for(db).table("gstr1_returns")
                               .select("id, client_id, period, gstin, status, arn, validation_errors, summary_json, return_type")
                               .eq("firm_id", firm_id).in_("period", periods), clients, current_user, "returns_desk.gstr1")
                if (r.get("return_type") or GSTR1) == GSTR1]
    return _of(lambda: privileged_for(db).table("gstr3b_returns")
               .select("id, client_id, period, gstin, status, arn, validation_errors, tax_liability_paise, itc_claimed_paise, cash_payable_paise")
               .eq("firm_id", firm_id).in_("period", periods), clients, current_user, "returns_desk.gstr3b")


def _filed_days(db, current_user: dict, clients: dict[str, dict], filing_type: str, start: str, end: str) -> dict[str, list[dict]]:
    """{client: the filings of this return whose period touches these days, the earliest first}."""
    out: dict[str, list[dict]] = {}
    for r in _of(lambda: privileged_for(db).table("filings").select("id, client_id, period_start, period_end, filed_date, acknowledgement_number")
                 .eq("firm_id", current_user["firm_id"]).eq("filing_type", filing_type).is_("deleted_at", "null").not_.is_("filed_date", "null")
                 .lte("period_start", end).gte("period_end", start), clients, current_user, "returns_desk.filings"):
        out.setdefault(str(r["client_id"]), []).append(r)
    return {c: sorted(rows, key=lambda r: str(r["filed_date"])) for c, rows in out.items()}


def _day_filed(saved: Optional[dict], filings: Sequence[dict], window, holds_several: bool) -> Optional[str]:
    """The day the CA said it was filed: the filing with this return's own ARN, or the only registration's. Never another registration's, and never the day it was typed here
    (`gst_filing_record_service.stated_filed_date`, whose rule this is for a list)."""
    if not saved or saved.get("status") != "submitted":
        return None
    same = next((f for f in filings if saved.get("arn") and f.get("acknowledgement_number") == saved["arn"]), None)
    if same is None and not holds_several:
        same = next((f for f in filings if str(f["period_start"]) <= window.start <= str(f["period_end"])), None)
    return str(same["filed_date"])[:10] if same else None


def _live_in(r: reg.Registration, start: str, end: str) -> bool:
    return (not r.effective_from or r.effective_from[:10] <= end) and (not r.effective_to or r.effective_to[:10] >= start)


def _left_out(form: str, saved: Optional[dict]) -> Optional[str]:
    """A GSTR-1 is kept as a draft when its build found an error or left something out of the file, and only the errors are kept with it."""
    return LEFT_OUT if form == GSTR1 and saved and saved.get("status") == "draft" and not saved.get("validation_errors") else None


def gst_rows(db, current_user: dict, form: str, period: str) -> tuple[list[dict], dict]:
    """(every row of this return for the month, what the page says beside them). A registration that files each quarter has its row in the quarter's LAST month, when it is prepared."""
    name, kind, filing_type = GST_FORMS[form]
    month, quarter = return_period.resolve(period, reg.MONTHLY), return_period.resolve(period, reg.QUARTERLY)
    ends_a_quarter = quarter.months[-1] == month.key
    clients = _the_callers_clients(db, current_user)
    held: dict[str, list[dict]] = {}
    for r in _of(lambda: privileged_for(db).table("client_gst_registrations")
                 .select("id, client_id, gstin, state_code, registration_type, filing_frequency, trade_name, effective_from, effective_to, composition_category")
                 .eq("firm_id", current_user["firm_id"]).is_("deleted_at", "null"), clients, current_user, "returns_desk.registrations"):
        held.setdefault(str(r["client_id"]), []).append(r)
    saved = {(str(r["client_id"]), r["period"], str(r.get("gstin") or "").strip().upper()): r
             for r in _saved_gst(db, current_user, clients, form, sorted({month.key, *([quarter.key] if ends_a_quarter else [])}))}
    obligations = _calendar(db, current_user, clients, [kind], month.end)
    filed = _filed_days(db, current_user, clients, filing_type, quarter.start if ends_a_quarter else month.start, month.end)

    rows, quarterly, others, none_held = [], 0, 0, 0
    for cid, client in clients.items():
        registrations = reg.all_registrations(client, held.get(cid, []))
        none_held += not registrations
        filing = [r for r in registrations if r.files_gstr1_and_3b]
        others += len(registrations) - len(filing)
        rows += [_under_an_old_number(client, form, name, month, kept) for (of, period_key, gstin), kept in saved.items()
                 if of == cid and period_key == month.key and gstin and gstin not in {r.gstin for r in registrations}]
        for r in filing:
            quarterly_filer = r.filing_frequency == reg.QUARTERLY
            if quarterly_filer and not ends_a_quarter:
                quarterly += 1
                continue
            window = quarter if quarterly_filer else month
            if not _live_in(r, window.start, window.end):
                continue
            kept = saved.get((cid, window.key, r.gstin)) or (saved.get((cid, window.key, "")) if r.is_primary else None)
            rows.append(_row(
                client, key=f"{cid}:{r.gstin}", form=form, form_label=name, identifiers=[r.gstin], known_as=[r.trade_name], saved=kept, obligation=obligations.get((cid, kind)),
                due_date=_gst_due(form, window, r), reference=(kept or {}).get("arn"), filed_on=_day_filed(kept, filed.get(cid, []), window, len(registrations) > 1),
                figures=_gstr1_figures(kept) if form == GSTR1 else _gstr3b_figures(kept),
                notes=[*filter(None, [reg.not_recorded(r)]), *_said((kept or {}).get("validation_errors"))], left_out=_left_out(form, kept),
                prepares=True, approves=True,
                gstin=r.gstin, period=window.key, period_label=window.label))
    beside = []
    if quarterly:
        beside.append(f"{_count(quarterly, 'registration files', 'registrations file')} every quarter: the return is listed under the quarter's last month, "
                      f"{return_period.resolve(quarter.months[-1], reg.MONTHLY).label}.")
    if others:
        beside.append(f"{_count(others, 'registration files', 'registrations file')} another return (a composition dealer, an input service distributor, a person who deducts or "
                      f"collects tax), so {name} is not owed.")
    if none_held:
        beside.append(f"{_count(none_held, 'client has', 'clients have')} no GST registration recorded.")
    return rows, {"form": form, "form_label": name, "period": month.key, "period_label": month.label, "figure_labels": _GST_FIGURES[form], "beside": beside}


def _under_an_old_number(client: dict, form: str, name: str, month, kept: dict) -> dict:
    """A return kept under a registration number the client no longer records. Listed, so it is not lost; opened from the client's own page, where the number can be put right."""
    row = _row(client, key=f"{client['id']}:{kept['gstin']}", form=form, form_label=name, identifiers=[kept["gstin"]], known_as=[], saved=kept, obligation=None, due_date=None,
               reference=kept.get("arn"), filed_on=None, figures=_gstr1_figures(kept) if form == GSTR1 else _gstr3b_figures(kept),
               notes=["This registration number is not recorded on the client."], prepares=False, approves=True, gstin=kept["gstin"], period=month.key, period_label=month.label)
    return {**row, "steps": []}


_GST_FIGURES = {GSTR1: ["Taxable value", "Tax"], GSTR3B: ["Tax", "Credit", "To pay in cash"]}


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _gst_due(form: str, window, r: reg.Registration) -> str:
    """The date in force: the rule's, or the one an extension on record gives this return, month and State."""
    month, year = return_period.parse_month(window.key)
    in_force = dates_in_force.gstr1 if form == GSTR1 else dates_in_force.gstr3b
    return in_force(year, month, r.filing_frequency, r.state_code).isoformat()


def gst(db, current_user: dict, form: str, period: str, **asked: Any) -> dict:
    rows, about = gst_rows(db, current_user, form, period)
    return _page(rows, **asked, **about)


# ── the quarterly TDS and TCS statements ──────────────────────────────────────────────────────────────────────────────────────────────

def _statement_name(key: str, financial_year: str) -> str:
    """'Form 140 (26Q)' for a year under the Income-tax Act 2025, 'Form 26Q' before it."""
    form = vocabulary.statement_form(STATEMENTS[key][0], fy_label=financial_year)
    return f"Form {form}" if form == key else f"Form {form} ({key})"


def _statement_due(key: str, financial_year: str, quarter: str) -> str:
    return dates_in_force.tds_return(quarter, int(financial_year[:4]) + 1, f"TDS{key}").isoformat()


def tds_rows(db, current_user: dict, financial_year: str, quarter: str) -> tuple[list[dict], dict]:
    if quarter not in QUARTERS:
        raise ValidationError("quarter", f"The quarter is one of {', '.join(QUARTERS)}.")
    firm_id, clients = current_user["firm_id"], _the_callers_clients(db, current_user)
    _start, end, _due = quarter_dates(financial_year, quarter)
    kinds = {kind: key for key, (_about, kind, _built) in STATEMENTS.items()}
    obligations = {(cid, kinds[k]): o for (cid, k), o in _calendar(db, current_user, clients, list(kinds), end).items()}
    saved = {(str(r["client_id"]), r["return_type"]): r for r in _of(
        lambda: privileged_for(db).table("tds_returns")
        .select("id, client_id, return_type, status, prn, filed_at, total_deductions_paise, total_deposits_paise, deductee_count, validation_errors")
        .eq("firm_id", firm_id).eq("financial_year", financial_year).eq("quarter", quarter), clients, current_user, "returns_desk.tds")
        if r["return_type"] in STATEMENTS}
    owed = set(obligations) | set(saved)
    # A client with neither is asked of the deduction register, so tax deducted by a client nobody put on the calendar is not missed. Only those clients' rows are read.
    silent = sorted(set(clients) - {cid for cid, _key in owed})
    owed |= {(str(r["client_id"]), r["return_type"]) for r in fetch_all_in(
        lambda: privileged_for(db).table("tds_deductions").select("id, client_id, return_type")
        .eq("firm_id", firm_id).eq("financial_year", financial_year).eq("quarter", quarter), "client_id", silent, label="returns_desk.deductions")
        if r["return_type"] in STATEMENTS}
    tans = {str(r["client_id"]): r.get("tan") for r in _of(
        lambda: privileged_for(db).table("client_statutory_identity").select("id, client_id, tan").eq("firm_id", firm_id), clients, current_user, "returns_desk.tan")}
    rows = []
    for cid, key in sorted(owed):
        kept = saved.get((cid, key))
        rows.append(_row(
            clients[cid], key=f"{cid}:{key}", form=key, form_label=_statement_name(key, financial_year), identifiers=[tans.get(cid)], known_as=[], saved=kept,
            obligation=obligations.get((cid, key)), due_date=_statement_due(key, financial_year, quarter), reference=(kept or {}).get("prn"),
            filed_on=ist_day_iso((kept or {}).get("filed_at")) or None,
            figures=[kept.get("total_deductions_paise"), kept.get("total_deposits_paise")] if kept else [None, None],
            notes=_said((kept or {}).get("validation_errors")), prepares=STATEMENTS[key][2], approves=True, forms=[key, vocabulary.statement_form(STATEMENTS[key][0], fy_label=financial_year)],
            tan=tans.get(cid), deductees=(kept or {}).get("deductee_count"),
            financial_year=financial_year, quarter=quarter, period_label=f"{quarter} FY {financial_year}"))
    return rows, {"financial_year": financial_year, "quarter": quarter, "period_label": f"{quarter} FY {financial_year}", "figure_labels": ["Tax deducted", "Tax deposited"],
                  "beside": ["A client is listed where the calendar holds a statement for the quarter, one is saved, or tax was deducted in it."]}


def tds(db, current_user: dict, financial_year: str, quarter: str, **asked: Any) -> dict:
    rows, about = tds_rows(db, current_user, financial_year, quarter)
    return _page(rows, **asked, **about)


# ── the yearly forms with the Registrar ───────────────────────────────────────────────────────────────────────────────────────────────

def _forms_for(kind: str, financial_year: str) -> list[str]:
    """The forms this obligation is filed on for the year: a small company's own annual return began with a year (`mca.mgt7a_year_problem`)."""
    return [f for f in YEARLY_FORMS[kind] if mca.mgt7a_year_problem(f, financial_year) is None]


def mca_rows(db, current_user: dict, financial_year: str) -> tuple[list[dict], dict]:
    firm_id, clients = current_user["firm_id"], _the_callers_clients(db, current_user)
    obligations = _calendar(db, current_user, clients, list(YEARLY_FORMS), fy_bounds(financial_year)[1])
    companies: dict[str, list[dict]] = {}
    for r in _of(lambda: privileged_for(db).table("mca_companies").select("id, client_id, cin, company_name, is_active").eq("firm_id", firm_id), clients, current_user,
                 "returns_desk.companies"):
        if r.get("is_active", True):
            companies.setdefault(str(r["client_id"]), []).append(r)
    kind_of = {form: kind for kind, forms in YEARLY_FORMS.items() for form in forms}
    saved: dict[tuple[str, str, Optional[str]], dict] = {}
    for r in _of(lambda: privileged_for(db).table("mca_filings")
                 .select("id, client_id, company_id, company_cin, cin, form_type, financial_year, period, status, srn, filed_date, due_date")
                 .eq("firm_id", firm_id).in_("form_type", list(kind_of)).or_(f"financial_year.eq.{financial_year},financial_year.is.null"), clients, current_user,
                 "returns_desk.filings_mca"):
        cid = str(r["client_id"])
        if mca.filing_year(r) != financial_year:
            continue
        mine = companies.get(cid, [])
        of = mca.company_of(r, mine) or (str(mine[0]["id"]) if len(mine) == 1 else None)
        before = saved.get((cid, kind_of[r["form_type"]], of))
        # One company, one form, one year has one filing; where two are kept the one recorded as filed is the one shown.
        if before is None or r.get("status") == "filed":
            saved[(cid, kind_of[r["form_type"]], of)] = r
    rows = []
    for cid, kind in sorted({*obligations, *((c, k) for c, k, _co in saved)}):
        mine = companies.get(cid) or [{}]
        named = {str(c["id"]) for c in mine if c.get("id")}
        # A filing that names none of the client's companies is a line of its own rather than a line lost.
        for company in [*mine, *([{}] if named and (cid, kind, None) in saved else [])]:
            of = str(company["id"]) if company.get("id") else None
            rows.append(_mca_row(clients[cid], kind, company, saved.get((cid, kind, of)), obligations.get((cid, kind)), financial_year))
    return rows, {"financial_year": financial_year, "period_label": f"FY {financial_year}", "figure_labels": [],
                  "beside": ["A company form is prepared from the client's own MCA page and filed on MCA21; here its filing is recorded."]}


def _mca_row(client: dict, kind: str, company: dict, kept: Optional[dict], obligation: Optional[dict], financial_year: str) -> dict:
    forms = [kept["form_type"]] if kept else _forms_for(kind, financial_year)
    company_id = str(company["id"]) if company.get("id") else None
    row = _row(
        client, key=f"{client['id']}:{kind}:{company_id or '-'}", form=forms[0], form_label=" or ".join(_registrar_name(f) for f in forms), identifiers=[company.get("cin")],
        known_as=[company.get("company_name")], saved=kept, obligation=obligation, due_date=(kept or {}).get("due_date"), reference=(kept or {}).get("srn"),
        filed_on=(kept or {}).get("filed_date"), figures=[], notes=[], prepares=False, approves=False, company_id=company_id, company_name=company.get("company_name"),
        cin=company.get("cin"), form_choices=forms, financial_year=financial_year, period_label=f"FY {financial_year}")
    return {**row, "forms": forms}


def _registrar_name(form: str) -> str:
    return {"LLP-11": "LLP Form 11", "LLP-8": "LLP Form 8"}.get(form, form)


def mca_forms(db, current_user: dict, financial_year: str, **asked: Any) -> dict:
    rows, about = mca_rows(db, current_user, financial_year)
    return _page(rows, **asked, **about)


# ── a pasted list of reference numbers ────────────────────────────────────────────────────────────────────────────────────────────────

def references(rows: list[dict], text: str) -> dict:
    """What each pasted line would record, for the rows of one page. Reads and answers: nothing is recorded."""
    known = {f for r in rows for f in r["forms"]} | set(GST_FORMS) | {n for n, _k, _t in GST_FORMS.values()} | set(STATEMENTS)
    known |= {f for forms in YEARLY_FORMS.values() for f in forms}
    known |= {vocabulary.statement_form(about, fy_label=fy) for about, _kind, _built in STATEMENTS.values() for fy in ("2025-26", "2026-27")}
    return desk.read_references(text, rows, known)
