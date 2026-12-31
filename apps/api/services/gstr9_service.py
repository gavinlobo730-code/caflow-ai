"""The annual return's inputs (GST-10).

`domain/gst/gstr9_builder.py` is the rule; this fetches what it needs and
nothing else. CGST Act s.44 with Rule 80(1): the annual return consolidates the
year's own monthly returns, so what is read here is TWENTY-FOUR header rows and
their stored payloads — never a year of transactions. (CLAUDE.md, "Reporting
performance": what crosses the wire is proportional to the ANSWER.)

Nothing is posted, nothing is filed, nothing is transmitted.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.ist_clock import ist_date_of, ist_today
from domain.gst import gstr9_builder as g9
from domain.gst import gstr9_inward, gstr9_outward, return_period
from domain.gst.registrations import QUARTERLY, Registration
from services import (client_gst_registration_service, gst_2b_reconciliation_service, gst_exception_service, gst_registration_scope, gstr1a_service,
                      gstr9_inward_service, gstr9c_service)
from services.gst_return_service import gstr9_fy_periods

_logger = logging.getLogger("caflow.gstr9")


# Both readers below name their table as a LITERAL rather than taking it as a
# parameter: the column scan resolves neither a dynamic table nor a computed
# column, so one shared reader would make every filter in it invisible.


def _gstr1_rows(db, firm_id: str, client_id: str, gstin: str) -> list[dict]:
    return fetch_all(
        lambda: db.table("gstr1_returns").select(
            "id, period, status, return_type, gstin, payload_json, arn, submitted_at, "
            "total_taxable_paise, total_igst_paise, total_cgst_paise, "
            "total_sgst_paise, total_cess_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("gstin", gstin),
        key="id", label="gstr9.gstr1_returns")


def _gstr3b_rows(db, firm_id: str, client_id: str, gstin: str) -> list[dict]:
    return fetch_all(
        lambda: db.table("gstr3b_returns").select(
            "id, period, status, gstin, payload_json, summary_json, tax_liability_paise, "
            "itc_claimed_paise, net_tax_paise, cash_payable_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("gstin", gstin),
        key="id", label="gstr9.gstr3b_returns")


def _reversals(db, firm_id: str, client_id: str,
               periods: list[str]) -> list[g9.Reversal]:
    """The year's ITC reversals, per statutory GROUND.

    `itc_reversal_register` (migrations 285 and 362) is the only place the
    ground is recorded. GSTR-3B's own Table 4(B) cannot answer Table 7: it has
    two boxes, permanent and reclaimable, and Rules 38, 42, 43 and s.17(5)
    share one.

    THE YEAR IS SELECTED BY `period`, NOT BY A DATE, and that is the rule
    rather than a workaround for a column the table happens not to have. The
    register carries no reversal date at all — migration 285 gives it `period`,
    "MMYYYY of the GSTR-3B this row is declared in", which is exactly what
    Table 7 asks for: s.44 with Rule 80(1) consolidates the returns FURNISHED
    for the year, so a reversal declared in March 2026's GSTR-3B belongs to FY
    2025-26 whichever day the CA posted the journal.

    `.in_(periods)` and never a range: the period is TEXT in MMYYYY, so a
    `gte`/`lte` on it compares strings — '042025' is greater than '032026',
    which would drop the first nine months of every year and keep three that
    belong to the next one.
    """
    rows = fetch_all(
        lambda: db.table("itc_reversal_register").select(
            "id, period, reason_code, igst_paise, cgst_paise, sgst_paise, "
            "cess_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .in_("period", list(periods)),
        key="id", label="gstr9.itc_reversal_register")
    return [
        g9.Reversal(
            reason_code=str(r.get("reason_code") or "other"),
            igst_paise=int(r.get("igst_paise") or 0),
            cgst_paise=int(r.get("cgst_paise") or 0),
            sgst_paise=int(r.get("sgst_paise") or 0),
            cess_paise=int(r.get("cess_paise") or 0))
        for r in rows
    ]


def _note_links(db, firm_id: str, client_id: str, financial_year: str) -> gstr9_outward.NoteLinks:
    """The credit and debit notes whose own invoice is of an earlier year than the note, and those that name none (POST-A-897).

    A GSTR-1 does not say which invoice a note corrects, and the year of the SUPPLY decides whether a note is in this year's Tables 4 and 5, in another
    year's Tables 10 and 11, or in neither. Asked of the database as that question, so what comes back is the few notes that cross a year end and never a
    year of notes. Each of the two reads names its table, for the reason given above."""
    start = int(financial_year[:4])
    supply_year: dict[gstr9_outward.NoteKey, str] = {}
    unlinked: set[gstr9_outward.NoteKey] = set()
    #: (the days the note is dated in, the day its invoice has to be before)
    for first, last, before in ((f"{start}-04-01", f"{start + 1}-03-31", f"{start}-04-01"),
                                (f"{start + 1}-04-01", f"{start + 1}-11-30", f"{start + 1}-04-01")):
        credit = fetch_all(
            lambda first=first, last=last, before=before: db.table("credit_notes").select(
                "id, credit_note_no, credit_note_date, client_sales_invoices!inner(invoice_date)")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued")
            .gte("credit_note_date", first).lte("credit_note_date", last).lt("client_sales_invoices.invoice_date", before),
            key="id", label="gstr9.credit_notes_of_an_earlier_supply")
        debit = fetch_all(
            lambda first=first, last=last, before=before: db.table("sales_debit_notes").select(
                "id, debit_note_no, debit_note_date, client_sales_invoices!inner(invoice_date)")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued")
            .gte("debit_note_date", first).lte("debit_note_date", last).lt("client_sales_invoices.invoice_date", before),
            key="id", label="gstr9.sales_debit_notes_of_an_earlier_supply")
        credit_unlinked = fetch_all(
            lambda first=first, last=last: db.table("credit_notes").select("id, credit_note_no, credit_note_date")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued").is_("sales_invoice_id", "null")
            .gte("credit_note_date", first).lte("credit_note_date", last),
            key="id", label="gstr9.credit_notes_with_no_invoice")
        debit_unlinked = fetch_all(
            lambda first=first, last=last: db.table("sales_debit_notes").select("id, debit_note_no, debit_note_date")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued").is_("sales_invoice_id", "null")
            .gte("debit_note_date", first).lte("debit_note_date", last),
            key="id", label="gstr9.sales_debit_notes_with_no_invoice")
        for is_credit, rows in ((True, credit), (False, debit)):
            for r in rows:
                year = gstr9_outward.fy_of(ist_date_of((r.get("client_sales_invoices") or {}).get("invoice_date")))
                if year:
                    supply_year[_note_key(is_credit, r)] = year
        unlinked |= {_note_key(True, r) for r in credit_unlinked} | {_note_key(False, r) for r in debit_unlinked}
    return gstr9_outward.NoteLinks(supply_year=supply_year, unlinked=frozenset(unlinked))


def _note_key(is_credit: bool, row: dict) -> gstr9_outward.NoteKey:
    word = "credit" if is_credit else "debit"
    return gstr9_outward.note_key(is_credit, row.get(f"{word}_note_no"), row.get(f"{word}_note_date"))


def _registration(db, firm_id: str, client_id: str, gstin: str) -> Optional[Registration]:
    return next((r for r in client_gst_registration_service.held(db, firm_id, client_id) if r.gstin == gstin), None)


def _not_due(registration: Optional[Registration], period: str, held: set[str]) -> Optional[str]:
    """Why no return of its own is owed for a month, or None where one is.

    A quarterly filer files one GSTR-1 and one GSTR-3B for the quarter, kept here under its FIRST month (`return_period.resolve`), so the second and third
    months are in it. Until 26-12-2026 they were called outstanding, and a quarterly filer's annual return could never be complete. A month that HAS a
    return of its own was filed monthly, before the registration moved to quarters."""
    if registration is None:
        return None
    month = f"{period[2:]}-{period[:2]}"
    began, ended = str(registration.effective_from or "")[:7], str(registration.effective_to or "")[:7]
    if began and month < began:
        return "before the registration began"
    if ended and month > ended:
        return "after the registration ended"
    if registration.filing_frequency == QUARTERLY and period not in held:
        key = return_period.resolve(period, QUARTERLY).key
        if key != period:
            return f"in the quarter's return ({key})"
    return None


def _later_returns(db, firm_id: str, client_id: str, financial_year: str, rows: dict[str, dict],
                   registration: Optional[Registration]) -> list[g9.LaterReturn]:
    """The next year's GSTR-1s that Tables 10 and 11 read, with the day each was filed where that is in doubt.

    A return recorded here by 30 November was filed by it. Only one recorded later has to be asked about, so the usual year reads no filing at all."""
    limit = g9._limit(financial_year)
    out = []
    for period in gstr9_outward.part_v_periods(financial_year):
        row = rows.get(period) or {}
        if _not_due(registration, period, set(rows)):
            continue
        recorded = ist_date_of(row.get("submitted_at")) if row.get("status") == "submitted" else None
        filed_on = None
        in_doubt = recorded is not None and recorded > limit
        if in_doubt:
            filed_on = ist_date_of(gst_exception_service.filed_on(db, firm_id, client_id, period, row.get("arn")))
        out.append(g9.LaterReturn(period=period, status=row.get("status"), payload=row.get("payload_json") or None, filed_on=filed_on,
                                  day_not_known=in_doubt and filed_on is None))
    return out


def _year_of_2b(db, firm_id: str, client_id: str, *, gstin: str, financial_year: str, periods: list[str]) -> Optional[g9.YearOf2B]:
    """Table 8A's twelve headers, never a year of documents (POST-A-063). None where the portal does not use GSTR-2B for the year.

    A month in which the registration was not yet in force, or no longer was, has no GSTR-2B to be missing."""
    if financial_year < g9.TWO_B_FROM_FY:
        return None
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin) as registration:
        held = gst_2b_reconciliation_service.table_3_by_period(db, firm_id=firm_id, client_id=client_id, periods=periods)
    began = str(getattr(registration, "effective_from", None) or "")[:7]
    ended = str(getattr(registration, "effective_to", None) or "")[:7]
    live = [p for p in periods if (not began or f"{p[2:]}-{p[:2]}" >= began) and (not ended or f"{p[2:]}-{p[:2]}" <= ended)]
    rows = [held[p] for p in live if p in held]
    heads = ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise")
    return g9.YearOf2B(
        credit={h: sum(int(r.get(f"credit_{h}") or 0) for r in rows) for h in heads},
        credit_notes={h: sum(int(r.get(f"credit_note_{h}") or 0) for r in rows) for h in heads},
        documents_left_out=sum(int(r.get("credit_documents_left_out") or 0) for r in rows),
        months_missing=tuple(p for p in live if p not in held))


def _fee_on_the_day(db, firm_id: str, client_id: str, gstin: str, financial_year: str) -> g9.FeeOnADay:
    """Table 19's payable fee for the day this return was furnished or, not yet furnished, for today. The turnover in the State, which
    caps it, is the one stated on the annual reconciliation (POST-A-600). A GSTR-9C furnished later runs its own fee, on its Table 17."""
    furnished = gstr9c_service.gstr9_furnished_on(db, firm_id, client_id, gstin, financial_year)
    on = furnished or ist_today()
    stated = gstr9c_service.get_reconciliation(db, firm_id, client_id, gstin, financial_year) or {}
    fee, said = gstr9c_service.annual_fee(db, firm_id, client_id, gstin, financial_year, on,
                                          turnover_in_state_paise=stated.get("turnover_in_state_paise"), gstr9c_required=False)
    return g9.FeeOnADay(on=on, furnished=furnished is not None, fee=fee, said=tuple(said))


def build(db, firm_id: str, client_id: str, *, financial_year: str,
          gstin: str, inputs: Optional[g9.AnnualInputs] = None) -> dict:
    """The annual return's working for one registration and one year.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    try:
        periods = gstr9_fy_periods(financial_year)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    in_fy = set(periods)
    # Every GSTR-1 of the registration: the year's own twelve, and the next year's months that Tables 10 and 11 read.
    all_g1 = {str(r.get("period")): r for r in _gstr1_rows(db, firm_id, client_id, gstin)
              if (r.get("return_type") or "gstr1") == "gstr1"}
    # A month's GSTR-1 as its filed GSTR-1A leaves it (POST-B-097): the annual return consolidates what the portal holds, which is the two together.
    for p, said in gstr1a_service.amended_payloads(db, firm_id, client_id, gstin).items():
        if p in all_g1 and all_g1[p].get("payload_json"):
            all_g1[p] = {**all_g1[p], "payload_json": said}
    g1 = {p: r for p, r in all_g1.items() if p in in_fy}
    g3 = {str(r.get("period")): r for r in _gstr3b_rows(db, firm_id, client_id, gstin)
          if str(r.get("period")) in in_fy}

    registration = _registration(db, firm_id, client_id, gstin)
    months = [
        g9.MonthlyReturn(
            period=p,
            gstr1_status=(g1.get(p) or {}).get("status"),
            gstr3b_status=(g3.get(p) or {}).get("status"),
            gstr1_payload=(g1.get(p) or {}).get("payload_json") or None,
            gstr3b_row=g3.get(p),
            not_due=_not_due(registration, p, set(g1) | set(g3)))
        for p in periods
    ]

    out = g9.build_gstr9(
        financial_year=financial_year, gstin=gstin, months=months,
        reversals=_reversals(db, firm_id, client_id, periods),
        two_b=_year_of_2b(db, firm_id, client_id, gstin=gstin, financial_year=financial_year, periods=periods),
        inputs=inputs, late_fee=_fee_on_the_day(db, firm_id, client_id, gstin, financial_year),
        later=_later_returns(db, firm_id, client_id, financial_year, all_g1, registration),
        note_links=_note_links(db, firm_id, client_id, financial_year),
        quarterly=registration is not None and registration.filing_frequency == QUARTERLY).as_dict()
    part_vi = gstr9_inward_service.part_vi(db, firm_id, client_id, financial_year=financial_year, gstin=gstin,
                                           stated=(inputs.demands_and_refunds if inputs else None) or {})
    out["tables"].update(part_vi.tables)
    out["hsn_inward"], out["part_vi_notes"] = part_vi.hsn, part_vi.notes
    out["gaps"] = [*out["gaps"], *part_vi.gaps]
    out["source"] = ("consolidated from this client's own filed GSTR-1 and "
                     "GSTR-3B for the year, the next year's GSTR-1s up to "
                     "October for Tables 10 and 11, the ITC reversal register, "
                     "and the year's bills and challans for Tables 16 and 18")
    return out


# ── The CA's annual figures (POST-A-630) ─────────────────────────────────────────────────────────────────────────────
#
# The figures the year's monthly returns do not carry and the builder names as gaps until they are stated: Table 6B's split
# into inputs, capital goods and input services; 8C, this year's credit availed in the next year; and from FY 2024-25 (the form
# of Notification 13/2025-Central Tax) 6A1, the preceding year's credit availed in this year, and 8H1, IGST on this year's
# imports availed in the next year; the parts of 6C and 6D by use, in a year with reverse-charge credit (POST-B-103); and Table 19's late
# fee paid (POST-B-110). They are the CA's, kept on the year's GSTR-9 draft (its summary, `ca_figures`), and the
# working reads them back from there when none are sent, so a figure typed once is not lost on the next visit.
FIGURE_KEYS = ("itc_inputs", "itc_capital_goods", "itc_input_services", "itc_availed_next_fy", "itc_of_preceding_fy",
               "igst_imports_availed_next_fy", "rcm_unregistered_inputs", "rcm_unregistered_capital_goods", "rcm_unregistered_input_services",
               "rcm_registered_inputs", "rcm_registered_capital_goods", "rcm_registered_input_services", "late_fee_paid",
               "itc_reversed_next_fy", "itc_of_year_availed_next_fy", "differential_tax_paid")
HEAD_KEYS = ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise")
#: Table 15's figures (POST-B-098), which the working reads together. A demand is stated under three more heads than a tax is.
TABLE_15_KEYS = tuple(k for k, _code, _label in gstr9_inward.FIGURES_15)


def heads_of(key: str) -> tuple[str, ...]:
    return (*HEAD_KEYS, *gstr9_inward.DEMAND_ONLY) if key in gstr9_inward.DEMAND_KEYS else HEAD_KEYS


def inputs_from(figures: Optional[dict]) -> g9.AnnualInputs:
    """AnnualInputs from the figures as stored: a figure absent stays None (not stated), never nil."""
    figures = figures or {}
    kept = {k: {h: int((figures.get(k) or {}).get(h) or 0) for h in HEAD_KEYS} for k in FIGURE_KEYS if figures.get(k) is not None}
    return g9.AnnualInputs(**kept, demands_and_refunds={
        k: {h: int((figures.get(k) or {}).get(h) or 0) for h in heads_of(k)} for k in TABLE_15_KEYS if figures.get(k) is not None})


def saved_figures(db, firm_id: str, client_id: str, financial_year: str, gstin: str) -> Optional[dict]:
    """The figures kept on the registration's GSTR-9 draft for the year, or None where there is no draft or it holds none.

    Keyed on the registration too: each GSTIN files its own annual return (CGST Act s.44 is a duty of the registered person), so a
    draft of another of the client's registrations holds no figures for this one."""
    rows = (db.table("gstr1_returns").select("id, summary_json")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("financial_year", financial_year)
            .eq("return_type", "gstr9").eq("gstin", gstin).limit(1).execute()).data or []
    summary = (rows[0].get("summary_json") if rows else None) or {}
    figures = summary.get("ca_figures") if isinstance(summary, dict) else None
    if not isinstance(figures, dict):
        return None
    # Checked on the way back in, as on the way in: a figure is one of the form's keys with four whole, non-negative heads. A draft
    # saved through the plain save route carries whatever was sent, and a malformed entry is not a figure: it is left out, so its row
    # reads as not stated and stays a named gap rather than failing the working.
    kept = {k: {h: v[h] for h in heads_of(k)} for k, v in figures.items()
            if k in (*FIGURE_KEYS, *TABLE_15_KEYS) and isinstance(v, dict)
            and all(isinstance(v.get(h), int) and not isinstance(v.get(h), bool) and v.get(h) >= 0 for h in heads_of(k))}
    return kept or None


def figure_rows(financial_year: str, working: Optional[dict] = None, figures: Optional[dict] = None, books_say: Optional[dict[str, str]] = None) -> list[dict]:
    """The annual figures the year's form asks the CA for, in the form's order, with the row each fills (POST-A-630).

    The parts of 6C and 6D are asked only where the year has reverse-charge credit, or where one was stated before. `books_say` is what the books hold for
    a box (`late_credit_service`), shown beside it and never put in it."""
    new_form = g9._from_13_2025(financial_year)
    rows: list[dict[str, Any]] = []
    if new_form:
        rows.append({"key": "itc_of_preceding_fy", "code": "6A1",
                     "label": "Credit of the preceding year availed in this year's April to October returns"})
    rows += [
        {"key": "itc_inputs", "code": "6B(1)", "label": "Credit on inward supplies: inputs"},
        {"key": "itc_capital_goods", "code": "6B(2)", "label": "Credit on inward supplies: capital goods"},
        {"key": "itc_input_services", "code": "6B(3)", "label": "Credit on inward supplies: input services"},
    ]
    reverse = next((r for r in ((working or {}).get("tables") or {}).get("6", []) if r.get("code") == "6C+6D"), None) or {}
    for code, who, _label in g9._RCM_ROWS:
        parts = [{"key": f"rcm_{who}_{key}", "code": f"{code}({i})", "label": f"Reverse-charge credit from {who} suppliers: {word}"}
                 for i, (key, word) in enumerate(g9._RCM_PARTS, start=1)]
        if any(reverse.get(h) for h in HEAD_KEYS) or any((figures or {}).get(p["key"]) for p in parts):
            rows += parts
    rows.append({"key": "itc_availed_next_fy", "code": "8C", "label": "Credit on this year's inward supplies availed in the next year"})
    if new_form:
        rows.append({"key": "igst_imports_availed_next_fy", "code": "8H1",
                     "label": "IGST on this year's imports of goods availed in the next year"})
    # Part V (POST-A-853): what the next year's returns carry of this year's credit, and what was paid of the tax on Tables 10 and 11.
    rows += [{"key": "itc_reversed_next_fy", "code": "12", "label": "This year's credit reversed in the next year's returns filed by 30 November"},
             {"key": "itc_of_year_availed_next_fy", "code": "13",
              "label": "This year's credit availed in the next year's returns filed by 30 November"},
             {"key": "differential_tax_paid", "code": "14", "label": "Tax paid on Tables 10 and 11"}]
    # Part VI (POST-B-098): neither how a refund claim ended nor an order confirming a demand is recorded here.
    rows += [{"key": key, "code": code, "label": label, **({"heads": list(heads_of(key))} if key in gstr9_inward.DEMAND_KEYS else {})}
             for key, code, label in gstr9_inward.FIGURES_15]
    # Section 47(2) charges the fee under the CGST Act and under the State's, so there is no integrated-tax or cess box to fill.
    rows.append({"key": "late_fee_paid", "code": "19", "label": "Late fee paid with this return", "heads": ["cgst_paise", "sgst_paise"]})
    return [{**r, "books_say": books_say[str(r["key"])]} if books_say and str(r["key"]) in books_say else r for r in rows]
