"""A client's statements for every year of its books, as PDF and Excel files (POST-A-205, slice 6).

The books export is data for another product; this is what a person opens. Each file is the live report's own (`report_export_service`), read once and drawn twice, so a
PDF, its Excel copy and the screen cannot differ. A year still running is made up to today and its file says so by its own dates.

A REPORT THAT IS REFUSED IS NAMED AND THE REST GO ON: a Day Book past the size a PDF can be laid out in is given as Excel alone, and a statement that does not foot is
not printed (that is the report's own rule) and is said here with its reason.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_fy_label, ist_today
from domain.reporting import export_builders as B
from domain.reporting.export_document import ExportRefused
from services import report_export_service as reports
from services.compliance_obligation_service import is_companies_act_company
from services.export_parts import Parts

_logger = logging.getLogger("caflow.data_export")

_NAMES = {B.TRIAL_BALANCE: "Trial balance", B.PROFIT_LOSS: "Profit and loss", B.BALANCE_SHEET: "Balance sheet", B.CASH_FLOW: "Cash flow", B.DAY_BOOK: "Day book",
          B.SCHEDULE_III: "Schedule III statements", B.AR_AGEING: "Customers' unpaid bills", B.AP_AGEING: "Suppliers' unpaid bills"}
_BOTH = (reports.PDF, reports.XLSX)


def years_of(db, firm_id: str, client_id: str) -> list[str]:
    """Every financial year from the first posted entry to the last, none past the year running now."""
    def ends(newest_first: bool) -> Optional[str]:
        rows = (privileged_for(db).table("journal_entries").select("entry_date").eq("firm_id", firm_id).eq("client_id", client_id).eq("is_posted", True)
                .is_("deleted_at", "null").order("entry_date", desc=newest_first).limit(1).execute().data) or []
        return str(rows[0]["entry_date"])[:10] if rows else None
    first, last = ends(False), ends(True)
    if not first or not last:
        return []
    start, stop = date.fromisoformat(first), min(date.fromisoformat(last), ist_today())
    first_year = start.year if start.month >= 4 else start.year - 1
    last_year = stop.year if stop.month >= 4 else stop.year - 1
    return [ist_fy_label(date(y, 4, 1)) for y in range(first_year, last_year + 1)]


def _asks(year: str, company: bool) -> list[tuple[str, dict]]:
    start, end = fy_bounds(year)
    end = min(end, ist_today().isoformat())
    span, at = {"start_date": start, "end_date": end}, {"as_of_date": end}
    return [(B.TRIAL_BALANCE, at), (B.PROFIT_LOSS, span), (B.BALANCE_SHEET, at), (B.CASH_FLOW, span), (B.DAY_BOOK, span), *([(B.SCHEDULE_III, span)] if company else [])]


def add_statements(parts: Parts, db, firm_id: str, client: dict, folder: str) -> dict:
    """Every year's statements in a folder of its own, and what is unpaid today. What was written, and what could not be made and why."""
    from domain.reporting import ReportingService, SupabaseLedgerSource
    client_id = str(client["id"])
    years = years_of(db, firm_id, client_id)
    if not years:
        return {"files": 0, "problems": [], "nothing": "Nothing is posted in this client's books."}
    svc = ReportingService(SupabaseLedgerSource(db, None))
    company = is_companies_act_company(client.get("entity_type"))
    wanted = [(f"{year}/", report, params) for year in years for report, params in _asks(year, company)]
    wanted += [("", B.AR_AGEING, {"as_of": ist_today().isoformat()}), ("", B.AP_AGEING, {"as_of": ist_today().isoformat()})]
    written, problems = 0, []
    for where, report, params in wanted:
        called = f"{_NAMES[report]} {where.rstrip('/')}".strip()
        try:
            files = _made(report, svc=svc, db=db, firm_id=firm_id, client_id=client_id, params=params)
        except ExportRefused as e:
            problems.append(f"{called}: {e}")
            continue
        except Exception:                                    # noqa: BLE001 — named in the summary, and the other statements still go
            _logger.exception("statements export: a report could not be made")
            problems.append(f"{called}: it could not be made. It has been logged.")
            continue
        for ending, content in files:
            parts.add(f"{folder}{where}{_NAMES[report]}.{ending}", content)
            written += 1
    return {"files": written, "problems": problems}


def _made(report: str, *, svc, db, firm_id: str, client_id: str, params: dict) -> list[tuple[str, bytes]]:
    try:
        made = reports.export_for_schedule(report, _BOTH, svc=svc, db=db, firm_id=firm_id, client_id=client_id, params=params)
    except ExportRefused:
        if report != B.DAY_BOOK:
            raise
        return [(reports.XLSX, reports.export_report(report, reports.XLSX, svc=svc, db=db, firm_id=firm_id, client_id=client_id, params=params).content)]
    return [(fmt, out.content) for fmt, out in zip(_BOTH, made, strict=True)]
