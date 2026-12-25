"""
Shared Indian tax identifier validators.
GSTIN: CGST Act §25 — 15-char format: 2-digit state + 10-char PAN + 1 entity + Z + 1 check
PAN:   IT Act §139A — AAAAA9999A (5 upper + 4 digit + 1 upper)
CIN:   Companies Act 2013 — 21-char: L/U + 5 digit + 2 upper state + 3 digit category + 4 digit year + 6 seq
DIN:   Companies Act 2013 §153/154 — 8-digit Director Identification Number
TAN:   IT Act §203A — AAAA99999A (4 upper + 5 digit + 1 upper)
"""
import datetime
import re
from typing import Optional

# ── Regex patterns ─────────────────────────────────────────────────────────────

# NO GSTIN REGEX HERE ANY MORE (GST-29). A shape regex accepts
# `27AAPFU0939F1ZX` — one character off the real `…1ZV` — and a valid-shaped
# wrong GSTIN is worse than an obviously wrong one: §16(2)(aa) sends the credit
# to whoever it names. `validate_gstin` below delegates to
# `domain/gst/gstin.problem_with`, which computes the check digit, and leaving
# the pattern here would be an invitation to use it again.
_PAN_RE   = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]{1}$")
_TAN_RE   = re.compile(r"^[A-Z]{4}[0-9]{5}[A-Z]{1}$")
_CIN_RE   = re.compile(
    r"^[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}$"
)
_DIN_RE   = re.compile(r"^[0-9]{8}$")
_PHONE_RE  = re.compile(r"^\+?[\d\s\-]{10,16}$")  # allows spaces/hyphens; e.g. +91 98765 43210
_EMAIL_RE  = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PINCODE_RE = re.compile(r"^[1-9][0-9]{5}$")

# THERE ARE THREE STATE LISTS AND THEY ANSWER THREE QUESTIONS. Do not collapse
# them — each omits something the others need.
#
#   THIS ONE                                  a REGISTRATION's state, for the
#                                             firm's own profile and an internal
#                                             client: 01-38, 96, 97, 99. Read by
#                                             `validate_state_code` and
#                                             `derive_state_code` below.
#   `domain/gst/gstin.VALID_STATE_CODES`      a GSTIN's first two characters:
#                                             01-38, 97, 99. Never 96 — nobody
#                                             is registered outside India.
#   `domain/gst/validator.VALID_STATE_CODES`  a PLACE OF SUPPLY: 01-38, 96, 97.
#                                             96 is where an export goes; 99 is
#                                             Centre Jurisdiction and is not a
#                                             place a supply is made to.
#
# `apps/web/lib/constants/indianStates.ts` is a fourth and is NOT a validator at
# all: it is the PICKER, and it deliberately omits the DEAD codes 25 and 28,
# because they may not be chosen for a NEW document while a historical one must
# still parse. Its own header says so.
#
# Two-digit state codes per GST council
_VALID_STATE_CODES = {
    "01","02","03","04","05","06","07","08","09","10",
    "11","12","13","14","15","16","17","18","19","20",
    "21","22","23","24","25","26","27","28","29","30",
    "31","32","33","34","35","36","37","38","96","97","99",
}


def validate_gstin(value: Optional[str]) -> Optional[str]:
    """Return None if valid, error message string if invalid.

    CGST Act §25. Delegates to `domain/gst/gstin.problem_with`, the one
    implementation that computes the CHECK DIGIT (GST-29). This was a shape
    regex plus a state-code lookup, so `27AAPFU0939F1ZX` — one character off
    the real `…1ZV` — passed, and `routers/gst_workspace.py` accepted it on the
    three paths that record a return.

    The REQUIRED-on-empty behaviour is this function's own and is kept:
    `problem_with` treats a blank GSTIN as "unregistered", which is the right
    answer where a customer may have no registration and the wrong one where a
    return is being filed.
    """
    if not value:
        return "GSTIN is required. CGST Act §25: every registered person must have a valid GSTIN."
    from domain.gst.gstin import problem_with
    return problem_with(value)


def validate_pan(value: Optional[str]) -> Optional[str]:
    """Return None if valid, error message string if invalid."""
    if not value:
        return None  # PAN is often optional (unregistered entities)
    v = value.strip().upper()
    if not _PAN_RE.match(v):
        return "PAN format is invalid. Expected: AAAAA9999A (5 uppercase letters + 4 digits + 1 uppercase letter)."
    return None


def validate_tan(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    v = value.strip().upper()
    if not _TAN_RE.match(v):
        return "TAN format is invalid. Expected: AAAA99999A."
    return None


def validate_cin(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    v = value.strip().upper()
    if not _CIN_RE.match(v):
        return "CIN format is invalid. Expected: L/U + 5 digits + 2-char state + 4-digit year + 3-char category + 6-digit seq (e.g. L17110MH1973PLC019786)."
    return None


def validate_din(value: Optional[str]) -> Optional[str]:
    """Return None if valid, error message string if invalid.
    Companies Act 2013 §152(3), §153 and §154: nobody is appointed a director
    without a DIN, which the Central Government allots on the application an
    individual intending to be a director makes. The 8 digits are the number's
    form as the portal issues it; the Act gives no format.
    """
    if not value:
        return ("DIN is required. Companies Act 2013 §152(3): no person is appointed a director without a DIN allotted under §154 "
                "(or a number prescribed under §153).")
    v = value.strip()
    if not _DIN_RE.match(v):
        return "DIN format is invalid. Expected: 8 digits (e.g. 00012345)."
    return None


_DAY_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$")


def real_day_problem(value: Optional[str], label: str) -> Optional[str]:
    """A sentence when `value` is not a calendar day written YYYY-MM-DD, else None (an absent value is not a problem).

    A query pattern of four digits, two digits and two digits admits `2026-02-30` and `2026-13-45`, which then reach a `::date`
    cast in the database as a 400 the route can only word as "please try again", or a 500. The door that takes a day names the day.
    The shape is matched first and the calendar asked second, because `date.fromisoformat` also reads `20260230` and the ISO week
    date `2026-W09-1` on newer Pythons, and which Python runs this must not decide what a day is."""
    if value is None:
        return None
    problem = f"{label} {value!r} is not a real date. Write it YYYY-MM-DD."
    match = _DAY_RE.match(value)
    if not match:
        return problem
    try:
        datetime.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return problem
    return None


def validate_phone(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    v = value.strip()
    if not _PHONE_RE.match(v):
        return "Phone number must be 10–13 digits (optionally prefixed with +)."
    return None


def validate_email(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    if not _EMAIL_RE.match(value.strip()):
        return "Email address format is invalid."
    return None


def validate_pincode(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    if not _PINCODE_RE.match(str(value).strip()):
        return "PIN code must be a 6-digit number starting with a non-zero digit."
    return None


def validate_state_code(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    if str(value).strip() not in _VALID_STATE_CODES:
        return f"State code '{value}' is not a valid 2-digit Indian state code."
    return None


# Canonical GST state name → 2-digit code map (GST council list). Reference data.
INDIAN_STATE_CODES: dict[str, str] = {
    "jammu and kashmir": "01", "jammu & kashmir": "01",
    "himachal pradesh": "02", "punjab": "03", "chandigarh": "04",
    "uttarakhand": "05", "haryana": "06", "delhi": "07",
    "rajasthan": "08", "uttar pradesh": "09", "bihar": "10",
    "sikkim": "11", "arunachal pradesh": "12", "nagaland": "13",
    "manipur": "14", "mizoram": "15", "tripura": "16",
    "meghalaya": "17", "assam": "18", "west bengal": "19",
    "jharkhand": "20", "odisha": "21", "orissa": "21",
    "chhattisgarh": "22", "madhya pradesh": "23", "gujarat": "24",
    "daman and diu": "25", "dadra and nagar haveli": "26",
    "maharashtra": "27", "karnataka": "29", "goa": "30",
    "lakshadweep": "31", "kerala": "32", "tamil nadu": "33",
    "puducherry": "34", "pondicherry": "34",
    "andaman and nicobar islands": "35",
    "telangana": "36", "andhra pradesh": "37",
    "ladakh": "38", "other territory": "97",
}


def derive_state_code(
    explicit_state_code: Optional[str] = None,
    state_name: Optional[str] = None,
    gstin: Optional[str] = None,
) -> Optional[str]:
    """Best-effort 2-digit GST state code, in priority order (Part C):
      1. an explicit, valid state_code
      2. the GSTIN prefix (first two digits — the registered state, CGST Act §25)
      3. the state name mapped via INDIAN_STATE_CODES
      4. None (caller decides whether absence is an error)
    Pure and non-raising — derivation must never block provisioning.
    """
    if explicit_state_code:
        code = str(explicit_state_code).strip()
        if code in _VALID_STATE_CODES:
            return code
    if gstin:
        prefix = str(gstin).strip().upper()[:2]
        if prefix in _VALID_STATE_CODES:
            return prefix
    if state_name:
        code = INDIAN_STATE_CODES.get(str(state_name).strip().lower())
        if code:
            return code
    return None


def collect_errors(**fields: tuple) -> list[str]:
    """
    Run multiple validators and collect all error messages.
    Usage:
        errors = collect_errors(
            gstin=(validate_gstin, data.get("gstin")),
            pan=(validate_pan, data.get("pan")),
        )
    """
    errors = []
    for _field, (validator, value) in fields.items():
        err = validator(value)
        if err:
            errors.append(err)
    return errors
