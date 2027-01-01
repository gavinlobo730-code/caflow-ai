"""
Pydantic request models for accounting endpoints.
Double-entry: debit_paise == credit_paise enforced at validation level.
CGST Act §2(59): all money values stored as integer paise (never float).
"""
import re
from datetime import date as _date
from pydantic import Field, BaseModel, field_validator, model_validator
from typing import Optional
from enum import Enum
from domain.money_sentence import rupee_text
from models.iso_date import IsoDate, OptionalIsoDate, PatchIsoDate
from models.said import fact


_WHITE_SPACE = re.compile(r"[ \t\n\r\f\v]+")


def one_line(v):
    """A place or a keeper of an asset as one line (migration 591): every run of ASCII white space is one space, the ends are trimmed,
    and a blank is none. `record_fixed_asset_movement` tidies the same way with the same explicit class (never `\\s`, whose reach
    over a non-breaking space differs between Python and Postgres), so a place typed on the asset and one typed on a movement compare
    alike. Anything that is not a string is left to the field's own type."""
    if isinstance(v, str):
        return _WHITE_SPACE.sub(" ", v).strip(" ") or None
    return v


def _posting_date(v: Optional[str]) -> Optional[str]:
    """A posting date is an ISO date, and nothing else (ACC-27).

    `entry_date` was a bare `str` with no validator, unlike the FYLabel
    discipline CLAUDE.md mandates one field over — and the consequence was not
    a bad-looking record. Two layers parse this string DIFFERENTLY:
    period_validation_service uses `strptime("%Y-%m-%d")`, which accepts
    "2025-4-1", and phase2_journal_service uses `date.fromisoformat`, which
    (before Python 3.11 relaxed it, and by intent here) does not. So a
    single-digit month passed the firm-level lock, failed the client-level
    parse, and the kernel treated the failure as "no year lock" — posting into
    a client year that year-end finalisation had closed. Postgres then stored
    it happily, because it is a valid DATE.

    Refused at the boundary AND in the kernel. Two checks for one rule is
    usually the thing to avoid; here the kernel is reached by paths that never
    construct a Pydantic model at all, so neither is redundant.
    """
    if v is None:
        return v
    s = str(v).strip()
    try:
        _date.fromisoformat(s)
    except (TypeError, ValueError) as _cause:
        raise ValueError(
            f"entry_date must be an ISO date, YYYY-MM-DD — got '{v}'."
        ) from _cause
    return s


class AccountType(str, Enum):
    """The five account types, spelled the way the DATABASE spells them.

    `chart_of_accounts.account_type` carries
    `CHECK (account_type IN ('Asset','Liability','Equity','Revenue','Expense'))`
    — migration 003 — and `domain/reporting/schedule_iii.py` classifies on
    `typ == "revenue"`. This enum said `INCOME = "Income"` and had no REVENUE
    member at all, so the one revenue-shaped option the API accepted was the
    one value the database refuses: `POST /api/accounting/accounts` wrote
    "Income" verbatim and Postgres answered with a CHECK violation the CA read
    as "could not create the account". There was NO WAY to create a revenue
    ledger through that endpoint.

    Measured on production before the fix: Asset 42, Expense 40, Liability 24,
    Revenue 19, Equity 8, and ZERO 'Income' — which is what the constraint
    refusing every one of them looks like from outside.

    Why no test caught it: MOCK MODE HAS NO CHECK CONSTRAINT. The mock path
    accepts "Income" happily, so the ~12,000-test suite exercised the broken
    value and passed. `tests/test_the_api_speaks_the_database_s_account_types.py`
    now reads the constraint out of the migration and compares, so the two
    cannot drift again without a test saying so.
    """
    ASSET = "Asset"
    LIABILITY = "Liability"
    EQUITY = "Equity"
    REVENUE = "Revenue"
    EXPENSE = "Expense"

    @classmethod
    def _missing_(cls, value):
        """Accept "Income" and fold it to "Revenue".

        The same shape as `schedule_iii.CAPTION_ALIASES`: one canonical
        spelling, and the older one honoured on the way IN so nothing that
        already sends it starts failing. `services/coa_seed_service.py` records
        that both spellings have been in circulation, and migration 098 queries
        `account_type IN ('Income','Revenue')` for the same reason.

        Case-folded, because a caller that sends "income" or "REVENUE" means
        the same account type and a 422 there teaches nothing.
        """
        if not isinstance(value, str):
            return None
        folded = value.strip().lower()
        if folded == "income":
            return cls.REVENUE
        for member in cls:
            if member.value.lower() == folded:
                return member
        return None


class AccountIn(BaseModel):
    name: str
    code: Optional[str] = None
    account_type: AccountType
    parent_id: Optional[str] = None
    description: Optional[str] = None
    is_active: bool = True

    # ACC-09. chart_of_accounts has carried these since migration 057 and
    # nothing but the CSV import ever wrote them, so Account Groups rendered
    # every account of every firm under one "Ungrouped → General" heading —
    # the screen was not broken, it was being told nothing.
    #
    # They are TEXT and not a foreign key on purpose: they are the Indian
    # chart's own vocabulary ("Current Assets" → "Sundry Debtors"), which every
    # practice words slightly differently and which the Tally import brings in
    # verbatim. parent_id is the structural link; these two are the grouping a
    # CA reads the trial balance by.
    parent_group: Optional[str] = None
    sub_group: Optional[str] = None

    # ACC-11. `account_subtype` is the account's own NATURE — "Bank Account",
    # "Trade Receivables", "Plant & Machinery" — and until now only the CSV
    # importer could set it. Everything created through the product had none.
    #
    # That was cosmetic once and is not any more. `domain/reporting/
    # schedule_iii.classify` scans the subtype for the keywords that place an
    # account on the Balance Sheet, and since the year-end statements began
    # DERIVING their classification (domain/reporting/year_end_lines), an
    # account with no subtype falls to DEFAULT_ACCOUNT_TYPE_MAP's coarse
    # answer: every Asset presents as Other Current Assets, every Liability as
    # Other Current Liabilities. A CA creating "HDFC Current Account" in the
    # app got a bank account presented as Other Current Assets, on the balance
    # sheet and in every year-end schedule.
    #
    # Free text, like `parent_group` / `sub_group` and like the column itself:
    # it is the Indian chart's own vocabulary, the Tally import brings it in
    # verbatim, and the classifier keyword-scans rather than matching a list.
    # The UNAMBIGUOUS override is `schedule_iii_mapping` below, which IS
    # validated against the caption list, because that one is a decision
    # rather than a description.
    account_subtype: Optional[str] = None

    # Settable AT CREATION, not only as a correction. ACC-10 put this on
    # AccountUpdateIn; leaving it off here meant a CA who knew where an account
    # belonged had to save it wrong and then edit it.
    schedule_iii_mapping: Optional[str] = None

    @field_validator("schedule_iii_mapping")
    @classmethod
    def known_caption_on_create(cls, v: Optional[str]) -> Optional[str]:
        """The same rule as AccountUpdateIn's — an unrecognised caption is
        ignored by the classifier, so accepting one would be a screen that
        says "saved" and changes nothing."""
        if v is None:
            return v
        text = v.strip()
        if text == "":
            return ""
        from domain.reporting.schedule_iii import CAPTIONS
        if text not in CAPTIONS:
            raise ValueError(
                f"{text!r} is not a Schedule III caption. One of: "
                + ", ".join(sorted(CAPTIONS)))
        return text

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Account name cannot be blank.")
        return v.strip()


class LedgerUseIn(BaseModel):
    """Which of the practice's ledgers the product should post something to (POST-B-174): a key of
    `services/control_ledger_service.EVERY_USE`, and the ledger."""
    key: str = Field(..., min_length=1, max_length=60)
    account_id: str = Field(..., min_length=1, max_length=60)


class AccountUpdateIn(BaseModel):
    """A correction to a ledger. account_type is deliberately absent — it
    decides which side of the trial balance the account falls on, so changing
    it after a posting silently restates every report."""
    name: Optional[str] = None
    code: Optional[str] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None
    parent_id: Optional[str] = None
    parent_group: Optional[str] = None
    sub_group: Optional[str] = None
    # ACC-11 — correctable, because an account created before this existed has
    # none and presents under the coarse fallback until somebody can set one.
    # See AccountIn.account_subtype for why that matters.
    account_subtype: Optional[str] = None
    # Where this account presents on the statutory statements (ACC-10). Until
    # now `chart_of_accounts.schedule_iii_mapping` could only be set by the CSV
    # importer, and the Schedule III Mapping screen told the CA to "set it
    # during import" — which meant re-importing the whole chart of accounts to
    # correct one line. It is an ordinary correction to a ledger, so it belongs
    # on the ordinary correction endpoint.
    #
    # Validated against domain/reporting/schedule_iii.CAPTIONS rather than left
    # free text: the column has no CHECK, and an unrecognised string is ignored
    # by the classifier, so accepting one would be a screen that says "saved"
    # and changes nothing — the exact complaint ACC-10 is.
    schedule_iii_mapping: Optional[str] = None

    # The same decision for a client that follows Ind AS: which Schedule III Division II line the account is shown on (POST-B-342). A code of
    # `domain/reporting/ind_as.LINES`; "" goes back to the rule.
    ind_as_line: Optional[str] = None

    @field_validator("ind_as_line")
    @classmethod
    def known_division_ii_line(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v.strip() == "":
            return None if v is None else ""
        from domain.reporting.ind_as import CODES
        if v.strip() not in CODES:
            raise ValueError("That is not a line of Schedule III Division II. Choose one from the list on the statements.")
        return v.strip()

    @field_validator("schedule_iii_mapping")
    @classmethod
    def known_caption(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        text = v.strip()
        if text == "":
            # Explicitly clearing the mapping, which returns the account to the
            # subtype scan. Stored as NULL, not "".
            return ""
        from domain.reporting.schedule_iii import CAPTIONS
        if text not in CAPTIONS:
            raise ValueError(
                f"{text!r} is not a Schedule III caption. One of: "
                + ", ".join(sorted(CAPTIONS)))
        return text


class JournalLineIn(BaseModel):
    account_id: str
    debit_paise: int = 0
    credit_paise: int = 0
    narration: Optional[str] = None
    #: ACC-13, migration 418. Which part of the client's business this line
    #: belongs to. OPTIONAL AND USUALLY ABSENT, which is the norm rather than
    #: an omission: a bank leg and a tax leg belong to no department, and only
    #: the expense and revenue legs of a voucher carry one. The service refuses
    #: a centre that is not this client's (and the database refuses it again,
    #: because the column carries only a global FK — migration 418 extended
    #: 360's statement-level trigger).
    cost_centre_id: Optional[str] = None
    #: Migration 983 (POST-B-180, POST-B-186): whom a line on Trade Receivables or Trade Payables is for, and the invoice or bill it settles. All optional:
    #: a line with a party and no document is an amount on their account.
    customer_id: Optional[str] = None
    vendor_id: Optional[str] = None
    settles_invoice_id: Optional[str] = None
    settles_bill_id: Optional[str] = None

    @model_validator(mode="after")
    def exactly_one_side(self) -> "JournalLineIn":
        if self.debit_paise < 0 or self.credit_paise < 0:
            raise ValueError("debit_paise and credit_paise must be non-negative integers.")
        if self.debit_paise == 0 and self.credit_paise == 0:
            raise ValueError("Each journal line must have either a debit or credit amount.")
        if self.debit_paise > 0 and self.credit_paise > 0:
            raise ValueError("A journal line cannot have both debit and credit amounts.")
        return self


# Manual journals may only use the entry types the journal_entries CHECK
# constraint allows (Sales/Purchase/Payment/Receipt/Journal/Contra/Opening).
ALLOWED_JOURNAL_ENTRY_TYPES = {
    "Journal", "Contra", "Payment", "Receipt", "Sales", "Purchase", "Opening",
}


#: Said by the server for a blank reference on an edit, and by the journal editor before anything is sent. One sentence, held equal
#: to the screen's by tests/test_a_journal_reference_is_changed_and_never_removed.py.
JOURNAL_REFERENCE_NOT_REMOVED = (
    "A journal entry's reference can be changed but not removed: enter the new reference. "
    "Every entry carries one (one is given when none is typed), and it is part of what stops the same voucher being posted twice."
)


class JournalEntryUpdateIn(BaseModel):
    """A correction to an existing entry. Every field optional — a CA fixing a
    narration should not have to resend the lines.

    EXCEPT on a posted entry, where `lines` (if the amounts are changing at all)
    must be the COMPLETE set. edit_posted_journal replaces the lines wholesale
    so that the audit trigger records a clean before/after for every figure, and
    so the Dr = Cr check runs against what the entry will actually be rather
    than a fragment of it.

    client_id is absent on purpose: moving an entry between clients is not a
    correction, it is two entries.
    """
    entry_date: Optional[str] = None      # YYYY-MM-DD
    reference_no: Optional[str] = None
    narration: Optional[str] = None
    entry_type: Optional[str] = None
    lines: Optional[list[JournalLineIn]] = None
    # SUPPORTING DOCUMENTS ON A CORRECTION (ACC-25, second half). The CREATE
    # path has taken these since the first half; this one dropped them
    # SILENTLY — the editor rendered the control on an entry being edited, the
    # CA typed a link, and the PATCH sent everything except that. A field the
    # screen offers and the server discards is worse than no field at all.
    #
    # None means "leave them as they are", which is what every field on this
    # model means and what lets a CA fix a narration without resending the
    # documents. An EMPTY LIST is a real answer — it removes them.
    attachments: Optional[list[dict]] = None

    _check_entry_date = field_validator("entry_date")(_posting_date)

    @field_validator("reference_no")
    @classmethod
    def a_reference_is_changed_and_never_removed(cls, v: Optional[str]) -> Optional[str]:
        """A blank reference is refused, in a sentence (POST-A-399: the one field of this slice that is NOT cleared).

        Every manual journal carries a reference: `manual_journal_service.create` gives one (`MJ-…`) when none is typed, and the
        posting kernel's guard against posting the same voucher twice is keyed on it with the client and the date. So "no
        reference" is not a state an entry can be in, and an edit that empties the box cannot mean "store nothing". It used to
        mean nothing at all: the screen sent null, which reads "not sent", the old reference stayed and the screen said the entry
        was corrected; a blank STRING sent by hand was worse, stored as "" on a draft and through the posted path's COALESCE.
        None still reads "not sent", which is what every field of this model means; a blank string is refused here, and the
        screen refuses an emptied box beside its button in the same words (`apps/web/lib/accounting/journalReference.ts`).
        """
        if v is not None and not v.strip():
            raise ValueError(JOURNAL_REFERENCE_NOT_REMOVED)
        return v.strip() if v is not None else None

    @field_validator("attachments")
    @classmethod
    def attachments_are_safe(cls, v: Optional[list[dict]]) -> Optional[list[dict]]:
        """The same closed scheme vocabulary the create path applies.

        Repeated rather than shared through a mixin because the two fields
        differ in exactly one way — this one is optional — and a validator that
        has to test for None on both doors is how one door ends up not
        validating at all.
        """
        if v is None:
            return None
        from domain.attachments import AttachmentError, parse_attachments
        try:
            return [a.to_dict() for a in parse_attachments(v)]
        except AttachmentError as e:
            raise ValueError(str(e)) from e

    @field_validator("entry_type")
    @classmethod
    def entry_type_allowed(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in ALLOWED_JOURNAL_ENTRY_TYPES:
            raise ValueError(
                f"Invalid entry_type '{v}'. Allowed: {', '.join(sorted(ALLOWED_JOURNAL_ENTRY_TYPES))}."
            )
        return v


class JournalEntryIn(BaseModel):
    client_id: str
    entry_date: str  # YYYY-MM-DD, validated — see _posting_date
    reference_no: Optional[str] = None
    narration: Optional[str] = None
    entry_type: str = "Journal"
    status: str = "draft"            # "draft" (off-books) | "posted" (to the ledger)
    # SUPPORTING DOCUMENTS, VALIDATED (ACC-25). `journal_entries.attachments`
    # has existed since migration 138 and `_create_journal` writes whatever it
    # is handed; this field was a bare `list[dict]`, so a `javascript:` or
    # `data:` URL went into the entry and became script execution in the app's
    # own origin the moment a CA clicked the "supporting document" on a
    # voucher. `domain/attachments` was written for exactly that on the bank
    # side and closes the same hole here — its scheme vocabulary is CLOSED
    # rather than sanitised, and an uploaded document stores its id with NO url
    # so a signed link cannot rot into a dead one by the time somebody audits
    # the entry.
    attachments: list[dict] = []
    lines: list[JournalLineIn]

    _check_entry_date = field_validator("entry_date")(_posting_date)

    @field_validator("attachments")
    @classmethod
    def attachments_are_safe(cls, v: list[dict]) -> list[dict]:
        from domain.attachments import AttachmentError, parse_attachments
        try:
            # Normalised on the way through, so what reaches the kernel is the
            # parsed shape rather than whatever the caller sent — a document-
            # backed attachment carrying a url is REFUSED here rather than
            # having the url quietly dropped, because the two mean different
            # things.
            return [a.to_dict() for a in parse_attachments(v)]
        except AttachmentError as e:
            raise ValueError(str(e)) from e

    @field_validator("entry_type")
    @classmethod
    def entry_type_allowed(cls, v: str) -> str:
        if v not in ALLOWED_JOURNAL_ENTRY_TYPES:
            raise ValueError(
                f"Invalid entry_type '{v}'. Allowed: {', '.join(sorted(ALLOWED_JOURNAL_ENTRY_TYPES))}."
            )
        return v

    @field_validator("status")
    @classmethod
    def status_allowed(cls, v: str) -> str:
        if v not in ("draft", "posted"):
            raise ValueError("status must be 'draft' or 'posted'.")
        return v

    @field_validator("lines")
    @classmethod
    def min_two_lines(cls, v: list) -> list:
        if len(v) < 2:
            raise ValueError("A journal entry must have at least 2 lines.")
        return v

    @model_validator(mode="after")
    def balanced_entry(self) -> "JournalEntryIn":
        total_debit = sum(ln.debit_paise for ln in self.lines)
        total_credit = sum(ln.credit_paise for ln in self.lines)
        if total_debit != total_credit:
            raise ValueError(
                f"Journal entry is unbalanced: debits={rupee_text(total_debit)}, credits={rupee_text(total_credit)}."
            )
        return self


class JournalReversalIn(BaseModel):
    reversal_date: IsoDate  # YYYY-MM-DD
    narration: Optional[str] = None


class ChequeReturnedIn(BaseModel):
    """The bank returned this receipt's or payment's cheque unpaid (POST-B-234): the day, why if the bank said, and its charge where no
    statement will carry it."""
    returned_on: IsoDate
    reason: Optional[str] = Field(default=None, max_length=400)
    charge_paise: int = Field(default=0, ge=0)


class DepreciationMethod(str, Enum):
    SL = "SL"
    WDV = "WDV"


def _validated_rule_43_use(v):
    """One spelling of the Rule 43(1) use, on the create path and the edit one.

    The values are `domain.gst.rule_43.VALID_USES` and the CHECK in migration
    372 — asked of the domain module rather than restated, so a fourth use
    cannot be accepted here and then refused by the database. A validator only
    at the create door is one PATCH from being none, which is why both models
    call this.
    """
    if v is None:
        return v
    from domain.gst.rule_43 import VALID_USES
    if v not in VALID_USES:
        raise ValueError(
            "rule_43_use must be 'common' (CGST Rule 43(1)(c) — used partly "
            "for exempt supplies, so 1/60th of the credit is apportioned every "
            "month for five years), 'exclusively_exempt' (43(1)(a), no credit "
            "was available) or 'exclusively_taxable' (43(1)(b), the whole "
            "credit stands). Leave it unset where the CA has not decided — an "
            "unclassified asset is reported as a gap, never guessed.")
    return v


class FixedAssetIn(BaseModel):
    client_id: str
    asset_name: str
    #: The CLIENT'S OWN asset tag — the number stencilled on the machine, which
    #: is what a physical verification is done against (FA-17). The form has
    #: always had the box; the field did not exist here, so Pydantic dropped it
    #: and the router overwrote whatever was typed with the generated `FA-nnnn`.
    #: Optional: left unset, the generated series still applies.
    asset_code: Optional[str] = None
    asset_category: str = fact("Other")
    purchase_date: IsoDate  # YYYY-MM-DD
    purchase_cost_paise: int
    salvage_value_paise: int = 0
    useful_life_years: Optional[int] = None
    depreciation_method: DepreciationMethod = DepreciationMethod.WDV
    wdv_rate_percent: Optional[float] = None
    #: Where the asset is, one line of at most 200 characters (a movement's place is held to the same, migration 591).
    location: Optional[str] = Field(None, max_length=200)
    #: Who the asset is in the keeping of (migration 591). Moving it later is a movement, with a date (`POST .../movements`).
    custodian: Optional[str] = Field(None, max_length=200)
    notes: Optional[str] = None
    #: The asset this one is a significant part of (Schedule II para 4(a), POST-B-214, migration 825): a part whose cost is significant
    #: and whose useful life differs is depreciated over its own life, so it is recorded as its own asset with its own cost and life,
    #: and this names the whole asset it belongs to. None for a whole asset.
    component_of: Optional[str] = None

    _place_and_keeper_are_lines = field_validator("location", "custodian", mode="before")(lambda cls, v: one_line(v))

    # ── IT Act §32, which is a different system from Schedule II above ──────
    # Neither of these touches the Companies Act charge. `it_block_key` says
    # which §32 BLOCK the asset falls in — a CA determination, because §2(11)
    # groups by nature AND rate and the Schedule II category does not decide
    # it. `put_to_use_date` is what the second proviso to §32(1) turns on, and
    # it is NOT the purchase date: an asset bought in February and put to use
    # in June belongs to the next previous year entirely. Both default to None,
    # which the §32 computation reports as a named gap (migration 357).
    it_block_key: Optional[str] = None
    put_to_use_date: OptionalIsoDate = None    # YYYY-MM-DD

    # ── FA-07: how it was acquired, and from whom ───────────────────────────
    # 'paid' | 'credit' | 'from_bill'. Decides the CREDIT leg — see
    # phase2_journal_service.journal_for_asset_acquisition and migration 343.
    # Defaulted to 'paid' so an existing caller keeps today's behaviour, except
    # that 'paid' now credits the account the money actually left.
    acquisition_mode: str = fact("paid")
    vendor_id: Optional[str] = None
    purchase_bill_id: Optional[str] = None
    bank_account_id: Optional[str] = None
    payment_mode: Optional[str] = None
    # Tax on the acquisition, as it appeared on the document.
    igst_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    # None = not stated. False = CGST Act §17(5) blocked, so the tax is
    # capitalised into the asset's cost and DEPRECIATES rather than being
    # claimed or expensed.
    itc_eligible: Optional[bool] = None
    itc_blocked_reason: Optional[str] = None

    # ── FA-19: which of CGST Rule 43(1)'s three uses (migration 372) ────────
    # None = the CA has not said, and that is the default on purpose. Rule 43
    # spreads the credit on a COMMON capital good over sixty tax periods and
    # adds the exempt-turnover share back to output tax each month; an asset
    # used exclusively for exempt supplies never had the credit (43(1)(a)) and
    # one used exclusively for taxable or zero-rated supplies keeps all of it
    # (43(1)(b)). Which applies is a fact about the business that no document
    # carries, so an unclassified asset is left OUT of the working and named,
    # never assumed either way.
    rule_43_use: Optional[str] = None

    #: IT Act §32(1)(iia) (IT-09, migration 406). TRUE where this is NEW plant
    #: or machinery the second proviso does not exclude: not used by anybody
    #: before the assessee installed it, not installed in office premises,
    #: residential accommodation or a guest house, not an office appliance or a
    #: road transport vehicle, and not plant whose whole actual cost is allowed
    #: as a deduction in one year. The single answer asserts all four and
    #: `domain/income_tax/additional_depreciation` says so on every answer it
    #: allows.
    #:
    #: NONE IS A THIRD STATE and is what an asset arrives in. The §32 working
    #: NAMES an unanswered addition rather than treating it as refused — the
    #: hardcoded False it replaces is exactly the defect, because a nil
    #: additional-depreciation row looks identical either way.
    #:
    #: It is only half the test. The section also needs the ASSESSEE to be
    #: engaged in manufacture, production or power, which lives on the client
    #: (`clients.section_32_1_iia_business`) because it is true of every asset
    #: they own or of none. The server ANDs the two.
    additional_depreciation_eligible: Optional[bool] = None

    @field_validator("rule_43_use")
    @classmethod
    def known_rule_43_use(cls, v):
        return _validated_rule_43_use(v)

    @field_validator("igst_paise", "cgst_paise", "sgst_paise")
    @classmethod
    def tax_must_be_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("Tax amounts must be non-negative paise integers.")
        return v

    @field_validator("acquisition_mode")
    @classmethod
    def known_mode(cls, v: str) -> str:
        if v not in ("paid", "credit", "from_bill"):
            raise ValueError(
                "acquisition_mode must be 'paid' (bought and paid for now), "
                "'credit' (owed to a vendor) or 'from_bill' (the purchase bill "
                "already posted, so this only reclassifies its cost).")
        return v

    @model_validator(mode="after")
    def acquisition_facts_must_agree(self):
        """A mode that names no counterparty posts to the wrong account silently.

        'from_bill' without a bill would post a reclassification out of an
        expense nothing put there; 'credit' without a vendor would credit Trade
        Payables with no one owed. Both balance, and both are wrong — which is
        the shape of defect this whole finding is about.
        """
        if self.acquisition_mode == "from_bill" and not self.purchase_bill_id:
            raise ValueError(
                "acquisition_mode 'from_bill' needs purchase_bill_id — the entry "
                "reclassifies that bill's cost out of purchases, and without the "
                "bill there is nothing to reclassify.")
        if self.acquisition_mode == "credit" and not self.vendor_id:
            raise ValueError(
                "acquisition_mode 'credit' needs vendor_id — the entry credits "
                "Trade Payables, and a payable with no vendor cannot be settled.")
        if (self.igst_paise or self.cgst_paise or self.sgst_paise) \
                and self.itc_eligible is None:
            raise ValueError(
                "Tax was entered but itc_eligible was not set. Whether CGST Act "
                "§17(5) blocks the credit changes both the balance sheet and the "
                "depreciable cost, so it cannot be left to a default.")
        return self

    @field_validator("purchase_cost_paise", "salvage_value_paise")
    @classmethod
    def must_be_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("Cost/salvage values must be non-negative paise integers.")
        return v

    @field_validator("asset_code")
    @classmethod
    def code_may_not_impersonate_the_generated_series(cls, v):
        """A typed code is honoured — unless it is the GENERATOR'S OWN shape.

        The rule and the reason are `domain/fixed_assets/asset_code`, which the
        register-opening import (accounting-18) asks as well: two doors, one answer. A
        blank box is "not stated" and is decided HERE, because it is this form's
        meaning — the import refuses a blank code instead.
        """
        if v is None:
            return None
        code = v.strip()
        if not code:
            return None                       # a blank box is "not stated"
        from domain.fixed_assets import asset_code as _asset_code
        problem = _asset_code.problem_with(code)
        if problem:
            raise ValueError(problem)
        return code

    @field_validator("useful_life_years")
    @classmethod
    def life_is_years_or_not_stated(cls, v):
        """A life of 0 is not a life, and it was being SWALLOWED (FA-14).

        `routers/fixed_assets.py` resolves the life as `data.useful_life_years
        or default_cls["useful_life_years"]` at INSERT and again as
        `asset.get("useful_life_years") or _default_...` at compute time. `or`
        cannot tell an unstated life from a typed zero, so a CA who entered 0
        — meaning "this is not depreciable" or simply a slip — silently got the
        Schedule II category default and a charge they never asked for.

        Refused at the door rather than honoured, because the two ways of
        honouring it are both worse. Reading it as "no depreciation" duplicates
        `_NOT_DEPRECIABLE` and the 0.00 rate, which already say that
        explicitly. Letting it reach the SL branch divides `cost - salvage` by
        it — a ZeroDivisionError and a 500, which is what turning the `or` into
        `is None` on its own would produce.

        Negative is refused for the same reason and would otherwise depreciate
        upwards.
        """
        if v is not None and v < 1:
            raise ValueError(
                "useful_life_years must be at least 1 year, or left unset to "
                "take the Schedule II Part C life for the category. A life of "
                "0 was silently replaced by that default; if the asset is not "
                "depreciable, record it as Land or set a 0.00 rate.")
        return v


class DepreciationIn(BaseModel):
    period: Optional[str] = None  # YYYY-MM; defaults to current month


class DepreciationRunIn(BaseModel):
    """Post every unposted month in a range, for every live asset of a client.

    A RANGE, named by the CA, is a different act from the single endpoint's one
    month: it is a request for those months, so the run posts them in order and
    reports each one. It cannot create a gap, because it starts at each asset's
    earliest unposted month — see routers/fixed_assets.run_depreciation (FA-04).
    """
    client_id: str
    from_period: str    # YYYY-MM, inclusive
    to_period: str      # YYYY-MM, inclusive


class FixedAssetUpdateIn(BaseModel):
    """A correction to an asset already in the register (FA-10).

    Every field is Optional and unset means "leave alone" — `model_dump(
    exclude_unset=True)` is what the router splits into tiers, NOT
    exclude_none, because clearing `location` to null is a real edit and
    exclude_none would silently drop it (PAY-12's mechanism).

    The three tiers are NOT a presentation choice, they are three different
    mechanisms:

      A — asset_name, location, notes, and the two IT Act §32 facts
          (it_block_key, put_to_use_date): no GL, no statutory consequence
          under the Companies Act. §32 is a different system entirely and
          reads them itself — see domain/income_tax/section_32.py.
      B — purchase_cost_paise, asset_category, purchase_date and the
          acquisition facts: the acquisition JOURNAL is wrong too, so the
          correction is a reversal and a re-post through the one kernel.
      C — useful_life_years, salvage_value_paise, depreciation_method,
          wdv_rate_percent: a revision of an accounting ESTIMATE (Schedule II
          Part C Note 7, AS 10), which applies to the remaining carrying
          amount over the remaining life. Prospective — never a rewrite of a
          month already posted.

    purchase_cost_paise here is the CAPITALISED figure the register holds, not
    the typed cost: capitalised_cost_paise() has already folded §17(5)-blocked
    tax into it, the raw cost is stored nowhere, and re-capitalising a stored
    value would add the blocked tax a second time. Sending the tax fields
    alongside a cost re-runs that calculation once, from the figures given.
    """
    asset_name: Optional[str] = None
    location: Optional[str] = Field(None, max_length=200)
    #: A correction of a mistyped keeper, as `location` is of a mistyped place; a move is a movement (`POST .../movements`), which keeps
    #: the history (migration 591).
    custodian: Optional[str] = Field(None, max_length=200)
    notes: Optional[str] = None
    #: Tier A (POST-B-214): record the asset as a significant part of another, or send null to make it a whole asset again. The link
    #: changes no figure; the asset keeps its own cost, life and depreciation.
    component_of: Optional[str] = None

    _place_and_keeper_are_lines = field_validator("location", "custodian", mode="before")(lambda cls, v: one_line(v))
    it_block_key: Optional[str] = None
    put_to_use_date: OptionalIsoDate = None

    purchase_cost_paise: Optional[int] = None
    asset_category: Optional[str] = None
    purchase_date: PatchIsoDate = None
    acquisition_mode: Optional[str] = None
    vendor_id: Optional[str] = None
    purchase_bill_id: Optional[str] = None
    bank_account_id: Optional[str] = None
    payment_mode: Optional[str] = None
    igst_paise: Optional[int] = None
    cgst_paise: Optional[int] = None
    sgst_paise: Optional[int] = None
    itc_eligible: Optional[bool] = None
    itc_blocked_reason: Optional[str] = None

    #: Tier A — a GST classification, not an accounting estimate. See
    #: FixedAssetIn.rule_43_use.
    rule_43_use: Optional[str] = None

    #: See FixedAssetIn.additional_depreciation_eligible. On the PATCH door for
    #: the same reason every other statutory fact is: a validator or a field on
    #: the create door alone is one edit away from being neither, and a CA
    #: answering §32(1)(iia) after the asset was entered is the ordinary case.
    additional_depreciation_eligible: Optional[bool] = None

    #: Tier A (POST-A-597): which class of Schedule II Part C that is not marked NESD the asset is, by its key in
    #: domain/fixed_assets/extra_shift, or null for none. It posts nothing; the months still to be charged read it.
    extra_shift_class: Optional[str] = None

    useful_life_years: Optional[int] = None
    salvage_value_paise: Optional[int] = None
    depreciation_method: Optional[DepreciationMethod] = None
    wdv_rate_percent: Optional[float] = None

    #: Why the correction is being made. Recorded on the audit entry and on the
    #: re-posted journal's narration, because a reversal on the ledger with no
    #: reason beside it is what an auditor asks about first.
    reason: Optional[str] = None

    @field_validator("rule_43_use")
    @classmethod
    def known_rule_43_use(cls, v):
        return _validated_rule_43_use(v)

    @field_validator("purchase_cost_paise", "salvage_value_paise",
                     "igst_paise", "cgst_paise", "sgst_paise")
    @classmethod
    def money_must_be_non_negative(cls, v):
        if v is not None and v < 0:
            raise ValueError("Amounts must be non-negative paise integers.")
        return v

    @field_validator("purchase_date")
    @classmethod
    def purchase_date_is_not_cleared(cls, v):
        # Runs only for a purchase_date the request SENT. The route reads a correction with exclude_unset, so an explicit null is not "leave it" there: it
        # would reverse the acquisition and post it again with no date. An asset is always bought on a day (POST-A-380).
        if v is None:
            raise ValueError("purchase_date cannot be cleared: leave it out to keep it as it is.")
        return v

    @field_validator("acquisition_mode")
    @classmethod
    def known_mode(cls, v):
        if v is not None and v not in ("paid", "credit", "from_bill"):
            raise ValueError(
                "acquisition_mode must be 'paid', 'credit' or 'from_bill'.")
        return v

    @field_validator("useful_life_years")
    @classmethod
    def life_is_years_or_not_stated(cls, v):
        """The same rule as FixedAssetIn's — see the reasoning there.

        A validator only on the create door is one PATCH away from being no
        validator at all, and this is a tier-C field: it is exactly the one a
        CA revises after the fact under Schedule II Part C Note 7.
        """
        if v is not None and v < 1:
            raise ValueError(
                "useful_life_years must be at least 1 year, or omitted to "
                "leave the recorded life alone.")
        return v


class DisposalIn(BaseModel):
    disposal_type: str = fact("Sale")  # Sale | Scrapped | Written Off
    sale_proceeds_paise: int = 0
    disposal_date: OptionalIsoDate = None  # YYYY-MM-DD; defaults to today
    notes: Optional[str] = None
    # ── the GST treatment (FA-08b, migration 383) ────────────────────────────
    # A sale of a capital asset is a SUPPLY, and CGST Act s.18(6) charges the
    # HIGHER of the credit taken on it (reduced for the time it was held) and
    # the tax on the transaction value. None of that could be expressed here:
    # the disposal journal carried no tax line and this model had no field to
    # drive one.
    #
    # All three are STATED and none is inferred. Whether a disposal is a supply
    # turns on facts no ledger holds (a scrapping for nothing, a transfer whose
    # treatment turns on Schedule I); the rate on the outward supply is not
    # necessarily the rate the asset was bought at; and an asset bought locally
    # may be sold across a state border, which changes the head. Left unstated,
    # each is NAMED as a gap on the answer rather than assumed.
    is_supply: Optional[bool] = None
    gst_rate_bps: Optional[int] = None
    is_interstate: Optional[bool] = None
    #: Whether the day of the sale is charged depreciation (Schedule II Part C Note 2, "up to the date", POST-A-113). The words do not settle it,
    #: so it is stated: unset is refused where the two readings come to different amounts.
    disposal_day_counted: Optional[bool] = None

    @field_validator("sale_proceeds_paise")
    @classmethod
    def must_be_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError("sale_proceeds_paise must be non-negative.")
        return v

    @field_validator("gst_rate_bps")
    @classmethod
    def must_be_a_rate_the_engine_holds(cls, v: Optional[int]) -> Optional[int]:
        # The same five migration 383's CHECK allows and
        # domain/banking/charge_gst.ALLOWED_RATES_BPS splits at. Refused at the
        # model so a typo in a tax head never reaches the database — a wrong
        # rate here becomes a wrong GSTR-3B.
        from domain.banking.charge_gst import ALLOWED_RATES_BPS
        if v is not None and int(v) not in ALLOWED_RATES_BPS:
            raise ValueError(
                "gst_rate_bps must be one of "
                + ", ".join(str(r) for r in ALLOWED_RATES_BPS))
        return v
