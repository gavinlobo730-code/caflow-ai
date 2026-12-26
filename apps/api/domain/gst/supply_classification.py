"""What an invoice DECLARES about a supply has to match the tax it carries.

SALES-16. `_create_invoice_core` computes GST from `gst_rate_bps` and
`is_interstate` alone. `supply_type` and `is_reverse_charge` are stored and
never consulted, so a CA can tick "Exempt" — or "Reverse charge" — and leave the
lines at 18%. Both things then happen:

  * the invoice posts CGST/SGST Output to the ledger and the customer is
    charged the tax;
  * `gstr1_builder._build_nil_exempt` reports a nil/exempt/non-GST supply as
    `nil_amt`/`expt_amt`/`ngsup_amt` — the TAXABLE VALUE only, with the tax
    heads silently dropped — and a reverse-charge B2B row goes out with
    `rchrg: "Y"`, which tells the portal the RECIPIENT owes the tax.

So the books declare output tax the return does not, by the whole amount, and
nothing says so until somebody reconciles. On reverse charge it is worse than a
mismatch: the supplier has collected tax from a customer who is simultaneously
being told by the portal that they must pay it themselves.

THE STATUTE, because these are two different rules that happen to have the same
remedy:

  * §2(47) defines an exempt supply as one attracting a nil rate or wholly
    exempt under §11 or IGST §6, and §2(78) a non-taxable supply as one not
    leviable at all. Charging 18% on a supply the invoice says is one of those
    is charging tax on something the document itself declares untaxable.
  * §9(3) and §9(4) shift the liability to the recipient, and Rule 46(p)
    requires the invoice to carry "tax payable on reverse charge basis". The
    supplier does not charge the tax — that IS the mechanism.

ZERO-RATED IS DELIBERATELY NOT HERE. IGST §16(3) and (4) give an exporter or SEZ supplier a
CHOICE: supply under an LUT or bond and charge nothing (§16(3)), or supply on
payment of IGST and claim it back under §54 (§16(4), for the classes notified). A zero-rated invoice
carrying IGST is the second option and is entirely correct, so refusing it would
refuse a lawful export. `gstr3b_computer` already carries this distinction and
says the same thing.
"""
from __future__ import annotations
from domain.money_sentence import rupee_text

#: Supply types the invoice can declare, per migration 268's CHECK.
#: These three assert that no tax is chargeable on the supply.
UNTAXED_SUPPLY_TYPES = frozenset({"nil_rated", "exempt", "non_gst"})

_LABEL = {
    "nil_rated": "nil-rated",
    "exempt":    "exempt",
    "non_gst":   "non-GST",
}


def tax_conflict(
    *,
    supply_type: str | None,
    is_reverse_charge: bool | None,
    cgst_paise: int = 0,
    sgst_paise: int = 0,
    igst_paise: int = 0,
    cess_paise: int = 0,
) -> str | None:
    """The reason this document's tax contradicts its own classification, or None.

    Returns a sentence a CA can act on rather than a boolean: the two causes
    have different remedies (change the rate, or change the classification) and
    which applies depends on what the CA meant.
    """
    tax = int(cgst_paise or 0) + int(sgst_paise or 0) + int(igst_paise or 0) \
        + int(cess_paise or 0)
    if tax <= 0:
        return None

    stype = (supply_type or "taxable").strip().lower()

    if stype in UNTAXED_SUPPLY_TYPES:
        return (
            f"This invoice is classified as a {_LABEL[stype]} supply but carries "
            f"{rupee_text(tax)} of GST. A {_LABEL[stype]} supply attracts no tax "
            f"(CGST §2(47)/§2(78)), and GSTR-1 reports it as value only — so the "
            f"tax would be charged to the customer and posted to the ledger while "
            f"the return declared none. Either set the line rates to 0% or change "
            f"the supply type to Taxable."
        )

    if is_reverse_charge:
        return (
            f"This invoice is marked as reverse charge but carries {rupee_text(tax)} "
            f"of GST. Under CGST §9(3)/(4) the RECIPIENT pays the tax — Rule 46(p) "
            f"requires the invoice to say so and the supplier does not charge it. "
            f"GSTR-1 would report this as rchrg=Y, telling the portal the customer "
            f"owes tax you have already collected from them. Either set the line "
            f"rates to 0% or untick reverse charge."
        )

    return None


# ── The two boxes that decide the return's table, disagreeing (POST-A-854) ────────────────────────────────────────────────

_SEZ_INVOICE_TYPES = frozenset({"SEZ_with_payment", "SEZ_without_payment"})
#: GSTN's own code for a place of supply outside India (`classifier.EXPORT_PLACE_OF_SUPPLY`).
_OUTSIDE_INDIA = "96"


def classification_notice(
    *,
    supply_type: str | None,
    invoice_type: str | None,
    place_of_supply: str | None = None,
    has_central_or_state_tax: bool = False,
    has_cess: bool = False,
) -> str | None:
    """What to look at where an invoice's supply type, invoice type and place of supply say different things, or None.

    A WARNING, NEVER A REFUSAL. Since 24-12-2026 both returns are built from the same reading (`gst_return_service.
    _supply_type_on_the_gstr3b` follows GSTR-1's table), so most of these invoices are declared in the right row as they stand; what is
    wrong is the invoice, which the CA can still change while it is a draft. IGST Act s.16(1) makes an export and a supply to a Special
    Economic Zone zero-rated, s.7(5) makes both inter-State, so they bear integrated tax and not central and State tax, and a deemed
    export (CGST s.147) is neither.
    """
    stype = (supply_type or "taxable").strip().lower()
    itype = (invoice_type or "Regular").strip()
    is_sez = itype in _SEZ_INVOICE_TYPES
    is_outside_india = str(place_of_supply or "").strip()[:2] == _OUTSIDE_INDIA

    if stype in UNTAXED_SUPPLY_TYPES:
        if not is_sez and itype != "Deemed_export":
            return None
        what, table = ("a supply to a Special Economic Zone", "6B") if is_sez else ("a deemed export", "6C")
        return (f"The Supply Type says {_LABEL[stype]} and the Invoice Type says {what}. As it stands GSTR-1 declares this invoice in Table "
                f"8 and not in Table {table}. If it is {what}, set the Supply Type to {'Zero-rated' if is_sez else 'Taxable'}; if not, set "
                "the Invoice Type to Regular.")

    if itype == "Deemed_export":
        return ("The Supply Type says Zero-rated and the Invoice Type says Deemed export. A deemed export (CGST Act section 147) is not "
                "zero-rated: both returns declare it as a taxable supply. Set the Supply Type to Taxable."
                if stype == "zero_rated" else None)

    said = []
    if stype == "taxable" and is_sez:
        said.append("The Supply Type says Taxable and the Invoice Type says a supply to a Special Economic Zone, which is zero-rated (IGST "
                    "Act section 16(1)). Set the Supply Type to Zero-rated, or the Invoice Type to Regular if the customer is not in a "
                    "Special Economic Zone.")
    elif stype == "taxable" and is_outside_india:
        said.append("The Supply Type says Taxable and the place of supply is outside India, so GSTR-1 declares this invoice as an export, "
                    "which is zero-rated (IGST Act section 16(1)). Set the Supply Type to Zero-rated, or correct the place of supply.")
    if has_central_or_state_tax and (is_sez or is_outside_india or stype == "zero_rated"):
        said.append("It also carries central or State tax. An export and a supply to a Special Economic Zone are inter-State (IGST Act "
                    "section 7(5)), so they bear integrated tax or none, and the zero-rated row of GSTR-3B has no place for the other two.")
    elif has_cess and stype == "taxable" and (is_sez or is_outside_india):
        said.append("Because it carries a cess, GSTR-3B keeps it in the row for ordinary taxable supplies while the Supply Type says Taxable.")
    return " ".join(said) or None


def classification_notice_for(invoice: dict) -> str | None:
    """`classification_notice` for a stored invoice."""
    return classification_notice(
        supply_type=invoice.get("supply_type"), invoice_type=invoice.get("invoice_type"), place_of_supply=invoice.get("supply_state_code"),
        has_central_or_state_tax=bool(int(invoice.get("cgst_paise") or 0) or int(invoice.get("sgst_paise") or 0)),
        has_cess=bool(int(invoice.get("cess_paise") or 0)))
