"""What a bill withholds under IT Act s.194 and its neighbours (2025 Act s.393), and the TDS register kept in step with it."""

import logging
from decimal import Decimal
from typing import Optional
from fastapi import HTTPException
from dataclasses import replace
from models.invoices import PurchaseBillIn
from core.authz import assert_client_access
from core.observability import capture_soft_failure
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from domain.tds import exchange_rate as tds_exchange_rate_rule
from services.line_item_ownership import ItemOwner
from core.ist_clock import ist_fy_label
from domain.money_sentence import rupee_text
from services.purchase_bills import bill_figures

_logger = logging.getLogger("caflow.purchase_bills")


def preview_purchase_bill_tds(*, data: PurchaseBillIn, exclude_bill_id: Optional[str], current_user: dict):
    """What this bill will withhold, computed by the code that will withhold it.

    THE POINT IS THAT IT IS THE SAME CODE. The bill editor used to compute its
    own preview in the browser — `estimateForeignTds(base, vendor.tds_rate_bps)`,
    a bare rate x base with no threshold, no s.206AA floor, no FY aggregate and
    no s.195 branch — and then subtract it to show "Net payable". The server
    decides on RESIDENCY first: a non-resident goes through s.195 (rate by
    nature of income, plus surcharge and cess, and a REFUSAL where chargeability
    or a treaty position is unknown), a resident through resolve_tds with the
    section threshold, the year's aggregate and the s.206AA floor. None of those
    inputs exists in the browser (TDS-14).

    So a sub-threshold s.194J bill previewed tax and saved zero, and a
    non-resident bill previewed a resident rate and saved base + surcharge +
    cess, or 422'd. The CA approved one number and the ledger recorded another.

    Computes nothing of its own: same _resolve_vendor_and_interstate, same
    _compute_bill_lines_and_totals, same inputs as _create_purchase_bill_core.
    Writes nothing, and the 422 a refusal raises is the SAME refusal the save
    would raise — which is the useful half, because it arrives while the CA can
    still act on it.
    """
    assert_client_access(current_user, data.client_id)
    try:
        body = data.model_dump()
        firm_id = current_user.get("firm_id") or ""
        vendor, heads, db = bill_figures._resolve_vendor_and_interstate(
            firm_id, body["client_id"], body["vendor_id"])
        dc = bill_figures._resolve_bill_currency(db, firm_id, body, current_user)
        computed = bill_figures._compute_bill_lines_and_totals(
            # The tax withheld is on the value before GST, so heads that are not known change nothing here; the save asks for the State.
            body.get("lines") or [], bool(heads.inter_state), vendor, body["bill_date"],
            firm_id, dc, db=db,
            # The bill being edited must not count itself in its own FY
            # aggregate — the same reason update_purchase_bill passes it.
            exclude_bill_id=exclude_bill_id,
            is_reverse_charge=bool(body.get("is_reverse_charge", False)),
            owner=ItemOwner(db, firm_id, body["client_id"]),
            **_own_month_of_a_late_rent_bill(body, vendor, {k: body.get(k) for k in ("rent_month_from", "rent_month_count")}),
            tds_exchange_rate=body.get("tds_exchange_rate"), tds_exchange_rate_date=body.get("tds_exchange_rate_date"),
            printed=body.get("printed"),
        )
        return {
            "taxable_amount_paise": computed["taxable_amount_paise"],
            "total_paise":          computed["total_paise"],
            "total_gst_paise":      computed["total_gst_paise"],
            # What is owed and claimed once the supplier's own figures are in it (POST-A-948).
            **{k: computed[k] for k in ("cgst_paise", "sgst_paise", "igst_paise", "round_off_paise", "tax_as_printed")},
            # Compensation cess is in total_paise and NOT in total_gst_paise
            # (Compensation Act s.8 is its own levy and s.11(2)'s proviso
            # ring-fences its credit), so the preview has to state it or the
            # CA cannot see why the total exceeds taxable + GST.
            "cess_paise":           computed["cess_paise"],
            "tds_paise":            computed["tds_paise"],
            "tds_rate_bps":         computed["tds_rate_bps"],
            "tds_section":          computed["tds_section"],
            "tds_surcharge_paise":  computed["tds_surcharge_paise"],
            "tds_cess_paise":       computed["tds_cess_paise"],
            "tds_nature_of_income": computed["tds_nature_of_income"],
            # WHY that figure, in the engine's own words. A number with no
            # reason is a number a CA cannot check, and this one moves with the
            # year's running total: the same vendor and the same amount deduct
            # differently on the bill that crosses the threshold.
            # WHY that figure. On a s.195 bill it is the basis the engine
            # resolved on (not_chargeable / treaty / act / 206aa_floor); on a
            # resident bill it is the aggregate the charge fell on and what
            # earlier bills already withheld. Whichever exists.
            "tds_basis":            computed.get("_tds_resident_reason") or computed["tds_basis"],
            "tds_citation":         computed.get("_tds_citation"),
            # What the year's aggregate demanded and this bill was too small to
            # withhold. It is not lost — the next bill to the same payee
            # re-charges it — but the CA is told rather than left to infer it
            # from a net payable of nil. s.201(1A) runs at 1% a month until it
            # is deducted.
            "tds_shortfall_paise":  computed.get("_tds_shortfall_paise", 0),
            # "month" for rent (s.194-I, POST-A-723), whose limit is a month's: a shortfall is recovered only by a later rent bill for
            # the same month, so the screen says that and not "the next bill".
            "tds_aggregate_period": computed.get("_tds_aggregate_period", "year"),
            "tds_by_month":         computed.get("tds_by_month"),
            "net_payable_paise":    computed["net_payable_paise"],
            # The same figures in the bill's own currency, so a foreign bill's
            # "net payable" is not reconstructed in the browser from an INR
            # deduction and a rate — which is a second conversion, at a rate the
            # server has already frozen.
            "txn_currency":         dc.currency,
            "txn_total":            computed["txn_total"],
            "txn_net_payable":      computed["txn_net_payable"],
            # Which rate the tax was worked at, and which one the law names (POST-A-859). None on a rupee bill and for a resident supplier.
            "tds_exchange_rate_note": tds_exchange_rate_rule.said(
                rate=computed["tds_exchange_rate"], rate_date=computed["tds_exchange_rate_date"], bill_date=body["bill_date"],
                is_foreign=dc.is_foreign, vendor=vendor, bill_rate=dc.rate),
        }
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "preview_purchase_bill_tds")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="preview the TDS on this bill")) from e


def _the_tds_withheld_there(printed: Optional[dict], tds_paise: int) -> None:
    """A bill that comes from other books was paid net of the tax withheld there (POST-B-175), so ours must be the same or the bill waits."""
    there = (printed or {}).get("tds_paise")
    if there is not None and int(there) != tds_paise:
        raise HTTPException(status_code=422, detail=(
            f"The TDS on this bill works out to {rupee_text(tds_paise)} here and {rupee_text(int(there))} was withheld in the books it comes from. Check the "
            f"supplier's TDS section and PAN, and that their earlier bills of the year are here."))


def _currency_for_the_tax(dc, vendor: dict, bill_date: str, rate, rate_date: Optional[str]):
    """The bill's currency at the rate its TDS is worked at: the recorded one, or `dc` itself where none is (POST-A-859)."""
    wrong = tds_exchange_rate_rule.problem(rate=rate, rate_date=rate_date, bill_date=str(bill_date), is_foreign=dc.is_foreign, vendor=vendor)
    if wrong:
        raise HTTPException(status_code=422, detail=wrong)
    if rate in (None, ""):
        return dc
    return replace(dc, rate=Decimal(str(rate)), rate_date=str(rate_date)[:10])


def _tds_rate_after_the_edit(data: dict, row: dict) -> dict:
    """The rate of the tax a draft will have after an edit: the pair the edit sends, else the pair the bill already records."""
    source = data if "tds_exchange_rate" in data or "tds_exchange_rate_date" in data else row
    return {k: source.get(k) for k in ("tds_exchange_rate", "tds_exchange_rate_date")}


def _rent_months_after_the_edit(data: dict, row: dict) -> dict:
    """The rent months a draft will have after an edit (POST-A-723): the pair the edit sends, else the pair the bill already records.
    A draft whose date moves keeps its recorded months; one that recorded none is for its new date's month."""
    if "rent_month_from" in data or "rent_month_count" in data:
        return {"rent_month_from": data.get("rent_month_from"), "rent_month_count": data.get("rent_month_count")}
    return {"rent_month_from": row.get("rent_month_from"), "rent_month_count": row.get("rent_month_count")}


def _own_month_of_a_late_rent_bill(after: dict, vendor: dict, months: dict) -> dict:
    """A rent bill that came late and names no month is for the month of the supplier's invoice, and not for the month it was booked in (s.194-I is tested on
    each month's rent, POST-A-723 and POST-A-964). Every other bill keeps `months` as they are."""
    from domain.tds.section_rates import is_monthly
    if (months.get("rent_month_from") or not after.get("supplier_invoice_date") or not vendor.get("tds_applicable")
            or not is_monthly(vendor.get("tds_section"), ist_fy_label(str(after["bill_date"])[:10]))):
        return months
    return {"rent_month_from": f"{str(after['supplier_invoice_date'])[:7]}-01", "rent_month_count": 1}


def _refuse_rent_months_where_the_section_is_not_rent(month_from, month_count, period: str, section: Optional[str]) -> None:
    """The months a bill's rent is for are asked only where its TDS is tested a month at a time, which is s.194-I's (POST-A-723). Sent
    for any other supplier they would be stored and mean nothing, so the request is refused in words."""
    if (month_from is not None or month_count is not None) and period != "month":
        raise HTTPException(status_code=422, detail=(
            "The months a bill's rent is for are recorded only for a resident supplier whose TDS section is rent (s.194-I); "
            f"this supplier's is {('s.' + section) if section else 'not set, or TDS does not apply'}. Leave the rent months out."))


def _sync_tds_register(db, firm_id: str, bill: dict) -> dict:
    """Keep tds_deductions in step with one bill, and RETURN what it found.

    Deliberately never raises: a bill that received and posted its journal
    correctly must not be rolled back because its register row could not be
    written. tds_register_service logs loudly and the row is repaired on the
    next transition of the same bill.

    The return value was previously discarded — this function was declared
    `-> None`, so the `statutory_gaps` sync_for_bill computes reached nothing
    and nothing else in the backend read them. Found by driving a client with
    foreign suppliers through a year: five gap codes were being computed and
    thrown away on every bill. Payroll's equivalent has always reached its
    caller (services/payroll/run_builder.py returns `{**run, "statutory_gaps": ...}`); this
    is the same shape for the same reason.
    """
    try:
        from services.tds_register_service import sync_for_bill
        vendor: dict = {}
        if bill.get("vendor_id"):
            # residential_status / country_of_residence / tax_identification
            # _number decide whether this deduction belongs in 26Q or 27Q and
            # what the 27Q deductee row must carry — migration 308.
            # firm_id added here too: this read had only .eq("id", ...), which
            # is the one query shape CLAUDE.md says never to write.
            got = (db.table("vendors")
                   .select("id, name, pan, residential_status, "
                           "country_of_residence, tax_identification_number, "
                           "no_pe_declaration_on_file, no_pe_declaration_on, "
                           "no_pe_declaration_by")
                   .eq("id", bill["vendor_id"]).eq("firm_id", firm_id)
                   .limit(1).execute().data) or []
            vendor = got[0] if got else {}
        return sync_for_bill(db, firm_id, bill.get("client_id", ""), bill, vendor) or {}
    except Exception as e:                                      # noqa: BLE001
        _logger.error("TDS register sync failed for bill %s: %s", bill.get("id"), e)
        capture_soft_failure(e, operation="tds_register_sync")
    # A failed sync is reported as a synced=False result rather than silence:
    # the caller shows the CA that the register is out of step with the bill.
    return {"synced": False, "reason": "the TDS register could not be updated"}
