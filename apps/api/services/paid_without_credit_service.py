"""The reads behind "paid, and no credit yet" (POST-B-231). `domain/gst/paid_without_credit.py` is the rule and the words.

NO SECOND MATCHER. The bills and the verdict on each come from `itc_time_bar_service.judge_the_months`, the pass the section 16(4) list and the GSTR-3B build run, over the
reconciled months of the year asked for and the year before it, because a bill of March is paid in April. The database hands over only the bills the pass could withhold, so what
is read is in proportion to the answer. The payments are then read for those bills alone, in both of the shapes a payment settles a bill.
"""
from __future__ import annotations

from datetime import date

from core.ist_clock import fy_bounds
from domain.gst import isd
from domain.gst import itc_time_bar as bar
from domain.gst import paid_without_credit as rule
from services import itc_time_bar_service
from services.bill_payments import paid_or_deducted_by_bill


def for_year(db, firm_id: str, client_id: str, financial_year: str, *, as_of: date) -> dict:
    first, last = (date.fromisoformat(d) for d in fy_bounds(financial_year))
    window = bar.window_between(date(first.year - 1, 4, 1), last, as_of=as_of)
    nothing = {"count": 0, "credit_paise": 0}
    if window is None:
        return rule.report([], financial_year=financial_year, unpaid=nothing, not_compared=[], unexamined=0)
    months = itc_time_bar_service.judge_the_months(db, firm_id, client_id, window)
    bills = {b["id"]: b for b in months.judged.bills}
    withheld = [v for v in months.verdicts if v.verdict in rule.WHY and v.document_id in bills]
    payments = paid_or_deducted_by_bill(db, firm_id, client_id, [v.document_id for v in withheld])
    rows, unpaid = [], dict(nothing)
    for v in withheld:
        bill = bills[v.document_id]
        paid, last_day = rule.paid_between(payments.get(v.document_id) or [], first, last)
        if paid <= 0:
            unpaid = {"count": unpaid["count"] + 1, "credit_paise": unpaid["credit_paise"] + v.withheld_total_paise}
            continue
        who = bill.get("vendor_id")
        rows.append(rule.PaidBill(bill_id=v.document_id, bill_no=v.label, bill_date=str(bill.get("bill_date") or ""), supplier_id=str(who or ""), supplier=v.supplier,
                                  gstin=months.judged.gstins.get(who) or "", verdict=v.verdict, reason=v.reason, credit_missing_paise=v.withheld_total_paise, paid_paise=paid,
                                  last_paid_on=last_day))
    apart = [isd.not_compared_here(months.at_a_distributor)] if months.at_a_distributor else []
    return rule.report(rows, financial_year=financial_year, unpaid=unpaid, also_said=apart, not_compared=[rule.month_words(p) for p in months.unreconciled], unexamined=len(months.judged.unexamined))
