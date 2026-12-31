"""CGST Rule 43 — the capital-goods common-credit working for one tax period.

WHAT IT ANSWERS

    Te: the amount a client making both taxable and exempt supplies must add
    back to output tax this month, because one-sixtieth of the credit on each
    common capital good is attributable to the exempt part of the turnover.

    The statutory arithmetic is `domain/gst/rule_43.py` and nothing here
    duplicates it. This module's whole job is to fetch the two inputs the rule
    needs and hand them over:

      * the client's CAPITAL GOODS, from `fixed_assets` — its tax split
        (migration 343), whether the credit was taken (`itc_eligible`, 343)
        and which of Rule 43(1)'s three uses it is put to (`rule_43_use`,
        migration 372);
      * E and F, from `gst_return_service.outward_turnover`, which reads the
        same documents through the same computer that builds GSTR-3B Table
        3.1. A Rule 43 working and the return it belongs to cannot disagree
        about what was supplied.

WHAT IT DOES NOT DO: post anything, and declare anything.

    Giving credit back is a real movement — a credit to GST Input — and this
    codebase has one posting kernel. So the CA raises the journal and then
    classifies it through `itc_register_service.record_reversal` with
    reason_code 'rule_43', which is a ground that register has always
    accepted and that nothing could previously produce a figure for. That is
    what puts it in GSTR-3B Table 4(B)(1).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This computes a working. It
    # writes nothing, posts nothing and files nothing.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from core.db_paging import fetch_all
from domain.gst import rule_43
from services import fixed_asset_gst_uses, gst_exempt_turnover_service

_logger = logging.getLogger("caflow.gst.rule_43")

class Rule43Error(Exception):
    """The working cannot be built at all."""


def _period_start(period: str) -> date:
    """'MMYYYY' → the first day of that month.

    The same 'MMYYYY' spelling every GST endpoint in this codebase uses. Rule
    43 counts its sixty instalments from the month of the invoice, so the
    first of the month is what the count is taken against — see
    `domain.gst.rule_43.period_index`.
    """
    if len(period) != 6 or not period.isdigit():
        raise Rule43Error("period must be MMYYYY")
    mm, yyyy = int(period[:2]), int(period[2:])
    if not 1 <= mm <= 12:
        raise Rule43Error("period month must be 01-12")
    return date(yyyy, mm, 1)


def _capital_goods(db, firm_id: str, client_id: str) -> list:
    """Every live asset of the client, oldest first.

    EVERY asset, not only the ones marked common. An asset outside its five
    years, one used exclusively for taxable supplies and one nobody has
    classified are three different answers, and the CA needs to see all three
    — an asset silently absent from a working reads as an asset with nothing
    to reverse.
    """
    # The projection is a LITERAL, not a constant: tests/_backend_query_parser
    # reads `.select("…")` with ast and cannot follow a name, so a constant
    # here would put this query in the unreadable budget and stop
    # test_backend_columns_exist_pg from checking `rule_43_use` — the newest
    # column in the query and the one most worth checking — against the real
    # schema. `id` is in it because fetch_all keysets on it: a paged query
    # whose select omits its cursor column works perfectly until the
    # thousandth row and then cannot advance.
    rows = fetch_all(
        lambda: (db.table("fixed_assets")
                 .select("id, asset_name, asset_code, purchase_date, "
                         "igst_paise, cgst_paise, sgst_paise, itc_eligible, "
                         "rule_43_use, disposal_date, component_of, carved_out, created_at")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .is_("deleted_at", "null")),
        label="rule_43.fixed_assets")
    changes = fixed_asset_gst_uses.of_client(db, firm_id, client_id, rows)
    goods = []
    for r in rows:
        raw = r.get("purchase_date")
        try:
            inv = date.fromisoformat(str(raw)[:10]) if raw else None
        except ValueError:
            # purchase_date is a DATE column; unreadable text is passed on as no invoice date, which rule_43 names as a gap for that asset.
            inv = None
        goods.append(rule_43.CapitalGood(
            asset_id=str(r.get("id")),
            asset_name=str(r.get("asset_name") or r.get("asset_code") or r.get("id")),
            invoice_date=inv,
            igst_paise=int(r.get("igst_paise") or 0),
            cgst_paise=int(r.get("cgst_paise") or 0),
            sgst_paise=int(r.get("sgst_paise") or 0),
            itc_eligible=r.get("itc_eligible"),
            use=r.get("rule_43_use"),
            changes=changes.get(str(r.get("id")), ()),
            disposed_on=date.fromisoformat(str(r["disposal_date"])[:10]) if r.get("disposal_date") else None,
        ))
    # Oldest first, so a reader sees the instalments running out in order.
    # `fetch_all` imposes its own ORDER BY id, so any ordering the caller wants
    # is applied to the rows it got BACK — never inside the paged query. The
    # key is coalesced because `purchase_date` is nullable and comparing None
    # to a date raises TypeError in Python where Postgres sorted it happily.
    goods.sort(key=lambda g: (g.invoice_date or date.min, g.asset_name))
    return goods


#: Said beside the two readings for a quarterly filer (POST-A-726 point 9). No source searched settles which applies.
QUARTERLY_FILER_OPEN = (
    "This registration files GSTR-3B quarterly. Rule 43 adds Te to the output tax of each tax period, counts the credit in "
    "sixtieths of a month's life, and takes E and F for the tax period; no source read settles whether a quarterly filer works the "
    "exempt fraction month by month or over the quarter. Both are shown for the quarter's three months, and neither is chosen: "
    "declare the one you adopt.")


def _add_heads(total: dict, part: dict) -> dict:
    return {h: int(total.get(h, 0)) + int(part.get(h, 0)) for h in set(total) | set(part)}


def _quarterly_readings(db, firm_id: str, client_id: str, period: str, goods: list) -> Optional[dict]:
    """For a quarterly filer, the quarter's Te both ways (POST-A-726 point 9), or None for a monthly filer.

    `month_by_month`: each month's Te on that month's own E and F, summed over the quarter. `quarter_fraction`: each month's Te
    on the quarter's E and F, summed. Each month keeps its own sixtieth (Rule 43(1)(c)), so the two differ only in the fraction.
    A reading that refuses for any month (no turnover in it, for one) is refused whole and says which month."""
    from fastapi import HTTPException
    from domain.gst import return_period
    from domain.gst.registrations import QUARTERLY
    from services.client_gst_registration_service import resolve
    try:
        registration = resolve(db, firm_id, client_id, None)
    except HTTPException:
        # No registration the client holds can be read: nothing says it files quarterly, so no second reading is offered.
        return None
    if registration.filing_frequency != QUARTERLY:
        return None
    window = return_period.resolve(period, QUARTERLY)
    q = gst_exempt_turnover_service.turnover(db, firm_id, client_id, window.key, QUARTERLY)
    quarter_turnover = rule_43.Turnover(exempt_paise=int(q["exempt_paise"]), total_paise=int(q["total_paise"]))
    readings: dict[str, dict[str, Any]] = {"month_by_month": {"te_paise": {}, "refusal": None}, "quarter_fraction": {"te_paise": {}, "refusal": None}}
    for month in window.months:
        start = _period_start(month)
        book = gst_exempt_turnover_service.turnover(db, firm_id, client_id, month)
        own = rule_43.Turnover(exempt_paise=int(book["exempt_paise"]), total_paise=int(book["total_paise"]))
        for key, turnover in (("month_by_month", own), ("quarter_fraction", quarter_turnover)):
            reading = readings[key]
            if reading["refusal"]:
                continue
            result = rule_43.compute(goods, period=month, period_start=start, turnover=turnover)
            if result.refused:
                reading["refusal"] = f"{month[:2]}/{month[2:]}: {result.refusal}"
                continue
            reading["te_paise"] = _add_heads(reading["te_paise"], result.te_paise)
    # Tie turns on no turnover, so it is the same whichever fraction is adopted (POST-B-111).
    tie: dict[str, int] = {}
    for month in window.months:
        tie = _add_heads(tie, rule_43.compute(goods, period=month, period_start=_period_start(month), turnover=None).tie_paise)
    for reading in readings.values():
        reading["te_total_paise"] = None if reading["refusal"] else sum(reading["te_paise"].values())
        if reading["refusal"]:
            reading["te_paise"] = None
    return {"quarter": window.label, "months": list(window.months),
            "quarter_exempt_paise": quarter_turnover.exempt_paise, "quarter_total_paise": quarter_turnover.total_paise,
            "tie_paise": tie, "tie_total_paise": sum(tie.values()), **readings, "note": QUARTERLY_FILER_OPEN}


def for_period(db, firm_id: str, client_id: str, period: str,
               *, turnover: Optional[dict] = None) -> dict:
    """The Rule 43 working for one tax period.

    `turnover` overrides the computed E and F, and exists for the proviso to
    Rule 43(1)(g): where the turnover of a period is nil or not available, E
    and F are taken from "the last tax period for which the details of such
    turnover are available". Those are a DIFFERENT period's figures and are
    never substituted automatically — the engine refuses and says so, and a CA
    who has looked the earlier period up passes them here deliberately.
    """
    period_start = _period_start(period)

    if turnover is not None:
        t = rule_43.Turnover(
            exempt_paise=int(turnover.get("exempt_paise") or 0),
            total_paise=int(turnover.get("total_paise") or 0))
        turnover_source = "supplied by the caller"
        breakdown = None
        turnover_caveats: list = []
    else:
        # NO FILING FREQUENCY, DELIBERATELY, AND THIS IS AN OPEN QUESTION
        # RATHER THAN AN OVERSIGHT (GST-11). `outward_turnover` can now read a
        # QRMP quarter, and Rule 43(1)(c) reverses Tm = Tc ÷ 60 per TAX PERIOD
        # — whether a quarterly filer's tax period for that fraction is the
        # quarter or still each month was not confirmable here, and reading it
        # as a quarter would silently triple E and F against a one-sixtieth
        # that did not move. So this stays the month it has always been, and
        # `rule_43.compute` keeps its own `period` semantics; a quarterly
        # filer is shown both readings beside it (`_quarterly_readings`,
        # POST-A-726 point 9), with neither chosen.
        book = gst_exempt_turnover_service.turnover(db, firm_id, client_id, period)
        t = rule_43.Turnover(exempt_paise=int(book["exempt_paise"]),
                             total_paise=int(book["total_paise"]))
        turnover_source = "this period's posted outward supplies"
        breakdown = book["breakdown"]
        turnover_caveats = list(book.get("caveats") or [])

    goods = _capital_goods(db, firm_id, client_id)
    result = rule_43.compute(
        goods,
        period=period, period_start=period_start, turnover=t)

    out = result.to_dict()
    # A caveat about how E and F were MEASURED belongs on the answer they
    # produced, not in a log nobody reads.
    out["caveats"] = list(out["caveats"]) + turnover_caveats
    out["turnover_source"] = turnover_source
    out["turnover_breakdown"] = breakdown
    # WHAT TO DO WITH THE ANSWER. A figure with no route onto a return is the
    # defect this finding is about, so the working says which one it takes.
    out["how_to_declare"] = (
        "Rule 43(1)(h) adds Te to the output tax liability, and the proviso to 43(1)(c) adds Tie in the period an asset comes into common use. In this product "
        "that is a manual journal crediting GST Input, registered through the "
        "ITC reversal register with ground 'rule_43', a permanent reversal, so "
        "GSTR-3B Table 4(B)(1). \"Prepare the reversal\" drafts both, and nothing "
        "is posted until you check the entry and post it. The credit such an asset claims is not in the return built here: add it in Table 4(A)(5), "
        "and take it out of the asset's cost if the cost includes it."
    )
    out["ca_review_required"] = True
    # A quarterly filer is shown both readings of the tax period, with neither chosen (POST-A-726 point 9). Only on the books'
    # own turnover: E and F a caller supplied are already the caller's choice of period.
    out["quarterly_filer"] = (_quarterly_readings(db, firm_id, client_id, period, goods)
                              if turnover is None else None)
    return out
