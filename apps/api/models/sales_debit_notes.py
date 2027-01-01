"""What the sales debit note routes are sent."""
from __future__ import annotations

from typing import ClassVar, FrozenSet
from pydantic import field_validator
from models.iso_date import IsoDate, PatchIsoDate
from models.invoices import SalesNoteLineIn, registration_choice
from models.note_rate import HowTheBooksTakeIt


class SalesDebitNoteIn(HowTheBooksTakeIt):
    client_id: str
    customer_id: str
    debit_note_date: IsoDate  # YYYY-MM-DD
    lines: list[SalesNoteLineIn]
    sales_invoice_id: str | None = None
    reason: str | None = None
    #: Asked only of a note against no document, and only where the two States on record would not say it right (services/tax_heads_service).
    is_interstate: bool | None = None
    #: The note the Notes box on the new-debit-note screen takes (the create model had no such field, so a note typed there was dropped: POST-A-399).
    notes: str | None = None
    #: Which of the client's GST registrations it is issued under (POST-B-091). A note against an invoice takes the invoice's; one
    #: against none takes this, and none chosen is the client's main registration.
    registration_gstin: str | None = None

    @field_validator("notes")
    @classmethod
    def _a_blank_note_is_no_note(cls, v):
        return (v.strip() or None) if isinstance(v, str) else v

    @field_validator("registration_gstin")
    @classmethod
    def _registration_choice(cls, v):
        return registration_choice(v)

    @field_validator("lines")
    @classmethod
    def at_least_one_line(cls, v: list) -> list:
        if not v:
            raise ValueError("Debit note must have at least one line.")
        return v


class SalesDebitNoteUpdateIn(HowTheBooksTakeIt):
    """The note can be cleared (POST-A-399): `notes` is typed by the person, is not a Rule 46 / s.34 particular and is a NULL-able column, so a
    request that sends it as null (or blank) takes it away (`models.clearable.patch_dict`). Everything else reads null as "not sent"."""
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"notes"})
    #: What a DRAFT may take away and an issued note may not (POST-A-399, the sixth slice): the document it is raised against and its reason.
    #: A create takes neither, so a draft may be without them; on an issued note both are frozen and a null still reads "not sent".
    CLEARABLE_ON_A_DRAFT: ClassVar[FrozenSet[str]] = frozenset({"sales_invoice_id", "reason"})
    customer_id: str | None = None
    debit_note_date: PatchIsoDate = None
    sales_invoice_id: str | None = None
    reason: str | None = None
    is_interstate: bool | None = None
    lines: list[SalesNoteLineIn] | None = None
    notes: str | None = None
    #: A draft's registration (POST-B-091); refused on an issued note. A null reads "not sent".
    registration_gstin: str | None = None

    @field_validator("registration_gstin")
    @classmethod
    def _registration_choice(cls, v):
        return registration_choice(v)
