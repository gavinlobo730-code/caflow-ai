"""The two from-books request shapes: build GSTR-1 or GSTR-3B from a client's books for one period and registration.

Moved out of routers/gst.py (POST-A-619, 12-12-2026, IST) so the GST workspace's build-and-keep doors take the same
shape without one router importing another for a model. `services/gst_from_books/` imports them under the same names.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from models.gst_period import PeriodMMYYYY


class CashInLedger(BaseModel):
    """What was in the electronic cash ledger on the due date and stayed there until the return was filed, by head, in paise (POST-A-599).

    Rule 88B(1)'s proviso leaves it out of the interest on a late return. The portal's ledger is not read here, so it is the CA's figure;
    a head left out is nil, and leaving the whole block out means it was not given, which the answer says.
    """
    igst: int = Field(default=0, ge=0)
    cgst: int = Field(default=0, ge=0)
    sgst: int = Field(default=0, ge=0)
    cess: int = Field(default=0, ge=0)


class FromBooksRequest(BaseModel):
    client_id: str
    period: PeriodMMYYYY  # MMYYYY
    #: See BuildGSTR1Request above — None means unrecorded, not zero.
    aggregate_turnover_paise: Optional[int] = None
    # The date the return is (or will be) filed — GST-21. OPTIONAL, and that is
    # the point: a return being prepared has no filing date, and substituting
    # today would give Table 5.1 an interest figure that changes every day it
    # is not filed. Given, §50(1) interest is computed per head off the CASH
    # payable (Rule 88B(1)); omitted, 5.1 stays zeros as it always was.
    #
    # GSTR-1 has no interest or late-fee table of its own, so this reaches the
    # 3B path only.
    filed_on: Optional[date] = None
    #: Used only with `filed_on`, and only by GSTR-3B's Table 5.1.
    cash_in_ledger: Optional[CashInLedger] = None
    # WHICH REGISTRATION THIS RETURN IS FOR (GST-20). CGST Act s.25(1) makes
    # registration state-wise and s.25(2) allows one per place of business, so
    # one client may hold several GSTINs and each owes its own return.
    #
    # OPTIONAL, and omitting it means the PRIMARY — which is what every caller
    # predating this meant and still means, so no existing screen changes
    # behaviour. A GSTIN the client does not hold is REFUSED rather than
    # falling back to the primary: filing one registration's return under
    # another's number is the failure this exists to prevent.
    gstin: Optional[str] = None
    # WHICH REGIME THIS RETURN IS BUILT UNDER (GST-11). Rule 61A with the
    # proviso to CGST s.39(1) lets a person with up to Rs 5 crore of
    # preceding-year turnover furnish GSTR-1 and GSTR-3B QUARTERLY, and the
    # registration records which. OMITTING IT MEANS THE REGISTRATION'S OWN,
    # which is the answer nearly every caller wants.
    #
    # It is settable because `filing_frequency` is the position TODAY and a
    # return may be rebuilt for an earlier period: a client who moved off QRMP
    # last April would otherwise have last year's quarters recomputed as
    # months. There is no history column to read, so the caller may SAY — the
    # `domain/tds/deductor.resolve` shape — and what was used comes back in
    # `period_window` either way.
    filing_frequency: Optional[str] = None

    @field_validator("filing_frequency")
    @classmethod
    def _a_frequency_the_act_has(cls, v):
        """Refused at the boundary, against the ENGINE's own vocabulary.

        Both database columns CHECK to the two values, so a third one means
        the caller invented it — and coercing it to monthly would build a
        one-month return for somebody who asked for a quarter and say nothing.
        """
        if v is None or not str(v).strip():
            return None
        from domain.gst import return_period
        return return_period.normalise_frequency(v)


class GSTR1FromBooksRequest(FromBooksRequest):
    """`FromBooksRequest` plus the one switch only GSTR-1 has (gst-33).

    A separate class rather than a field on the shared one: GSTR-3B has no
    amendment tables, and a parameter that does nothing on one of its two
    endpoints is one a caller sets and trusts.
    """
    #: THE MAIN BUILD CARRIES THE AMENDMENTS THIS PERIOD OWES, BY DEFAULT.
    #: CGST Act §37: a filed GSTR-1 can never be revised, so a correction to an
    #: earlier period is declared in a LATER return's amendment tables — and the
    #: corrections used to live in a SECOND file (`/gstr1/with-amendments`, an
    #: Amendments-tab download), so a CA had to know to upload that one instead
    #: of the one the GSTR-1 screen built. False builds the return without them
    #: and says so in `amendments.included`; the screens show the count either
    #: way. The flag costs nothing to set and is the way out if the amendments
    #: cannot be worked out — see `_with_outstanding_amendments`.
    include_amendments: bool = True
