"""What a customer or a supplier holds in credit: what is asked and what is answered (POST-A-969)."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from models.answers import Part
from models.iso_date import OptionalIsoDate
from models.said import fact

Party = Literal["customer", "supplier"]
CreditKind = Literal["receipt", "credit_note", "payment", "debit_note"]
PaymentMode = Literal["bank", "cash", "cheque", "upi", "neft", "rtgs", "online"]


class CreditPaidBack(BaseModel):
    kind: CreditKind
    credit_id: str
    #: how much of it, in the smallest unit of its own currency
    amount: int = Field(gt=0)


class RefundPlanIn(BaseModel):
    client_id: str
    credits: list[CreditPaidBack] = Field(min_length=1)
    #: today where none is given
    refund_date: OptionalIsoDate = None
    #: what the bank moved, asked for credits in a foreign currency
    rupees_paise: Optional[int] = Field(default=None, gt=0)


class RefundIn(RefundPlanIn):
    payment_mode: PaymentMode = fact("bank")
    bank_account_id: Optional[str] = None
    reference_no: Optional[str] = Field(default=None, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=500)


class CreditHeld(Part):
    """A receipt, a payment or a note with something left of it."""
    kind: CreditKind
    id: str
    number: str
    date: str
    currency: str
    minor_unit: int
    #: in the smallest unit of `currency`
    left: int
    carried_paise: int


class CreditPutAgainst(Part):
    """A part of one, put against another document after it was given."""
    kind: CreditKind
    allocation_id: str
    number: Optional[str]
    document_id: str
    document_no: str
    applied_on: str
    currency: str
    minor_unit: int
    amount: int


class RefundMade(Part):
    id: str
    number: str
    date: str
    currency: str
    minor_unit: int
    amount: int
    rupees_paise: int
    reference_no: Optional[str]
    journal_entry_id: str


class CreditsHeld(Part):
    credits: list[CreditHeld]
    left_paise: int
    applications: list[CreditPutAgainst]
    refunds: list[RefundMade]


class RefundPlan(Part):
    refund_date: str
    currency: str
    minor_unit: int
    amount: int
    carried_paise: int
    rupees_paise: int
    exchange_rate: str
    #: a gain above nil
    difference_paise: int
    why: str


class RefundRecorded(RefundPlan):
    id: str
    refund_no: str
    journal_entry_id: Optional[str]


class RefundUndone(Part):
    id: str
    refund_no: str
    reversed_on: str
    reversal_journal_id: Optional[str]


class ApplicationTakenBack(Part):
    allocation_id: str
    number: str
    document_no: str
    taken_back_on: str
    journal_entry_id: Optional[str]
