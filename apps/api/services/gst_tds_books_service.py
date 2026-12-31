"""What the books hold for tax deducted at source under GST (POST-B-102): the bills a deductor may have to deduct from, and what it has deducted. Reads only.

WHICH BILLS. Those the client received under its registrations in the deductor's own State: section 51's tax goes to that State, and a purchase made in another State belongs to that State's
deductor. The database picks them (migration 1004, `bills_a_gst_deductor_may_deduct_from`), because a client's bills are many and the ones nobody has answered for are few.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Optional, Sequence

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import fy_bounds, ist_fy_label, preceding_fy
from domain.currency.lines_in_rupees import in_rupees as lines_in_rupees
from domain.gst import gst_tds as rule, registrations as reg

#: The list a person works through stops here, and the screen says how many there are in all.
BILLS_SHOWN = 200


@dataclass(frozen=True)
class OpenBills:
    """The bills nobody has deducted from in full or answered for, oldest first."""
    asked: list[str]
    asked_in_all: int
    no_code: list[str]
    no_code_in_all: int
    no_gstin: int


def buying_registrations(held: Sequence[reg.Registration], deductor: reg.Registration) -> list[reg.Registration]:
    """The registrations of the deductor's State that buy. An office with no other registration there buys under the deductor's own number."""
    here = [r for r in held if r.gstin[:2] == deductor.gstin[:2]]
    return [r for r in here if r.registration_type in reg.FILES_GSTR1_AND_3B | {reg.COMPOSITION}] or [deductor]


def bills_since(deducts_on: Optional[str], month_start: date) -> str:
    """How far back a bill nobody has answered for is still asked about: the year before the month's own, and never before the deduction began."""
    return max(fy_bounds(preceding_fy(ist_fy_label(month_start.isoformat())))[0], rule.deducts_from(deducts_on).isoformat())


def open_bills(db, firm_id: str, client_id: str, deductor: reg.Registration, held: Sequence[reg.Registration], start: date, end: date) -> OpenBills:
    ours = buying_registrations(held, deductor)
    scrap = deductor.deducts_on == rule.METAL_SCRAP
    got: Any = privileged_for(db).rpc("bills_a_gst_deductor_may_deduct_from", {
        "p_firm_id": firm_id, "p_client_id": client_id, "p_registrations": [r.gstin for r in ours], "p_unnamed": any(reg.belongs_to(None, r, list(held)) for r in ours),
        "p_state": deductor.gstin[:2], "p_from": bills_since(deductor.deducts_on, start), "p_month_start": start.isoformat(), "p_to": end.isoformat(),
        "p_codes": list(rule.SCRAP_CODES) if scrap else None, "p_mixed": list(rule.MIXED_CODES) if scrap else None, "p_limit": BILLS_SHOWN}).execute().data or {}
    got = got[0] if isinstance(got, list) and got else got
    return OpenBills([str(i) for i in got.get("asked") or []], int(got.get("asked_in_all") or 0), [str(i) for i in got.get("no_code") or []], int(got.get("no_code_in_all") or 0),
                     int(got.get("no_gstin") or 0))


# ── One bill, as the section reads it ────────────────────────────────────────

@dataclass(frozen=True)
class SupplierBill:
    id: str
    vendor_id: str
    supplier: str
    number: str
    dated: str
    value_paise: int
    outstanding_paise: int
    in_rupees: bool
    reverse_charge: bool
    inter_state: bool
    facts: rule.BillFacts

    def on_screen(self, deductor: reg.Registration) -> dict[str, Any]:
        f = self.facts
        return {"id": self.id, "vendor_id": self.vendor_id, "number": self.number, "dated": self.dated, "supplier": self.supplier, "supplier_gstin": f.supplier_gstin, "value_paise": self.value_paise,
                "liable_paise": f.liable_paise, "left_paise": f.left_paise, "inter_state": self.inter_state, "tax": rule.heads_on(f.left_paise, inter_state=self.inter_state),
                "over_the_limit": f.over_the_limit_alone, "in_part": f.already_paise > 0, "unsure": f.unsure and deductor.deducts_on == rule.METAL_SCRAP,
                "note": rule.REVERSE_CHARGE_NOTE if self.reverse_charge else None}


def supplier_bills(db, firm_id: str, client_id: str, bill_ids: Sequence[str], deducts_on: Optional[str]) -> dict[str, SupplierBill]:
    """These bills with their suppliers, their taxed lines and what already stands deducted from each."""
    rows = fetch_all_in(lambda: db.table("purchase_bills").select(
        "id, vendor_id, bill_no, our_reference, bill_date, supplier_invoice_date, is_reverse_charge, is_interstate, taxable_amount_paise, igst_paise, cgst_paise, sgst_paise, total_paise, "
        "outstanding_paise, txn_currency, txn_taxable")
        .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"), "id", list(bill_ids), label="gst_tds.bills")
    ids = [str(r["id"]) for r in rows]
    lines: dict[str, list[dict]] = {}
    for ln in fetch_all_in(lambda: db.table("purchase_bill_lines").select("id, bill_id, hsn_sac, gst_rate_bps, taxable_amount_paise"), "bill_id", ids, label="gst_tds.bill_lines"):
        lines.setdefault(str(ln["bill_id"]), []).append(ln)
    vendors = {str(v["id"]): v for v in fetch_all_in(lambda: db.table("vendors").select("id, name, gstin").eq("firm_id", firm_id).eq("client_id", client_id), "id",
                                                    sorted({str(r["vendor_id"]) for r in rows if r.get("vendor_id")}), label="gst_tds.vendors")}
    already: dict[str, int] = {}
    for d in fetch_all_in(lambda: privileged_for(db).table("gst_tds_deductions").select("id, purchase_bill_id, liable_paise").eq("firm_id", firm_id).eq("client_id", client_id)
                          .is_("cancelled_at", "null").is_("replaced_by", "null"), "purchase_bill_id", ids, label="gst_tds.already"):
        already[str(d["purchase_bill_id"])] = already.get(str(d["purchase_bill_id"]), 0) + int(d["liable_paise"])
    return {str(r["id"]): _bill(r, vendors.get(str(r.get("vendor_id"))) or {}, lines.get(str(r["id"]), ()), already.get(str(r["id"]), 0), deducts_on) for r in rows}


def _bill(row: Mapping, vendor: Mapping, lines: Sequence[Mapping], already: int, deducts_on: Optional[str]) -> SupplierBill:
    igst, inside = int(row.get("igst_paise") or 0), int(row.get("cgst_paise") or 0) + int(row.get("sgst_paise") or 0)
    inter = igst > 0 or (not inside and bool(row.get("is_interstate")))
    gstin = str(vendor.get("gstin") or "").strip().upper()
    liable, unsure = rule.liable_value(lines_in_rupees(row, lines), deducts_on)
    dated = str(row.get("supplier_invoice_date") or row.get("bill_date"))[:10]
    return SupplierBill(
        id=str(row["id"]), vendor_id=str(row.get("vendor_id") or ""), supplier=str(vendor.get("name") or ""), number=str(row.get("bill_no") or row.get("our_reference") or ""), dated=dated,
        value_paise=int(row.get("total_paise") or 0), outstanding_paise=int(row.get("outstanding_paise") or 0), in_rupees=str(row.get("txn_currency") or "INR").upper() == "INR",
        reverse_charge=bool(row.get("is_reverse_charge")), inter_state=inter,
        facts=rule.BillFacts(dated=dated, supplier_gstin=gstin, place_of_supply="" if inter or not inside else gstin[:2], liable_paise=liable, already_paise=already, unsure=unsure))


# ── What was deducted ────────────────────────────────────────────────────────

def deductions_of(db, firm_id: str, client_id: str, deductor_gstin: Optional[str] = None) -> tuple[list[rule.Deducted], dict[str, dict]]:
    """Every deduction on record that was not taken back, and each one's own row. Few: a person recorded each."""
    def query():
        q = (privileged_for(db).table("gst_tds_deductions").select(
            "id, deductor_gstin, voucher_no, vendor_id, deductee_gstin, purchase_bill_id, document_no, document_date, document_value_paise, deducted_on, liable_paise, igst_paise, cgst_paise, "
            "sgst_paise, is_amendment, replaced_by, journal_entry_id").eq("firm_id", firm_id).eq("client_id", client_id).is_("cancelled_at", "null"))
        return q.eq("deductor_gstin", deductor_gstin) if deductor_gstin else q
    rows = fetch_all(query, label="gst_tds_deductions.live")
    names = _vendor_names(db, firm_id, client_id, {str(r["vendor_id"]) for r in rows})
    found = [rule.Deducted(
        id=str(r["id"]), on=str(r["deducted_on"])[:10], vendor_id=str(r["vendor_id"]), gstin=str(r["deductee_gstin"]), name=names.get(str(r["vendor_id"]), ""), number=str(r["document_no"]),
        dated=str(r["document_date"])[:10], value_paise=int(r["document_value_paise"]), liable_paise=int(r["liable_paise"]), igst_paise=int(r.get("igst_paise") or 0),
        cgst_paise=int(r.get("cgst_paise") or 0), sgst_paise=int(r.get("sgst_paise") or 0), bill_id=str(r["purchase_bill_id"]) if r.get("purchase_bill_id") else None,
        amendment=bool(r.get("is_amendment")), replaced_by=str(r["replaced_by"]) if r.get("replaced_by") else None) for r in rows]
    return sorted(found, key=lambda d: (d.on, d.gstin, d.number, d.id)), {str(r["id"]): r for r in rows}


def standing_against(db, firm_id: str, client_id: str, bill_id: str) -> list[dict]:
    """The deductions that stand against a bill today. One a later month brought to nothing is none."""
    return (privileged_for(db).table("gst_tds_deductions").select("id, voucher_no, deductor_gstin, deducted_on").eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("purchase_bill_id", bill_id).is_("cancelled_at", "null").is_("replaced_by", "null").gt("liable_paise", 0).order("voucher_no").execute().data or [])


def months_filed(db, firm_id: str, client_id: str, deductor_gstin: str) -> dict[str, dict]:
    """Each month (MMYYYY) whose GSTR-7 is recorded as filed."""
    return {str(r["period"]): {"filed_on": str(r["filed_on"])[:10], "arn": r.get("arn")} for r in fetch_all(
        lambda: privileged_for(db).table("gst_tds_returns").select("id, period, filed_on, arn").eq("firm_id", firm_id).eq("client_id", client_id).eq("deductor_gstin", deductor_gstin),
        label="gst_tds_returns.filed")}


def answers_for_bills(db, firm_id: str, client_id: str, start: str, end: str) -> list[dict]:
    """The bills of these days that a person said need no deduction, with why."""
    said = fetch_all(lambda: privileged_for(db).table("gst_tds_not_due").select("id, purchase_bill_id, bill_dated, reason, note").eq("firm_id", firm_id).eq("client_id", client_id)
                     .gte("bill_dated", start).lte("bill_dated", end), label="gst_tds_not_due.of_a_month")
    bills = {str(b["id"]): b for b in fetch_all_in(lambda: db.table("purchase_bills").select("id, vendor_id, bill_no, our_reference").eq("firm_id", firm_id).eq("client_id", client_id),
                                                  "id", [str(s["purchase_bill_id"]) for s in said], label="gst_tds.answered_bills")}
    names = _vendor_names(db, firm_id, client_id, {str(b["vendor_id"]) for b in bills.values() if b.get("vendor_id")})
    out = []
    for s in said:
        bill = bills.get(str(s["purchase_bill_id"])) or {}
        out.append({"bill_id": str(s["purchase_bill_id"]), "number": str(bill.get("bill_no") or bill.get("our_reference") or ""), "dated": str(s["bill_dated"])[:10],
                    "supplier": names.get(str(bill.get("vendor_id")), ""), "reason": s["reason"], "words": rule.NOT_DUE.get(s["reason"], s["reason"]), "note": s.get("note")})
    return sorted(out, key=lambda r: (r["dated"], r["number"]))


def _vendor_names(db, firm_id: str, client_id: str, ids) -> dict[str, str]:
    return {str(v["id"]): str(v.get("name") or "") for v in fetch_all_in(lambda: db.table("vendors").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id), "id", sorted(ids),
                                                                        label="gst_tds.vendor_names")}
