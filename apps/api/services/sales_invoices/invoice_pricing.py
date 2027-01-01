"""A line's discount, taxable value and tax, and an invoice's totals in rupees whatever currency its lines are in."""

from decimal import Decimal
from typing import Any, Optional
from fastapi import HTTPException
from domain.gst import discount as gst_discount
from domain.gst.uqc import recorded as unit_recorded
from domain.sales.line_tax import compute_line_gst
from domain.sales import inclusive_price
from domain.currency.document_currency import DocumentCurrency
from domain.gst import compensation_cess, printed_figures
from core.authz import assert_client_access
from services import income_ledger
from domain.money_sentence import rupee_text
from models.sales_invoice_requests import InclusiveRateIn


# MOVED to `domain/sales/line_tax.py` (SALES-21) and RE-EXPORTED here, so every
# existing import still resolves — `tests/generate_gst_parity_vectors.py` among
# them, which pins this function against `apps/web/lib/money/gstLine.ts` through
# `shared/gst-parity-vectors.json`. Three more documents now carry taxed lines
# (quotation, proforma invoice, delivery challan) and a service reaching into a
# router for a statutory calculation is the wrong direction, which is why
# `domain/fixed_assets/` was carved out of `routers/fixed_assets.py` for the
# same reason.
_compute_line_gst = compute_line_gst


def _round_off_paise(amount_paise: int) -> int:
    """Invoice-level round-off delta (integer paise) to the nearest rupee, half-up.

    Returns the adjustment to ADD to ``amount_paise`` so the payable total becomes
    a whole rupee: negative when rounding down (remainder < 50), positive when
    rounding up (remainder >= 50), and 0 when already whole. Range: [-49, +50].

    Commercial round-off (nearest ₹1). It is posted to the 'Round Off' ledger so
    the general ledger stays balanced. CGST Act §15: the value of supply and the
    GST thereon are NOT changed — round-off adjusts only the invoice total, and
    the tax heads (CGST/SGST/IGST) remain exactly as computed at source.
    """
    remainder = amount_paise % 100
    if remainder == 0:
        return 0
    if remainder < 50:
        return -remainder
    return 100 - remainder


def with_tax_collected(before_rounding_paise: int, tcs_paise: int, *, rounded: bool) -> tuple[int, int]:
    """What a buyer in rupees owes once the income tax collected from them is added, and its round-off: the payable total is what is rounded, and the tax is part of it
    (Income-tax Act 2025, s.394(1))."""
    owed = before_rounding_paise + tcs_paise
    round_off = _round_off_paise(owed) if rounded else 0
    return owed + round_off, round_off


def _get_state_code_from_gstin(gstin: Optional[str]) -> Optional[str]:
    if gstin and len(gstin) >= 2:
        return gstin[:2]
    return None


def _the_tax_it_was_issued_with(lines: list[dict], data: dict) -> bool:
    """An invoice issued outside this product (POST-B-175) carries the tax it charged, where that is within a rupee of what the lines work out to."""
    if data.get("printed") and (data.get("currency") or "INR").upper() != "INR":
        raise HTTPException(status_code=422, detail="The tax an invoice was issued with can be given only for an invoice in rupees.")
    try:
        return printed_figures.on_an_invoice(lines, data.get("printed"))
    except printed_figures.NotRounding as why:
        raise HTTPException(status_code=422, detail=str(why)) from why


def _is_the_total_it_was_issued_for(data: dict, total_paise: int) -> None:
    there = (data.get("printed") or {}).get("total_paise")
    if there is not None and int(there) != total_paise:
        raise HTTPException(status_code=422, detail=(
            f"This invoice comes to {rupee_text(total_paise)} here and was issued for {rupee_text(int(there))}. What it was rounded by, or a line, is "
            f"not the same."))


def _invoices_priced_lines(*, data: dict, is_interstate: bool, lines_data: Any) -> tuple[list[dict], bool]:
    """Every line with its discount, its taxable value and its tax, and whether the tax is the one printed on a document issued elsewhere."""
    # Compute lines — use Decimal for quantity × rate_paise, cast to int immediately
    computed_lines: list[dict] = []

    # ── §15(3)(a): THE DISCOUNT COMES OFF BEFORE THE TAX ────────────────────
    # "The value of the supply shall not include any discount which is given
    # before or at the time of the supply if such discount has been duly
    # recorded in the invoice." So the gross is qty x rate, the discount is
    # subtracted, and the TAX is charged on what is left.
    #
    # Resolved for the whole document at once, and not per line in the loop
    # below, because a document-level discount is allocated pro-rata across the
    # lines and a line cannot know its own share until every line's own discount
    # is settled. domain/gst/discount.py holds the rule; this is the only place
    # the sales-invoice path calls it.
    _gross = [int(Decimal(str(l.get("quantity", 1))) * int(l.get("rate_paise", 0)))
              for l in lines_data]
    try:
        _discounts = gst_discount.apply_to_lines(
            [{"gross_paise": g,
              "discount_percent_bps": l.get("discount_percent_bps"),
              "discount_paise": l.get("discount_paise")}
             for g, l in zip(_gross, lines_data, strict=False)],
            document_percent_bps=data.get("discount_percent_bps"),
            document_amount_paise=data.get("discount_paise"),
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    for ln, _d in zip(lines_data, _discounts, strict=False):
        qty        = ln.get("quantity", 1)
        rate_paise = int(ln.get("rate_paise", 0))
        # Model uses gst_rate_percent (e.g. 18.0), convert to bps (10000 bps = 100%)
        gst_rate_percent = float(ln.get("gst_rate_percent", 0) or ln.get("gst_rate_bps", 0) / 100)
        gst_rate_bps = int(round(gst_rate_percent * 100))

        # Integer multiplication: use Decimal for quantity precision, cast
        # immediately. This is the GROSS; taxable_paise is what is left after
        # the §15(3)(a) discount, and it is the value of supply — what the
        # journal, GSTR-1, the ledgers and the ageing all already mean by it.
        discount_paise = int(_d["discount_paise"])
        taxable_paise = int(_d["taxable_paise"])

        cgst_paise, sgst_paise, igst_paise = _compute_line_gst(
            taxable_paise, gst_rate_bps, is_interstate
        )
        # Compensation cess, on the SAME base the GST heads use — the value of
        # supply after the s.15(3)(a) discount. Compensation Act s.11(1) applies
        # CGST s.15 to this levy, so charging it on the gross would take cess on
        # money the customer was never asked for.
        _cess = compensation_cess.line_cess(
            taxable_paise=taxable_paise,
            quantity=qty,
            cess_rate_bps=int(ln.get("cess_rate_bps") or 0),
            cess_specific_paise_per_unit=int(ln.get("cess_specific_paise_per_unit") or 0),
        )
        cess_paise = _cess.cess_paise

        computed_lines.append({
            "description":    ln.get("description", ""),
            "hsn_sac":        ln.get("hsn_sac", ""),
            # WHETHER THIS IS A SUPPLY OF SERVICES (migration 411). Declared on
            # `InvoiceLineIn` since it was written and, until 411, dropped here:
            # the column did not exist, so a caller set it and the create path
            # discarded it silently.
            #
            # `.get(k)` WITHOUT a default and NO `bool()` — the three states are
            # True, False and "nobody said", and coercing the third to False
            # would assert every line is goods, which is the whole reason 411's
            # column is nullable. The e-invoice portal makes quantity and UQC
            # mandatory for GOODS and optional for services, so guessing waives
            # a particular CGST Rule 46(i) asks for or demands one it does not.
            "is_service":     ln.get("is_service"),
            "quantity":       qty,
            # A line given no unit stores none (POST-B-208): it used to be
            # stored as NOS, counted in NUMBERS, which nobody had said; the
            # GSTR-1 build now reports an absent unit on a goods line.
            "unit":           unit_recorded(ln.get("unit")),
            "rate_paise":     rate_paise,
            "gst_rate_bps":   gst_rate_bps,
            # The line's GROSS is taxable_amount_paise + discount_paise, by
            # construction — see migration 364 for why it is not a third column.
            "discount_paise": discount_paise,
            "discount_percent_bps": _d.get("discount_percent_bps"),
            "taxable_amount_paise": taxable_paise,
            "cgst_paise":     cgst_paise,
            "sgst_paise":     sgst_paise,
            "igst_paise":     igst_paise,
            # The two limbs are stored, not just the amount: a CA checking a
            # cigarette line against the Schedule needs to see the percentage
            # and the per-thousand separately, and an amount no rate produces
            # cannot be re-derived on an edit.
            "cess_rate_bps":  int(ln.get("cess_rate_bps") or 0),
            "cess_specific_paise_per_unit": int(ln.get("cess_specific_paise_per_unit") or 0),
            "cess_paise":     cess_paise,
            "line_total_paise": taxable_paise + cgst_paise + sgst_paise + igst_paise + cess_paise,
            # Pure traceability (migration 184) — see InvoiceLineIn.service_catalogue_id.
            "service_catalogue_id": ln.get("service_catalogue_id"),
            # The order line this line bills (POST-A-104, migration 589); checked above.
            "sales_order_line_id": ln.get("sales_order_line_id"),
            "charge_kind": ln.get("charge_kind"),     # freight, packing or insurance with the supply (POST-B-199)
            "cost_centre_id": ln.get("cost_centre_id"),
        })

    # The tax of an invoice already issued elsewhere is the tax it was issued with (POST-B-175), put on the lines before they are added up.
    tax_as_printed = _the_tax_it_was_issued_with(computed_lines, data)
    return computed_lines, tax_as_printed


def _invoices_totals_in_rupees(
        *, data: dict, bulk_cache: dict | None, client_id: Any, computed_lines: list[dict], db: Any, dc: DocumentCurrency, firm_id: Any,
        lines_data: Any) -> tuple[dict[str, object], bool, int, int, int, Any, int, int, int, int]:
    """The header's figures in rupees, whatever currency the lines are in, with the round-off and the columns that keep the currency itself."""
    # The cess (GST (Compensation to States) Act 2017 s.8) is its own head, kept apart from the three all the way through, because s.11(2)'s proviso
    # ring-fences its credit ("shall be utilised only towards payment of cess") and gstr3b_computer's s.49(5) set-off ladder must never see it.
    total_taxable_paise, total_cgst_paise, total_sgst_paise, total_igst_paise, total_cess_paise = printed_figures.added_up(computed_lines)
    total_discount_paise = sum(ln["discount_paise"] for ln in computed_lines)

    # The revenue ledger each line moves: its own, else its item's, else Sales (POST-B-177). A bulk import keeps what it has read.
    income_ledger.put_on(
        db, firm_id or "", client_id, computed_lines, lines_data,
        cache=None if bulk_cache is None else bulk_cache.setdefault("income_ledgers", {}).setdefault(client_id, {}))

    # The line totals above are in the document (txn) currency's minor units.
    # Convert each component to base (INR) paise at the frozen rate and define the
    # base TOTAL as their SUM, so the GL balances exactly with no FX-rounding
    # account. For INR, dc is the identity ⇒ base == txn and nothing changes.
    txn_taxable, txn_total_gst = total_taxable_paise, total_cgst_paise + total_sgst_paise + total_igst_paise
    # Cess is part of what the customer OWES, so it is in the invoice total and
    # therefore in outstanding_paise (migration 278) — but it is NOT part of
    # `total_gst_paise`, which is the three s.9 heads and is what Table 6 sets
    # off. Folding cess into that figure would offer it to the s.49(5) ladder.
    txn_total     = txn_taxable + txn_total_gst + total_cess_paise
    base_taxable  = dc.to_base(total_taxable_paise)
    base_cgst     = dc.to_base(total_cgst_paise)
    base_sgst     = dc.to_base(total_sgst_paise)
    base_igst     = dc.to_base(total_igst_paise)
    base_cess     = dc.to_base(total_cess_paise)
    base_total_gst = base_cgst + base_sgst + base_igst
    base_total     = base_taxable + base_total_gst + base_cess
    # Invoice-level round-off (nearest ₹1) — OPT-IN per invoice (migration 247)
    # and INR only. When enabled it absorbs the sub-rupee GST remainder so the
    # payable total is a clean rupee, and the delta is posted to the 'Round Off'
    # ledger by journal_for_sales_invoice so the journal stays balanced. Default
    # is OFF: the invoice shows its exact calculated amount. Foreign-currency
    # invoices are never rupee-rounded regardless of the flag.
    round_off_enabled = bool(data.get("round_off_enabled", False))
    round_off_paise = (
        _round_off_paise(base_total)
        if (round_off_enabled and dc.currency == "INR")
        else 0
    )
    # Base is authoritative for the header/GL/reports; the *_paise names below now
    # carry base INR. (For INR these equal the txn values — byte-for-byte.)
    total_taxable_paise = base_taxable
    total_cgst_paise    = base_cgst
    total_sgst_paise    = base_sgst
    total_igst_paise    = base_igst
    total_cess_paise    = base_cess
    total_paise         = base_total + round_off_paise
    _is_the_total_it_was_issued_for(data, total_paise)
    if total_paise <= 0:
        raise HTTPException(status_code=422, detail="Invoice total must be positive.")

    # Currency columns written to the invoice (INR identity leaves them inert).
    _ccy_cols = {
        "txn_currency":     dc.currency,
        "exchange_rate":    str(dc.rate),
        "txn_taxable":      txn_taxable,
        "txn_total_gst":    txn_total_gst,
        # For INR, dc is identity so txn == base; keep txn_total consistent with
        # the rounded base total. round_off_paise is 0 for foreign currency.
        "txn_total":        txn_total + round_off_paise,
        "rate_source":      dc.rate_source,
        "rate_type":        dc.rate_type,
        "rate_date":        dc.rate_date,
        "rate_selected_by": dc.rate_selected_by,
        "rate_overridden":  dc.rate_overridden,
    }
    return _ccy_cols, round_off_enabled, round_off_paise, total_cess_paise, total_cgst_paise, total_discount_paise, total_igst_paise, total_paise, total_sgst_paise, total_taxable_paise


def inclusive_rate(*, data: InclusiveRateIn, current_user: dict):
    """The unit rate before GST that a GST-inclusive figure stands for, with the line it gives, as the invoice will
    compute it (`domain/sales/inclusive_price` has the whole account, and why an exact rate does not always exist).

    IT COMPUTES AND WRITES NOTHING. The person reads the answer and, if they accept it, the rate goes into the line's
    rate box and the line is saved like any other, so CGST s.15's value of supply, the tax, the journal and GSTR-1 are
    untouched by this route. It asks `accounting:write` because it is a tool of the invoice editor and of nobody who
    cannot raise an invoice, and it asserts the client the caller named, as every route in this router does.
    """
    assert_client_access(current_user, data.client_id)
    try:
        answer = inclusive_price.rate_for_inclusive(
            inclusive_paise=data.inclusive_paise, basis=data.basis, quantity=data.quantity,
            gst_rate_bps=data.gst_rate_bps, discount_percent_bps=data.discount_percent_bps,
            discount_paise=data.discount_paise, has_cess=data.has_cess)
    except inclusive_price.CannotWorkBack as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return answer.as_dict()
