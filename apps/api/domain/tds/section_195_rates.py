"""
FY-versioned section 195 withholding rates — the ACT side only.

WHAT THIS HOLDS, AND WHAT IT DELIBERATELY DOES NOT

    s.195 requires tax to be deducted from a sum paid to a non-resident "at the
    rates in force". Those come from Part II of the First Schedule to the
    Finance Act and, for the incomes it covers, s.115A — by the NATURE of the
    income, not by the kind of work done, which is what the resident sections
    (194C, 194J) key on.

    This module holds those Act rates, the surcharge bands and the cess. It
    holds NO DOUBLE-TAXATION-AVOIDANCE-AGREEMENT RATES AT ALL, and that is not
    an oversight — see "The treaty is a human step" below.

VERIFICATION STATUS — read before withholding real tax on this

    Same convention as domain/income_tax/statutory_rates.py, and it matters
    more here. FY 2026-27 was read against the Finance Act 2026 and the
    Income-tax Act 2025 on 06-12-2026, and FY 2025-26 against the Finance Act
    2025's Part II on 17-12-2026 (POST-A-722). `RATES_BY_FY[fy].verified` is
    False for any entry carried forward on the standard "no change announced"
    assumption. A firm withholding on a verified=False year MUST confirm the
    figures against that year's Finance Act first. FY 2020-21 to FY 2024-25
    were read on 31-12-2026, each in its own Finance Act (POST-A-959).

    These rates move more often than the resident-section rates do. s.115A's
    royalty and fees-for-technical-services rate was 10% and became 20%; the
    foreign-company rate moved from 40% to 35%; s.111A moved from 15% to 20%
    and s.112/112A to 12.5%, all within recent Finance Acts. Treat every figure
    below as needing confirmation for the year you are withholding in.

CHARGEABILITY COMES FIRST, AND IS THE EXPENSIVE MISTAKE

    s.195 bites on "any sum chargeable under the provisions of this Act". The
    Supreme Court held in GE India Technology Centre (P) Ltd v. CIT (2010) 327
    ITR 456 that those words govern: there is no obligation to deduct from a
    payment that is not chargeable to tax in India at all.

    An ordinary import of goods, or a service that is not fees for technical
    services, is BUSINESS PROFITS of the non-resident. Without a permanent
    establishment in India, that is not chargeable here, and the right
    withholding is NIL — not 20%. Deducting 20% on a plain import takes a fifth
    of a foreign supplier's invoice for tax nobody owes, recoverable only by
    that supplier filing an Indian return.

    So NATURE_BUSINESS_PROFITS_NO_PE exists and resolves to zero. It is not a
    default: nothing infers it, and the caller must hold a no-PE declaration.

THE TREATY IS A HUMAN STEP, AND s.90(2) MAKES IT THE OPERATIVE RATE

    s.90(2) gives the assessee whichever of the Act and the treaty is MORE
    BENEFICIAL. India has agreements with over ninety countries; their royalty,
    FTS and interest articles differ, several have protocol and most-favoured-
    nation complications (see AO v. Nestle SA (2023), which held an MFN clause
    needs its own s.90(1) notification), and some have no
    fees-for-technical-services article at all, so what
    India would tax as FTS is business profits under the treaty and not taxable
    without a PE.

    None of that can be written from memory, and a wrong treaty rate is not a
    rounding error: too low disallows the WHOLE expenditure under s.40(a)(i),
    too high takes money off a supplier who can only get it back by filing here.

    So the treaty rate is recorded PER VENDOR by the CA who read the treaty
    (vendors.treaty_rate_bps, migration 309), exactly like the MSMED
    classification and the residential status before it. This module then
    applies s.90(2) to the two numbers it has. Where a vendor holds a Tax
    Residency Certificate but nobody has recorded the treaty rate, the engine
    REFUSES rather than falling back to the Act rate — falling back would
    silently over-deduct in precisely the case where the CA has already told us
    a treaty applies.

All rates are integer BASIS POINTS (2000 = 20.00%). Never float.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from domain.income_tax.statutory_rates import YearNotHeld, current_fy


# ── Natures of income s.195 can be resolved for ──────────────────────────────
# Keys, not free text: a typo in a nature is a wrong rate, and the CHECK
# constraint on vendors.section_195_nature_of_income is generated from this set.

NATURE_ROYALTY = "royalty"
NATURE_FTS = "fees_for_technical_services"
NATURE_INTEREST = "interest"
NATURE_INTEREST_194LC = "interest_194lc"
NATURE_DIVIDEND = "dividend"
NATURE_LTCG_112 = "ltcg_112"
NATURE_LTCG_112A = "ltcg_112a"
NATURE_STCG_111A = "stcg_111a"
NATURE_BUSINESS_PROFITS_NO_PE = "business_profits_no_pe"
NATURE_OTHER_SUMS = "other_sums"

# The natures Rule 37BC lists. For these, and ONLY these, a non-resident
# without a PAN escapes the s.206AA 20% floor on furnishing six particulars:
# name, email, phone, address, TRC and the TIN of the country of residence.
# A resident gets no such relief, which is why the floor cannot be applied
# uniformly across both.
#
# DIVIDEND IS ONE OF THEM (POST-A-732, read 24-12-2026). Rule 37BC(1) of the
# 1962 Rules: "payments in the nature of interest, royalty, fees for technical
# services, dividend and payments on transfer of any capital asset" ("dividend"
# inserted by the IT (Seventeenth Amdt.) Rules 2020, w.e.f. 1-10-2020), and rule
# 217(1) of the Income-tax Rules 2026 lists the same five. This set left it out
# until that day, so a dividend to a payee with no PAN who had furnished every
# particular was still deducted at 20% where an agreement gave a lower rate.
RULE_37BC_NATURES = frozenset({
    NATURE_INTEREST, NATURE_INTEREST_194LC, NATURE_ROYALTY, NATURE_FTS, NATURE_DIVIDEND,
    NATURE_LTCG_112, NATURE_LTCG_112A, NATURE_STCG_111A,
})


# ── The payee's CLASS, which decides the Part II ladder ──────────────────────
#
# Part II of the First Schedule does not have one surcharge ladder, and this
# module used to model it as a boolean: `is_company` picked between two, so a
# foreign FIRM or LLP, an AOP, a trust and a payee with no PAN at all were all
# treated as foreign companies and given the 2%/5% bands instead of the
# 10/15/25/37 ones. On a Rs 2 crore royalty that is Rs 80,000 of surcharge
# where the other ladder gives Rs 6,00,000 — an UNDER-deduction, which is the
# s.40(a)(i) direction: it disallows the whole expenditure.
#
# A class with no ladder in surcharge_by_class is REFUSED, not defaulted. That
# is the whole point of naming the classes: "unknown" has to be a value the
# type can hold, or the absence goes back to being a silent guess.
PAYEE_FOREIGN_COMPANY = "foreign_company"
PAYEE_INDIVIDUAL_HUF = "individual_huf"
PAYEE_FIRM_LLP = "firm_llp"
PAYEE_AOP_BOI = "aop_boi"
PAYEE_CO_OPERATIVE = "co_operative"
PAYEE_UNKNOWN = "unknown"
# The two finer rows of Part II's surcharge table (Finance Act 2026, First Schedule Part II, "Surcharge on income-tax", Sl. Nos.
# 2 and 3, read from docs/compliance/sources/income-tax/finance-act-2026-part-2.txt on 8-12-2026), held from FY 2026-27 (POST-A-639).
# Neither can be read from a PAN: whether a payee is taxed under s. 202 (the 2025 Act's "New tax regime for individuals, Hindu
# undivided family and others", read in the stored Act) and whether an AOP's members are all companies are facts the CA records
# on the supplier. Sl. No. 2 covers an individual, HUF, AOP (other than one of companies alone), BOI or artificial juridical
# person taxed under s. 202: 10% above Rs 50 lakh, 15% above Rs 1 crore, 25% above Rs 2 crore and no 37% step. Sl. No. 3 covers a
# non-resident AOP of companies alone: 10% above Rs 50 lakh, 15% above Rs 1 crore.
PAYEE_INDIVIDUAL_HUF_S202 = "individual_huf_s202"
PAYEE_AOP_BOI_S202 = "aop_boi_s202"
PAYEE_AOP_OF_COMPANIES = "aop_of_companies"

PayeeClass = Literal["foreign_company", "individual_huf", "firm_llp",
                     "aop_boi", "co_operative", "unknown",
                     "individual_huf_s202", "aop_boi_s202", "aop_of_companies"]

ALL_PAYEE_CLASSES: tuple[str, ...] = (
    PAYEE_FOREIGN_COMPANY, PAYEE_INDIVIDUAL_HUF, PAYEE_FIRM_LLP,
    PAYEE_AOP_BOI, PAYEE_CO_OPERATIVE, PAYEE_UNKNOWN,
    PAYEE_INDIVIDUAL_HUF_S202, PAYEE_AOP_BOI_S202, PAYEE_AOP_OF_COMPANIES,
)

#: What a CA sees in the vendor form. The wording matters: these are the
#: classes Part II distinguishes, not the entity types the Companies Act does.
PAYEE_CLASS_LABELS: dict[str, str] = {
    PAYEE_FOREIGN_COMPANY: "Foreign company",
    PAYEE_INDIVIDUAL_HUF: "Individual or HUF",
    PAYEE_FIRM_LLP: "Firm or LLP",
    PAYEE_AOP_BOI: "Association of persons / body of individuals",
    PAYEE_CO_OPERATIVE: "Co-operative society",
    PAYEE_UNKNOWN: "Not established",
    # "On the new regime": taxed under s.115BAC(1A) up to FY 2025-26, under s.202 of the 2025 Act from FY 2026-27 (POST-A-722).
    PAYEE_INDIVIDUAL_HUF_S202: "Individual or HUF on the new regime (s.115BAC(1A) or s.202)",
    PAYEE_AOP_BOI_S202: "AOP / BOI on the new regime (s.115BAC(1A) or s.202)",
    PAYEE_AOP_OF_COMPANIES: "Association of persons of companies only",
}


@dataclass(frozen=True)
class NatureRule:
    """One nature of income: its Act rate and the provision it comes from."""
    rate_bps: int
    citation: str
    # True where the rate depends on whether the payee is a foreign company.
    # Only "other sums" does — everything else in s.115A is flat.
    company_rate_bps: int | None = None


@dataclass(frozen=True)
class SurchargeBand:
    """Surcharge applies once the sum STRICTLY EXCEEDS above_paise."""
    above_paise: int
    rate_percent: int


@dataclass(frozen=True)
class FY195Rates:
    fy: str
    verified: bool
    natures: dict[str, NatureRule]
    # Part II First Schedule, PER PAYEE CLASS. Using the wrong ladder is a large
    # error: a foreign company's top surcharge is 5%, an individual's is 37%.
    #
    # A DICT, AND ALLOWED TO BE INCOMPLETE. It used to be two fields selected by
    # one boolean, which forced every payee into one of two buckets — so a
    # foreign FIRM or LLP (PAN 4th character F) took the foreign-company ladder
    # and its 2%/5% bands, and so did an AOP, a trust, and a payee with no PAN
    # at all. A class with NO ENTRY here is refused rather than defaulted: a
    # ladder nobody has read is not invented, because a wrong figure is
    # remitted to the Government and discovered by the supplier. Both years
    # held in December 2026, and the five added since, carry every class but "unknown".
    #
    # Adding a ladder later is a pure data change of the same kind as flipping
    # `verified`.
    surcharge_by_class: dict[str, tuple[SurchargeBand, ...]]
    # s.111A/112/112A surcharge is capped even where the payee's band is higher
    # — the same cap statutory_rates.py applies to a resident's capital gains.
    capital_gains_surcharge_cap_percent: int
    cess_percent: int
    section_206aa_floor_bps: int
    # The natures whose surcharge stops at `capital_gains_surcharge_cap_percent`.
    # The default is the three capital-gains natures. Every year held adds
    # dividend: Part II of the Finance Act 2026 caps "dividend income or capital
    # gains under sections 196, 197 and 198" at 15% (its surcharge table, Sl.
    # No. 1(vi) and 2(v)), and the Finance Act 2025's first proviso to (i)(a)
    # caps "dividend or income under ... sections 111A, 112 and 112A".
    surcharge_capped_natures: frozenset[str] = frozenset(
        {"stcg_111a", "ltcg_112", "ltcg_112a"})
    # The natures the year's Part II charges at MORE THAN ONE rate, turning on a fact no bill records (what was sold, or the day of the
    # transfer), and the sentence that names them. Such a nature is in no `natures` of the year: the caller refuses with the sentence.
    two_rates: dict[str, str] = field(default_factory=dict)


# ── FY 2025-26 — VERIFIED against the Finance Act 2025 (POST-A-722) ─────────
#
# Read on 17-12-2026 in docs/compliance/sources/income-tax/finance-act-2025.txt:
# Part II of the First Schedule ("RATES FOR DEDUCTION OF TAX AT SOURCE IN CERTAIN
# CASES"), which s.195 applies through "the rates in force", and s.194LC of the
# 1961 Act (ita-1961-pages-0701-0800.txt) for its 5%.
#
#   interest on foreign-currency borrowing, royalty, fees for technical
#   services: 20% (1(b)(i)(F) to (I); 1(b)(ii)(A) to (D); 2(b)(iv) to
#   (vii)(B))
#   interest under s.194LC: 5% (s.194LC(1); the 4% and 9% provisos for a bond
#   listed only in an IFSC are not a nature here)
#   dividend: 20% (1(b)(i)(N); 1(b)(ii)(M); 2(b)(xiii)), 10% only for the
#   dividend of the proviso to s.115A(1)(a)(A), which is not a nature here
#   long-term gains under s.112(1)(c)(iii) and s.112A: 12.5% (1(b)(ii)(I) to
#   (K); 2(b)(ix) to (xi)); short-term gains under s.111A: 20% ((H); (viii))
#   any other income: 30%, and 35% for a foreign company (1(b)(ii)(N);
#   2(b)(xiv))
#
# The surcharge paragraph of Part II gives the ladders, the same in shape as FY
# 2026-27's. (i)(a): an individual, HUF, AOP (other than one of companies
# alone), BOI or artificial juridical person, 10% above Rs 50 lakh, 15% above
# Rs 1 crore, 25% above Rs 2 crore and 37% above Rs 5 crore, with the first
# proviso capping dividend and capital gains under ss.111A, 112 and 112A at 15%
# and the second capping a person taxed under s.115BAC(1A) at 25%. (i)(b): a
# co-operative society, 7% above Rs 1 crore and 12% above Rs 10 crore. (i)(c):
# an AOP of companies alone, 10% above Rs 50 lakh and 15% above Rs 1 crore.
# (i)(d): a firm, 12% above Rs 1 crore. (ii): a foreign company, 2% above Rs 1
# crore and 5% above Rs 10 crore. The cess is 4% of tax and surcharge (Finance
# Act 2025 s.2(12), whose first proviso lifts it only where the payee is
# resident).

_FY_2025_26 = FY195Rates(
    fy="2025-26",
    verified=True,
    natures={
        NATURE_ROYALTY: NatureRule(
            2000, "Finance Act 2025 First Schedule Part II 1(b)(i)(G)-(H), 1(b)(ii)(B)-(C), "
                  "2(b)(v)-(vi)(B) — royalty"),
        NATURE_FTS: NatureRule(
            2000, "Finance Act 2025 First Schedule Part II 1(b)(i)(I), 1(b)(ii)(D), "
                  "2(b)(vii)(B) — fees for technical services"),
        NATURE_INTEREST: NatureRule(
            2000, "Finance Act 2025 First Schedule Part II 1(b)(i)(F), 1(b)(ii)(A), 2(b)(iv) — "
                  "interest on foreign-currency borrowing"),
        NATURE_INTEREST_194LC: NatureRule(
            500, "s.194LC(1) — concessional rate on approved foreign-currency "
                 "borrowing and long-term bonds"),
        NATURE_DIVIDEND: NatureRule(
            2000, "Finance Act 2025 First Schedule Part II 1(b)(i)(N), 1(b)(ii)(M), 2(b)(xiii) — "
                  "dividend"),
        NATURE_LTCG_112: NatureRule(
            1250, "Finance Act 2025 First Schedule Part II 1(b)(ii)(I), (K); 2(b)(ix), (xi) — "
                  "long-term capital gains (s.112)"),
        NATURE_LTCG_112A: NatureRule(
            1250, "Finance Act 2025 First Schedule Part II 1(b)(ii)(J), 2(b)(x) — long-term "
                  "capital gains under s.112A exceeding Rs 1,25,000"),
        NATURE_STCG_111A: NatureRule(
            2000, "Finance Act 2025 First Schedule Part II 1(b)(ii)(H), 2(b)(viii) — "
                  "short-term capital gains under s.111A"),
        NATURE_BUSINESS_PROFITS_NO_PE: NatureRule(
            0, "GE India Technology Centre (P) Ltd v. CIT (2010) 327 ITR 456 — "
               "s.195 reaches only a sum CHARGEABLE under the Act, and business "
               "profits of a non-resident with no permanent establishment in "
               "India are not chargeable here"),
        NATURE_OTHER_SUMS: NatureRule(
            3000, "Finance Act 2025 First Schedule Part II 1(b)(ii)(N) — the whole of the "
                  "other income, non-corporate payee; 2(b)(xiv) 35% for a foreign company",
            company_rate_bps=3500),
    },
    surcharge_by_class={
        # (i)(a): every individual, HUF, AOP (other than one of companies alone) and BOI.
        PAYEE_INDIVIDUAL_HUF: (
            SurchargeBand(50_00_000_00, 10),
            SurchargeBand(1_00_00_000_00, 15),
            SurchargeBand(2_00_00_000_00, 25),
            SurchargeBand(5_00_00_000_00, 37),
        ),
        PAYEE_AOP_BOI: (
            SurchargeBand(50_00_000_00, 10),
            SurchargeBand(1_00_00_000_00, 15),
            SurchargeBand(2_00_00_000_00, 25),
            SurchargeBand(5_00_00_000_00, 37),
        ),
        # (i)(a), second proviso: a person whose income is chargeable under s.115BAC(1A) stops at 25%. The class is the one FY
        # 2026-27 calls "taxed under s. 202", because s.202 of the 2025 Act is what s.115BAC(1A) became.
        PAYEE_INDIVIDUAL_HUF_S202: (
            SurchargeBand(50_00_000_00, 10),
            SurchargeBand(1_00_00_000_00, 15),
            SurchargeBand(2_00_00_000_00, 25),
        ),
        PAYEE_AOP_BOI_S202: (
            SurchargeBand(50_00_000_00, 10),
            SurchargeBand(1_00_00_000_00, 15),
            SurchargeBand(2_00_00_000_00, 25),
        ),
        # (i)(b): a co-operative society.
        PAYEE_CO_OPERATIVE: (
            SurchargeBand(1_00_00_000_00, 7),
            SurchargeBand(10_00_00_000_00, 12),
        ),
        # (i)(c): an AOP of companies alone.
        PAYEE_AOP_OF_COMPANIES: (
            SurchargeBand(50_00_000_00, 10),
            SurchargeBand(1_00_00_000_00, 15),
        ),
        # (i)(d): a firm. An LLP is a firm for the Act (s.2(23)(i)).
        PAYEE_FIRM_LLP: (
            SurchargeBand(1_00_00_000_00, 12),
        ),
        # (ii): a company other than a domestic company.
        PAYEE_FOREIGN_COMPANY: (
            SurchargeBand(1_00_00_000_00, 2),
            SurchargeBand(10_00_00_000_00, 5),
        ),
    },
    capital_gains_surcharge_cap_percent=15,
    cess_percent=4,
    section_206aa_floor_bps=2000,
    # (i)(a), first proviso: "income by way of dividend or income under the provisions of sections 111A, 112 and 112A" is capped
    # at 15%, so dividend is capped this year as well (it was missing until POST-A-722).
    surcharge_capped_natures=frozenset(
        {NATURE_STCG_111A, NATURE_LTCG_112, NATURE_LTCG_112A, NATURE_DIVIDEND}),
)

# ── FY 2026-27 — VERIFIED against the Income-tax Act 2025 and the Finance Act 2026 ──
#
# Read on 06-12-2026 (POST-A-626) in docs/compliance/sources/income-tax/: Part II
# of the First Schedule to the Finance Act 2026 ("RATES FOR DEDUCTION OF TAX AT
# SOURCE IN CERTAIN CASES", finance-act-2026-part-2.txt), the Income-tax Act
# 2025's s. 393(2) table, s. 3(16) and (17) of the Finance Act 2026 for the cess,
# and s. 397(2)(b)(i)(C) of the 2025 Act for the 20% no-PAN rate.
#
#   royalty, fees for technical services, interest on foreign-currency
#   borrowing: 20% (Part II 1(b)(ii)(A) to (D); 2(b)(iv) to (vii)(B))
#   interest under the former s. 194LC: 5% (s. 393(2) Table Sl. Nos. 2 and 3;
#   the 4% and 9% rows for a bond listed only in an IFSC, Sl. No. 4, are not a
#   nature here)
#   dividend: 20% (1(b)(ii)(M); 2(b)(xiii)), 10% only for the dividend of
#   s. 207(1) Table Sl. No. 2, which is not a nature here
#   long-term gains under s. 197(4) and s. 198: 12.5% (1(b)(ii)(I) to (K);
#   2(b)(ix) to (xi)); short-term gains under s. 196: 20% ((H); (viii))
#   any other income: 30%, and 35% for a foreign company (1(b)(ii)(N); 2(b)(xiv))
#   cess: 4% of tax and surcharge (s. 3(16)); s. 3(17) lifts it only where the
#   payee is resident
#
# The surcharge table of Part II gives the ladders. Individual, HUF, AOP and
# BOI: 10% above Rs 50 lakh, 15% above Rs 1 crore, 25% above Rs 2 crore and 37%
# above Rs 5 crore (Sl. No. 1), with dividend and capital gains capped at 15%
# (1(vi)). Two finer rows are held as classes of their own (POST-A-639): a payee
# taxed under s. 202 tops at 25% (Sl. No. 2), and an AOP of companies alone at
# 15% (Sl. No. 3); the CA records either on the supplier, since no PAN says it.
# A foreign company: 2% above Rs 1
# crore, 5% above Rs 10 crore (Sl. No. 6). Read for the first time and so held
# from this year only: a firm (which includes an LLP, 2025 Act s. 2(45)) 12%
# above Rs 1 crore (Sl. No. 5), and a co-operative society 7% above Rs 1 crore
# and 12% above Rs 10 crore (Sl. No. 4).
_FY_2026_27 = FY195Rates(
    fy="2026-27",
    verified=True,
    natures={
        NATURE_ROYALTY: NatureRule(
            2000, "Income-tax Act 2025 s. 393(2) with Finance Act 2026 First Schedule "
                  "Part II 1(b)(ii)(B)-(C), 2(b)(v)-(vi) — royalty"),
        NATURE_FTS: NatureRule(
            2000, "Income-tax Act 2025 s. 393(2) with Finance Act 2026 First Schedule "
                  "Part II 1(b)(ii)(D), 2(b)(vii) — fees for technical services"),
        NATURE_INTEREST: NatureRule(
            2000, "Income-tax Act 2025 s. 393(2) with Finance Act 2026 First Schedule "
                  "Part II 1(b)(ii)(A), 2(b)(iv) — interest on foreign-currency borrowing"),
        NATURE_INTEREST_194LC: NatureRule(
            500, "Income-tax Act 2025 s. 393(2) Table Sl. Nos. 2 and 3 — interest on "
                 "approved foreign-currency borrowing and long-term bonds"),
        NATURE_DIVIDEND: NatureRule(
            2000, "Finance Act 2026 First Schedule Part II 1(b)(ii)(M), 2(b)(xiii) — "
                  "dividend"),
        NATURE_LTCG_112: NatureRule(
            1250, "Finance Act 2026 First Schedule Part II 1(b)(ii)(I), (K); 2(b)(ix), (xi) — "
                  "long-term capital gains (s. 197(4))"),
        NATURE_LTCG_112A: NatureRule(
            1250, "Finance Act 2026 First Schedule Part II 1(b)(ii)(J), 2(b)(x) — long-term "
                  "capital gains under s. 198 exceeding Rs 1,25,000"),
        NATURE_STCG_111A: NatureRule(
            2000, "Finance Act 2026 First Schedule Part II 1(b)(ii)(H), 2(b)(viii) — "
                  "short-term capital gains under s. 196"),
        NATURE_BUSINESS_PROFITS_NO_PE: _FY_2025_26.natures[NATURE_BUSINESS_PROFITS_NO_PE],
        NATURE_OTHER_SUMS: NatureRule(
            3000, "Finance Act 2026 First Schedule Part II 1(b)(ii)(N) — any other "
                  "income, non-corporate payee; 2(b)(xiv) 35% for a foreign company",
            company_rate_bps=3500),
    },
    surcharge_by_class={
        **_FY_2025_26.surcharge_by_class,
        PAYEE_FIRM_LLP: (
            SurchargeBand(1_00_00_000_00, 12),
        ),
        PAYEE_CO_OPERATIVE: (
            SurchargeBand(1_00_00_000_00, 7),
            SurchargeBand(10_00_00_000_00, 12),
        ),
        # Sl. No. 2: taxed under s. 202. Clause (iii) stops at 25% above Rs 2 crore; dividend and capital gains keep the 15%
        # cap through `surcharge_capped_natures` (clauses (iv) and (v)).
        PAYEE_INDIVIDUAL_HUF_S202: (
            SurchargeBand(50_00_000_00, 10),
            SurchargeBand(1_00_00_000_00, 15),
            SurchargeBand(2_00_00_000_00, 25),
        ),
        PAYEE_AOP_BOI_S202: (
            SurchargeBand(50_00_000_00, 10),
            SurchargeBand(1_00_00_000_00, 15),
            SurchargeBand(2_00_00_000_00, 25),
        ),
        # Sl. No. 3: an AOP of companies alone, whatever the income.
        PAYEE_AOP_OF_COMPANIES: (
            SurchargeBand(50_00_000_00, 10),
            SurchargeBand(1_00_00_000_00, 15),
        ),
    },
    capital_gains_surcharge_cap_percent=15,
    cess_percent=4,
    section_206aa_floor_bps=2000,
    surcharge_capped_natures=frozenset(
        {NATURE_STCG_111A, NATURE_LTCG_112, NATURE_LTCG_112A, NATURE_DIVIDEND}),
)

# ── FY 2020-21 TO FY 2024-25 — each read against its own Finance Act on 31-12-2026 (POST-A-959) ──
#
# WHO STILL ASKS. A payer who did not deduct can be held in default for a payment until six years from the end of its year (s.201(3), "any person",
# as the Finance (No. 2) Act 2024 s.69 left it), so for a payment of FY 2020-21 until 31 March 2027. Until these entries a bill of any of these years
# was worked at FY 2026-27's rates: 20% on a royalty that bore 10%.
#
# Part II of the First Schedule to the Finance Acts 2020, 2021, 2022 and 2023 and to the Finance (No. 2) Act 2024 (in force from 1 April 2024 by its
# s.1(2)(a), in place of the interim Act's), stored in docs/compliance/sources/income-tax. What moved:
#
#   royalty and fees for technical services: 10% to FY 2022-23, 20% from FY 2023-24 (the Finance Act 2023, which moved s.115A with it). An agreement
#   made before 1 April 1976 is at 50% and is not a nature here
#   short-term gains under s.111A: 15%, and 20% on a transfer on or after 23 July 2024; long-term gains under s.112A: 10%, and 12.5% from that day
#   long-term gains under s.112: 10% where s.112(1)(c)(iii) applies (unlisted securities) and 20% on any other, and 12.5% on both from that day
#   any other income of a foreign company: 40% to FY 2023-24, 35% from FY 2024-25; 30% for everyone else throughout
#   interest on foreign-currency borrowing and dividend 20%, and s.194LC's 5%, throughout; the cess 4% throughout (s.2(12) of each Act, whose proviso
#   lifts it only where the payee is resident)
#
# THE LADDERS. An individual, a HUF, an AOP and a BOI: 10, 15, 25 and 37% in every year. The 25% limit of a person taxed under s.115BAC(1A) is the
# second proviso from FY 2023-24: before it that sub-section did not exist, so such a payee is on the whole ladder. An AOP of companies alone has its
# own row, 15% at most, only from FY 2024-25: until then (i)(a) reaches "association of persons" without exception. A co-operative society: 12% above
# Rs 1 crore to FY 2021-22 ((i)(b), "every co-operative society or firm"), then 7 and 12%. A firm 12% and a foreign company 2 and 5% throughout.
# Dividend and the capital gains stop at 15% in every year (sub-clause V of (i)(a) with its first proviso; FY 2022-23's proviso leaves the word
# "dividend" out, and sub-clauses III to V, which exclude it from the 25 and 37% steps and put it at 15%, do not).
_GAINS_BY_DAY = ("FY 2024-25 has two rates for this gain, by the day of the transfer: {0} before 23 July 2024 and {1} from that day. The day of the transfer is not "
                 "recorded on a bill, so the tax is not worked out here. Deduct at the rate of that day, with the surcharge and cess, outside this bill.")
_GAINS_BY_ASSET = ("FY {0} has two rates for a long-term gain under section 112: 10% on unlisted securities (section 112(1)(c)(iii)) and 20% on anything else. What was "
                   "sold is not recorded on a bill, so the tax is not worked out here. Deduct at the rate that fits, with the surcharge and cess, outside this bill.")


def _earlier_year(fy: str, act: str, *, royalty_fts_bps: int, other_company_bps: int, society: tuple[SurchargeBand, ...], refs: tuple[str, ...],
                  gains: dict[str, NatureRule], two_rates: dict[str, str], s115bac_1a: bool = False, aop_of_companies: bool = False) -> FY195Rates:
    """One year's Part II. `refs` are its item numbers for interest, royalty, fees, dividend and any other income, as the Act prints them."""
    interest, royalty, fees, dividend, other = (f"{act} First Schedule Part II {r}" for r in refs)
    company_percent = other_company_bps // 100
    whole = _FY_2025_26.surcharge_by_class[PAYEE_INDIVIDUAL_HUF]
    capped = _FY_2025_26.surcharge_by_class[PAYEE_INDIVIDUAL_HUF_S202] if s115bac_1a else whole
    return FY195Rates(
        fy=fy, verified=True,
        natures={
            NATURE_ROYALTY: NatureRule(royalty_fts_bps, f"{royalty} — royalty"),
            NATURE_FTS: NatureRule(royalty_fts_bps, f"{fees} — fees for technical services"),
            NATURE_INTEREST: NatureRule(2000, f"{interest} — interest on foreign-currency borrowing"),
            NATURE_INTEREST_194LC: _FY_2025_26.natures[NATURE_INTEREST_194LC],
            NATURE_DIVIDEND: NatureRule(2000, f"{dividend} — dividend"),
            **gains,
            NATURE_BUSINESS_PROFITS_NO_PE: _FY_2025_26.natures[NATURE_BUSINESS_PROFITS_NO_PE],
            NATURE_OTHER_SUMS: NatureRule(3000, f"{other} — any other income, {company_percent}% for a foreign company",
                                          company_rate_bps=other_company_bps),
        },
        surcharge_by_class={
            **_FY_2025_26.surcharge_by_class,
            PAYEE_INDIVIDUAL_HUF_S202: capped,
            PAYEE_AOP_BOI_S202: capped,
            PAYEE_AOP_OF_COMPANIES: _FY_2025_26.surcharge_by_class[PAYEE_AOP_OF_COMPANIES] if aop_of_companies else whole,
            PAYEE_CO_OPERATIVE: society,
        },
        capital_gains_surcharge_cap_percent=15, cess_percent=4, section_206aa_floor_bps=2000,
        surcharge_capped_natures=_FY_2025_26.surcharge_capped_natures, two_rates=two_rates)


_REFS_TO_2022 = ("1(b)(ii)(A), 2(b)(iii)", "1(b)(ii)(B)-(C), 2(b)(iv)-(v)(B)", "1(b)(ii)(D), 2(b)(vi)(B)", "1(b)(ii)(K), 2(b)(xi)", "1(b)(ii)(L), 2(b)(xii)")
_REFS_FROM_2023 = ("1(b)(ii)(A), 2(b)(iv)", "1(b)(ii)(B)-(C), 2(b)(v)-(vi)(B)", "1(b)(ii)(D), 2(b)(vii)(B)", "1(b)(ii)(M), 2(b)(xiii)", "1(b)(ii)(N), 2(b)(xiv)")
_ONE_STEP = (SurchargeBand(1_00_00_000_00, 12),)
_TWO_STEPS = _FY_2025_26.surcharge_by_class[PAYEE_CO_OPERATIVE]


def _gains_before_july_2024(act: str, stcg_ref: str, ltcg_ref: str) -> dict[str, NatureRule]:
    return {NATURE_LTCG_112A: NatureRule(1000, f"{act} First Schedule Part II {ltcg_ref} — long-term capital gains under s.112A exceeding Rs 1,00,000"),
            NATURE_STCG_111A: NatureRule(1500, f"{act} First Schedule Part II {stcg_ref} — short-term capital gains under s.111A")}


_FY_2020_21, _FY_2021_22, _FY_2022_23 = (
    _earlier_year(fy, act, royalty_fts_bps=1000, other_company_bps=4000, society=society, refs=_REFS_TO_2022,
                  gains=_gains_before_july_2024(act, "1(b)(ii)(G), 2(b)(vii)", "1(b)(ii)(I), 2(b)(ix)"),
                  two_rates={NATURE_LTCG_112: _GAINS_BY_ASSET.format(fy)})
    for fy, act, society in (("2020-21", "Finance Act 2020", _ONE_STEP), ("2021-22", "Finance Act 2021", _ONE_STEP),
                             ("2022-23", "Finance Act 2022", _TWO_STEPS)))
_FY_2023_24 = _earlier_year(
    "2023-24", "Finance Act 2023", royalty_fts_bps=2000, other_company_bps=4000, society=_TWO_STEPS, refs=_REFS_FROM_2023, s115bac_1a=True,
    gains=_gains_before_july_2024("Finance Act 2023", "1(b)(ii)(H), 2(b)(viii)", "1(b)(ii)(J), 2(b)(x)"),
    two_rates={NATURE_LTCG_112: _GAINS_BY_ASSET.format("2023-24")})
_FY_2024_25 = _earlier_year(
    "2024-25", "Finance (No. 2) Act 2024", royalty_fts_bps=2000, other_company_bps=3500, society=_TWO_STEPS, refs=_REFS_FROM_2023, s115bac_1a=True,
    aop_of_companies=True, gains={},
    two_rates={NATURE_LTCG_112: _GAINS_BY_DAY.format("10% on unlisted securities and 20% on anything else", "12.5%"),
               NATURE_LTCG_112A: _GAINS_BY_DAY.format("10%", "12.5%"), NATURE_STCG_111A: _GAINS_BY_DAY.format("15%", "20%")})

RATES_BY_FY: dict[str, FY195Rates] = {
    "2020-21": _FY_2020_21,
    "2021-22": _FY_2021_22,
    "2022-23": _FY_2022_23,
    "2023-24": _FY_2023_24,
    "2024-25": _FY_2024_25,
    "2025-26": _FY_2025_26,
    "2026-27": _FY_2026_27,
}

# Every year held is read against its primary text (see each entry): FY 2026-27 on
# 06-12-2026, FY 2025-26 on 17-12-2026 (POST-A-722), the five before on 31-12-2026.
LATEST_VERIFIED_FY = "2026-27"

# Every nature the registry can price. The migration's CHECK constraint and the
# frontend's dropdown are both generated from this, so a nature can only be
# added in one place.
ALL_NATURES = tuple(_FY_2025_26.natures)


def rates_are_verified(fy: str | None = None) -> bool:
    """Whether somebody has confirmed this year's figures against the Finance
    Act. True for FY 2020-21 to FY 2026-27, all read (POST-A-722, POST-A-959).

    Exists so callers do not each reach into `.verified` and so a caller CANNOT
    accidentally ask about the year it fell back to: rates_for() substitutes
    LATEST_VERIFIED_FY for a missing year, and a fallback is by definition not
    a confirmation of the year that was asked about.
    """
    key = fy or current_fy()
    entry = RATES_BY_FY.get(key)
    return bool(entry and entry.verified)


def coverage() -> list[dict]:
    """Which years the registry holds and whether each was confirmed.

    For the annual maintenance sweep and for the API that shows a firm the same
    thing without reading source. Sorted, so a missing year is visible as a gap
    in the sequence rather than by counting.
    """
    return [
        {"fy": fy, "verified": RATES_BY_FY[fy].verified,
         "natures": len(RATES_BY_FY[fy].natures)}
        for fy in sorted(RATES_BY_FY)
    ]


def rates_for(fy: str | None = None) -> FY195Rates:
    """The s.195 rates for one FY.

    A year AFTER the last one held takes the last one's, and
    `rates_are_verified` is how the caller learns nobody has read its Finance
    Act; `.fy` on the result tells you which year you actually got. A year
    BEFORE the first one held is refused (POST-A-998): another year's "rates in
    force" are not its law.
    """
    key = fy or current_fy()
    if key in RATES_BY_FY:
        return RATES_BY_FY[key]
    if key < min(RATES_BY_FY):
        raise YearNotHeld(f"The section 195 rates for FY {key} are not held, so no tax is worked out for it. The years held are FY {min(RATES_BY_FY)} to "
                         f"FY {max(RATES_BY_FY)}.")
    return RATES_BY_FY[LATEST_VERIFIED_FY]
