"""IT Act §43B(h) — the working, DERIVED from the purchase ledger.

WHAT WAS WRONG (PUR-15)

    `/accounting/msme-tracker` asked the CA to type each bill in again —
    supplier name, invoice number, invoice date, amount, whether the agreement
    was written, and the payment date — into `public.msme_payments`, over
    PostgREST, and then computed the whole statutory rule in TypeScript.

    Three things follow from that and all three are defects. The figure is a
    RE-KEYING of data the books already hold, so it drifts the moment a bill is
    corrected or a payment is recorded through the ordinary path. `rbac()`
    never runs on a direct PostgREST write. And a §43B(h) disallowance decided
    in the browser is business logic in the frontend, which this codebase does
    not do.

WHAT THIS DOES INSTEAD

    Reads `purchase_bills`, their `purchase_payment_allocations`, and
    `vendors.msme_status` — and hands them to `domain/income_tax/section_43b_h`,
    which holds the rule. Nothing is typed twice and nothing drifts: correct a
    bill and the disallowance changes with it.

    `public.msme_payments` is gone: unread and unwritten since this module
    replaced it, and dropped by migration 842 (17-12-2026, POST-B-306).

THE ONE THING IT STORES

    On a bill carried over from another system, the deduction an earlier return
    disallowed (`record_earlier_disallowance`, migration 871): a fact about a
    return prepared elsewhere, which no row here could show.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This computes a working for the
    # tax computation. It files nothing.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_today
from domain.accounting import opening_documents as _opening
from domain.income_tax import msmed_interest as _msmed
from domain.income_tax import section_43b_h as rule
from domain.money_sentence import rupee_text
from services import carried_over_voucher_service, journal_party_service
from services.bill_payments import iso_day, paid_or_deducted_by_bill, set_off_by_a_note

_logger = logging.getLogger("caflow.tax.msme_43bh")

#: A bill is a §43B(h) candidate only once it is a real liability. A draft is
#: not payable and a cancelled one is not owed, so neither can be late.
LIVE_STATUSES = ("received", "partially_paid", "paid")


class MSME43BHError(Exception):
    """The working cannot be built."""


def _bills(db, firm_id: str, client_id: str) -> list[dict]:
    """Every live bill — EXCEPT the ones carried over from the old system.

    s.43B(h) disallows a DEDUCTION claimed in this previous year. An opening
    bill's expense was claimed in a year whose return was prepared elsewhere, so
    adding it back here would tax the client on a deduction their own books
    never took. The other direction, an earlier year's disallowance coming back
    when the bill is paid here, is `_carried_over_answer`'s (POST-B-124).
    """
    return _opening.without_carried_over(fetch_all(
        lambda: (db.table("purchase_bills")
                 .select("id, bill_no, bill_date, supplier_invoice_date, vendor_id, status, "
                         "total_paise, taxable_amount_paise, tds_paise, "
                         "ineligible_itc_igst_paise, ineligible_itc_cgst_paise, "
                         "ineligible_itc_sgst_paise, is_opening")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .in_("status", list(LIVE_STATUSES))),
        label="msme_43bh.purchase_bills"))


def _vendors(db, firm_id: str, client_id: str) -> dict:
    rows = fetch_all(
        lambda: (db.table("vendors")
                 .select("id, name, msme_status, msmed_agreement_days")
                 .eq("firm_id", firm_id).eq("client_id", client_id)),
        label="msme_43bh.vendors")
    return {str(r.get("id")): r for r in rows}


def _capitalised(db, firm_id: str, client_id: str) -> set:
    """Bills that became a fixed asset (migration 343's `purchase_bill_id`).

    Nothing was DEDUCTED on those — the cost sits on the balance sheet and only
    the depreciation is claimed — so §43B(h) has nothing to disallow. The
    MSMED §15 obligation to pay is unaffected, which is why they are reported
    rather than dropped.
    """
    rows = fetch_all(
        lambda: (db.table("fixed_assets").select("id, purchase_bill_id")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .is_("deleted_at", "null")
                 .not_.is_("purchase_bill_id", "null")),
        label="msme_43bh.fixed_assets")
    return {str(r.get("purchase_bill_id")) for r in rows
            if r.get("purchase_bill_id")}


def _carried_over_bills(db, firm_id: str, client_id: str, vendors: dict) -> list[dict]:
    """The bills brought over from the client's old system that s.43B(h) can reach: dated in a year it applies to, and not of a supplier the
    books record as neither micro nor small. Each with the disallowance the CA stated on it, if any."""
    rows = fetch_all(
        lambda: (db.table("purchase_bills")
                 .select("id, bill_no, bill_date, vendor_id, total_paise, is_opening, disallowed_43b_h_paise")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .is_("deleted_at", "null").in_("status", list(LIVE_STATUSES))),
        label="msme_43bh.carried_over_bills")
    out = []
    for r in rows:
        dated, vendor = iso_day(r.get("bill_date")), vendors.get(str(r.get("vendor_id"))) or {}
        if not _opening.carried_over(r) or dated is None or rule.fy_of(dated) < rule.FIRST_FY:
            continue
        status, stated = vendor.get("msme_status"), r.get("disallowed_43b_h_paise")
        if stated is None and status is not None and status not in rule.COVERED_STATUSES:
            continue
        out.append({"bill_id": str(r.get("id")), "bill_no": r.get("bill_no"), "bill_date": dated.isoformat(),
                    "bill_financial_year": rule.fy_of(dated), "vendor_id": r.get("vendor_id"),
                    "vendor_name": str(vendor.get("name") or r.get("vendor_id") or "—"), "msme_status": status,
                    "total_paise": int(r.get("total_paise") or 0), "disallowed_paise": None if stated is None else int(stated)})
    out.sort(key=lambda r: (r["bill_date"], str(r["bill_no"] or "")))
    return out


def _carried_over_answer(carried: list[dict], pays: dict, financial_year: str) -> tuple[int, list[str]]:
    """What the carried-over bills give back this year, written onto each, and a sentence for what the books cannot say about the rest."""
    total = 0
    for row in carried:
        if row["disallowed_paise"] is None:
            continue
        row |= rule.carried_over_release(
            disallowed_paise=row["disallowed_paise"], owed_paise=row["total_paise"], bill_date=date.fromisoformat(row["bill_date"]),
            payments=pays.get(row["bill_id"]) or (), financial_year=financial_year)
        total += row["allowed_this_year_paise"]
    unsaid = [r for r in carried if r["disallowed_paise"] is None and r["bill_financial_year"] < financial_year]
    own_year = [r for r in carried if r["bill_financial_year"] == financial_year]
    gaps = []
    if unsaid:
        gaps.append(f"{len(unsaid)} bill(s) carried over from the client's old system do not say whether the return for their own year disallowed "
                    "them under s.43B(h). One that was disallowed comes back as a deduction in the year it is paid. Enter the amount disallowed "
                    "on each, or 0 where nothing was, in the list of carried-over bills on this screen.")
    if own_year:
        gaps.append(f"{len(own_year)} carried-over bill(s) are dated in FY {financial_year} itself. The books hold what is owed on them and not the "
                    "deduction claimed, so if one was not paid within the MSMED s.15 limit, its disallowance is the CA's to add.")
    return total, gaps


def record_earlier_disallowance(db, *, firm_id: str, client_id: str, bill_id: str, disallowed_paise: Optional[int]) -> dict:
    """State the deduction an earlier return disallowed on a carried-over bill, or take the statement back with None. Returns what was held."""
    found = (db.table("purchase_bills").select("id, bill_no, bill_date, total_paise, is_opening, disallowed_43b_h_paise")
             .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", bill_id).is_("deleted_at", "null").limit(1).execute()).data or []
    if not found:
        raise HTTPException(status_code=404, detail="Bill not found.")
    bill = found[0]
    if not _opening.carried_over(bill):
        raise HTTPException(status_code=422, detail=(
            f"Bill {bill.get('bill_no')} is recorded in these books, so its disallowance is worked out from its own dates. This is stated only on a "
            "bill carried over from another system."))
    dated, total = iso_day(bill.get("bill_date")), int(bill.get("total_paise") or 0)
    if disallowed_paise and (dated is None or rule.fy_of(dated) < rule.FIRST_FY):
        raise HTTPException(status_code=422, detail=(
            f"Section 43B(h) begins with FY {rule.FIRST_FY}, so nothing on a bill dated before that year was disallowed under it."))
    if disallowed_paise is not None and disallowed_paise > total:
        raise HTTPException(status_code=422, detail=f"The deduction disallowed cannot be more than the {rupee_text(total)} owed on the bill.")
    # On the server's own client: an issued bill's row is not a signed-in session's to edit (migration 541).
    (privileged_for(db).table("purchase_bills").update({"disallowed_43b_h_paise": disallowed_paise})
     .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", bill_id).execute())
    return {"bill_no": bill.get("bill_no"), "disallowed_43b_h_paise": bill.get("disallowed_43b_h_paise")}


def for_financial_year(db, firm_id: str, client_id: str,
                       financial_year: str,
                       bank_rate_bps: Optional[int] = None,
                       bank_rate_since_bps: Optional[int] = None) -> dict:
    """The §43B(h) working for one previous year, and what §16 charges on it.

    Every live bill is read, not only the year's own: an EARLIER year's bill
    paid late during this year comes back as a deduction now, and a bill of
    this year paid next year is disallowed now. Both need the whole ledger.

    `bank_rate_bps` is the RBI Bank Rate over the delay, which nothing here
    holds — it moves by notification partway through a year. Omitting it still
    produces the §16 working (which bills are accruing, from when, over how
    many monthly rests) with the charge itself refused and NAMED.
    """
    rows = _bills(db, firm_id, client_id)
    vendors = _vendors(db, firm_id, client_id)
    carried_over = _carried_over_bills(db, firm_id, client_id, vendors)
    pays = paid_or_deducted_by_bill(db, firm_id, client_id, [*(str(r.get("id")) for r in rows), *(r["bill_id"] for r in carried_over if r["disallowed_paise"])])
    capitalised = _capitalised(db, firm_id, client_id)
    # THE DAY MSMED §15 ACTUALLY RUNS FROM, where the books hold one (PUR-25,
    # migration 393). §2(b)'s Explanation makes the day of acceptance the day
    # of ACTUAL DELIVERY — a goods receipt — or, where the buyer objected in
    # writing, the day the objection was removed. Read ONCE for the whole
    # client rather than per bill: this walks every live bill, and a per-bill
    # lookup would be a Singapore-to-Mumbai round trip each.
    #
    # A bill with no order, or an order with no receipt, is simply absent and
    # `section_43b_h.compute` falls back to the bill date, saying so on that
    # bill rather than on every answer.
    from services.purchase_cycle_service import acceptance_dates_by_bill
    accepted = acceptance_dates_by_bill(db, firm_id, client_id)

    bills = []
    for r in rows:
        v = vendors.get(str(r.get("vendor_id"))) or {}
        blocked = (int(r.get("ineligible_itc_igst_paise") or 0)
                   + int(r.get("ineligible_itc_cgst_paise") or 0)
                   + int(r.get("ineligible_itc_sgst_paise") or 0))
        bills.append(rule.Bill(
            bill_id=str(r.get("id")),
            bill_no=r.get("bill_no"),
            vendor_id=r.get("vendor_id"),
            vendor_name=str(v.get("name") or r.get("vendor_id") or "—"),
            msme_status=v.get("msme_status"),
            bill_date=iso_day(r.get("bill_date")), invoice_date=iso_day(r.get("supplier_invoice_date")),
            total_paise=int(r.get("total_paise") or 0),
            # What is CLAIMED: the taxable value, plus tax §17(5) blocked
            # (which is not credit and so is expensed or capitalised).
            # Creditable GST is not a deduction and is deliberately out.
            deductible_paise=int(r.get("taxable_amount_paise") or 0) + blocked,
            tds_paise=int(r.get("tds_paise") or 0),
            agreed_days=v.get("msmed_agreement_days"),
            payments=tuple(pays.get(str(r.get("id"))) or ()),
            capitalised=str(r.get("id")) in capitalised,
            acceptance_date=iso_day(accepted.get(str(r.get("id")))),
        ))

    # Oldest first — a reader following the year through wants them in order.
    # The key is coalesced because bill_date is read through _iso and can be
    # None, and comparing None to a date raises TypeError in Python where
    # Postgres sorted it happily.
    bills.sort(key=lambda b: (b.bill_date or date.min, b.bill_no or ""))

    result = rule.compute(bills, financial_year=financial_year, today=ist_today())
    out = result.to_dict()
    # Form 3CD clause 22(ii) and (iii), and clause 26(A): what the audit report asks of the same bills (POST-A-867).
    out["clause_22"] = rule.clause_22_limbs(result)
    out["earlier_disallowance_unpaid_paise"] = sum(b.still_disallowed_paise for b in result.bills)
    out["source"] = ("derived from purchase_bills, purchase_payment_allocations, "
                     "vendors.msme_status and goods_receipt_notes.received_on")

    # MSMED §16 — THE DEBT, WHICH IS A DIFFERENT NUMBER FROM THE DISALLOWANCE
    # (PUR-15's remaining half). §43B(h) defers a deduction; §16 makes the buyer
    # liable to the SUPPLIER for compound interest with monthly rests at three
    # times the RBI Bank Rate, and §23 then disallows that interest outright.
    # A working that reports only the add-back reports the smaller figure.
    #
    # It rides on the SAME `result` rather than re-reading anything: §16's
    # clock starts at the appointed day, which is exactly `outcome.due_by`, so
    # `late_amounts` reads the §43B(h) outcome instead of restating §15.
    #
    # THE RATE IS THE ONE SUPPLIED, OR THE RBI'S OWN NOTICES rest by rest. A
    # rest after the day those notices were last read takes the rate recorded
    # for the days since, and waits for one where there is none (POST-A-998). See domain/income_tax/msmed_interest.py.
    by_id = {b.bill_id: b for b in bills}
    late: list = []
    for outcome in result.bills:
        bill = by_id.get(outcome.bill_id)
        if bill is not None:
            late.extend(_msmed.late_amounts(bill, outcome))
    out["msmed_interest"] = _msmed.compute(
        late, financial_year=financial_year, bank_rate_bps=bank_rate_bps, bank_rate_since_bps=bank_rate_since_bps).to_dict()
    # THE OTHER DIRECTION ON A CARRIED-OVER BILL (ACC-14, POST-B-124). Its expense was claimed in a year whose return was prepared elsewhere, so
    # it is out of the computation above; but what that return disallowed comes back when it is paid here. The CA states the amount on the
    # bill (migration 871). A bill with nothing stated is NAMED: a nil would read as "none".
    if carried_over:
        released, gaps = _carried_over_answer(carried_over, pays, financial_year) if out["applicable"] else (0, [])
        out["carried_over_bills"] = carried_over
        out["carried_over_allowed_paise"] = released
        out["allowed_on_payment_paise"] += released
        out["earlier_disallowance_unpaid_paise"] += sum(r.get("left_paise") or 0 for r in carried_over
                                                        if out["applicable"] and r["bill_financial_year"] < financial_year)
        out["gaps"] = [*out["gaps"], *gaps]
    old = carried_over_voucher_service.of_the_period(db, firm_id, client_id, *fy_bounds(financial_year), ("Purchase",)) if out["applicable"] else 0
    if old:
        out["gaps"] = [*out["gaps"], f"{old} purchase voucher{'' if old == 1 else 's'} of FY {financial_year} came from the client's old books as "
                                     f"{'an entry' if old == 1 else 'entries'}, and which payment settled which bill is not kept for "
                                     f"{'it' if old == 1 else 'them'}. A small supplier paid late there is not in this working: take it from the old books."]
    by_journal = len(journal_party_service.bills_settled_by_journal(db, firm_id, client_id, ist_today().isoformat())
                     & {b.bill_id for b in result.bills}) if out["applicable"] else 0
    if by_journal:
        out["gaps"] = [*out["gaps"], f"{by_journal} bill{' was' if by_journal == 1 else 's were'} settled wholly or partly by a manual journal. A journal does not say "
                                     f"whether the supplier was paid or the sum was given up, so what it settled is counted here as not paid. Where it was a payment or a "
                                     f"set-off, take it out of the disallowance."]
    by_note = len(set_off_by_a_note(db, firm_id, [b.bill_id for b in result.bills])) if out["applicable"] else 0
    if by_note:
        out["gaps"] = [*out["gaps"], f"{by_note} bill{' was' if by_note == 1 else 's were'} settled wholly or partly by what was left of a debit note on another of the "
                                     f"supplier's bills. No money moved on it, so what it settled is counted here as not paid. Where you take a set-off as payment, take it out of "
                                     f"the disallowance."]
    out["ca_review_required"] = True
    return out
