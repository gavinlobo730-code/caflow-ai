"""What the routes of FORM GSTR-5 answer: a non-resident taxable person's month, table by table (POST-A-966)."""
from __future__ import annotations

from typing import Optional

from models.answers import ABSENT, Part


class Gstr5Rate(Part):
    """One rate of a document. `rate` is null where a purchase on reverse charge has no lines to say it."""
    rate: Optional[float]
    taxable_paise: int
    igst_paise: int
    cgst_paise: int
    sgst_paise: int
    cess_paise: int


class Gstr5ImportRate(Part):
    rate: Optional[float]
    taxable_paise: int
    igst_paise: int
    cess_paise: int
    itc_igst_paise: int
    itc_cess_paise: int


class Gstr5BillOfEntry(Part):
    number: str
    dated: str
    port_code: str
    assessable_paise: int
    value_paise: int
    rows: list[Gstr5ImportRate]


class Gstr5Sold(Part):
    """A document sold on: an invoice, or in Table 8 a note or a corrected document, with the one it corrects."""
    gstin: str
    number: str
    dated: str
    value_paise: int
    place_of_supply: str
    rows: list[Gstr5Rate]
    kind: str = ABSENT
    original_number: str = ABSENT
    original_dated: str = ABSENT
    original_gstin: str = ABSENT
    why: str = ABSENT


class Gstr5Consumers(Gstr5Rate):
    place_of_supply: str


class Gstr5ConsumersPutRight(Part):
    month: str
    inter_state: bool
    place_of_supply: str
    rows: list[Gstr5Rate]


class Gstr5TaxDue(Part):
    a: list[Gstr5Rate]
    c: list[Gstr5Rate]


class Gstr5HeadPaid(Part):
    head: str
    name: str
    payable_paise: int
    cash_paise: int
    igst_credit_paise: int
    cess_credit_paise: int


class Gstr5Credit(Part):
    igst_paise: int
    cess_paise: int


class Gstr5OpeningCredit(Gstr5Credit):
    month_name: Optional[str]


class Gstr5NoTable(Part):
    what: str
    number: str
    dated: str
    taxable_paise: int
    why: str


class Gstr5EarlierMonth(Part):
    month: str
    number: str
    why: str


class Gstr5HeadInterest(Part):
    head: str
    name: str
    paise: int


class Gstr5Late(Part):
    """What a late month costs. `days` and `fee_paise` are null where the due date, or the fee, is not known, and `said` says why."""
    days: Optional[int]
    on: str
    interest: list[Gstr5HeadInterest]
    fee_paise: Optional[int]
    said: list[str]


class Gstr5FiledAs(Part):
    filed_on: str
    arn: str


class Gstr5Month(Part):
    gstin: str
    period: str
    month: str
    first_day: str
    last_day: str
    due_on: Optional[str]
    registered_from: Optional[str]
    registered_to: Optional[str]
    not_recorded_before: list[str]
    filed: Optional[Gstr5FiledAs]
    table_3: list[Gstr5BillOfEntry]
    table_5: list[Gstr5Sold]
    table_6: list[Gstr5Sold]
    table_7a: list[Gstr5Consumers]
    table_7b: list[Gstr5Consumers]
    table_8a: list[Gstr5Sold]
    table_8b: list[Gstr5Sold]
    table_8c: list[Gstr5Sold]
    table_9: list[Gstr5ConsumersPutRight]
    table_10: Gstr5TaxDue
    table_11: list[Gstr5HeadPaid]
    opening_credit: Gstr5OpeningCredit
    credit_of_month: Gstr5Credit
    credit_left: Gstr5Credit
    no_table_for: list[Gstr5NoTable]
    carry_forward: list[Gstr5EarlierMonth]
    needs_decision: list[Gstr5EarlierMonth]
    to_put_right: list[str]
    notes: list[str]
    late: Optional[Gstr5Late]


class Gstr5Deadline(Part):
    """What became of the month's deadline on the compliance calendar."""
    state: str
    closed: bool
    message: str
    obligation_id: Optional[str]


class Gstr5Recorded(Part):
    gstin: str
    period: str
    month: str
    filed_on: str
    arn: str
    obligation: Gstr5Deadline


class Gstr5TakenBack(Part):
    gstin: str
    period: str
    month: str
