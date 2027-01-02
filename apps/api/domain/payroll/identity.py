"""
A client's own statutory registrations, and what each finished return needs.

WHY THIS MODULE EXISTS

Three statutory outputs in this package are complete and correct and could not
be filed:

    ecr.py      the EPFO Electronic Challan cum Return
    esic.py     the ESIC monthly contribution return
    form24q.py  Form 24Q's Annexure I

Each is a return BY AN ESTABLISHMENT, and until migration 325 this database
held no column for the number that identifies it. routers/tds.py still shows
the shape of the hole: Compute24QRequest takes `tan`, `deductor_name`,
`deductor_pan` and `deductor_address` in the request BODY, because there was
nowhere to read them from — so a CA who has just produced a quarter's deductee
rows from the books retypes the deductor block by hand, every quarter, for
every client.

WHAT IT REFUSES, AND WHAT IT DOES NOT

TAN is validated: `^[A-Z]{4}[0-9]{5}[A-Z]$`, the format TRACES itself rejects
on, and the same well-settled shape as the PAN check clients.pan has carried
since migration 001.

The other four are normalised and stored, and nothing checks their shape. The
EPF establishment code, the ESIC employer code, the state PT numbers and the
Shram Suvidha LIN each have conventions that vary by region, by vintage and by
issuing office. A pattern written from memory would not catch a typo — it would
REFUSE A VALID REGISTRATION somebody is reading off a certificate, with no way
past it. That is the wrong direction of error, and it is the same judgement the
codebase already makes about the MSMED classification, the DTAA treaty rates
and the state PT slabs: where the truth has to come from a human, take what
they give and do not invent a rule that argues with it.

WHERE A MISSING ONE SURFACES IS NOT THE SAME EVERYWHERE

The three returns do not need their identifier in the same way, and treating
them alike would either withhold a file for no reason or emit one that is
unfilable.

    24Q   the TAN is IN the return. Without it there is nothing to file
          against, so it is a PROBLEM and the deductor block is incomplete.
    ECR   the establishment is chosen by the portal login at upload; the file
          itself is member lines only. A missing code does not make the file
          wrong, so it is reported BESIDE the file, never folded into
          ecr.problems — which would flip is_filable and withhold a correct
          return over a piece of reference data.
    ESIC  the same as the ECR, for the same reason.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from domain.payroll.professional_tax import PAID_TO_THE_COUNCIL
from domain.tds.provisions import both, provision

TAN_RE = re.compile(r"^[A-Z]{4}[0-9]{5}[A-Z]$")

#: The two EMPLOYEE identifiers whose shape is settled, kept here so there is
#: one copy (PAY-30).
#:
#: Both already existed twice — `domain/payroll/employee_import.py` refused a
#: whole file on either, and `domain/payroll/ecr.py` refuses a member at file
#: build. What had no check at all was the API: `EmployeeIn(uan="NOTANUMBER",
#: bank_ifsc="bad")` was accepted and stored, so a UAN typed on the form or
#: sent over the API wedged the ECR months later, at the moment the CA is
#: trying to file, with the employee's name and no way to see it coming.
#:
#: UAN is 12 digits — EPFO's own format. IFSC is RBI's: four letters for the
#: bank, '0' reserved, six alphanumerics for the branch.
UAN_RE = re.compile(r"^\d{12}$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")

#: THE ESIC INSURANCE NUMBER IS DELIBERATELY NOT HERE, and that is a decision
#: rather than an omission. Nothing in this codebase validates its format
#: anywhere: `domain/payroll/exceptions.py` checks PRESENCE and stops, and no
#: length or pattern for it is confirmable from any source in this repository.
#: A regex written from memory at the create door would refuse legitimate
#: numbers for every client — the wrong direction of error, and the same
#: judgement this module already makes about the EPF establishment code and the
#: LIN. Presence stays presence. The ESIC EMPLOYER code left this list on
#: 26-12-2026: a text that states its length is held (below).

#: The ESIC employer code is 17 digits (POST-A-911). Form 8B of the Employees' State Insurance (General) Regulations, 2026
#: (Gazette No. 690 of 21-11-2026, stored) prints "Employer Code No.(17 digit)". What the digits mean is in no text held, so
#: nothing but the count is checked.
ESIC_EMPLOYER_CODE_DIGITS = 17

#: The four entity-level identifiers, in the order a Setup screen asks for them,
#: with the label a CA would recognise and what it is used for.
ENTITY_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("tan", "TAN",
     "quoted on Form 24Q, every TDS challan and every Form 16 (IT Act s.203A); "
     "on Form 138 and Form 130 from FY 2026-27 (s.397(1) of the 2025 Act)"),
    ("epf_establishment_code", "EPF establishment code",
     "the establishment the ECR is uploaded under at unifiedportal-emp.epfindia.gov.in"),
    ("esic_employer_code", "ESIC employer code",
     "the employer the monthly contribution return is filed under at esic.gov.in"),
    ("lin", "LIN",
     "the Labour Identification Number used across the Shram Suvidha returns"),
)

_ENTITY_LABELS = {name: label for name, label, _ in ENTITY_FIELDS}


class IdentityError(ValueError):
    """A registration number that cannot be stored as given."""


def normalise_tan(raw: str | None) -> str | None:
    """Uppercase and validate a TAN, or refuse it.

    Returns None for a blank — clearing the field is a legitimate edit, and is
    NOT the same as recording an empty string. Raises IdentityError on anything
    that is not a TAN, because a ten-character string that is not a TAN files
    the quarter against no account, and letting it through to be discovered at
    TRACES is the failure this table exists to end.
    """
    cleaned = (raw or "").strip().upper().replace(" ", "")
    if not cleaned:
        return None
    if not TAN_RE.match(cleaned):
        raise IdentityError(
            f"{cleaned!r} is not a TAN. A TAN is four letters, five digits and "
            "one letter — for example DELM12345F. It is the client's OWN "
            "deduction account number as an employer, not the PAN and not a "
            "customer's TAN.")
    return cleaned


def normalise_code(raw: str | None) -> str | None:
    """Trim a registration number and collapse its whitespace, or None.

    Uppercased because every one of these is issued in upper case and a CA
    typing it in lower is not recording a different number. Punctuation is
    left exactly as given: PT registration numbers carry slashes and hyphens
    that are part of the number.
    """
    cleaned = " ".join((raw or "").strip().split()).upper()
    return cleaned or None


def _esic_digits(raw: str | None) -> str:
    """The code with the spaces, hyphens and slashes it is often written with taken out: they are how it is printed, not part of it."""
    return re.sub(r"[\s\-/]", "", raw or "")


def esic_employer_code_problem(raw: str | None) -> str | None:
    """Why this cannot be an ESIC employer code, or None. A blank is no problem: it is a code not recorded."""
    code = _esic_digits(raw)
    if not code or re.fullmatch(rf"[0-9]{{{ESIC_EMPLOYER_CODE_DIGITS}}}", code):
        return None
    found = f"has {len(code)} digits" if re.fullmatch(r"[0-9]+", code) else "holds something other than digits"
    return (f"An ESIC employer code is {ESIC_EMPLOYER_CODE_DIGITS} digits (Form 8B of the ESI (General) Regulations, 2026), and "
            f"{(raw or '').strip()!r} {found}. It is the employer's code on esic.gov.in, not an employee's insurance number.")


def normalise_esic_employer_code(raw: str | None) -> str | None:
    """The 17 digits, or a refusal in words. None for a blank, which clears the field (`normalise_tan` says why that is an edit)."""
    problem = esic_employer_code_problem(raw)
    if problem:
        raise IdentityError(problem)
    return _esic_digits(raw) or None


def stored_problems(identity: dict | None) -> dict[str, str]:
    """Registrations recorded before their shape was checked that could not be recorded today, by field. They are named where they
    are shown and never changed: only the CA knows the right number."""
    problem = esic_employer_code_problem((identity or {}).get("esic_employer_code"))
    return {"esic_employer_code": problem} if problem else {}


@dataclass(frozen=True)
class Gap:
    """One identifier a return needs and this client has not recorded."""
    field: str
    label: str
    note: str


def _gap(field: str, why: str) -> Gap:
    label = _ENTITY_LABELS.get(field, field)
    return Gap(field=field, label=label,
               note=f"No {label} is recorded for this client. {why} "
                    f"Record it under Payroll -> Statutory identity.")


def ecr_gaps(identity: dict | None) -> list[Gap]:
    """What the ECR is missing. NEVER merged into ECRFile.problems.

    The establishment code is not a field on the file — EPFO knows which
    establishment from the portal login. It is here so the CA can see which
    establishment this file is for before uploading it, and so a client set up
    with no EPF registration at all is visible. Folding it into problems would
    make is_filable false and withhold a correct return.
    """
    if (identity or {}).get("epf_establishment_code"):
        return []
    return [_gap("epf_establishment_code",
                 "The ECR file itself does not carry it — EPFO takes the "
                 "establishment from the portal login — but nothing here can "
                 "tell you which establishment this file belongs to without it.")]


def esic_gaps(identity: dict | None) -> list[Gap]:
    """What the ESIC return is missing. Also never merged into problems."""
    code = (identity or {}).get("esic_employer_code")
    if code:
        problem = esic_employer_code_problem(code)
        return [] if problem is None else [Gap(
            field="esic_employer_code", label=_ENTITY_LABELS["esic_employer_code"],
            note=f"{problem} Correct it under Payroll -> Statutory identity.")]
    return [_gap("esic_employer_code",
                 "The contribution file does not carry it — esic.gov.in takes "
                 "the employer from the portal login — but nothing here can "
                 "tell you which employer this file belongs to without it.")]


def deductor_block(identity: dict | None, client: dict | None, *, form_no: str = "24Q",
                   financial_year: str | None = None) -> tuple[dict, list[str]]:
    """Form 24Q's deductor header, and what stops it being filed. `form_no` is the year's own number for it (138 from FY 2026-27).

    Returns the four fields routers/tds.py's Compute24QRequest asks for —
    tan, deductor_name, deductor_pan, deductor_address — assembled from the
    statutory identity and the client record, so the CA no longer keys them.

    UNLIKE the ECR and ESIC gaps, a missing TAN here IS a problem: the TAN is
    in the return. A 24Q with a blank TAN is not a return with a small
    omission, it is a return filed against no account.
    """
    ident = identity or {}
    cl = client or {}
    problems: list[str] = []

    tan = ident.get("tan") or ""
    if not tan:
        problems.append(
            f"No TAN is recorded for this client, and Form {form_no} is filed against "
            f"the deductor's TAN ({provision('tan', fy_label=financial_year) if financial_year else both('tan')}). Record it under Payroll -> "
            "Statutory identity before filing this quarter.")

    # legal_name is the name on the registration where it is set; client_name
    # is the working name the firm calls them by. A return carries the former.
    name = (cl.get("legal_name") or cl.get("client_name") or "").strip()
    if not name:
        problems.append(f"This client has no name recorded, which Form {form_no}'s "
                        "deductor block requires.")

    pan = (cl.get("pan") or "").strip().upper()
    if not pan:
        problems.append(f"This client has no PAN recorded, which Form {form_no}'s "
                        "deductor block requires.")

    address = ", ".join(
        part for part in (
            (cl.get("address_line1") or "").strip(),
            (cl.get("address_line2") or "").strip(),
            (cl.get("city") or "").strip(),
            (cl.get("state") or "").strip(),
            (cl.get("pincode") or "").strip(),
        ) if part)
    if not address:
        problems.append(f"This client has no address recorded, which Form {form_no}'s "
                        "deductor block requires.")

    return ({"tan": tan, "deductor_name": name, "deductor_pan": pan,
             "deductor_address": address}, problems)


def pt_registration_gaps(states: set[str] | frozenset[str],
                         registrations: list[dict] | None) -> list[str]:
    """States this run deducts professional tax in with no PTRC recorded.

    Reported ONCE PER STATE, not once per employee: the registration is a fact
    about the employer in that state, so naming it forty times because forty
    people work there would bury the other gaps.

    PTRC specifically, not PTEC. The Registration Certificate is the employer's
    authority to deduct from employees and deposit; the Enrolment Certificate
    is the entity's own levy on itself, payable whether or not it employs
    anybody. Accepting a PTEC in place of a PTRC would report a registration
    that does not cover the deduction the payslip has already made.

    A State where the council collects it gives no such certificate (`PAID_TO_THE_COUNCIL`), so none is missing there.
    """
    have = {
        (r.get("state") or "").strip().upper()
        for r in (registrations or [])
        if (r.get("ptrc_number") or "").strip()
    }
    return [
        f"Professional tax is being deducted for employees in {state}, and no "
        f"PT registration certificate (PTRC) is recorded for that state. The "
        f"employer cannot deposit what it has deducted without one. Record it "
        f"under Payroll -> Statutory identity."
        for state in sorted(set(states) - have - set(PAID_TO_THE_COUNCIL))
    ]
