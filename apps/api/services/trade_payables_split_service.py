"""The two parts of Trade payables, put on the statements that print the caption (POST-A-595).

`domain/reporting/trade_payables_split` holds the rule and `public.trade_payables_by_supplier_class` (migration 867) the sums. This asks
the one for the days a statement covers, on the privileged client and only after the route has asked whether the caller may see the client,
and writes the answer onto the statement: the Schedule III report (`on_schedule_iii`) and the year-end statements (`on_year_end`).

A statement is not withheld because its split could not be read. The caption is the ledger's and stands; the parts are absent and a
sentence says why, which is also what happens where a supplier's class is not recorded.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from core import db_provider
from domain.reporting import trade_payables_split as split
from domain.reporting.schedule_iii import round_to_unit

_logger = logging.getLogger("caflow.reporting.trade_payables_split")

#: No service database (mock mode, local development): the statement keeps its one figure and claims nothing about its parts.
_NO_DATABASE = object()


def _owed(firm_id: str, client_id: str, days: list[str]) -> Any:
    db = db_provider.service_db_or_none()
    if db is None:
        return _NO_DATABASE
    try:
        out = getattr(db.rpc("trade_payables_by_supplier_class", {"p_firm": firm_id, "p_client": client_id, "p_dates": days}).execute(),
                      "data", None)
        if not isinstance(out, dict) or any(d not in out for d in days):
            raise ValueError(f"trade_payables_by_supplier_class returned {type(out).__name__}, not a sum for each day asked for")
        return out
    except Exception as exc:  # noqa: BLE001 - the statement stands without its split, which says it could not be read
        _logger.error("trade_payables_split.read_failed (firm=%s client=%s days=%s): %s", firm_id, client_id, days, exc, exc_info=exc)
        return {d: None for d in days}


def _words(day: str) -> str:
    return date.fromisoformat(day).strftime("%d %B %Y").lstrip("0")


def _both_years(owed: dict, end: str, caption: int, prior_end: Optional[str], prior_caption: Optional[int]):
    """((A), (B)) for the year and for the one before it, or None for a year the statement has no column for, and the sentences."""
    msme, others, notes = split.parts(caption, owed[end], _words(end))
    before = None
    if prior_end is not None and prior_caption is not None:
        was_msme, was_others, was_notes = split.parts(prior_caption, owed[prior_end], _words(prior_end))
        before = (was_msme, was_others)
        notes += [n for n in was_notes if n not in notes]
        if msme or was_msme:
            notes.append(split.CLASS_IS_TODAYS)
    return (msme, others), before, notes


def on_schedule_iii(doc: dict, firm_id: str, client_id: Optional[str]) -> dict:
    """The Schedule III report with `parts` and `parts_notes` on its Trade payables line. One client's only: the all-clients view adds
    unrelated businesses together and is nobody's balance sheet."""
    end = str((doc.get("period") or {}).get("fy_end") or "")[:10]
    line = next((ln for sec in (doc.get("balance_sheet") or {}).get("equity_and_liabilities") or []
                 for ln in sec.get("lines") or [] if ln.get("label") == split.CAPTION or ln.get("code") == "trade_payables"), None)
    if not client_id or not end or line is None:
        return doc
    comp = doc.get("comparatives") or {}
    prior_end = str((comp.get("period") or {}).get("fy_end") or "")[:10] if comp.get("present") else None
    owed = _owed(firm_id, client_id, [end] + ([prior_end] if prior_end else []))
    if owed is _NO_DATABASE:
        return doc
    now, before, notes = _both_years(owed, end, int(line["paise"]), prior_end or None, line.get("prior_paise"))
    line["parts"] = [{"label": label, "paise": now[i], "prior_paise": before[i] if before else None}
                     for i, label in enumerate((split.LABEL_MSME, split.LABEL_OTHERS))]
    line["parts_notes"] = notes
    return doc


def _rounded(both: Optional[tuple], caption_paise: Optional[int], unit: Optional[str]) -> Optional[dict]:
    """(A) rounded to the statement's unit and (B) the rest of the ROUNDED caption, so the printed parts add up to the printed figure
    (General Instructions para 4: one unit, used uniformly)."""
    if both is None or caption_paise is None or unit is None:
        return None
    if both[0] is None:
        return {"msme": None, "others": None}
    msme = round_to_unit(both[0], unit)
    return {"msme": msme, "others": round_to_unit(caption_paise, unit) - msme}


def on_year_end(statements: dict, firm_id: str, client_id: str) -> dict:
    """The year-end statements with `trade_payables_split` beside the lines, in paise and in the unit they are printed in."""
    def caption(of: Optional[dict]) -> Optional[int]:
        lines = ((of or {}).get("balance_sheet") or {}).get("equity_and_liabilities")
        return int(lines.get("trade_payables") or 0) if isinstance(lines, dict) else None

    end, comp = str(statements.get("fy_end") or "")[:10], statements.get("comparatives") or None
    held = caption(statements)
    if not end or held is None:
        return statements
    prior_end = str(comp.get("fy_end") or "")[:10] if comp else None
    owed = _owed(firm_id, client_id, [end] + ([prior_end] if prior_end else []))
    if owed is _NO_DATABASE:
        return statements
    was = caption(comp)
    now, before, notes = _both_years(owed, end, held, prior_end or None, was)
    unit = (statements.get("rounding") or {}).get("unit")
    return {**statements, "trade_payables_split": {
        "labels": [split.LABEL_MSME, split.LABEL_OTHERS],
        "current": {"msme_paise": now[0], "others_paise": now[1]},
        "comparative": {"msme_paise": before[0], "others_paise": before[1]} if before else None,
        "rounded": {"current": _rounded(now, held, unit), "comparative": _rounded(before, was, unit)},
        "notes": notes,
    }}
