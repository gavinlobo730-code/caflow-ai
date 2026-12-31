"""Which GST registration of the client a return is built for (CGST Act s.25(4): each is a person of its own)."""

from __future__ import annotations


from typing import Optional
from fastapi import HTTPException


# ── Helpers ───────────────────────────────────────────────────────────────────

# ── Endpoints ─────────────────────────────────────────────────────────────────

def _no_return_for(errors) -> HTTPException:
    """A registration number or a period no return can be built for, in the sentences a person reads, with each error beside them for a program. It used to carry
    the list alone, so a screen printed the answer's own text."""
    said = " ".join(e.message if e.message.endswith(".") else f"{e.message}." for e in errors)
    return HTTPException(status_code=422, detail={"message": said, "validation_errors": [e.as_dict() for e in errors]})


def _client_registration(db, firm_id: str, client_id: str,
                         gstin: Optional[str] = None):
    """Which GST registration this request is for, firm-scoped.

    Delegates to `domain/gst/registrations` through its service rather than
    reading `clients.gstin` directly, so the answer is the same one the
    registration screen shows and a second registration is reachable at all
    (GST-20). With no `gstin` the answer is the primary, which is exactly what
    this function returned before.

    THE WHOLE REGISTRATION, not only its number (GST-11). It has always carried
    `filing_frequency` and `state_code`, and the return engine threw both away
    — so a QRMP registration (Rule 61A) was quoted the quarterly due date by
    the compliance layer and then handed a one-month return by this one.
    """
    from services import client_gst_registration_service as regs
    return regs.resolve(db, firm_id, client_id, gstin)


def _client_gstin(db, firm_id: str, client_id: str,
                  gstin: Optional[str] = None) -> str:
    """The registration's GSTIN alone, for callers that need nothing else."""
    return _client_registration(db, firm_id, client_id, gstin).gstin
