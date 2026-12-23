"""The s. 393 payment code for ONE deductee line (TDS-31, POST-B-133).

WHY THIS IS ITS OWN MODULE

    `domain/tds/vocabulary.payment_code_for` answers "which code does THIS section carry". It cannot answer "which code does THIS ROW
    carry", because some sections split on a fact the section key does not hold: s.194C on who the contractor is, read off the PAN;
    s.194A, s.194J(b), s.194B, s.194R and s.194S on what the payment is, which the CA states (`domain/tds/payment_kind.py`); and
    s.195 on the nature of the income, which the bill records.

THE ONE THAT NEEDS A SECOND FACT, AND WHY IT IS NOT READ OFF THE RATE

    `payment_code_for("194C", rate_bps=...)` was written to take the rate the
    engine resolved, and the module comment says so: the table's two rows are
    "exactly the individual_rate_bps / company_rate_bps split". That holds for
    the SECTION's rate and not for the rate a row was deducted at. A row
    deducted at 20% because the contractor gave no PAN (§206AA), or at a lower
    rate under a §197 certificate, carries a stored rate that is neither 1%
    nor 2% — so reading the stored rate would turn a perfectly knowable
    contractor class into a gap on the rows most likely to be questioned.

    The class is asked of the PAN instead, with the SAME rule the engine used to
    pick the rate (`tds_computer.is_company_pan`: the fourth character, P or H
    for an individual or HUF) — and the section's own rate for that class is
    then handed to `payment_code_for`, which keeps its refusal: if the registry
    ever carries a 194C rate that is not 1% or 2%, the row becomes a named gap
    rather than a wrong code.

    No PAN is a gap, not "other". `is_company_pan` answers True for a missing
    PAN because that is the safe direction for a RATE; for a LABEL on a filed
    statement it would be a guess — the contractor may well be an individual
    whose PAN simply has not been recorded.

WHAT IS HELD ON A STATED DEFAULT

    s.192 resolves one of three codes by who the DEDUCTOR is (1001 a government other than the Union Government, 1002 anyone else, 1003
    the Union Government), and no client here is modelled as a government. 1002 is returned with an `assumption` naming the other two.
    s.194B with nothing stated is winnings in money (1058), which is what it answered before anything could be stated, and now says so.
    s.195 is 1057, "any interest (not being interest referred to against serial numbers 2, 3, 4 and 5) or any other sum chargeable";
    a dividend, interest or a capital gain says which earlier rows of the table would take it instead.

WHAT THIS DOES NOT DO

    A section the specification does not answer, or splits on a fact nobody has recorded, comes back as a NAMED gap with its own reason.
    A 1961-Act period carries no payment code at all and is answered `(None, None, None)`: nothing is missing there, because nothing is
    asked.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from domain.tds import payment_kind, vocabulary
from domain.tds.section_rates import tds_rates_for
from domain.tds.tds_computer import has_pan

#: The fourth character of a PAN names the holder. P and H are the two
#: that s.393(1) Table Sl. No. 6(i).D(a) means by "individual or Hindu
#: undivided family"; the rest are the other holder types a PAN can carry
#: (C company, F firm, A AOP, T trust, B BOI, L local authority, J artificial
#: juridical person, G government). A letter in neither set is not a holder
#: type at all, which is a malformed PAN and is refused rather than read as
#: "other". `[S]`-graded — the PAN structure is long settled and is the same
#: split `tds_computer.is_company_pan` already relies on.
_INDIVIDUAL_OR_HUF = frozenset("PH")
_OTHER_HOLDER_TYPES = frozenset("CFATBLJG")

#: 192's stated default, and the sentence that says it is one, in the words of Form 138's Annexure 2.
_SECTION_192_ASSUMPTION = (
    "Code 1002 is for employees of anyone other than a government. The Union Government files its employees under 1003 and any other "
    "government under 1001, and nothing in this product records which a client is.")

#: 194B's, and the row it would be instead.
_SECTION_194B_ASSUMPTION = (
    "Code 1058 is for winnings paid in money. Winnings in kind, or money that does not cover the tax, take 1059: state it on the "
    "deduction if it is one of those.")

#: s.195: the natures the table's last row plainly takes, and the ones an earlier row may take instead.
_195_PLAINLY_1057 = frozenset({"royalty", "fees_for_technical_services", "other_sums"})
_195_MAY_BE_AN_EARLIER_ROW = frozenset({"interest", "dividend", "ltcg_112", "ltcg_112a", "stcg_111a"})
_SECTION_195_ASSUMPTION = (
    "Code 1057 is for interest or another sum chargeable that no earlier row of section 393(2)'s table names. Income on units or bonds "
    "bought in foreign currency (sections 208 and 209), on a foreign investor's securities (section 210), from a business trust or an "
    "investment fund, or interest on certain loans and bonds raised abroad has a row and a code of its own, 1039 to 1056: use that one "
    "where the payment is one of them.")


@dataclass(frozen=True)
class LinePaymentCode:
    """The answer for one row. Exactly one of `code` and `gap` is set in a
    2025-Act period; both are None in a 1961-Act one."""
    code: Optional[str] = None
    gap: Optional[str] = None
    assumption: Optional[str] = None


def for_line(fy_label: str, section_1961: str, *, deductee_pan: Optional[str] = None, kind: Optional[str] = None,
             income_nature: Optional[str] = None) -> LinePaymentCode:
    """The payment code for one deductee row of a statement for `fy_label`.

    `section_1961` is the STORED routing key (`d.section`), never the label the row is printed under: s.393(1) has no reverse, so a code
    keyed on the label could not tell 194C from 194J. `kind` is what the CA stated the payment is, `income_nature` a s.195 bill's nature.
    """
    vocab = vocabulary.vocabulary_for(fy_label)
    if not vocab.is_2025_act:
        return LinePaymentCode()

    section = str(section_1961 or "").strip().upper()

    if section == "194C":
        return _contractor_code(vocab, fy_label, deductee_pan)
    if section == "195":
        return _non_resident_code(income_nature)

    stated = payment_kind.kind_named(section, kind)
    if stated is not None:
        return LinePaymentCode(code=stated.code, gap=stated.gap, assumption=stated.assumption)

    code, gap = vocab.payment_code(section)
    if code is None:
        return LinePaymentCode(gap=gap.note if gap else None)
    return LinePaymentCode(code=code, assumption={"192": _SECTION_192_ASSUMPTION, "194B": _SECTION_194B_ASSUMPTION}.get(section))


def _non_resident_code(nature: Optional[str]) -> LinePaymentCode:
    """s.195: Form 144's Annexure 2, by the nature of income the bill was withheld under."""
    key = str(nature or "").strip().lower()
    if key in _195_PLAINLY_1057:
        return LinePaymentCode(code="1057")
    if key in _195_MAY_BE_AN_EARLIER_ROW:
        return LinePaymentCode(code="1057", assumption=_SECTION_195_ASSUMPTION)
    if key == "interest_194lc":
        return LinePaymentCode(gap=(
            "Interest at the concessional rate of s.194LC takes code 1040 where the money was borrowed in foreign currency, 1041 on a "
            "rupee denominated bond and 1042 or 1043 on a bond listed only in an International Financial Services Centre, by when it was "
            "issued. Which it is is not recorded, so none is filled in."))
    if key == "business_profits_no_pe":
        return LinePaymentCode(gap=(
            "Business profits of a non-resident with no permanent establishment here are not chargeable, and the list of payment codes is "
            "of sums that are, so none is filled in."))
    return LinePaymentCode(gap="The nature of this income is not one the product records for s.195, so no payment code is filled in. Read it "
                               "off Form 144's list and enter it on the portal.")


def _contractor_code(vocab: vocabulary.Vocabulary, fy_label: str,
                     pan: Optional[str]) -> LinePaymentCode:
    """s.194C: 1023 or 1024 by the contractor's class, read off the PAN."""
    typed = (pan or "").strip().upper()
    if not typed or typed in ("PANNOTAVBL", "PANAPPLIED"):
        return LinePaymentCode(gap=(
            "s.194C resolves to payment code 1023 (the contractor is an "
            "individual or HUF) or 1024 (any other contractor), and which one "
            "is read off the contractor's PAN. This deductee has no PAN "
            "recorded, so the class cannot be read and none is guessed. "
            "Record the PAN on the supplier, or read the code off the current "
            "Rules."))
    holder = typed[3:4]
    if holder not in _INDIVIDUAL_OR_HUF and holder not in _OTHER_HOLDER_TYPES:
        return LinePaymentCode(gap=(
            f"s.194C resolves to payment code 1023 or 1024 by the contractor's "
            f"class, read off the fourth character of the PAN — and "
            f"{holder or '(none)'!r} is not a PAN holder type, so the PAN on "
            f"this deductee is not one. Correct the PAN on the supplier."))
    if not has_pan(typed):
        # Five letters, four digits and a letter, or it is not a PAN (the 1961 Act's s. 206AA(6), POST-A-638).
        return LinePaymentCode(gap=(
            "s.194C resolves to payment code 1023 or 1024 by the contractor's "
            "class, read off the fourth character of the PAN — and what is "
            "recorded as this deductee's PAN is not shaped like one (five "
            "letters, four digits, a letter), so no class is read from it. "
            "Correct the PAN on the supplier."))
    rule = tds_rates_for(fy_label).sections.get("194C")
    if rule is None:
        return LinePaymentCode(gap="s.194C is not in this year's rate registry.")
    rate_bps = (rule.individual_rate_bps if holder in _INDIVIDUAL_OR_HUF
                else rule.company_rate_bps)
    code, gap = vocab.payment_code("194C", rate_bps=rate_bps)
    if code is None:
        return LinePaymentCode(gap=gap.note if gap else None)
    return LinePaymentCode(code=code)


def statement_notes(rows: Iterable[tuple[str, LinePaymentCode]]) -> list[str]:
    """What a statement's own `statutory_gaps` must say about its rows.

    One sentence per distinct section that went unanswered, with how many lines it reaches, and one per distinct assumption, so a CA
    reading the list learns which of their lines need keying by hand and which do not. Empty for a 1961-Act period, whose rows are all
    `LinePaymentCode()`.
    """
    unanswered: dict[str, list[str]] = {}
    assumptions: list[str] = []
    for section, answer in rows:
        if answer.gap:
            unanswered.setdefault(str(section or "").strip().upper(), []).append(answer.gap)
        if answer.assumption and answer.assumption not in assumptions:
            assumptions.append(answer.assumption)

    notes: list[str] = []
    for section in sorted(unanswered):
        gaps = unanswered[section]
        # One reason per section is the usual case; where a section's rows had
        # different reasons (194C with a PAN on some and not others) the
        # distinct ones are all kept.
        reasons = " ".join(dict.fromkeys(gaps))
        n = len(gaps)
        notes.append(
            f"{n} line{'s' if n != 1 else ''} under s.{section or '(blank)'} "
            f"carr{'ies' if n == 1 else 'y'} no payment code. {reasons}")
    notes.extend(assumptions)
    return notes
