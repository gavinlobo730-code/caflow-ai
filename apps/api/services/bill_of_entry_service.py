"""Reads a Bill of Entry, and posts what customs assessed (PUR-18).

The domain rule is `domain/gst/bill_of_entry.py`; this file fetches its inputs
and writes. Nothing here decides which figure is credit and which is cost.

WHAT THE JOURNAL LOOKS LIKE AND WHY

    Dr GST Input Credit - IGST            the creditable integrated tax
    Dr Compensation Cess Input Credit     the creditable cess
    Dr <the duty account the CA names>    basic customs duty + surcharge +
                                          other levies + any blocked tax
        Cr <the account it was paid from> the whole assessment

    NO ACCOUNTS PAYABLE LEG. The supplier is not owed this money — customs is,
    and it is paid before the goods are cleared (Customs Act s.47). Debiting
    Trade Payables here would net the duty off what the supplier is owed, which
    is what putting the assessment on the purchase bill does wrong.

    The credit legs use the SAME system keys the purchase path uses, so an
    import's credit lands in the same ledger as every other input tax and
    `_gl_gst_movements` can see it. `gst_cess_input` rather than the GST input
    account for cess: the proviso to s.11(2) of the Compensation Act lets cess
    credit pay only cess, and migration 374 gave it its own ledger for exactly
    that reason.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from domain.accounting import journal_source
from domain.day_text import day_text
from domain.gst import bill_of_entry as boe
from domain.gst import bill_of_entry_lines as boe_lines
from domain.gst import customs_deferral, tax_control_accounts
from services import landed_cost_service

_logger = logging.getLogger("caflow.bill_of_entry")

def _first(rows) -> Optional[dict]:
    rows = rows or []
    return rows[0] if rows else None


def get(db, firm_id: str, be_id: str, *, client_id: str) -> dict:
    """The Bill of Entry, or the 404 "Bill of Entry not found." unless it is THIS client's.

    `client_id` has no default and is filtered on: the routes assert the caller's access to the client they NAMED and then act
    through the privileged client, so a read by id and firm alone let a member assigned to one client edit, post (a journal in the
    other client's books) or delete another client's Bill of Entry by naming their own client beside the other's id. A missing
    Bill and one in another client answer with the same words."""
    row = _first(db.table("bills_of_entry").select(
        "id, firm_id, client_id, be_number, be_date, port_code, vendor_id, "
        "purchase_bill_id, assessable_value_paise, basic_customs_duty_paise, "
        "social_welfare_surcharge_paise, other_duty_paise, igst_paise, "
        "cess_paise, ineligible_igst_paise, ineligible_cess_paise, is_sez, "
        "payment_account_id, duty_expense_account_id, status, "
        "journal_entry_id, notes, created_at, created_by, posted_at, "
        "posted_by, deleted_at, is_deferred, deferral_class, returned_for_payment_on, duty_due_on, tax_waiting_account_id, duty_paid_on, "
        "duty_paid_from_account_id, duty_interest_paise, duty_interest_account_id, duty_payment_reference, duty_payment_journal_id")
        .eq("id", be_id).eq("firm_id", firm_id).eq("client_id", client_id)
        .limit(1).execute().data)
    if not row or row.get("deleted_at"):
        raise HTTPException(status_code=404, detail="Bill of Entry not found.")
    return row


def lines_of(db, firm_id: str, client_id: str, be_ids: list[str]) -> dict[str, list[dict]]:
    """The items of these Bills of Entry, in the order they were entered (POST-B-197)."""
    out: dict[str, list[dict]] = {}
    if be_ids:
        for line in fetch_all(
                lambda: db.table("bill_of_entry_lines").select(
                    "id, bill_of_entry_id, position, invoice_serial_no, item_serial_no, description, hsn_code, quantity, uqc, assessable_value_paise, "
                    "basic_customs_duty_paise, social_welfare_surcharge_paise, other_duty_paise, igst_paise, cess_paise, ineligible_igst_paise, "
                    "ineligible_cess_paise, purchase_bill_line_id")
                .eq("firm_id", firm_id).eq("client_id", client_id).in_("bill_of_entry_id", be_ids),
                key="id", label="bill_of_entry_lines"):
            out.setdefault(str(line["bill_of_entry_id"]), []).append(line)
    for lines in out.values():
        lines.sort(key=lambda r: (int(r.get("position") or 0), str(r["id"])))
    return out


def lines_name_the_bills_own_lines(db, bill_id: Optional[str], lines: list[dict]) -> None:
    """404 unless every line these items name is a line of the supplier's bill the document names. The caller has asked that the bill is this client's."""
    named = sorted({str(line["purchase_bill_line_id"]) for line in lines if line.get("purchase_bill_line_id")})
    if not named:
        return
    if not bill_id:
        raise HTTPException(status_code=422, detail="Name the supplier's bill before tying an item to one of its lines.")
    found = {str(r["id"]) for r in db.table("purchase_bill_lines").select("id").eq("bill_id", bill_id).in_("id", named).execute().data or []}
    if set(named) - found:
        raise HTTPException(status_code=404, detail="That line was not found on the supplier's bill.")


def replace_lines(db, firm_id: str, client_id: str, be_id: str, lines: list[dict]) -> list[dict]:
    """Keep these items in place of the ones the document had. Refused once its duty is in the cost of goods received.

    The new ones are written before the old ones are taken off, so a failure between the two leaves too many and the document says it does not add up; the
    other order would leave none and say nothing."""
    if landed_cost_service.duty_is_in_a_receipt(db, firm_id=firm_id, be_id=be_id):
        raise HTTPException(status_code=409, detail="The goods were received with this duty in their cost, so the items cannot be changed. Reverse the goods receipt first.")
    before = [str(r["id"]) for r in lines_of(db, firm_id, client_id, [be_id]).get(be_id, [])]
    kept: list[dict] = []
    if lines:
        kept = db.table("bill_of_entry_lines").insert([{
            "firm_id": firm_id, "client_id": client_id, "bill_of_entry_id": be_id, "position": n,
            "invoice_serial_no": line.get("invoice_serial_no"), "item_serial_no": line.get("item_serial_no"),
            "description": (line.get("description") or "").strip() or None, "hsn_code": (line.get("hsn_code") or "").strip() or None,
            "quantity": line.get("quantity"), "uqc": boe_lines.unit_code(line.get("uqc")), "assessable_value_paise": line.get("assessable_value_paise") or 0,
            "basic_customs_duty_paise": line.get("basic_customs_duty_paise") or 0, "social_welfare_surcharge_paise": line.get("social_welfare_surcharge_paise") or 0,
            "other_duty_paise": line.get("other_duty_paise") or 0, "igst_paise": line.get("igst_paise") or 0, "cess_paise": line.get("cess_paise") or 0,
            "ineligible_igst_paise": line.get("ineligible_igst_paise") or 0, "ineligible_cess_paise": line.get("ineligible_cess_paise") or 0,
            "purchase_bill_line_id": line.get("purchase_bill_line_id"),
        } for n, line in enumerate(lines, start=1)]).execute().data or []
    if before:
        landed_cost_service.withdraw_duty_charges(db, firm_id=firm_id, client_id=client_id, be_id=be_id)
        db.table("bill_of_entry_lines").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq("bill_of_entry_id", be_id).in_("id", before).execute()
    return sorted(kept, key=lambda r: int(r.get("position") or 0))


#: How many of a client's bills the picker offers at a time.
BILLS_OFFERED = 50


def supplier_bills(db, firm_id: str, client_id: str, *, q: Optional[str] = None) -> dict:
    """The supplier's bills a Bill of Entry may name, newest first, with their lines. A bill carried over from the old books is left out: its goods came in there."""
    asked = db.table("purchase_bills").select("id, bill_no, our_reference, bill_date, status, vendor_id, is_opening").eq("firm_id", firm_id).eq(
        "client_id", client_id).eq("is_opening", False).neq("status", "cancelled")
    if (q or "").strip():
        asked = asked.ilike("bill_no", f"%{(q or '').strip()}%")
    rows = asked.order("bill_date", desc=True).order("id").limit(BILLS_OFFERED + 1).execute().data or []
    more, rows = len(rows) > BILLS_OFFERED, rows[:BILLS_OFFERED]
    by_bill: dict[str, list[dict]] = {}
    names: dict[str, str] = {}
    if rows:
        names = {str(v["id"]): v.get("name") or "" for v in db.table("vendors").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id).in_(
            "id", sorted({str(r["vendor_id"]) for r in rows if r.get("vendor_id")})).execute().data or []}
        for line in fetch_all(lambda: db.table("purchase_bill_lines").select("id, bill_id, description, quantity, service_catalogue_id, sort_order")
                              .in_("bill_id", [str(r["id"]) for r in rows]), key="id", label="boe.supplier_bill_lines"):
            by_bill.setdefault(str(line["bill_id"]), []).append(line)
    return {"more": more, "bills": [{
        "id": r["id"], "bill_no": r.get("bill_no") or r.get("our_reference"), "bill_date": r.get("bill_date"), "status": r.get("status"), "vendor_name": names.get(str(r.get("vendor_id"))),
        "lines": [{"id": line["id"], "description": line.get("description"), "quantity": line.get("quantity"), "is_stock": bool(line.get("service_catalogue_id"))}
                  for line in sorted(by_bill.get(str(r["id"]), []), key=lambda x: (int(x.get("sort_order") or 0), str(x["id"])))],
    } for r in rows]}


def read_as_the_rule(row: dict, lines: list[dict]) -> dict:
    """The row with everything the rule says about it, for a screen that works out nothing."""
    a = boe.assessment_of(row)
    ready = boe.readiness(row, a, lines)
    return {
        **row,
        "lines": lines,
        "total_paise": a.total_paise,
        "creditable_igst_paise": a.creditable_igst_paise,
        "creditable_cess_paise": a.creditable_cess_paise,
        "non_creditable_duty_paise": a.non_creditable_duty_paise,
        "gstr2b_section": boe.section_for(row),
        "can_post": ready.ok,
        "refusals": ready.refusals,
        "caveats": ready.caveats,
        "deferral": customs_deferral.state(row),
    }


def _live_rows(db, firm_id: str, client_id: str, *, start: Optional[str] = None, end: Optional[str] = None, on: str = "be_date") -> list[dict]:
    """The live rows, the window measured on the document's own date or on the day a deferred duty was paid."""
    def _q():
        q = (db.table("bills_of_entry").select(
                "id, firm_id, client_id, be_number, be_date, port_code, "
                "vendor_id, purchase_bill_id, assessable_value_paise, "
                "basic_customs_duty_paise, social_welfare_surcharge_paise, "
                "other_duty_paise, igst_paise, cess_paise, "
                "ineligible_igst_paise, ineligible_cess_paise, is_sez, "
                "payment_account_id, duty_expense_account_id, status, "
                "journal_entry_id, notes, created_at, created_by, posted_at, "
                "posted_by, deleted_at, is_deferred, deferral_class, returned_for_payment_on, duty_due_on, tax_waiting_account_id, duty_paid_on, "
                "duty_paid_from_account_id, duty_interest_paise, duty_interest_account_id, duty_payment_reference, duty_payment_journal_id")
             .eq("firm_id", firm_id).eq("client_id", client_id)
             .is_("deleted_at", "null"))
        if start:
            q = q.gte("duty_paid_on" if on == "duty_paid_on" else "be_date", start)
        if end:
            q = q.lte("duty_paid_on" if on == "duty_paid_on" else "be_date", end)
        return q

    return fetch_all(_q, key="id", label="bills_of_entry")


def listing(db, firm_id: str, client_id: str, *, start: Optional[str] = None,
            end: Optional[str] = None) -> list[dict]:
    """Every live Bill of Entry for a client, newest first, with the rule's
    own reading of each attached."""
    rows = _live_rows(db, firm_id, client_id, start=start, end=end)
    lines = lines_of(db, firm_id, client_id, [str(r["id"]) for r in rows])
    out = [read_as_the_rule(r, lines.get(str(r["id"]), [])) for r in rows]
    out.sort(key=lambda r: (str(r.get("be_date") or ""), str(r.get("id"))),
             reverse=True)
    return out


def for_period(db, firm_id: str, client_id: str, start: str, end: str) -> list[dict]:
    """POSTED bills of entry whose tax became credit in a period — what the return declares.

    Only posted ones. A draft has no journal behind it, and Table 4(A)(1)
    claiming credit the ledger does not carry is the books-vs-ledger difference
    this whole return exists to avoid.

    The day is the document's own, except where the duty was deferred: then it is the day the duty was paid, which is when the ledger took the credit
    too (`customs_deferral.credit_day`, CGST Act s.16(2)(c)).
    """
    rows = [r for r in _live_rows(db, firm_id, client_id, start=start, end=end) if not customs_deferral.is_deferred(r)]
    rows += [r for r in _live_rows(db, firm_id, client_id, start=start, end=end, on="duty_paid_on") if customs_deferral.is_deferred(r)]
    return [r for r in rows if r.get("status") == "posted"]


def tax_waiting_for_payment(db, firm_id: str, client_id: str, start: str, end: str) -> int:
    """The tax on Bills of Entry of this period whose duty was still unpaid when it ended, so it is in no line of this return."""
    waiting = 0
    for r in _live_rows(db, firm_id, client_id, start=start, end=end):
        day = customs_deferral.credit_day(r)
        if customs_deferral.is_deferred(r) and r.get("status") == "posted" and (day is None or day.isoformat() > end):
            a = boe.assessment_of(r)
            waiting += a.creditable_igst_paise + a.creditable_cess_paise
    return waiting


def waiting_sentence(db, firm_id: str, client_id: str, start: str, end: str) -> Optional[str]:
    """The same, as the return says it; None where nothing waits."""
    waiting = tax_waiting_for_payment(db, firm_id, client_id, start, end)
    return customs_deferral.waiting_sentence(waiting) if waiting else None


def credit_legs(pjs, db, firm_id: str, client_id: str, row: dict, assessment: boe.Assessment) -> list[dict]:
    """The input-credit debits of a Bill of Entry: when it is posted, or when a deferred duty is paid."""
    lines: list[dict] = []
    if assessment.creditable_igst_paise:
        lines.append({
            # The SAME resolution every other input-tax leg uses, so an import's credit lands in a ledger `_gl_gst_movements` reads:
            # the chart's own IGST input ledger, or the one that takes all three heads (POST-B-176).
            "account_id": pjs.gst_input_ledger(db, firm_id, client_id, "IGST"),
            "debit_paise": assessment.creditable_igst_paise,
            "credit_paise": 0,
            # CGST Act s.2(62)(a) with Rule 36(1)(d).
            "narration": f"IGST on Bill of Entry {row.get('be_number')}",
        })
    if assessment.creditable_cess_paise:
        lines.append({
            # Its OWN ledger, never the GST input account: the proviso to
            # s.11(2) of the Compensation Act lets cess credit pay only cess,
            # and migration 374 gave it a name that avoids the "GST Input"
            # substring for exactly that reason.
            "account_id": pjs._find_account(db, firm_id, client_id,
                                            "%Compensation Cess Input Credit%",
                                            system_key="gst_cess_input"),
            "debit_paise": assessment.creditable_cess_paise,
            "credit_paise": 0,
            "narration": f"Compensation cess on Bill of Entry {row.get('be_number')}",
        })
    return lines


def _the_two_accounts_fit(db, firm_id: str, row: dict) -> None:
    """A deferred duty is owed in a liability and its tax waits in an asset. A tax that waited in an input ledger would be counted as credit already."""
    ids = [str(x) for x in (row.get("payment_account_id"), row.get("tax_waiting_account_id")) if x]
    found = {str(a["id"]): a for a in db.table("chart_of_accounts").select("id, account_name, account_type, system_account_key")
             .eq("firm_id", firm_id).in_("id", ids).execute().data or []}
    owed, waits = found.get(str(row.get("payment_account_id"))) or {}, found.get(str(row.get("tax_waiting_account_id"))) or {}
    if str(owed.get("account_type")) != "Liability":
        raise HTTPException(status_code=422, detail="A deferred duty is owed to Customs, so the account it is owed in must be a liability.")
    if waits and (str(waits.get("account_type")) != "Asset" or tax_control_accounts.is_input_ledger(waits)):
        raise HTTPException(status_code=422, detail="The account the tax waits in must be an asset that is not one of the input tax credit ledgers.")


def post(db, firm_id: str, be_id: str, *, client_id: str, actor_id: Optional[str] = None) -> dict:
    """Post the assessment to the ledger.

    # CA REVIEW REQUIRED — the CA confirms the figures before this is called.
    # Nothing here transmits anything to any portal.
    """
    row = get(db, firm_id, be_id, client_id=client_id)
    if row.get("status") == "posted":
        raise HTTPException(
            status_code=409,
            detail="This Bill of Entry is already posted. A correction is a "
                   "reversal, never a second posting.")

    assessment = boe.assessment_of(row)
    ready = boe.readiness(row, assessment, lines_of(db, firm_id, client_id, [be_id]).get(be_id, []))
    if not ready.ok:
        raise HTTPException(status_code=422, detail=" ".join(ready.refusals))
    deferred = customs_deferral.is_deferred(row)
    if deferred:
        _the_two_accounts_fit(db, firm_id, row)

    # `client_id` is the keyword the caller named and the read above filtered on, so it IS the Bill's client.
    be_date = str(row.get("be_date"))

    # BOTH PERIOD QUESTIONS. `validate_posting_date` is the FIRM's financial-year
    # switch and takes no client_id, so it cannot know that this client's
    # GSTR-3B for the month is already filed — and a Bill of Entry IS a
    # document that feeds a return: its IGST is Table 4(A)(1).
    from services.period_validation_service import period_validation_service
    from services import period_lock_service
    period_validation_service.validate_posting_date(firm_id, be_date)
    period_lock_service.assert_open(db, firm_id, client_id, be_date, only_in_gstr3b=True)

    from services.phase2_journal_service import phase2_journal_service as pjs

    lines: list[dict] = []
    if deferred:
        # The tax is not credit until the duty is paid (CGST Act s.16(2)(c)), so it waits in the account the CA named and
        # `customs_duty_service.pay` moves it into the input ledgers on that day.
        waiting = assessment.creditable_igst_paise + assessment.creditable_cess_paise
        if waiting:
            lines.append({"account_id": row.get("tax_waiting_account_id"), "debit_paise": waiting, "credit_paise": 0,
                          "narration": f"Tax on Bill of Entry {row.get('be_number')}, credit when the duty is paid"})
    else:
        lines.extend(credit_legs(pjs, db, firm_id, client_id, row, assessment))
    if assessment.non_creditable_duty_paise:
        lines.append({
            # The CA's own account. Not resolved by name: AS-2 paragraph 6 puts
            # this in the cost of purchase and which head that is depends on
            # what was imported.
            "account_id": row.get("duty_expense_account_id"),
            "debit_paise": assessment.non_creditable_duty_paise,
            "credit_paise": 0,
            "narration": "Customs duty and surcharge (not input tax)",
        })
    lines.append({
        "account_id": row.get("payment_account_id"),
        "debit_paise": 0,
        "credit_paise": assessment.total_paise,
        "narration": f"{'Owed' if deferred else 'Paid'} to customs on Bill of Entry {row.get('be_number')}",
    })

    journal_id = pjs._create_journal(
        db, firm_id, client_id, be_date,
        reference_no=f"BOE-{row.get('be_number')}",
        narration=(f"Bill of Entry {row.get('be_number')} dated {day_text(be_date)}"
                   + (f" at {row.get('port_code')}" if row.get("port_code") else "")),
        entry_type="Journal" if deferred else "Payment",
        lines=lines,
        source_type=journal_source.BILL_OF_ENTRY,
        source_id=be_id,
        created_by=actor_id,
        # Two ports can give one number on one day, and the reference above does not carry the port.
        must_match=f"Bill of Entry {row.get('be_number')}",
    )

    from datetime import datetime, timezone
    updated = (db.table("bills_of_entry")
               .update({"status": "posted", "journal_entry_id": journal_id,
                        "posted_at": datetime.now(timezone.utc).isoformat(),
                        "posted_by": actor_id})
               .eq("id", be_id).eq("firm_id", firm_id).eq("client_id", client_id).execute().data)
    return _first(updated) or {**row, "status": "posted",
                               "journal_entry_id": journal_id}
