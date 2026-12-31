"""A line's value and tax, the vendor and State the tax follows, and a bill's totals in rupees whatever currency its lines are in."""

from decimal import Decimal
from typing import Any, Optional
from fastapi import HTTPException
from domain.purchases import supplier_date
from domain.gst.uqc import recorded as unit_recorded
from domain.sales import inclusive_price
from domain.gst import compensation_cess, printed_figures
from core.authz import assert_client_access
from services import document_registration
from services import vendor_tds
from services.line_item_ownership import ItemOwner, check as check_items_are_the_clients
from domain.gst import place_of_supply as _pos
from domain.money_sentence import rupee_text
from models.purchase_bill_requests import BillInclusiveRateIn
from services.purchase_bills import bill_tds


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _compute_line_gst(
    taxable_paise: int,
    gst_rate_bps: int,
    is_interstate: bool,
) -> tuple[int, int, int]:
    """
    Compute CGST, SGST, IGST in integer paise.
    IGST Act §§7-8: Intra-state → CGST+SGST; Inter-state → IGST.
    """
    if is_interstate:
        igst = (taxable_paise * gst_rate_bps) // 10000
        return 0, 0, igst
    # Compute the FULL tax first, then split into CGST + SGST so their sum
    # equals what the same supply would attract as IGST — identical to the
    # sales-side fix in routers/sales_invoices.py. Splitting the rate first
    # and flooring each half independently lost up to 1 paise per line for
    # odd tax amounts, and was badly wrong for odd-bps rates (0.25% → 25 bps,
    # half=12 bps → ₹24 instead of ₹25 per ₹10,000), systematically
    # understating ITC on purchases. SGST carries any odd paise.
    full_gst = (taxable_paise * gst_rate_bps) // 10000
    cgst = full_gst // 2
    sgst = full_gst - cgst
    return cgst, sgst, 0


def _get_state_code_from_gstin(gstin: Optional[str]) -> Optional[str]:
    if gstin and len(gstin) >= 2:
        return gstin[:2]
    return None


def bill_inclusive_rate(*, data: BillInclusiveRateIn, current_user: dict):
    """The unit rate before GST that a GST-inclusive figure on a supplier's bill stands for, with the line it gives, as the
    bill will compute it (POST-A-587). A CA keying a bill often has only the printed total, tax in.

    THE SAME RULE AS THE SALES INVOICE'S, NOT A SECOND ONE. `domain/sales/inclusive_price` values a line as the quantity
    times the rate, truncated, and takes the full tax rounded down to the paisa before halving it, and `create_purchase_bill`
    values a bill line the same way (`_compute_line_gst`), so its answer is the bill's own line; a test creates a bill at
    the answered rate and compares. A bill line has no discount of its own, so none is asked.

    IT COMPUTES AND WRITES NOTHING. The rate goes into the line's rate box only when the person accepts it, and the bill is
    then saved as any other, so the credit under CGST s.16, the journal and GSTR-3B Table 4 are untouched by this route.
    It asks what creating a bill asks and asserts the client the caller named.
    """
    assert_client_access(current_user, data.client_id)
    try:
        answer = inclusive_price.rate_for_inclusive(
            inclusive_paise=data.inclusive_paise, basis=data.basis, quantity=data.quantity,
            gst_rate_bps=data.gst_rate_bps, has_cess=data.has_cess)
    except inclusive_price.CannotWorkBack as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return answer.as_dict()


class _MoreThanRounding(HTTPException):
    """The figures given as printed are a rupee or more from the lines'."""


def _value_of(line: dict, quantity, rate_paise: int) -> int:
    """The value of a line: quantity x rate, or the value the bill prints where the supplier's rate has more decimals than a paisa (POST-A-948).
    A rate kept to the paisa is out by up to half a paisa a unit, and a value further off than that is another rate or another quantity."""
    worked = int(Decimal(str(quantity)) * rate_paise)
    said = line.get("printed_value_paise")
    if said is None:
        return worked
    if abs(int(said) - worked) > Decimal(str(quantity)) / 2 + 1:
        raise HTTPException(status_code=422, detail=(
            f"{line.get('description') or 'A line'}: its quantity and rate come to {rupee_text(worked)} and the value given is {rupee_text(int(said))}. "
            f"That is more than the rate's own rounding, so check the quantity and the rate."))
    return int(said)


def _as_the_bill_has_it(lines: list[dict], printed: Optional[dict], dc, is_reverse_charge: bool) -> tuple[int, bool]:
    """(the round-off, whether the tax is the supplier's figure). Puts the supplier's tax on the lines where the bill's own is given."""
    said = printed_figures.Printed(**{k: v for k, v in (printed or {}).items() if v is not None and k != "tds_paise"})
    if said == printed_figures.Printed():
        return 0, False
    if dc.currency != "INR":
        raise HTTPException(status_code=422, detail="The tax and the total as printed are for a bill in rupees. This one is in a foreign currency.")
    if is_reverse_charge and said.says_tax:
        raise HTTPException(status_code=422, detail="The supplier charges no tax on a reverse-charge bill (CGST Act s.9(3) and 9(4)), so there is none to "
                                                    "give as printed. Leave the tax out.")
    try:
        printed_figures.tax_as_printed(lines, said)
        for ln in lines:
            ln["line_total_paise"] = ln["taxable_amount_paise"] if is_reverse_charge else printed_figures.line_total(ln)
        return printed_figures.round_off(sum(ln["line_total_paise"] for ln in lines), said), said.says_tax
    except printed_figures.NotRounding as why:
        raise _MoreThanRounding(status_code=422, detail=str(why)) from why


def _compute_bill_lines_and_totals(
    lines_data: list[dict],
    is_interstate: bool,
    vendor: dict,
    bill_date: str,
    firm_id: str,
    dc,
    db=None,
    exclude_bill_id: Optional[str] = None,
    is_reverse_charge: bool = False,
    owner: Optional[ItemOwner] = None,
    rent_month_from: Optional[str] = None,
    rent_month_count: Optional[int] = None,
    payee_cache: Optional[dict] = None,
    tds_exchange_rate=None,
    tds_exchange_rate_date: Optional[str] = None,
    printed: Optional[dict] = None,
) -> dict:
    """Compute GST-split lines + vendor TDS for a purchase bill, in integer
    paise. Shared by create (_create_purchase_bill_core) and update
    (update_purchase_bill's draft-only full line edit) so the two paths can
    never silently compute different totals for identical inputs — the same
    class of bug this codebase has hit before with duplicated financial math.

    `exclude_bill_id` excludes the bill being edited from the TDS FY-prior
    aggregate query: on update the bill already exists with its own (stale)
    taxable_amount_paise, which would otherwise double-count against itself
    when checking the §194C-style aggregate threshold. Always None on create,
    since the bill doesn't exist yet.

    `is_reverse_charge` — CGST Act §9(3)/(4): on an RCM inward supply the
    VENDOR invoices without tax; the recipient self-assesses the GST (paid in
    cash via GSTR-3B Table 3.1(d), ITC claimable per §16). The GST components
    are therefore still computed and stored (they drive 3B, ITC, and the RCM
    liability journal lines), but the amount OWED TO THE VENDOR — total_paise
    / line_total_paise / net_payable — is the taxable value only. Previously
    RCM bills were computed identically to normal bills, overstating Trade
    Payables by the GST the vendor never charged.

    `owner` (POST-A-246) is whose catalogue the lines' items are checked against: every line must name an item of the bill's
    own client, or the bill would post its payable and credit and move no stock. A caller that has no catalogue to read (mock
    mode) passes None, and `tests/test_an_item_on_a_document_line_is_the_documents_clients.py` fails a router call that omits it.

    `printed` (POST-A-948) is the tax and the total the supplier's own bill carries, where they are not to the paisa what the lines work
    out to: `domain/gst/printed_figures` puts each where it belongs, or refuses a difference that is not rounding.
    """
    check_items_are_the_clients(owner, lines_data)
    computed_lines: list[dict] = []

    for ln in lines_data:
        qty          = ln.get("quantity", 1)
        rate_paise   = int(ln.get("rate_paise", 0))
        # Model uses gst_rate_percent (e.g. 18.0), convert to bps (10000 bps = 100%)
        gst_rate_percent = float(ln.get("gst_rate_percent", 0) or ln.get("gst_rate_bps", 0) / 100)
        gst_rate_bps = int(round(gst_rate_percent * 100))
        taxable      = _value_of(ln, qty, rate_paise)
        cgst, sgst, igst = _compute_line_gst(taxable, gst_rate_bps, is_interstate)
        # Compensation cess, on the same base and through the same authority the
        # sales side uses (domain/gst/compensation_cess.py).
        _cess = compensation_cess.line_cess(
            taxable_paise=taxable,
            quantity=qty,
            cess_rate_bps=int(ln.get("cess_rate_bps") or 0),
            cess_specific_paise_per_unit=int(ln.get("cess_specific_paise_per_unit") or 0),
        )
        cess = _cess.cess_paise
        itc_eligible = ln.get("itc_eligible", True)

        computed_lines.append({
            "description":          ln.get("description", ""),
            "hsn_sac":              ln.get("hsn_sac", ""),
            "expense_account_id":   ln.get("expense_account_id"),
            "quantity":             qty,
            "unit":                 unit_recorded(ln.get("unit")),
            "rate_paise":           rate_paise,
            "gst_rate_bps":         gst_rate_bps,
            "taxable_amount_paise": taxable,
            "cgst_paise":           cgst,
            "sgst_paise":           sgst,
            "igst_paise":           igst,
            "cess_rate_bps":        int(ln.get("cess_rate_bps") or 0),
            "cess_specific_paise_per_unit": int(ln.get("cess_specific_paise_per_unit") or 0),
            "cess_paise":           cess,
            # RCM: the vendor's line total excludes the self-assessed GST
            # (CGST Act §9(3)/(4) — see the docstring above). The cess follows
            # the same rule and for the same reason: on a reverse-charge inward
            # supply the vendor charges no tax of any head, so it is not part of
            # what they are owed. The self-assessed cess still lives in
            # cess_paise for 3B Table 3.1(d), the credit and the journal.
            "line_total_paise":     taxable if is_reverse_charge else taxable + cgst + sgst + igst + cess,
            "service_catalogue_id": ln.get("service_catalogue_id"),
            "itc_eligible":         itc_eligible,
            "blocked_credit_reason": ln.get("blocked_credit_reason"),
            "untaxed_kind":         ln.get("untaxed_kind"),
            "purchase_order_line_id": ln.get("purchase_order_line_id"),
            "cost_centre_id": ln.get("cost_centre_id"),
        })

    # The supplier's own figures (POST-A-948) go on the lines first, so what is added up here is what the lines carry.
    round_off_paise, tax_as_printed = _as_the_bill_has_it(computed_lines, printed, dc, is_reverse_charge)
    # The cess is a fourth head, kept apart from the three the whole way: s.11(2)'s proviso (Compensation to States Act) ring-fences its credit
    # ("shall be utilised only towards payment of cess"), so it is never folded into total_gst_paise, which is what GSTR-3B Table 6 sets off.
    total_taxable, total_cgst, total_sgst, total_igst, total_cess = printed_figures.added_up(computed_lines)
    # CGST Act §17(5): the tax on an itc_eligible=false line is BLOCKED credit, kept apart so it can be left out of the GSTR-3B claim (Table
    # 4(A)) and reported under Table 4(D)(1). It still counts in what the supplier is owed: only the claim changes, never the bill.
    _blocked_value, total_ineligible_cgst, total_ineligible_sgst, total_ineligible_igst, total_ineligible_cess = printed_figures.added_up(
        [ln for ln in computed_lines if not ln["itc_eligible"]])

    # Multi-Currency (Phase 3): the line totals above are in the txn currency's
    # minor units; convert each to base (INR) paise (sum = base total, exact GL
    # balance) BEFORE TDS, because statutory TDS is always computed on the
    # INR-equivalent taxable.
    txn_taxable   = total_taxable
    txn_total_gst = total_cgst + total_sgst + total_igst
    txn_cess      = total_cess
    # RCM: the vendor never charged the GST, so the bill total (what the
    # vendor is owed) is the taxable value alone — the self-assessed GST
    # lives in the cgst/sgst/igst columns for 3B/ITC/journal, not in the AP.
    txn_total     = (txn_taxable if is_reverse_charge else txn_taxable + txn_total_gst + txn_cess) + round_off_paise
    total_taxable = dc.to_base(total_taxable)
    total_cgst    = dc.to_base(total_cgst)
    total_sgst    = dc.to_base(total_sgst)
    total_igst    = dc.to_base(total_igst)
    total_cess    = dc.to_base(total_cess)
    total_ineligible_cgst = dc.to_base(total_ineligible_cgst)
    total_ineligible_sgst = dc.to_base(total_ineligible_sgst)
    total_ineligible_igst = dc.to_base(total_ineligible_igst)
    total_ineligible_cess = dc.to_base(total_ineligible_cess)
    total_gst_sum = total_cgst + total_sgst + total_igst
    # Cess is part of what the vendor is owed (and so of net_payable_paise and
    # of migration 278's outstanding_paise), and is NOT part of total_gst_sum.
    total_paise   = (total_taxable if is_reverse_charge else total_taxable + total_gst_sum + total_cess) + round_off_paise

    # ── TDS — routed through the central engine (domain/tds/tds_computer).
    # No inline rate maths: the engine owns thresholds, FY aggregation, payee-type
    # rates, unknown-section handling and the rate bound (audit H5/H6/L1/L6).
    # TDS base is the taxable amount, excluding GST — IT Act §194C/194I/194J.
    # WHICH SECTION CHARGES IS DECIDED IN services/vendor_tds.py, and so is how much. Both resolvers used to live in this router as
    # private functions, which is why the payment path — where §194 charges the EARLIER of credit and payment — had no engine to call
    # and withheld nothing on an advance (PUR-10). One module, two callers. A vendor that is not TDS-applicable withholds nothing.
    # A SUM PAYABLE OUTSIDE INDIA IS VALUED FOR THE TAX AT ITS OWN RATE (Rule 26 of the 1962 Rules, rule 207 of the 2026 Rules, POST-A-859): the rate the
    # CA recorded for it, or the bill's own. The books keep the bill's rate either way.
    tds_dc = bill_tds._currency_for_the_tax(dc, vendor, bill_date, tds_exchange_rate, tds_exchange_rate_date)
    _w = (vendor_tds.resolve_withholding(
        vendor, tds_dc.to_base(txn_taxable), bill_date, firm_id, db,
        exclude_bill_id=exclude_bill_id,
        # Scopes the §197 certificate lookup — the service-role key bypasses RLS, so the app-layer filter is the isolation control.
        client_id=vendor.get("client_id"),
        # Only a bill absorbs an earlier advance: the advance was charged when it was paid, and booking the bill credits the same sum.
        adjust_against_advances=True,
        # s.194-I is tested on each month's rent to the payee (POST-A-723): the months this bill's rent is for, or its own.
        rent_month_from=rent_month_from, rent_month_count=rent_month_count,
        # A bulk import's one read of the supplier records holding this PAN (POST-A-444).
        payee_cache=payee_cache,
        # What was paid in advance to a supplier outside India is counted in the bill's own currency (POST-B-136).
        foreign=vendor_tds.ForeignSum(minor=txn_taxable, at=tds_dc) if dc.is_foreign else None,
    ) if vendor.get("tds_applicable") else vendor_tds.Withholding(section=(vendor.get("tds_section") or "").upper().strip() or None))
    # `_w.why` is why the resident figure is what it is: not persisted, the preview shows it. None on a s.195 bill, where `_w.basis`
    # carries the reason instead.
    tds_paise = _w.tds_paise
    tds_section = _w.section
    bill_tds._refuse_rent_months_where_the_section_is_not_rent(rent_month_from, rent_month_count, _w.aggregate_period, tds_section)
    # ── The deduction is bounded by the payment ────────────────────────────
    # TDS is withheld FROM a sum paid or credited, so it cannot exceed that
    # sum. That was academic while the charge fell on the marginal bill —
    # tds was at most 20% of the taxable value — and became real the moment the
    # charge moved to the FY AGGREGATE: the bill that crosses a threshold
    # carries the whole year's tax, which can be many times its own value.
    #
    # A §194J vendor billing ₹49,000 (nil, under the ₹50,000 limit) and then
    # ₹2,000 owes ₹5,100 on the ₹51,000 aggregate against a ₹2,360 bill. Left
    # unbounded this produced net_payable_paise = -₹3,100, and the kernel
    # credits Trade Payables with exactly that figure — against
    # `journal_lines CHECK (credit_paise >= 0)` (migration 003). The entry
    # still BALANCES, so _create_journal's own assertion passed and a database double
    # without the constraint wrote it happily; production answered 23514, receive_purchase_bill rolled
    # the status back, and the bill was stuck as a draft for ever. Migration
    # 278's generated outstanding_paise went negative with it.
    #
    # THE SHORTFALL IS NOT LOST. fy_prior_tds_paise sums what earlier bills
    # ACTUALLY withheld, so the next bill to this payee re-charges the
    # difference automatically — the same §200 credit that stops the aggregate
    # being taxed twice carries an under-deduction forward. No state is needed
    # for it and nothing has to remember.
    bill_tds._the_tds_withheld_there(printed, tds_paise)
    deductible_paise = min(tds_paise, total_paise)
    tds_shortfall_paise = tds_paise - deductible_paise
    tds_paise = deductible_paise
    net_payable_paise = total_paise - tds_paise
    total_gst_paise = total_cgst + total_sgst + total_igst   # M1: persist on the bill

    return {
        "computed_lines":       computed_lines,
        "taxable_amount_paise": total_taxable,
        "cgst_paise":           total_cgst,
        "sgst_paise":           total_sgst,
        "igst_paise":           total_igst,
        "cess_paise":           total_cess,
        "total_paise":          total_paise,
        "round_off_paise":      round_off_paise,
        "tax_as_printed":       tax_as_printed,
        "total_gst_paise":      total_gst_paise,
        # CGST Act §17(5) — blocked credit, excluded from the GSTR-3B ITC
        # claim (see the itc_eligible accumulation above).
        "ineligible_itc_cgst_paise": total_ineligible_cgst,
        "ineligible_itc_sgst_paise": total_ineligible_sgst,
        "ineligible_itc_igst_paise": total_ineligible_igst,
        # Migration 240 added this column in 2025 and nothing has ever written
        # to it, because no cess could be recorded to be blocked.
        "ineligible_itc_cess_paise": total_ineligible_cess,
        # On a s.195 bill tds_paise is the TOTAL withheld (base + surcharge +
        # cess) while tds_rate_bps is the BASE rate, so the two no longer
        # satisfy tds_paise = taxable * rate / 10000 the way every
        # resident-section bill does. That is deliberate: Form 27Q's deductee
        # annexure asks for the rate tax was deducted at and reports surcharge
        # and cess in their own columns. Pinned by a test.
        "tds_paise":            tds_paise,
        "tds_rate_bps":         _w.rate_bps,
        "tds_section":          tds_section,
        # How much of this bill's value was already charged as an advance and
        # is therefore NOT charged again (§194 — credit or payment, whichever
        # is earlier). Stored because the next bill has to know the pool was
        # consumed; see services/vendor_tds.aggregate_so_far.
        "tds_advance_adjusted_paise": (_w.advance_adjusted_paise if _w.advance_adjusted_txn is None
                                       else min(total_taxable, dc.to_base(_w.advance_adjusted_txn))),
        "tds_advance_adjusted_txn": _w.advance_adjusted_txn or None,
        "tds_certificate_no": _w.certificate_no,
        # Rent only (POST-A-723, migration 839): the months the rent is for as the request gave them (none: the bill's own month), and
        # the tax withheld for each, so a later bill of the same month credits what was withheld for it.
        "rent_month_from":      rent_month_from if _w.aggregate_period == "month" else None,
        "rent_month_count":     rent_month_count if _w.aggregate_period == "month" else None,
        "tds_by_month":         vendor_tds.capped_by_month(_w.tds_by_month, tds_paise),
        "tds_exchange_rate":      None if tds_dc is dc else str(tds_dc.rate),
        "tds_exchange_rate_date": None if tds_dc is dc else tds_dc.rate_date,
        # Not persisted: what the TDS limit was added up over, so the screen says "this month's rent" rather than "the year's".
        "_tds_aggregate_period": _w.aggregate_period,
        "tds_surcharge_paise":  _w.surcharge_paise,
        "tds_cess_paise":       _w.cess_paise,
        "tds_nature_of_income": _w.nature,
        "tds_basis":            _w.basis,
        # Not persisted — the sentence the engine resolved on, carried through
        # the computed dict so the register can record it against a nil.
        "_tds_citation":        _w.citation,
        # Also not persisted: WHY the resident figure is what it is. tds_basis
        # above is the §195 basis and stays that — it is a stored column and
        # widening what it means would change what every existing row says.
        "_tds_resident_reason": _w.why,
        "net_payable_paise":    net_payable_paise,
        # What the FY aggregate demanded that this bill was too small to
        # withhold. Not persisted and not a column: it is a fact about this
        # bill's arithmetic, and the next bill to the same payee recovers it.
        # Reported so a CA is told the year's liability is not yet fully
        # deducted rather than inferring it from a net payable of nil — an
        # under-deduction carries §201(1A) interest at 1% a month until it is.
        "_tds_shortfall_paise": tds_shortfall_paise,
        # Currency columns (INR identity leaves them inert).
        "txn_taxable":          txn_taxable,
        "txn_total_gst":        txn_total_gst,
        "txn_cess":             txn_cess,
        "txn_total":            txn_total,
        # The tax is what it is worth at the rate it was worked at: 20% of 1,000 dollars is 200 dollars, whatever rate the books use.
        "txn_net_payable":      txn_total - min(txn_total, tds_dc.to_txn(tds_paise)),
    }


#: Header columns that are the computation's own and are stored as it gives them, on a create and on a draft's edit alike.
_COMPUTED_COLUMNS = ("rent_month_from", "rent_month_count", "tds_by_month", "tds_exchange_rate", "tds_exchange_rate_date",
                     "round_off_paise", "tax_as_printed", "tds_advance_adjusted_txn")


def _resolve_bill_currency(db, firm_id: str, data: dict, current_user: dict):
    """The bill's frozen currency and rate. INR / feature-off → identity.

    Extracted from _create_purchase_bill_core for the TDS preview, which has to
    compute on the same base: on a foreign-currency bill the withholding is on
    the INR value at the frozen rate, so a preview using a different rate shows
    a different tax.
    """
    from domain.currency.document_currency import resolve_document_currency, identity_currency
    client_id = data["client_id"]
    req_ccy = (data.get("currency") or "INR").strip().upper()
    if req_ccy == "INR":
        return identity_currency(data["bill_date"])
    _firm_row = (db.table("firms").select("multi_currency_entitled").eq("id", firm_id).limit(1).execute().data or [None])[0]
    _client_mc = (db.table("clients").select("functional_currency, multi_currency_enabled").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0]
    return resolve_document_currency(
        db, _firm_row, _client_mc, currency=req_ccy,
        exchange_rate=data.get("exchange_rate"), rate_date=data["bill_date"],
        rate_selected_by=current_user.get("id"))


def _resolve_vendor_and_interstate(
    firm_id: str, client_id: str, vendor_id: str, bulk_cache: Optional[dict] = None, registration_state: Optional[str] = None,
) -> tuple[dict, bool, object]:
    """The vendor row, whether the supply is interstate, and the db handle.

    `registration_state` is the state of the ADDITIONAL GST registration the bill is received under (POST-B-091): the client receives
    it there, so that is the client's side of the comparison. None is the main registration, placed by the client's own chain as before.

    Extracted VERBATIM from _create_purchase_bill_core so the TDS preview
    endpoint resolves the vendor exactly as the save does. The preview exists
    to show the CA the figure the save will produce; resolving the vendor a
    second way is how the two start disagreeing again, which is the whole of
    TDS-14.
    """
    db = None
    from core.supabase_client import get_supabase
    db = get_supabase()

    if bulk_cache is not None:
        vendor = bulk_cache["vendor"]
        if not vendor:
            raise HTTPException(status_code=404, detail=f"Vendor {vendor_id} not found")
    else:
        # Fetch vendor for TDS info and state code (firm- AND client-scoped
        # — never resolve a vendor belonging to a DIFFERENT client of the
        # same firm, which would book this client's bill using another
        # client's vendor's TDS section/PAN/state_code).
        v_resp = (db.table("vendors").select("*")
                  .eq("id", vendor_id).eq("firm_id", firm_id).eq("client_id", client_id)
                  .limit(1).execute())
        if not v_resp.data:
            raise HTTPException(status_code=404, detail=f"Vendor {vendor_id} not found")
        vendor = v_resp.data[0]
    # Business guard: never book a bill against a deactivated vendor.
    if vendor.get("is_active") is False:
        raise HTTPException(status_code=422, detail="This vendor is inactive. Reactivate the vendor before booking a bill.")

    # Determine is_interstate
    vendor_state = vendor.get("state_code") or _get_state_code_from_gstin(vendor.get("gstin")) or ""
    # THE CLIENT'S OWN STATE HAS TWO SOURCES AND THIS READ ONLY ONE, while
    # the VENDOR line above reads both — so the two sides of one comparison
    # were resolved by different rules. For an UNREGISTERED client the
    # GSTIN-only read answers "", and `vendor_state and client_state`
    # short-circuits to False, so every bill booked central and State tax
    # however far away the vendor was. The browser's own preview
    # (`lib/purchases/editorContext.ts`) reads both columns, so the CA was
    # shown IGST and the bill saved CGST + SGST.
    # `place_of_supply.supplier_state_code` is the authority for this and
    # takes the GSTIN FIRST — CGST §25 makes its first two characters the
    # registration's state — then the recorded column.
    if registration_state:
        client_state = registration_state
    elif bulk_cache is not None:
        client_state = _pos.supplier_state_code(
            {"gstin": bulk_cache.get("client_gstin"),
             "state_code": bulk_cache.get("client_state_code")}) or ""
    else:
        client_resp  = db.table("clients").select("gstin, state_code").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute()
        client_state = ""
        if client_resp.data:
            client_state = _pos.supplier_state_code(client_resp.data[0]) or ""
    is_interstate = bool(vendor_state and client_state and vendor_state != client_state)
    return vendor, is_interstate, db


def _bill_registration(firm_id: str, client_id: str, data: dict) -> document_registration.DocumentRegistration:
    """Which of the client's GST registrations received the bill (POST-B-091): the supplier's invoice names the recipient's GSTIN,
    and the credit is that registration's to claim. None chosen is the main registration and reads nothing."""
    if not data.get("registration_gstin"):
        return document_registration.MAIN
    from core.supabase_client import get_supabase
    return document_registration.choose(get_supabase(), firm_id, client_id, data.get("registration_gstin"), on=str(supplier_date.document_day(data)), receiving=True)


def _the_bills_own_currency(*, computed: dict, dc: Any) -> dict:
    """The columns that keep the bill's own currency beside its rupees."""
    return {
        "txn_currency":     dc.currency,
        "exchange_rate":    str(dc.rate),
        "txn_taxable":      computed["txn_taxable"],
        "txn_total_gst":    computed["txn_total_gst"],
        "txn_total":        computed["txn_total"],
        "txn_net_payable":  computed["txn_net_payable"],
        "rate_source":      dc.rate_source,
        "rate_type":        dc.rate_type,
        "rate_date":        dc.rate_date,
        "rate_selected_by": dc.rate_selected_by,
        "rate_overridden":  dc.rate_overridden,
    }
