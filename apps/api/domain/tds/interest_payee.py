"""Interest paid to an institution the Act names bears no TDS (POST-A-737).

Read 18-12-2026 (IST) in the stored texts:
    * 1961 Act s.194A(3)(iii): section 194A does not apply "to such income credited or paid to" (a) any banking company to which
      the Banking Regulation Act, 1949 applies, or any co-operative society engaged in carrying on the business of banking
      (including a co-operative land mortgage bank), (b) any financial corporation established by or under a Central, State or
      Provincial Act, (c) the Life Insurance Corporation of India established under the Life Insurance Corporation Act, 1956,
      (d) the Unit Trust of India established under the Unit Trust of India Act, 1963, (e) any company or co-operative society
      carrying on the business of insurance, or (f) such other institution, association or body, or class of them, as the
      Central Government notifies, no notification under (f) to be issued on or after 1 April 2020.
    * 2025 Act s.393(4), Table Sl. No. 7(a), against "Interest other than interest on securities" [s.393(1), Table Sl. No. 5(ii)
      and 5(iii)]: no deduction on interest income credited or paid to (i) any banking company, (ii) any financial corporation
      established by or under a Central Act or State Act or Provincial Act, (iii) the Life Insurance Corporation of India,
      (iv) the Unit Trust of India, (v) any company or co-operative society carrying on the business of insurance, or (vi) an
      institution, association or body notified before 1 April 2020. Section 402(5): "banking company" means "a banking company
      to which the Banking Regulation Act, 1949 applies".

The 2025 Act's row does not name a co-operative society carrying on banking, which the 1961 Act's clause (a) names expressly, and
its own definition does not say whether such a society is a banking company. So for a payment in tax year 2026-27 or later to a
co-operative bank the answer is OPEN: the section is applied as the supplier is marked and the sentence says why, never chosen.

Only section 194A (interest other than interest on securities, under either Act's numbering) is reached; the vendor's value says
nothing about any other section.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

#: The section this reaches, by the product's routing key (the same key for both Acts).
SECTION = "194A"

#: The CA's statement that the payee is none of the institutions (a PATCH cannot set the column back to nothing).
NONE = "none"

#: value -> (what it is, the 1961 Act's clause, the 2025 Act's clause or None where the row does not name it).
INSTITUTIONS: dict[str, tuple[str, str, Optional[str]]] = {
    "banking_company": ("a banking company to which the Banking Regulation Act, 1949 applies",
                        "s.194A(3)(iii)(a) of the 1961 Act", "s.393(4), Table Sl. No. 7(a)(i) of the 2025 Act, with s.402(5)"),
    "cooperative_bank": ("a co-operative society carrying on the business of banking (including a co-operative land mortgage bank)",
                         "s.194A(3)(iii)(a) of the 1961 Act", None),
    "financial_corporation": ("a financial corporation established by or under a Central, State or Provincial Act",
                              "s.194A(3)(iii)(b) of the 1961 Act", "s.393(4), Table Sl. No. 7(a)(ii) of the 2025 Act"),
    "lic": ("the Life Insurance Corporation of India",
            "s.194A(3)(iii)(c) of the 1961 Act", "s.393(4), Table Sl. No. 7(a)(iii) of the 2025 Act"),
    "uti": ("the Unit Trust of India",
            "s.194A(3)(iii)(d) of the 1961 Act", "s.393(4), Table Sl. No. 7(a)(iv) of the 2025 Act"),
    "insurer": ("a company or co-operative society carrying on the business of insurance",
                "s.194A(3)(iii)(e) of the 1961 Act", "s.393(4), Table Sl. No. 7(a)(v) of the 2025 Act"),
    "notified_institution": ("an institution, association or body the Central Government notified before 1 April 2020",
                             "s.194A(3)(iii)(f) of the 1961 Act", "s.393(4), Table Sl. No. 7(a)(vi) of the 2025 Act"),
}

#: Every value the column takes (migration 854's constraint), in the order a form offers them.
VALUES: tuple[str, ...] = (NONE, *INSTITUTIONS)

#: The first tax year the 2025 Act governs a payment in.
FIRST_2025_ACT_YEAR = "2026-27"


@dataclass(frozen=True)
class InstitutionReading:
    """`bears_no_tds` True: nothing is withheld; None: the Act's words do not settle it and the section applies as marked."""
    bears_no_tds: Optional[bool]
    sentence: str


def reading(institution: Optional[str], section: Optional[str], fy: str) -> Optional[InstitutionReading]:
    """What the payee's institution means for this payment, or None where it changes nothing (another section, nothing said,
    or 'none')."""
    if (section or "").upper().strip() != SECTION or not institution or institution == NONE:
        return None
    entry = INSTITUTIONS.get(institution)
    if entry is None:
        return None
    what, clause_1961, clause_2025 = entry
    if str(fy) < FIRST_2025_ACT_YEAR:
        return InstitutionReading(True, f"No tax is deducted: interest paid to {what} bears none ({clause_1961}).")
    if clause_2025 is not None:
        return InstitutionReading(True, f"No tax is deducted: interest paid to {what} bears none ({clause_2025}).")
    return InstitutionReading(None, (
        "The supplier is recorded as a co-operative bank. From tax year 2026-27 the 2025 Act's row for interest paid to an "
        "institution (s.393(4), Table Sl. No. 7(a)(i)) names only a banking company, which s.402(5) defines as one to which the "
        "Banking Regulation Act, 1949 applies, and does not name a co-operative society carrying on banking as the 1961 Act's "
        "s.194A(3)(iii)(a) did; the Act's own words do not settle whether interest paid to a co-operative bank bears TDS, so "
        "section 194A is applied as the supplier is marked. If you read it as bearing none, mark the supplier as bearing no TDS."))


def label(institution: str) -> str:
    """The words a form offers for a value."""
    if institution == NONE:
        return "None of these"
    what = INSTITUTIONS[institution][0]
    return what[0].upper() + what[1:]


def choices_for(section: Optional[str], fy: str) -> list[dict]:
    """What a supplier form offers for this section and year: empty for every section but 194A. Each choice names the clause it
    is, and the co-operative bank's says it is open where the year is the 2025 Act's."""
    if (section or "").upper().strip() != SECTION:
        return []
    later = str(fy) >= FIRST_2025_ACT_YEAR
    out = [{"key": NONE, "label": label(NONE), "clause": None}]
    for key, (_what, c1961, c2025) in INSTITUTIONS.items():
        clause = (c2025 if later else c1961) or "not named by the 2025 Act's row; open from tax year 2026-27"
        out.append({"key": key, "label": label(key), "clause": clause})
    return out
