"""
IT Act §197 — a certificate is a rate, a number, a period AND an amount.

WHY THIS EXISTS (PUR-07 ≡ TDS-13)

    A transport contractor produces a certificate allowing deduction at 0.5%
    instead of 2%. There was nowhere to record it: `vendors` had no certificate
    column of any kind and `resolve_tds` took no certificate parameter, so a
    certificate holder was always withheld at the full section rate. The CA's
    only options were to turn TDS off on the vendor — losing the register row,
    the 26Q deductee line and the challan — or to accept the over-deduction and
    leave the vendor to claim a refund.

WHAT THE STATUTE ACTUALLY GIVES

    §197(1) lets the Assessing Officer certify deduction "at any lower rates or
    no deduction of tax", on an application by the payee. §197(2) then obliges
    the payer to deduct at the certified rate "until such certificate is
    cancelled".

    THE PERIOD AND THE AMOUNT, READ 18-12-2026 (IST) (POST-A-389). Rule 28AA(3)
    of the Income-tax Rules 1962: "The certificate shall be valid for such
    period of the previous year as may be specified in the certificate"; Rule
    213(7) of the Income-tax Rules 2026 says the same of "such period of the tax
    year". So a certificate's period lies inside ONE financial year, and
    `validity_problem` refuses one that crosses 31 March. The AMOUNT is in the
    2026 Rules only: Rule 213(8)(a), valid "in respect of a specified payment
    from the specified deductor, to the extent of the amount specified in the
    certificate". Rule 28AA sets none (its sub-rule (4), which this module used
    to cite for both, is about to whom the certificate is issued), so a 1962
    certificate's amount is the figure printed on it, which the record keeps as
    its ceiling. Sub-rule numbers: `VALIDITY_RULE` and `AMOUNT_RULE`.

    So the certificate is four facts, and a bare percentage on the vendor
    master expresses none of them. That is why PUR-06 DELETED
    `vendors.tds_rate_bps` from the vendor form rather than honouring it.

THREE REFUSALS, EACH FOR A REASON

    * §197 REACHES A LISTED SET OF SECTIONS and no others. §194B is not among
      them. A certificate recorded against a section the section does not
      reach is not a certificate, and applying it would under-deduct with
      nothing behind it. §194Q IS among them since 1-10-2024, and from FY
      2026-27 the Income-tax Act 2025's s.395(1) names no list at all: see
      `SECTIONS_197` and `reaches` (POST-A-732).

    * TWO CERTIFICATES IN FORCE ON ONE DATE for one vendor and section is a
      real situation — a fresh certificate issued before the old one expires —
      and the software cannot know which the CA means. It refuses and says so
      rather than picking the lower one, which would be the flattering guess.

    * NO PAN, NO CERTIFICATE. §206AA(4) says "No certificate under section
      197 shall be granted unless the application made under that section
      contains the Permanent Account Number of the applicant". A certificate against a vendor with no PAN on
      file is a contradiction, and honouring it would defeat §206AA's 20% floor
      in exactly the case the floor exists for.

WHAT IS NOT HERE

    The certificate's CONSUMPTION. The ceiling is a limit on the sums credited
    or paid inside the window, and which documents those are is a question for
    the code that reads documents — services/vendor_tds.py, which already makes
    that pass for the §194C-style FY aggregate. A `consumed_paise` column would
    be a stored copy of a derived figure and would drift the first time a bill
    was edited, cancelled or soft-deleted.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional, Sequence

#: Which rule keeps a certificate's period inside one year, by the Act that
#: governs the year (POST-A-389; read 18-12-2026 from the stored Rules).
VALIDITY_RULE = {
    "1961": "Rule 28AA(3) of the Income-tax Rules 1962",
    "2025": "Rule 213(7) of the Income-tax Rules 2026",
}
#: Which rule ties a certificate to an amount. The 1962 Rules have none.
AMOUNT_RULE = {
    "1961": None,
    "2025": "Rule 213(8)(a) of the Income-tax Rules 2026",
}


def _act(fy_label: str) -> str:
    from domain.tds.vocabulary import act_for_fy
    return act_for_fy(fy_label)


def validity_problem(valid_from: date, valid_to: date, *, fy_from: str, fy_to: str) -> Optional[str]:
    """The sentence refusing a period that crosses a financial year, or None.

    `fy_from` and `fy_to` are the financial years the two ends fall in (the
    caller has the Indian-day clock); the rule is the one the first year's Act
    makes.
    """
    if valid_to < valid_from or fy_from == fy_to:
        return None
    year_word = "tax year" if _act(fy_from) == "2025" else "previous year"
    return (f"{VALIDITY_RULE[_act(fy_from)]} makes a certificate valid for a period of one {year_word}, as stated on it, "
            f"and this period runs from {fy_from} into {fy_to}. Record the period the certificate states; "
            f"a certificate for the next year is a certificate of its own.")


def amount_problem(ceiling_paise: int, *, fy_label: str) -> Optional[str]:
    """The sentence refusing an amount that is not more than nothing, or None."""
    if ceiling_paise > 0:
        return None
    rule = AMOUNT_RULE[_act(fy_label)]
    if rule:
        return (f"{rule} makes the certificate valid only up to the amount specified in it: enter that amount, "
                f"which must be more than nothing.")
    return ("Enter the amount printed on the certificate, which must be more than nothing. The 1962 Rules set no amount of "
            "their own; the record keeps the certificate's figure as the most the certified rate reaches.")


#: The provisions §197(1) of the 1961 Act names, in this codebase's own section
#: vocabulary. NOT a rate table: §197's list changes only when §197 itself is
#: amended, which is why it can be held as a literal where a rate could not.
#:
#: READ 24-12-2026 (POST-A-732) in the stored Act
#: (docs/compliance/sources/income-tax/ita-1961-pages-0801-0900.txt): "at the
#: rates in force under the provisions of sections 192, 193, 194, 194A, 194C,
#: 194D, 194G, 194H, 194-I, 194J, 194K, 194LA, 194LBA, 194LBB, 194LBC, 194M,
#: 194-O, 194Q and 195", where ", 194Q" was "Ins. by Act No. 15 of 2024, w.e.f.
#: 1-10-2024". Until that day this set was written from memory: it held §194DA,
#: which the sub-section does not name, and left out §192, §194LBA and §194Q, so
#: a certificate a supplier of goods holds under §194Q was refused with "§197(1)
#: does not reach §194Q" and the purchase was deducted at the full rate.
#:
#: §194B is absent: §197 does not reach it, so a certificate against it is
#: refused rather than applied. §195 IS reached — a non-resident may hold one,
#: and it displaces the Act rate the same way a treaty does, though not the DTAA
#: comparison itself. §192 is named and is not recorded HERE (`_NOT_ON_A_SUPPLIER`).
SECTIONS_197 = frozenset({
    "192", "193", "194", "194A", "194C", "194D", "194G", "194H",
    "194I", "194J", "194K", "194LA", "194LBA", "194LBB", "194LBC", "194M",
    "194O", "194Q", "195",
})

#: The day ", 194Q" took effect in §197(1) (Act No. 15 of 2024). A financial
#: year that ended before it is not reached for §194Q.
SECTION_194Q_IN_197_FROM = date(2024, 10, 1)

#: Sections a certificate is never recorded against on this screen, whichever
#: Act governs, and why. Salary tax is deducted in payroll, which holds no
#: certificate; §206C is a COLLECTION, whose lower-rate certificate is a
#: different one (§206C(9); s.395(3) of the 2025 Act) that this product does
#: not hold.
_NOT_ON_A_SUPPLIER = {
    "192": ("{provision} reaches §192, but salary tax is deducted in payroll, which takes no certificate here, so one "
            "cannot be recorded against it."),
    "206C": ("§206C is a collection of tax, not a deduction. A certificate for collection at a lower rate is a separate "
             "one ({collection}) that this product does not hold, so one cannot be recorded against it."),
}


#: REACHED BY THE ACT AND NOT APPLIED HERE, with the sentence that says so (POST-A-732). §194Q charges only "the sum exceeding
#: fifty lakh rupees" of the year's purchases, and a certificate is valid "to the extent of the amount specified in the
#: certificate" (Rule 213(8)(a) of the 2026 Rules; the figure printed on a 1962 certificate). No text read says whether that
#: amount is counted on the purchase value or on the part the section taxes, and the two give different tax, so the certificate
#: is not applied and the bill keeps the section's rate, which cannot under-deduct. The question is on the owner's list.
_REACHED_AND_NOT_APPLIED = {
    "194Q": ("{provision} reaches §194Q{since}, but this product does not apply a certificate to it. §194Q taxes only the "
             "purchases above its yearly limit, and whether a certificate's amount counts the whole purchase value or only "
             "that taxed part is not confirmed from a text that has been read. Tax is deducted at the section's rate; "
             "compare it with the certificate before the tax is deposited."),
}


def not_applied_reason(section: str, fy: Optional[str] = None) -> Optional[str]:
    """The sentence for a section the Act lets a certificate reach and this product does not apply one to, or None."""
    from domain.tds.section_rates import parent_of
    year = _year(fy)
    key = (section or "").upper().strip()
    text = _REACHED_AND_NOT_APPLIED.get(key) or _REACHED_AND_NOT_APPLIED.get((parent_of(key, year) or "").upper().strip())
    if not text or not reaches(key, year):
        return None
    since = "" if _act(year) == "2025" else " since 1 October 2024"
    return text.format(provision=provision(year), since=since)


def offered(section: str, fy: Optional[str] = None) -> bool:
    """Whether the certificate screen offers this section: one the Act reaches and this product applies a certificate to."""
    return reaches(section, fy) and not_applied_reason(section, fy) is None


def _year(fy: Optional[str]) -> str:
    from domain.tds.section_rates import current_fy
    return fy or current_fy()


def provision(fy: Optional[str] = None) -> str:
    """The provision a certificate is issued under in this financial year: §197(1) of the 1961 Act, and s.395(1) of the
    Income-tax Act 2025 from FY 2026-27."""
    return "s.395(1) of the Income-tax Act 2025" if _act(_year(fy)) == "2025" else "§197(1)"


def reaches(section: str, fy: Optional[str] = None) -> bool:
    """Whether a certificate can lower the deduction under this section in this financial year.

    A clause key such as "194I(A)" is judged by the section it belongs to, because the Acts name sections.

    UNDER THE 1961 ACT the answer is §197(1)'s list. UNDER THE 2025 ACT there is no list: s.395(1) reads "Where tax is required
    to be deducted on any income or sum under this Chapter ... the payee may make an application before the Assessing Officer for
    deduction of income-tax at a lower rate or no deduction of income-tax" (read 24-12-2026), so every deduction is reached.
    """
    from domain.tds.section_rates import parent_of
    year = _year(fy)
    key = (section or "").upper().strip()
    parent = (parent_of(key, year) or key).upper().strip()
    if not key or parent in _NOT_ON_A_SUPPLIER or key in _NOT_ON_A_SUPPLIER:
        return False
    if _act(year) == "2025":
        return True
    if parent == "194Q" or key == "194Q":
        try:
            ends = int(year.split("-")[0]) + 1
        except (ValueError, IndexError):
            return False
        return date(ends, 3, 31) >= SECTION_194Q_IN_197_FROM
    return key in SECTIONS_197 or parent in SECTIONS_197

REFUSED_SECTION_NOT_COVERED = "section_197_does_not_reach_this_section"
REFUSED_TWO_IN_FORCE = "two_certificates_in_force"
REFUSED_NO_PAN = "certificate_without_a_pan"
REFUSED_REACHED_NOT_APPLIED = "certificate_reached_and_not_applied"


def section_refusal(section: str, fy: Optional[str] = None) -> Optional[str]:
    """Why a certificate cannot be RECORDED against this section for this financial year, in a sentence, or None when it can.

    ONE QUESTION, ASKED BY THE SECTION LIST AND BY THE SAVE. `GET /api/tds/sections` marks a section `section_197_eligible` for the
    screen to offer; this is the same test, so the dropdown and the door that records the certificate cannot disagree. Before
    POST-A-293 the certificate was written by the browser straight into the table, so the dropdown was the only thing asking, and a
    hand-made request could record a certificate against any text.

    Two different reasons, which are not interchangeable (`position_for` names the second at read time):
      * the registry holds no rate for the section, so a certificate could never be applied to a bill (§195 is the standing case:
        §197(1) reaches it and the §195 figure is a comparison the statute already defines, which this engine does not price);
      * the registry holds it and §197(1) does not reach it (§194B). From FY 2026-27 the second reason does not arise for a
        deduction: s.395(1) of the 2025 Act reaches every one (`reaches`).
    A clause key such as "194I(a)" is judged by the section it belongs to (`parent_of`), because §197(1) names sections.
    """
    from domain.tds.section_rates import parent_of, tds_rates_for
    key = (section or "").strip()
    if not key:
        return "Choose the section the certificate was issued under."
    rates = tds_rates_for(fy)
    named = provision(fy)
    elsewhere = _NOT_ON_A_SUPPLIER.get(key.upper()) or _NOT_ON_A_SUPPLIER.get((parent_of(key, fy) or "").upper())
    if elsewhere:
        collection = "s.395(3) of the Income-tax Act 2025" if _act(_year(fy)) == "2025" else "§206C(9)"
        return elsewhere.format(provision=named, collection=collection)
    if key not in rates.sections:
        if key.upper() in SECTIONS_197:
            return (f"§{key} is one that {named} reaches, but this product holds no withholding rate for it, so a certificate "
                    f"recorded against it could never be applied to a bill.")
        return f"§{key} is not a TDS section this product holds, so a certificate cannot be recorded against it."
    if not reaches(key, fy):
        return (f"{named} does not reach §{key}, so a certificate recorded against it could not lower the deduction. "
                f"The sections it reaches are the ones the section list marks as eligible.")
    return not_applied_reason(key, fy)


@dataclass(frozen=True)
class Certificate:
    """One §197 certificate, as the Assessing Officer issued it."""
    certificate_no: str
    section: str
    rate_bps: int
    valid_from: date
    valid_to: date
    ceiling_paise: int

    def covers(self, on: date) -> bool:
        """The certificate's period (Rule 28AA(3); Rule 213(7) of the 2026 Rules), inclusive of both ends."""
        return self.valid_from <= on <= self.valid_to


@dataclass(frozen=True)
class CertificatePosition:
    """Which certificate applies, or why none does."""
    certificate: Optional[Certificate] = None
    refusal: Optional[str] = None
    detail: str = ""

    @property
    def found(self) -> bool:
        return self.certificate is not None


def _as_date(v) -> Optional[date]:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except (ValueError, TypeError):
        # Not a date. A DATE or timestamp column always reads back as ISO text, so a stored one never lands here: this is an absent value or text that
        # was never a date, and None says there is none.
        return None


def certificate_from_row(row: dict) -> Optional[Certificate]:
    """Build one from a `tds_lower_deduction_certificates` row, or None."""
    vf, vt = _as_date(row.get("valid_from")), _as_date(row.get("valid_to"))
    if vf is None or vt is None:
        return None
    return Certificate(
        certificate_no=str(row.get("certificate_no") or "").strip(),
        section=str(row.get("section") or "").upper().strip(),
        rate_bps=int(row.get("rate_bps") or 0),
        valid_from=vf, valid_to=vt,
        ceiling_paise=int(row.get("ceiling_paise") or 0),
    )


def position_for(
    rows: Sequence[dict], *, section: str, fy_start, fy_end, has_pan: bool,
) -> CertificatePosition:
    """The certificate that governs this section for this FINANCIAL YEAR.

    ASKED OF THE YEAR AND NOT OF THE DOCUMENT, which is not a detail. The §194
    series charges on the year's AGGREGATE, so a bill dated after the
    certificate expired still recomputes the whole year's tax — and a resolver
    that dropped the certificate because THIS document is outside the window
    would re-charge the earlier certified slice at the full section rate. On a
    ₹10,00,000 bill inside a 0.5% certificate followed by ₹10,00,000 outside it,
    that withheld ₹40,000 where ₹25,000 was due: the §200 credit does not undo
    it, because the cumulative it is subtracted from was already wrong.

    So the certificate is selected by OVERLAP with the financial year, and
    `Certificate.covers()` then answers the separate question of whether a
    particular document falls inside it. Rule 28AA(3) (Rule 213(7) of the
    2026 Rules) keeps a certificate inside one financial year, so at most one
    per section per year is the ordinary case and two is the refusal below.

    `rows` are `tds_lower_deduction_certificates` rows for ONE vendor, already
    firm- and client-scoped by the caller.
    """
    start, end = _as_date(fy_start), _as_date(fy_end)
    key = (section or "").upper().strip()
    if start is None or end is None or not key:
        return CertificatePosition()

    # THE SECTION, NOT THE CLAUSE (POST-A-732). The Acts name sections, so a certificate recorded against "194J" governs a
    # supplier recorded under "194J(A)", and one recorded against the clause governs that clause. Until 24-12-2026 this matched
    # the key alone and then asked `key not in SECTIONS_197`, so a certificate recorded against a clause (which the section list
    # offers) was refused on the bill as "§197(1) does not reach that section", and one recorded against the section was not
    # found for a supplier recorded under a clause: both deducted at the full rate.
    from domain.tds.section_rates import parent_of
    fy = f"{start.year}-{(start.year + 1) % 100:02d}" if start.month >= 4 else f"{start.year - 1}-{start.year % 100:02d}"
    parent = (parent_of(key, fy) or key).upper().strip()
    live = [c for c in (certificate_from_row(r) for r in rows)
            if c is not None and c.section in (key, parent)
            and c.valid_from <= end and c.valid_to >= start]
    if not live:
        return CertificatePosition()

    unapplied = not_applied_reason(key, fy)
    if unapplied:
        return CertificatePosition(refusal=REFUSED_REACHED_NOT_APPLIED, detail=unapplied)

    if not reaches(key, fy):
        return CertificatePosition(
            refusal=REFUSED_SECTION_NOT_COVERED,
            detail=(f"A certificate is recorded against §{key}, and {provision(fy)} does "
                    f"not reach that section — so it cannot lower the deduction. "
                    f"Withheld at the section rate."))

    if not has_pan:
        is_2025 = _act(fy) == "2025"
        return CertificatePosition(
            refusal=REFUSED_NO_PAN,
            detail=((f"A certificate under {provision(fy)} is recorded but this payee has no PAN on "
                     "file. s.397(2)(f)(ii) bars a certificate where the application "
                     "does not contain the PAN, so it was not applied and the 20% rate of "
                     "s.397(2)(b)(i) stands.") if is_2025 else
                    ("A §197 certificate is recorded but this payee has no PAN on "
                     "file. §206AA(4) bars a certificate where the application "
                     "does not contain the PAN, so it was not applied and §206AA's "
                     "20% floor stands.")))

    if len(live) > 1:
        numbers = ", ".join(sorted(c.certificate_no for c in live))
        return CertificatePosition(
            refusal=REFUSED_TWO_IN_FORCE,
            detail=(f"Two §{key} certificates are in force this year "
                    f"({numbers}). Which one governs is not something this "
                    f"software can decide — end one of the validity periods. "
                    f"Withheld at the section rate meanwhile."))

    return CertificatePosition(certificate=live[0])


def certified_base(cert: Certificate, *, consumed_paise: int,
                   charge_base_paise: int) -> int:
    """How much of a charge base the certificate rate reaches.

    The certificate's amount (Rule 213(8)(a) of the 2026 Rules; the figure
    printed on a 1962 certificate) is a ceiling on the SUM CREDITED OR PAID, so what is
    left of it is `ceiling − already consumed inside the window`, and the
    charge above that resumes at the section rate. Clamped at both ends: an
    exhausted certificate reaches nothing, and it can never reach more than the
    base being charged.
    """
    headroom = max(0, int(cert.ceiling_paise) - max(0, int(consumed_paise)))
    return max(0, min(int(charge_base_paise), headroom))
