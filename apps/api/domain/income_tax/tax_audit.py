"""
IT Act 1961, §44AB — whether a tax audit applies, and on which limb.

WHY THIS MODULE EXISTS
    The Tax Audit tracker decided this in the browser, from the turnover
    figure alone:

        turnover >= 1 crore  -> "tax audit mandatory (business)"
        turnover >= 50 lakh  -> "tax audit mandatory (profession)"
        otherwise            -> "below threshold"

    That reads the NATURE OF THE ACTIVITY off the AMOUNT, which is backwards.
    §44AB(a) reaches a person carrying on BUSINESS and §44AB(b) a person
    carrying on a PROFESSION; they are different clauses with different
    figures, and which one applies is a fact about the client, not about how
    much they turned over. So a trader with 60 lakh of turnover — who needs no
    audit at all under (a) — was told "tax audit mandatory (profession)", and
    a professional with 1.2 crore of gross receipts was told they were a
    business. Both statements are wrong, and one of them is wrong in the
    direction that matters: §271B charges 0.5% of turnover, capped at
    1,50,000, for failing to get the accounts audited.

    It also silently ignored the proviso to §44AB(a). Its own module comment
    said so — "that cash-percentage test is not modeled here; callers always
    apply the base threshold" — so a client with 4 crore of turnover and 2% of
    it in cash was told an audit was mandatory when the proviso lifts the
    figure to 10 crore.

WHAT IS DECIDED AND WHAT IS REFUSED
    Clauses (a) and (b) are DECIDED, because the CA supplies the two figures
    they turn on. Clauses (c), (d) and (e) are NOT tested and are NAMED: each
    of them compares the profit actually DECLARED against a figure deemed by
    §44AE / §44BB / §44BBB / §44ADA / §44AD(4), and nothing in a turnover box
    says what was declared. Naming them is the point — a bare "no audit
    required" would read as an answer to the whole section.

    The proviso's 10 crore limb is applied only where the caller states BOTH
    cash aggregates and the payments denominator. Absent any of them the base
    figure stands and the answer says which fact would move it. That direction
    is deliberate: assuming the cash test is met is the assumption that
    produces a missed audit.

EVERY YEAR FROM FY 2019-20 IS READ, AND A PRESUMPTIVE DECLARER IS OUTSIDE THE SECTION FROM FY 2023-24 (POST-A-720)
    The figures for each year were settled on 15-12-2026 (IST) from the held texts (docs/compliance/readings-2026-12-15.md, POST-C-076)
    and are read again here: the Finance Act 2020's s.23 (finance-act-2020-s23-section-44AB.txt) inserted the proviso to clause (a)
    reading "five crore rupees" where cash received and cash paid are each within five per cent, in force on 1-4-2020 (its s.1), so
    from FY 2019-20; the Finance Act 2021's s.13 (finance-act-2021-s13-section-44AB.txt), in force on 1-4-2021, made it "ten crore
    rupees" and added the second proviso deeming a cheque or draft that is not account payee to be cash, so from FY 2020-21. No later
    held Act amends those figures, and the consolidated text of 2026 matches. FY 2026-27 is the Income-tax Act 2025's s.63, read here
    (income-tax-act-2025.txt, s.63(1) Table Sl. No. 1): one crore, ten crore where both cash sides are within 5%, fifty lakh for a
    profession; so it is verified too.

    The Finance Act 2023's s.15 (finance-act-2023.txt, w.e.f. 1-4-2024, so from FY 2023-24) substitutes the first proviso to s.44AB:
    "this section shall not apply to a person, who declares profits and gains for the previous year in accordance with the
    provisions of sub-section (1) of section 44AD or sub-section (1) of section 44ADA". The 2025 Act's s.63(2) says the same of a
    declaration "as per section 58(2) or 61(2)". `answer()` takes that fact as a tri-state (`declares_presumptive`): stated yes, the
    section does not apply (where the declaration is one the turnover and the assessee allow); stated no, the clauses are tested;
    not stated, the clauses are tested and the answer says the proviso would take the client out. For FY 2022-23 and earlier the
    proviso was narrower. As the Finance Act 2017's s.20 inserted it (finance-act-2017-s20-section-44AB.txt, in force 1-4-2017 by
    that Act's s.1(2), read 25-12-2026): "this section shall not apply to the person, who declares profits and gains for the previous
    year in accordance with the provisions of sub-section (1) of section 44AD and his total sales, turnover or gross receipts, as the
    case may be, in business does not exceed two crore rupees in such previous year"; s.44ADA is not named. It stood for every year
    from FY 2019-20 to FY 2022-23 (POST-A-866, 27-12-2026): the Finance Act 2018, the Finance (No. 2) Act 2019 and the s.44AB
    amendments of 2020 and 2021 leave it alone, and none of the four texts then missing names s.44AB at all: the Bill that became the
    Finance Act 2019 (finance-bill-2019-interim.txt; the Act's own print is not held) and Acts 46 of 2019, 38 of 2020 and 34 of 2021.
    So a stated s.44AD(1) declaration up to two crore takes those years' business out, and a s.44ADA(1) one does not.

FROM TAX YEAR 2026-27 THE REPORT IS FORM NO. 26 AND A MISSED AUDIT IS A FEE (POST-A-732)
    Rule 47 of the Income-tax Rules 2026 (stored, read 25-12-2026) puts the report "in Part A of Form No. 26" for a person "required
    by or under any law other than the Act to get his accounts audited", in Part B for any other, with the particulars "in Part C
    and D of Form No. 26"; rule 6G of the 1962 Rules says the same of Form No. 3CA, Form No. 3CB and Form No. 3CD. `form_type` stays
    the stored key on both sides and `report_form_name` is what a person is shown. Section 446 of the 2025 Act as printed carried
    s.271B's penalty (the lesser of 0.5% and Rs 1,50,000); the Finance Act 2026 (in force 1-4-2026, its s.1(2)(a)) replaced that
    section with another subject (its s.101) and put the default in s.428(c) (its s.96) as a FEE: "a sum of ₹ 75000 for a delay up
    to one month for which such failure continues; and ... a sum of ₹ 150000 thereafter".

FY 2025-26 WAS READ FIRST (POST-A-628)
    §44AB as amended to 2026 was read on 12-12-2026 (IST) in
    docs/compliance/sources/income-tax/ita-1961-s44AB.txt: clause (a) "one crore
    rupees", its proviso substituting "ten crore rupees" where cash received and
    cash paid each do not exceed five per cent, and clause (b) "fifty lakh
    rupees" for a profession. Every figure below matches, so FY 2025-26 (the
    last previous year under the 1961 Act) is `verified=True`. The proviso's
    second limb deems a cheque or draft that is not account payee to be cash;
    the cash percentages are the caller's, so a caller must count those in.
    FY 2026-27 is taxed under the Income-tax Act 2025, whose audit section (63)
    was read on 17-12-2026 (POST-A-720, above).

    One reconciliation is worth stating because it is the easy mistake: the
    Finance Act 2023 raised §44ADA's PRESUMPTIVE receipts limit from 50 lakh
    to 75 lakh, which `presumptive.py` holds. It did NOT move §44AB(b)'s
    AUDIT threshold, which is a different section.
    `apps/web/lib/income-tax/taxAuditThresholds.ts` said otherwise in its own
    comment; this module is the authority and that file is deleted.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

CRORE_PAISE = 1_00_00_000_00
LAKH_PAISE = 1_00_000_00

#: The activity a §44AB test is run against. A client may carry on both, in
#: which case both clauses are tested separately and either can trigger it.
BUSINESS = "business"
PROFESSION = "profession"
NATURES = (BUSINESS, PROFESSION)


@dataclass(frozen=True)
class TaxAuditThresholds:
    """The §44AB figures for one financial year."""
    fy: str
    verified: bool
    #: §44AB(a) — sales, turnover or gross receipts of a BUSINESS.
    business_limit_paise: int
    #: The proviso to §44AB(a) — the same clause read with "ten crore rupees"
    #: where the cash test below is met on BOTH sides.
    business_enhanced_limit_paise: int
    #: §44AB(b) — gross receipts of a PROFESSION. No cash-based enhancement:
    #: the proviso sits on clause (a) and names clause (a)'s words.
    profession_limit_paise: int
    #: The proviso's ceiling, as a percentage of the respective aggregate.
    enhanced_limit_cash_percent: int
    #: Whether the second proviso to clause (a) holds that year: a cheque or draft that is not account payee is cash (from FY
    #: 2020-21, the Finance Act 2021's s.13).
    non_account_payee_is_cash: bool = True


_FY_2025_26 = TaxAuditThresholds(
    fy="2025-26",
    verified=True,
    business_limit_paise=1 * CRORE_PAISE,
    business_enhanced_limit_paise=10 * CRORE_PAISE,
    profession_limit_paise=50 * LAKH_PAISE,
    enhanced_limit_cash_percent=5,
)

# The Income-tax Act 2025's s.63(1) Table Sl. No. 1, read 17-12-2026: the same three figures (POST-A-720).
_FY_2026_27 = TaxAuditThresholds(**{**_FY_2025_26.__dict__, "fy": "2026-27", "verified": True})

# The Finance Act 2020's s.23 (in force 1-4-2020): the proviso's figure was five crore, and there was no cheque proviso yet.
_FY_2019_20 = TaxAuditThresholds(**{**_FY_2025_26.__dict__, "fy": "2019-20",
                                     "business_enhanced_limit_paise": 5 * CRORE_PAISE, "non_account_payee_is_cash": False})

THRESHOLDS_BY_FY: dict[str, TaxAuditThresholds] = {
    "2019-20": _FY_2019_20,
    # The Finance Act 2021's s.13 (in force 1-4-2021): ten crore, and the cheque proviso; unchanged to FY 2025-26.
    **{fy: TaxAuditThresholds(**{**_FY_2025_26.__dict__, "fy": fy})
       for fy in ("2020-21", "2021-22", "2022-23", "2023-24", "2024-25")},
    "2025-26": _FY_2025_26,
    "2026-27": _FY_2026_27,
}

#: The last year read against the Act's own text (the 2025 Act's s.63, 17-12-2026) — see the module docstring.
LATEST_VERIFIED_FY: Optional[str] = "2026-27"

#: The first year the substituted first proviso (the Finance Act 2023's s.15, w.e.f. 1-4-2024) takes a s.44AD(1) or s.44ADA(1)
#: declarer out of the section. Before it the proviso (the Finance Act 2017's s.20) named s.44AD(1) alone, up to the figure below.
PRESUMPTIVE_PROVISO_FROM_FY = "2023-24"
PROVISO_OF_2017_LIMIT_PAISE = 2 * CRORE_PAISE
#: The first year taxed under the Income-tax Act 2025, whose s.63(2) excludes a declaration as per s.58(2) or s.61(2).
ACT_2025_FROM_FY = "2026-27"

_FALLBACK_FY = "2025-26"


def thresholds_for(fy: Optional[str] = None) -> TaxAuditThresholds:
    """Thresholds for `fy`, falling back to the earliest seeded year.

    The fallback carries the same hazard every registry in this codebase
    carries and CLAUDE.md records: a year that is not held comes back with
    another year's figures and no warning. `answer()` states the FY it used
    and caveats an unheld year, so the warning travels with the answer rather
    than living only here.
    """
    from domain.income_tax.statutory_rates import current_fy
    fy = fy or current_fy()
    return THRESHOLDS_BY_FY.get(fy, THRESHOLDS_BY_FY[_FALLBACK_FY])


#: The limbs this module does not test, and what each would need. Emitted with
#: every answer, including a "not required" one — §44AB is not exhausted by
#: clauses (a) and (b), and an answer that reads as if it were is the one a CA
#: would rely on.
LIMBS_NOT_TESTED: tuple[str, ...] = (
    "§44AB(c) — profits claimed LOWER than the figure deemed by §44AE, §44BB "
    "or §44BBB. Needs the profit actually declared, which no turnover figure "
    "carries.",
    "§44AB(d) — profits claimed lower than §44ADA's deemed 50% AND total "
    "income above the basic exemption limit. Needs both figures.",
    "§44AB(e) — §44AD(4) applies (the scheme was opted out of within five "
    "years) AND total income is above the basic exemption limit. Needs the "
    "client's §44AD history.",
)


@dataclass(frozen=True)
class TaxAuditAnswer:
    """Whether §44AB requires an audit, and the whole reasoning."""
    financial_year: str
    #: Whether the clause tested requires an audit on the facts stated.
    required: bool
    #: The clause tested — "44AB(a)" or "44AB(b)".
    clause: str
    #: The figure the turnover was measured against, in paise.
    threshold_applied_paise: int
    #: Whether the proviso's higher figure was the one applied.
    enhanced_limit_applied: bool
    #: One sentence stating the decision and why.
    basis: str
    #: Everything the CA must still confirm before relying on the answer.
    caveats: tuple[str, ...]
    #: The limbs of §44AB this module does not reach.
    limbs_not_tested: tuple[str, ...]
    #: Which report form applies, where an audit is required.
    form_type: Optional[str]

    def to_dict(self) -> dict:
        return {
            "financial_year": self.financial_year,
            "required": self.required,
            "clause": self.clause,
            "threshold_applied_paise": self.threshold_applied_paise,
            "enhanced_limit_applied": self.enhanced_limit_applied,
            "basis": self.basis,
            "caveats": list(self.caveats),
            "limbs_not_tested": list(self.limbs_not_tested),
            "form_type": self.form_type,
            "form_name": report_form_name(self.form_type, self.financial_year),
        }


def report_form_name(form_type: Optional[str], financial_year: str) -> Optional[str]:
    """What the report is called for the year, for a person. Rule 6G of the Income-tax Rules 1962: Form No. 3CA where another law
    requires the accounts to be audited, Form No. 3CB otherwise, the particulars in Form No. 3CD. Rule 47 of the Income-tax Rules
    2026 (tax year 2026-27 on): Part A or Part B of Form No. 26, the particulars in Parts C and D. `form_type` is the stored key
    ("3CA-3CD" or "3CB-3CD") for every year."""
    if not form_type:
        return None
    other_law = form_type == "3CA-3CD"
    if str(financial_year) >= ACT_2025_FROM_FY:
        return f"Form No. 26, Part {'A' if other_law else 'B'} with Parts C and D"
    return f"Form {'3CA' if other_law else '3CB'} with Form 3CD"


def _missed_audit_consequence(fy: str) -> str:
    """What a missed audit costs, by the year's own Act: s.271B up to FY 2025-26, the fee of s.428(c) of the 2025 Act (as the
    Finance Act 2026 substituted it) from tax year 2026-27."""
    return "the fee under section 428 of the Income-tax Act 2025" if fy >= ACT_2025_FROM_FY else "§271B"


def _report_form_caveat(fy: str, is_company: bool) -> str:
    """Which report the answer names and when the other one applies (rule 6G of the 1962 Rules; rule 47 of the 2026 Rules)."""
    if fy >= ACT_2025_FROM_FY:
        if is_company:
            return ("A company's accounts are audited under Companies Act 2013 §139 with §143 in any event, so section 63(4) of the "
                    "Income-tax Act 2025 is satisfied by that audit plus the accountant's report: Part A of Form No. 26, with the "
                    "particulars in Parts C and D.")
        return ("Part B of Form No. 26 is for a person no other law requires to get the accounts audited. Where another law does, "
                "the report is Part A (rule 47 of the Income-tax Rules 2026).")
    if is_company:
        return ("A company's accounts are audited under Companies Act 2013 §139 "
                "with §143 in any event, so §44AB is satisfied by that audit "
                "plus the further report — Form 3CA with 3CD.")
    return ("Form 3CB with 3CD is for a person no other law requires to get the accounts audited. Where another law does, the "
            "report is Form 3CA with 3CD (rule 6G of the Income-tax Rules 1962).")


def _within_cash_ceiling(cash_paise: int, total_paise: int, percent: int) -> bool:
    """Whether `cash_paise` is within `percent` of `total_paise`.

    Cross-multiplied rather than divided, for the reason presumptive.py gives:
    a turnover of 10,00,00,000 with exactly 50,00,000 in cash is 5.000% and
    must qualify, and a percentage computed by division can round it out.
    """
    if total_paise <= 0:
        return True
    return cash_paise * 100 <= total_paise * percent


def _rupees(paise: int) -> str:
    """Whole rupees, Indian-grouped, for a sentence a CA reads."""
    from domain.money_sentence import rupee_whole_text
    return rupee_whole_text(paise)


#: The presumptive regimes the audit section reaches when profits are claimed below the deemed figure, by the 1961 Act's section
#: (the 2025 Act's place in brackets): 44AD (s.58(2) Table Sl. 1), 44ADA (Sl. 3), 44AE (Sl. 2), 44BB (s.61(2) Table Sl. 5), 44BBB
#: (Sl. 4). Read 18-12-2026 (IST) from the stored texts (POST-A-611).
PRESUMPTIVE_REGIMES = ("44AD", "44ADA", "44AE", "44BB", "44BBB")
_ACT_2025_FROM_FY = "2026-27"

#: The one point the 2025 Act's text leaves open here, shown and not decided.
GOODS_CARRIAGE_OPEN = (
    "For a goods carriage business under section 58(2) Table Sl. No. 2 of the Income-tax Act 2025, the text pulls two ways: "
    "section 58(3) requires an assessee in column C of that Table who claims lower profits and whose total income exceeds the "
    "maximum amount not chargeable to tax to \"get the accounts audited ... as required under section 63\", while section 58(10) "
    "says \"The provisions of sections 62 and 63 shall not apply in so far as they relate to the business referred to in "
    "sub-section (2)(Table: Sl. No. 2)\". Which governs is not settled by the text, so whether this limb requires an audit is "
    "not decided here: it is the CA's.")


@dataclass(frozen=True)
class PresumptiveLimb:
    """The audit section's presumptive-income limb for one regime: `required` True, False, or None where a fact is not stated or
    the text leaves the point open (`open_point`); `missing` names the facts not stated."""
    clause: str
    required: Optional[bool]
    basis: str
    missing: tuple[str, ...] = ()
    open_point: Optional[str] = None


def presumptive_limb(*, financial_year: str, regime: str, claims_lower: Optional[bool] = None,
                     income_exceeds_exemption: Optional[bool] = None,
                     opted_out_within_five_years: Optional[bool] = None) -> PresumptiveLimb:
    """Whether the audit section reaches a person under a presumptive regime who does not declare the deemed figure (POST-A-611).

    1961 Act (FY 2025-26 and earlier), s.44AB: (c) a business deemed under s.44AE, s.44BB or s.44BBB that "has claimed his income
    to be lower than the profits or gains so deemed"; (d) a profession deemed under s.44ADA that claimed lower "and his income
    exceeds the maximum amount which is not chargeable to income-tax"; (e) a business where "the provisions of sub-section (4)
    of section 44AD are applicable in his case" (the scheme left within five years) and the income exceeds that amount.
    2025 Act (FY 2026-27 on): s.58(3) for s.58(2)'s Table (claimed lower and total income above the exemption), s.58(8) for the
    scheme left within five years (s.58(7)) with income above the exemption, and s.63(1) Table Sl. No. 2 for s.61(2) Table Sl. Nos.
    4 and 5 (claimed lower, with no income condition); the goods carriage row is open (GOODS_CARRIAGE_OPEN).

    `claims_lower` is whether profits are claimed below the deemed figure; `income_exceeds_exemption` whether total income exceeds
    the maximum amount not chargeable to tax; `opted_out_within_five_years` whether s.44AD(4) (s.58(7)) applies. Each is the CA's
    statement: the product holds none of them."""
    r = (regime or "").strip().upper()
    if r not in PRESUMPTIVE_REGIMES:
        raise ValueError(f"regime must be one of {PRESUMPTIVE_REGIMES}; got {regime!r}.")
    new_act = str(financial_year) >= _ACT_2025_FROM_FY
    facts = dict(claims_lower=claims_lower, income_exceeds_exemption=income_exceeds_exemption,
                 opted_out_within_five_years=opted_out_within_five_years)
    return _limb_2025(r, **facts) if new_act else _limb_1961(r, **facts)


def _not_stated(new_act: bool, **facts) -> tuple[str, ...]:
    """The facts a limb needs that were not stated, in words."""
    names = {"claims_lower": "whether profits are claimed below the deemed figure",
             "income_exceeds_exemption": "whether total income exceeds the maximum amount not chargeable to tax",
             "opted_out_within_five_years": ("whether the scheme was left within five years (s.58(7))" if new_act
                                             else "whether s.44AD(4) applies (the scheme left within five years)")}
    return tuple(names[k] for k, v in facts.items() if v is None)


def _limb_1961(r: str, *, claims_lower, income_exceeds_exemption, opted_out_within_five_years) -> PresumptiveLimb:
    """s.44AB(c), (d) and (e) of the 1961 Act."""
    if r in ("44AE", "44BB", "44BBB"):
        missing = _not_stated(False, claims_lower=claims_lower)
        if missing:
            return PresumptiveLimb("44AB(c)", None, f"§44AB(c) reaches a business deemed under §{r} that claims lower profits.", missing)
        return PresumptiveLimb("44AB(c)", bool(claims_lower),
                               f"§44AB(c): profits are {'claimed lower than' if claims_lower else 'not claimed below'} the figure "
                               f"§{r} deems" + (", so the accounts are required to be audited." if claims_lower else "."))
    if r == "44ADA":
        if claims_lower is False or income_exceeds_exemption is False:
            return PresumptiveLimb("44AB(d)", False, "§44AB(d) needs both lower profits claimed under §44ADA and income above the "
                                                     "maximum amount not chargeable to tax; one of them is stated as not so.")
        missing = _not_stated(False, claims_lower=claims_lower, income_exceeds_exemption=income_exceeds_exemption)
        if missing:
            return PresumptiveLimb("44AB(d)", None, "§44AB(d) reaches a profession deemed under §44ADA that claims lower profits "
                                                    "with income above the maximum amount not chargeable to tax.", missing)
        return PresumptiveLimb("44AB(d)", True, "§44AB(d): lower profits are claimed under §44ADA and income exceeds the maximum "
                                                "amount not chargeable to tax, so the accounts are required to be audited.")
    if opted_out_within_five_years is False or income_exceeds_exemption is False:
        return PresumptiveLimb("44AB(e)", False, "§44AB(e) needs §44AD(4) to apply and income above the maximum amount not "
                                                 "chargeable to tax; one of them is stated as not so.")
    missing = _not_stated(False, opted_out_within_five_years=opted_out_within_five_years,
                          income_exceeds_exemption=income_exceeds_exemption)
    if missing:
        return PresumptiveLimb("44AB(e)", None, "§44AB(e) reaches a business to which §44AD(4) applies, with income above the "
                                                "maximum amount not chargeable to tax.", missing)
    return PresumptiveLimb("44AB(e)", True, "§44AB(e): §44AD(4) applies and income exceeds the maximum amount not chargeable to "
                                            "tax, so the accounts are required to be audited.")


def _both(a: Optional[bool], b: Optional[bool]) -> Optional[bool]:
    """Both facts true (True), either stated false (False), otherwise not known (None)."""
    if a is False or b is False:
        return False
    return None if (a is None or b is None) else True


def _limb_2025(r: str, *, claims_lower, income_exceeds_exemption, opted_out_within_five_years) -> PresumptiveLimb:
    """ss.58(3), 58(8) and 63(1) Table Sl. No. 2 of the Income-tax Act 2025."""
    if r in ("44BB", "44BBB"):
        row = "Sl. No. 5" if r == "44BB" else "Sl. No. 4"
        missing = _not_stated(True, claims_lower=claims_lower)
        if missing:
            return PresumptiveLimb("63(1) Table Sl. No. 2", None, f"Section 63(1) Table Sl. No. 2 reaches a business under section "
                                                                  f"61(2) Table {row} that claims lower profits.", missing)
        return PresumptiveLimb("63(1) Table Sl. No. 2", bool(claims_lower),
                               f"Section 63(1) Table Sl. No. 2: profits under section 61(2) Table {row} are "
                               f"{'claimed lower than' if claims_lower else 'not claimed below'} the deemed figure"
                               + (", so the accounts are required to be audited." if claims_lower else "."))
    row = {"44AD": "Sl. No. 1", "44AE": "Sl. No. 2", "44ADA": "Sl. No. 3"}[r]
    lower_and_above = _both(claims_lower, income_exceeds_exemption)
    opted = _both(opted_out_within_five_years, income_exceeds_exemption) if r == "44AD" else False
    if r == "44AE" and lower_and_above:
        return PresumptiveLimb("58(3)", None, "Section 58(3) and section 58(10) of the Income-tax Act 2025 disagree for a goods "
                                              "carriage business.", (), GOODS_CARRIAGE_OPEN)
    if lower_and_above or opted:
        which = "58(3)" if lower_and_above else "58(8)"
        return PresumptiveLimb(which, True, f"Section {which} of the Income-tax Act 2025 requires the accounts of a business under "
                                            f"section 58(2) Table {row} to be audited under section 63: "
                                            + ("lower profits are claimed and total income exceeds the maximum amount not "
                                               "chargeable to tax." if lower_and_above else
                                               "the scheme was left within five years (section 58(7)) and total income exceeds the "
                                               "maximum amount not chargeable to tax."))
    if lower_and_above is False and opted is False:
        return PresumptiveLimb("58(3)", False, f"Section 58(3) needs lower profits claimed under section 58(2) Table {row} and total "
                                               "income above the maximum amount not chargeable to tax"
                                               + (", and section 58(8) the scheme left within five years with such income"
                                                  if r == "44AD" else "")
                                               + "; the facts stated do not meet them.")
    facts = dict(claims_lower=claims_lower, income_exceeds_exemption=income_exceeds_exemption)
    if r == "44AD":
        facts["opted_out_within_five_years"] = opted_out_within_five_years
    return PresumptiveLimb("58(3)", None, f"Section 58(3) (and, for Sl. No. 1, section 58(8)) of the Income-tax Act 2025 reaches a "
                                          f"business under section 58(2) Table {row} on facts not all stated.",
                           _not_stated(True, **facts))


def answer(
    *,
    nature: str,
    turnover_paise: int,
    financial_year: Optional[str] = None,
    cash_receipts_paise: Optional[int] = None,
    cash_payments_paise: Optional[int] = None,
    total_payments_paise: Optional[int] = None,
    is_company: bool = False,
    declares_presumptive: Optional[bool] = None,
    presumptive_regime: Optional[str] = None,
    claims_lower: Optional[bool] = None,
    income_exceeds_exemption: Optional[bool] = None,
    opted_out_within_five_years: Optional[bool] = None,
) -> TaxAuditAnswer:
    """Decide §44AB(a) or (b) on the facts stated, and (c), (d) or (e) (the 2025 Act's s.58(3), (8) and s.63(1) Table Sl. No. 2)
    where `presumptive_regime` names the regime the person is under (`presumptive_limb`, POST-A-611).

    `nature` is the ACTIVITY — "business" or "profession" — and is required.
    It is never inferred from `turnover_paise`; inferring it is the defect
    this module replaces.

    The proviso to §44AB(a) needs FOUR figures, not two: cash receipts against
    total receipts, and cash payments against total payments. `turnover_paise`
    serves as the receipts denominator (the clause's own words are "amounts
    received including amount received for sales, turnover or gross
    receipts"), but the payments side has its own denominator and there is no
    way to derive it from turnover. Where `total_payments_paise` is absent the
    proviso is NOT applied and the answer says so.

    `declares_presumptive` is whether the client declares its profits on the presumptive basis: under s.44AD(1) or s.44ADA(1) up
    to FY 2025-26, as per s.58(2) or s.61(2) of the 2025 Act from FY 2026-27. True, False or None (not stated); see the module
    docstring for what each does, and `_presumptive_exclusion` for when a stated declaration is not one the facts allow.
    """
    n = (nature or "").strip().lower()
    if n not in NATURES:
        raise ValueError(
            f"nature must be one of {NATURES}; got {nature!r}. §44AB(a) and (b) "
            f"are different clauses and which applies is a fact about the "
            f"client, not about the turnover."
        )
    if turnover_paise < 0:
        raise ValueError("turnover_paise cannot be negative")

    _refuse_contradictory_facts(declares_presumptive, claims_lower)
    t = thresholds_for(financial_year)
    caveats: list[str] = _year_caveats(t, financial_year)

    excluded = _presumptive_exclusion(n, turnover_paise, t.fy, declares_presumptive, cash_receipts_paise, is_company, caveats)
    if excluded is not None:
        return TaxAuditAnswer(
            financial_year=t.fy, required=False, clause=excluded[0], threshold_applied_paise=0, enhanced_limit_applied=False,
            basis=excluded[1], caveats=tuple(caveats), limbs_not_tested=(), form_type=None)

    if n == PROFESSION:
        clause = "44AB(b)"
        limit = t.profession_limit_paise
        enhanced = False
        caveats.append(
            "§44AB(b) has no cash-based higher limit. The 75 lakh figure that "
            "appears alongside it is §44ADA's PRESUMPTIVE receipts limit "
            "(Finance Act 2023), which is a different section and does not "
            "move the audit threshold; a person who declares under §44ADA(1) "
            "is outside the audit section altogether from FY 2023-24 (its first "
            "proviso), which this answer takes separately."
        )
    else:
        clause = "44AB(a)"
        limit = t.business_limit_paise
        enhanced = False
        # Only worth testing the proviso where the base limit is exceeded;
        # below it the clause does not charge either way, and a caveat about
        # a limb that changes nothing is noise on the answer.
        if turnover_paise > t.business_limit_paise:
            missing = []
            if cash_receipts_paise is None:
                missing.append("cash receipts")
            if cash_payments_paise is None:
                missing.append("cash payments")
            if total_payments_paise is None:
                missing.append("total payments")
            if cash_receipts_paise is None or cash_payments_paise is None or total_payments_paise is None:
                caveats.append(
                    f"The proviso to §44AB(a) reads the clause as "
                    f"{_rupees(t.business_enhanced_limit_paise)} where cash "
                    f"receipts AND cash payments are each within "
                    f"{t.enhanced_limit_cash_percent}% of their own aggregate. "
                    f"It was NOT applied: {', '.join(missing)} not stated. The "
                    f"base figure is the safe direction — assuming the cash "
                    f"test is met is what produces a missed audit and {_missed_audit_consequence(t.fy)}."
                )
            else:
                receipts_ok = _within_cash_ceiling(
                    int(cash_receipts_paise), turnover_paise,
                    t.enhanced_limit_cash_percent)
                payments_ok = _within_cash_ceiling(
                    int(cash_payments_paise), int(total_payments_paise),
                    t.enhanced_limit_cash_percent)
                if receipts_ok and payments_ok:
                    limit = t.business_enhanced_limit_paise
                    enhanced = True
                    caveats.append(
                        f"The proviso to §44AB(a) was applied: cash receipts and "
                        f"cash payments are each within "
                        f"{t.enhanced_limit_cash_percent}% of their own "
                        f"aggregate, so the clause reads "
                        f"{_rupees(t.business_enhanced_limit_paise)}."
                        + (" A payment or receipt by a cheque or bank draft that is NOT account payee counts as cash for this "
                           "test — confirm both figures were computed on that basis." if t.non_account_payee_is_cash else "")
                    )
                else:
                    failed = []
                    if not receipts_ok:
                        failed.append("cash receipts")
                    if not payments_ok:
                        failed.append("cash payments")
                    caveats.append(
                        f"The proviso to §44AB(a) does not apply: "
                        f"{' and '.join(failed)} exceed "
                        f"{t.enhanced_limit_cash_percent}% of the respective "
                        f"aggregate, so the clause keeps its "
                        f"{_rupees(t.business_limit_paise)} figure. The test is "
                        f"conjunctive — both sides must be within the ceiling."
                    )

    # §44AB charges where the figure EXCEEDS the limit, not where it reaches
    # it: "exceed one crore rupees". A turnover of exactly the limit is out.
    required = turnover_paise > limit
    label = "gross receipts" if n == PROFESSION else "sales, turnover or gross receipts"
    open_question = _presumptive_question_open(t.fy, declares_presumptive, n, turnover_paise) if required else None
    if open_question:
        caveats.insert(0, open_question)

    if required:
        basis = (
            f"§{clause} — {label} of {_rupees(turnover_paise)} exceed "
            f"{_rupees(limit)}"
            + (" (the proviso's higher figure)" if enhanced else "")
            + f" for FY {t.fy}, so the accounts are required to be audited."
        )
        # The proviso to §44AB: where the accounts are already required to be
        # audited under any other law, that audit plus a FURTHER report by an
        # accountant is sufficient compliance. The further report is Form 3CA;
        # a person audited under no other law files 3CB. 3CD is the statement
        # of particulars either way.
        form_type = "3CA-3CD" if is_company else "3CB-3CD"
        caveats.append(_report_form_caveat(t.fy, is_company))
    else:
        basis = (
            f"§{clause} — {label} of {_rupees(turnover_paise)} do not exceed "
            f"{_rupees(limit)}"
            + (" (the proviso's higher figure)" if enhanced else "")
            + f" for FY {t.fy}, so this clause does not require an audit."
        )
        form_type = None

    limb = (presumptive_limb(financial_year=t.fy, regime=presumptive_regime, claims_lower=claims_lower,
                             income_exceeds_exemption=income_exceeds_exemption,
                             opted_out_within_five_years=opted_out_within_five_years) if presumptive_regime else None)
    required, clause, basis, form_type, limbs_not_tested = _with_the_presumptive_limb(
        limb, t.fy, is_company, caveats, required, clause, basis, form_type)
    return TaxAuditAnswer(
        financial_year=t.fy,
        required=required,
        clause=clause,
        threshold_applied_paise=limit,
        enhanced_limit_applied=enhanced,
        basis=basis,
        caveats=tuple(caveats),
        limbs_not_tested=limbs_not_tested,
        form_type=form_type,
    )


def _refuse_contradictory_facts(declares_presumptive: Optional[bool], claims_lower: Optional[bool]) -> None:
    if declares_presumptive is True and claims_lower is True:
        raise ValueError("The facts disagree: profits cannot be both declared at the deemed figure and claimed lower than it.")


def _with_the_presumptive_limb(limb: Optional[PresumptiveLimb], fy: str, is_company: bool, caveats: list[str], required: bool, clause: str,
                               basis: str, form_type: Optional[str]) -> tuple[bool, str, str, Optional[str], tuple[str, ...]]:
    """Fold the presumptive limb (POST-A-611) into a turnover answer: it requires an audit the turnover limbs did not, its open
    point leads the caveats, and only its own facts not stated are left untested. With no regime named the turnover answer
    stands and the three limbs are listed as not tested, as before."""
    if limb is None:
        return required, clause, basis, form_type, LIMBS_NOT_TESTED
    untested = tuple(f"§{limb.clause}: not stated — {m}." for m in limb.missing)
    if limb.open_point:
        caveats.insert(0, limb.open_point)
    if limb.required and not required:
        caveats.append(_report_form_caveat(fy, is_company))
        return True, limb.clause, limb.basis + f" (FY {fy})", ("3CA-3CD" if is_company else "3CB-3CD"), untested
    if limb.required is not None:
        caveats.append(limb.basis)
    return required, clause, basis, form_type, untested


def _year_caveats(t: TaxAuditThresholds, financial_year: Optional[str]) -> list[str]:
    """What the answer must say about the year's figures themselves: unread, or another year's used in its place."""
    caveats: list[str] = []
    if not t.verified:
        caveats.append(
            f"The FY {t.fy} §44AB figures in this product have not been confirmed "
            f"against that year's Finance Act. Confirm the limits before relying "
            f"on a borderline answer."
        )
    if financial_year and financial_year not in THRESHOLDS_BY_FY:
        caveats.append(
            f"No §44AB figures are held for FY {financial_year}; FY {t.fy}'s were "
            f"used. Add the year before filing on it."
        )
    return caveats


def _presumptive_exclusion(nature: str, turnover_paise: int, fy: str, declares: Optional[bool], cash_receipts_paise: Optional[int],
                           is_company: bool, caveats: list[str]) -> Optional[tuple[str, str]]:
    """(the provision, the sentence) where a presumptive declaration takes the client out of the audit, else None, adding to
    `caveats` whatever the CA must still know (POST-A-720).

    From FY 2023-24 the first proviso to s.44AB (the Finance Act 2023's s.15) says the section "shall not apply" to a person who
    declares under s.44AD(1) or s.44ADA(1), and from FY 2026-27 s.63(2) of the 2025 Act says it of a declaration as per s.58(2)
    or s.61(2). A stated declaration is believed only where it is one the law allows: s.44AD and s.44ADA reach an individual, a
    HUF or a partnership firm and never a company, and only up to their receipts limits (s.44AD two crore, three crore where cash
    receipts are within 5%; s.44ADA fifty lakh, seventy-five lakh likewise, the Finance Act 2023's ss.16 and 17, from FY 2023-24,
    held in `presumptive`). Where it is not, the clauses are tested as usual and the answer says why."""
    if declares is not True:
        return None   # the question still open is said beside a "required" answer only (`_presumptive_question_open`)
    if fy < PRESUMPTIVE_PROVISO_FROM_FY:
        return _exclusion_of_2017(nature, turnover_paise, fy, is_company, caveats)
    act_2025 = fy >= ACT_2025_FROM_FY
    provision = "s.63(2) of the Income-tax Act 2025" if act_2025 else "the first proviso to §44AB"
    scheme = "as per s.58(2) or s.61(2) of the 2025 Act" if act_2025 else "under §44AD(1) or §44ADA(1)"
    if is_company:
        caveats.append(
            f"A presumptive declaration {scheme} was stated, but those schemes do not reach a company, so {provision} does not "
            f"apply and the clauses are tested as usual.")
        return None
    if act_2025:
        # s.58(2) has rows with no receipts limit (goods carriages) and s.61(2) is for non-residents, so the declaration is not
        # tested against a figure here; the CA is told which rows carry one.
        caveats.append(
            "s.58(2) reaches a business only up to ₹2,00,00,000 of turnover (₹3,00,00,000 where cash receipts are within 5%) "
            "and a specified profession up to ₹50,00,000 (₹75,00,000 likewise), in its Table's Sl. No. 1 and 3; confirm the "
            "declaration is one the client's turnover allows.")
        return ("63(2)", f"s.63(2) of the Income-tax Act 2025 — the client declares its profits as per s.58(2) or s.61(2), so the "
                         f"tax audit section does not apply for FY {fy}.")
    from domain.income_tax import presumptive
    lim = presumptive.limits_for(fy)
    # A year the presumptive module does not hold is answered with another year's limits; the answer says so (POST-A-732, P2-5).
    year_gap = presumptive.limits_gap(fy)
    if year_gap:
        caveats.append(year_gap)
    section = "44ADA(1)" if nature == PROFESSION else "44AD(1)"
    base = lim.s44ada_receipts_limit_paise if nature == PROFESSION else lim.s44ad_turnover_limit_paise
    higher = lim.s44ada_enhanced_receipts_limit_paise if nature == PROFESSION else lim.s44ad_enhanced_turnover_limit_paise
    if higher is None:
        higher = base   # one limit, whatever the cash: `_exclusion_of_2017` answers the years this is true of
    if turnover_paise > higher:
        caveats.append(
            f"A declaration under §{section} was stated, but §{section[:-3]} does not reach receipts above {_rupees(higher)}, so "
            f"it cannot be made at {_rupees(turnover_paise)} and the first proviso to §44AB does not apply. The clauses are "
            f"tested as usual.")
        return None
    if turnover_paise > base:
        within = (cash_receipts_paise is not None
                  and _within_cash_ceiling(int(cash_receipts_paise), turnover_paise, lim.enhanced_limit_cash_receipts_percent))
        if not within:
            # Not stated is treated as not within, the safe direction this module takes for the s.44AB(a) proviso: assuming the
            # cash test is met is what produces a missed audit.
            caveats.append(
                f"§{section[:-3]} reaches receipts above {_rupees(base)} (up to {_rupees(higher)}) only where cash receipts are "
                f"within {lim.enhanced_limit_cash_receipts_percent}% of them"
                + (", and the cash receipts stated are not, so the first proviso to §44AB does not apply."
                   if cash_receipts_paise is not None
                   else "; the cash receipts are not stated, so the first proviso to §44AB was not applied. State them: if "
                        "they are within the limit, the audit section does not apply.")
                + " The clauses are tested as usual.")
            return None
    return ("44AB first proviso", f"The first proviso to §44AB — the client declares its profits under §{section}, so the "
                                   f"tax audit section does not apply for FY {fy}.")


def _exclusion_of_2017(nature: str, turnover_paise: int, fy: str, is_company: bool, caveats: list[str]) -> Optional[tuple[str, str]]:
    """The first proviso as the Finance Act 2017's s.20 wrote it, for FY 2022-23 and earlier: a declaration under s.44AD(1) with turnover up to two
    crore rupees, and no other (POST-A-866)."""
    why_not = ("those schemes do not reach a company" if is_company
               else f"for FY {fy} the first proviso to §44AB named §44AD(1) alone, not §44ADA" if nature == PROFESSION
               else f"for FY {fy} the first proviso to §44AB stopped at turnover of {_rupees(PROVISO_OF_2017_LIMIT_PAISE)}"
               if turnover_paise > PROVISO_OF_2017_LIMIT_PAISE else None)
    if why_not:
        caveats.append(f"A presumptive declaration was stated, but {why_not}, so it does not take the client out of the audit and the clauses are "
                       "tested as usual.")
        return None
    return ("44AB first proviso", "The first proviso to §44AB, as the Finance Act 2017 inserted it — the client declares its profits under §44AD(1) and "
                                  f"its turnover is within {_rupees(PROVISO_OF_2017_LIMIT_PAISE)}, so the tax audit section does not apply for FY {fy}.")


def _presumptive_question_open(fy: str, declares: Optional[bool], nature: str, turnover_paise: int) -> Optional[str]:
    """What a "required" answer must still say about a presumptive declaration, or None (POST-A-720). Said only beside an answer
    that requires an audit, because that is the answer the declaration would change."""
    if declares is not None:
        return None
    if fy < PRESUMPTIVE_PROVISO_FROM_FY:
        if nature == PROFESSION or turnover_paise > PROVISO_OF_2017_LIMIT_PAISE:
            return None                                     # the proviso of those years reaches neither, so the answer turns on nothing here
        return ("Whether the client declares its profits under §44AD(1) is not stated. If it does, the first proviso to §44AB says the audit "
                "section does not apply at all; say whether it does.")
    act_2025 = fy >= ACT_2025_FROM_FY
    scheme = "as per s.58(2) or s.61(2) of the 2025 Act" if act_2025 else "under §44AD(1) or §44ADA(1)"
    provision = "s.63(2) of the Income-tax Act 2025" if act_2025 else "the first proviso to §44AB"
    return (f"Whether the client declares its profits {scheme} is not stated. If it does, {provision} says the audit section "
            f"does not apply at all; say whether it does.")
