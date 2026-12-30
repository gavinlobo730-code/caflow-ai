import re
from pydantic import BaseModel, field_validator, model_validator
from typing import Optional
from enum import Enum

from models.iso_date import OptionalIsoDate
from domain.pan import pan_problem


class EntityType(str, Enum):
    PROPRIETORSHIP = "Proprietorship"
    PARTNERSHIP = "Partnership"
    LLP = "LLP"
    PRIVATE_LIMITED = "Private Limited"
    PUBLIC_LIMITED = "Public Limited"
    TRUST = "Trust"
    SOCIETY = "Society"
    INDIVIDUAL = "Individual"
    # Migration 453. Three assessees the Act taxes on a basis of their own
    # (domain/income_tax/assessee.py): a HUF gets no s.87A rebate, no s.16(ia)
    # and no senior-citizen slab, and an AOP or a BOI is charged under s.167B,
    # at the maximum marginal rate where its members' shares are indeterminate
    # or a member's own income is above the exemption limit.
    HUF = "HUF"
    AOP = "AOP"
    BOI = "BOI"


class ClientStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    ARCHIVED = "archived"


class GSTFilingFrequency(str, Enum):
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"


# GST-25, migration 420: what the client's PRIMARY registration (clients.gstin)
# IS under s.25 — a composition dealer files CMP-08/GSTR-4, never GSTR-1/3B.
# domain/gst/registrations.py is the authority for the vocabulary and for what
# each type means; this mirrors its REGISTRATION_TYPES rather than declaring a
# second one, because a client model with its own list is exactly the kind of
# second vocabulary this codebase keeps having to retire.
def _registration_types() -> tuple[str, ...]:
    from domain.gst.registrations import REGISTRATION_TYPES
    return REGISTRATION_TYPES


def _composition_categories() -> tuple[str, ...]:
    from domain.gst.composition import COMPOSITION_CATEGORIES
    return COMPOSITION_CATEGORIES


def validate_gst_registration_type(v: Optional[str]) -> Optional[str]:
    if v is None:
        return v
    value = v.strip().lower()
    types = _registration_types()
    if value not in types:
        raise ValueError(
            f"{v!r} is not a GST registration type. One of: {', '.join(types)}.")
    return value


def validate_composition_category(v: Optional[str]) -> Optional[str]:
    if v is None:
        return v
    value = v.strip().lower()
    categories = _composition_categories()
    if value not in categories:
        raise ValueError(
            f"{v!r} is not a composition category. One of: "
            f"{', '.join(categories)}.")
    return value


# GSTIN: 2-digit state + PAN (10) + entity num + Z + check digit (CGST Act, Section 25)
GSTIN_REGEX = re.compile(r'^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$')


def validate_pan(pan: str) -> str:
    if problem := pan_problem(pan):
        raise ValueError(problem)
    return pan


def validate_gstin(gstin: str) -> str:
    if not GSTIN_REGEX.match(gstin):
        raise ValueError(f"Invalid GSTIN format: {gstin}. Expected: 2-digit state + PAN + entity + Z + check")
    from domain.gst.gstin import problem_with
    problem = problem_with(gstin)
    if problem:
        raise ValueError(problem)
    return gstin


#: The two kinds of registration whose number is shaped differently from every other (POST-B-102; CGST Rule 10(1)).
_NUMBERED_DIFFERENTLY = ("tds_deductor", "tcs_collector")


def _refuse_a_wrong_number(kinds: tuple[Optional[str], ...], gstin: Optional[str]) -> None:
    """Refuse a number that is none of these kinds' (`None` is every ordinary kind), in the words of the first."""
    if not gstin:
        return
    from domain.gst.registrations import number_problem
    if any(number_problem(kind, gstin) is None for kind in kinds):
        return
    if kinds[0] in _NUMBERED_DIFFERENTLY:
        raise ValueError(number_problem(kinds[0], gstin))
    validate_gstin(gstin)


def _state_code_or_refuse(v: Optional[str]) -> Optional[str]:
    """A client's registration state, refused when it is not a state this product holds (core.validators); blank is
    not recorded."""
    if v is None or not str(v).strip():
        return None
    from core.validators import validate_state_code
    problem = validate_state_code(str(v).strip())
    if problem:
        raise ValueError(problem)
    return str(v).strip()


class ClientCreate(BaseModel):
    client_name: str
    entity_type: EntityType
    pan: str
    gstin: Optional[str] = None
    mobile: Optional[str] = None
    email: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    state_code: Optional[str] = None
    gst_filing_frequency: Optional[GSTFilingFrequency] = GSTFilingFrequency.MONTHLY
    # What the PRIMARY registration (the gstin above) IS under s.25 — see
    # domain/gst/registrations.py. None means NOT STATED, and POST /api/clients
    # then leaves the key out of the insert: the column is NOT NULL DEFAULT
    # 'regular' (migration 420), which is also what the domain layer's own
    # primary_of() reads an absent value as. Sending the null instead is
    # refused by the column (routers/clients._new_client_row).
    # The day the primary registration took effect (CGST Act s.25 with Rule 10's certificate). The compliance calendar owes no
    # GSTR-1, GSTR-3B or PMT-06 for a month that ended before it (POST-A-663); None is not recorded, and the calendar then
    # generates the whole year as it always did.
    gst_registration_date: OptionalIsoDate = None
    # The day it ended, where it has (POST-A-851, migration 911). No return is owed for a period that began after it, and a final return may then be
    # recorded as filed before its period ends. None is not recorded as ended.
    gst_registration_end_date: OptionalIsoDate = None
    gst_registration_type: Optional[str] = None
    # Which s.10 rate a COMPOSITION primary pays — meaningless otherwise, and
    # None means unrecorded rather than any particular rate (domain/gst/
    # composition.py refuses rather than guessing one).
    composition_category: Optional[str] = None
    status: ClientStatus = ClientStatus.ACTIVE
    is_test: bool = False
    notes: Optional[str] = None
    # The client form sends both (POST-A-619): the address on the return's deductor block and GSTR-1 Table 11's switch
    # (CGST s.13(2)). Not stated is omitted, so the column's own default stands (routers/clients._new_client_row).
    address_line1: Optional[str] = None
    gst_advance_tax_applicable: Optional[bool] = None

    @field_validator("pan")
    @classmethod
    def pan_must_be_valid(cls, v: str) -> str:
        return validate_pan(v.upper())

    @field_validator("state_code")
    @classmethod
    def state_code_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        return _state_code_or_refuse(v)

    @field_validator("gstin")
    @classmethod
    def gstin_is_upper_case(cls, v: Optional[str]) -> Optional[str]:
        return v.strip().upper() if v else v

    @field_validator("gst_registration_type")
    @classmethod
    def registration_type_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        return validate_gst_registration_type(v)

    @model_validator(mode="after")
    def gstin_must_be_valid(self):
        """By the shape of its own kind (POST-B-102): an office that deducts tax or an operator that collects it holds a number shaped differently from an ordinary one."""
        _refuse_a_wrong_number((self.gst_registration_type,), self.gstin)
        return self

    @field_validator("composition_category")
    @classmethod
    def composition_category_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        return validate_composition_category(v)


class PracticeIdentityUpdate(BaseModel):
    """Partner-only maintenance of the firm's internal practice client identity
    (Phase 3.3A, Part B). Tax identifiers are immutable on the generic ClientUpdate;
    this model is the controlled path to set/correct them for the practice client.

    `entity_type` is the firm's own legal form (POST-A-210). Provisioning creates the
    practice client as a Partnership because nothing at sign-up asks, and the practice
    client is left out of every client list, so no client screen could ever correct
    it. It is the same `EntityType` every other client uses, so the database's CHECK
    and the income-tax assessee table read it unchanged."""
    pan: Optional[str] = None
    gstin: Optional[str] = None
    state: Optional[str] = None
    state_code: Optional[str] = None
    entity_type: Optional[EntityType] = None

    @field_validator("pan")
    @classmethod
    def pan_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        return validate_pan(v.upper()) if v else v

    @field_validator("gstin")
    @classmethod
    def gstin_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        return validate_gstin(v.upper()) if v else v


class ClientUpdate(BaseModel):
    """An edit of a client (PATCH /api/clients/{id}). Only the fields SENT are changed, and a clearable field sent as
    null or "" is cleared (POST-A-619 moved the client form onto this door: it used to write the row over PostgREST,
    and a box emptied over a recorded date has to take the date away). The firm's own practice client keeps its tax
    identity on its own door (`PracticeIdentityUpdate`), which the route enforces."""
    client_name: Optional[str] = None
    entity_type: Optional[EntityType] = None
    # A mistyped PAN, GSTIN or state is corrected here, checked as on a create (IT Act s.139A; CGST s.25 with the
    # check digit); the edit is in the audit log with the value it replaced.
    pan: Optional[str] = None
    gstin: Optional[str] = None
    state_code: Optional[str] = None
    address_line1: Optional[str] = None
    mobile: Optional[str] = None
    email: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    gst_filing_frequency: Optional[GSTFilingFrequency] = None
    # See ClientCreate — same field, same meaning, same domain authority.
    gst_registration_type: Optional[str] = None
    # See ClientCreate. An edit records the date or changes it; it cannot be cleared here (None is "not sent").
    gst_registration_date: OptionalIsoDate = None
    gst_registration_end_date: OptionalIsoDate = None
    composition_category: Optional[str] = None
    # Whether this client's ADVANCES bear tax — GSTR-1 Tables 11A and 11B.
    #
    # CGST s.13(2) charges an advance for SERVICES when it is received;
    # Notification 66/2017-Central Tax removed the charge for GOODS (a person not
    # under composition), whose liability arises at the invoice, s.12(2)(a). So it is a fact about
    # the client's business, not about their ledger, and two clients with
    # identical receipts can owe different tax.
    #
    # The column has existed since migration 286 and gst_advance_service has
    # read it since; NOTHING HAS EVER WRITTEN IT. Table 11 was therefore empty
    # for every client on the platform, and no screen said whether that meant
    # "no advances" or "not switched on".
    gst_advance_tax_applicable: Optional[bool] = None
    status: Optional[ClientStatus] = None
    is_test: Optional[bool] = None
    notes: Optional[str] = None

    @field_validator("pan")
    @classmethod
    def pan_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if not v.strip():
            raise ValueError("PAN is required. IT Act s.139A — e.g. AABCU9603R.")
        return validate_pan(v.strip().upper())

    @field_validator("gstin")
    @classmethod
    def gstin_is_upper_case(cls, v: Optional[str]) -> Optional[str]:
        return v.strip().upper() if v and v.strip() else None

    @model_validator(mode="after")
    def gstin_must_be_valid(self):
        """Where the edit says what kind of registration it is, by that kind's shape. Where it does not, the route asks with the stored kind, and what is refused here is a number that is none."""
        _refuse_a_wrong_number((self.gst_registration_type,) if self.gst_registration_type else (None, *_NUMBERED_DIFFERENTLY), self.gstin)
        return self

    @field_validator("state_code")
    @classmethod
    def state_code_must_be_valid(cls, v: Optional[str]) -> Optional[str]:
        return _state_code_or_refuse(v)
