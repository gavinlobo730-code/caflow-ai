"""E-way bill demo — generating the e-way bill for an invoice, as software will reach it (POST-A-739).

THE REAL CHANNEL THIS MIMICS
    Part A comes from the invoice and Part B is the conveyance (the transporter, or the vehicle and the mode). For an invoice
    that carries an IRN, NIC maps the e-way bill's fields to the IRN's: supply type always Outward, sub-type Export for an export
    and Supply otherwise, document type Invoice, and the transaction type set by whether Ship-to or Dispatch-from details are given
    (NIC's mapping of the e-way bill schema to the IRN schema). Where Part B is given with the invoice, the IRP's Generate IRN
    response itself carries the e-way bill number, its date and the date it is valid until (NIC's Generate IRN API). Everything
    here is from NIC's pages stored in docs/compliance/sources/e-invoice/, and Rule 138(10)'s validity from the product's own
    domain/gst/eway_validity, which is not restated.

    THERE IS NO TAXPAYER SIGNATURE, as for the IRN, so no declaration, signature or OTP stage.

    NO RECORD STEP, for the IRN's reason: an invented e-way bill number on the record would leave a consignment looking covered.
    The CA records the real number with the existing Record E-Way Bill step.

    Read-only: two selects, no writes of any kind.
"""
from __future__ import annotations

from core.brand import PRODUCT_NAME
from domain.gst import eway_validity
from domain.gst.classifier import EXPORT_PLACE_OF_SUPPLY
from services.filing_demo import common


#: GSTN advisory 687 of 04-11-2026: an e-way bill number is 12 digits, and 14 from 1 January 2027 (POST-A-712).
EWB_NUMBER_GROWS_ON = "2027-01-01"


def specimen_ewb_number(seed: str, invoice_date: str = "") -> str:
    """An illustrative e-way bill number, made from the seed and never issued: 12 digits for an invoice dated before
    1 January 2027 and 14 from then (GSTN advisory 687), so the illustration has the length a bill for it would have. The
    invoice's date stands in for the day of generation, which a walk-through, replaying without a clock, does not have."""
    return common._digits(seed, 14 if str(invoice_date)[:10] >= EWB_NUMBER_GROWS_ON else 12)



def _transaction_type(rec: dict) -> str:
    """NIC's mapping: 1 Regular, 2 Ship-to only, 3 Dispatch-from only, 4 both (the e-way bill schema's transactionType)."""
    ship, dispatch = bool(rec.get("ship_to")), bool(rec.get("dispatch_from"))
    if ship and dispatch:
        return "4 · Combination (Dispatch-from and Ship-to both given)"
    if ship:
        return "2 · Ship-to (only Ship-to given)"
    if dispatch:
        return "3 · Dispatch-from (only Dispatch-from given)"
    return "1 · Regular (neither given)"


def build(db, firm_id: str, client_id: str, ref: dict) -> dict:
    """ref: {"record_id": <eway_bill_records.id>} — the e-way bill prepared on the invoice, not yet carrying a number."""
    record_id = str(ref.get("record_id") or "")
    if not record_id:
        raise ValueError("eway demo needs ref.record_id")
    rec: dict = next(iter(db.table("eway_bill_records").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
                    .eq("id", record_id).limit(1).execute().data or []), {})
    if not rec:
        raise ValueError("E-way bill record not found")
    if rec.get("ewb_number") or (rec.get("status") or "draft") != "draft":
        raise ValueError("This e-way bill record is no longer a draft, so there is nothing to walk through: a number is "
                         "recorded on it, or it was cancelled.")
    inv: dict = (next(iter(db.table("client_sales_invoices").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
                     .eq("id", rec["sales_invoice_id"]).limit(1).execute().data or []), {})
           if rec.get("sales_invoice_id") else {})
    number = str(rec.get("invoice_number") or inv.get("invoice_no") or "")
    # An export is a place of supply outside India, the classifier's own test; NIC maps it to sub-type 3.
    export = str(inv.get("supply_state_code") or "") == EXPORT_PLACE_OF_SUPPLY

    distance = rec.get("distance_km")
    gap = eway_validity.expiry_gap(distance, rec.get("vehicle_type"))
    if gap:
        validity_rows = [[{"text": "Valid until"}, {"text": gap}]]
    else:
        # No date is shown: validity runs from the moment the system generates the bill, and a walk-through replays without a
        # clock. The days and the slab are the product's Rule 138(10) arithmetic, not restated here.
        days = eway_validity.days_for(int(distance), vehicle_type=rec.get("vehicle_type"))
        slab = eway_validity.slab_km_for(rec.get("vehicle_type"))
        validity_rows = [
            [{"text": "Distance"}, {"text": f"{int(distance)} km"}],
            [{"text": "Days of validity"},
             {"text": f"{days}: one day for each {slab} km or part of it (CGST Rule 138(10))"}],
            [{"text": "Valid until"},
             {"text": f"To the end of the day that is {days} {'day' if days == 1 else 'days'} after the day it is generated. "
                      "Explanation 1 to Rule 138(10) counts each day as expiring at midnight of the day immediately following "
                      "the date of generation. The date the portal prints is the one to go by."}],
        ]
        if (rec.get("transport_mode") or "").strip().lower() == "ship" and slab == eway_validity.ORDINARY_SLAB_KM:
            validity_rows.append([{"text": "Note"}, {"text": eway_validity.SHIP_MULTIMODAL_CAVEAT}])

    stages = [
        common.summary_stage(
            f"E-way bill · {number}",
            "The consignment as the e-way bill system would receive it: Part A from the invoice and Part B, the conveyance. "
            "For an invoice with an IRN, NIC maps the e-way bill's fields to the IRN's, so Part A is not typed again (NIC's "
            "mapping of the e-way bill schema to the IRN schema).",
            [{"label": "Value of the goods", "paise": int(rec.get("taxable_value_paise") or inv.get("taxable_amount_paise") or 0)}],
            cta="Proceed",
        ),
        common.table_stage(
            "Part A and Part B",
            "What the e-way bill is generated from. The first four rows are set by NIC's mapping, not chosen here.",
            ["Field", "This consignment"],
            [
                [{"text": "Supply type"}, {"text": "O · Outward (always, for an e-way bill generated for an IRN)"}],
                [{"text": "Sub-type"}, {"text": "3 · Export" if export else "1 · Supply"}],
                [{"text": "Document type"}, {"text": "INV · Invoice"}],
                [{"text": "Transaction type"}, {"text": _transaction_type(rec)}],
                [{"text": "Main HSN"}, {"text": str(rec.get("hsn_code") or "(not recorded)")}],
                [{"text": "Mode of transport"}, {"text": str(rec.get("transport_mode") or "(not recorded)")}],
                [{"text": "Vehicle number"}, {"text": str(rec.get("vehicle_number") or "(not recorded)")}],
                [{"text": "Transporter"}, {"text": str(rec.get("transporter_id") or rec.get("transporter_name") or "(not recorded)")}],
            ],
        ),
        common.table_stage(
            "How long it stays valid",
            "Worked out by the product's Rule 138(10) arithmetic from the distance recorded. On the real system the e-way bill "
            "number, its date and the date it is valid until come back with it (NIC's Generate IRN API).",
            ["", ""],
            validity_rows,
        ),
        common.warning_stage(
            "An IRN cannot be cancelled while an e-way bill generated on it is active: the e-way bill is cancelled first (NIC's "
            "IRP error codes). Check the conveyance before the bill is generated."
        ),
        common.transmit_stage([
            {"key": "assemble", "label": "Part A from the invoice and its IRN, Part B from the conveyance"},
            {"key": "authenticate", "label": "Authenticating with NIC's system"},
            {"key": "send", "label": "Sending the e-way bill request"},
            {"key": "generate", "label": "The system generates the e-way bill"},
        ]),
        common.result_stage(
            "the e-way bill system",
            "E-way bill number",
            specimen_ewb_number(record_id, str(inv.get("invoice_date") or "")),
            f"Invoice {number} — on the real system the response carries the e-way bill number, its date and the date it is "
            "valid until (NIC's Generate IRN API, where Part B is given).",
            [
                "Nothing was sent to the e-way bill system, and this consignment has no e-way bill.",
                "To get a real one today: generate it on the e-way bill system, then record it on this invoice with Record "
                "E-Way Bill.",
            ],
        ),
    ]

    return common.envelope(
        "eway",
        "Generate an e-way bill",
        f"{number}",
        record_id,
        {
            "how": "Generated on the e-way bill system by the supplier or the transporter, or by software: with the IRN, through "
                   "NIC's e-invoice API, or through the e-way bill system's own API. That API asks of a direct user around ten "
                   "thousand transactions a month per GSTIN and at most three Indian static IPs, and otherwise the taxpayer "
                   "registers 'For GSP' and uses a GSP (NIC's e-way bill API pages, read 16-12-2026).",
            "software_permitted": True,
            "note": f"{PRODUCT_NAME} holds no NIC credentials, so the CA generates the e-way bill on the e-way bill system and "
                    "records it here.",
        },
        "The registration that changes this screen is the IRN's: with NIC's e-invoice credentials for "
        f"{PRODUCT_NAME} as an ERP, the e-way bill can be generated with the IRN, from the same invoice, with Part B added. "
        "The e-way bill system's own API is mostly out of reach directly (around ten thousand transactions a month per GSTIN), "
        "so for an invoice without an IRN the route would be a GSP. Either way the bill is generated one consignment at a time "
        "and only when the CA confirms it, and Rule 138(10)'s validity is still worked out before anything is sent.",
        stages,
    )
