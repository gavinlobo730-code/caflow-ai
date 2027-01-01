"""E-invoice (IRN) demo — the Invoice Registration Portal's sequence, as software will reach it (POST-A-739).

THE REAL CHANNEL THIS MIMICS
    The supplier's software builds the invoice JSON to the notified schema (version 1.1), authenticates to the IRP with the
    Client Id and Client Secret NIC issues to a GSP, ERP or e-commerce operator (or to a notified taxpayer) and the username and
    password the taxpayer creates for its GSTIN, receives an AuthToken, sends the invoice encrypted with the session key (Sek), and
    the IRP validates it, registers it and returns the IRN, an acknowledgement number and time, and the invoice and a QR code
    signed by the IRP. Everything here is from NIC's own pages, stored in docs/compliance/sources/e-invoice/ (the Generate IRN API
    and its validations, the API credentials page, the decoded signed QR sample), and nothing beyond them.

    THERE IS NO TAXPAYER SIGNATURE. The IRP signs: "SignedInvoice: complete e-Invoice data digitally signed using JSON Web Token
    (JWT) and JSON Web Signature (JWS)" (the Generate IRN API). So this flow has no declaration, signature or OTP stage, which is
    the one thing it teaches that the GST returns do not, and why an e-invoice is one of the two outputs software can complete.

    NO RECORD STEP. The GST and ITR walk-throughs may end by recording the return as filed under a SIM-NOT-FILED reference
    (POST-A-649). An IRN is not a status: a record carrying an invented one would leave the invoice looking e-invoiced, and
    Rule 48(5) makes an invoice that needed an IRN and has none not an invoice. So the CA records a real IRN through Record IRN,
    as today, and this flow ends at its result.

    Read-only: three selects, no writes of any kind.
"""
from __future__ import annotations

import hashlib
from datetime import date

from core.brand import PRODUCT_NAME
from services.filing_demo import common

#: "IRN requests with Document Date from 01/04/2025 only will be accepted" (the Generate IRN API's validations, 9).
IRP_EARLIEST_DOCUMENT_DATE = date(2025, 4, 1)
#: "Maximum number of items in each invoice should not exceed more than 1000 items" (validations on items, 10).
IRP_MAX_ITEMS = 1000


def specimen_irn(seed: str) -> str:
    """An illustrative IRN: sixty-four hex characters, as the IRP's SHA-256 is. It hashes the seed, not the four facts the IRP
    hashes, so it can never be a real invoice's IRN."""
    return hashlib.sha256(f"specimen-not-an-irn:{seed}".encode()).hexdigest()



def _checks(inv: dict, lines: list, buyer_gstin: str) -> list:
    """The IRP's own rules applied to THIS invoice's data, where the books can answer, and named as the IRP's where they cannot."""
    number = str(inv.get("invoice_no") or "")
    raw_date = str(inv.get("invoice_date") or "")[:10]
    try:
        doc_date = date.fromisoformat(raw_date)
    except ValueError:
        # A stored date that is not a date is not a date the IRP accepts either: the row below says it would be rejected.
        doc_date = None
    short_hsn = [ln for ln in lines if len("".join(c for c in str(ln.get("hsn_sac") or "") if c.isdigit())) < 4]
    # A charge for freight or packing (POST-B-199) is an item of its own to the IRP, one OTH: it has no unit to be missing.
    goods_without_unit = [ln for ln in lines if not ln.get("is_service") and not ln.get("charge_kind") and not str(ln.get("unit") or "").strip()]

    def verdict(ok: bool, bad: str) -> str:
        return "Meets it" if ok else bad

    return [
        [{"text": "The document number does not start with 0, / or - (validation 8)"},
         {"text": number or "(no number)"},
         {"text": verdict(bool(number) and number[0] not in "0/-", "The IRP would reject it")}],
        [{"text": "The document date is on or after 01-04-2025 (validation 9)"},
         {"text": raw_date or "(no date)"},
         {"text": verdict(doc_date is not None and doc_date >= IRP_EARLIEST_DOCUMENT_DATE, "The IRP would reject it")}],
        [{"text": "A registered buyer: the IRP is not asked for an IRN on a B2C invoice (validation 7), and the buyer's GSTIN must "
                  "be registered and active or suspended on the document's date (validation 18)"},
         {"text": buyer_gstin or "(no GSTIN on the buyer)"},
         {"text": ("Checked by the IRP against the GST registry, not here" if buyer_gstin
                   else "A B2C invoice: no IRN is requested")}],
        [{"text": "Each item has an HSN code of at least four digits (items, 2)"},
         {"text": f"{len(lines)} item(s)"},
         {"text": verdict(not short_hsn, f"{len(short_hsn)} item(s) with a shorter code: the IRP would reject it")}],
        [{"text": "Each item of goods has a unit quantity code (items, 4 and 5)"},
         {"text": f"{sum(1 for ln in lines if not ln.get('is_service'))} item(s) of goods"},
         {"text": verdict(not goods_without_unit,
                          f"{len(goods_without_unit)} item(s) of goods without a unit: the IRP would reject it")}],
        [{"text": "One to 1,000 items (items, 10)"},
         {"text": f"{len(lines)} item(s)"},
         {"text": verdict(1 <= len(lines) <= IRP_MAX_ITEMS, "The IRP would reject it")}],
        [{"text": "No second IRN for the same document type, number and financial year, and none again for a cancelled one "
                  "(validations 10 to 12)"},
         {"text": number or "(no number)"},
         {"text": "Checked by the IRP against what it has registered, not here"}],
    ]


def build(db, firm_id: str, client_id: str, ref: dict) -> dict:
    """ref: {"record_id": <einvoice_records.id>} — the IRN record prepared on the invoice, not yet carrying an IRN."""
    record_id = str(ref.get("record_id") or "")
    if not record_id:
        raise ValueError("einvoice demo needs ref.record_id")
    rec: dict = next(iter(db.table("einvoice_records").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
                    .eq("id", record_id).limit(1).execute().data or []), {})
    if not rec:
        raise ValueError("E-invoice record not found")
    if rec.get("irn") or (rec.get("status") or "draft") != "draft":
        raise ValueError("This invoice's IRN record is no longer a draft, so there is nothing to walk through: an IRN is "
                         "recorded on it, or it was cancelled.")
    inv: dict = next(iter(db.table("client_sales_invoices").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
                    .eq("id", rec.get("sales_invoice_id")).limit(1).execute().data or []), {})
    if not inv:
        raise ValueError("The invoice this IRN record was prepared for was not found")
    lines = (db.table("client_sales_invoice_lines").select("*")
             .eq("sales_invoice_id", inv["id"]).order("sort_order").execute().data) or []
    customer: dict = (next(iter(db.table("customers").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
                          .eq("id", inv["customer_id"]).limit(1).execute().data or []), {})
                if inv.get("customer_id") else {})
    buyer_gstin = str(customer.get("gstin") or "").strip().upper()

    number = str(inv.get("invoice_no") or rec.get("invoice_number") or "")
    taxable = int(inv.get("taxable_amount_paise") or 0)
    stages = [
        common.summary_stage(
            f"E-invoice · {number}",
            "The invoice as the IRP would receive it: the supplier's software builds the invoice in the notified JSON schema "
            "(version 1.1; version 1.2 from 1 January 2027, Notification 05/2026-Central Tax), and sends it to the Invoice Registration Portal. The IRN is not part of what is sent: the IRP "
            "generates it and sends it back (NIC's Generate IRN API, validations 2 and 3).",
            [
                {"label": "Taxable value", "paise": taxable},
                {"label": "IGST", "paise": int(inv.get("igst_paise") or 0)},
                {"label": "CGST", "paise": int(inv.get("cgst_paise") or 0)},
                {"label": "SGST", "paise": int(inv.get("sgst_paise") or 0)},
                {"label": "Cess", "paise": int(inv.get("cess_paise") or 0)},
                {"label": "Invoice value", "paise": int(inv.get("total_paise") or 0) - int(inv.get("tcs_paise") or 0)},
            ],
            cta="Proceed",
        ),
        common.table_stage(
            "What the IRP checks before it registers this invoice",
            "Some of the IRP's own rules (NIC's Generate IRN API, its validations), applied to this invoice where the books can "
            "answer them, and named as the IRP's where they cannot. A rule the IRP applies is not chosen here, and this list is "
            "not every rule it applies.",
            ["The IRP's rule", "This invoice", "Here"],
            _checks(inv, lines, buyer_gstin),
        ),
        common.table_stage(
            "How software reaches the IRP",
            "Two sets of credentials, and neither is the CA's (NIC's API credentials page). "
            f"{PRODUCT_NAME} holds none of them today, and this walk-through has no box that takes one.",
            ["Step", "On the IRP"],
            [
                [{"text": "Client Id and Client Secret"},
                 {"text": "Issued by NIC to a GSP, an ERP or an e-commerce operator, or to a notified taxpayer that connects "
                          "directly; an ERP asks for them on the e-invoice portal with a summary test report from the sandbox "
                          "and at most four Indian public static IPs to whitelist (NIC's on-boarding page)."}],
                [{"text": "Username and password"},
                 {"text": "Created by the taxpayer for its own GSTIN, choosing the GSP or ERP it connects through; a taxpayer "
                          "does not share them with its service provider."}],
                [{"text": "AuthToken"},
                 {"text": "Returned by the e-invoice system on authentication, and sent with the request."}],
                [{"text": "The request"},
                 {"text": "The invoice JSON, encrypted with the session key (Sek) and Base64-encoded, sent to the Generate IRN "
                          "API."}],
            ],
        ),
        common.warning_stage(
            "An IRN is one per document: the IRP generates no second IRN for the same type, number and financial year, and "
            "none again for an invoice whose IRN was cancelled (NIC's Generate IRN API, validations 11 and 12). An IRN cannot "
            "be cancelled while an e-way bill generated on it is active: the e-way bill is cancelled first (NIC's IRP error "
            "codes). Check the invoice before it goes."
        ),
        common.transmit_stage([
            {"key": "assemble", "label": "Invoice JSON built to the notified schema (version 1.1; 1.2 from 1 January 2027)"},
            {"key": "authenticate", "label": "Authenticating with the IRP (Client Id, username, AuthToken)"},
            {"key": "send", "label": "Sending the invoice, encrypted with the session key"},
            {"key": "validate", "label": "The IRP validates it against its rules"},
            {"key": "register", "label": "The IRP registers the invoice and signs it"},
        ]),
        common.result_stage(
            "the Invoice Registration Portal",
            "IRN",
            specimen_irn(record_id),
            f"Invoice {number} — on the real IRP the response carries the IRN (a SHA-256 hash of the supplier's GSTIN, the "
            "document's number and type and the financial year of its date), an acknowledgement number and the time of "
            "registration, the invoice and a QR code both signed by the IRP, and the status ACT (NIC's Generate IRN API).",
            [
                "Nothing was sent to the IRP, and this invoice has no IRN.",
                "The signed QR code carries the seller's and the buyer's GSTINs, the document's number, type and date, the "
                "invoice value, the number of items, the main HSN code and the IRN (NIC's decoded sample).",
                "To get a real IRN today: generate it on the IRP, then record it on this invoice with Record IRN.",
            ],
        ),
    ]

    return common.envelope(
        "einvoice",
        "Register an e-invoice",
        f"{number} · {str(inv.get('invoice_date') or '')[:10]}",
        record_id,
        {
            "how": "Generated on the IRP by the supplier, or by software through NIC's e-invoice API with the credentials NIC "
                   "issues to a GSP, an ERP or an e-commerce operator, and the taxpayer's own username and password. The IRP "
                   "signs the invoice; the taxpayer does not.",
            "software_permitted": True,
            "note": f"{PRODUCT_NAME} holds no NIC credentials, so the CA generates the IRN on the IRP, or in other software, and "
                    "records it here. NIC's API credentials page, read 16-12-2026.",
        },
        "One registration changes this screen: NIC's Client Id and Client Secret for "
        f"{PRODUCT_NAME} as an ERP, which NIC issues on its e-invoice portal after a summary test report from its sandbox and "
        "the whitelisting of at most four Indian public static IPs (NIC's on-boarding and API credentials pages, read "
        "16-12-2026), so the calls must leave from India; each client then creates its own e-invoice username "
        f"and password and chooses {PRODUCT_NAME} as the ERP it connects through. On that day {PRODUCT_NAME} sends the invoice "
        "to the IRP and records the IRN and the signed QR code it returns, one invoice at a time and only when the CA confirms "
        "it. What does not change: the IRP signs, the rules above are the IRP's, and the Rule 48(4) question of which invoices "
        "need an IRN is answered before anything is sent.",
        stages,
    )
