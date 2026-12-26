"""What can be a Permanent Account Number: the one rule, asked by every door where a PAN is typed and by the TDS engine (POST-A-078).

Income-tax Act 1961 s.139A(8) with Rule 114, and s.262 of the Income-tax Act 2025. The structure is the Department's own FAQs on PAN
(docs/compliance/sources/income-tax/faqs-on-permanent-account-number.txt, Q4; read 26-12-2026):

    * three letters, AAA to ZZZ;
    * a fourth that says what the holder is, one of the ten in `HOLDER_KINDS`;
    * the first letter of the surname, or of the name where the holder is not an individual (not checked here: this module is not told the name);
    * four digits, "sequential numbers running from 0001 to 9999";
    * a check letter, whose rule is not published, so nothing is said about it.

WHY IT MATTERS AND WAS NOT ONLY A TYPO CHECK. About a dozen modules each held the shape alone, so AAAAA0000A, which can be nobody's, was a
PAN: a payee recorded under it had tax deducted at the ordinary rate, where s.206AA(6) of the 1961 Act deems an invalid PAN not furnished at
all, and two payees typed under the same dummy were added up as one person.

A PAN THIS MODULE LETS THROUGH MAY STILL BE SOMEBODY ELSE'S. Only the Department's records can say that.

THE REDACTOR DOES NOT ASK THIS (domain/ai/redaction): it hides anything SHAPED like a PAN, because a mistyped one identifies its holder too.
"""
from __future__ import annotations

import re
from typing import Optional

PAN_SHAPE = re.compile(r"[A-Z]{5}[0-9]{4}[A-Z]")

#: The fourth letter, as the Department's FAQs list it.
HOLDER_KINDS = {
    "A": "an association of persons", "B": "a body of individuals", "C": "a company", "F": "a firm or an LLP",
    "G": "a government agency", "H": "a Hindu undivided family", "J": "an artificial juridical person", "L": "a local authority",
    "P": "an individual", "T": "a trust"}

NOT_THE_SHAPE = "PAN format is invalid. Expected: AAAAA9999A (5 uppercase letters + 4 digits + 1 uppercase letter)."


def normalised(value: Optional[str]) -> str:
    return (value or "").strip().upper()


def pan_problem(value: Optional[str]) -> Optional[str]:
    """Why this cannot be a PAN, in a sentence for the person who typed it, or None. A blank is not a PAN; whether one may be left out is
    the caller's own rule."""
    pan = normalised(value)
    if not PAN_SHAPE.fullmatch(pan):
        return NOT_THE_SHAPE
    if pan[3] not in HOLDER_KINDS:
        return (f"{pan} cannot be a PAN: its fourth letter says what the holder is, and {pan[3]} is not one of the ten the Department "
                "uses (P an individual, C a company, F a firm or an LLP, H an HUF, T a trust, and A, B, G, J and L).")
    if pan[5:9] == "0000":
        return f"{pan} cannot be a PAN: its four digits run from 0001 to 9999."
    return None


def is_pan(value: Optional[str]) -> bool:
    return pan_problem(value) is None
