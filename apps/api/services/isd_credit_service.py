"""What an Input Service Distributor changes in the returns of the client's other registrations (POST-B-102).

A REGISTRATION THAT RECEIVES. Table 4(A)(4) of its GSTR-3B is its ISD invoices less its ISD credit notes, in the month whose GSTR-2B shows them: the month of a GSTR-6 filed by the 13th, and
the next one for a GSTR-6 filed later (Rule 60(7)(ii)). A document whose GSTR-6 is not recorded as filed is named and not counted, because the recipient has not received it.

A REGISTRATION THAT PASSES CREDIT ON (Rule 54(1A)). Its invoice to the distributor goes in its GSTR-1 "to transmit the same to the ISD", and is no outward supply and no turnover (CBIC
Circular 260/06/2026-GST, Sr. 5). The portal fills Table 3.1(a) from that return, which is what takes the credit out of its ledger, so both returns carry it here. Integrated tax is
the exception and is named instead: the portal's GSTR-1 manual offers "Intra-State supplies attracting IGST" only where reverse charge is ticked, which this invoice is not, and no text
read says how it is entered.

BOTH ASK THE OPEN SCOPE (`gst_registration_scope`). With none open a build is for the client as a whole: it reads the distributor's own bills, and a document between two registrations
would be the same credit a second time.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Mapping, Optional, Sequence

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from domain.gst import isd, registrations as reg
from domain.gst.classifier import TransactionForClassification, classify_transaction
from domain.gst.gstr1_builder import InvoiceForGSTR1, InvoiceLine
from domain.gst.gstr3b_computer import CreditFromDistributors, SalesTransaction
from domain.money_sentence import rupee_text
from services import gst_registration_scope

#: How far back a document may be dated and still arrive in this return: section 16(4) closes a year's credit on 30 November of the next.
_LOOK_BACK_DAYS = 750


@dataclass(frozen=True)
class DistributedToUs:
    credit: Optional[CreditFromDistributors] = None
    documents: list[dict] = field(default_factory=list)
    #: issued by a distributor kept here whose GSTR-6 is not recorded as filed
    waiting: list[dict] = field(default_factory=list)


def _signed(row: Mapping) -> tuple[isd.Credit, isd.Credit]:
    e, i = isd.Credit.of(row, "eligible_"), isd.Credit.of(row, "ineligible_")
    return (isd.NIL.less(e), isd.NIL.less(i)) if row["kind"] == isd.CREDIT_NOTE else (e, i)


def credit_from_distributors(db, firm_id: str, client_id: str, months: Sequence[str], end: str) -> DistributedToUs:
    """The credit the open scope's registration received from distributors in these months (MMYYYY), and what is on its way."""
    scope = gst_registration_scope.current()
    if scope is None or scope.registration_type not in reg.FILES_GSTR1_AND_3B:
        return DistributedToUs()
    since = (date.fromisoformat(end) - timedelta(days=_LOOK_BACK_DAYS)).isoformat()
    server = privileged_for(db)
    rows = fetch_all(lambda: server.table("isd_documents").select(
        "id, origin, isd_gstin, period, kind, document_no, document_date, eligible_igst_paise, eligible_cgst_paise, eligible_sgst_paise, eligible_cess_paise, ineligible_igst_paise, "
        "ineligible_cgst_paise, ineligible_sgst_paise, ineligible_cess_paise").eq("firm_id", firm_id).eq("client_id", client_id).eq("recipient", scope.gstin)
        .is_("cancelled_at", "null").gte("document_date", since).lte("document_date", end), label="isd_documents.received_by")
    if not rows:
        return DistributedToUs()
    issued = sorted({str(r["period"]) for r in rows if r["origin"] == "issued"})
    filed = {(str(r["isd_gstin"]), str(r["period"])): date.fromisoformat(str(r["filed_on"])[:10]) for r in fetch_all_in(
        lambda: server.table("isd_returns").select("id, isd_gstin, period, filed_on").eq("firm_id", firm_id).eq("client_id", client_id), "period", issued,
        label="isd_returns.of_the_senders")} if issued else {}
    here, waiting = [], []
    for r in sorted(rows, key=lambda x: (str(x["document_date"])[:10], str(x["document_no"]))):
        day = filed.get((str(r["isd_gstin"]), str(r["period"])))
        if r["origin"] == "received":
            month: Optional[str] = str(r["period"])
        else:
            month = isd.gstr2b_month(day) if day else None
        if month is None:
            waiting.append(_told(r))
        elif month in months:
            here.append(r)
    if not here:
        return DistributedToUs(waiting=waiting)
    eligible, ineligible = isd.credit_total(_signed(r)[0] for r in here), isd.credit_total(_signed(r)[1] for r in here)
    whole = eligible.plus(ineligible)
    return DistributedToUs(CreditFromDistributors(whole.igst, whole.cgst, whole.sgst, whole.cess, ineligible.igst, ineligible.cgst, ineligible.sgst, ineligible.cess),
                           [_told(r) for r in here], waiting)


def _told(row: Mapping) -> dict:
    e, i = _signed(row)
    return {"id": str(row["id"]), "document_no": row["document_no"], "document_date": str(row["document_date"])[:10], "kind": row["kind"], "isd_gstin": row["isd_gstin"],
            "eligible": e.columns(), "ineligible": i.columns(), "total_paise": e.plus(i).total, "origin": row["origin"], "period": row["period"]}


def not_here_yet(waiting: Sequence[Mapping]) -> Optional[str]:
    """What a GSTR-3B says of distributed credit it does not carry, or None."""
    if not waiting:
        return None
    numbers = isd.named_people([str(w["document_no"]) for w in waiting])
    return (f"{rupee_text(sum(int(w['total_paise']) for w in waiting))} was distributed to this registration ({numbers}) and the distributor's GSTR-6 is not recorded as filed, so it is not "
            "in this return. Record that GSTR-6 first. One filed after the 13th reaches the next month's GSTR-2B and goes in that month's return.")


# ── Credit passed on (Rule 54(1A)) ───────────────────────────────────────────

@dataclass(frozen=True)
class PassedOn:
    """The Rule 54(1A) documents of the scope's registration: the ones both returns carry, and the ones that pass integrated tax, which are named."""
    carried: list[dict] = field(default_factory=list)
    integrated: list[dict] = field(default_factory=list)

    @property
    def tax_paise(self) -> int:
        """The central and State tax in Table 3.1(a) that no ledger account holds, invoices less credit notes."""
        return sum((-1 if r["kind"] == isd.CREDIT_NOTE else 1) * (int(r["cgst_paise"] or 0) + int(r["sgst_paise"] or 0)) for r in self.carried)


def credit_passed_on(db, firm_id: str, client_id: str, start: str, end: str) -> PassedOn:
    scope = gst_registration_scope.current()
    if scope is None or not gst_registration_scope.ledger_is_shared():
        return PassedOn()
    rows = fetch_all(lambda: privileged_for(db).table("isd_transfers").select(
        "id, isd_gstin, kind, document_no, document_date, taxable_paise, igst_paise, cgst_paise, sgst_paise, cess_paise, items").eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("from_gstin", scope.gstin).is_("cancelled_at", "null").gte("document_date", start).lte("document_date", end), label="isd_transfers.passed_on")
    rows = sorted(rows, key=lambda r: (str(r["document_date"])[:10], str(r["document_no"])))
    return PassedOn([r for r in rows if not int(r["igst_paise"] or 0)], [r for r in rows if int(r["igst_paise"] or 0)])


def _items(row: Mapping) -> list[InvoiceLine]:
    return [InvoiceLine(hsn_sac_code=str(i.get("hsn_sac") or ""), description="Input service credit to ISD", quantity=0, unit=None, rate_paise=0,
                        taxable_paise=int(i.get("taxable_paise") or 0), gst_rate=int(i.get("gst_rate_bps") or 0) / 100, cgst_paise=int(i.get("cgst_paise") or 0),
                        sgst_paise=int(i.get("sgst_paise") or 0), igst_paise=int(i.get("igst_paise") or 0), cess_paise=int(i.get("cess_paise") or 0)) for i in row.get("items") or []]


def as_gstr1_documents(passed: PassedOn) -> list[InvoiceForGSTR1]:
    """The carried documents as GSTR-1's own: an ordinary invoice to the distributor's GSTIN in this State, or a credit note to it."""
    out = []
    for r in passed.carried:
        kind = "credit_note" if r["kind"] == isd.CREDIT_NOTE else "sales_invoice"
        state, taxable = str(r["isd_gstin"])[:2], int(r["taxable_paise"] or 0)
        cgst, sgst, cess = int(r["cgst_paise"] or 0), int(r["sgst_paise"] or 0), int(r["cess_paise"] or 0)
        category = classify_transaction(TransactionForClassification(
            id=str(r["id"]), transaction_type=kind, party_gstin=r["isd_gstin"], is_interstate=False, taxable_amount_paise=taxable, supply_type="taxable", invoice_type="Regular",
            place_of_supply=state, invoice_value_paise=taxable + cgst + sgst + cess, transaction_date=str(r["document_date"])[:10], igst_paise=0))
        out.append(InvoiceForGSTR1(
            id=str(r["id"]), transaction_type=kind, reference_no=str(r["document_no"]), transaction_date=str(r["document_date"])[:10], party_gstin=r["isd_gstin"],
            party_name="Input Service Distributor", place_of_supply=state, is_interstate=False, taxable_amount_paise=taxable, cgst_paise=cgst, sgst_paise=sgst, igst_paise=0, cess_paise=cess,
            is_reverse_charge=False, invoice_type="Regular", supply_type="taxable", gst_invoice_category=category, original_invoice_ref=None, original_invoice_date=None, lines=_items(r)))
    return out


def as_3b_sales(passed: PassedOn) -> list[SalesTransaction]:
    return [SalesTransaction(transaction_type="credit_note" if r["kind"] == isd.CREDIT_NOTE else "sales_invoice", taxable_amount_paise=int(r["taxable_paise"] or 0),
                             cgst_paise=int(r["cgst_paise"] or 0), sgst_paise=int(r["sgst_paise"] or 0), igst_paise=0, cess_paise=int(r["cess_paise"] or 0), supply_type="taxable",
                             is_reverse_charge=False) for r in passed.carried]


def passed_on_sentence(passed: PassedOn) -> Optional[str]:
    """What a return says of the Rule 54(1A) documents it carries."""
    if not passed.carried:
        return None
    numbers = isd.named_people([str(r["document_no"]) for r in passed.carried])
    return (f"{numbers} {'passes' if len(passed.carried) == 1 else 'pass'} credit of {rupee_text(abs(passed.tax_paise))} to the Input Service Distributor (Rule 54(1A)). It is declared so "
            "that the distributor receives it, and is not a supply or turnover (CBIC Circular 260/06/2026-GST).")


def said_of_a_distributor(received: DistributedToUs, passed: PassedOn, owed_paise: int) -> list[str]:
    """What a GSTR-3B says of the credit a distributor sent this registration, of what it took back past the month's credit, and of what this registration handed to one."""
    said = []
    if received.documents:
        total = sum(int(d["total_paise"]) for d in received.documents)
        numbers = isd.named_people([str(d["document_no"]) for d in received.documents])
        said.append(f"{rupee_text(abs(total))} {'came from' if total >= 0 else 'was taken back by'} an Input Service Distributor ({numbers}), in Table 4(A)(4). Where this registration makes exempt "
                    "supplies too, it is part of the input tax Rule 42 is worked on (CBIC Circular 260/06/2026-GST, clarification 4).")
    if owed_paise:
        said.append(f"The distributor took back {rupee_text(owed_paise)} more than the credit this month has, so that much is added to the tax to pay (Rule 39(1)(n)(ii)).")
    handed = passed_on_sentence(passed)
    return [*said, handed] if handed else said


def integrated_tax_sentence(row: Mapping) -> str:
    """Why a document that passes integrated tax is in neither return's figures."""
    return (f"{row['document_no']} passes integrated tax of {rupee_text(int(row['igst_paise'] or 0))} to the distributor in this State. The portal offers integrated tax on an invoice inside one "
            "State only where reverse charge is ticked, which this is not, and no text read here says how it is entered. Decide how to declare it, in the GSTR-1 and in Table 3.1(a).")
