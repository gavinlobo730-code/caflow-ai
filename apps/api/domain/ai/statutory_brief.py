"""The statutory facts the assistant is briefed with — generated from the registries
the engines compute with, for the year it is NOW, under both Acts (ai-19).

WHAT WAS WRONG
    Only the TDS block of the assistant's prompt was generated. The income-tax
    slabs, the §87A rebate, the surcharge ladder, the e-invoice threshold and the
    registration thresholds were typed text for FY 2025-26, and the prompt itself
    was a module-level string built ONCE at import — so on a Render process that
    stays up across 1 April it kept introducing a financial year that had ended.
    Meanwhile the Income-tax Act 2025 and the Income-tax Rules 2026 took effect on
    01-04-2026 and renumbered every TDS statement, certificate and charging
    section, and neither the assistant nor the copilot prompt knew. For a payment
    made on 15 May 2026 the chat cited the 1961 Act's section, which that Act's
    successor does not contain — while `domain/tds/vocabulary` held the whole
    mapping and the product's own TDS return already used it.

    A CA asking "what is the section for this payment" was therefore answered
    from last year's prose by a product whose own engine had moved on: the same
    shape as the wrong Q4 deadline and the Rs 30,000 §194J threshold that
    `tests/test_system_prompts_agree_with_the_code.py` was written for.

THE RULE
    Every number, label and date below is READ FROM A REGISTRY at call time, so a
    change to the registry changes the prompt with no other edit:

      * slabs, rebate, standard deduction, surcharge, cess  <- `statutory_rates`
      * the year's verification status                      <- `fy_rate_gap`
      * form and section labels under both Acts             <- `domain/tds/vocabulary`
      * the e-invoice threshold ladder and its status       <- `domain/gst/irn_scope`
      * which Act an event falls under                      <- `vocabulary.act_for_date`

    The financial year is read from the IST clock on every call, never held in a
    constant, and a year the registry does not hold SAYS so in the registry's own
    sentence instead of being answered from another year's figures.

WHAT IS DELIBERATELY NOT GENERATED, AND SAID SO IN THE PROMPT
    * **A 2025-Act section number nobody confirmed.** The vocabulary maps TDS, TCS and the statements and certificates, and
      `domain/income_tax/act_2025` maps the rest of the 1961 Act row by row, using only a row whose heading the 2025 Act itself
      confirms. The standing brief gives the sections a CA asks about most (`_SECTIONS_ASKED`) and `section_brief` adds the ones a
      question names; where a row is not confirmed the model is told to say so, never to guess (POST-C-024).

    GST registration limits were on this list until 26-12-2026: no text of them was held. `domain/gst/registration_limit` holds them
    now, with what was not checked.

Pure: no database, no model call. `today` is injectable for the tests.
"""
from __future__ import annotations

import calendar
from datetime import date
import re
from typing import Optional

from core import ist_clock
from domain.day_text import day_text
from domain.money_sentence import rupee_whole_text

_CRORE_PAISE = 10_000_000 * 100
_LAKH_PAISE = 100_000 * 100


# ── amounts, written the way a CA writes them ────────────────────────────────

def lakh_label(paise: int) -> str:
    """4_00_000_00 -> '4L', 2_50_000_00 -> '2.5L', 1_00_00_000_00 -> '1Cr'.

    Integer arithmetic. An amount that is not a whole number of tenths of a lakh
    falls back to the full grouped rupee figure rather than a rounded one — a
    slab edge stated approximately is a slab edge stated wrongly.
    """
    if paise >= _CRORE_PAISE and paise % _CRORE_PAISE == 0:
        return f"{paise // _CRORE_PAISE}Cr"
    if paise % _LAKH_PAISE == 0:
        return f"{paise // _LAKH_PAISE}L"
    if paise % (_LAKH_PAISE // 10) == 0:
        tenths = paise // (_LAKH_PAISE // 10)
        return f"{tenths // 10}.{tenths % 10}L"
    return rupee_whole_text(paise, "Rs ")


def _slab_line(slabs) -> str:
    parts, lower = [], 0
    for b in slabs:
        if b.upto_paise is None:
            parts.append(f"above {lakh_label(lower)} {b.rate_percent}%")
        else:
            rate = "Nil" if b.rate_percent == 0 else f"{b.rate_percent}%"
            parts.append(f"{lakh_label(lower) if lower else '0'}-{lakh_label(b.upto_paise)} {rate}")
            lower = b.upto_paise
    return ", ".join(parts)


def _surcharge_line(brackets) -> str:
    ordered = sorted(brackets, key=lambda x: x.above_paise)
    parts = []
    for i, b in enumerate(ordered):
        if i + 1 < len(ordered):
            parts.append(f"{b.rate_percent}% ({lakh_label(b.above_paise)}-"
                         f"{lakh_label(ordered[i + 1].above_paise)})")
        else:
            parts.append(f"{b.rate_percent}% (above {lakh_label(b.above_paise)})")
    return ", ".join(parts)


def _rupees(paise: int) -> str:
    return rupee_whole_text(paise, "Rs ")


def _today(today: Optional[date]) -> date:
    return today or ist_clock.ist_today()


def _fy_of(today: Optional[date]) -> str:
    return ist_clock.ist_fy_label(_today(today))


# ── income tax ───────────────────────────────────────────────────────────────

def income_tax_block(today: Optional[date] = None) -> str:
    """The individual-rate block, from `statutory_rates`.

    Headed with the year the registry has VERIFIED, because that is the only year
    whose figures are known; the current year's own status follows as a separate
    paragraph in the registry's own words. So in FY 2026-27 the table is
    "verified for FY 2025-26" and the next paragraph says FY 2026-27 was carried
    forward and not yet read against its Finance Act — and when a human adds the
    verified 2026-27 entry and moves `LATEST_VERIFIED_FY`, the heading moves with
    it and the paragraph disappears, with no edit here.
    """
    from domain.income_tax import statutory_rates as sr

    verified_fy = sr.LATEST_VERIFIED_FY
    r = sr.RATES_BY_FY[verified_fy]
    ay = ist_clock.assessment_year_for(verified_fy)
    act_year = verified_fy[:4]
    current = _fy_of(today)
    # The Income-tax Act 2025 defines a tax year (s.3) and has no assessment year, so a year under it is not headed with one.
    under_2025_act = verified_fy >= _first_fy_under_2025_act()
    year_words = (f"tax year {verified_fy}, the Income-tax Act 2025's name (s.3) for FY {verified_fy}; that Act has no assessment year"
                  if under_2025_act else f"FY {verified_fy} / AY {ay}")

    lines = [
        f"INCOME TAX RATES (Finance Act {act_year}, verified for {year_words}):",
        f"- New Tax Regime (default): {_slab_line(r.new_regime_slabs)}",
        (f"- Rebate u/s 87A (a resident individual only), new regime: no tax payable at the slab rates if total income <= "
         f"{_rupees(r.new_regime_rebate.threshold_paise)}, capped at "
         f"{_rupees(r.new_regime_rebate.max_rebate_paise)} and at the tax at the new regime's own slab rates, so tax charged "
         f"at a special rate is not rebated"
         + ("; marginal relief applies just above the limit"
            if r.new_regime_rebate.marginal_relief else "")),
        (f"- Rebate u/s 87A, old regime: up to {_rupees(r.old_regime_rebate.threshold_paise)} "
         f"of total income, capped at {_rupees(r.old_regime_rebate.max_rebate_paise)}"
         + ("" if r.old_regime_rebate.marginal_relief
            else "; no marginal relief — one rupee over the limit loses the whole rebate")),
        (f"- Standard deduction for salaried: {_rupees(r.new_regime_standard_deduction_paise)} "
         f"under the new regime, {_rupees(r.old_regime_standard_deduction_paise)} under the old"),
        f"- Old Tax Regime slabs (below 60): {_slab_line(r.old_regime_slabs_general)}",
        f"- Old Tax Regime slabs (60 to 79): {_slab_line(r.old_regime_slabs_senior)}",
        f"- Old Tax Regime slabs (80 and above): {_slab_line(r.old_regime_slabs_very_senior)}",
        (f"- Surcharge: {_surcharge_line(r.surcharge_brackets)} — old regime in full; "
         f"capped at {r.new_regime_surcharge_cap_percent}% under the new regime. The rates above 15% are reached only by income "
         "other than dividend and gains under sections 111A, 112 and 112A, and the surcharge on the tax on those is never more than "
         f"{r.capital_gains_surcharge_cap_percent}%"),
        f"- Health & Education Cess: {r.cess_percent}% on tax plus surcharge",
        "",
        (f"These rates are as enacted by the Finance Act {act_year}. If the user asks "
         f"about a LATER financial year, say plainly that a subsequent Finance Act may "
         f"have amended them and that the figures must be confirmed against the Act "
         f"for that year. Do not restate them as current for a year you cannot verify."),
    ]
    gap = sr.fy_rate_gap(current)
    if gap:
        lines.append(f"STATUS OF THE CURRENT YEAR (FY {current}): {gap}")
    else:
        lines.append(f"STATUS OF THE CURRENT YEAR (FY {current}): the registry holds "
                     f"this year's rates and has verified them against its Finance Act.")
    if under_2025_act:
        lines.append(
            f"For tax year {verified_fy} these figures stand in the Income-tax Act 2025: s.202(1) the new regime (1961: s.115BAC), "
            "s.156 the rebate (1961: s.87A) and s.19(1), Table serial 2, the standard deduction (1961: s.16(ia)). For income of a "
            "year before it, cite the 1961 sections.")
    else:
        lines.append(
            "These slab and rebate figures are cited under the Income-tax Act 1961's "
            "sections (s. 115BAC, s. 87A, s. 16(ia)). The Income-tax Act 2025 renumbers "
            "them for tax years from 2026-27 (s.202(1), s.156 and s.19(1) Table serial 2).")
    return "\n".join(lines)


#: The 1961 sections a CA asks about most, outside TDS and TCS (which `act_transition_block` gives). Only those the table confirms are
#: printed, so a row whose confirmation is withdrawn leaves the prompt by itself.
_SECTIONS_ASKED = (
    "14", "15", "16", "22", "23", "24", "28", "32", "35", "37", "40", "43B", "44AB", "44AD", "44ADA", "44AE", "45", "47", "48", "49", "50",
    "54", "54B", "54EC", "54F", "56", "64", "68", "69", "70", "71", "72", "73", "74", "79", "80C", "80CCD", "80D", "80DD", "80DDB", "80E",
    "80G", "80GG", "80JJAA", "80P", "80TTA", "80U", "89", "90", "92C", "92E", "111A", "112", "112A", "115BAA", "115BAB", "115BBE", "115JB",
    "115JC", "139", "140A", "142", "143", "144", "147", "148", "154", "201", "208", "211", "234A", "234B", "234C", "234E", "234F", "244A",
    "246A", "253", "263", "264", "269SS", "269ST", "270A", "271B", "271C", "276B")


def sections_block() -> str:
    """Where the 1961 Act's sections stand in the 2025 Act, from the table that confirms each one."""
    from domain.income_tax.act_2025 import section_2025

    moved = "; ".join(f"s.{old} -> s.{new}" for old in _SECTIONS_ASKED if (new := section_2025(old)))
    return (
        f"OTHER INCOME-TAX SECTIONS (1961 -> 2025), each confirmed against the heading the 2025 Act prints: {moved}. A 2025-Act section "
        f"governs income of tax year {_first_fy_under_2025_act()} and later; income of an earlier year keeps the 1961 section for good. "
        "These are section numbers only: do not name a sub-section, clause or Table row of the 2025 Act unless it is given to you here. "
        "For a section not listed, give the 1961 number and say its place in the 2025 Act is not confirmed in this application.")


_SECTION_NAMED = re.compile(r"(?:\b(?:sections?|sec|u/s|s)\b\.?\s*|§\s*)(\d{1,3}[A-Z]{0,4})(?![A-Za-z0-9])")


def section_brief(question: str) -> Optional[str]:
    """A per-question note giving the 2025 place of each 1961 income-tax section the question names, or None.

    A section number alone does not say which Act is meant (CGST Act s.16, CGST Act s.37), so the note says "if it is a section of
    the Income-tax Act 1961", and where the question speaks of GST a bare number is left alone. TDS and TCS sections are left to `act_transition_block`, whose vocabulary is the engine's own."""
    from domain.income_tax.act_2025 import section_2025
    from domain.tds import vocabulary as v

    about_gst = re.search(r"\b[CSI]?GST|\bITC\b|input tax credit", question or "", re.I)
    said = []
    for old in dict.fromkeys(_SECTION_NAMED.findall(question or "")):
        if old in ("192", "195", "206C") or old.startswith("194") or (about_gst and old.isdigit()):
            continue
        new = section_2025(old)
        if new:
            said.append(f"s.{old} is s.{new} of the Income-tax Act 2025")
        elif re.search(r"[A-Z]", old):
            said.append(f"the place of s.{old} in the 2025 Act is not confirmed in this application: say so and do not give one")
    if not said:
        return None
    return (f"The question names a section. If it is a section of the Income-tax Act 1961: {'; '.join(said)}. The 2025 number is for income "
            f"of tax year {_first_fy_under_2025_act()} onwards ({day_text(v.COMMENCEMENT)}), the 1961 number for every earlier year.")


# ── the two Acts ─────────────────────────────────────────────────────────────

def _first_fy_under_2025_act() -> str:
    from domain.tds import vocabulary as v
    y = v.COMMENCEMENT.year
    return f"{y}-{str(y + 1)[2:]}"



def act_transition_block(today: Optional[date] = None) -> str:
    """Which Act's labels apply, and BOTH numberings for the period after
    commencement — generated from `domain/tds/vocabulary`.

    The event rule is stated because it is the whole design of the vocabulary:
    the transition is by the CREDIT or the PAYMENT, whichever is earlier, so a
    belated FY 2025-26 statement filed next year is still Form 24Q and still
    cites s. 192. Both vocabularies are permanent; neither replaces the other.
    """
    from domain.tds import vocabulary as v

    today = _today(today)
    old_fy = ist_clock.preceding_fy(_first_fy_under_2025_act())
    new_fy = _first_fy_under_2025_act()
    commence = day_text(v.COMMENCEMENT)

    statements = "; ".join(
        f"Form {v.statement_form(k, fy_label=old_fy)} -> Form {v.statement_form(k, fy_label=new_fy)}"
        for k in v.STATEMENT_KINDS)
    certificates = "; ".join(
        f"Form {v.certificate_form(k, fy_label=old_fy)} -> Form {v.certificate_form(k, fy_label=new_fy)}"
        + (f" [{v.certificate_note(k, fy_label=new_fy)}]" if v.certificate_note(k, fy_label=new_fy) else "")
        for k in v.CERTIFICATE_KINDS)
    sections = "; ".join(
        f"s.{code} -> s.{v.section_code(code, fy_label=new_fy)}"
        for code in ("192", "194C", "194J", "194T", "195", "206C"))

    gap = v.payment_code_position()
    event_act = v.vocabulary_for(ist_clock.ist_fy_label(today)).act_name
    return "\n".join([
        f"INCOME-TAX ACT 1961 AND INCOME-TAX ACT 2025 — the Income-tax Act 2025 with the "
        f"Income-tax Rules 2026 took effect on {commence} and renumbered the TDS and TCS "
        f"statements, certificates and sections. The rates and limits of the TDS payments "
        f"below did not change with the renumbering. The rates of tax COLLECTED at source "
        f"DID: from {commence} s.394 (1961: s.206C), as amended by s.85 of the Finance Act "
        f"2026, collects 2% on alcoholic liquor for human consumption, tendu leaves, timber "
        f"and other forest produce, scrap, coal, lignite and iron ore, 2% on a remittance "
        f"for education or medical treatment above Rs 10 lakh, and 2% on an overseas tour "
        f"package of any amount; 20% stays for any other remittance under the Liberalised "
        f"Remittance Scheme above Rs 10 lakh and 1% for a motor vehicle above Rs 10 lakh.",
        f"Which Act applies is decided by the EVENT — the credit or the payment, whichever "
        f"is EARLIER — never by the date of filing. An event before {commence} stays under "
        f"the 1961 Act's forms and sections for ever, belated and revised statements "
        f"included; an event on or after {commence} is under the 2025 Act. "
        f"Today ({day_text(today)}) falls under the {event_act}.",
        f"For an event on or after {commence} give BOTH numberings, the 2025 label first "
        f"and the 1961 label it replaces beside it. For an earlier event give the 1961 label.",
        f"- Statements (1961 -> 2025): {statements}",
        f"- Certificates (1961 -> 2025): {certificates}",
        f"- Sections (1961 -> 2025): {sections}. The 194-series collapsed into s.393: "
        f"payments to a resident are s.393(1), payments to a non-resident s.393(2), and "
        f"winnings, lottery commission, cash withdrawn from a bank and a partner's "
        f"remuneration s.393(3). So s.393(1) has NO single 1961 equivalent — never say which "
        f"194-series section a s.393(1) line was.",
        f"- {gap.note}",
        (f"A return of income is governed by the Act of the year the income was earned: "
         f"FY {old_fy} income is returned for AY {ist_clock.assessment_year_for(old_fy)} "
         f"under the {v.vocabulary_for(old_fy).act_name}; ITR-1 to ITR-7 were not renumbered."),
    ])


def event_brief(question: str) -> Optional[str]:
    """A per-question note when the question NAMES a date, or None.

    The standing brief tells the model both numberings and the event rule; this
    pins the rule to the date the CA actually typed, so "a payment to a
    contractor on 15 May 2026" is answered with the 2025-Act label beside the
    1961 one instead of depending on the model carrying a table into an
    arithmetic comparison. It is HEDGED: a date in a question is not always the
    credit or payment date, so it says "if that is".

    Dates are read as day-month-year (the Indian convention), by name or number.
    Only the EARLIEST date found is used, which is the event rule's own tiebreak.
    """
    from domain.tds import vocabulary as v

    found = _dates_in(question or "")
    if not found:
        return None
    event = min(found)
    act = v.act_for_date(event)
    commence = day_text(v.COMMENCEMENT)
    named = event.strftime("%d %B %Y").lstrip("0")
    if act == v.ACT_2025:
        new_fy = _first_fy_under_2025_act()
        old_fy = ist_clock.preceding_fy(new_fy)
        sec = lambda c: v.section_code(c, fy_label=new_fy)          # noqa: E731
        form = lambda k: (f"Form {v.statement_form(k, fy_label=new_fy)} "          # noqa: E731
                          f"(1961: {v.statement_form(k, fy_label=old_fy)})")
        return (
            f"The question mentions {named}. If that is the date the sum was credited or "
            f"paid (whichever is earlier), the event falls on or after {commence} and the "
            f"Income-tax Act 2025 governs the TDS/TCS: cite BOTH labels — a s.194C, s.194J "
            f"or s.194H payment is s.{sec('194C')} (1961: s.194C, s.194J, s.194H); a "
            f"salary payment is s.{sec('192')} (1961: s.192); a payment to a non-resident "
            f"is s.{sec('195')} (1961: s.195); TCS is s.{sec('206C')} (1961: s.206C). "
            f"Name the statement as {form(v.RESIDENT_NON_SALARY)}, "
            f"{form(v.SALARY)}, {form(v.NON_RESIDENT)} or {form(v.TCS)}. State the "
            f"payment-code position as the standing brief gives it.")
    return (
        f"The question mentions {named}. If that is the date the sum was credited or "
        f"paid (whichever is earlier), the event falls BEFORE {commence}, so the Income-tax "
        f"Act 1961's labels govern for good: cite s.192/194-series/195 and Forms 24Q/26Q/"
        f"27Q/27EQ, and do not substitute the 2025-Act numbering.")


_FULL_MONTHS = ["January", "February", "March", "April", "May", "June", "July",
                "August", "September", "October", "November", "December"]
_MONTHS: dict[str, int] = {}
for _i, _name in enumerate(_FULL_MONTHS, start=1):
    _MONTHS[_name.lower()] = _i
    _MONTHS[_name.lower()[:3]] = _i
_MONTHS["sept"] = 9

_NAMED = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-/,.]*(" + "|".join(sorted(_MONTHS, key=len, reverse=True))
    + r")[a-z]*\.?[\s\-/,.]*(\d{4})\b", re.I)
_NUMERIC = re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\b")
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def _dates_in(text: str) -> list[date]:
    out: list[date] = []

    def add(y: int, m: int, d: int) -> None:
        # A text names dates that do not exist (31/02/2026); a day is taken only when the calendar has it, asked rather than caught.
        if 1 <= m <= 12 and 1 <= y <= 9999 and 1 <= d <= calendar.monthrange(y, m)[1]:
            out.append(date(y, m, d))

    for d_, m_, y_ in _NAMED.findall(text):
        add(int(y_), _MONTHS[m_.lower()], int(d_))
    for d_, m_, y_ in _NUMERIC.findall(text):
        add(int(y_), int(m_), int(d_))
    for y_, m_, d_ in _ISO.findall(text):
        add(int(y_), int(m_), int(d_))
    return out


# ── GST ──────────────────────────────────────────────────────────────────────

def einvoice_block() -> str:
    """The Rule 48(4) threshold, in force today and historically, from
    `domain/gst/irn_scope.THRESHOLDS` — with that module's own admission that its
    figures have not been read against the notifications."""
    from domain.gst import irn_scope as irn

    def crore(paise: int) -> str:
        c = paise // _CRORE_PAISE
        return f"Rs {c} crore" if paise % _CRORE_PAISE == 0 else _rupees(paise)

    latest_from, latest_paise, latest_cite = irn.THRESHOLDS[-1]
    ladder = "; ".join(
        f"from {day_text(date.fromisoformat(frm))}: {crore(p)}" for frm, p, _ in irn.THRESHOLDS)
    lines = [
        (f"E-invoicing (CGST Rule 48(4)): required of a registered person whose aggregate "
         f"turnover in ANY preceding financial year from {irn.FIRST_QUALIFYING_FY} exceeds "
         f"the threshold in force on the invoice's own date — {crore(latest_paise)} today "
         f"({latest_cite}, from {day_text(date.fromisoformat(latest_from))}). It is a ratchet: "
         f"a client who once crossed it stays inside it. The threshold by date: {ladder}."),
    ]
    if not irn.VERIFIED:
        lines.append(
            "These thresholds are recorded by this application but have NOT been read "
            "against the notifications themselves — say so if the CA is relying on one.")
    else:
        # Read off the notifications (POST-A-632); how far a later change was looked for is said, not implied.
        lines.append(irn.LATER_CHANGES_CHECKED_TO)
    return "\n".join(lines)


def registration_threshold_block() -> str:
    """The GST registration limits, from `domain/gst/registration_limit`, with what that module says it has not checked."""
    from domain.gst import registration_limit as rl

    return (
        f"- GST registration ({rl.SOURCES}): aggregate turnover in the financial year above {_rupees(rl.LIMIT_PAISE)}, or above "
        f"{_rupees(rl.SPECIAL_CATEGORY_LIMIT_PAISE)} for a supply from {_listed(rl.SPECIAL_CATEGORY_STATES)}. A person who supplies goods "
        f"ONLY need not register up to {_rupees(rl.GOODS_ONLY_LIMIT_PAISE)}, except for supplies within {_listed(rl.GOODS_ONLY_NOT_IN)}, "
        f"where the first limits apply, and except a supplier of {_listed(rl.GOODS_ONLY_NOT_FOR)}. Section 24 makes some persons register "
        "whatever their turnover, a person making an inter-State taxable supply or owing tax under reverse charge among them, and "
        "notifications this application does not hold excuse some of those: so ask before saying a client must or need not. "
        f"{rl.NOT_CHECKED} Say that when a CA relies on a limit.")


def _listed(names) -> str:
    return ", ".join(names[:-1]) + " or " + names[-1]


# The four limbs `section_rates` holds, each beside what it charges. The wording of
# WHAT a limb covers is the registry's own (its `rate_gap` sentences on the bare
# sections); the RATE is read from the registry and never typed.
_LIMBS = (
    ("194I", "A", "rent of plant, machinery or equipment"),
    ("194I", "B", "rent of land, building, furniture or fittings"),
    ("194J", "A", "fees for technical services"),
    ("194J", "B", "professional fees, a royalty other than a film's or a s.28(va) sum"),
)


def two_limb_block(fy: str) -> str:
    """What the prompt says about sections 194I and 194J having two rates — from
    the registry, for the year named.

    It used to be typed, and it said the application "does not hold either
    concessional rate ... do NOT quote a figure" after TDS-22 (25-09-2026) put the
    confirmed 2% for 194I(a) and 194J(a) in `section_rates`: a typed statement of
    what the engine does NOT hold, contradicting an engine that does. A limb whose
    rule carries a `rate_gap` (its own rate is not held) is said to be unheld
    rather than given a figure, so withdrawing a rate from the registry changes the
    prompt with no other edit.
    """
    from domain.tds.section_rates import call_centre_is_in_the_2_percent_limb, tds_rates_for

    rules = tds_rates_for(fy).sections

    def one(section: str, letter: str, what: str) -> str:
        r = rules.get(f"{section}({letter})")
        label = f"{section}({letter.lower()}) {what}"
        if r is None or getattr(r, "rate_gap", None):
            return f"{label}: rate not held by this application"
        if r.individual_rate_bps == r.company_rate_bps:
            return f"{label}: {r.individual_rate_bps / 100:g}%"
        return (f"{label}: {r.individual_rate_bps / 100:g}% individual/HUF, "
                f"{r.company_rate_bps / 100:g}% others")

    limbs = "; ".join(one(*limb) for limb in _LIMBS)
    from domain.tds import vocabulary

    cite = ("Income-tax Act 2025 s. 393(1) Table Sl. No. 6(iii)"
            if vocabulary.act_for_fy(fy) == vocabulary.ACT_2025 else
            "Income-tax Act 1961 s. 194J(1) and its last proviso")
    call_centre = (
        "A royalty for the sale, distribution or exhibition of cinematographic films "
        "and a payee engaged only in operating a call centre are in 194J(a), the 2% limb "
        f"({cite}); record such a supplier under 194J(a)."
        if call_centre_is_in_the_2_percent_limb(fy) else
        "A payee whose business is only operating a call centre is charged the lower "
        "rate under a separate proviso that this application does not model for this year.")
    return (
        f"Sections 194I and 194J each have TWO LIMBS with different rates — {limbs}. "
        "A payment recorded under the BARE section, with no limb chosen, withholds at "
        "the higher rate in the list above, which over-deducts if the lower limb "
        "applies (the excess is the payee's to reclaim, whereas tax not deducted "
        "is the payer's default under s.201 and disallows 30% of the payment under s.40(a)(ia)). Say which limb the "
        "question is about and give that limb's rate, and say the limb should be "
        "recorded instead of the bare section so the engine applies it directly. "
        + call_centre
    )


def rates_status_line(today: Optional[date] = None) -> str:
    """One line on which year's income-tax and TDS rates the application has
    verified and what it holds for the current one — for a prompt that carries no
    rate table of its own (the copilot's), so it cannot imply it has one it has
    not read. The sentences are the registries' own."""
    from domain.income_tax import statutory_rates as sr
    from domain.tds import section_rates

    current = _fy_of(today)
    parts = [f"RATE YEARS: the application has verified its income-tax rates for "
             f"FY {sr.LATEST_VERIFIED_FY} and its TDS rates for FY "
             f"{section_rates.LATEST_VERIFIED_TDS_FY}."]
    for gap in (sr.fy_rate_gap(current), section_rates.fy_rate_gap(current)):
        if gap:
            parts.append(gap)
    return " ".join(parts)
