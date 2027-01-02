"""
TODO(compliance): docs/compliance/03-income-tax-and-tds.md
    THE KEYS IN THIS FILE ARE 1961-ACT SECTION NUMBERS, ON PURPOSE, AND THEY
    STAY. THE RATES ARE RIGHT UNDER EITHER ACT. Verified 2026-09-04.

    The Income-tax Act 2025 consolidated ss. 192-196D and the whole 194-series
    into a table-driven architecture under ss. 392-402: salary is s. 392, the
    194-series collapsed into s. 393(1), and s. 195 became s. 393(2). TCS is
    s. 394. TDS statements from 01-04-2026 carry numeric payment codes 1001-1067 (the TCS block is separate and unread).

    Substantive rates and thresholds are UNCHANGED, so every number below is
    still right. What moved is the LABEL a payment is reported under, and
    citing an old section code on a 2025-Act return draws a processing error
    and a correction statement.

    Do NOT rekey this file. Periods up to 31-03-2026 still report under these
    section numbers, indefinitely, including belated and revised returns.

    THE PERIOD-AWARE MAPPING EXISTS ALONGSIDE: domain/tds/vocabulary.py. It
    takes a 1961-Act section, the keys below, which stay, and returns the label
    that period's statement must carry. Translation happens at the BOUNDARY,
    where a form or a return line is emitted; every rate lookup, every stored
    challan and every test in this codebase goes on using these keys, and a
    test pins that so a later rekeying is deliberate rather than tidy.

    THE PAYMENT CODE IS HELD IN PART: vocabulary.payment_code_for answers the
    fourteen sections a confirmed source covers (read from Annexure 2 of
    Protean's specification, 25-09-2026), and the rest are named gaps rather
    than guesses. Nothing in this file holds a payment code.

FY-versioned TDS-on-payments section rates — single source of truth.

IT Act 1961, Chapter XVII-B: Sections 193/194/194A/194B/194C/194D/194G/194H/
194I/194J/194K/194LA/194Q (TDS on non-salary payments). Salary TDS (Section
192) is slab-based and lives in domain/income_tax/statutory_rates.py — the
"192" entry here is a sentinel only. Section 206C (TCS) has a rate entry
below for reference, but no computation anywhere in this codebase actually
reads it — see that entry's own comment before assuming TCS is supported.

Before this module, domain/tds/tds_computer.py hardcoded one flat, unversioned
SECTION_THRESHOLDS table (audit finding F17): several thresholds pre-dated the
Finance Act 2025 threshold rationalisation (which raised 193/194/194A/194B/
194D/194G/194H/194I/194J/194K/194LA from 1 April 2025), the 194D/194G/194H
rates pre-dated the Finance (No. 2) Act 2024 cuts (5% → 2%), and the quarter
date table was pinned to FY 2025-26's literal calendar dates. Rates here are
integer BASIS POINTS — never float (CLAUDE.md: integer paise arithmetic only).

VERIFICATION STATUS — same convention as statutory_rates.py, per explicit
product instruction: FY 2025-26 was read against the stored Finance Act 2025 and Finance (No. 2) Act 2024 section by section
(POST-A-722, 17-12-2026, each reading cited beside its row), and FY 2026-27 against
the Income-tax Act 2025's s. 393 tables and the Finance Act 2026, both read
from the primary text on 06-12-2026 (see the FY 2026-27 entry). Entries with verified=False are populated by CARRYING FORWARD the last
verified year's figures — the standard "no change announced" assumption — and
MUST be confirmed against the actual Finance Act / CBDT notifications for
that year before being relied on for real withholding. Updating them is a
pure data change, no code change.

MODELLING SIMPLIFICATIONS (single threshold + two rates per section — the
shape the existing engine and its consumers already commit to). Where the
statute is finer-grained, the CONSERVATIVE (lowest-threshold, i.e.
most-likely-to-flag) figure is used, so the tool over-flags rather than
silently under-deducts; the CA reviews every figure before filing anyway:
  * 194A: ₹10,000 is the "any other case" threshold. ₹50,000 where the payer
    is a bank or a co-operative bank (on any interest it pays) and on a post
    office deposit; ₹1,00,000 for a senior citizen in those three cases (Finance
    Act 2025 s.58, s.194A(3)(i), read 17-12-2026, POST-A-722). The two higher
    limits are classes a CA records on the supplier (`class_thresholds_paise`,
    TDS-30) and the ₹10,000 is what a supplier with none takes — the lowest,
    the direction that cannot under-deduct.
  * 194I: the Finance Act 2025 limit is ₹50,000 of rent "credited or paid for
    a month or part of a month by such person to the account of, or to, the
    payee" (s.64, the proviso to s.194-I; was ₹2,40,000 a year), and the 2025
    Act's s.393(1) Table Sl. No. 2(ii) says "₹ 50,000 for a month or part of a
    month" (both read 17-12-2026). So the aggregate is the MONTH's rent to the
    payee, from every rent document, and once it exceeds ₹50,000 the whole
    month is charged (s.393(1)(a): "on the entire amount"). It is neither per
    bill nor per year (POST-A-723): `aggregate_period` is "month" on the three
    rent keys, and `aggregation_window` is the one place that says which days
    a month-period aggregate adds up.
  * 194J: 10% is the professional-fees rate. Fees for technical services are
    2% and ARE separately modelled — see "194J(A)" below (TDS-22). A director's
    remuneration, fees or commission (s.194J(1)(ba)) has NO limit in either Act
    and its own key, "194J(BA)" (POST-A-722). In FY 2025-26 each of the other
    heads has its own ₹50,000 (proviso (B)(i) to (iv)); from FY 2026-27 the
    2025 Act names one ₹50,000 "for (a), (b), (d) and (e)" and the heads are
    added together (`aggregate_counts`). A payee whose business is only
    operating a call centre is charged 2% instead of 10%: for FY 2025-26 by a
    separate proviso, NOT modelled; from FY 2026-27 the 2025 Act puts it in
    limb (a), so such a supplier is recorded under 194J(a) (POST-A-613).
  * 194D: 2% for a person other than a company from 1 April 2025 (Part II of
    the First Schedule to the Finance Act 2025; 5% in the two years before);
    10% remains the rate for payments to domestic companies. The second rate
    is a company's only (`second_rate_is_a_companys_only`).

MOST OF THESE SECTIONS HAVE TWO LIMITS, NOT ONE. The proviso to s. 194J reads
"if such sum or, as the case may be, THE AGGREGATE OF THE SUMS credited or paid
... during the financial year does not exceed fifty thousand rupees", and
ss. 194A, 194D, 194G and 194H carry the same "aggregate of the sums" wording;
s. 194C(5) sets a separate and higher aggregate of its own. Until this table
gained aggregate_threshold_paise on those sections, only 194C had one, so the
second limb of tds_computer.resolve_tds()'s `applies` test was dead everywhere
else: a consultant billed ₹30,000 four times had NOTHING withheld against the
₹12,000 due on the ₹1,20,000 aggregate. Where the statute names one amount for
both limbs the aggregate here equals the single threshold, so single-payment
behaviour is unchanged; 194C stays the one section where the two differ
(₹30,000 single, ₹1,00,000 aggregate).

FOUR sections deliberately have NO aggregate, and this said "two" while four
more were merely unfinished — which is the worse mistake, because it reads as a
decision:

  * s. 194I — the limit is "fifty thousand rupees for a month or part of a
    month", a per-month test an FY aggregate would misstate;
  * s. 194B — FA 2025 made its ₹10,000 apply to a single transaction;
  * s. 192 — a sentinel only; salary is slab-based (statutory_rates.py);
  * s. 206C — reference data, read by no computation in this codebase.

Adding an FY aggregate to 194I or 194B would deduct where the statute does not
charge. ss. 193, 194, 194K and 194LA were in this paragraph by omission until
8 September and are now modelled: each carries the "or, as the case may be, the
aggregate of the amounts" limb in its own proviso, quoted beside its entry.

And one section is charged on a DIFFERENT BASE. s. 194Q(1) requires "a sum equal
to 0.1 per cent of such sum EXCEEDING fifty lakh rupees": the ₹50,00,000 is
carved out of the base, not merely a trigger. That is carried on the rule as
charge_on_excess_only, so the engine reads a property of the section rather
than testing its name. s. 194Q's ₹50,00,000 is ALSO an FY aggregate in the
statute — "purchase of goods of the value or aggregate of such value exceeding
fifty lakh rupees in any previous year" — and both limbs now carry it, so two
₹30,00,000 bills to one seller withhold ₹1,000 on the second (0.1% of the
₹10,00,000 by which the year exceeds ₹50,00,000) instead of nothing at all.
That became safe to model only once the purchase-bill path started crediting
what earlier bills withheld (fy_prior_tds_paise); before that, charging on a
running aggregate re-charged the whole year on every later bill.

What this module does NOT decide for 194Q is whether the section applies. The
first proviso binds only a buyer whose own turnover exceeded ₹10 crore in the
preceding FY, and no client turnover figure reaches this engine — the CA marks
the vendor, and the table answers "given 194Q applies, how much".
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

# One FY-string resolver for the whole codebase — do not re-implement.
from domain.income_tax.statutory_rates import YearNotHeld, current_fy


# ── Data model ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class TDSSectionRule:
    """Threshold + rates for one TDS/TCS section. Rates in integer basis
    points (10% = 1000 bps) so every computation stays integer-only."""
    single_threshold_paise: int          # TDS applies when a payment EXCEEDS this
    individual_rate_bps: int             # payee is individual/HUF (PAN 4th char P/H)
    company_rate_bps: int                # any other payee
    # FY-aggregate alternative trigger — the statute's "or, as the case may be,
    # the aggregate of the sums ... during the financial year". TDS applies once
    # the payee's FY total under this section EXCEEDS this, even though no single
    # payment reached single_threshold_paise. See the module docstring for which
    # sections take one and which deliberately do not.
    aggregate_threshold_paise: int | None = None
    # IT Act s. 194Q(1) alone charges "a sum equal to 0.1 per cent of such sum
    # EXCEEDING fifty lakh rupees" — the threshold is carved OUT of the base
    # rather than only triggering it. Every other section here charges the whole
    # sum once its threshold is crossed. Held as a property of the rule so the
    # engine never has to special-case a section by name.
    charge_on_excess_only: bool = False
    # THE SECTION THIS LIMB BELONGS TO, for a key like "194I(a)" that is a
    # CLAUSE of a section rather than a section. None on an ordinary key.
    #
    # s.194I charges rent at one rate for plant and machinery and another for
    # land, building and furniture; s.194J charges technical services at one
    # rate and professional fees at another. Those are clauses of one section,
    # and two things follow that the engine must NOT decide by testing a name:
    # the FY aggregate is the SECTION's, and a challan the CA typed will say
    # "194I" whatever limb the bill was under. Both ask parent_of() instead.
    #
    # Same shape as charge_on_excess_only above: a property of the rule, never
    # a special case in the engine.
    parent_section: str | None = None
    # THE PERIOD `aggregate_threshold_paise` IS MEASURED OVER: "year" (the financial year, every section but rent) or "month" (s.194-I,
    # whose limit is the rent "for a month or part of a month", POST-A-723). The engine's arithmetic is the same either way; what changes
    # is which earlier documents a caller adds up, and `aggregation_window` / services/vendor_tds say which.
    aggregate_period: str = "year"
    # WHY THIS KEY DOES NOT RESOLVE TO A SINGLE CONFIRMED RATE, or None. Two
    # distinct reasons share this one field, and TDS-22's own rate question
    # settled the first without touching the second:
    #
    #   1. A CLAUSE whose own concessional rate cannot be confirmed still gets
    #      a key — so a CA can RECORD which limb a payment falls in, which the
    #      26Q deductee row needs — and withholds at the parent's unmarked
    #      rate, which OVER-deducts. The gap says so; it is not a silent
    #      approximation. (No live example remains below: s.194I(a) and
    #      s.194J(a) both carry their confirmed 2% now.)
    #   2. A BARE PARENT SECTION (s.194I, s.194J) holds BOTH confirmed rates
    #      but does not know WHICH clause a payment recorded under the bare
    #      section belongs to, so it withholds at the higher one by default.
    #      Here the gap names the confirmed lower rate and how to record it —
    #      it is a completeness nudge, not an unknown rate.
    #
    # Over-deducting is the safe direction in both cases and under-deducting is
    # not: an under-deduction disallows 30% of the expenditure under s.40(a)(ia),
    # while an excess is the payee's to reclaim. So the higher rate is the
    # honest default and a guessed concessional rate is not.
    rate_gap: str | None = None
    # A THRESHOLD THAT DEPENDS ON WHO PAYS AND WHO IS PAID, keyed by class (TDS-30).
    # None on every section but one: §194A is the only entry here whose limit
    # moves with the payer's and the payee's kind. Each value replaces BOTH
    # limbs (the single payment and the FY aggregate) where the statute names
    # one amount for both, which §194A(3)(i) does.
    #
    # The class is a FACT a CA RECORDS on the supplier, never derived from the
    # amount or the PAN — a senior citizen is an age and a deposit with a bank
    # is a fact about the instrument, and neither is held by anything else in
    # this product. The default (no class) is the LOWEST limit, which is the
    # direction that cannot under-deduct. See "THE THREE THINGS A VENDOR CAN
    # SAY" below.
    class_thresholds_paise: dict[str, int] | None = None
    # THE RATE WHERE THE PAYEE FURNISHED NO PAN, where this row has its own, or
    # None to take the year's floor (`FYTDSRates.section_206aa_floor_rate_bps`).
    # Income-tax Act 2025 s. 397(2)(b)(i) deducts at the higher of the row's own
    # rate, the rates in force and "(C) ... 5% where tax is required to be
    # deducted under section 393(1) [Table: Sl. No. 8(ii) or 8(v)]; or 20% in any
    # other case". Of the keys held here only §194Q (Sl. No. 8(ii), purchase of
    # goods) takes the 5%, in FY 2026-27 under that provision and in FY 2025-26
    # under the 1961 Act's s. 206AA(1) second proviso (POST-A-638).
    no_pan_rate_bps: int | None = None
    # WHAT THE ENGINE DOES NOT KNOW ABOUT WHO PAYS OR WHO IS PAID UNDER THIS SECTION, said beside every deduction computed under it
    # (POST-A-591). Not `rate_gap`, which is about a limb's own rate: these are facts the Act turns on (the payer's earlier turnover,
    # a participant's exemption) that no record here holds, and the engine takes the direction that cannot under-deduct.
    register_note: str | None = None
    # WHO THE SECOND RATE (`company_rate_bps`) IS FOR. False, every row but one: a payee that is not an individual or a Hindu undivided
    # family, which is how s.194C divides its two rates. True on s.194D alone: that section deducts "at the rates in force", and Part II
    # of the First Schedule to each Finance Act divides payees into "a person other than a company" and "a company", so a firm, an LLP,
    # an AOP or a trust paid insurance commission takes the FIRST rate and only a company the second (read 25-12-2026, POST-A-721:
    # Finance Act 2023, Finance (No. 2) Act 2024, Finance Act 2025 and Finance Act 2026, Part II items 1(a)(v) and 2(a)(v)). The engine
    # reads this with whether the payee is a company (`resolve_tds(payee_is_a_company=...)`); a caller that does not say is given the
    # second rate for any payee that is not an individual or HUF, as before, which cannot under-deduct.
    second_rate_is_a_companys_only: bool = False
    # A ROW THAT SAYS THE SECTION HAD NOT BEGUN (POST-C-110). True only on the row BEFORE a day inside the year the section began on
    # (`FYTDSRates.splits`): s.194Q from 1-7-2021, ss.194R and 194S from 1-7-2022. A sum credited or paid before that day bears
    # no deduction, with or without a PAN, and still counts toward the year's limit, which each of the three sections measures over the
    # whole year ("aggregate of such value exceeding fifty lakh rupees in any previous year"; "during the financial year").
    not_in_force: bool = False


@dataclass(frozen=True)
class TDSRatesBeforeSplit:
    """The rows of a year that differ for a sum credited or paid BEFORE a day inside it (POST-A-721).

    Two kinds. A RATE CHANGED: FY 2024-25, ss.194G, 194H and 194-O (Finance (No. 2) Act 2024 ss.56, 57 and 61, from 1-10-2024); and
    FY 2020-21, nearly every section (s.197B, three-fourths of the rate from 14-5-2020 to the year's end). A SECTION BEGAN: FY 2020-21
    (s.194-O, 1 October), FY 2021-22 (s.194Q, 1 July) and FY 2022-23 (ss.194R and 194S, 1 July); the row before that day is
    `not_in_force` (POST-C-110). The year's own `sections` hold the rows FROM that day and this holds the rows before it, for those
    keys only. `rule_on` is the one reader that picks between them; `split_for` says whether a key has
    two rows in a year."""
    payments_before: date
    sections: dict[str, TDSSectionRule]
    #: The Act that made the change, as the sentence on the document names it.
    act: str = ""


#: THE THREE THINGS A VENDOR CAN SAY ABOUT ITS §194A INTEREST (TDS-30).
#:
#: §194A(3)(i) sets TWO different limits and they hang on TWO different facts,
#: so there are exactly three answers and not four:
#:
#:   * THE PAYER is a banking company or a co-operative society engaged in
#:     banking (any interest it pays), or the interest is on a deposit with a
#:     post office under a notified scheme — ₹50,000 (FA 2025, from ₹40,000),
#:     or ₹1,00,000 where the PAYEE is a senior citizen (from ₹50,000);
#:   * anyone else paying interest other than on securities — ₹10,000 (FA 2025,
#:     from ₹5,000), whoever is paid.
#:
#: THE SENIOR-CITIZEN LIMIT IS NOT A PAYEE-ONLY CONCESSION, and that is the
#: part the finding's own wording ("bank, senior citizen, other" as payee
#: classes) would have got wrong: it exists only inside the first limb. A
#: company paying a pensioner interest on an unsecured loan withholds at
#: ₹10,000 exactly as it would for anybody else. Granting ₹1,00,000 on the
#: payee's age alone would UNDER-deduct on the commonest §194A payment a
#: practice sees — and an under-deduction disallows 30% of the expenditure
#: under §40(a)(ia) with §201(1) and §201(1A) on top, where an over-deduction
#: is the payee's to reclaim. So the class is the PRODUCT of the two facts,
#: the way Donation80G's four categories are, and `senior` alone is not an
#: answer.
#:
#: And interest paid TO a bank is a third thing altogether: §194A(3)(iii)
#: exempts it outright, at no threshold. That is not modelled here — it is a
#: reason to leave TDS off the supplier, not a limit to lower.
#:
#: `ordinary` is a STATEMENT ("this is not a bank deposit"), distinct from
#: NULL ("nobody said"): both resolve to ₹10,000, and the word exists because a
#: PATCH cannot set a column back to NULL, so without it a CA who recorded the
#: wrong class could never take it back.
THRESHOLD_CLASS_ORDINARY = "ordinary"
THRESHOLD_CLASS_BANK_DEPOSIT = "bank_deposit"
THRESHOLD_CLASS_BANK_DEPOSIT_SENIOR = "bank_deposit_senior"

#: The labels say what s.194A(3)(i)(a) to (c) say (read 17-12-2026, POST-A-722): a bank's or a co-operative bank's limit reaches ANY
#: interest it pays, and the post office's only interest on a deposit under a notified scheme. The keys keep their old names, which
#: are stored on suppliers.
THRESHOLD_CLASS_LABELS: dict[str, str] = {
    THRESHOLD_CLASS_ORDINARY:
        "Ordinary — interest paid by anyone other than a bank or co-operative "
        "bank, and not on a post office deposit (₹10,000)",
    THRESHOLD_CLASS_BANK_DEPOSIT:
        "Interest paid by a bank or co-operative bank, or on a post office "
        "deposit (₹50,000)",
    THRESHOLD_CLASS_BANK_DEPOSIT_SENIOR:
        "Interest paid by a bank or co-operative bank, or on a post office "
        "deposit — payee is a senior citizen (₹1,00,000)",
}

#: THE FIRST FINANCIAL YEAR THE TWO RAISED LIMITS EXIST IN (TDS-30).
#:
#: Finance Act 2025 raised §194A(3)(i)'s limits from ₹40,000 / ₹50,000 to
#: ₹50,000 / ₹1,00,000 with effect from 01-04-2025. This registry holds
#: 2025-26 onwards, and `tds_rates_for` SUBSTITUTES the latest verified year for
#: an earlier one — so without this a bill for FY 2024-25 entered late would
#: have taken ₹50,000 / ₹1,00,000 from a year that had ₹40,000 / ₹50,000. A
#: class recorded on a vendor is therefore IGNORED for an earlier year, and the
#: figure is exactly what it was before this class existed (the substituted
#: year's ₹10,000, with the substitution named by `fy_rate_gap`). The same fork
#: shape as `SECTION_194T_FIRST_FY` and `SECTION_206C_1H_CEASED_FROM_FY`.
#:
#: SINCE 25-12-2026 (POST-A-721) the registry holds FY 2023-24 and FY 2024-25
#: with the limits of their own years (₹40,000 / ₹50,000 / ₹5,000), so a class
#: is honoured there at those figures. The "ignored" rule above now reaches only
#: a year the registry does not hold at all (FY 2019-20 and earlier, since POST-C-110 read three more years).
SECTION_194A_CLASS_THRESHOLDS_FIRST_FY = "2025-26"

#: READ 17-12-2026 (POST-A-722): s.194A(3)(i) as amended by the Finance Act 2025 s.58 (in force 01-04-2025, its s.1(2)(a)) gives
#: "(a) fifty thousand rupees, where the payer is a banking company", "(b) fifty thousand rupees, where the payer is a co-operative
#: society engaged in carrying on the business of banking", "(c) fifty thousand rupees, on any deposit with post office under any
#: scheme ... notified", "(d) ten thousand rupees in any other case", and the third proviso substitutes "one lakh rupees" in (a) to (c)
#: for a senior citizen (docs/compliance/sources/income-tax/ita-1961-pages-0701-0800.txt and finance-act-2025.txt). The 2025 Act's
#: s.393(1) Table Sl. No. 5(ii) and (iii) carry the same figures from FY 2026-27.
THRESHOLD_CLASSES_194A_VERIFIED = True

_194A_CLASS_THRESHOLDS: dict[str, int] = {
    THRESHOLD_CLASS_BANK_DEPOSIT: 50_000_00,
    THRESHOLD_CLASS_BANK_DEPOSIT_SENIOR: 1_00_000_00,
}


def class_thresholds_in_force(fy: str | None = None) -> bool:
    """Whether the raised §194A limits exist in the year being asked about —
    judged on the year REQUESTED, never the year `tds_rates_for` substituted."""
    key = fy or current_fy()
    held = TDS_RATES_BY_FY.get(key)
    if held is not None:
        # A year the registry holds answers from its own s.194A row: FY 2023-24 and FY 2024-25 carry the limits of their own
        # years (Rs 40,000 and Rs 50,000, POST-A-721), so a class recorded on a supplier is honoured there at those figures.
        return bool((held.sections.get("194A") or TDSSectionRule(0, 0, 0)).class_thresholds_paise)
    try:
        return int(str(key)[:4]) >= int(SECTION_194A_CLASS_THRESHOLDS_FIRST_FY[:4])
    except (TypeError, ValueError):
        # A year that cannot be read is not shown to hold the raised limits: False, the ordinary ones.
        return False


def threshold_classes_for(section: str, fy: str | None = None) -> list[dict]:
    """The classes a CA may record for a section, as the screen offers them —
    empty for every section that has none. Served by `GET /api/tds/sections`
    so no screen spells a limit or a label."""
    rule = tds_rates_for(fy).sections.get((section or "").upper().strip())
    if rule is None or not rule.class_thresholds_paise:
        return []
    ordinary = rule.single_threshold_paise
    out = [{"key": THRESHOLD_CLASS_ORDINARY,
            "label": _class_label(THRESHOLD_CLASS_ORDINARY, ordinary),
            "threshold_paise": ordinary}]
    for key, paise in rule.class_thresholds_paise.items():
        out.append({"key": key, "label": _class_label(key, paise),
                    "threshold_paise": paise})
    return out


def _class_label(key: str, paise: int) -> str:
    """A class's label with the limit of the year asked about: the words are one text, the figure is the row's own (FY 2024-25's
    ₹40,000 is not FY 2025-26's ₹50,000)."""
    from domain.money_sentence import rupee_whole_text
    return f"{THRESHOLD_CLASS_LABELS[key].rsplit(' (', 1)[0]} ({rupee_whole_text(paise)})"


ALL_THRESHOLD_CLASSES: tuple[str, ...] = (
    THRESHOLD_CLASS_ORDINARY, THRESHOLD_CLASS_BANK_DEPOSIT,
    THRESHOLD_CLASS_BANK_DEPOSIT_SENIOR)


def threshold_class_problem(section: str | None, klass: str | None) -> str | None:
    """What is wrong with recording `klass` against `section`, or None.

    ONE QUESTION, ASKED AT EVERY DOOR. The vendor models ask it where both are
    in the request; the PATCH route asks it of the MERGED row, because a
    PATCH carrying only the section would otherwise slip a stale class past a
    model that never sees the stored one. `resolve_tds` raises the same refusal
    last of all, for a row that arrived another way.

    `None` and `ordinary` are always acceptable — they are the section's own
    limit, which every section has. A section is not required: a class
    recorded before the section is, is judged when the section arrives.
    """
    if klass is None or klass == "" or klass == THRESHOLD_CLASS_ORDINARY:
        return None
    if klass not in ALL_THRESHOLD_CLASSES:
        return (f"interest_threshold_class must be one of "
                f"{', '.join(ALL_THRESHOLD_CLASSES)} (got '{klass}'). It "
                f"decides which of s.194A(3)(i)'s limits a supplier's interest "
                f"is tested against.")
    sec = (section or "").upper().strip()
    if not sec:
        return None
    rule = tds_rates_for().sections.get(parent_of(sec))
    if rule is None or klass not in (rule.class_thresholds_paise or {}):
        return (f"'{klass}' is a limit that only s.194A carries, and this "
                f"supplier's TDS section is {sec}, which has a single limit. "
                f"It would change nothing and read as though it had — clear "
                f"it, or change the section to 194A.")
    return None


@dataclass(frozen=True)
class FYTDSRates:
    fy: str        # "2025-26"
    verified: bool  # False = carried forward pending confirmation, see module docstring
    sections: dict[str, TDSSectionRule]
    # IT Act Section 206AA — mandatory-PAN floor rate (20%). Long-settled
    # statutory structure, not an annually-revised threshold/rate the way
    # the section table above is — treated like statutory_rates.py's
    # 111A/112A rates (implemented directly, no "pending verification"
    # flag needed for the STRUCTURE itself). R3.10: previously hardcoded
    # identically in two places (domain/tds/tds_validator.py and inline in
    # tds_computer.py's 26Q validation) with no FY registry entry at all,
    # and — the more serious half of that finding — never actually applied
    # to the real computed tds_deducted_paise for a purchase bill, only
    # surfaced as a post-hoc validation warning. See tds_computer.py's
    # resolve_tds() for where it is now actually enforced.
    section_206aa_floor_rate_bps: int = 2000
    # The rows that differ before a day inside the year, where an Act changed a rate or began a section on that day. One entry a day;
    # a key is in at most one of them (a test holds it).
    splits: tuple[TDSRatesBeforeSplit, ...] = ()


# ── FY 2025-26 (Finance Act 2025 + Finance (No. 2) Act 2024) — VERIFIED ──────

_SECTIONS_2025_26: dict[str, TDSSectionRule] = {
    # Salary — slab-based (statutory_rates.py), sentinel so section lookups succeed.
    "192":   TDSSectionRule(0, 0, 0),
    # Interest on securities — FA 2025 introduced a ₹10,000 threshold, and its
    # proviso reads "where the amount of such interest ... or, as the case may
    # be, the AGGREGATE OF THE AMOUNTS of such interest credited or paid ...
    # during the financial year does not exceed ten thousand rupees" — one
    # amount, both limbs.
    "193":   TDSSectionRule(10_000_00, 1000, 1000, aggregate_threshold_paise=10_000_00),
    # Dividends — ₹5,000 → ₹10,000 (FA 2025). Second proviso: "where the amount
    # of such dividend or, as the case may be, the AGGREGATE OF THE AMOUNTS of
    # such dividend ... during the financial year does not exceed ten thousand
    # rupees" — one amount, both limbs.
    "194":   TDSSectionRule(10_000_00, 1000, 1000, aggregate_threshold_paise=10_000_00),
    # Interest other than securities — "any other payer" ₹10,000 (FA 2025); see
    # module docstring for the bank/senior-citizen simplification. s. 194A(3)(i)
    # sets the limit on "the amount or, as the case may be, the aggregate of the
    # amounts of such income credited or paid ... during the financial year", so
    # the same ₹10,000 is both limbs.
    #
    # THE TWO LIMITS THIS COMMENT USED TO CALL A SIMPLIFICATION ARE MODELLED
    # (TDS-30): `class_thresholds_paise` carries ₹50,000 and ₹1,00,000 for the
    # two deposit-with-a-bank classes a CA records on the supplier, and the
    # ₹10,000 here is what every supplier with no class — which is every
    # supplier today — still takes. See "THE THREE THINGS A VENDOR CAN SAY"
    # above for why the senior-citizen figure is not a payee-only concession.
    "194A":  TDSSectionRule(10_000_00, 1000, 1000, aggregate_threshold_paise=10_000_00,
                            class_thresholds_paise=_194A_CLASS_THRESHOLDS),
    # Lottery/crossword winnings — ₹10,000, now per single transaction (FA 2025).
    "194B":  TDSSectionRule(10_000_00, 3000, 3000),
    # Contractors — unchanged: ₹30,000 single OR ₹1,00,000 FY aggregate; 1%/2%.
    # The one section whose two limbs are different amounts (s. 194C(5)).
    "194C":  TDSSectionRule(30_000_00, 100, 200, aggregate_threshold_paise=1_00_000_00),
    # Insurance commission — ₹15,000 → ₹20,000 (FA 2025 s.61); 5% → 2% for a
    # person other than a company (the rates in force: Part II of the First
    # Schedule, 5% in the Finance (No. 2) Act 2024 and 2% in the Finance Act
    # 2025, item 1(a)(v)); a company stays 10% (item 2(a)(v)). The
    # s. 194D proviso reads on "the aggregate of the amounts of such income
    # credited or paid during the financial year", hence the same ₹20,000 twice.
    "194D":  TDSSectionRule(20_000_00, 200, 1000, aggregate_threshold_paise=20_000_00, second_rate_is_a_companys_only=True),
    # Lottery-ticket commission — ₹15,000 → ₹20,000; 5% → 2% (from 1 Oct 2024).
    # s. 194G(1) proviso: "the amount of such income or, as the case may be, the
    # aggregate of the amounts of such income ... during the financial year".
    "194G":  TDSSectionRule(20_000_00, 200, 200, aggregate_threshold_paise=20_000_00),
    # Commission/brokerage — ₹15,000 → ₹20,000; 5% → 2% (from 1 Oct 2024).
    # s. 194H proviso: "such income or, as the case may be, the aggregate of the
    # amounts of such income credited or paid ... during the financial year".
    "194H":  TDSSectionRule(20_000_00, 200, 200, aggregate_threshold_paise=20_000_00),
    # Rent — ₹2,40,000 a year → ₹50,000 for a month or part of one (FA 2025); 10% and 2%.
    # ── s.194I AND s.194J EACH HAVE TWO LIMBS ────────────────────────────────
    #
    # s.194I charges rent of PLANT, MACHINERY OR EQUIPMENT at a lower rate than
    # rent of land, building, furniture or fittings. s.194J charges fees for
    # TECHNICAL services at a lower rate than professional fees.
    #
    # TWO REFUSALS STOOD HERE, and both are now resolved (TDS-22):
    #
    # 1. ~~NO CONCESSIONAL RATE.~~ **RESOLVED 25-09-2026.** This repository
    #    used to CONTRADICT ITSELF on s.194-I(a) — routers/assistant.py said
    #    2%, domain/banking/matcher.py said 5% — and neither carried the
    #    `verified` flag FYTDSRates requires. The bare text of both sections,
    #    read directly from incometaxindia.gov.in (Income-tax Act, 1961) on
    #    25-09-2026, states them without ambiguity:
    #      s.194-I(a): "two per cent for the use of any machinery or plant or
    #                   equipment"
    #      s.194-I(b): "ten per cent for the use of any land or building ...
    #                   or furniture or fittings"
    #      s.194J(1):  "two per cent of such sum in case of fees for technical
    #                   services (not being a professional service)" and
    #                   "ten per cent ... in other cases" (professional fees,
    #                   royalty other than for cinematograph films, s.28(va)
    #                   sums, and director's fees/commission under clause
    #                   (ba)).
    #    This is a `[P]`-graded figure — read directly, not a search-engine
    #    summary — and it is what closes the gap below.
    #
    # 2. ~~NO SPLIT KEY.~~ **RESOLVED EARLIER.** The objection was that a
    #    separate key lands on the 26Q deductee row as a code the FVU reads,
    #    and "the clause labels cannot be confirmed here either". They can:
    #    the Income Tax Department's own ITR-6 schema for AY 2026-27, in this
    #    repository at `domain/income_tax/schemas/ITR6_2026_Main_V1.0.json`,
    #    enumerates them
    #      4-IA  : 194I(a) - Rent on hiring of plant and machinery
    #      4-IB  : 194I(b) - Rent on other than plant and machinery
    #      94J-A : 194J(a) - Fees for technical services
    #      94J-B : 194J(b) - Fees for professional services or royalty etc
    #    which is a primary source, not a recollection.
    #
    # SO THE FOUR CLAUSE KEYS BELOW ARE ALL COMPLETE, and carry no rate_gap.
    # The BARE parent sections still do — not because a rate is unknown any
    # more, but because a payment recorded under the bare section has not said
    # WHICH clause it is, and the software cannot guess that from the amount.
    # It withholds at the higher rate by default (over-deducting is the
    # recoverable direction — the excess is the payee's to reclaim, while
    # under-deducting disallows 30% of the expenditure under s.40(a)(ia)) and
    # names the confirmed lower rate so a CA can record the clause and get it
    # directly.
    #
    # THE 2% LIMB HOLDS THREE CASES IN FY 2025-26 TOO (POST-A-732, read
    # 24-12-2026). s.194J(1) of the 1961 Act charges "two per cent of such sum in
    # case of fees for technical services (not being a professional services), or
    # royalty where such royalty is in the nature of consideration for sale,
    # distribution or exhibition of cinematographic films and ten per cent of such
    # sum in other cases", and its last proviso reads "two per cent" for "ten per
    # cent" "in the case of a payee, engaged only in the business of operation of
    # call centre". Protean's 26Q file format (version 7.8) reports all three
    # under one code: "194J(a) - Fees for Technical Services(not being
    # professional services), royalty for sale, distribution or exhibition of
    # cinematographic films and call centre (@2%) - Applicable from FY 2020-21
    # onwards | 4JA". The bare section's sentence said until that day that 194J(a)
    # was technical services alone, put every royalty in 194J(b) at 10% and called
    # the call-centre proviso "not modelled", so a CA who followed it withheld 10%
    # on a film royalty or a call-centre fee. From FY 2026-27 the 2025 Act says the
    # same in one row (POST-A-613; see the FY 2026-27 entry).
    # RENT IS TESTED A MONTH AT A TIME (POST-A-723): the proviso's ₹50,000 is the rent "for a month or part of a month" to the payee,
    # so it is the single-payment limit AND the month's aggregate, and the month is charged in full once it is crossed.
    "194I":  TDSSectionRule(
        50_000_00, 1000, 1000, aggregate_threshold_paise=50_000_00, aggregate_period="month",
        rate_gap="Section 194I charges rent of PLANT, MACHINERY OR EQUIPMENT "
                 "at 2%, lower than the 10% rate for land, buildings or "
                 "furniture — and the bare section withholds at 10% by "
                 "default because it does not know which one this payment "
                 "is. If this is plant or equipment hire it has "
                 "OVER-deducted; the excess is the payee's to reclaim, so "
                 "nothing is blocked — but record WHICH limb by choosing "
                 "194I(a) (plant, machinery or equipment, 2%) or 194I(b) "
                 "(land, building or furniture, 10%) instead of the bare "
                 "section, and the correct rate applies directly with no "
                 "gap."),
    # Professional fees — Rs 30,000 -> Rs 50,000 (FA 2025); 10% professional
    # rate. The s. 194J proviso: "if such sum or, as the case may be, the
    # aggregate of the sums credited or paid ... during the financial year does
    # not exceed fifty thousand rupees" — one amount, both limbs.
    "194J":  TDSSectionRule(
        50_000_00, 1000, 1000, aggregate_threshold_paise=50_000_00,
        rate_gap="Section 194J charges fees for TECHNICAL services, royalty "
                 "for films and any fee to a payee engaged ONLY in operating "
                 "a call centre at 2%, lower than the 10% professional-fee "
                 "rate (its sub-section (1) and last proviso) — and the bare "
                 "section withholds at 10% by default because it does not "
                 "know which one this payment is. If this is one of the 2% "
                 "cases it has OVER-deducted; the excess is the payee's to "
                 "reclaim, so nothing is blocked — but record WHICH limb by "
                 "choosing 194J(a) (technical services, film royalty or a "
                 "call-centre operator, 2%) or 194J(b) (professional fees, "
                 "other royalty or a s.28(va) sum, 10%) instead of the bare "
                 "section, and the correct rate applies directly with no "
                 "gap."),
    # Mutual-fund income — ₹5,000 → ₹10,000 (FA 2025). Proviso: "where the
    # amount of such income or, as the case may be, the AGGREGATE OF THE
    # AMOUNTS of such income ... during the financial year does not exceed ten
    # thousand rupees" — one amount, both limbs.
    "194K":  TDSSectionRule(10_000_00, 1000, 1000, aggregate_threshold_paise=10_000_00),
    # ── The clauses of s.194I and s.194J ─────────────────────────────────────
    #
    # ALL FOUR ARE NOW COMPLETE (TDS-22, resolved 25-09-2026). s.194I(b) is the
    # "land, building or furniture" rent the parent's 10% is; s.194J(b) is the
    # professional fee its 10% is; s.194I(a) is the plant/machinery/equipment
    # rent at 2%; s.194J(a) is the technical-services fee at 2%. Selecting any
    # of the four gets the right withholding AND the right clause on the 26Q
    # deductee row, with no gap warning.
    #
    # A CA could not previously record the distinction at all. The deductee row
    # went out under the bare section, so a technical-services payment and a
    # professional fee were indistinguishable on the statement even where the
    # CA knew which was which.
    #
    # The FY aggregate and the challan match both key on parent_of(), so a
    # vendor moved from "194J" to "194J(a)" mid-year keeps the year's running
    # total and still matches a challan somebody typed as "194J".
    #
    # Labels and codes are from the ITD's ITR-6 AY 2026-27 schema in this repo;
    # the RATES are from the bare Act text (see the parent entries' comment
    # above for the provenance and the exact wording).
    #
    # THE KEYS ARE UPPER CASE because every lookup in this module is
    # `.upper().strip()`; the ITD writes them "194I(a)". A lower-case key here
    # is simply never found, and the failure is silent — parent_of() falls
    # through to returning the key unchanged, so the FY aggregate quietly
    # becomes per-clause and the withholding drops below the section's. That
    # happened while writing this and is why it is on the label.
    "194I(A)": TDSSectionRule(
        50_000_00, 200, 200, parent_section="194I", aggregate_threshold_paise=50_000_00, aggregate_period="month"),
    "194I(B)": TDSSectionRule(
        50_000_00, 1000, 1000, parent_section="194I", aggregate_threshold_paise=50_000_00, aggregate_period="month"),
    "194J(A)": TDSSectionRule(
        50_000_00, 200, 200, parent_section="194J",
        aggregate_threshold_paise=50_000_00),
    "194J(B)": TDSSectionRule(
        50_000_00, 1000, 1000, parent_section="194J",
        aggregate_threshold_paise=50_000_00),
    # A DIRECTOR'S REMUNERATION, FEES OR COMMISSION (POST-A-722). s.194J(1)(ba) charges "any remuneration or fees or commission by
    # whatever name called, other than those on which tax is deductible under section 192, to a director of a company" at the 10%
    # "in other cases", and proviso (B) gives a limit to clauses (a), (b), (c) and (d) ONLY, so (ba) has none: every rupee is charged
    # (read 17-12-2026, ita-1961-pages-0701-0800.txt). The 2025 Act's s.393(1) Table Sl. No. 6(iii) keeps it: "(ii) for (c) of Col.
    # B: Nil". Recorded under 194J(B) it took that key's ₹50,000, so a fee up to ₹50,000 had nothing withheld, which disallows it
    # under s.40(a)(ia). Its own key, its own payment code (1028), and a year aggregate of its own (`aggregate_counts`).
    "194J(BA)": TDSSectionRule(
        0, 1000, 1000, parent_section="194J"),
    # Compulsory acquisition compensation — ₹2,50,000 → ₹5,00,000 (FA 2025).
    # Proviso: "where the amount of such payment or, as the case may be, the
    # AGGREGATE AMOUNT of such payments to a resident during the financial year
    # does not exceed five lakh rupees" — one amount, both limbs.
    "194LA": TDSSectionRule(5_00_000_00, 1000, 1000, aggregate_threshold_paise=5_00_000_00),
    # A FIRM PAYING ITS OWN PARTNER (TDS-23). Inserted by the Finance (No. 2)
    # Act 2024 and in force from 01-04-2025 — this registry's FIRST year — so
    # it was missing from a year whose own header claims that Act. Every
    # partnership and LLP client has this obligation now, and until this entry
    # existed `resolve_tds` raised "Unknown TDS section '194T'" at the first
    # bill and the vendor master had accepted it silently.
    #
    # 10% on salary, remuneration, commission, bonus or interest paid or
    # credited to a partner. NOT on the partner's SHARE OF PROFIT, which is
    # exempt under s.10(2A) and is a distribution rather than a payment for
    # anything — nothing here can tell the two apart, so it is the CA who marks
    # the vendor, exactly as with s.194Q's turnover test.
    #
    # Both limbs, both ₹20,000: "where such amount or the AGGREGATE of such
    # amounts credited or paid ... during the financial year exceeds twenty
    # thousand rupees". Without the aggregate limb, twelve monthly ₹15,000
    # remuneration payments would withhold nothing against a ₹1,80,000 year.
    #
    # Commencement is named as SECTION_194T_FIRST_FY below rather than left
    # implicit in which years this dict happens to cover: an FY 2024-25 entry
    # added later must not silently back-date a section that did not exist.
    "194T":  TDSSectionRule(20_000_00, 1000, 1000, aggregate_threshold_paise=20_000_00),
    # THE THREE WHOSE BASE IS NOT A BILL, FOR FY 2025-26 (POST-A-722), the shape FY 2026-27 has held since POST-A-591: computed on the
    # TDS register, never a supplier's section (`residency.deduction_section_refusal(on="bill")`). Read 17-12-2026 in the 1961 Act
    # (ita-1961-pages-0701-0800.txt); the Finance Act 2025 amends none of the three (s.194R appears in it only in the cess list).
    # s.194R(1): "ten per cent of the value or aggregate of value", and the second proviso excuses a year's value up to ₹20,000.
    "194R": TDSSectionRule(
        20_000_00, 1000, 1000, aggregate_threshold_paise=20_000_00,
        register_note=("Section 194R binds every payer except an individual or HUF whose sales, gross receipts or turnover in the year "
                       "before did not exceed one crore (business) or fifty lakh (profession) (its third proviso). The engine does not "
                       "know the client's earlier turnover, so it deducts; a payer under those limits owes no deduction. A benefit in "
                       "kind is recorded at its value, and the first proviso requires the tax to be paid before the benefit is "
                       "released where the cash part cannot cover it.")),
    # s.194-O(1): "0.1 per cent of the gross amount" (from 1% by the Finance (No. 2) Act 2024, w.e.f. 01-10-2024), no threshold; the
    # first proviso to s.206AA makes the no-PAN rate five per cent (ita-1961-s206AA.txt).
    "194O": TDSSectionRule(
        0, 10, 10, no_pan_rate_bps=500,
        register_note=("Section 194-O(1) is 0.1% of the GROSS amount of the participant's sale, with no threshold, deducted by the "
                       "e-commerce operator. Section 194-O(2) excuses a participant who is an individual or HUF whose gross for the "
                       "year does not exceed ₹5,00,000 and who has given the operator a PAN or Aadhaar; the engine does not know that, "
                       "so it deducts. Where no PAN is furnished the rate is 5% (s.206AA, first proviso).")),
    # s.194S(1): one per cent; s.194S(3) excuses a year's consideration up to ₹50,000 where a specified person pays and ₹10,000 where
    # anyone else does. The engine applies the ₹10,000, which cannot under-deduct.
    "194S": TDSSectionRule(
        10_000_00, 100, 100, aggregate_threshold_paise=10_000_00,
        register_note=("Section 194S(1) is 1% of the consideration for a virtual digital asset. Section 194S(3) excuses a year's "
                       "consideration up to ₹50,000 where the payer is a specified person, and up to ₹10,000 otherwise; the engine "
                       "applies the ₹10,000, which cannot under-deduct. The proviso to s.194S(1) requires the tax to be paid before "
                       "release where the consideration is in kind or another virtual digital asset.")),
    # Purchase of goods — unchanged ₹50L, 0.1%, charged on the EXCESS: s. 194Q(1)
    # says "a sum equal to 0.1 per cent of such sum exceeding fifty lakh rupees",
    # so a ₹60,00,000 purchase bears ₹1,000 (0.1% of the ₹10,00,000 excess) and
    # not ₹6,000. The ₹50L is an FY AGGREGATE as well as a single-payment
    # trigger — s. 194Q(1) charges on "purchase of goods of the value OR
    # AGGREGATE OF SUCH VALUE exceeding fifty lakh rupees in any previous year"
    # — so both limbs carry the same figure. Without the aggregate limb two
    # ₹30,00,000 bills to one seller withheld nothing at all against ₹1,000 due
    # on the ₹60,00,000 year. NOT modelled here, and outside this module: the
    # section only binds a BUYER whose own turnover exceeded ₹10 crore in the
    # preceding FY (first proviso), and no client turnover figure reaches this
    # engine — so a vendor is put on 194Q by the CA marking them, and this table
    # answers only "given 194Q applies, how much".
    # WITHOUT A PAN IT IS 5%, NOT 20% (POST-A-638). The 1961 Act's s. 206AA(1) deducts at the higher of the section's rate, the
    # rates in force and twenty per cent, and its second proviso reads "where the tax is required to be deducted under section
    # 194Q, the provisions of clause (iii) shall apply as if for the words "twenty per cent", the words "five per cent" had been
    # substituted" (read 7-12-2026 IST, docs/compliance/sources/income-tax/ita-1961-s206AA.txt). The first proviso does the same
    # for s. 194-O, which this registry does not hold. FY 2026-27 is the 2025 Act's s. 397(2)(b)(i)(C), the same 5%.
    "194Q":  TDSSectionRule(50_00_000_00, 10, 10,
                            aggregate_threshold_paise=50_00_000_00,
                            charge_on_excess_only=True,
                            no_pan_rate_bps=500),
    # TCS on sale of goods, Section 206C(1H) — 0.1%, AND IT CEASED TO OPERATE
    # FROM 01-04-2025, so it does not charge in either year this registry
    # holds. This comment said "unchanged, 0.1%" until SALES-32, which is a
    # Finance Act behind: the seller no longer collects on receipts above
    # ₹50 lakh and the BUYER continues to deduct under §194Q, so the overlap
    # the two sections used to have is resolved in §194Q's favour. Form 27EQ
    # reporting and Form 27D certificates for this item fall away with it.
    #
    # THE MECHANISM, read 17-12-2026 (POST-A-722): the Finance Act 2025 s.72(c)
    # inserts in s.206C(1H) a proviso, "nothing contained in the provisions of
    # this sub-section shall apply from the 1st day of April, 2025"; the text
    # stays in the Act, and it was not omitted (finance-act-2025.txt).
    #
    # The ENTRY STAYS, at its historic rate. It is the rate that applied up to
    # 31-03-2025 and a belated or revised 27EQ for FY 2024-25 is filed at it —
    # the same fork shape as the TDS vocabulary and §206AB. The cessation is
    # reachable from code as `SECTION_206C_1H_CEASED_FROM_FY` below, NOT as a
    # `rate_gap`: that field means "this LIMB's own rate is not held and the
    # parent's is used instead", and
    # tests/test_a_section_with_two_limbs_says_which_one_it_priced.py holds it
    # to exactly that. Two different facts, two different fields.
    #
    # No computation reads this entry; it is reference data only. What a client
    # collects from its buyers under the 2025 Act's s.394 is `domain/tcs`, with
    # a table of rates of its own (POST-A-590); the 1961 Act's other §206C
    # rates are not held.
    "206C":  TDSSectionRule(0, 10, 10),
}

_FY_2025_26 = FYTDSRates(fy="2025-26", verified=True, sections=_SECTIONS_2025_26)


# ── FY 2023-24 and FY 2024-25 (the 1961 Act before the Finance Act 2025) — VERIFIED ──
#
# Read on 25-12-2026 (POST-A-721, part 3) in docs/compliance/sources/income-tax/. THE METHOD: the law of the two years is the 1961
# Act as it stood from 01-04-2023 to 31-03-2025. The stored print (ita-1961-pages-0701-0800.txt) is the Act after the Finance Act
# 2025, with a footnote on every word the Finance (No. 2) Act 2024 or the Finance Act 2025 put in. So each row is FY 2025-26's row
# with those two Acts' changes taken back out, the EARLIER words read from the amending section itself ("for the words 'five
# thousand rupees', the words 'ten thousand rupees' shall be substituted"), and the Finance Act 2023 read for what it changed from
# 01-04-2023 (its ss.83 to 96, in force by its s.1(2)(a)). The interim Finance Act 2024 amends no deduction section. "The rates in
# force" of ss.193, 194A, 194B and 194D are Part II of the First Schedule to each year's own Act (Finance Act 2023 for FY 2023-24,
# Finance (No. 2) Act 2024 for FY 2024-25).
#
#   193    No general limit before the Finance Act 2025 s.56(a) inserted "being the amount or the aggregate of amounts exceeding
#          ten thousand rupees during the financial year" (footnote 19, w.e.f. 1-4-2025). Rates in force: 10% (Part II 1(a)(vi),
#          (vii) and 2(a)(v) of both Acts).
#   194    "five thousand rupees" (FA 2025 s.57 substituted "ten"); the section's own 10%.
#   194A   s.194A(3)(i): "forty thousand rupees" for a bank, a co-operative bank and a post office deposit, "five thousand rupees"
#          in any other case, "fifty thousand rupees" for a senior citizen in the third proviso (FA 2025 s.58 substituted fifty,
#          ten and one lakh). Rates in force: 10%.
#   194B   "being the amount or the aggregate of amounts exceeding ten thousand rupees during the financial year" (FA 2023 s.85(ii),
#          from 1-4-2023, until FA 2025 s.59 made it a single transaction). Rates in force: 30%.
#   194C   Unamended in sub-sections (1) and (5): 1% / 2%, Rs 30,000 a sum, Rs 1,00,000 in aggregate.
#   194D   "fifteen thousand rupees" (FA 2025 s.61 substituted "twenty"). Rates in force: 5% for a person other than a company
#          (Part II 1(a)(v) of both Acts) and 10% for a domestic company (2(a)(v), "on any other income").
#   194G   "fifteen thousand rupees" (FA 2025 s.62); 5% until the Finance (No. 2) Act 2024 s.56 substituted "two per cent." with
#          effect from 1-10-2024.
#   194H   "fifteen thousand rupees" (FA 2025 s.63); 5% until F(No.2)A 2024 s.57, with effect from 1-10-2024.
#   194J   "thirty thousand rupees" in each of proviso (B)(i) to (iv) (FA 2025 s.65 substituted "fifty" wherever they occur); 2%
#          and 10% unamended; a director's fee has no limit.
#   194K   "five thousand rupees" (FA 2025 s.66); 10%.
#   194LA  "two lakh and fifty thousand rupees" (FA 2025 s.67); 10%.
#   194-O  "one per cent." until F(No.2)A 2024 s.61 substituted "0.1 per cent." with effect from 1-10-2024.
#   194Q, 194R, 194S   Unamended in rate and limit (FA 2023 s.90 added an Explanation to s.194R; FA 2025 ss.69 and 70 touch a
#          cross-reference in each).
#
#   194-I  Rs 2,40,000 for the YEAR, not a month's figure (POST-A-873): clause 10 of the Finance Bill 2019 (finance-bill-2019-interim.txt;
#          it became Act 7 of 2019, whose own print is not held) puts "two hundred and forty thousand rupees" in the first proviso, and
#          the Budget Speech of 1-2-2025 (budget-speech-2025-26-tds-on-rent.txt) prints "2,40,000/- during the financial year" as the one then
#          in force, which the Finance Act 2025 s.64 replaced by Rs 50,000 for a month from 1-4-2025. 2% and 10% unamended.
#
# ONE KEY IS NOT HELD FOR THESE YEARS, AND SAYS WHY (`not_held_reason`):
#   194T   begins on 1-4-2025 (F(No.2)A 2024 s.62): there is no such deduction in either year.
_S25 = _SECTIONS_2025_26

#: s.194A(3)(i)'s two higher limits before the Finance Act 2025 (its s.58 names the words it replaced).
_194A_CLASS_THRESHOLDS_BEFORE_FA_2025: dict[str, int] = {
    THRESHOLD_CLASS_BANK_DEPOSIT: 40_000_00,
    THRESHOLD_CLASS_BANK_DEPOSIT_SENIOR: 50_000_00,
}

_193_NOTE_BEFORE_FA_2025 = (
    "Before 1 April 2025 section 193 had no general limit, so tax is worked out on every payment of interest on securities. Interest "
    "of up to ₹5,000 in the year on the debentures of a widely held company, paid to a resident individual or HUF by account payee "
    "cheque, bore none (clause (v) of its proviso); the engine does not know that, so it deducts.")


def _194o_note(rate: str) -> str:
    return (f"Section 194-O(1) is {rate} of the GROSS amount of the participant's sale, with no threshold, deducted by the "
            "e-commerce operator. Section 194-O(2) excuses a participant who is an individual or HUF whose gross for the "
            "year does not exceed ₹5,00,000 and who has given the operator a PAN or Aadhaar; the engine does not know that, "
            "so it deducts. Where no PAN is furnished the rate is 5% (s.206AA, first proviso).")


def _sections_before_fa_2025(*, commission_rate_bps: int, ecommerce_rate_bps: int, ecommerce_rate_words: str) -> dict[str, TDSSectionRule]:
    """The rows of a year before the Finance Act 2025, given the two rates the Finance (No. 2) Act 2024 changed on 1-10-2024."""
    limit = {"194": 5_000_00, "194A": 5_000_00, "194D": 15_000_00, "194G": 15_000_00, "194H": 15_000_00, "194J": 30_000_00,
             "194J(A)": 30_000_00, "194J(B)": 30_000_00, "194K": 5_000_00, "194LA": 2_50_000_00,
             "194I": 2_40_000_00, "194I(A)": 2_40_000_00, "194I(B)": 2_40_000_00}
    rows = {key: rule for key, rule in _S25.items() if key != "194T"}
    for key, paise in limit.items():
        # Every limit of these years is the year's, rent's too: its month began on 1-4-2025.
        rows[key] = replace(rows[key], single_threshold_paise=paise, aggregate_threshold_paise=paise, aggregate_period="year")
    rows["193"] = TDSSectionRule(0, 1000, 1000, register_note=_193_NOTE_BEFORE_FA_2025)
    rows["194A"] = replace(rows["194A"], class_thresholds_paise=_194A_CLASS_THRESHOLDS_BEFORE_FA_2025)
    rows["194B"] = replace(rows["194B"], aggregate_threshold_paise=10_000_00)
    rows["194D"] = replace(rows["194D"], individual_rate_bps=500)
    rows["194G"] = replace(rows["194G"], individual_rate_bps=commission_rate_bps, company_rate_bps=commission_rate_bps)
    rows["194H"] = replace(rows["194H"], individual_rate_bps=commission_rate_bps, company_rate_bps=commission_rate_bps)
    rows["194O"] = replace(rows["194O"], individual_rate_bps=ecommerce_rate_bps, company_rate_bps=ecommerce_rate_bps,
                           register_note=_194o_note(ecommerce_rate_words))
    return rows


_SECTIONS_2023_24 = _sections_before_fa_2025(commission_rate_bps=500, ecommerce_rate_bps=100, ecommerce_rate_words="1%")
# FY 2024-25: the year's own rows are those FROM 1 October 2024, and `splits` holds the three that differ before it.
_SECTIONS_2024_25 = _sections_before_fa_2025(commission_rate_bps=200, ecommerce_rate_bps=10, ecommerce_rate_words="0.1%")

#: The day the Finance (No. 2) Act 2024's ss.56, 57 and 61 took effect: a sum credited or paid before it bears the earlier rate.
TDS_RATE_SPLIT_2024 = date(2024, 10, 1)

_FY_2023_24 = FYTDSRates(fy="2023-24", verified=True, sections=_SECTIONS_2023_24)
_FY_2024_25 = FYTDSRates(
    fy="2024-25", verified=True, sections=_SECTIONS_2024_25,
    splits=(TDSRatesBeforeSplit(
        payments_before=TDS_RATE_SPLIT_2024, act="Finance (No. 2) Act 2024",
        sections={key: _SECTIONS_2023_24[key] for key in ("194G", "194H", "194O")}),))

# ── FY 2020-21, FY 2021-22 and FY 2022-23 — VERIFIED 28-12-2026 (POST-C-110) ──────────────
#
# The same method, three years further back: FY 2023-24's rows with the Finance Acts 2023, 2022 and 2021 taken back out, each read for
# what it changed and from which day (docs/compliance/sources/income-tax/).
#
#   FINANCE ACT 2023 (ss.83 to 96, from 1-4-2023, its s.1(2)(a)): s.193's proviso clause (ix) replaced, s.194B made a year's
#          aggregate ("in an amount exceeding ten thousand rupees" before it), s.194R given an Explanation; ss.192A, 194BB, 194LC,
#          194N, 206AB, 206C, 206CC and 206CCA are not held here or carry no figure of this table.
#   FINANCE ACT 2022 (ss.57 to 64): ss.194R and 194S inserted "with effect from the 1st day of July, 2022" (ss.59 and 60); the rest is
#          s.194-IA, s.194-IB, ss.201, 206AB, 206C and 206CCA.
#   FINANCE ACT 2021 (ss.50 to 58): s.194Q inserted "with effect from the 1st day of July, 2021" (s.54), with s.206AA(1)'s second
#          proviso, 5% where no PAN is furnished, from the same day (s.56); s.194's proviso and s.194A(3)(x) each reach a payee this
#          table does not name; s.194P is a bank's deduction from a senior citizen.
#   "THE RATES IN FORCE" of ss.193, 194A, 194B and 194D: Part II of the First Schedule to the Finance Act 2020 for FY 2020-21, the
#          Finance Act 2021 for FY 2021-22 and the Finance Act 2022 for FY 2022-23, items 1(a)(i), (ii), (iv), (v) and (vi) and 2(a):
#          10%, 30%, 5% (a domestic company 10%).
#   FINANCE ACT 2020 (ss.73 to 95, from 1-4-2020 where it names no other day): s.194's "ten per cent." and "five thousand rupees"
#          (s.74), s.194J's two rates (s.79) and s.194K (s.80) are FY 2020-21's own; s.194-O, 1%, "with effect from the 1st day of
#          October, 2020" (s.85), and its 5% without a PAN (s.94).
#   s.197B (Taxation and Other Laws (Relaxation and Amendment of Certain Provisions) Act 2020, s.4(XXIX), deemed inserted from
#          14-5-2020; taxation-and-other-laws-act-38-of-2020.txt): where ss.193, 194, 194A, 194C, 194D, 194G, 194H, 194-I, 194J, 194K,
#          194LA and 194-O "require deduction of tax at source during the period commencing from the 14th day of May, 2020 to the 31st
#          day of March, 2021 ... the deduction of tax shall be made at the rate being the three-fourth of the rate specified in these
#          sections". It names neither s.194B nor s.206AA, so lottery winnings stay at 30% and a payee with no PAN at the no-PAN rate.
#
# FY 2019-20 AND EARLIER ARE NOT HELD: ss.194 and 194J were charged differently before the Finance Act 2020, and `fy_rate_gap` says a
# year that is not held was worked at another year's figures.
_193_NOTE_BEFORE_FA_2023 = (
    _193_NOTE_BEFORE_FA_2025 + " Until 31 March 2023 clause (ix) of the same proviso also excused interest on a company's security "
    "held in dematerialised form and listed on a recognised stock exchange; the engine does not know that either.")

_SECTIONS_2022_23: dict[str, TDSSectionRule] = {
    **_SECTIONS_2023_24,
    "193": replace(_SECTIONS_2023_24["193"], register_note=_193_NOTE_BEFORE_FA_2023),
    "194B": replace(_SECTIONS_2023_24["194B"], aggregate_threshold_paise=None),
}
_SECTIONS_2021_22: dict[str, TDSSectionRule] = {key: rule for key, rule in _SECTIONS_2022_23.items() if key not in ("194R", "194S")}


def _not_begun(rule: TDSSectionRule) -> TDSSectionRule:
    """The row for the days of a year before a section began: its own limit, which those days count toward, and no rate."""
    return replace(rule, individual_rate_bps=0, company_rate_bps=0, no_pan_rate_bps=0, not_in_force=True)


_FY_2022_23 = FYTDSRates(
    fy="2022-23", verified=True, sections=_SECTIONS_2022_23,
    splits=(TDSRatesBeforeSplit(
        payments_before=date(2022, 7, 1), act="Finance Act 2022",
        sections={key: _not_begun(_SECTIONS_2022_23[key]) for key in ("194R", "194S")}),))
_FY_2021_22 = FYTDSRates(
    fy="2021-22", verified=True, sections=_SECTIONS_2021_22,
    splits=(TDSRatesBeforeSplit(
        payments_before=date(2021, 7, 1), act="Finance Act 2021", sections={"194Q": _not_begun(_SECTIONS_2021_22["194Q"])}),))

#: The keys held here that s.197B names. s.194-O is one of them and began inside the cut, so it has the lower rate alone.
_CUT_BY_S_197B = ("193", "194", "194A", "194C", "194D", "194G", "194H", "194I", "194I(A)", "194I(B)", "194J", "194J(A)", "194J(B)",
                  "194J(BA)", "194K", "194LA")
_194O_NOTE_FY_2020_21 = _194o_note("0.75% (three-fourths of 1%, section 197B)")
_BARE_CLAUSE_GAP_FY_2020_21 = (
    "Section {section} has two rates by the clause a payment falls under, and the bare section is worked at the higher. Record which "
    "clause it is by choosing {low} or {high} instead, and its own rate applies.")


def _three_fourths(rule: TDSSectionRule) -> TDSSectionRule:
    """The row at "three-fourth of the rate" (s.197B). Every rate held divides by four in whole basis points."""
    return replace(rule, individual_rate_bps=rule.individual_rate_bps * 3 // 4, company_rate_bps=rule.company_rate_bps * 3 // 4)


_SECTIONS_2020_21_FULL: dict[str, TDSSectionRule] = {
    **{key: rule for key, rule in _SECTIONS_2021_22.items() if key != "194Q"},
    # The bare sections' own sentences quote 2% and 10%, which this year charged for six weeks only.
    "194I": replace(_SECTIONS_2021_22["194I"], rate_gap=_BARE_CLAUSE_GAP_FY_2020_21.format(section="194I", low="194I(a)", high="194I(b)")),
    "194J": replace(_SECTIONS_2021_22["194J"], rate_gap=_BARE_CLAUSE_GAP_FY_2020_21.format(section="194J", low="194J(a)", high="194J(b)")),
    "194O": replace(_SECTIONS_2021_22["194O"], register_note=_194O_NOTE_FY_2020_21),
}
_SECTIONS_2020_21: dict[str, TDSSectionRule] = {
    key: _three_fourths(rule) if key in _CUT_BY_S_197B or key == "194O" else rule for key, rule in _SECTIONS_2020_21_FULL.items()}
_FY_2020_21 = FYTDSRates(
    fy="2020-21", verified=True, sections=_SECTIONS_2020_21,
    splits=(
        TDSRatesBeforeSplit(
            payments_before=date(2020, 5, 14), act="section 197B: three-fourths of the rate until 31 March 2021",
            sections={key: _SECTIONS_2020_21_FULL[key] for key in _CUT_BY_S_197B}),
        TDSRatesBeforeSplit(payments_before=date(2020, 10, 1), act="Finance Act 2020", sections={"194O": _not_begun(_SECTIONS_2020_21["194O"])})))

#: WHY A KEY IS NOT HELD FOR A YEAR THE REGISTRY HOLDS, in the words a CA is shown. Not the same as a section the software has never
#: computed (`residency.deduction_section_refusal`'s last sentence): these have a reason that belongs to the year.
_194T_NOT_YET = ("Section 194T begins on 1 April 2025 (Finance (No. 2) Act 2024, s.62), so a firm's payment to its partner in "
                 "FY {fy} bears no deduction under it.")
_NOT_HELD_FOR_FY: dict[str, dict[str, str]] = {
    fy: {"194T": _194T_NOT_YET.format(fy=fy)} for fy in ("2020-21", "2021-22", "2022-23", "2023-24", "2024-25")}
for _fy in ("2020-21", "2021-22"):
    _NOT_HELD_FOR_FY[_fy].update({
        key: f"Section {key} begins on 1 July 2022 (Finance Act 2022, s.{act_s}), so a sum of FY {_fy} bears no deduction under it."
        for key, act_s in (("194R", 59), ("194S", 60))})
_NOT_HELD_FOR_FY["2020-21"]["194Q"] = ("Section 194Q begins on 1 July 2021 (Finance Act 2021, s.54), so a purchase of FY 2020-21 bears no "
                                       "deduction under it.")


def not_held_reason(section: str | None, fy: str | None = None) -> str | None:
    """Why this key has no row in a year the registry holds, or None (the key is held, or the year is not)."""
    return _NOT_HELD_FOR_FY.get(fy or current_fy(), {}).get(str(section or "").upper().strip())

# ── FY 2026-27 (Income-tax Act 2025 as amended by the Finance Act 2026) — VERIFIED ──
#
# Read on 06-12-2026 (POST-A-626) in docs/compliance/sources/income-tax/: the
# Income-tax Act 2025's s. 393 tables (income-tax-act-2025.txt) and Part II of
# the First Schedule to the Finance Act 2026 (finance-act-2026-part-2.txt, "RATES
# FOR DEDUCTION OF TAX AT SOURCE IN CERTAIN CASES"), which gives "the rates in
# force" a row names instead of a figure. The Finance Act 2026's own changes to
# s. 393 (its s. 84) are a cross-reference, a co-operative bank and a motor
# accident award in the no-deduction table, and a depository declaration from
# 01-04-2027: none moves a rate or a limit held here. Its change to s. 394 (TCS)
# is outside this table; the "206C" entry stays the historic reference figure no
# computation reads.
#
# Every key against its row, figures UNCHANGED from FY 2025-26:
#   193    s. 393(1) Sl. 5(i): rates in force (Part II 1(a)(vi) and (vii), 2(a)(v):
#          10%), Rs 10,000; s. 393(1)(a) charges on "the amount or aggregate of
#          amounts", so the one limit is both limbs, here and on every row below
#          that names one amount.
#   194    Sl. 7: 10%, limit Nil, with s. 393(4) Sl. 10(f): no deduction for an
#          individual paid other than in cash up to Rs 10,000 in the year. The
#          Rs 10,000 held for every payee is the existing simplification.
#   194A   Sl. 5(ii) and (iii): rates in force (10%); Rs 1,00,000 for a senior
#          citizen and Rs 50,000 otherwise where a bank, co-operative bank or post
#          office pays, Rs 10,000 for another payer.
#   194B   s. 393(3) Sl. 1: rates in force (30%), Rs 10,000 "in case of a single
#          transaction".
#   194C   Sl. 6(i): 1% for an individual or HUF, 2% otherwise; Rs 30,000 a sum and
#          Rs 1,00,000 in aggregate.
#   194D   Sl. 1(i): rates in force (2% for a person other than a company, Part II
#          1(a)(v); 10% for a domestic company, 2(a)(v)), Rs 20,000.
#   194G   s. 393(3) Sl. 4: 2%, Rs 20,000.
#   194H   Sl. 1(ii): 2%, Rs 20,000.
#   194I   Sl. 2(ii): 2% plant, machinery or equipment, 10% land, building,
#          furniture or fittings; Rs 50,000 "for a month or part of a month".
#   194J   Sl. 6(iii): 2% technical services, film royalty or a call-centre payee,
#          10% otherwise; Rs 50,000 "for (a), (b), (d) and (e) of Col. B" and Nil
#          for (c), a director's fee, which has its own key, 194J(BA).
#   194K   Sl. 4(i): 10%, Rs 10,000.
#   194LA  Sl. 3(iii): 10%, Rs 5,00,000.
#   194T   s. 393(3) Sl. 7: 10%, Rs 20,000.
#   194Q   Sl. 8(ii): 0.1% on the sum exceeding Rs 50 lakh (Note 1(b)).
#
# TWO THINGS DO CHANGE. The rate without a PAN. s. 397(2)(b)(i)(C) sets 5% for
# Sl. No. 8(ii) and 8(v) and 20% for every other row, so §194Q keeps
# `no_pan_rate_bps=500` under the new Act. It is the same figure FY 2025-26 carries
# under the 1961 Act's s. 206AA second proviso, read on 7-12-2026 (POST-A-638);
# every other key takes the 20% floor in both years.
#
# AND A CALL CENTRE IS RECORDED UNDER 194J(a) FROM THIS YEAR (POST-A-613). The
# s. 393(1) Table puts "(iii) payee, engaged only in the business of operation of
# call centre" in column D's limb (a), at 2%, beside fees for technical services
# and film royalty, and the payment code that limb is reported under (1026) is
# described the same way. So the fact the 1961 Act's proviso hung on the payee
# is, under the 2025 Act, one more case of the (a) limb: a supplier engaged only
# in operating a call centre is recorded on 194J(a) and takes 2% and code 1026,
# with no new field. The bare section's sentence says so from this year, citing
# the 2025 Act; FY 2025-26's says the same under the 1961 Act's own words, read
# on 24-12-2026 with the statement code Protean's format gives it (POST-A-732).
_194J_RATE_GAP_FROM_2026_27 = (
    "Section 194J charges fees for TECHNICAL services, royalty for films and "
    "any fee to a payee engaged ONLY in operating a call centre at 2%, lower "
    "than the 10% professional-fee rate (Income-tax Act 2025 s. 393(1) Table "
    "Sl. No. 6(iii)) — and the bare section withholds at 10% by default "
    "because it does not know which one this payment is. If this is one of "
    "the 2% cases it has OVER-deducted; the excess is the payee's to reclaim, "
    "so nothing is blocked — but record WHICH limb by choosing 194J(a) "
    "(technical services, film royalty or a call-centre operator, 2%) or "
    "194J(b) (professional fees, other royalty or a s.28(va) sum, 10%) instead "
    "of the bare section, and the correct rate applies directly with no gap.")

_SECTIONS_2026_27: dict[str, TDSSectionRule] = {
    **_SECTIONS_2025_26,
    "194J": replace(_SECTIONS_2025_26["194J"], rate_gap=_194J_RATE_GAP_FROM_2026_27),
    # Restated under the 2025 Act's own provision, s. 397(2)(b)(i)(C); the figure is FY 2025-26's.
    "194Q": replace(_SECTIONS_2025_26["194Q"], no_pan_rate_bps=500),
    # POST-A-591: the three the registry refused for want of a reading, read from the Income-tax Act 2025 s. 393(1) Table Sl. No. 8
    # (docs/compliance/sources/income-tax/income-tax-act-2025.txt) and its s. 393(4) Table, unamended by the Finance Act 2026 (its
    # s. 84 touches Sl. No. 3 and sub-sections (4), (6) and (7) only). The base of each is not a purchase bill (a benefit the client
    # gives, a sale an operator facilitates, a transfer of a digital asset), so a supplier may never carry one
    # (`residency.deduction_section_refusal(on="bill")`) and each is recorded on the TDS register, where the engine computes it.
    # s. 393(1)(a) deducts "on the entire amount ... where the amount or aggregate of amounts exceeds the threshold limit".
    "194R": TDSSectionRule(
        20_000_00, 1000, 1000, aggregate_threshold_paise=20_000_00,
        register_note=("Sl. No. 8(iv) binds a SPECIFIED PERSON (s. 402(37)): any payer that is not an individual or HUF, and an "
                  "individual or HUF whose turnover in the year before exceeded one crore (business) or fifty lakh (profession). "
                  "The engine does not know the client's earlier turnover, so it deducts; an individual or HUF payer under those "
                  "limits owes no deduction. A benefit in kind is recorded at its value, and Note 6 requires the tax to be paid "
                  "before the benefit is given where the cash part cannot cover it.")),
    "194O": TDSSectionRule(
        0, 10, 10, no_pan_rate_bps=500,
        register_note=("Sl. No. 8(v) is 0.1% of the GROSS amount of the participant's sale, with no threshold, deducted by the "
                  "e-commerce operator. Section 393(4) Table Sl. No. 11 excuses a participant who is an individual or HUF whose gross "
                  "for the year does not exceed ₹5,00,000 and who has given the operator a PAN or Aadhaar; the engine does not know "
                  "that, so it deducts. Where no PAN is furnished the rate is 5% (s. 397(2)(b)(i)(C)).")),
    "194S": TDSSectionRule(
        10_000_00, 100, 100, aggregate_threshold_paise=10_000_00,
        register_note=("Sl. No. 8(vi) is 1% of the consideration for a virtual digital asset. Section 393(4) Table Sl. No. 12 excuses "
                  "a year's consideration up to ₹10,000, or ₹50,000 where the payer is an individual or HUF with turnover in the "
                  "year before within one crore (business) or fifty lakh (profession) or with no business income; the engine "
                  "applies the ₹10,000, which cannot under-deduct. Note 6 requires the tax to be paid before release where the "
                  "consideration is another asset or in kind.")),
}

#: The first financial year a payee engaged only in operating a call centre is
#: recorded under 194J(a). Protean's 26Q file format gives the 2% code 4JA to
#: "Fees for Technical Services ..., royalty for sale, distribution or exhibition
#: of cinematographic films and call centre (@2%) - Applicable from FY 2020-21
#: onwards"; the 1961 Act's last proviso to s. 194J(1) is the rule, and the
#: Income-tax Act 2025 s. 393(1) Table Sl. No. 6(iii).D(a)(iii) from FY 2026-27.
#: This said "2026-27" until 24-12-2026, when the 1961 text was read (POST-A-732).
CALL_CENTRE_IN_194J_A_FROM_FY = "2020-21"


def call_centre_is_in_the_2_percent_limb(fy: str | None = None) -> bool:
    """Whether a call-centre operator's fee is recorded under 194J(a) in this year."""
    return (fy or current_fy()) >= CALL_CENTRE_IN_194J_A_FROM_FY

_FY_2026_27 = FYTDSRates(fy="2026-27", verified=True, sections=_SECTIONS_2026_27)

TDS_RATES_BY_FY: dict[str, FYTDSRates] = {
    "2020-21": _FY_2020_21,
    "2021-22": _FY_2021_22,
    "2022-23": _FY_2022_23,
    "2023-24": _FY_2023_24,
    "2024-25": _FY_2024_25,
    "2025-26": _FY_2025_26,
    "2026-27": _FY_2026_27,
}

#: THE FIRST FINANCIAL YEAR §206C(1H) DOES NOT REACH (SALES-32).
#:
#: TCS on the sale of goods ceased to operate from 01-04-2025: the seller no
#: longer collects 0.1% on receipts above ₹50 lakh and the BUYER deducts under
#: §194Q instead, so the overlap the two sections used to have is resolved in
#: §194Q's favour. Form 27EQ reporting and Form 27D certificates for this item
#: fall away with it. The `"206C"` rate above is the HISTORIC one, kept because
#: a belated or revised 27EQ for FY 2024-25 is still filed at it — the same
#: fork shape as the TDS vocabulary and §206AB.
#:
#: The mechanism, read 17-12-2026 (POST-A-722): the Finance Act 2025 s.72(c)
#: inserted a proviso in s.206C(1H), "nothing contained in the provisions of
#: this sub-section shall apply from the 1st day of April, 2025", and left the
#: sub-section's text in the Act; it was not omitted.
SECTION_206C_1H_CEASED_FROM_FY = "2025-26"

#: THE FIRST FINANCIAL YEAR §194T REACHES (TDS-23).
#:
#: Inserted by the Finance (No. 2) Act 2024 with effect from 01-04-2025, so a
#: firm's payment to its partner before that date carries no §194T at all — a
#: belated or revised 26Q for FY 2024-25 must not acquire one. The same fork
#: shape as `SECTION_206C_1H_CEASED_FROM_FY` above and
#: `tds_validator.SECTION_206AB_OMITTED_FROM_FY`, and named for the same
#: reason: this registry holds only 2025-26 onwards TODAY, so the constraint is
#: currently vacuous, and the moment somebody adds FY 2024-25 for a belated
#: return it stops being. A rule that holds only by accident of which years the
#: dict contains is not a rule.
SECTION_194T_FIRST_FY = "2025-26"

LATEST_VERIFIED_TDS_FY = "2026-27"


def parent_of(section: str, fy: str | None = None) -> str:
    """The SECTION a key belongs to — "194I(a)" -> "194I", "194C" -> "194C".

    Two things key on this and neither may test a name:

      * THE FY AGGREGATE. s.194J's proviso reads "if such sum or, as the case
        may be, the aggregate of the sums credited or paid ... during the
        financial year", and that aggregate is the SECTION's. A vendor moved
        from "194J" to "194J(a)" mid-year must not lose the year's running
        total, or the threshold is re-crossed and the s.200 credit for what
        earlier bills already withheld is stranded.
      * CHALLAN MATCHING. A challan records what somebody typed, and a CA types
        "194J". CLAUDE.md already states this rule for the 2025-Act fork —
        "challan matching accepts BOTH labels in every period" — and a clause
        key is the same problem in miniature.

    THE YEAR AGGREGATE OF s.194J IS NOT THE PARENT'S ALONE (POST-A-722): the
    proviso gives each head its own limit in FY 2025-26 and a director's fee
    none, so the aggregate asks `aggregate_counts`, which starts from this
    function and narrows s.194J.
    """
    rule = tds_rates_for(fy).sections.get((section or "").upper().strip())
    if rule is None:
        return (section or "").upper().strip()
    return rule.parent_section or (section or "").upper().strip()


#: The key a director's remuneration, fees or commission is recorded under (s.194J(1)(ba); 2025 Act s.393(1) Sl. 6(iii)(c)).
DIRECTOR_FEE_KEY = "194J(BA)"


def _fy_from(fy: str | None) -> int:
    """The first calendar year of a financial-year label, or of the current year where none is given."""
    label = fy or current_fy()
    return int(str(label)[:4])


def aggregate_counts(document_section: str, earlier_section: str, fy: str | None = None) -> bool:
    """Whether an earlier payment recorded under `earlier_section` counts toward the year's aggregate a payment under
    `document_section` is judged against, for one payee and one year (POST-A-722).

    Every section but s.194J: the earlier payment counts when both keys belong to one section (`parent_of`), so a supplier moved
    from 194I(b) to 194I(a) keeps the year's running total.

    s.194J, read 17-12-2026:
      * A DIRECTOR'S FEE counts only toward itself. s.194J(1)(ba) has no limit (proviso (B) names clauses (a), (b), (c) and (d)
        only), and the 2025 Act's Sl. 6(iii) gives "(c) of Col. B" a Nil limit apart from the others.
      * FY 2025-26 AND EARLIER: proviso (B) gives each head its own ₹50,000 — "(i) ... fees for professional services ... (ii) ...
        fees for technical services ... (iii) ... royalty ... (iv) ... sum referred to in clause (d)". The keys are coarser than
        the heads: 194J(a) holds technical fees and a film royalty, 194J(b) professional fees, any other royalty and a s.28(va)
        sum. So an earlier payment counts when it is under the same key, or when either is the bare 194J, which could be any
        head. Counting the heads one key holds together can deduct earlier than the Act requires; a film royalty and another
        royalty share one limit in the Act and are counted apart here. `aggregate_note` says both to the CA.
      * FY 2026-27 ONWARDS: the 2025 Act's Sl. 6(iii) gives one "₹ 50,000" "for (a), (b), (d) and (e) of Col. B". Whether that is
        one limit for the four or one each, the text does not say; they are added together, which cannot under-deduct, and
        `aggregate_note` says so.
    """
    doc = (document_section or "").upper().strip()
    earlier = (earlier_section or "").upper().strip()
    if parent_of(doc, fy) != parent_of(earlier, fy):
        return False
    if parent_of(doc, fy) != "194J":
        return True
    if DIRECTOR_FEE_KEY in (doc, earlier):
        return doc == earlier
    if _fy_from(fy) >= 2026:
        return True
    return doc == earlier or "194J" in (doc, earlier)


def aggregate_note(section: str, fy: str | None = None) -> str | None:
    """The sentence a CA is shown about how a s.194J year aggregate was counted, or None where nothing needs saying."""
    key = (section or "").upper().strip()
    if parent_of(key, fy) != "194J" or key == DIRECTOR_FEE_KEY:
        return None
    if _fy_from(fy) >= 2026:
        return ("Section 393(1) Table Sl. 6(iii) gives one ₹50,000 'for (a), (b), (d) and (e) of Col. B' and does not say whether "
                "it is one limit for the four heads or one each; this payee's technical fees, professional fees, royalty and "
                "non-compete sums are added together, which cannot under-deduct. A director's fee is counted apart.")
    limit = tds_rates_for(fy).sections["194J(B)"].single_threshold_paise   # ₹50,000 from 1-4-2025, ₹30,000 before (FA 2025 s.65)
    from domain.money_sentence import rupee_whole_text
    return (f"For this year each head of section 194J has its own {rupee_whole_text(limit)} (proviso (B)). This payee's earlier payments are counted "
            "under the same clause and under the bare section: 194J(b) holds professional fees, a royalty other than a film's and "
            "a section 28(va) sum, and those are counted together, which can deduct before the Act requires; a film royalty under "
            "194J(a) and another royalty under 194J(b) share one limit in the Act and are counted apart.")


def no_pan_floor_bps(section: str, fy: str | None = None) -> int:
    """The least a payee with no PAN is deducted at under this section and year:
    the row's own figure where it has one, the year's floor otherwise."""
    rates = tds_rates_for(fy)
    rule = rates.sections.get((section or "").upper().strip())
    if rule is not None and rule.no_pan_rate_bps is not None:
        return rule.no_pan_rate_bps
    return rates.section_206aa_floor_rate_bps


#: The two sections that charge two rates by WHAT THE PAYMENT IS, and the words for each clause. A bare section says nothing of which.
_CLAUSES_OF = {
    "194I": ("rent", "194I(a), the lower rate: plant, machinery or equipment", "194I(b), the higher: land, a building, furniture or fittings"),
    "194J": ("a fee or royalty", "194J(a), the lower rate: fees for technical services, a royalty for a film, or a payee engaged only in "
             "running a call centre", "194J(b), the higher: professional fees, any other royalty or a section 28(va) sum"),
}


def which_clause(section: str | None) -> str | None:
    """The question a bare section 194I or 194J leaves, or None for a section that says what it is (POST-A-998). Both were withheld at the
    higher rate, with a note, until then."""
    code = (section or "").upper().strip()
    if code not in _CLAUSES_OF:
        return None
    what, low, high = _CLAUSES_OF[code]
    return (f"Section {code} has two rates and this does not say what kind of {what} it is, so the tax cannot be worked out. "
            f"Choose {low}; or {high}.")


def rate_gap_for(section: str, fy: str | None = None) -> str | None:
    """The sentence saying this limb's own rate is not held, or None."""
    rule = tds_rates_for(fy).sections.get((section or "").upper().strip())
    return rule.rate_gap if rule is not None else None


def tds_rates_for(fy: str | None = None) -> FYTDSRates:
    """Rates for the given FY ("2025-26"), defaulting to the current FY, falling
    back to the latest verified year for FYs not seeded yet.

    THE FALLBACK IS NOT SYMMETRIC, AND THE ASYMMETRY IS THE WHOLE POINT.
    For a year AFTER the last one held, last year's figures are the best
    available estimate and the Finance Act usually leaves most of them alone.
    For a year BEFORE it, they are simply the wrong law — and since Finance Act
    2025 RAISED most thresholds, applying today's to an earlier year makes the
    engine answer "nothing due" where tax was due. §194J at ₹40,000 in FY
    2024-25 came back nil against that year's ₹30,000 threshold.

    Under-deduction is the direction that costs: §40(a)(ia) disallows 30% of
    the expenditure (the whole of it for a non-resident under §40(a)(i)), and
    it surfaces at assessment rather than at entry.

    So a year BEFORE the first one held is refused, in words that name it
    (POST-A-998): no tax is worked out for it. A year AFTER the last one held
    takes the last one's, because the Act's own table stands until an Act
    changes it; `rates_are_verified` below is how a caller learns that nobody
    has read whether one did, and `services/tds_register_service.py` raises it
    as a named gap, the same way it already does for §195.
    """
    fy = fy or current_fy()
    if fy in TDS_RATES_BY_FY:
        return TDS_RATES_BY_FY[fy]
    if fy < min(TDS_RATES_BY_FY):
        raise YearNotHeld(fy_rate_gap(fy) or "")
    return TDS_RATES_BY_FY[LATEST_VERIFIED_TDS_FY]


def split_for(section: str | None, fy: str | None = None) -> tuple[date, TDSSectionRule] | None:
    """(the first day of the later row, the row BEFORE that day) where this year changed this key's row on a day inside it, else None.
    `TDSRatesBeforeSplit` lists the years and the days."""
    key = str(section or "").upper().strip()
    split = _split_holding(key, fy)
    return (split.payments_before, split.sections[key]) if split is not None else None


def _split_holding(key: str, fy: str | None) -> TDSRatesBeforeSplit | None:
    rates = TDS_RATES_BY_FY.get(fy or current_fy())
    return next((s for s in (rates.splits if rates is not None else ()) if key in s.sections), None)


def rule_on(section: str | None, fy: str | None, on) -> TDSSectionRule | None:
    """The row in force for a sum credited or paid on `on` (a date or an ISO string): the year's own row, or the earlier one where
    the year split this key and the day is before the split. None for a key the year does not hold."""
    key = str(section or "").upper().strip()
    split = split_for(key, fy)
    if split is not None and str(on)[:10] < split[0].isoformat():
        return split[1]
    return tds_rates_for(fy).sections.get(key)


def split_note(section: str | None, fy: str | None = None) -> str | None:
    """The sentence saying a key was charged at two rates in a year, or None."""
    key = str(section or "").upper().strip()
    split = split_for(key, fy)
    if split is None:
        return None
    day, before = split
    after = tds_rates_for(fy).sections[key]
    holding = _split_holding(key, fy)
    act = holding.act if holding is not None else ""
    if before.not_in_force:
        return (f"Section {key} begins on {day.day} {day.strftime('%B %Y')} ({act}): nothing is deducted from a sum credited or paid "
                "before that day, and it still counts toward the year's limit.")
    return (f"FY {fy or current_fy()} has two rates for section {key}: {_rates_words(before)} on a sum credited "
            f"or paid before {day.day} {day.strftime('%B %Y')} and {_rates_words(after)} from that day ({act}). "
            "Each sum bears the rate of its own day.")


def _rates_words(rule: TDSSectionRule) -> str:
    """ "5%", or "1% or 2%" for a section whose rate depends on who is paid."""
    from domain.money_text import percent_text
    first, second = percent_text(rule.individual_rate_bps), percent_text(rule.company_rate_bps)
    return first if first == second else f"{first} or {second}"


MONTHLY = "month"


def is_monthly(section: str | None, fy: str | None = None) -> bool:
    """Whether a section's aggregate is a MONTH's (s.194-I rent, POST-A-723) rather than the financial year's."""
    rule = tds_rates_for(fy).sections.get(str(section or "").upper().strip())
    return bool(rule is not None and rule.aggregate_period == MONTHLY)


def month_key(on) -> str:
    """The calendar month a date falls in, as "YYYY-MM": the key a month-period aggregate is kept under."""
    return str(on)[:7]


def month_bounds(key: str) -> tuple[str, str]:
    """The first and last day of a "YYYY-MM" month, as ISO dates."""
    import calendar
    year, month = int(key[:4]), int(key[5:7])
    return f"{key}-01", f"{key}-{calendar.monthrange(year, month)[1]:02d}"


def aggregation_window(section: str | None, on, fy: str | None = None) -> tuple[str, str] | None:
    """The days a section's aggregate adds up for a payment on `on`: the calendar month for a month-period section (s.194-I), or None,
    which tells the caller to use the financial year as it always has. One place, so the typed-deduction register and the bill path
    cannot measure rent over different periods."""
    if not is_monthly(section, fy):
        return None
    return month_bounds(month_key(on))


def rates_are_verified(fy: str | None = None) -> bool:
    """Whether this year's figures were confirmed against its own Finance Act.

    False both for a year the registry does not hold at all — where
    `tds_rates_for` silently substituted another year's — and for one held but
    carried forward unverified (FY 2026-27 until 06-12-2026). Deliberately the same
    signature and the same meaning as `section_195_rates.rates_are_verified`,
    because a caller should not have to remember which side of the resident /
    non-resident line it is on to ask the same question.

    A caller CANNOT accidentally ask about the year that was substituted: this
    reads the map directly rather than going through `tds_rates_for`.
    """
    entry = TDS_RATES_BY_FY.get(fy or current_fy())
    return bool(entry and entry.verified)


def fy_rate_gap(fy: str | None = None) -> str | None:
    """The sentence naming what could not be confirmed for this year, or None.

    Three sentences, because they are three problems. A year before the first one
    held has no figure (`tds_rates_for` refuses it); a year after the last one
    held is at the Act's rates as they were last read; a year held
    but unverified is this year's own table, carried forward and not yet read
    against the Act.
    """
    key = fy or current_fy()
    entry = TDS_RATES_BY_FY.get(key)
    if entry is None:
        if key < min(TDS_RATES_BY_FY):
            return (f"TDS rates and limits for FY {key} are not held, so no tax is worked out for it. The years held are FY {min(TDS_RATES_BY_FY)} to "
                    f"FY {max(TDS_RATES_BY_FY)}.")
        return (f"The Finance Act for FY {key} has not been read here. This is worked at the rates and limits of FY {LATEST_VERIFIED_TDS_FY}, which "
                f"stand until an Act changes them. Check them against that year's Finance Act before the tax is paid.")
    if not entry.verified:
        return (f"TDS rates for FY {key} were carried forward from FY "
                f"{LATEST_VERIFIED_TDS_FY} and have not been read against that "
                f"year's Finance Act. Confirm before filing.")
    return None


# ── Quarterly return calendar (IT Rules, Rule 31A) ───────────────────────────

def quarter_dates(fy: str, quarter: str) -> tuple[str, str, str]:
    """(period_start, period_end, filing_due_date) for a 24Q/26Q quarter of the
    given FY — computed from the FY string, valid for ANY year (the previous
    table was pinned to FY 2025-26's literal dates, audit F17).

    Due dates per Rule 31A: Q1 → 31 Jul, Q2 → 31 Oct, Q3 → 31 Jan, Q4 → 31 May
    (NOT "31 April": the month following Q4's March end has 30 days, and the
    rule itself gives Q4 two extra months — the one place the simplified
    "31st of the month following the quarter" summary in CLAUDE.md cannot be
    taken literally, since it names a date that does not exist).
    """
    start_year = int(fy[:4])
    end_year = start_year + 1
    table = {
        "Q1": (f"{start_year}-04-01", f"{start_year}-06-30", f"{start_year}-07-31"),
        "Q2": (f"{start_year}-07-01", f"{start_year}-09-30", f"{start_year}-10-31"),
        "Q3": (f"{start_year}-10-01", f"{start_year}-12-31", f"{end_year}-01-31"),
        "Q4": (f"{end_year}-01-01", f"{end_year}-03-31", f"{end_year}-05-31"),
    }
    if quarter not in table:
        raise ValueError(f"Unknown TDS quarter '{quarter}' (expected Q1-Q4)")
    return table[quarter]
