"""The tax a client collected from its buyers: what was collected, whether it was paid over, and the quarter's statement (POST-A-590).

READ FROM THE ISSUED INVOICES THAT CARRY IT. There is no second register to fall out of step: `client_sales_invoices.tcs_*` is where the tax was worked out, posted from
and printed from, and everything here is a reading of it. What was paid over is the challan register's answer, over the challans of tax collected alone
(`domain/tcs/challans`), matched first in first out by the rule every TDS reader uses (`domain/tds/challan_mapping`).

THE STATEMENT ANSWERS IN THE SHAPE THE TDS ONES DO, so the screen, the keying sheet, the save and the file treat it as one more kind. A "deductee" on it is the buyer.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to TRACES or any government portal. Nothing here transmits.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable, Optional

from core.db_paging import fetch_all, fetch_all_in
from core.ist_clock import ist_today
from domain.accounting import control_accounts
from domain.accounting.ledger_choice import LedgerAmbiguous
from domain.compliance import dates_in_force
from domain.compliance.due_date_extensions import CLOCK_INTEREST
from domain.money_sentence import rupee_text
from domain.tcs import challans as tcs_challans
from domain.tcs import heads
from domain.tcs.collection import CERTIFICATE, NO_PAN, REASON_LABELS, pan_of
from domain.tds import challan_mapping, deposit_due, keying_sheet, vocabulary
from domain.tds.section_rates import quarter_dates
from services import control_ledger_service

RETURN_TYPE = "27EQ"
_ISSUED = ("issued", "partially_paid", "paid")

BEFORE_THE_ACT = ("Tax collected before 1 April 2026 is not worked out here: it was collected under section 206C of the Income-tax Act, 1961, at other rates and under "
                  "other codes, and the last statement of it was due by 15 May 2026.")


def _invoices(db, firm_id: str, client_id: str, start: str, end: str) -> list[dict]:
    return fetch_all(
        lambda: (db.table("client_sales_invoices")
                 .select("id, invoice_no, invoice_date, customer_id, status, journal_entry_id, credited_paise, "
                         "tcs_kind, tcs_base_paise, tcs_rate_bps, tcs_paise, tcs_reason, tcs_certificate_no")
                 .eq("firm_id", firm_id).eq("client_id", client_id).in_("status", list(_ISSUED)).not_.is_("tcs_kind", "null")
                 .gte("invoice_date", start).lte("invoice_date", end)),
        label="tcs.invoices")


def _customers(db, firm_id: str, client_id: str, ids: Iterable[Optional[str]]) -> dict[str, dict]:
    wanted = sorted({str(i) for i in ids if i})
    if not wanted:
        return {}
    rows = fetch_all_in(lambda: (db.table("customers").select("id, name, pan, gstin, tcs_statement_status, tcs_opts_out_of_new_regime")
                                 .eq("firm_id", firm_id).eq("client_id", client_id)), "id", wanted, label="tcs.customers")
    return {str(r["id"]): r for r in rows}


def was_collected_from(db, firm_id: str, client_id: str, customer_id: str) -> bool:
    """Whether an issued invoice to this buyer is one a statement of tax collected names."""
    return bool((db.table("client_sales_invoices").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", customer_id)
                 .in_("status", list(_ISSUED)).not_.is_("tcs_kind", "null").limit(1).execute()).data)


def collections(db, firm_id: str, client_id: str, start: str, end: str) -> list[dict]:
    """Each issued invoice of these days that tax is collected on, or that carries the reason why none was, oldest first. None was before
    the day this began, so nothing is asked of earlier days."""
    if end < heads.BEGAN_ON.isoformat():
        return []
    rows = [{
        "id": r["id"], "section": tcs_challans.SECTION, "on_date": str(r["invoice_date"])[:10], "invoice_no": r.get("invoice_no"), "customer_id": r.get("customer_id"),
        "kind": r["tcs_kind"], "base_paise": int(r.get("tcs_base_paise") or 0), "rate_bps": int(r.get("tcs_rate_bps") or 0), "tds_paise": int(r.get("tcs_paise") or 0),
        "reason": r.get("tcs_reason"), "certificate_no": r.get("tcs_certificate_no"), "journal_entry_id": r.get("journal_entry_id"),
        "credited_paise": int(r.get("credited_paise") or 0)} for r in _invoices(db, firm_id, client_id, start, end)]
    return sorted(rows, key=lambda r: (r["on_date"], str(r["id"])))


def first_collection(db, firm_id: str, client_id: str, start: date, before: date) -> Optional[date]:
    """The day of the first issued invoice in these days that collects tax."""
    rows = (db.table("client_sales_invoices").select("id, invoice_date").eq("firm_id", firm_id).eq("client_id", client_id).in_("status", list(_ISSUED))
            .gt("tcs_paise", 0).gte("invoice_date", start.isoformat()).lt("invoice_date", before.isoformat()).order("invoice_date").limit(1).execute().data)
    return date.fromisoformat(str(rows[0]["invoice_date"])[:10]) if rows else None


def _challans(db, firm_id: str, client_id: str, financial_year: str, quarter: str) -> list[dict]:
    return tcs_challans.of_collections(fetch_all(
        lambda: (db.table("tds_challans").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
                 .eq("financial_year", financial_year).eq("quarter", quarter)), label="tcs.challans"))


# ── a month's deposit ──────────────────────────────────────────────────────────

def month_window(window: dict, year: int, mon: int) -> dict:
    """The TDS worksheet's window for the month, with the dates tax COLLECTED is due by (rule 218(2)) and an extension of its own."""
    return {**window, "due": dates_in_force.tcs_deposit(year, mon), "interest_due": dates_in_force.tcs_deposit(year, mon, clock=CLOCK_INTEREST)}


def read_register(db, firm_id: str, client_id: str, window: dict) -> tuple[list, list]:
    """(the quarter's collections up to the month's end, the quarter's challans of them), in the shape the deposit worksheet reads."""
    rows = collections(db, firm_id, client_id, window["quarter_start"], window["month_end"].isoformat())
    who = _customers(db, firm_id, client_id, (r["customer_id"] for r in rows))
    return ([{**r, "transaction_date": r["on_date"], "payment_amount_paise": r["base_paise"], "return_type": RETURN_TYPE,
              "deductee_name": (who.get(str(r["customer_id"])) or {}).get("name"), "deductee_pan": pan_of(who.get(str(r["customer_id"])))} for r in rows],
            _challans(db, firm_id, client_id, window["fy"], window["quarter"]))


def build_sheet(year: int, mon: int, window: dict, quarter_rows: list, challans: list) -> tuple[deposit_due.Worksheet, challan_mapping.Mapping, list]:
    """One month's deposit: what was collected, what the recorded challans paid of it, and the interest on what was late (section 398(3) of the 2025 Act)."""
    first, last = window["month_start"].isoformat(), window["month_end"].isoformat()
    rows = [r for r in quarter_rows if first <= str(r["transaction_date"]) <= last]
    label = f"{window['quarter']} FY {window['fy']}"
    mapping = deposit_due.mapping_from_register(quarter_rows, challans, fy=window["fy"])
    sheet = deposit_due.build(
        rows, month=f"{year:04d}-{mon:02d}", due_date=window["due"], as_at=ist_today(), deposits=mapping, interest_due_date=window["interest_due"],
        interest_note=dates_in_force.charged_from_note("interest", window["due"], window["interest_due"]),
        deposits_read=(f"{len(challans)} TCS challan{'' if len(challans) == 1 else 's'} recorded for {label}, matched to what was collected first in first out."
                       if challans else f"No TCS challan is recorded for {label}, so no tax is counted as paid over."))
    return sheet, mapping, rows


def deposit_of_month(db, firm_id: str, client_id: str, window: dict, year: int, mon: int) -> Optional[dict[str, Any]]:
    """The month's deposit for the screen, or None where the client collected nothing in the quarter so far and recorded no challan for it. A month of
    the 1961 Act's is not asked about (`BEFORE_THE_ACT`)."""
    if window["month_end"] < heads.BEGAN_ON:
        return None
    window = month_window(window, year, mon)
    rows, challans = read_register(db, firm_id, client_id, window)
    if not rows and not challans:
        return None
    sheet, _, _ = build_sheet(year, mon, window, rows, challans)
    return {**sheet.as_dict(), "covers": "This is tax collected from buyers, read from the sales invoices that carry it. It is paid on a challan of its own, under "
                                         f"{heads_named(rows)}."}


def heads_named(rows: list) -> str:
    """The section numbers a challan asks for: the rows of the Table the month's sales fall in."""
    found = sorted({heads.BY_KEY[r["kind"]].row for r in rows if r.get("kind") in heads.BY_KEY})
    return "section 394(1), Sl. No. " + " and ".join(str(n) for n in found) if found else "section 394(1)"


# ── the quarter's statement ────────────────────────────────────────────────────

def _payment_codes(db, firm_id: str, client_id: str, financial_year: str, rows: list[dict]) -> tuple[dict[str, str], list[str]]:
    """{invoice id: its collection code}, and the tour packages that took their buyer over the limit.

    A tour package is coded by what the buyer's packages of the year add up to with this one in it: the statement has one code "up to" the limit and another above it,
    at one rate, so an invoice that crosses the limit is coded whole and named."""
    year_start = f"{financial_year[:4]}-04-01"
    tours = {r["customer_id"] for r in rows if r["kind"] == heads.OVERSEAS_TOUR.key}
    so_far: dict[Any, int] = {}
    above: set[str] = set()
    crossed: list[str] = []
    for r in collections(db, firm_id, client_id, year_start, max(r["on_date"] for r in rows)) if tours else []:
        if r["kind"] != heads.OVERSEAS_TOUR.key or r["customer_id"] not in tours:
            continue
        before = so_far.get(r["customer_id"], 0)
        so_far[r["customer_id"]] = before + r["base_paise"]
        if before + r["base_paise"] > heads.TOUR_LIMIT_PAISE:
            above.add(str(r["id"]))
            if before < heads.TOUR_LIMIT_PAISE:
                crossed.append(str(r["id"]))
    codes = {str(r["id"]): heads.code_for(heads.BY_KEY[r["kind"]], above_the_tour_limit=str(r["id"]) in above) for r in rows}
    return codes, [str(r["invoice_no"]) for r in rows if str(r["id"]) in crossed]


def _paid_before_the_invoice(db, firm_id: str, client_id: str, rows: list[dict]) -> list[str]:
    """The invoices some money for which came in before they were raised: the Act collects at the earlier of the two."""
    on = {str(r["id"]): r for r in rows if r["tds_paise"] > 0}
    if not on:
        return []
    applied = [a for a in fetch_all_in(lambda: db.table("receipt_allocations").select("id, receipt_id, sales_invoice_id, is_voided"), "sales_invoice_id", sorted(on),
                                       label="tcs.receipt_allocations") if not a.get("is_voided")]
    received = {str(r["id"]): r for r in fetch_all_in(
        lambda: db.table("receipts").select("id, receipt_date, is_reversed").eq("firm_id", firm_id).eq("client_id", client_id), "id",
        sorted({str(a["receipt_id"]) for a in applied}), label="tcs.receipts")} if applied else {}
    early = {str(a["sales_invoice_id"]) for a in applied
             if (r := received.get(str(a["receipt_id"]))) and not r.get("is_reversed") and str(r["receipt_date"])[:10] < on[str(a["sales_invoice_id"])]["on_date"]}
    return [str(r["invoice_no"]) for r in rows if str(r["id"]) in early]


def _named(numbers: list[str]) -> str:
    return ", ".join(numbers[:5]) + (f" and {len(numbers) - 5} more" if len(numbers) > 5 else "")


def _what_to_look_at(rows: list[dict], who: dict[str, dict], financial_year: str, early: list[str], crossed: list[str]) -> list[str]:
    """What a CA should settle on this statement, each naming its invoices."""
    out = [gap for gap in (heads.rate_gap(financial_year),) if gap]
    now_has_a_pan = [str(r["invoice_no"]) for r in rows if r["reason"] == NO_PAN and pan_of(who.get(str(r["customer_id"])))]
    credited = [str(r["invoice_no"]) for r in rows if r["credited_paise"] > 0 and r["tds_paise"] > 0]
    if early:
        out.append(f"Money came in before the invoice was raised: {_named(early)}. The Act collects the tax when the amount is received or debited, whichever is earlier "
                   "(section 394(1)(c)), so the tax on that money was due then, and its deposit date runs from then. This statement dates it by the invoice.")
    if now_has_a_pan:
        out.append(f"Collected at the higher rate because no PAN was recorded, and the customer has one now: {_named(now_has_a_pan)}. The statement shows the PAN and the "
                   "tax that was collected.")
    if credited:
        out.append(f"Credited after the tax was collected: {_named(credited)}. The statement reports the tax the invoice collected, so check whether any of it was given "
                   "back to the buyer.")
    if crossed:
        out.append(f"A tour package that took its buyer over {rupee_text(heads.TOUR_LIMIT_PAISE)} for the year is coded whole as above the limit: {_named(crossed)}. The "
                   "rate is the same under both codes.")
    return out


def _as_deductee(r: dict, buyer: dict, code: str, assigned: challan_mapping.Assignment) -> dict[str, Any]:
    head, challan, nil = heads.BY_KEY[r["kind"]], assigned.challan or {}, r["tds_paise"] == 0
    return {
        "deductee_name": buyer.get("name") or "Unknown buyer", "deductee_pan": pan_of(buyer) or "PANNOTAVBL", "section": head.section, "section_1961": tcs_challans.SECTION,
        "payment_code": code, "payment_code_gap": None, "payment_code_assumption": None, "nature_of_payment": f"{head.label}, invoice {r['invoice_no']}",
        "payment_date": r["on_date"], "payment_amount_paise": r["base_paise"], "tds_rate_pct": r["rate_bps"] / 100, "tds_deducted_paise": r["tds_paise"],
        "tds_deposited_paise": assigned.deposited_paise, "challan_no": challan.get("challan_no") or "", "bsr_code": challan.get("bsr_code") or "",
        "challan_date": str(challan.get("payment_date") or ""), "is_lower_deduction": r["reason"] == CERTIFICATE, "lower_deduction_cert": r["certificate_no"],
        # The statement's own letter: on a row with no tax it is why there is none, and on a taxed one why the rate is not the Table's.
        "remark_flag": r["reason"] if nil else None, "reason_code": None if nil else r["reason"],
        "nothing_deducted_because": REASON_LABELS.get(r["reason"] or "") if nil else None, "declaration_number": None,
        "recorded_by": "sales_invoice", "invoice_id": r["id"], "customer_id": r["customer_id"],
        "deposited_by": [[str((c or {}).get("id") or ""), paise] for c, paise in assigned.parts],
    }


def _errors(who, deductees: list[dict]) -> list[str]:
    out = [f"The {label} must be 10 characters." for label, value in (("TAN", who.tan), ("collector's PAN", who.pan)) if len(str(value or "")) != 10]
    short = sum(d["tds_deducted_paise"] - d["tds_deposited_paise"] for d in deductees)
    if short > 0:
        out.append(f"{rupee_text(short)} of the tax collected is not covered by a recorded TCS challan.")
    return out


def _ledger(db, firm_id: str, client_id: str) -> tuple[Optional[str], Optional[str]]:
    try:
        return control_ledger_service.resolve_id(db, firm_id=firm_id, client_id=client_id, ledger=control_accounts.TCS_PAYABLE), None
    except LedgerAmbiguous as two:
        return None, two.sentence


def statement(db, firm_id: str, client_id: str, financial_year: str, quarter: str, who) -> dict[str, Any]:
    """The quarter's statement of tax collected (Form 143, rule 219(1) Sl. No. 4), from the issued invoices, tied to the TCS Payable ledger.

    `who` is the client as the collector (`domain.tds.deductor.Deductor`). Raises ValueError for a year before the 2025 Act."""
    from services.tds_return_service import _gl_movement_for_entries
    start, end, _ = quarter_dates(financial_year, quarter)
    if date.fromisoformat(start) < heads.BEGAN_ON:
        raise ValueError(BEFORE_THE_ACT)
    rows = collections(db, firm_id, client_id, start, end)
    buyers = _customers(db, firm_id, client_id, (r["customer_id"] for r in rows))
    challans = _challans(db, firm_id, client_id, financial_year, quarter)
    mapping = challan_mapping.assign(rows, challans, fy=financial_year)
    codes, crossed = _payment_codes(db, firm_id, client_id, financial_year, rows) if rows else ({}, [])
    deductees = [_as_deductee(r, buyers.get(str(r["customer_id"])) or {}, codes[str(r["id"])], mapping.for_deduction(r["id"])) for r in rows]
    account, two_accounts = _ledger(db, firm_id, client_id)
    books = sum(r["tds_paise"] for r in rows)
    ledger = _gl_movement_for_entries(db, firm_id, client_id, account, [r["journal_entry_id"] for r in rows if r.get("journal_entry_id")])
    result = {
        "period": {"financial_year": financial_year, "quarter": quarter, "start": start, "end": end,
                   "due_date": dates_in_force.tds_return(quarter, int(financial_year[:4]) + 1, "TDS27EQ").isoformat()},
        "form": vocabulary.statement_form(vocabulary.TCS, fy_label=financial_year), "act": vocabulary.vocabulary_for(financial_year).act_name,
        "statutory_gaps": ([two_accounts] if two_accounts else []) + _what_to_look_at(rows, buyers, financial_year,
                                                                                      _paid_before_the_invoice(db, firm_id, client_id, rows), crossed),
        "source": "issued_sales_invoices", "tan": who.tan, "deductor_name": who.name, "deductor_pan": who.pan, "deductor_address": who.address,
        "financial_year": financial_year, "quarter": quarter, "quarter_end_date": end, "total_payment_paise": sum(r["base_paise"] for r in rows),
        "total_tds_deducted_paise": books, "total_tds_deposited_paise": sum(d["tds_deposited_paise"] for d in deductees),
        "deductee_count": len(deductees), "deductees": deductees, "challans": [dict(c) for c in challans], "challan_gaps": mapping.gaps,
        "validation_errors": _errors(who, deductees), "warnings": [],
        "reconciliation": {"books_paise": books, "ledger_paise": ledger, "difference_paise": books - ledger, "matched": account is not None and books == ledger,
                           "account_found": account is not None},
        "ca_review_required": True,
    }
    return {**result, "keying_sheet": keying_sheet.build(result)}

