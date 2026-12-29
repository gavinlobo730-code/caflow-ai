"""How a CLIENT's own invoices look and ask to be paid, and the words its invoice mail opens with (POST-B-207, decided by the owner 30-11-2026).

Settings, Branding and Invoice Settings are the PRACTICE's and reach the practice's own invoices only: its bank account on a client's sales invoice would ask the client's
customer to pay the accountant. So a client's logo, colour, tagline, bank account, UPI ID and footer are kept with the client, and reach that client's sales invoices and
the mail that carries one, and nothing else. Where a logo and a signature sit stays the practice's templates' business.

THE BANK ACCOUNT IS CHOSEN, NOT TYPED. It is one of the client's accounts on Banking, so the number a customer pays into is the number whose statement is reconciled, and an
account that is switched off there stops being printed here.

Pure: nothing is read here.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Optional

from domain.branding import email_template

#: The fields a client's wording may use, each measured at the sender (`services/client_invoice_look_service.wording_of`).
MAIL_FIELDS: dict[str, str] = {
    "customer_name": "Customer's name", "business_name": "The client's own name", "invoice_number": "Invoice number", "invoice_amount": "Invoice total", "due_date": "Due date",
}
_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")
_UPI = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*@[A-Za-z][A-Za-z0-9]*")
LONGEST = {"tagline": 120, "footer_text": 400, "mail_opening": 2000, "upi_id": 100}
_WORDS_FOR = {"tagline": "The line under the title", "footer_text": "The footer", "mail_opening": "The opening of the mail", "upi_id": "The UPI ID"}


def tidy(value: Optional[str]) -> Optional[str]:
    return (value or "").strip() or None


def look_problem(said: Mapping[str, Optional[str]]) -> Optional[str]:
    """What is wrong with what was typed, as a sentence, or None."""
    for key, longest in LONGEST.items():
        if len(said.get(key) or "") > longest:
            return f"{_WORDS_FOR[key]} can be {longest:,} characters at most."
    if said.get("accent_colour") and not _COLOUR.fullmatch(str(said["accent_colour"])):
        return "Choose the colour again. It is written like #1F4E79."
    if said.get("upi_id") and not _UPI.fullmatch(str(said["upi_id"])):
        return "A UPI ID is a name, an @ and the bank's handle, like acmetraders@okhdfcbank."
    unknown = [f for f in email_template.placeholders_in(said.get("mail_opening")) if f not in MAIL_FIELDS]
    if unknown:
        return (f"{', '.join('{{' + f + '}}' for f in unknown)} is not a field this mail can fill in. It can use "
                f"{', '.join('{{' + f + '}}' for f in MAIL_FIELDS)}.")
    return None


def account_label(account: Mapping[str, Any]) -> str:
    """An account to choose from: the bank and the last four digits, which is enough to tell two apart."""
    number = re.sub(r"\s", "", str(account.get("account_no") or ""))
    return f"{account.get('bank_name') or 'Bank'}, account ending {number[-4:]}" if len(number) > 4 else str(account.get("bank_name") or "Bank")


def branding_of(look: Optional[Mapping[str, Any]], account: Optional[Mapping[str, Any]], *, holder: str, logo: Optional[bytes]) -> dict[str, Any]:
    """The look in the words the page renderer reads (`invoice_pdf_service._render_tax_invoice`'s `branding`)."""
    look = look or {}
    out: dict[str, Any] = {"tagline": look.get("tagline"), "primary_color": look.get("accent_colour"), "upi_id": look.get("upi_id"), "footer_text": look.get("footer_text"),
                           "logo_bytes": logo}
    if account:
        out.update(bank_name=account.get("bank_name"), account_number=account.get("account_no"), ifsc_code=account.get("ifsc"), account_holder=holder)
    return {k: v for k, v in out.items() if v}


def opening_of(look: Optional[Mapping[str, Any]], values: Mapping[str, Any]) -> Optional[str]:
    """The client's own opening as HTML, or None where it wrote none or uses a field this invoice has nothing for: the mail then goes in its usual words, because a sentence
    with a hole in it is worse than one that is merely plain."""
    text = email_template.render((look or {}).get("mail_opening"), dict(values), known=MAIL_FIELDS)
    return email_template.as_html(text) if text else None
