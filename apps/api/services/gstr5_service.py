"""FORM GSTR-5 of a non-resident taxable person, one month at a time (CGST Act s.39(5), POST-A-966): the return from the month's books, and the return as filed. `domain/gst/gstr5` is the form.

WHAT THE MONTH SOLD IS THE GSTR-1 BUILD'S ANSWER, read once and laid on this form's tables, so a sale is classified here by the rules it is classified by everywhere. What it imported is its
posted bills of entry. What it bought in India gives no credit (s.17(5)(f)), so a purchase is in the return only where the tax on it is payable on reverse charge.

A MONTH RECORDED AS FILED KEEPS WHAT IT SAID. The tables and the sections behind them are stored with the record, and the credit they leave is the next month's opening. What the books say
differently afterwards is offered in the next month's Tables 8 and 9, once: an earlier month is compared with what the portal holds for it now, later amendments and all.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing is sent to any portal from here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping, Optional, Sequence

from fastapi import HTTPException

from core.db_errors import error_code
from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import ist_fy_label, ist_today
from domain.compliance import dates_in_force
from domain.compliance_engine import OTHER_GST_RETURNS_FROM_FY_START_YEAR
from domain.currency.lines_in_rupees import in_rupees
from domain.day_text import day_text
from domain.gst import correction_window, gstr5 as form, late_filing, registrations as reg, return_period
from domain.gst.amendment_proposal import propose
from domain.gst.amendments import group_amendments
from domain.money_sentence import rupee_text
from services import bill_of_entry_service, client_gst_registration_service as registrations, gst_read_memo, gst_registration_scope, gst_return_service as grs
from services.gst_exception_service import drift_since_filing
from services.gst_filing_record_service import FILING_TYPE_GSTR5, FiledDateRefused, checked_filed_date

NOT_A_NON_RESIDENT = "{gstin} is not registered as a non-resident taxable person, so it has no GSTR-5."

#: What a GSTR-1 build says about a sale that is as true of this form. The rest are about its HSN and serial number tables, which this form does not have.
_SAID_OF_A_SALE = frozenset({"place_of_supply", "party_gstin", "cgst_sgst", "igst", "tax_amount", "invoice_date", "reference_no", "supply_type"})
_GAPS_KEPT = frozenset({"TABLE_11A", "old_books_vouchers"})

THE_DEPOSIT = ("What was deposited on applying for the registration (section 27(2) of the CGST Act) is in the electronic cash ledger, which is on the portal and is not read here. The cash in Table 11 "
               "is paid out of it first.")
CASH_THERE_BEARS_NO_INTEREST = "Money that was in the cash ledger on the due date and stayed there until the return was filed bears no interest (the proviso to rule 88B(1)), and none is allowed for here."
IMPORTS_ARE_THE_MAIN_REGISTRATIONS = "A bill of entry here names no registration and belongs to the client's main one, so Table 3 is empty for this one. Key its imports on the portal by hand."
DUE_DATE_NOT_HELD = "The due dates of months before April 2025 are not all held here, because some were extended, so no interest or late fee is worked out."


def refused(sentence: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=sentence)


def _refusal(exc: Exception) -> Exception:
    """A refusal of one of migration 1010's functions as the sentence it is, or the exception as it was."""
    code = error_code(exc)
    if code in ("55000", "P0002"):
        return refused(str(getattr(exc, "message", None) or exc), {"55000": 409, "P0002": 404}[code])
    return exc


# ── Whose return, and which month ────────────────────────────────────────────

@dataclass(frozen=True)
class Month:
    key: str
    start: str
    end: str
    named: str
    #: None before April 2025, whose dates are not all held.
    due: Optional[date]


def _named(key: str) -> str:
    return f"{date(int(key[2:]), int(key[:2]), 1):%B} {key[2:]}"


def _in_time(key: str) -> tuple[int, int]:
    return int(key[2:]), int(key[:2])


def _next(key: str) -> str:
    year, month = _in_time(key)
    return f"01{year + 1}" if month == 12 else f"{month + 1:02d}{year}"


def the_person(db, firm_id: str, client_id: str, gstin: Optional[str]) -> reg.Registration:
    registration = registrations.resolve(db, firm_id, client_id, gstin)
    if not registration.files_gstr5:
        raise refused(NOT_A_NON_RESIDENT.format(gstin=registration.gstin))
    return registration


def the_month(person: reg.Registration, period: str) -> Month:
    """The month, refused where the registration was not live for a day of it."""
    window = return_period.resolve(period, reg.MONTHLY)
    named = _named(window.key)
    began, ended = str(person.effective_from or "")[:10], str(person.effective_to or "")[:10]
    if began and began > window.end:
        raise refused(f"This registration began on {day_text(began)}, so it has no return for {named}.")
    if ended and ended < window.start:
        raise refused(f"This registration ended on {day_text(ended)}, so it has no return for {named}.")
    year, month = _in_time(window.key)
    held = (year if month >= 4 else year - 1) >= OTHER_GST_RETURNS_FROM_FY_START_YEAR
    due = dates_in_force.other_gst_return("GSTR5", year, month, person.state_code, registration_ended_on=date.fromisoformat(ended) if ended else None) if held else None
    return Month(window.key, window.start, window.end, named, due)


def returns_recorded(db, firm_id: str, client_id: str, gstin: str) -> list[dict[str, Any]]:
    """The registration's returns recorded as filed, oldest first."""
    rows = fetch_all(lambda: privileged_for(db).table("gstr5_returns").select("id, period, filed_on, arn, declared, tables, credit_left_igst_paise, credit_left_cess_paise")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("gstin", gstin), key="id", label="gstr5_returns")
    return sorted(rows, key=lambda r: _in_time(r["period"]))


# ── The return ───────────────────────────────────────────────────────────────

def month_answer(db, firm_id: str, client_id: str, gstin: Optional[str], period: str) -> dict[str, Any]:
    """The month's return: as it was recorded where it is recorded as filed, and from the books where it is not."""
    person = the_person(db, firm_id, client_id, gstin)
    month = the_month(person, period)
    kept = returns_recorded(db, firm_id, client_id, person.gstin)
    mine = next((r for r in kept if r["period"] == month.key), None)
    here = {"gstin": person.gstin, "period": month.key, "month": month.named, "first_day": month.start, "last_day": month.end, "due_on": month.due.isoformat() if month.due else None,
            "registered_from": person.effective_from, "registered_to": person.effective_to, "not_recorded_before": _not_recorded_before(person, month, kept)}
    if mine:
        return {**here, "filed": {"filed_on": str(mine["filed_on"])[:10], "arn": mine["arn"]}, **mine["tables"]}
    tables, _declared = _from_the_books(db, firm_id, client_id, person, month, kept)
    return {**here, "filed": None, **tables, "late": _what_being_late_costs(person, month, tables["table_11"], ist_today())}


def _not_recorded_before(person: reg.Registration, month: Month, kept: Sequence[Mapping[str, Any]]) -> list[str]:
    """Earlier months of the registration with no return recorded here. s.39(10): a return is not taken while an earlier one is owed, and what an unrecorded month left is not known."""
    began = str(person.effective_from or "")[:10]
    first = f"{began[5:7]}{began[:4]}" if began else (kept[0]["period"] if kept else month.key)
    have, at = {r["period"] for r in kept}, first
    out: list[str] = []
    while _in_time(at) < _in_time(month.key) and len(out) < 24:
        if at not in have:
            out.append(_named(at))
        at = _next(at)
    return out


def _from_the_books(db, firm_id: str, client_id: str, person: reg.Registration, month: Month, kept: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the form's tables, the sections kept of it when it is recorded as filed)."""
    earlier = [r for r in kept if _in_time(r["period"]) < _in_time(month.key)]
    with gst_registration_scope.for_gstin(db, firm_id, client_id, person.gstin), gst_read_memo.scope():
        build = grs.gstr1_from_books(db, firm_id, client_id, month.key, person.gstin, reconcile_to_ledger=False, with_table_13_coverage=False)
        sold = form.outward(build["payload"], _the_invoices_notes_correct(db, firm_id, client_id, month))
        bills = bill_of_entry_service.for_period(db, firm_id, client_id, month.start, month.end) if gst_registration_scope.is_main() else []
        table_3 = form.imports(bills, bill_of_entry_service.lines_of(db, firm_id, client_id, [str(b["id"]) for b in bills]))
        reverse = _taxed_on_reverse_charge(db, firm_id, client_id, month)
        waiting = bill_of_entry_service.waiting_sentence(db, firm_id, client_id, month.start, month.end) if gst_registration_scope.is_main() else None
        blocked = _credit_the_books_took(db, firm_id, client_id, month)
        imports_elsewhere = not gst_registration_scope.is_main()
        put_right = _earlier_months_put_right(db, firm_id, client_id, person, month, earlier)
    owed = form.total_liability(sold, put_right["moved"], reverse["rows"])
    opening = {"igst_paise": int(earlier[-1]["credit_left_igst_paise"]), "cess_paise": int(earlier[-1]["credit_left_cess_paise"])} if earlier else {"igst_paise": 0, "cess_paise": 0}
    credit = form.credit_of(table_3)
    paid = form.paid(form.heads_of(owed["a"]), form.heads_of(owed["c"]), {h: opening[h] + credit[h] for h in opening})
    tables = {
        "table_3": table_3, **{k: v for k, v in sold.items() if k != "no_table_for"}, "table_8a": put_right["table_8a"], "table_8c": put_right["table_8c"], "table_9": put_right["table_9"],
        "table_10": owed, "table_11": paid["rows"], "opening_credit": {**opening, "month_name": _named(earlier[-1]["period"]) if earlier else None}, "credit_of_month": credit, "credit_left": paid["credit_left"],
        "no_table_for": sold["no_table_for"], "carry_forward": put_right["carry_forward"], "needs_decision": put_right["needs_decision"],
        "to_put_right": [*form.portal_would_refuse(table_3), *_notes_naming_no_invoice(sold["table_8b"]), *_what_the_build_says(build), *reverse["said"], *put_right["said"], *_below_nothing(paid["below_nothing"])],
        "notes": [s for s in (blocked, waiting, IMPORTS_ARE_THE_MAIN_REGISTRATIONS if imports_elsewhere else None, THE_DEPOSIT) if s]}
    declared = {**{k: build["payload"].get(k) or [] for k in form.SECTIONS}, **put_right["sections"]}
    return tables, {k: v for k, v in declared.items() if v}


def _what_the_build_says(build: Mapping[str, Any]) -> list[str]:
    said = [f"{e['invoice_ref']}: {e['message']}" if e.get("invoice_ref") else str(e["message"]) for e in (*build["validation_errors"], *build["validation_warnings"]) if e.get("field") in _SAID_OF_A_SALE]
    gaps = [*(g for g in build["payload_gaps"] if g.get("kind") in _GAPS_KEPT), *build["cess_gaps"]]
    return [*said, *(f"{g['reference_no']}: {g['reason']}" for g in gaps)]


def _below_nothing(heads: Mapping[str, int]) -> list[str]:
    if not heads:
        return []
    what = ", ".join(f"{form.HEAD_NAMES[h].lower()} {rupee_text(-paise)}" for h, paise in heads.items())
    return [f"The month's credit notes come to more than its sales: {what}. Table 11 shows nothing to pay on it, and no text read here says what becomes of the rest."]


def _notes_naming_no_invoice(notes: Iterable[Mapping[str, Any]]) -> list[str]:
    return [f"{n['kind']} {n['number']} names no invoice, and Table 8 asks for the one it corrects." for n in notes if not n["original_number"]]


def _the_invoices_notes_correct(db, firm_id: str, client_id: str, month: Month) -> dict[str, dict[str, str]]:
    """By note number, the invoice it corrects."""
    notes = [(str(n.get("credit_note_no") or ""), str(n.get("sales_invoice_id") or "")) for n in grs._issued_credit_notes(db, firm_id, client_id, month.start, month.end)]
    notes += [(str(n.get("debit_note_no") or ""), str(n.get("sales_invoice_id") or "")) for n in grs._issued_sales_debit_notes(db, firm_id, client_id, month.start, month.end)]
    ids = sorted({i for _no, i in notes if i})
    found = {str(r["id"]): r for r in fetch_all_in(lambda: db.table("client_sales_invoices").select("id, invoice_no, invoice_date").eq("firm_id", firm_id).eq("client_id", client_id), "id", ids,
                                                   label="gstr5.originals")} if ids else {}
    return {no: {"number": str(found[i]["invoice_no"] or ""), "dated": str(found[i]["invoice_date"])[:10]} for no, i in notes if i in found}


# ── Purchases: tax on reverse charge, and the credit the books took ──────────

def _taxed_on_reverse_charge(db, firm_id: str, client_id: str, month: Month) -> dict[str, Any]:
    """Row 10C: the bills and purchase notes the client pays the tax on itself, by rate."""
    rows: list[dict[str, Any]] = []
    said: list[str] = []
    for kind, sign, documents, number in _purchases(db, firm_id, client_id, month):
        mine = [d for d in documents if d.get("is_reverse_charge")]
        lines = _lines(db, kind, [str(d["id"]) for d in mine])
        for d in mine:
            its = [ln for ln in in_rupees(d, lines.get(str(d["id"]), [])) if ln.get("gst_rate_bps") is not None]
            if not its:
                said.append(f"{d.get(number) or 'A purchase'} has no lines, so its rate of tax is not known. It is in Table 10C with no rate.")
            for r in its or [{**d, "gst_rate_bps": None}]:
                rate = None if r["gst_rate_bps"] is None else int(r["gst_rate_bps"]) / 100
                rows.append({"rate": rate, **{h: sign * int(r.get(h) or 0) for h in form.HEADS}, "taxable_paise": sign * int(r.get("taxable_amount_paise") or 0)})
    return {"rows": rows, "said": said}


def _purchases(db, firm_id: str, client_id: str, month: Month) -> list[tuple[str, int, list[dict], str]]:
    window = (db, firm_id, client_id, month.start, month.end)
    return [("bill", 1, grs._posted_bills(*window), "bill_no"), ("return", -1, grs._issued_debit_notes(*window), "debit_note_no"),
            ("increase", 1, grs._issued_purchase_credit_notes(*window), "credit_note_no")]


def _lines(db, kind: str, ids: Sequence[str]) -> dict[str, list[dict]]:
    if not ids:
        return {}
    if kind == "bill":
        key, rows = "bill_id", fetch_all_in(lambda: db.table("purchase_bill_lines").select("*"), "bill_id", ids, label="gstr5.bill_lines")
    elif kind == "return":
        key, rows = "debit_note_id", fetch_all_in(lambda: db.table("debit_note_lines").select("*"), "debit_note_id", ids, label="gstr5.return_lines")
    else:
        key, rows = "credit_note_id", fetch_all_in(lambda: db.table("purchase_credit_note_lines").select("*"), "credit_note_id", ids, label="gstr5.increase_lines")
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(str(r[key]), []).append(r)
    return out


def _credit_the_books_took(db, firm_id: str, client_id: str, month: Month) -> Optional[str]:
    """Input tax the month's purchases put in the ledger as credit. None of it is a non-resident's to take, so none is in the return, and the ledger is left saying otherwise."""
    taken = 0
    numbers: list[str] = []
    for _kind, sign, documents, number in _purchases(db, firm_id, client_id, month):
        for d in documents:
            paise = sum(int(d.get(f"{h}_paise") or 0) - int(d.get(f"ineligible_itc_{h}_paise") or 0) for h in ("igst", "cgst", "sgst", "cess"))
            taken += sign * paise
            if paise > 0 and sign > 0:
                numbers.append(str(d.get(number) or "a purchase with no number"))
    if taken <= 0:
        return None
    shown = ", ".join(numbers[:5]) + (f" and {len(numbers) - 5} more" if len(numbers) > 5 else "")
    return (f"{rupee_text(taken)} of tax on purchases in India was taken as credit in the books ({shown}). A non-resident taxable person has credit only on goods it imports (section 17(5)(f)), so none "
            "of it is in this return. Mark those lines as blocked for that reason, so the ledger agrees.")


# ── Earlier months the books now say differently about ───────────────────────

def _earlier_months_put_right(db, firm_id: str, client_id: str, person: reg.Registration, month: Month, earlier: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"table_8a": [], "table_8c": [], "table_9": [], "moved": [], "carry_forward": [], "needs_decision": [], "said": [], "sections": {}}
    entries: list[dict] = []
    for n, was in enumerate(earlier):
        held = form.as_last_said(was["declared"], was["period"], [r["declared"] for r in earlier[n + 1:]])
        _books, report = drift_since_filing(db, firm_id, client_id, was["period"], person.gstin, held)
        if report.get("clean"):
            continue
        found = propose(report, original_period=was["period"])
        if not correction_window.is_actionable(correction_window.window_for(was["period"], as_of=date.fromisoformat(month.end))):
            out["said"].append(f"The books have changed since the return for {_named(was['period'])} was filed, and the last day to put it right (section 39(9)) has passed.")
            continue
        mine = [e for e in found["entries"] if e["section"] in ("b2ba", "b2cla", "cdnra", "cdnura", "b2csa")]
        tables = form.amendments(mine, held)
        for k in ("table_8a", "table_8c", "table_9", "moved"):
            out[k] += tables[k]
        entries += mine
        for k in ("carry_forward", "needs_decision"):
            out[k] += [{"month": _named(was["period"]), "number": x.get("doc_no") or x.get("original_document") or "", "why": x.get("reason") or ""} for x in found[k]]
    out["sections"] = group_amendments(entries)
    return out


# ── Being late ───────────────────────────────────────────────────────────────

def _what_being_late_costs(person: reg.Registration, month: Month, table_11: Sequence[Mapping[str, Any]], on: date) -> Optional[dict[str, Any]]:
    """Table 12: s.50(1)'s interest on the tax paid in cash, head by head, and s.47(1)'s fee as Notification 5/2018 leaves it. None where the return is not late on `on`."""
    if month.due is None:
        return {"days": None, "on": on.isoformat(), "interest": [], "fee_paise": None, "said": [DUE_DATE_NOT_HELD]}
    if on <= month.due:
        return None
    start = date.fromisoformat(month.start)
    interest = [{"head": r["head"], "name": r["name"], "paise": late_filing.interest_on_late_return(
        due_date=month.due, filed_on=on, cash_payable_paise=r["cash_paise"], period_start=start, state_code=person.state_code).interest_paise} for r in table_11]
    central = next(r["payable_paise"] for r in table_11 if r["head"] == "cgst_paise")
    fee = late_filing.late_fee(return_type="gstr5", financial_year=ist_fy_label(month.start), due_date=month.due, filed_on=on, is_nil_return=central == 0, tax_period_start=start,
                               state_code=person.state_code)
    if isinstance(fee, dict):
        return {"days": (on - month.due).days, "on": on.isoformat(), "interest": interest, "fee_paise": None, "said": [str(fee["reason"])]}
    return {"days": (on - month.due).days, "on": on.isoformat(), "interest": interest, "fee_paise": fee.fee_paise, "said": [CASH_THERE_BEARS_NO_INTEREST] if any(i["paise"] for i in interest) else []}


# ── The return as filed ──────────────────────────────────────────────────────

def record_filed(db, firm_id: str, client_id: str, gstin: Optional[str], period: str, *, filed_on: date, arn: str, by: Optional[str]) -> dict[str, Any]:
    """Record the GSTR-5 the CA filed on the portal, with what it said, and close the month.  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing is sent from here."""
    person = the_person(db, firm_id, client_id, gstin)
    month = the_month(person, period)
    try:
        day = checked_filed_date(FILING_TYPE_GSTR5, filed_on.isoformat(), bounds=(month.start, month.end), registrations=[person])
    except FiledDateRefused as e:
        raise refused(e.sentence) from None
    kept = returns_recorded(db, firm_id, client_id, person.gstin)
    if any(r["period"] == month.key for r in kept):
        raise refused(f"The return for {month.named} is already recorded as filed.", 409)
    _nothing_recorded_after(month, kept)
    tables, declared = _from_the_books(db, firm_id, client_id, person, month, kept)
    tables["late"] = _what_being_late_costs(person, month, tables["table_11"], date.fromisoformat(day))
    left = tables["credit_left"]
    try:
        privileged_for(db).rpc("record_gstr5_return", {
            "p_firm_id": firm_id, "p_client_id": client_id, "p_gstin": person.gstin, "p_period": month.key, "p_period_start": month.start, "p_period_end": month.end, "p_filed_on": day, "p_arn": arn,
            "p_declared": declared, "p_tables": tables, "p_credit_left_igst_paise": left["igst_paise"], "p_credit_left_cess_paise": left["cess_paise"],
            "p_tax_payable_paise": sum(r["payable_paise"] for r in tables["table_11"]), "p_by": by}).execute()
    except Exception as exc:  # noqa: BLE001 - a refusal of the function is a sentence, and anything else is raised as it was
        raise _refusal(exc) from exc
    return {"gstin": person.gstin, "period": month.key, "month": month.named, "filed_on": day, "arn": arn}


def _nothing_recorded_after(month: Month, kept: Sequence[Mapping[str, Any]]) -> None:
    after = next((r for r in kept if _in_time(r["period"]) > _in_time(month.key)), None)
    if after:
        raise refused(f"The return for {_named(after['period'])} is recorded, and it opened with the credit of the months before it. Take that record back first.", 409)


def take_back(db, firm_id: str, client_id: str, gstin: Optional[str], period: str) -> dict[str, Any]:
    """Take off a filing recorded by mistake, and open its month again."""
    person = the_person(db, firm_id, client_id, gstin)
    month = the_month(person, period)
    kept = returns_recorded(db, firm_id, client_id, person.gstin)
    if not any(r["period"] == month.key for r in kept):
        raise refused("This month is not recorded as filed.", 409)
    _nothing_recorded_after(month, kept)
    try:
        privileged_for(db).rpc("take_back_gstr5_return", {"p_firm_id": firm_id, "p_client_id": client_id, "p_gstin": person.gstin, "p_period": month.key, "p_period_start": month.start,
                                                          "p_period_end": month.end}).execute()
    except Exception as exc:  # noqa: BLE001 - as above
        raise _refusal(exc) from exc
    return {"gstin": person.gstin, "period": month.key, "month": month.named}
