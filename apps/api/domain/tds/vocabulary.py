"""
Which Act names a TDS form and section, for a given period — both, for ever.

WHY THIS EXISTS

The Income-tax Act 2025, with the Income-tax Rules 2026 (CBDT Notification
22/2026 of 20-03-2026, G.S.R. 198(E), plus a corrigendum), took effect on
1 April 2026 and renumbered every TDS statement, every certificate and every
charging section. What moved for the TDS payments this product works out is the
LABEL a payment is reported under. The rates of TAX COLLECTED at source did move:
the Finance Act 2026 s. 85 made most of the s. 394 Table 2% (POST-A-732).

That makes the failure quiet and expensive. `domain/tds/section_rates.py` holds
entirely correct numbers under keys that are now obsolete for current periods;
`domain/payroll/form24q.py` emitted `section="192"` on a statement that, for a
2026-27 event, must say 392 and must be Form 138. A return filed under the old
form number is REJECTED at validation, and an old section code draws a
processing error and a correction statement.

THIS IS NOT A MIGRATION, AND THAT IS THE WHOLE DESIGN

The transition is by EVENT — the credit or the payment, WHICHEVER IS EARLIER —
not by filing date. Commencement does not disturb obligations that arose under
the 1961 Act. So a belated or revised Q4 FY 2025-26 statement filed today is
still Form 24Q, citing s. 192, and will be for as long as anyone can file it.

Both vocabularies are therefore permanent. Nothing here replaces anything; the
module answers "which set of names applies to THIS period" and carries both.
Rekeying section_rates.py would destroy the older half and is explicitly not the
fix.

THE FY BOUNDARY AND THE EVENT RULE AGREE, AND THAT IS WORTH SAYING

Commencement falls on 1 April 2026, which is exactly a financial-year boundary.
So every event in FY 2025-26 is before it and every event in FY 2026-27 is after
it: a whole return is always on one side. `act_for_fy` is therefore sound rather
than an approximation, and `act_for_date` is the definition it is derived from.
A bill credited 25-03-2026 and paid 10-04-2026 has its event on 25 March — the
earlier of the two — which is FY 2025-26, which is the 1961 Act, and the two
rules return the same answer for the same reason.

THE PAYMENT CODES (25-09-2026, completed 23-12-2026)

The 2025 Act's TDS statements carry a NUMERIC PAYMENT CODE, 1001 to 1067, on
every row, one for each entry of the s. 393 table. A wrong code is accepted and
is wrong, so none is guessed. They are read from a primary source: the
file-format specification Protean (formerly NSDL) publishes for Forms 138, 140
and 144, whose Annexure 2 states "Nature of Payment | Section | Section code to
be used in the return" (docs/compliance/sources/protean/). `payment_code_for()`
is the answer for a section with one code. Where a section has two or three, the
fact that decides is one the CA states (`domain/tds/payment_kind.py`), and
`domain/tds/deductee_payment_code.py` puts the two together for one row. The TCS
codes are a separate block, on Form 143, and are `domain/tcs/heads.py` (POST-A-590).

The old-to-new SECTION mapping is also ONE-WAY, deliberately. The 194-series
collapsed into the THREE Tables of s. 393: sub-section (1), payments to a
resident (194C, 194J, 194H and most of their neighbours, and s. 193); sub-section
(2), payments to a non-resident; and sub-section (3), payments to any person
(winnings, lottery commission, cash withdrawals, a partner's remuneration). Until
POST-A-732 every 194 code answered 393(1), so a partner's row on a FY 2026-27
statement cited the wrong sub-section beside its right payment code, 1067. A
reverse lookup would have to invent which section was meant, so
`section_1961_for` exists only for the codes that are genuinely one-to-one and
refuses 393(1) and 393(3) outright.

WHAT IS NOT RENUMBERED

ITR-1 to ITR-7 are unaffected this season. CBDT notified them for AY 2026-27 on
30-03-2026 under the 1961 Act, because AY 2026-27 covers FY 2025-26. The 2025
Act reaches income-tax RETURNS in 2027, for tax year 2026-27, so nothing in
domain/income_tax/ changes here.

Due dates are unchanged — 31 Jul / 31 Oct / 31 Jan / 31 May.
services/compliance_engine.py remains the single source for them.

Verified 2026-09-04; see docs/compliance/03-income-tax-and-tds.md.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

from dataclasses import dataclass
from datetime import date

#: The day the Income-tax Act 2025 and the Income-tax Rules 2026 took effect.
#: Deliberately a date and not an FY label: the statute commences on a day, and
#: the transition rule is about an EVENT falling on one side of it.
COMMENCEMENT = date(2026, 4, 1)

ACT_1961 = "1961"
ACT_2025 = "2025"

#: What a statement is ABOUT. Stable across both Acts — the return kinds did not
#: change, only their numbers — so this is what callers key on rather than a
#: form number that is only right for half of history.
SALARY = "salary"
RESIDENT_NON_SALARY = "resident_non_salary"
NON_RESIDENT = "non_resident"
TCS = "tcs"

STATEMENT_KINDS = (SALARY, RESIDENT_NON_SALARY, NON_RESIDENT, TCS)

_STATEMENT_FORMS: dict[str, dict[str, str]] = {
    ACT_1961: {SALARY: "24Q", RESIDENT_NON_SALARY: "26Q",
               NON_RESIDENT: "27Q", TCS: "27EQ"},
    # Rule 219 prescribes 138 under ss. 392 and 393(1); 140 under s. 397;
    # 144 under s. 397(3)(b).
    ACT_2025: {SALARY: "138", RESIDENT_NON_SALARY: "140",
               NON_RESIDENT: "144", TCS: "143"},
}

#: What a certificate is FOR, same reasoning as the statement kinds.
SALARY_CERTIFICATE = "salary_certificate"
NON_SALARY_CERTIFICATE = "non_salary_certificate"
COLLECTION_CERTIFICATE = "collection_certificate"
TAX_CREDIT_STATEMENT = "tax_credit_statement"
NO_DEDUCTION_DECLARATION = "no_deduction_declaration"

CERTIFICATE_KINDS = (SALARY_CERTIFICATE, NON_SALARY_CERTIFICATE, COLLECTION_CERTIFICATE,
                     TAX_CREDIT_STATEMENT, NO_DEDUCTION_DECLARATION)

_CERTIFICATE_FORMS: dict[str, dict[str, str]] = {
    ACT_1961: {SALARY_CERTIFICATE: "16", NON_SALARY_CERTIFICATE: "16A", COLLECTION_CERTIFICATE: "27D",
               TAX_CREDIT_STATEMENT: "26AS",
               # Two separate forms under the 1961 Act: 15G for the general
               # case, 15H for senior citizens. The 2025 Act merges them.
               NO_DEDUCTION_DECLARATION: "15G/15H"},
    ACT_2025: {SALARY_CERTIFICATE: "130", NON_SALARY_CERTIFICATE: "131", COLLECTION_CERTIFICATE: "133",
               TAX_CREDIT_STATEMENT: "168", NO_DEDUCTION_DECLARATION: "121"},
}

#: The form in which an EMPLOYEE furnishes to one employer the salary another employer paid them in the year and the tax it deducted:
#: (the form, the rule that prescribes it, the provision that makes the employer take it into account). Rule 26A(1) of the Income-tax
#: Rules 1962 names Form No. 12B under s. 192(2); rule 204(1) of the Income-tax Rules 2026 names Form No. 122 under s. 392(4) of the
#: 2025 Act (both read 25-12-2026, docs/compliance/sources/income-tax/). Not a certificate, so it is not a certificate kind.
_OTHER_EMPLOYER_PARTICULARS: dict[str, tuple[str, str, str]] = {
    ACT_1961: ("Form 12B", "Rule 26A", "section 192(2)"),
    ACT_2025: ("Form 122", "rule 204 of the Income-tax Rules 2026", "section 392(4) of the Income-tax Act 2025"),
}

#: THE PART A CALLER MUST NOT MISS. Two certificates did not merely change
#: number, they changed SHAPE — so a caller that swaps the label and keeps the
#: old cadence produces a wrong document with a right name.
_CERTIFICATE_NOTES: dict[str, dict[str, str]] = {
    ACT_2025: {
        SALARY_CERTIFICATE:
            "Form 130 has THREE parts (A/B/C), where Form 16 had two. It is "
            "downloaded from the portal, never made here, and is given to the "
            "employee by 15 June after the tax year (Rule 215(1) and (2) of the "
            "Income-tax Rules 2026).",
        NON_SALARY_CERTIFICATE:
            "Form 131 replaces Form 16A and, like it, is issued for each "
            "quarter's statement, within fifteen days of that statement's due "
            "date (Rule 215 of the Income-tax Rules 2026).",
        COLLECTION_CERTIFICATE:
            "Form 133 is given to the buyer for each quarter's statement of tax "
            "collected, within fifteen days of that statement's due date, and is "
            "downloaded from the portal, never made here (Rule 215(1), Table Sl. "
            "No. 4 of the Income-tax Rules 2026).",
        NO_DEDUCTION_DECLARATION:
            "Form 121 MERGES 15G and 15H. There is no longer a separate "
            "senior-citizen form.",
    },
}

#: One-to-one section moves. The 194-series is deliberately absent: it collapsed
#: into the three Tables of s. 393, so it is handled by `_section_194_series`
#: below and has no reverse.
_SECTION_2025_ONE_TO_ONE: dict[str, str] = {
    "192": "392",     # salary
    "195": "393(2)",  # payments to non-residents. NOT s. 400 — see the module
                      # docstring in domain/tds/section_195.py and the
                      # correction recorded in the compliance doc.
    "206C": "394",    # TCS
    "139": "263",     # return of income (not a TDS section; carried because the
                      # obligation engine names it and the same rule governs)
}

SECTION_194_SERIES_2025 = "393(1)"
SECTION_ANY_PERSON_2025 = "393(3)"

#: WHICH OF s. 393's THREE TABLES A 1961-ACT SECTION WENT TO, read row by row from the Income-tax Act 2025 s. 393(1), (2) and (3)
#: (docs/compliance/sources/income-tax/income-tax-act-2025.txt) on 24-12-2026, and agreeing with the "Section" column the Protean
#: specification prints beside each payment code. "Any person" and "a non-resident" are the payee the sub-section itself names.
_SECTIONS_OF_393: dict[str, tuple[str, ...]] = {
    # "to a resident": Table Sl. Nos. 1 to 8.
    SECTION_194_SERIES_2025: (
        "193", "194", "194A", "194C", "194D", "194DA", "194H", "194I", "194IA", "194IB", "194IC", "194J", "194K", "194LA", "194M",
        "194O", "194P", "194Q", "194R", "194S"),
    # "to any person": Sl. 1 and 2 winnings, 3 horse race, 4 lottery commission, 5 cash withdrawn, 6 the s. 80CCA(2)(a) amount, 7 a partner.
    SECTION_ANY_PERSON_2025: ("194B", "194BA", "194BB", "194EE", "194G", "194N", "194T"),
    # "to a non-resident": Sl. 1 sportsmen, 5 an infrastructure debt fund, 2 to 4 the approved borrowings.
    "393(2)": ("194E", "194LB", "194LC"),
}
_SECTION_OF_393 = {code: section for section, codes in _SECTIONS_OF_393.items() for code in codes}


def _section_in_393(code: str) -> str | None:
    """The sub-section of s. 393 one 1961-Act key went to, or None where this module does not hold it. A key's limb ("194J(BA)") and its
    hyphen ("194-IA") are read off before the lookup, because they never decide the Table. 194LBA, 194LBB and 194LBC are absent on purpose:
    each reaches a resident under sub-section (1) and a non-resident under (2), and the section alone does not say which."""
    return _SECTION_OF_393.get(code.split("(")[0].replace("-", "").strip())

#: The numeric TDS payment codes the 2025 Act's statements carry (194T is 1067,
#: confirmed in the specification read). The RANGE is known; the FULL mapping is
#: not held. The TCS codes (1068 to 1092) are `domain/tcs/heads.py`, and this
#: constant says nothing about them. See payment_code_position().
PAYMENT_CODE_RANGE = (1001, 1067)

#: THE PART OF THE TABLE THAT IS NOW HELD (25-09-2026), read from a PRIMARY
#: SOURCE rather than the Act's own text — [P]-graded, not [S]: the file-format
#: specification NSDL/Protean publishes for the RENUMBERED statements (Form
#: 138/140/144, "Q1 to Q3/Q4 Version 1.1/1.2, for Tax Year 2026-27 onwards"),
#: whose own "Annexure 2" is titled "Nature of Payment | Section | Section code
#: to be used in the return" and states the s. 393 table entry beside each
#: payment code. Fetched by the owner and read directly, not a search-engine
#: summary of the Act — the same [P] grade GST-32's IRP validations carry.
#:
#: ONLY THE UNAMBIGUOUS ENTRIES ARE HERE. Several 1961-Act keys this registry
#: already holds turned out to split FURTHER under the 2025 Act's own table —
#: a fact no rate difference had exposed, because the split is about which
#: NUMBER goes on the line, not what is withheld:
#:
#:   * "192" resolves ONE of three codes by who the DEDUCTOR is, in the
#:     Annexure's words 1001 "Govt. employees other than Union Govt. employees",
#:     1002 "employees other than Govt. employees" and 1003 "Union Govt.
#:     employees". A client's kind is recorded for every client and none of
#:     the kinds is a government, so 1002 is read off the record (POST-A-998).
#:   * "194A", "194J(B)", "194B", "194R" and "194S" each reach more than one
#:     row, by a fact about the payment the CA states (POST-B-133): the kinds and
#:     their codes are `domain/tds/payment_kind.py`, and a row that states none
#:     says which fact is missing. A director's fee has its own key since
#:     POST-A-722, "194J(BA)", at 1028; "194J(A)" (technical services) has no split.
#:   * "206C" is TCS, reported on Form 143/27EQ, whose codes are `domain/tcs/heads.py`.
#:
#: THE WHOLE OF ANNEXURE 2 HAS NOW BEEN READ (23-12-2026) for Forms 138, 140 and
#: 144, from the files dated 22-07-2026 and the corrections of 04-08-2026 stored
#: under docs/compliance/sources/protean/. Every section this product can put on
#: one of those statements is answered here, by its kind, or by a named reason.
#:
#: "194C" is the one confirmed entry that needs a SECOND fact — which rate
#: applied — because the table's own two rows (1023 individual/HUF contractor,
#: 1024 other) are exactly the individual_rate_bps / company_rate_bps split
#: section_rates.py's "194C" rule already carries. No new fact is needed: the
#: caller passes the rate the engine already resolved.
_PAYMENT_CODES_CONFIRMED: dict[str, str] = {
    "192A": "1004",    # "Any payment of accumulated balance due to an employee"
                        # — s.392(7). Form 140 Annexure 2.
    "192": "1002",     # "Payments made to employees other than Govt. employees"
                        # — Form 138 Annexure 2. See the note above.
    "193": "1019",      # "Any income by way of Interest on securities" —
                         # s.393(1) Table Sl. No. 5(i). Form 140 Annexure 2.
    "194": "1029",       # "Any dividends (including on preference shares)
                         # declared." — s.393(1) Table Sl. No. 7.
    "194D": "1005",      # "Commission or brokerage - insurance" — s.393(1)
                         # Table Sl. No. 1(i). s.194D's own heading is
                         # "Insurance commission"; this is that limb, not
                         # s.194H's.
    "194G": "1063",      # "...credited or paid to a person, who is or has been
                         # stocking, distributing, purchasing or selling
                         # lottery tickets, by way of commission..." —
                         # s.393(3) Table Sl. No. 4.
    "194H": "1006",      # "Commission or Brokerage - others" — s.393(1) Table
                         # Sl. No. 1(ii); the non-insurance limb 194D's own
                         # code is not.
    "194I(A)": "1008",   # "Rent on machinery etc.- specified person" —
                         # s.393(1) Table Sl. No. 2(ii).D(a).
    "194I(B)": "1009",   # "Rent other than machinery etc.- specified person" —
                         # s.393(1) Table Sl. No. 2(ii).D(b).
    "194J(A)": "1026",   # "...(a) fees for technical services (not being a
                         # professional services); or (b) royalty [for
                         # cinematograph films]; or (c) [a call-centre
                         # operator]" — s.393(1) Table Sl. No. 6(iii).D(a).
    "194J(BA)": "1028",  # A director's remuneration, fees or commission —
                         # s.393(1) Table Sl. No. 6(iii), Col. B (c), at the
                         # D(b) rate; the Annexure's own code for it (see
                         # "194J(B)" above). Its own key since POST-A-722.
    "194LA": "1012",     # "Payment of Compensation on Acquisition of Certain
                         # Immovable Property" — s.393(1) Table Sl. No. 3(iii).
    "194Q": "1031",      # "Any sum for purchase of any goods" — s.393(1)
                         # Table Sl. No. 8(ii).
    "194K": "1013",      # "Income payable to a resident assessee in respect of Units
                         # of a specified Mutual Fund..." — s.393(1) Table Sl. No. 4(i).
    "194O": "1035",      # "Sale of goods or provision of services by an e-commerce
                         # participant, facilitated by an e-commerce operator..." —
                         # s.393(1) Table Sl. No. 8(v).
    "194T": "1067",      # "Any sum in the nature of salary, remuneration,
                         # commission, bonus or interest paid to a partner of
                         # the firm..." — s.393(3) Table Sl. No. 7.
}

#: WHY EACH SECTION THAT SPLITS FURTHER IS NOT ANSWERED, in the words the
#: statement and the keying sheet show (TDS-31). These two were comments and
#: are sentences now, because a row that says only "no code is held" sends the
#: CA to look up a table, where saying WHICH fact is missing sends them to the
#: deductee's own record — and one shared paragraph is how two different
#: reasons come to read as one. Each states the table's own split (Annexure 2
#: of the Protean specification, see `_PAYMENT_CODES_CONFIRMED`) and what this
#: product does not record that would settle it.
_PAYMENT_CODE_SPLITS: dict[str, str] = {
    "194A": ("Interest takes one of three payment codes: 1020 (paid by a bank, "
             "a co-operative bank or on a post office deposit, to a senior "
             "citizen), 1021 (the same, to anyone else) or 1022 (paid by anyone "
             "else). Which it is has not been recorded: state it on the supplier, "
             "or on the deduction where it was typed on the TDS screen."),
    "194J(B)": ("s.194J(b) takes code 1027 for a professional fee or a sum for not "
                "competing, and the list gives a royalty other than a film's no "
                "code. Which it is has not been recorded: state it on the supplier, "
                "or on the deduction where it was typed on the TDS screen."),
    # "...winnings...from (a) any lottery; or (b) crossword puzzle; or (c) card game...; or (d) gambling or betting..." — s.393(3)
    # Table Sl. No. 1, and its Note 2. It answered 1058 with a note until POST-A-998.
    "194B": ("Winnings take code 1058 in money and 1059 in kind (or where the money "
             "does not cover the tax). Which they were has not been recorded: state "
             "it on the deduction."),
    "194R": ("A benefit or perquisite takes code 1033 in money and 1034 in kind (or "
             "where the money does not cover the tax). Which it was has not been "
             "recorded: state it on the deduction."),
    "194S": ("Consideration for a virtual digital asset takes code 1037 in money and "
             "1038 in kind or in exchange. Which it was has not been recorded: "
             "state it on the deduction."),
    # The bare parent sections hold both limbs, and a payment recorded under
    # the bare section has not said which one it is — the same reason
    # section_rates.py withholds at the higher rate for it.
    "194I": ("s.194I resolves to 1008 (plant, machinery or equipment) or 1009 "
             "(land, building or furniture) by the clause, and a payment "
             "recorded under the bare section has not said which. Record the "
             "clause as 194I(a) or 194I(b) on the supplier."),
    "194J": ("s.194J resolves to 1026 (technical services, a film royalty or a "
             "call-centre operator) or to 1027/1028 "
             "(professional fee / director's remuneration) by the clause, and "
             "a payment recorded under the bare section has not said which. "
             "Record the clause as 194J(a), 194J(b) or 194J(ba) on the "
             "supplier."),
}

#: "194C" alone needs a second fact (see the module comment above): which of
#: TDSSectionRule's two rates applied. Keyed on the exact bps the engine
#: resolves with, so a caller passing anything else is a caller passing the
#: wrong number, not this table being incomplete.
_PAYMENT_CODE_194C_BY_RATE_BPS: dict[int, str] = {
    100: "1023",  # "...if contractor is individual or Hindu undivided family"
                  # — s.393(1) Table Sl. No. 6(i).D(a).
    200: "1024",  # "...if contractor is a person other than individual or
                  # Hindu undivided family" — s.393(1) Table Sl. No. 6(i).D(b).
}


class VocabularyError(ValueError):
    """A form or section that cannot be named for the period asked about."""


def act_for_date(event_date: date) -> str:
    """Which Act governs an event on this date.

    The event is the CREDIT OR THE PAYMENT, WHICHEVER IS EARLIER — the caller
    decides which that was; this only says which side of commencement it falls.
    """
    return ACT_2025 if event_date >= COMMENCEMENT else ACT_1961


def act_for_fy(fy_label: str) -> str:
    """Which Act governs a whole financial year.

    Sound rather than approximate: commencement is 1 April 2026, exactly an FY
    boundary, so no financial year straddles it. Derived from act_for_date on
    the year's first day so there is one rule and not two.
    """
    try:
        start_year = int(str(fy_label).split("-")[0])
    except (ValueError, AttributeError, IndexError) as _cause:
        raise VocabularyError(
            f"{fy_label!r} is not a financial year label. Use YYYY-YY, the form "
            f"core.ist_clock.normalise_fy_label produces.") from _cause
    return act_for_date(date(start_year, 4, 1))


def statement_form(kind: str, *, fy_label: str | None = None,
                   event_date: date | None = None) -> str:
    """The form number for a statement of `kind` in that period.

    Exactly one of fy_label or event_date. Refusing both-or-neither rather than
    picking a default: a form number silently derived from today's date is the
    failure this module exists to end — it would file a 2025-26 belated return
    on Form 138.
    """
    act = _act_from(fy_label, event_date)
    try:
        return _STATEMENT_FORMS[act][kind]
    except KeyError as _cause:
        raise VocabularyError(
            f"{kind!r} is not a statement kind. It is one of "
            f"{', '.join(STATEMENT_KINDS)}.") from _cause


#: Which rule names each statement's form (read 18-12-2026 IST in the stored Rules). The 1962 Rules' rule 31A(1): (a) Form 24Q for
#: salary; (b)(i) Form 27Q for a deductee who is a non-resident (not a company), a foreign company or a resident but not ordinarily
#: resident; (b)(ii) Form 26Q for every other deductee. Rule 31AA governs the TCS statement, Form 27EQ. The 2026 Rules' rule
#: 219(1), its Table: Sl. No. 1 Form 138, Sl. No. 2 Form 144 (the same non-resident class), Sl. No. 3 Form 140 (every other
#: deductee), Sl. No. 4 Form 143 (TCS). Until 18-12-2026 the product cited "Rule 31A(4)", which is the particulars a deductor
#: records, not which form a deduction goes on.
_STATEMENT_RULES = {
    ACT_1961: {SALARY: "Rule 31A(1)(a)", NON_RESIDENT: "Rule 31A(1)(b)(i)", RESIDENT_NON_SALARY: "Rule 31A(1)(b)(ii)",
             TCS: "Rule 31AA"},
    ACT_2025: {SALARY: "rule 219(1), Table Sl. No. 1", NON_RESIDENT: "rule 219(1), Table Sl. No. 2",
             RESIDENT_NON_SALARY: "rule 219(1), Table Sl. No. 3", TCS: "rule 219(1), Table Sl. No. 4"},
}


def statement_rule(kind: str, *, fy_label: str | None = None, event_date: date | None = None) -> str:
    """The rule that puts a statement of `kind` on its form in that period: the 1962 Rules' rule 31A(1) (31AA for TCS) up to
    tax year 2025-26, the 2026 Rules' rule 219(1) from 2026-27."""
    act = _act_from(fy_label, event_date)
    try:
        return _STATEMENT_RULES[act][kind]
    except KeyError as _cause:
        raise VocabularyError(
            f"{kind!r} is not a statement kind. It is one of {', '.join(STATEMENT_KINDS)}.") from _cause


def certificate_form(kind: str, *, fy_label: str | None = None,
                     event_date: date | None = None) -> str:
    act = _act_from(fy_label, event_date)
    try:
        return _CERTIFICATE_FORMS[act][kind]
    except KeyError as _cause:
        raise VocabularyError(
            f"{kind!r} is not a certificate kind. It is one of "
            f"{', '.join(CERTIFICATE_KINDS)}.") from _cause


def other_employer_particulars(*, fy_label: str | None = None,
                               event_date: date | None = None) -> tuple[str, str, str]:
    """(form, rule, provision) for the particulars of another employer's salary, by the YEAR the salary belongs to."""
    return _OTHER_EMPLOYER_PARTICULARS[_act_from(fy_label, event_date)]


def certificate_note(kind: str, *, fy_label: str | None = None,
                     event_date: date | None = None) -> str | None:
    """What ELSE changed about this certificate, beyond its number.

    Returns None where nothing did. Form 130 has three parts where Form 16 had
    two; Form 131 is quarterly exactly as Form 16A was (Rule 215(1) of the 2026
    Rules, Rule 31(3) of the 1962 Rules), and the note says so because an
    earlier one said 16A was annual.
    """
    act = _act_from(fy_label, event_date)
    return _CERTIFICATE_NOTES.get(act, {}).get(kind)


def section_code(section_1961: str, *, fy_label: str | None = None,
                 event_date: date | None = None) -> str:
    """The section a payment is reported under, in that period's vocabulary.

    Takes the 1961-Act section because that is what the rest of the codebase
    holds — section_rates.py is keyed by it, and deliberately stays that way.
    For a 1961-Act period this is the identity; for a 2025-Act period it is the
    forward map, with s. 193 and the 194-series going to the sub-section of
    s. 393 whose Table names the payment.
    """
    code = str(section_1961 or "").strip().upper()
    if not code:
        raise VocabularyError("No section code given.")
    if _act_from(fy_label, event_date) == ACT_1961:
        return code
    if code in _SECTION_2025_ONE_TO_ONE:
        return _SECTION_2025_ONE_TO_ONE[code]
    in_393 = _section_in_393(code)
    if in_393:
        return in_393
    raise VocabularyError(
        f"No 2025-Act section is recorded for {code!r}. The mapping here covers "
        f"s. 192, s. 193, the 194-series, s. 195 and s. 206C; anything else has to "
        f"be read off the Act rather than guessed, because a wrong section code "
        f"on a filed statement is a correction statement, not a rejection.")


def section_1961_for(section_2025: str) -> str:
    """The reverse, where it EXISTS — and a refusal where it does not.

    s. 393(1) has no reverse. The 194-series collapsed into it, so asking which
    of 194C, 194J, 194H and their neighbours a 393(1) line was means inventing
    one. What distinguishes them under the 2025 Act is the numeric payment code,
    which this module does not hold.
    """
    code = str(section_2025 or "").strip()
    if code in (SECTION_194_SERIES_2025, SECTION_ANY_PERSON_2025):
        raise VocabularyError(
            f"s. {code} has no single 1961-Act section: the 194-series "
            "collapsed into it. What distinguishes those payments under the "
            "2025 Act is the numeric payment code, which this module does not "
            "hold — see payment_code_position().")
    for old, new in _SECTION_2025_ONE_TO_ONE.items():
        if new == code:
            return old
    raise VocabularyError(f"No 1961-Act section is recorded for {code!r}.")


@dataclass(frozen=True)
class Gap:
    """Statutory data a human has to supply, named rather than guessed."""
    field: str
    note: str


def payment_code_position() -> Gap:
    """Where the payment code of a 2025-Act statement comes from. For a reader of the vocabulary
    itself (the assistant's brief); a statement says what is missing row by row (`deductee_payment_code.statement_notes`)."""
    lo, hi = PAYMENT_CODE_RANGE
    return Gap(
        field="tds_payment_code",
        note=(f"TDS statements under the Income-tax Act 2025 carry a numeric "
              f"payment code ({lo}-{hi}) for each row, from the table in the "
              f"statement's own file format. {PRODUCT_NAME} fills it from the "
              f"section and, where a section has more than one code, from what the "
              f"payment is recorded as; a row it cannot code says which fact is "
              "missing. Tax collected at source has codes of its own, which come from the "
              "kind of sale recorded on the invoice."),
    )


def payment_code_for(section_1961: str, *, rate_bps: int | None = None,
                     ) -> tuple[str | None, Gap | None]:
    """The s. 393 payment code for one line, where the confirmed subset above
    answers it — `(code, None)` — or `(None, Gap)` naming why not.

    Takes the 1961-Act key this codebase already stores (the same argument
    `section_code()` takes), never the 2025-Act section: s. 393(1) has no
    reverse (`section_1961_for`'s own docstring), so a payment code keyed on
    "393(1)" could not tell 194C from 194J from 194H apart, and the whole
    point of this table is that IT is what does.

    `rate_bps` is required ONLY for "194C", whose two rows split on exactly
    the rate `TDSSectionRule` already resolved (see the module comment on
    `_PAYMENT_CODE_194C_BY_RATE_BPS`) — a caller passing neither the section's
    own individual nor company rate gets a gap naming the mismatch rather than
    a guess at which contractor type was meant.
    """
    code = str(section_1961 or "").strip().upper()
    if code == "194C":
        confirmed = (_PAYMENT_CODE_194C_BY_RATE_BPS.get(rate_bps)
                     if rate_bps is not None else None)
        if confirmed:
            return confirmed, None
        return None, Gap(
            field="tds_payment_code",
            note=(f"s.194C resolves to payment code 1023 (contractor is an "
                  f"individual or HUF) or 1024 (any other contractor) by "
                  f"WHICH RATE applied, and {rate_bps!r} is neither the 1% "
                  f"nor the 2% this section's own registry entry carries. "
                  f"Read the code off the current Rules."))
    confirmed = _PAYMENT_CODES_CONFIRMED.get(code)
    if confirmed:
        return confirmed, None
    split = _PAYMENT_CODE_SPLITS.get(code)
    if split:
        return None, Gap(
            field="tds_payment_code",
            note=(f"No payment code is filled in for s.{code}. {split} Read "
                  f"the code off the current Rules and enter it on the portal."))
    return None, Gap(
        field="tds_payment_code",
        note=(f"No confirmed s.393 payment code is held for {code or '(blank)'!r}. "
              f"Read it off the statement's own file format and enter it on the portal."))


@dataclass(frozen=True)
class Vocabulary:
    """Every name that applies to one period, resolved once.

    A bundle rather than repeated lookups so a caller cannot accidentally mix
    halves — naming a statement Form 138 and then citing s. 192 on its lines is
    exactly the mistake this module exists to prevent, and it is only possible
    if the two are resolved separately.
    """
    act: str
    fy_label: str | None

    @property
    def is_2025_act(self) -> bool:
        return self.act == ACT_2025

    @property
    def act_name(self) -> str:
        return ("Income-tax Act, 2025" if self.is_2025_act
                else "Income-tax Act, 1961")

    def statement(self, kind: str) -> str:
        return _STATEMENT_FORMS[self.act][kind]

    def certificate(self, kind: str) -> str:
        return _CERTIFICATE_FORMS[self.act][kind]

    def note_for(self, kind: str) -> str | None:
        return _CERTIFICATE_NOTES.get(self.act, {}).get(kind)

    def section(self, section_1961: str) -> str:
        return section_code(section_1961, fy_label=self.fy_label) \
            if self.fy_label else _forward_section(self.act, section_1961)

    def payment_code(self, section_1961: str, *, rate_bps: int | None = None,
                     ) -> tuple[str | None, Gap | None]:
        """The s. 393 payment code for one deductee line, or None with why not.

        A 1961-Act period has no such code at all — the old forms cite the
        alphabetic section code `section()` already resolves, never a numeric
        one — so this always answers `(None, None)` there rather than a Gap:
        nothing is missing, because nothing is asked for.
        """
        if not self.is_2025_act:
            return None, None
        return payment_code_for(section_1961, rate_bps=rate_bps)


def vocabulary_for(fy_label: str) -> Vocabulary:
    return Vocabulary(act=act_for_fy(fy_label), fy_label=fy_label)


def _forward_section(act: str, section_1961: str) -> str:
    code = str(section_1961 or "").strip().upper()
    if act == ACT_1961:
        return code
    if code in _SECTION_2025_ONE_TO_ONE:
        return _SECTION_2025_ONE_TO_ONE[code]
    in_393 = _section_in_393(code)
    if in_393:
        return in_393
    raise VocabularyError(f"No 2025-Act section is recorded for {code!r}.")


def _act_from(fy_label: str | None, event_date: date | None) -> str:
    if (fy_label is None) == (event_date is None):
        raise VocabularyError(
            "Give exactly one of fy_label or event_date. Defaulting to today "
            "would file a belated FY 2025-26 statement on a 2025-Act form, "
            "which is the failure this module exists to prevent.")
    if event_date is not None:
        return act_for_date(event_date)
    assert fy_label is not None                                    # exactly one of the two was given
    return act_for_fy(fy_label)
