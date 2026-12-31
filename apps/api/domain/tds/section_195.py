"""
Resolving what to withhold on a payment to a non-resident — IT Act s.195.

THE ORDER OF THE QUESTIONS IS THE WHOLE THING

    1. IS IT CHARGEABLE AT ALL? s.195 reaches "any sum chargeable under the
       provisions of this Act", and GE India Technology Centre (P) Ltd v. CIT
       (2010) 327 ITR 456 held those words govern. An ordinary import, or a
       service that is not fees for technical services, is business profits of
       the non-resident and is not chargeable in India without a permanent
       establishment. The answer there is NIL, and 20% would take a fifth of a
       supplier's invoice for tax nobody owes.

    2. WHAT IS ITS NATURE? The Act rate keys on royalty / FTS / interest /
       capital gains / other sums, NOT on the kind of work — which is exactly
       where s.194C and s.194J key, and why routing a foreign payment through
       them was the original bug. Nothing here infers the nature from a bill
       line; a human records it.

    3. IS THERE A TREATY, AND IS IT BETTER? s.90(2) gives the assessee the more
       beneficial of the Act and the agreement, conditional on a Tax Residency
       Certificate under s.90(4) and, in practice, Form 10F and a no-PE
       declaration. The treaty position is read off the agreement by the CA and
       recorded per (country, nature) in dtaa_treaty_rates (migration 310);
       this module only compares two numbers.

       A treaty with NO ARTICLE for the nature is an answer, not a missing rate:
       the income is Article 7 business profits and not taxable here without a
       PE. It therefore lands back on question 1 and needs the same evidence.

    4. IS THERE A PAN? s.206AA floors the rate at 20% without one — but
       s.206AA(7) with Rule 37BC lifts that floor for a non-resident's
       interest, royalty, FTS and capital gains where six particulars are held.
       A resident gets no such relief.

    5. SURCHARGE AND CESS. Resident TDS under the 194 series is deducted at the
       bare section rate. s.195 is deducted at the rates IN FORCE, which
       include surcharge under Part II of the First Schedule and the 4% health
       and education cess. Omitting them under-deducts on every foreign
       payment, and under-deduction disallows the WHOLE expenditure under
       s.40(a)(i). The s.206AA floor is the exception: its 20% is a final rate
       with neither added (POST-A-726 (2), ITAT rulings named at step 4).

    6. ...BUT NOT ON A TREATY RATE, AND THE COMPARISON IS OF TOTALS. A DTAA
       rate is a CEILING on the tax, so surcharge and cess sit inside it rather
       than on top of it. Two things follow, and both must hold together or the
       defect merely moves: s.90(2) picks the lower FINISHED TOTAL rather than
       the lower headline rate, and a treaty-basis resolution carries no
       surcharge and no cess. Owner decision of 2026-09-09.

WHERE IT REFUSES, AND WHY REFUSING IS THE SAFE DIRECTION

    A refusal stops a bill and makes a human decide. A wrong number is
    withheld, paid to the Government, reported on 27Q and discovered by the
    supplier. So this refuses on:

      * no nature recorded — there is no rate without one;
      * business profits claimed with no no-PE declaration held — the nil is
        the biggest claim in the module and needs its evidence;
      * a TRC on file but no treaty rate recorded — falling back to the Act
        rate here would over-deduct in precisely the case where somebody has
        already established that a treaty applies.

    It does NOT refuse for a missing TRC. No TRC means no treaty relief
    (s.90(4)), which is a complete answer: the Act rate applies.

Integer basis points and integer paise throughout. Never float.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from domain.tds.section_195_rates import (
    NATURE_BUSINESS_PROFITS_NO_PE, NATURE_INTEREST_194LC, NATURE_LTCG_112, NATURE_LTCG_112A, NATURE_STCG_111A, PAYEE_AOP_BOI, PAYEE_CLASS_LABELS,
    PAYEE_FIRM_LLP, PAYEE_FOREIGN_COMPANY, PAYEE_INDIVIDUAL_HUF, PAYEE_UNKNOWN,
    RULE_37BC_NATURES, FY195Rates, rates_are_verified, rates_for,
)

# Refusal codes, so a caller can branch without matching on prose.
REFUSED_NO_NATURE = "section_195_nature_not_recorded"
REFUSED_NO_PE_DECLARATION = "section_195_no_pe_declaration_missing"
REFUSED_TREATY_RATE_UNKNOWN = "section_195_treaty_rate_not_recorded"
REFUSED_TREATY_RATE_NOT_CHOSEN = "section_195_treaty_rate_not_chosen"
REFUSED_UNKNOWN_NATURE = "section_195_nature_not_priced"
REFUSED_NATURE_HAS_TWO_RATES = "section_195_nature_has_two_rates"
REFUSED_PAYEE_CLASS_UNKNOWN = "section_195_payee_class_not_established"


@dataclass(frozen=True)
class Section195Resolution:
    """What to withhold, or why nothing could be resolved.

    `applies` False with `refusal` set means STOP — not "deduct nothing".
    Nil withholding is `applies` True with tds_paise 0, which is what a
    chargeability answer looks like and is a different fact from a refusal.
    """
    applies: bool
    tds_paise: int = 0
    # The three components, kept apart because 27Q reports them apart and a CA
    # reconciling a challan needs to see which moved.
    base_tax_paise: int = 0
    surcharge_paise: int = 0
    cess_paise: int = 0
    # bps of the BASE rate actually used, before surcharge and cess.
    rate_bps: int = 0
    effective_rate_bps: int = 0     # base + surcharge + cess, for display
    nature: Optional[str] = None
    basis: str = ""                 # "act" | "treaty" | "not_chargeable" | "206aa_floor"
    citation: str = ""
    refusal: Optional[str] = None
    refusal_detail: str = ""
    fy: str = ""
    rates_verified: bool = False


def _payee_class_refusal(rates: FY195Rates, payee_class: str) -> Optional[str]:
    """Why this payee's surcharge cannot be worked out, or None.

    A REFUSAL rather than a fallback, and the direction matters. Falling back
    to the non-corporate ladder would over-deduct on a foreign company; falling
    back to the foreign-company ladder is what the boolean did, and it
    UNDER-deducts on everyone else — which disallows the whole expenditure
    under s.40(a)(i). There is no safe default, so there is no default.
    """
    if payee_class in rates.surcharge_by_class:
        return None

    held = ", ".join(PAYEE_CLASS_LABELS.get(c, c)
                     for c in sorted(rates.surcharge_by_class))
    if payee_class == PAYEE_UNKNOWN:
        return (
            "This vendor's payee class has not been established, and section "
            "195 needs it: Part II of the First Schedule gives a different "
            "surcharge ladder to each — a foreign company's tops at 5%, an "
            "individual's at 37%. It cannot be read off the PAN here, because "
            "a foreign supplier commonly has no Indian PAN at all. Record the "
            "payee class on the vendor. This software currently holds the "
            f"ladder for: {held}.")
    label = PAYEE_CLASS_LABELS.get(payee_class, payee_class)
    return (
        f"This vendor is recorded as '{label}', and this software does not "
        f"hold Part II of the First Schedule's surcharge ladder for that "
        f"class, so it cannot work out the withholding. It holds: {held}. "
        f"Read the ladder for {label.lower()} off the Finance Act for the year "
        f"you are withholding in and deduct under section 195 outside this "
        f"bill, or record the class the payee actually falls in.")


def payee_class_from_pan(pan: Optional[str]) -> str:
    """The payee's Part II class, as far as an Indian PAN can say.

    ONLY THE LETTERS THIS REPOSITORY ALREADY ASSERTS — domain/tds/tds_computer
    .py's is_company_pan names P, H, C, F, A, T and no others. Everything else,
    and a missing PAN, is "unknown", which is a REFUSAL and not a default.

    That last part is the fix. is_company_pan returns True for a missing PAN
    and calls it "the conservative higher rate", which is true for the resident
    s.194 series (1% vs 2%) and FALSE here: on the Part II surcharge the
    conservative ladder is the non-corporate one, topping at 37%, and a missing
    PAN was landing in the foreign-company ladder that tops at 5%. A foreign
    supplier commonly has no Indian PAN at all — that is why s.206AA(7) and
    Rule 37BC exist — so this was the ordinary case, under-deducting, which is
    the s.40(a)(i) direction.

    T (trust) and J (artificial juridical person) are deliberately NOT mapped:
    which Part II ladder they take is not established here, and guessing is the
    thing this function exists to stop.
    """
    code = (pan or "").strip().upper()
    if len(code) != 10:
        return PAYEE_UNKNOWN
    return {
        "P": PAYEE_INDIVIDUAL_HUF,
        "H": PAYEE_INDIVIDUAL_HUF,
        "C": PAYEE_FOREIGN_COMPANY,
        "F": PAYEE_FIRM_LLP,
        "A": PAYEE_AOP_BOI,
        "B": PAYEE_AOP_BOI,
    }.get(code[3], PAYEE_UNKNOWN)


def _surcharge_percent(rates: FY195Rates, amount_paise: int, payee_class: str,
                       nature: str) -> int:
    """Part II First Schedule surcharge for this payee class and amount.

    Picking the wrong ladder is a large error: a foreign company's top band is
    5%, an individual's is 37%. The caller has already refused a class this
    table does not hold — see _payee_class_refusal — so a missing key here is a
    programming error rather than a data gap, and KeyError is the right noise.
    """
    bands = rates.surcharge_by_class[payee_class]
    pct = 0
    for band in bands:
        if amount_paise > band.above_paise:
            pct = band.rate_percent
    # The surcharge on capital gains (and, from FY 2026-27, dividend) is capped,
    # as it is for a resident; which natures is the year's own list.
    if nature in rates.surcharge_capped_natures:
        pct = min(pct, rates.capital_gains_surcharge_cap_percent)
    return pct


def _with_surcharge_and_cess(rates: FY195Rates, amount_paise: int, rate_bps: int,
                             payee_class: str, nature: str) -> tuple[int, int, int]:
    """(base tax, surcharge, cess) for a rate deducted under the ACT.

    Hoisted out of resolve_section_195 so the s.90(2) comparison below can ask
    for the Act's FINISHED total before choosing. Comparing bare rates was the
    defect: a treaty rate carries no surcharge and no cess, so a treaty rate
    EQUAL to the Act rate is still the cheaper of the two and used to lose.
    """
    base_tax = amount_paise * rate_bps // 10000
    sur_pct = _surcharge_percent(rates, amount_paise, payee_class, nature)
    surcharge = base_tax * sur_pct // 100
    cess = (base_tax + surcharge) * rates.cess_percent // 100
    return base_tax, surcharge, cess


def treaty_names(fy: str) -> tuple[str, str, str]:
    """The treaty's three names by the year's own Act (POST-A-732, read 24-12-2026): the provision that applies the Act only
    "to the extent they are more beneficial to that assessee", the form of the other information a non-resident provides, and
    the rule that prescribes it. s.90(2) with Form 10F under Rule 21AB of the 1962 Rules; from tax year 2026-27, s.159(4) of
    the Income-tax Act 2025 with Form No. 41 under rule 75 of the Income-tax Rules 2026 (s.159(8)(b))."""
    from domain.tds import vocabulary as _vocabulary
    if _vocabulary.act_for_fy(fy) == _vocabulary.ACT_2025:
        return "s.159(4) of the Income-tax Act 2025", "Form No. 41", "rule 75 of the Income-tax Rules 2026"
    return "s.90(2)", "Form 10F", "Rule 21AB"


#: The day rule 75 was substituted (the Income-tax (Eleventh Amendment) Rules, 2026, Notification 161/2026, in force on its
#: publication, 4-12-2026; stored, read 26-12-2026, POST-A-902). From it, a gain on the transfer of an investment made before
#: 1 April 2017 asks for Form No. 41A (sub-rule (2)); an investment made later (sub-rule (4)) and every other income
#: (sub-rule (5)) ask for Form No. 41 as before.
FORM_41A_FROM = date(2026, 12, 4)
_GAINS_ON_A_TRANSFER = frozenset({NATURE_LTCG_112, NATURE_LTCG_112A, NATURE_STCG_111A})


def other_information_form(fy: str, nature: str, on_date: Optional[date]) -> str:
    """The form of the other information this payment asks for (s.90(5); s.159(8)(b)). For a gain paid on or after `FORM_41A_FROM`
    the form turns on when the investment was made, which nothing records, so both are named with the day that divides them."""
    form = treaty_names(fy)[1]
    if form == "Form No. 41" and nature in _GAINS_ON_A_TRANSFER and on_date is not None and on_date >= FORM_41A_FROM:
        return "Form No. 41A (an investment made before 1 April 2017) or Form No. 41 (one made on or after that day)"
    return form


def _no_pan_citation(nature: str, fy: str) -> str:
    """Why a payee with no PAN is at 20%, in the year's own Act and Rules (POST-A-732): s.206AA with Rule 37BC under the 1961 Act,
    and s.397(2)(b)(i) with rule 217 of the Income-tax Rules 2026 from FY 2026-27. Both rules list the same five natures."""
    from domain.tds import vocabulary as _vocabulary
    is_2025 = _vocabulary.act_for_fy(fy) == _vocabulary.ACT_2025
    floor, relief = (("s.397(2)(b)(i) of the Income-tax Act 2025", "Rule 217 (Income-tax Rules 2026)")
                     if is_2025 else ("s.206AA", "Rule 37BC"))
    citation = (f"{floor} — no PAN on file. {relief} relief needs the "
                "payee's name, email, phone, address, TRC and country "
                "TIN, and this nature to be interest, royalty, fees "
                "for technical services, dividend or capital gains. The 20% is the "
                "final rate, with no surcharge or cess added (ITAT Delhi, "
                "Computer Sciences Corporation India v. ITO, 18-11-2016; "
                "ITAT Bangalore, DCIT v. Mphasis, 27-11-2019).")
    if nature == NATURE_INTEREST_194LC:
        # s.206AA(7)(i) / s.397(2)(c)(i): the rate without a PAN does not reach interest on long-term bonds at all. This nature
        # also holds a loan agreement, which it does reach, and nothing records which this payment is.
        citation += (" Interest on a long-term bond is outside this rate altogether ("
                     + ("s.397(2)(c)(i)" if is_2025 else "s.206AA(7)(i)")
                     + "); this nature also covers a loan agreement, so the 20% was applied. If this is a "
                     "long-term bond, withhold at the section's own rate outside this bill.")
    return citation


def _not_priced(rates: FY195Rates, nature: str) -> tuple[str, str]:
    """Why the year has no one rate for this nature, as (code, sentence): it charges two (POST-A-959), or the table does not know it."""
    if nature in rates.two_rates:
        return REFUSED_NATURE_HAS_TWO_RATES, rates.two_rates[nature]
    return REFUSED_UNKNOWN_NATURE, (f"'{nature}' is not a nature of income this rate table prices. "
                                    f"Determine the rate in force and withhold outside this bill.")


def _treaty_rate_refusal(choice_needed: str, beneficial: str) -> tuple[str, str]:
    """Why no treaty rate can be used, as (code, sentence): the article has two and nobody said which, or none is recorded."""
    if choice_needed:
        return REFUSED_TREATY_RATE_NOT_CHOSEN, choice_needed
    return REFUSED_TREATY_RATE_UNKNOWN, (
        f"This vendor holds a Tax Residency Certificate, so {beneficial} "
        "gives it whichever of the Act and the DTAA is more "
        "beneficial — but no treaty rate has been recorded. This "
        "software does not hold treaty rates: read the relevant "
        "article of the agreement and record the rate on the "
        "vendor. Falling back to the Act rate here would "
        "over-deduct on a payment a treaty has already been "
        "established for.")


def resolve_section_195(
    *,
    amount_paise: int,
    nature: Optional[str],
    # THE PAYEE'S PART II CLASS, not a boolean. `is_company` forced every payee
    # into one of two ladders; see payee_class_from_pan for what that cost.
    # Defaults to "unknown", which REFUSES — a caller that does not say gets a
    # refusal rather than a guess.
    payee_class: str = PAYEE_UNKNOWN,
    has_pan: bool = True,
    trc_on_file: bool = False,
    form_10f_on_file: bool = False,
    no_pe_declaration_on_file: bool = False,
    treaty_rate_bps: Optional[int] = None,
    treaty_has_no_article: bool = False,
    # The article recorded has two rates and the supplier does not say which it meets: the sentence to refuse with (POST-C-119).
    treaty_choice_needed: str = "",
    rule_37bc_particulars_held: bool = False,
    fy: Optional[str] = None,
    # The day of the credit or payment, where the caller has it: from 4-12-2026 it decides which form a gain asks for.
    on_date: Optional[date] = None,
) -> Section195Resolution:
    """Withholding on one payment to a non-resident. See the module docstring
    for the order of the questions, which is the substance of this function.
    """
    rates = rates_for(fy)
    # `fy` is the year whose rates were USED; `rates_verified` is asked of the
    # year requested, because for a year not held `rates` is another year's
    # table and its own flag says verified (POST-A-732).
    meta: dict[str, Any] = {"fy": rates.fy, "rates_verified": rates_are_verified(fy)}
    key = (nature or "").strip().lower()

    if not key:
        return Section195Resolution(
            applies=False, refusal=REFUSED_NO_NATURE, **meta,
            refusal_detail=(
                "Section 195 deducts at the rates in force by the NATURE of the "
                "income — royalty, fees for technical services, interest, "
                "capital gains, or other sums chargeable. Record the nature on "
                "the vendor before booking a bill that withholds under s.195."))

    rule = rates.natures.get(key)
    if rule is None:
        refusal, detail = _not_priced(rates, key)
        return Section195Resolution(applies=False, refusal=refusal, nature=key, refusal_detail=detail, **meta)

    # 1. Chargeability. The nil is the largest claim here, so it needs its
    #    evidence: a no-PE declaration from the payee.
    if key == NATURE_BUSINESS_PROFITS_NO_PE:
        if not no_pe_declaration_on_file:
            return Section195Resolution(
                applies=False, refusal=REFUSED_NO_PE_DECLARATION, nature=key, **meta,
                refusal_detail=(
                    "Withholding nil on business profits rests on the payee "
                    "having no permanent establishment in India (GE India "
                    "Technology Centre v. CIT). Record a no-PE declaration "
                    "against the vendor, or record a different nature of "
                    "income."))
        return Section195Resolution(
            applies=True, tds_paise=0, nature=key, basis="not_chargeable",
            citation=rule.citation, **meta)

    # The class ladder is needed from here on, so refuse now — before any
    # arithmetic — if Part II's ladder for this payee is not held.
    class_refusal = _payee_class_refusal(rates, payee_class)
    if class_refusal is not None:
        return Section195Resolution(
            applies=False, refusal=REFUSED_PAYEE_CLASS_UNKNOWN, nature=key,
            refusal_detail=class_refusal, **meta)

    # s.115A gives "other sums" a different rate for a COMPANY payee, and this
    # is a genuine two-way question — unlike the surcharge ladder, which is not.
    act_bps = rule.company_rate_bps if (payee_class == PAYEE_FOREIGN_COMPANY
                                        and rule.company_rate_bps is not None
                                        ) else rule.rate_bps

    # 2. s.90(2) — the more beneficial of the Act and the agreement.
    basis = "act"
    citation = rule.citation
    rate_bps = act_bps
    _beneficial, _, _its_rule = treaty_names(fy or rates.fy)
    _other_information = other_information_form(fy or rates.fy, key, on_date)
    if trc_on_file:
        # THE AGREEMENT HAS NO ARTICLE FOR THIS NATURE, WHICH IS AN ANSWER.
        # Some have no fees-for-technical-services article at all, so what the
        # Act would tax as FTS is business profits under Article 7 and not
        # taxable in India without a permanent establishment. That is the SAME
        # question chargeability asked above, arriving by a different route, so
        # it needs the same evidence rather than being waved through as a zero
        # rate. WHICH agreements is the CA's reading. Two are stored and shown beside
        # the box (`domain/tds/treaty_articles`, POST-C-119): Singapore's Article 12 is on
        # royalties and fees for technical services, at 10%; the UAE's is on royalties
        # alone, and nothing else in it covers a technical fee.
        if treaty_has_no_article:
            if not no_pe_declaration_on_file:
                return Section195Resolution(
                    applies=False, refusal=REFUSED_NO_PE_DECLARATION,
                    nature=key, **meta,
                    refusal_detail=(
                        "The treaty has no article for this nature of income, "
                        "so it is business profits under Article 7 and not "
                        "taxable in India without a permanent establishment — "
                        "but that is a claim about the payee's Indian presence. "
                        "Record a no-PE declaration against the vendor."))
            return Section195Resolution(
                applies=True, tds_paise=0, nature=key, basis="not_chargeable",
                citation=(f"{_beneficial} — the agreement has no article for this "
                          "nature, so Article 7 business profits apply and "
                          "there is no permanent establishment"), **meta)
        if treaty_choice_needed or treaty_rate_bps is None:
            refusal, detail = _treaty_rate_refusal(treaty_choice_needed, _beneficial)
            return Section195Resolution(applies=False, refusal=refusal, refusal_detail=detail, nature=key, **meta)
        if not form_10f_on_file:
            # Not a refusal — Rule 21AB requires Form 10F, but the treaty rate
            # is still the operative one and a missing form is a document to
            # chase rather than a reason to withhold at a different rate. It
            # rides on the resolution so the caller can surface it.
            citation = (f"{_beneficial} treaty rate — {_other_information} NOT on file "
                        f"({_its_rule}); {rule.citation} is the Act alternative")
        else:
            citation = f"{_beneficial} treaty rate; {rule.citation} is the Act alternative"
        # s.90(2) gives the assessee whichever is MORE BENEFICIAL, and that is
        # a comparison of what is actually withheld — not of the two headline
        # rates. The Act rate carries surcharge and the 4% cess; a treaty rate
        # does not (see the block below), so an Act rate of 20% withholds 22.88%
        # of the payment for a non-corporate payee above Rs 1 crore while a
        # treaty rate of 20% withholds 20%. Comparing the bare numbers made that
        # case a tie and left it on the Act — the treaty was established, held
        # on file, and then not applied.
        act_base, act_sur, act_cess = _with_surcharge_and_cess(
            rates, amount_paise, act_bps, payee_class, key)
        if amount_paise * treaty_rate_bps // 10000 < act_base + act_sur + act_cess:
            rate_bps = treaty_rate_bps
            basis = "treaty"

    # 3. s.206AA — the 20% floor, and the carve-out residents do not get.
    floor_applied = False
    if not has_pan:
        relieved = key in RULE_37BC_NATURES and rule_37bc_particulars_held
        if not relieved and rate_bps < rates.section_206aa_floor_bps:
            rate_bps = rates.section_206aa_floor_bps
            basis = "206aa_floor"
            floor_applied = True
            citation = _no_pan_citation(key, fy or rates.fy)

    # 4. Surcharge and cess. s.195 withholds at the rates IN FORCE, which
    #    include both — unlike the resident 194 series, which does not.
    #
    #    NOT ON THE s.206AA FLOOR (POST-A-726 (2), reversing the owner decision
    #    of 2026-09-09 under his rule of 15-12-2026 that a point is built as the
    #    source found says). s.206AA(1)(iii) prescribes deduction "at the rate of
    #    twenty per cent", and ITAT Delhi held that "the prescribed final rate
    #    of tax" with "no mention of charging any further surcharge or education
    #    cess on the same" (Computer Sciences Corporation India v. ITO,
    #    18-11-2016, para 10), quoting CBDT Circular 17/2014 para 4.8.1 for the
    #    same in salary TDS; ITAT Bangalore followed it (DCIT v. Mphasis,
    #    27-11-2019). No contrary ruling was found. The 2025 Act's
    #    s.397(2)(b)(i)(C) keeps the bare "20%".
    #    AND NOT ON A TREATY RATE. A DTAA rate is a CEILING on the tax, not a
    #    base to be grossed up: the agreement's own "Taxes covered" article
    #    brings surcharge and cess inside the tax it caps, so adding them on
    #    top withholds more than the treaty permits. On a Rs 1 crore royalty at
    #    a recorded 10% this deducted Rs 11,44,000 where the treaty allows
    #    Rs 10,00,000 — Rs 1,44,000 taken from a supplier who can recover it
    #    only by filing an Indian return.
    #
    #    THE TWO DECISIONS POINT OPPOSITE WAYS, DELIBERATELY. Over-deducting
    #    under s.206AA is conservative because the deductor's own exposure is
    #    one-sided — s.40(a)(i) disallows the WHOLE expenditure. Over-deducting
    #    under s.90(2) is not conservative at all: it takes money from the
    #    PAYEE, on a rate the assessee is entitled to by statute, and costs the
    #    deductor nothing. Owner decision of 2026-09-09; see
    #    docs/compliance/03-income-tax-and-tds.md.
    #
    #    Keyed on `basis`: a treaty rate and the s.206AA floor each carry
    #    neither, for their own reasons, and every other rate carries both.
    if basis in ("treaty", "206aa_floor"):
        base_tax = amount_paise * rate_bps // 10000
        surcharge = 0
        cess = 0
    else:
        base_tax, surcharge, cess = _with_surcharge_and_cess(
            rates, amount_paise, rate_bps, payee_class, key)
    total = base_tax + surcharge + cess

    return Section195Resolution(
        applies=True,
        tds_paise=total,
        base_tax_paise=base_tax,
        surcharge_paise=surcharge,
        cess_paise=cess,
        rate_bps=rate_bps,
        # Integer bps of the whole withholding against the payment, so a CA can
        # read one number back against the invoice. Floor, never over-stated.
        effective_rate_bps=(total * 10000 // amount_paise) if amount_paise else 0,
        nature=key,
        basis=basis,
        citation=citation + (" (floor applied)" if floor_applied else ""),
        **meta,
    )
