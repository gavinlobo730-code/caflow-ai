"""The service code (SAC) on the practice's own fee invoices, and the rule that a Partner chooses it (POST-A-606).

WHAT WAS WRONG

    Every line the practice billed its clients carried SAC 998211, from one constant, with a comment calling it "legal and
    accounting services". GSTN's own HSN and SAC master (stored at `docs/compliance/sources/gst-hsn-sac/sac-master.csv`, read
    14-12-2026) names 998211 "Legal advisory and representation services concerning criminal law". So every fee invoice a practice
    raised here, and its GSTR-1 HSN summary, said the practice had given legal advice on criminal law.

WHAT THE RULE IS NOW

    A CA's services are not one kind, and the master gives each kind its own code: auditing, accounting and bookkeeping, payroll,
    corporate tax, individual tax, other tax work. So the code is carried on each billing schedule and on each time bill, chosen by
    the Partner from the codes below, and there is NO DEFAULT: a default would be a guess at which service the fee is for, printed
    on a tax invoice as if somebody had decided it. A schedule that has no code yet (every schedule made before this) says so on the
    screen, and the billing run makes no draft for it until a Partner chooses one; it is named in the run's answer, never skipped
    in silence.

    The list is the one the owner's decision of 14-12-2026 names (owner's list S52), with each code's description as the master
    words it. Work none of them describes (company-law filings, for one) is not given one of them by this module: which code such
    work takes is the CA's to answer, and nothing here answers it for them.
"""
from __future__ import annotations

from typing import Optional

#: code -> the description GSTN's HSN and SAC master gives it (`sources/gst-hsn-sac/sac-master.csv`, rows 286-293), in the order
#: the master lists them. The order is the order a screen offers them in.
PRACTICE_SAC_CODES: dict[str, str] = {
    "998221": "Financial auditing services",
    "998222": "Accounting and bookkeeping services",
    "998223": "Payroll services",
    "998231": "Corporate tax consulting and preparation services",
    "998232": "Individual tax preparation and planning services",
    "998239": "Other tax consultancy and preparation services",
}

#: What a schedule with no code says, on the screen and in the billing run's answer.
NEEDS_A_CODE = ("This billing schedule has no service code (SAC) yet, so no draft invoice is made from it. A Partner chooses the "
                "code for the kind of service it bills; the product does not choose one.")


def options() -> list[dict]:
    """The codes a Partner may choose from, as a screen lists them."""
    return [{"code": code, "description": text} for code, text in PRACTICE_SAC_CODES.items()]


def sac_problem(code: object) -> Optional[str]:
    """None for a code a Partner may choose, else the sentence that refuses it."""
    if not isinstance(code, str) or not code.strip():
        return "Choose the service code (SAC) for the kind of service this fee is for."
    if code.strip() not in PRACTICE_SAC_CODES:
        listed = ", ".join(f"{c} ({t})" for c, t in PRACTICE_SAC_CODES.items())
        return f"{code.strip()} is not one of the service codes a practice's fee is billed under here: {listed}."
    return None


def label(code: Optional[str]) -> Optional[str]:
    """`998222 · Accounting and bookkeeping services`, or None for a code that is not on the list (or none at all)."""
    key = (code or "").strip()
    text = PRACTICE_SAC_CODES.get(key)
    return f"{key} · {text}" if text else None
