"""What the GST workspace routes are sent."""

from __future__ import annotations


from typing import Optional
from uuid import UUID
from pydantic import BaseModel, Field
from models.gst_period import PeriodMMYYYY, OptionalPeriodMMYYYY
from services import gst_2b_bulk_service
from models.fy import FYLabel


# ── Request Models ─────────────────────────────────────────────────────────────

class SaveGSTR1Request(BaseModel):
    client_id: str
    period: PeriodMMYYYY = Field(..., description="MMYYYY e.g. 042025")
    gstin: str
    payload_json: dict = Field(default_factory=dict)
    summary_json: dict = Field(default_factory=dict)
    total_taxable_paise: int = Field(default=0, description="Integer paise only")
    total_igst_paise: int = Field(default=0)
    total_cgst_paise: int = Field(default=0)
    total_sgst_paise: int = Field(default=0)
    total_cess_paise: int = Field(default=0)


class SaveGSTR3BRequest(BaseModel):
    client_id: str
    period: PeriodMMYYYY = Field(..., description="MMYYYY e.g. 042025")
    gstin: str
    payload_json: dict = Field(default_factory=dict)
    summary_json: dict = Field(default_factory=dict)
    tax_liability_paise: int = Field(default=0)
    itc_claimed_paise: int = Field(default=0)
    # The Table 6 set-off residual. DELIBERATELY NOT the challan — see the two
    # fields below, which is the whole of GST-01's remaining half.
    net_tax_paise: int = Field(default=0)
    # Table 3.1(d), which §49(4) with §2(82) makes payable in CASH: the credit
    # ledger may pay only "output tax", and output tax excludes "tax payable by
    # him on reverse charge basis". So this is never set off, and
    # cash_payable_paise — the residual PLUS this — is the challan the CA
    # actually pays. `filings.tax_payable_paise` is written from it.
    #
    # Defaulted to 0 rather than required, because a caller that has not been
    # updated must not start failing: 0 means "not stated", and the save path
    # falls back to net_tax_paise, which is what was recorded before.
    rcm_cash_paise: int = Field(default=0)
    cash_payable_paise: int = Field(default=0)
    # The `credit_ledger` block /from-books served (gst-06): the opening balance
    # of the electronic credit ledger this return was set off against, and what
    # it LEFT. Carried back unchanged and turned into columns by
    # `domain.gst.credit_ledger.statement_columns` — the next return opens with
    # this return's closing. None means "not stated" and leaves whatever a
    # saved return already records untouched; it is never read as a nil ledger.
    credit_ledger: Optional[dict] = None


class UpdateStatusRequest(BaseModel):
    status: str
    ca_approved: bool = False
    # Approving a return whose books have moved is refused by default. This is
    # the deliberate override — a CA who has looked at the difference and wants
    # the figures as computed. It is NOT defaulted true and NOT settable by
    # omission, because the whole point is that the refusal is seen.
    acknowledge_stale: bool = False
    # The acknowledgement the portal returns. Optional because the CA files on
    # the GST portal and may not have it to hand when they mark it submitted
    # here; recorded on both the return and the filings row when supplied.
    arn: Optional[str] = None
    # When the return was actually filed on the portal. REQUIRED when `status`
    # is "submitted" (PRE-A-007) and read on no other status: marking it in this
    # app can lag the portal by days, and the period lock and the s.37(3)
    # correction window key on the real filing date, not on when someone got
    # round to recording it. It is Optional in the model only because every
    # other status leaves it out; the route refuses a submit without it.
    #: judged by `_filed_date_or_refusal` (`checked_filed_date`) only when the status files the return, against the return's own period; a date sent with a status that
    #: files nothing is not judged, on purpose, and its refusal is the routes' own sentence (POST-A-380: bare on purpose)
    filed_date: Optional[str] = None


class GSTR2BBulkFile(BaseModel):
    #: The file's name as the browser knew it. Shown back beside its result and
    #: never trusted for anything: the month and the client both come from the
    #: file's own contents (gst-10).
    name: str = Field(default="", max_length=300)
    raw_data: dict = Field(default_factory=dict, description="GSTR-2B JSON from portal")


class GSTR2BBulkRequest(BaseModel):
    """Several clients' files in one action. NO client_id and NO period: each
    file says whose it is and which month it is for (gst-10)."""
    files: list[GSTR2BBulkFile] = Field(
        ..., min_length=1, max_length=gst_2b_bulk_service.MAX_FILES_PER_REQUEST)
    #: The drop this request belongs to (POST-A-057): absent on a drop's first
    #: request, which answers the id; every later request of the drop names it.
    drop_id: Optional[UUID] = None


class GSTR2BUploadRequest(BaseModel):
    client_id: str
    # gst-09: the month is READ OFF THE FILE (`data.rtnprd`), so a caller no
    # longer has to type it. Optional and only ever a CHECK: one that disagrees
    # with the file refuses the upload (`domain/gst/gstr2b_intake`). It is still
    # accepted because an API caller predating the file chooser sends one, and
    # because a file that names no period falls back to it.
    period: OptionalPeriodMMYYYY = None
    file_url: Optional[str] = None
    raw_data: dict = Field(default_factory=dict, description="GSTR-2B JSON from portal")


class GSTR9In(BaseModel):
    client_id: str
    financial_year: FYLabel  # e.g. "2025-26"
    gstin: str
    payload_json: dict = Field(default_factory=dict)
    summary_json: dict = Field(default_factory=dict)
    total_taxable_paise: int = 0
    total_igst_paise: int = 0
    total_cgst_paise: int = 0
    total_sgst_paise: int = 0
    total_tax_paise: int = 0


class GSTR9WorkingIn(BaseModel):
    client_id: str
    financial_year: FYLabel
    gstin: Optional[str] = None
    figures: Optional[GSTR9FiguresIn] = None


class GSTR9HeadsIn(BaseModel):
    """One of the CA's annual figures, by tax head, in paise (POST-A-630)."""
    igst_paise: int = Field(0, ge=0, le=10**15)
    cgst_paise: int = Field(0, ge=0, le=10**15)
    sgst_paise: int = Field(0, ge=0, le=10**15)
    cess_paise: int = Field(0, ge=0, le=10**15)


class GSTR9DemandHeadsIn(GSTR9HeadsIn):
    """A confirmed demand, which can carry interest, penalty and late fee beside the tax (FORM GSTR-9 Table 15E to 15G)."""
    interest_paise: int = Field(0, ge=0, le=10**15)
    penalty_paise: int = Field(0, ge=0, le=10**15)
    late_fee_paise: int = Field(0, ge=0, le=10**15)


class GSTR9FiguresIn(BaseModel):
    """The figures the year's monthly returns do not carry (POST-A-630). A figure left out is not stated, never nil."""
    itc_inputs: Optional[GSTR9HeadsIn] = None
    itc_capital_goods: Optional[GSTR9HeadsIn] = None
    itc_input_services: Optional[GSTR9HeadsIn] = None
    itc_availed_next_fy: Optional[GSTR9HeadsIn] = None
    itc_of_preceding_fy: Optional[GSTR9HeadsIn] = None
    igst_imports_availed_next_fy: Optional[GSTR9HeadsIn] = None
    rcm_unregistered_inputs: Optional[GSTR9HeadsIn] = None
    rcm_unregistered_capital_goods: Optional[GSTR9HeadsIn] = None
    rcm_unregistered_input_services: Optional[GSTR9HeadsIn] = None
    rcm_registered_inputs: Optional[GSTR9HeadsIn] = None
    rcm_registered_capital_goods: Optional[GSTR9HeadsIn] = None
    rcm_registered_input_services: Optional[GSTR9HeadsIn] = None
    late_fee_paid: Optional[GSTR9HeadsIn] = None
    itc_reversed_next_fy: Optional[GSTR9HeadsIn] = None
    itc_of_year_availed_next_fy: Optional[GSTR9HeadsIn] = None
    differential_tax_paid: Optional[GSTR9HeadsIn] = None
    # Table 15 (POST-B-098).
    refund_claimed: Optional[GSTR9HeadsIn] = None
    refund_sanctioned: Optional[GSTR9HeadsIn] = None
    refund_rejected: Optional[GSTR9HeadsIn] = None
    refund_pending: Optional[GSTR9HeadsIn] = None
    demand_confirmed: Optional[GSTR9DemandHeadsIn] = None
    demand_paid: Optional[GSTR9DemandHeadsIn] = None
    demand_pending: Optional[GSTR9DemandHeadsIn] = None

    def stored(self) -> dict:
        return {k: v.model_dump() for k, v in self if v is not None}


class GSTR9FromWorkingIn(BaseModel):
    client_id: str
    financial_year: FYLabel
    gstin: Optional[str] = None
    #: The CA's annual figures (POST-A-630). Sent, they are built into the draft and kept on it; left out, the year's draft's own
    #: figures are used, if it holds any.
    figures: Optional[GSTR9FiguresIn] = None


class ITCReversalIn(BaseModel):
    client_id: str
    journal_entry_id: str
    period: PeriodMMYYYY = Field(..., description="MMYYYY of the GSTR-3B this is declared in")
    reason_code: str = Field(..., description="rule_37 | rule_37a | section_16_2b | section_16_2c | other")
    igst_paise: int = Field(default=0, ge=0)
    cgst_paise: int = Field(default=0, ge=0)
    sgst_paise: int = Field(default=0, ge=0)
    cess_paise: int = Field(default=0, ge=0)
    purchase_bill_id: Optional[str] = None
    notes: Optional[str] = None


class ITCReclaimIn(BaseModel):
    client_id: str
    journal_entry_id: str
    period: PeriodMMYYYY
    reverses_id: str
    igst_paise: int = Field(default=0, ge=0)
    cgst_paise: int = Field(default=0, ge=0)
    sgst_paise: int = Field(default=0, ge=0)
    cess_paise: int = Field(default=0, ge=0)
    notes: Optional[str] = None
