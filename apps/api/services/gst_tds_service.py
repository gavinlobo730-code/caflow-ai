"""A client that must deduct GST from its suppliers, one month at a time (CGST Act section 51, POST-B-102): what to deduct from, what was deducted, and FORM GSTR-7. `domain/gst/gst_tds` is the
rule and `services/gst_tds_books_service` reads the books for it.

A DEDUCTION IS A LEDGER ENTRY. The supplier is owed less by it and the government is owed it, on the day it is made, against the bill as far as the bill is still unpaid. A month whose GSTR-7
is recorded as filed keeps its rows (the database holds that too): one is corrected by saying the whole of it again in a later month, which is what Table 4 of the form is.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing is sent to any portal from here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Optional, Sequence

from fastapi import HTTPException

from core.db_errors import error_code
from core.db_provider import privileged_for
from core.ist_clock import ist_today
from core.observability import capture_posting_failure
from domain.accounting import control_accounts as CA
from domain.compliance import dates_in_force
from domain.day_text import day_text
from domain.gst import gst_tds as rule, registrations as reg, return_period
from domain.gst.eway_upload_file import STATES
from domain.money_sentence import rupee_text
from services import client_gst_registration_service as registrations, gst_tds_books_service as books, named_row_ownership, period_lock_service
from services.period_validation_service import period_validation_service
from services.phase2_journal_service import phase2_journal_service

NOT_A_DEDUCTOR = "{gstin} is not registered to deduct tax, so it has no GSTR-7."
SAY_WHICH = "Say first what this registration deducts from: every taxable supply, or metal scrap."


def refused(sentence: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=sentence)


def _refusal(exc: Exception) -> Exception:
    """A refusal of one of migration 1004's functions as the sentence it is, or the exception as it was."""
    code = error_code(exc)
    if code in ("55000", "P0002", "23514"):
        return refused(str(getattr(exc, "message", None) or exc), {"55000": 409, "P0002": 404}.get(code, 422))
    return exc


def the_deductor(db, firm_id: str, client_id: str, gstin: Optional[str]) -> reg.Registration:
    registration = registrations.resolve(db, firm_id, client_id, gstin)
    if not registration.files_gstr7:
        raise refused(NOT_A_DEDUCTOR.format(gstin=registration.gstin))
    return registration


def say_what_it_deducts_from(db, firm_id: str, client_id: str, gstin: str, deducts_on: str) -> dict[str, str]:
    deductor = the_deductor(db, firm_id, client_id, gstin)
    if deductor.is_primary:
        raise refused("This is the client's only kind of registration, so it is an office of the Government and deducts from every taxable supply. A buyer of scrap has an ordinary registration first.")
    db.table("client_gst_registrations").update({"deducts_on": deducts_on}).eq("id", deductor.id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    return {"gstin": deductor.gstin, "deducts_on": deducts_on}


# ── The month ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Month:
    key: str
    start: date
    end: date
    named: str
    due: date

    @property
    def iso(self) -> str:
        return self.start.isoformat()[:7]


def the_month(period: str) -> Month:
    window = return_period.resolve(period, reg.MONTHLY)
    start, end = date.fromisoformat(window.start), date.fromisoformat(window.end)
    return Month(window.key, start, end, f"{start:%B} {start.year}", dates_in_force.other_gst_return("GSTR7", start.year, start.month))


def _key_of(iso_month: str) -> str:
    return iso_month[5:7] + iso_month[:4]


def month_answer(db, firm_id: str, client_id: str, gstin: Optional[str], period: str) -> dict[str, Any]:
    """Everything the month's panel shows."""
    deductor = the_deductor(db, firm_id, client_id, gstin)
    month = the_month(period)
    held = registrations.held(db, firm_id, client_id)
    rows, kept = books.deductions_of(db, firm_id, client_id, deductor.gstin)
    filed = books.months_filed(db, firm_id, client_id, deductor.gstin)
    here = {"gstin": deductor.gstin, "state": STATES.get(deductor.gstin[:2], deductor.gstin[:2]), "period": month.key, "month": month.named, "first_day": month.start.isoformat(),
            "last_day": month.end.isoformat(), "due_on": month.due.isoformat(), "deducts_on": deductor.deducts_on, "deducts_from": rule.deducts_from(deductor.deducts_on).isoformat(),
            "choices": [{"value": k, "label": v} for k, v in rule.DEDUCTS_ON.items()], "reasons": [{"value": k, "label": v} for k, v in rule.NOT_DUE.items()
                                                                                                if deductor.deducts_on == rule.EVERY_SUPPLY or k not in rule.NOT_DUE_FOR_A_PUBLIC_BODY_ONLY],
            "limit_paise": rule.CONTRACT_LIMIT_PAISE, "filed": filed.get(month.key), "owed_though_nil": rule.is_owed_though_nil(month.start)}
    mine = [d for d in rows if d.month == month.iso]
    return {**here, **_bills_to_look_at(db, firm_id, client_id, deductor, held, month),
            "not_due": books.answers_for_bills(db, firm_id, client_id, month.start.isoformat(), month.end.isoformat()),
            "deductions": [{"id": d.id, "voucher_no": kept[d.id]["voucher_no"], "on": d.on, "supplier": d.name, "gstin": d.gstin, "number": d.number, "dated": d.dated, "liable_paise": d.liable_paise,
                            "igst_paise": d.igst_paise, "cgst_paise": d.cgst_paise, "sgst_paise": d.sgst_paise, "tax_paise": d.tax_paise, "amendment": d.amendment, "bill_id": d.bill_id,
                            "journal_entry_id": kept[d.id].get("journal_entry_id")} for d in mine],
            "return": _the_return(rows, month, filed.get(month.key), deductor), "correctable": _correctable(rows, month, filed), "not_filed_before": _not_filed_before(rows, month, filed)}


def _bills_to_look_at(db, firm_id: str, client_id: str, deductor: reg.Registration, held: Sequence[reg.Registration], month: Month) -> dict[str, Any]:
    if deductor.deducts_on is None or month.end < rule.deducts_from(deductor.deducts_on):
        return {"bills": [], "bills_in_all": 0, "no_code": [], "no_code_in_all": 0, "no_gstin": 0}
    found = books.open_bills(db, firm_id, client_id, deductor, held, month.start, month.end)
    read = books.supplier_bills(db, firm_id, client_id, [*found.asked, *found.no_code], deductor.deducts_on)
    return {"bills": [read[i].on_screen(deductor) for i in found.asked if i in read], "bills_in_all": found.asked_in_all,
            "no_code": [read[i].on_screen(deductor) for i in found.no_code if i in read], "no_code_in_all": found.no_code_in_all, "no_gstin": found.no_gstin}


def _the_return(rows: Sequence[rule.Deducted], month: Month, filed: Optional[Mapping], deductor: reg.Registration) -> dict[str, Any]:
    three = [r for r in rule.table_3_rows(rows) if r.first.month == month.iso]
    four = [r for r in rule.table_4_rows(rows) if r.first.month == month.iso]
    # Table 4 is paid for by what it adds. What it takes away is said and set against nothing: GSTN's FAQ takes no negative figure in any field, and its manual does not say what the portal does
    # with tax a correction lowers.
    adds = [(r, r.tax_paise - r.was.tax_paise) for r in four if r.was]
    parts = [rule.LatePart(month.due, sum(r.tax_paise for r in three)), *(rule.LatePart(the_month(_key_of(_first_said(r))).due, extra) for r, extra in adds if extra > 0)]
    central = sum(r.heads["cgst_paise"] for r in (*three, *four))
    settled = date.fromisoformat(filed["filed_on"]) if filed else ist_today()
    totals = {f: sum(r.heads[f] for r in three) for f in ("igst_paise", "cgst_paise", "sgst_paise")}
    late = rule.what_being_late_costs(due=month.due, on=settled, parts=parts, central_paise=central, month_start=month.start, state_code=deductor.gstin[:2])
    return {"by_invoice": rule.is_invoice_wise(month.iso), "table_3": [r.said() for r in three], "table_4": [{**r.said(), "by_invoice": r.by_invoice, "was": r.was.said()} for r in four if r.was],
            "liable_paise": sum(r.liable_paise for r in three), **totals, "tax_paise": sum(totals.values()), "added_paise": sum(x for _, x in adds if x > 0),
            "lowered_paise": -sum(x for _, x in adds if x < 0), "refusals": [w for r in (*three, *four) for w in rule.what_the_portal_would_refuse(r, month.end)],
            "late": {**late, "on": settled.isoformat()} if late["days"] or late["interest_paise"] else None}


def _not_filed_before(rows: Sequence[rule.Deducted], month: Month, filed: Mapping[str, Any]) -> list[str]:
    """Earlier months tax was deducted in whose return is not recorded as filed. "If taxpayer is trying to file GSTR-7 for a period/ month without filing GSTR-7 of past period/month(s)", the portal
    refuses it, from October 2024 (GSTN's GSTR-7 manual, C.6 notes a and b)."""
    if month.key in filed:
        return []
    return [the_month(_key_of(m)).named for m in sorted({d.month for d in rows}) if rule.IN_ORDER_FROM <= m < month.iso and _key_of(m) not in filed]


def _first_said(row: rule.ReturnRow) -> str:
    while row.was is not None:
        row = row.was
    return row.first.month


def _correctable(rows: Sequence[rule.Deducted], month: Month, filed: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The rows of earlier months' returns as they were last said, which this month's Table 4 can say again."""
    if month.key in filed:
        return []
    return [{**r.said(), "number": r.first.number, "dated": r.first.dated, "value_paise": r.first.value_paise, "month_named": the_month(_key_of(r.first.month)).named, "bill_id": next((d.bill_id for d in r.of if d.bill_id), None), "inter_state": r.heads["igst_paise"] > 0,
             "by_invoice": r.by_invoice} for r in rule.what_stands(rows) if r.first.month < month.iso and _key_of(r.first.month) in filed]


# ── Recording one ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Document:
    """The supplier's document a deduction is made on: a bill of the books, or one typed in."""
    vendor_id: str
    supplier: str
    gstin: str
    number: str
    dated: str
    value_paise: int
    inter_state: bool
    bill: Optional[books.SupplierBill] = None


def _supplier(db, firm_id: str, client_id: str, vendor_id: str) -> dict:
    found = db.table("vendors").select("id, name, gstin").eq("id", vendor_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or []
    if not found:
        raise refused("Vendor not found", 404)
    return found[0]


def _typed_document(db, firm_id: str, client_id: str, vendor_id: str, number: str, dated: str, value_paise: int, inter_state: bool, *, may_be_a_bill: bool) -> Document:
    supplier = _supplier(db, firm_id, client_id, vendor_id)
    gstin = str(supplier.get("gstin") or "").strip().upper()
    if not gstin:
        raise refused(f"{supplier.get('name') or 'This supplier'} has no GSTIN recorded, and Form GSTR-7 is a list by GSTIN. Record it on the supplier first.")
    if not may_be_a_bill:
        same = db.table("purchase_bills").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id).eq("bill_no", number).is_("deleted_at", "null").not_.in_(
            "status", ["draft", "cancelled"]).limit(1).execute().data or []
        if same:
            raise refused(f"Bill {number} of this supplier is in the books. Deduct from the bill, so that it shows as paid by this much.", 409)
    return Document(vendor_id, str(supplier.get("name") or ""), gstin, number, dated, value_paise, inter_state)


def _of_a_bill(bill: books.SupplierBill) -> Document:
    return Document(bill.vendor_id, bill.supplier, bill.facts.supplier_gstin, bill.number, bill.dated, bill.value_paise, bill.inter_state, bill)


def _checked_day(db, firm_id: str, client_id: str, deductor: reg.Registration, on: str, box: str = "Deducted on") -> Month:
    """The month a deduction made on this day belongs to, or why it cannot be made on it."""
    if deductor.deducts_on is None:
        raise refused(SAY_WHICH, 409)
    start = rule.deducts_from(deductor.deducts_on).isoformat()
    if on > ist_today().isoformat():
        raise refused(f"{box}: that day has not come yet.")
    if on < start:
        raise refused(f"{box}: this deduction began on {day_text(start)}.")
    month = the_month(_key_of(on[:7]))
    filed = books.months_filed(db, firm_id, client_id, deductor.gstin).get(month.key)
    if filed:
        raise refused(f"The GSTR-7 of {month.named} is recorded as filed on {day_text(filed['filed_on'])}, so nothing more is deducted in it. Use a day of a later month.", 409)
    period_validation_service.validate_posting_date(firm_id, on)
    period_lock_service.assert_not_closed(db, firm_id, client_id, on)
    return month


@dataclass(frozen=True)
class Move:
    """What one supplier's account moves by: up is what it is owed less."""
    document: Document
    paise: int


def _ledger_lines(db, firm_id: str, client_id: str, moves: Sequence[Move], narration: str) -> list[dict]:
    """The entry: each supplier's account against what is owed to the government. A bill is settled as far as it is still open; the rest is on the supplier's account."""
    payable = phase2_journal_service._find_account(db, firm_id, client_id, CA.AP.pattern, system_key=CA.AP.key)
    owed = phase2_journal_service._find_account(db, firm_id, client_id, CA.GST_DEDUCTED.pattern, system_key=CA.GST_DEDUCTED.key)
    lines: list[dict] = []
    for m in moves:
        if m.paise < 0:
            lines.append({"account_id": payable, "debit_paise": 0, "credit_paise": -m.paise, "narration": narration, "vendor_id": m.document.vendor_id})
            continue
        bill = m.document.bill
        on_the_bill = min(m.paise, max(bill.outstanding_paise, 0)) if bill and bill.in_rupees else 0
        if on_the_bill and bill:
            lines.append({"account_id": payable, "debit_paise": on_the_bill, "credit_paise": 0, "narration": narration, "vendor_id": m.document.vendor_id, "settles_bill_id": bill.id})
        if m.paise > on_the_bill:
            lines.append({"account_id": payable, "debit_paise": m.paise - on_the_bill, "credit_paise": 0, "narration": narration, "vendor_id": m.document.vendor_id})
    total = sum(m.paise for m in moves)
    if total:
        lines.append({"account_id": owed, "debit_paise": max(-total, 0), "credit_paise": max(total, 0), "narration": narration})
    return lines


def _keep(db, firm_id: str, client_id: str, deductor: reg.Registration, document: Document, *, on: str, liable_paise: int, heads: Mapping[str, int], moves: Sequence[Move], replaces: Sequence[str],
          narration: str, by: Optional[str]) -> dict[str, Any]:
    """The row and its ledger entry, or neither."""
    server = privileged_for(db)
    try:
        made = server.rpc("record_gst_tds_deduction", {"p_firm_id": firm_id, "p_client_id": client_id, "p_row": {
            "deductor_gstin": deductor.gstin, "vendor_id": document.vendor_id, "deductee_gstin": document.gstin,
            "purchase_bill_id": document.bill.id if document.bill else None, "document_no": document.number, "document_date": document.dated, "document_value_paise": document.value_paise,
            "deducted_on": on, "liable_paise": liable_paise, **heads, "created_by": by}, "p_replaces": list(replaces)}).execute().data
    except Exception as exc:  # noqa: BLE001 - a refusal of the function is a sentence, and anything else is raised as it was
        raise _refusal(exc) from exc
    made = made[0] if isinstance(made, list) else made
    try:
        lines = _ledger_lines(db, firm_id, client_id, [m for m in moves if m.paise], narration)
        if lines:
            entry = phase2_journal_service.journal_for_gst_tds(made["id"], made["voucher_no"], on, lines, narration, firm_id, client_id, created_by=by)
            server.table("gst_tds_deductions").update({"journal_entry_id": entry}).eq("id", made["id"]).eq("firm_id", firm_id).eq("client_id", client_id).execute()
    except Exception:
        _off_the_record(db, firm_id, client_id, made["id"], by)
        raise
    return {"id": made["id"], "voucher_no": made["voucher_no"], "on": on, "supplier": document.supplier, "number": document.number, "tax_paise": sum(heads.values())}


def _off_the_record(db, firm_id: str, client_id: str, deduction_id: str, by: Optional[str], put_back: Optional[Sequence[str]] = None) -> dict[str, Any]:
    try:
        gone = privileged_for(db).rpc("take_back_gst_tds_deduction", {"p_firm_id": firm_id, "p_client_id": client_id, "p_id": deduction_id, "p_by": by,
                                                                      "p_put_back": list(put_back) if put_back is not None else None}).execute().data
    except Exception as exc:  # noqa: BLE001 - a refusal of the function is a sentence, and anything else is raised as it was
        raise _refusal(exc) from exc
    return gone[0] if isinstance(gone, list) else gone


def deduct_from_a_bill(db, firm_id: str, client_id: str, gstin: Optional[str], bill_id: str, *, on: str, liable_paise: Optional[int], by: Optional[str]) -> dict[str, Any]:
    """Deduct from a supplier's bill: from all of it that is left, or from as much as is being paid."""
    deductor = the_deductor(db, firm_id, client_id, gstin)
    _checked_day(db, firm_id, client_id, deductor, on)
    bill = books.supplier_bills(db, firm_id, client_id, [bill_id], deductor.deducts_on).get(bill_id)
    if bill is None:
        raise refused("Purchase bill not found", 404)
    outside = rule.why_the_bill_is_outside(bill.facts, deductor_state=deductor.gstin[:2], deducts_on=deductor.deducts_on)
    if outside:
        raise refused(f"Bill {bill.number}: {outside[0].lower()}{outside[1:]}" if not outside.startswith("The ") else f"Bill {bill.number}: {outside}")
    if on < bill.dated:
        raise refused(f"Deducted on: bill {bill.number} is dated {day_text(bill.dated)}. For money paid before the bill, use “Deduct from an advance or an older bill”.")
    liable = bill.facts.left_paise if liable_paise is None else liable_paise
    if not 0 < liable <= bill.facts.left_paise:
        raise refused(f"Deduct from up to {rupee_text(bill.facts.left_paise)} of bill {bill.number}: that is its value without tax, less what was already deducted from." if bill.facts.left_paise else
                      f"Tax is already deducted from all of bill {bill.number}.", 422 if bill.facts.left_paise else 409)
    heads = rule.heads_on(liable, inter_state=bill.inter_state)
    if not any(heads.values()):
        raise refused("The tax on this comes to nothing.")
    document = _of_a_bill(bill)
    return _keep(db, firm_id, client_id, deductor, document, on=on, liable_paise=liable, heads=heads, moves=[Move(document, sum(heads.values()))], replaces=(),
                 narration=f"GST deducted at source from {bill.supplier} on bill {bill.number}", by=by)


def deduct_from_a_typed_document(db, firm_id: str, client_id: str, gstin: Optional[str], *, vendor_id: str, number: str, dated: str, value_paise: int, inter_state: bool, on: str,
                                 liable_paise: int, by: Optional[str]) -> dict[str, Any]:
    """Deduct from a payment whose document is not in these books: an advance, or a bill of the client's old books."""
    deductor = the_deductor(db, firm_id, client_id, gstin)
    month = _checked_day(db, firm_id, client_id, deductor, on)
    document = _typed_document(db, firm_id, client_id, vendor_id, number, dated, value_paise, inter_state, may_be_a_bill=False)
    if dated > month.end.isoformat():
        raise refused(f"Dated: the portal takes a document dated up to the end of {month.named}.")
    heads = rule.heads_on(liable_paise, inter_state=inter_state)
    if not any(heads.values()):
        raise refused("The tax on this comes to nothing.")
    return _keep(db, firm_id, client_id, deductor, document, on=on, liable_paise=liable_paise, heads=heads, moves=[Move(document, sum(heads.values()))], replaces=(),
                 narration=f"GST deducted at source from {document.supplier} on {number}", by=by)


def say_a_filed_row_again(db, firm_id: str, client_id: str, gstin: Optional[str], ids: Sequence[str], *, on: str, vendor_id: str, number: str, dated: str, value_paise: int, inter_state: bool,
                          liable_paise: int, by: Optional[str]) -> dict[str, Any]:
    """A row of an earlier month's GSTR-7 said again, whole, in this month's Table 4. The ledger moves by the difference."""
    deductor = the_deductor(db, firm_id, client_id, gstin)
    month = _checked_day(db, firm_id, client_id, deductor, on, "Corrected on")
    rows, _kept = books.deductions_of(db, firm_id, client_id, deductor.gstin)
    was = next((r for r in rule.what_stands(rows) if {d.id for d in r.of} == set(ids)), None)
    if was is None:
        raise refused("That row was corrected or taken back since. Open the month again.", 409)
    if was.first.month >= month.iso:
        raise refused(f"Corrected on: {number} was in the return of {the_month(_key_of(was.first.month)).named}, so it is corrected in a later month's.")
    document = _typed_document(db, firm_id, client_id, vendor_id, number, dated, value_paise, inter_state, may_be_a_bill=True)
    if dated > month.end.isoformat():
        raise refused(f"Dated: the portal takes a document dated up to the end of {month.named}.")
    bill_id = next((d.bill_id for d in was.of if d.bill_id), None)
    same_bill = bool(bill_id) and vendor_id == was.first.vendor_id and number.upper() == was.first.number.upper()
    bill = books.supplier_bills(db, firm_id, client_id, [str(bill_id)], deductor.deducts_on).get(str(bill_id)) if same_bill else None
    document = Document(document.vendor_id, document.supplier, document.gstin, number, dated, value_paise, inter_state, bill)
    heads = rule.heads_on(liable_paise, inter_state=inter_state)
    tax = sum(heads.values())
    before = Document(was.first.vendor_id, was.first.name, was.first.gstin, was.first.number, was.first.dated, was.first.value_paise, was.heads["igst_paise"] > 0)
    moves = [Move(document, tax - was.tax_paise)] if vendor_id == was.first.vendor_id else [Move(before, -was.tax_paise), Move(document, tax)]
    return _keep(db, firm_id, client_id, deductor, document, on=on, liable_paise=liable_paise, heads=heads, moves=moves, replaces=[d.id for d in was.of],
                 narration=f"GST deducted at source, {the_month(_key_of(was.first.month)).named} corrected: {document.supplier}, {number}", by=by)


def take_back_a_deduction(db, firm_id: str, client_id: str, deduction_id: str, by: Optional[str]) -> dict[str, Any]:
    """Take a deduction off a month that is not recorded as filed, and reverse its entry, or neither."""
    gone = _off_the_record(db, firm_id, client_id, deduction_id, by)
    entry = gone.get("journal_entry_id")
    if entry:
        try:
            phase2_journal_service.reverse_entry(db, firm_id, str(entry), str(gone["deducted_on"])[:10], narration=f"GST deduction {gone['voucher_no']} taken back", created_by=by)
        except Exception as exc:
            try:
                _off_the_record(db, firm_id, client_id, deduction_id, by, put_back=gone.get("freed") or [])
            except Exception as again:
                capture_posting_failure(again, operation="gst_tds_deductions.put_on_again", firm_id=firm_id, client_id=client_id, deduction_id=deduction_id)
                raise refused(f"{gone['voucher_no']} was taken back and its ledger entry could not be reversed. Reverse that journal from the ledger.", 502) from exc
            raise
    return {"id": deduction_id, "voucher_no": gone["voucher_no"], "client_id": client_id}


def refuse_if_gst_was_deducted(db, firm_id: str, client_id: Optional[str], bill_id: str) -> None:
    """A bill tax was deducted from is not cancelled while the deduction stands: the supplier's account would keep it with no bill behind it, and the return would name a bill the books call
    cancelled."""
    standing = books.standing_against(db, firm_id, client_id, bill_id) if client_id else []
    if not standing:
        return
    d = standing[0]
    month = the_month(_key_of(str(d["deducted_on"])[:7]))
    filed = month.key in books.months_filed(db, firm_id, str(client_id), str(d["deductor_gstin"]))
    raise refused(f"GST was deducted at source from this bill ({', '.join(str(x['voucher_no']) for x in standing)}), so it cannot be cancelled. " + (
        f"The GSTR-7 of {month.named} is recorded as filed: correct that row to nothing in a later month first." if filed else f"Take the deduction back first, in the GSTR-7 of {month.named}."), 409)


# ── A bill nothing is due on ─────────────────────────────────────────────────

def say_nothing_is_due(db, firm_id: str, client_id: str, gstin: Optional[str], bill_ids: Sequence[str], *, reason: str, note: Optional[str], by: Optional[str]) -> dict[str, Any]:
    """Record why no tax is deducted from these bills."""
    deductor = the_deductor(db, firm_id, client_id, gstin)
    if deductor.deducts_on != rule.EVERY_SUPPLY and reason in rule.NOT_DUE_FOR_A_PUBLIC_BODY_ONLY:
        raise refused("That reason is for bodies of the Government. The third proviso to Notification 50/2018 leaves out a buyer who deducts on scrap.")
    if reason == "other" and not (note or "").strip():
        raise refused("Say why no tax is due.")
    found = books.supplier_bills(db, firm_id, client_id, bill_ids, deductor.deducts_on)
    if set(found) != set(bill_ids):
        raise refused("Purchase bill not found", 404)
    taken = [b.number for b in found.values() if b.facts.already_paise]
    if taken:
        raise refused(f"Tax was already deducted from {', '.join(sorted(taken))}. Take that back first.", 409)
    server = privileged_for(db)
    dates = {str(r["id"]): str(r["bill_date"])[:10] for r in db.table("purchase_bills").select("id, bill_date").eq("firm_id", firm_id).eq("client_id", client_id).in_("id", list(bill_ids)).execute().data or []}
    for bill_id in bill_ids:
        server.table("gst_tds_not_due").upsert({"firm_id": firm_id, "client_id": client_id, "purchase_bill_id": bill_id, "bill_dated": dates[bill_id], "reason": reason,
                                                "note": (note or "").strip() or None, "said_by": by}, on_conflict="purchase_bill_id").execute()
    return {"client_id": client_id, "bills": sorted(b.number for b in found.values()), "reason": reason}


def ask_about_a_bill_again(db, firm_id: str, client_id: str, bill_id: str) -> dict[str, Any]:
    """Take back the reason recorded on a bill, so the month asks about it again."""
    named_row_ownership.purchase_bill_is_the_clients(db, firm_id, client_id, bill_id)
    privileged_for(db).table("gst_tds_not_due").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("purchase_bill_id", bill_id).execute()
    return {"client_id": client_id, "bill_id": bill_id}


# ── The return as filed ──────────────────────────────────────────────────────

def record_the_month_filed(db, firm_id: str, client_id: str, gstin: Optional[str], period: str, *, filed_on: str, arn: str, by: Optional[str]) -> dict[str, Any]:
    """Record the GSTR-7 the CA filed on the portal.  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing is sent from here."""
    deductor = the_deductor(db, firm_id, client_id, gstin)
    month = the_month(period)
    if filed_on > ist_today().isoformat():
        raise refused("Filed on: that day has not come yet.")
    if filed_on <= month.end.isoformat():
        raise refused(f"Filed on: the return for {month.named} is filed after the month ends.")
    try:
        privileged_for(db).rpc("record_gst_tds_return", {"p_firm_id": firm_id, "p_client_id": client_id, "p_deductor_gstin": deductor.gstin, "p_period": month.key, "p_filed_on": filed_on,
                                                         "p_arn": arn, "p_by": by}).execute()
    except Exception as exc:  # noqa: BLE001 - a refusal of the function is a sentence, and anything else is raised as it was
        raise _refusal(exc) from exc
    return {"gstin": deductor.gstin, "period": month.key, "month": month.named, "filed_on": filed_on, "arn": arn}


def take_back_the_filing(db, firm_id: str, client_id: str, gstin: Optional[str], period: str) -> dict[str, Any]:
    """Take off a filing recorded by mistake. A later month that already says one of its rows again has to give that back first."""
    deductor = the_deductor(db, firm_id, client_id, gstin)
    month = the_month(period)
    if month.key not in books.months_filed(db, firm_id, client_id, deductor.gstin):
        raise refused("This month is not recorded as filed.", 409)
    rows, _kept = books.deductions_of(db, firm_id, client_id, deductor.gstin)
    again = next((r for r in rule.table_4_rows(rows) if r.was and r.was.first.month == month.iso), None)
    if again:
        raise refused(f"{the_month(_key_of(again.first.month)).named} already corrects a row of this return ({again.was.first.number if again.was else ''}). Take that back first.", 409)
    privileged_for(db).table("gst_tds_returns").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("deductor_gstin", deductor.gstin).eq("period", month.key).execute()
    return {"gstin": deductor.gstin, "period": month.key, "month": month.named}


def where_it_belongs(db, firm_id: str, client_id: str, source_id: str) -> dict[str, Any]:
    """Which registration and month a ledger entry's deduction is in, or that it is a customer's, so that its row opens it."""
    found = privileged_for(db).table("gst_tds_deductions").select("id, deductor_gstin, deducted_on").eq("id", source_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or []
    if found:
        return {"kind": "deduction", "gstin": found[0]["deductor_gstin"], "period": _key_of(str(found[0]["deducted_on"])[:7])}
    found = privileged_for(db).table("gst_tds_credits").select("id, gstin").eq("id", source_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or []
    if not found:
        raise refused("Deduction not found.", 404)
    return {"kind": "credit", "gstin": found[0]["gstin"], "period": None}
