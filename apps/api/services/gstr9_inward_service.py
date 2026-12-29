"""What FORM GSTR-9's Part VI needs from the books: Tables 15, 16 and 18 (POST-B-098). `domain/gst/gstr9_inward.py` is the rule.

Read-only. The year's purchases are added up in the database (`gstr9_inward_by_code`, migration 970), so what crosses the wire is a row for each code, unit and
rate and never a year of bills.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Mapping, Optional

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_today
from domain.currency import lines_in_rupees
from domain.gst import gstr9_inward as rule
from domain.gst import hsn_digits, inward_untaxed
from services import client_gst_registration_service, gst_registration_scope, itc_04_service


def _groups(db, firm_id: str, client_id: str, first: str, last: str) -> list[rule.InwardGroup]:
    registration = gst_registration_scope.current()
    rows = privileged_for(db).rpc("gstr9_inward_by_code", {
        "p_firm_id": firm_id, "p_client_id": client_id, "p_from": first, "p_to": last, "p_gstin": registration.gstin if registration else None,
        "p_is_main": gst_registration_scope.is_main()}).execute().data or []
    return [rule.InwardGroup(
        hsn=r.get("hsn"), unit=r.get("unit"), gst_rate_bps=None if r.get("gst_rate_bps") is None else int(r["gst_rate_bps"]), quantity=Decimal(str(r.get("quantity") or 0)),
        taxable_paise=int(r.get("taxable_paise") or 0), igst_paise=int(r.get("igst_paise") or 0), cgst_paise=int(r.get("cgst_paise") or 0),
        sgst_paise=int(r.get("sgst_paise") or 0), cess_paise=int(r.get("cess_paise") or 0)) for r in rows]


def _from_composition_suppliers(db, firm_id: str, client_id: str, first: str, last: str) -> int:
    """The value of the year's bill lines that say their supplier is under the composition scheme, less what went back on a bill that is wholly such a supplier's."""
    lines = fetch_all(lambda: db.table("purchase_bill_lines").select(
        "id, bill_id, taxable_amount_paise, purchase_bills!inner(id, registration_gstin, is_opening, txn_currency, txn_taxable, taxable_amount_paise)")
        .eq("untaxed_kind", inward_untaxed.COMPOSITION).eq("purchase_bills.firm_id", firm_id).eq("purchase_bills.client_id", client_id)
        .in_("purchase_bills.status", ["received", "partially_paid", "paid"]).gte("purchase_bills.bill_date", first).lte("purchase_bills.bill_date", last),
        key="id", label="gstr9.composition_lines")
    mine = [ln for ln in lines if not (ln.get("purchase_bills") or {}).get("is_opening")
            and gst_registration_scope.belongs_here((ln.get("purchase_bills") or {}).get("registration_gstin"))]
    bills = {str(ln["bill_id"]) for ln in mine}
    back = fetch_all_in(lambda: db.table("debit_notes").select("id, purchase_bill_id, taxable_amount_paise, total_gst_paise")
                        .eq("firm_id", firm_id).eq("client_id", client_id).eq("status", "issued"), "purchase_bill_id", bills, key="id",
                        label="gstr9.composition_returns") if bills else []
    return sum(lines_in_rupees.amount_in_rupees(ln.get("purchase_bills") or {}, ln.get("taxable_amount_paise")) for ln in mine) - sum(int(n.get("taxable_amount_paise") or 0) for n in back if not int(n.get("total_gst_paise") or 0))


def _approval(db, firm_id: str, client_id: str, first: date, last: date) -> list[dict]:
    if not gst_registration_scope.is_main():
        return []
    challans = fetch_all(lambda: db.table("delivery_challans").select(
        "id, document_no, document_date, reason, status, received_back_on, sales_invoice_id, taxable_paise, igst_paise, cgst_paise, sgst_paise, cess_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).eq("reason", "sale_on_approval").lte("document_date", last.isoformat()),
        key="id", label="gstr9.challans_on_approval")
    sold = {str(c["sales_invoice_id"]) for c in challans if c.get("sales_invoice_id")}
    invoices = fetch_all_in(lambda: db.table("client_sales_invoices").select("id, invoice_date").eq("firm_id", firm_id).eq("client_id", client_id), "id", sold, key="id",
                            label="gstr9.invoices_on_approval") if sold else []
    return rule.on_approval_past_180_days(challans, {str(i["id"]): date.fromisoformat(str(i["invoice_date"])[:10]) for i in invoices}, first, last, ist_today())


def _digits(db, firm_id: str, client_id: str, first: str) -> Optional[int]:
    from services.client_gst_turnover_service import turnover_governing_period
    aato = turnover_governing_period(db, firm_id, client_id, first)
    return hsn_digits.required_digits(aato, is_b2b=True, period_start=first).digits if aato is not None else None


def part_vi(db, firm_id: str, client_id: str, *, financial_year: str, gstin: str, stated: Mapping[str, Optional[Mapping[str, int]]]) -> rule.PartVI:
    first, last = fy_bounds(financial_year)
    a, b = date.fromisoformat(str(first)[:10]), date.fromisoformat(str(last)[:10])
    out = rule.PartVI()
    out.tables["15"] = rule.table_15(stated, out.gaps)
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin):
        composition = _from_composition_suppliers(db, firm_id, client_id, a.isoformat(), b.isoformat())
        approval = _approval(db, firm_id, client_id, a, b)
        groups = _groups(db, firm_id, client_id, a.isoformat(), b.isoformat())
        main = gst_registration_scope.is_main()
    deemed = [d for d in itc_04_service.statement(db, firm_id, client_id, financial_year).get("deemed_supplies") or []
              if a.isoformat() <= str(d.get("supplied_on")) <= b.isoformat()] if main else []
    out.tables["16"] = rule.table_16(composition_paise=composition, deemed=deemed, approval=approval)
    if len(client_gst_registration_service.held(db, firm_id, client_id)) > 1:
        out.notes.append("Delivery challans and Bills of Entry name no registration, so Tables 16B and 16C and any import in Table 18 are with the main registration.")
    out.hsn = rule.table_18(groups, financial_year=financial_year, digits=_digits(db, firm_id, client_id, a.isoformat()), gaps=out.gaps, notes=out.notes)
    return out
