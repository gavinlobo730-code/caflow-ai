"""Which GSTR-1 table a supply is in, the registration it is made under, and whether it owes an e-way bill (CGST Rule 138) or an IRN (Rule 48(4))."""

from typing import Optional
from fastapi import HTTPException
from services import document_registration
from domain.gst import place_of_supply
from domain.gst import ecommerce_operator, supply_classification
from core.query_day import query_day


def _supplier_registration(db, firm_id: str, client_id: str, data: dict, client_rec: dict):
    """The registration an invoice is issued under and the state it is supplied from (POST-B-091): the chosen additional
    registration's state, or for the main registration the client's own chain (`place_of_supply.supplier_state_code`), as before."""
    registration = document_registration.choose(db, firm_id, client_id, data.get("registration_gstin"), on=data["invoice_date"])
    return registration, registration.state_code or place_of_supply.supplier_state_code(client_rec) or ""


def _refuse_a_contradiction(row: dict) -> None:
    """422 where an invoice, as it will be stored, says one thing of itself and carries another: its supply type or reverse charge against its tax
    (SALES-16), and an e-commerce operator who pays the tax against the same (POST-B-094)."""
    said = supply_classification.tax_conflict(
        supply_type=row.get("supply_type"), is_reverse_charge=row.get("is_reverse_charge"), cgst_paise=int(row.get("cgst_paise") or 0),
        sgst_paise=int(row.get("sgst_paise") or 0), igst_paise=int(row.get("igst_paise") or 0),
    ) or ecommerce_operator.problem_with_the_row(row)
    if said:
        raise HTTPException(status_code=422, detail=said)


def _eway_assessment(lines: list) -> dict:
    """CGST Rule 138(1) with Explanation 2 — served with the invoice.

    THE AUTHORITY IS HERE, not in the browser (SALES-17). The Compliance panel
    used to decide this itself and decided it on the pre-GST taxable value, so a
    ₹48,000 consignment at 18% — ₹56,640, over the limit — was advised as
    "usually not required". `apps/web/lib/invoices/compliance.assessEway`
    survives as a FALLBACK for the window where the frontend has redeployed
    ahead of the backend, and is pinned to this module by
    shared/eway-parity-vectors.json; the panel prefers what is served here.
    """
    from domain.gst.eway import EwayLine, assess
    return assess([
        EwayLine(
            hsn_sac=ln.get("hsn_sac"),
            taxable_amount_paise=int(ln.get("taxable_amount_paise") or 0),
            cgst_paise=int(ln.get("cgst_paise") or 0),
            sgst_paise=int(ln.get("sgst_paise") or 0),
            igst_paise=int(ln.get("igst_paise") or 0),
            # Rule 138's Explanation 2 measures the consignment value
            # INCLUDING the cess charged in the document, and the field has
            # been on EwayLine since SALES-17 waiting for a column. Migration
            # 374 gives it one, so a cess-bearing consignment is no longer
            # measured short of the ₹50,000 limit by the cess.
            cess_paise=int(ln.get("cess_paise") or 0),
            gst_rate_bps=int(ln.get("gst_rate_bps") or 0),
        )
        for ln in (lines or [])
    ]).as_dict()


def _irn_assessment(inv: dict, treatment: str, db=None,
                    firm_id: Optional[str] = None) -> dict:
    """CGST Rule 48(4) — must this supply carry an IRN? Served with the invoice.

    THE AUTHORITY IS HERE, not in the browser (SALES-18).
    `apps/web/lib/invoices/compliance.irnEligibility` was the only
    implementation of the Rule 48(4) scope test in the repository, which is the
    same defect SALES-17 was — a statutory rule with no Python twin and no
    parity vector. `domain/gst/irn_scope.assess` decides it now and
    `assessIrnScope` in the browser survives as a FALLBACK for the window where
    the frontend has redeployed ahead of the backend, pinned to this module by
    shared/irn-parity-vectors.json.

    THE TURNOVER LIMB IS THE HALF THE BROWSER CANNOT ANSWER AT ALL, which is
    why this is served rather than left mirrored. CGST §2(6) aggregate turnover
    is recorded per financial year on `client_gst_turnover` (migration 401,
    GST-17) and no screen holds it, so the panel used to decline the whole
    person-side limb with a fixed sentence on every invoice: "E-invoicing
    applies only above your firm's turnover threshold — confirm before
    generating."

    `highest_turnover_within_rule_48_4` rather than the preceding-year hop:
    Rule 48(4) reads on "any preceding financial year from 2017-18 onwards", so
    it latches. `None` where nobody has recorded one — never 0, which is a real
    turnover below every threshold — and `irn_scope` then takes the strict
    reading and names the gap.

    The treatment is PASSED IN rather than re-derived, because
    `domain/gst/treatment` is the one authority for what kind of supply an
    invoice is (SALES-19) and `get_invoice` has already asked it.
    """
    from domain.gst import goods_or_services as _goods_or_services
    from domain.gst import irp_validations as _irp_validations
    from domain.gst.irn_scope import assess

    highest = None
    client_id = inv.get("client_id")
    if firm_id and client_id:
        from services.client_gst_turnover_service import (
            highest_turnover_within_rule_48_4,
        )
        highest = highest_turnover_within_rule_48_4(
            db, firm_id, str(client_id), str(inv.get("invoice_date") or ""))
    scope = assess(
        treatment=treatment,
        # The RECIPIENT's registration, which is what the supply limb turns on
        # for an ordinary domestic supply. The embed is the customer row.
        recipient_gstin=(inv.get("customers") or {}).get("gstin"),
        invoice_date=str(inv.get("invoice_date") or ""),
        highest_aato_paise=highest,
    ).as_dict()
    # WHAT THE PORTAL WOULD REFUSE, BESIDE WHETHER IT MUST BE ASKED (GST-32).
    #
    # Rule 48(4) says WHICH supplies need an IRN; `domain/gst/irp_validations`
    # is the separate, stricter authority for whether the IRP would accept the
    # values this one carries — its published `Document_Num` expression admits
    # a first character of a letter or 1-9 only, so `0001` is a lawful Rule
    # 46(b) number the portal refuses, and `sales_numbering_service` will
    # suggest exactly that to a firm with an empty prefix.
    #
    # ASKED ONLY WHERE THE SUPPLY LIMB IS IN SCOPE, which is `irn_scope`'s own
    # short-circuit: a B2C invoice never reaches an IRP, so reporting its
    # number format would put a portal's rule on every retail document. The
    # TURNOVER limb is deliberately not a gate — it only warns, and a client
    # about to cross the threshold wants the series fixed before they do.
    _lines = list(inv.get("lines") or [])
    scope["irp_findings"] = (
        [f.__dict__ for f in _irp_validations.assess(
            document_number=inv.get("invoice_no"),
            hsn_codes=[(ln.get("hsn_sac") or "") for ln in _lines],
            # `.get` with no default and no bool(): migration 411's column is
            # nullable and `None` is "nobody said", which the rule reports
            # rather than resolving.
            # A charge for freight or packing is sent as an item of its own, one OTH ("others"), and not as a unit nobody recorded.
            units=["OTH" if ln.get("charge_kind") else ln.get("unit") for ln in _lines],
            # RESOLVED, not read raw. The stored column is an OVERRIDE and the
            # HSN itself usually answers — a SAC is Chapter 99 of the tariff —
            # so reading `is_service` alone would report "nobody said" on every
            # line whose own code says `998313`.
            is_service_flags=[
                _goods_or_services.resolve(
                    recorded=ln.get("is_service"),
                    hsn_sac_code=ln.get("hsn_sac"))[0]
                for ln in _lines
            ],
        )]
        if scope.get("supply_in_scope") else [])
    return scope


def _gst_treatment_for(data: dict) -> str:
    """The treatment of a document being CREATED, before any tax is computed.

    `_gst_treatment` reads a STORED invoice and passes its `igst_paise`, which
    is what tells an export made on payment of tax from one made under an LUT.
    At create time that figure does not exist yet — it is what the caller is
    about to compute — so this passes zero, and the two export variants and the
    two SEZ variants collapse into one another.

    That is sound for the one question this feeds: IGST §7(5) makes BOTH export
    variants and BOTH SEZ variants inter-State, so the limb that is being
    guessed cannot change the answer. It would NOT be sound for anything that
    turns on which limb applies, which is why this is its own function with its
    own name rather than a default argument on the other one.
    """
    from domain.gst.treatment import treatment_for_invoice
    return treatment_for_invoice(
        supply_type=data.get("supply_type"),
        invoice_type=data.get("invoice_type"),
        igst_paise=0,
    )


def _gst_treatment(inv: dict) -> str:
    """The supply's treatment, DERIVED FROM THE INVOICE (SALES-19).

    The Compliance panel used to read this off the e-invoice record, which is a
    separate vocabulary captured separately — so an invoice marked zero-rated /
    SEZ showed as "Regular" until somebody also prepared an IRN, and showed
    whatever that record said if they prepared one disagreeing. The invoice's
    own `supply_type` + `invoice_type` is what GSTR-1 is built from, so it is
    what the screen is told."""
    from domain.gst.treatment import treatment_for_invoice
    return treatment_for_invoice(
        supply_type=inv.get("supply_type"),
        invoice_type=inv.get("invoice_type"),
        igst_paise=int(inv.get("igst_paise") or 0),
    )


def classification_notice(*, supply_type: Optional[str], invoice_type: Optional[str], place_of_supply: Optional[str], has_central_or_state_tax: bool,
                          has_cess: bool, ecommerce_supply: Optional[str], invoice_date: Optional[str], has_tax: bool, current_user: dict):
    """What to look at where the boxes that decide an invoice's GSTR-1 table say different things, or null (POST-A-854). The sentence is
    `domain/gst/supply_classification`'s, asked as the invoice is typed so it is read before the invoice is issued and frozen. It reads
    no row and refuses nothing but a day that is not one. `operator_notice` is the same for an invoice through an e-commerce operator (`domain/gst/ecommerce_operator`)."""
    return {
        "notice": supply_classification.classification_notice(
            supply_type=supply_type, invoice_type=invoice_type, place_of_supply=place_of_supply,
            has_central_or_state_tax=has_central_or_state_tax, has_cess=has_cess),
        "operator_notice": ecommerce_operator.notice(
            kind=ecommerce_supply, invoice_date=query_day(invoice_date, "invoice_date"), tax_paise=int(has_tax))}
