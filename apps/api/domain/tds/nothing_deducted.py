"""A payment on which no tax was deducted, and which the residents' statement still has to carry (POST-A-940).

THE RULE (read 27-12-2026 IST in the stored texts). Sub-rule (4) of rule 31A of the 1962 Rules has the deductor furnish the particulars of an amount paid or
credited "on which tax was not deducted in view of" a certificate of no deduction under section 197 (clause v), "the compliance of provisions
of sub-section (6) of section 194C by the payee", which is a transporter's declaration (clause vi), and "the furnishing of declaration under
sub-section (1) or sub-section (1A) or sub-section (1C) of section 197A", which is Form 15G or 15H (clause vii). From tax year 2026-27 rule
211(4) of the 2026 Rules has the statement carry a Form No. 121 declaration with its number "regardless of the fact that no tax has been
deducted", and section 393(4), Table Sl. No. 8, makes furnishing the transporter's particulars a CONDITION of not deducting. Annexure 6 of both
file formats has a letter for each: A, B and T, and says which sections each may stand on.

A REASON IS WHAT WAS RECORDED, NEVER A GUESS. A certificate is the number on the bill or the advance. A declaration is a row of the client's own
register (`no_deduction_declaration`), of the payee's PAN, for the year the payment is in, received on or before the day of the payment. A payment
with neither is not carried, because it may simply be below the limit, and a letter chosen for it would state a reason nobody gave.

WHAT IT NAMES INSTEAD OF DECIDING. A payee whose declaration is on record and from whom tax WAS deducted; a payment that says no section; a
section the declaration does not reach.

Pure: no database and no clock.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Optional

from domain.day_text import day_text
from domain.tds import no_deduction_declaration as ndd
from domain.tds.section_rates import parent_of

CERTIFICATE, DECLARATION, TRANSPORTER = "A", "B", "T"

#: The sections the declaration of a payee may stand on, by the parent section the books keep: Annexure 6 of the 26Q format (version 7.8) and of Form
#: No. 140's. The clauses of 194-I are both in it.
DECLARATION_REACHES = frozenset({"192A", "193", "194", "194A", "194D", "194DA", "194EE", "194I", "194K"})
TRANSPORTER_REACHES = frozenset({"194C"})


@dataclass(frozen=True)
class Declared:
    """One declaration of the register, as this test needs it."""
    form: str
    pan: str
    financial_year: str
    received_on: str                      # YYYY-MM-DD
    number: Optional[str] = None

    @property
    def is_transporters(self) -> bool:
        return self.form == ndd.FORM_TRANSPORTER

    @property
    def words(self) -> str:
        return ("a transporter's declaration" if self.is_transporters else "Form No. 121" if self.form == "121" else f"Form {self.form}")

    def reaches(self, section: Optional[str]) -> bool:
        return parent_of(str(section or "")) in (TRANSPORTER_REACHES if self.is_transporters else DECLARATION_REACHES)


@dataclass(frozen=True)
class Reason:
    flag: str
    sentence: str
    declaration_number: Optional[str] = None


def in_force(declarations: Iterable[Declared], *, pan: Optional[str], on_date: str, fy: str) -> list[Declared]:
    """This payee's declarations for the year that had been received by the day of the payment, the latest received first."""
    who = str(pan or "").strip().upper()
    found = [d for d in declarations if who and d.pan == who and d.financial_year == fy and d.received_on <= on_date[:10]]
    return sorted(found, key=lambda d: d.received_on, reverse=True)


def reason_for(*, section: Optional[str], pan: Optional[str], on_date: str, fy: str, certificate_no: Optional[str],
               declarations: Iterable[Declared]) -> Optional[Reason]:
    """Why nothing was deducted from this payment, in the statement's own letter, or None where nothing recorded says."""
    if certificate_no:
        return Reason(CERTIFICATE, f"No tax deducted: certificate {certificate_no} for no deduction.")
    for d in in_force(declarations, pan=pan, on_date=on_date, fy=fy):
        if d.reaches(section):
            return Reason(TRANSPORTER if d.is_transporters else DECLARATION,
                          f"No tax deducted: {d.words} received on {day_text(d.received_on)}.", None if d.is_transporters else d.number)
    return None
