"""Which return form a client may use, and which fact rules out each of the others (POST-C-073).

THE TEXTS (docs/compliance/sources/income-tax/, read 26-12-2026)
    * Assessment year 2026-27: rule 12(1) of the Income-tax Rules 1962, clauses (a), (c), (ca) and (d) to (g) (income-tax-rules-1962-part-3.txt).
    * Tax year 2026-27: rule 164 of the Income-tax Rules 2026 (income-tax-rules-2026-pages-101-200.txt). Rule 164(1) is that year's alone, and
      164(14) sends every earlier year to its own form.
    WHO each form is for (an individual, a firm, a company) is asked of every year. The conditions of the two simple forms, ITR-1 and ITR-4, have
    moved in most years by the 1962 rule's own footnotes and are held for these two only: another year says so and rules nothing out by them.

A LONG-TERM GAIN OF UP TO Rs 1,25,000 is let into both simple forms by rule 164(2)(d) and (5)(b). Rule 12 names no gain in either, and the
Department's own schema of both forms for assessment year 2026-27 has the box with that very maximum (`LongCap112A`, 125000, in
schemas/ITR1_2026_Main_V1.1.json and schemas/ITR4_2026_Main_V1.1.json), so the forms take one there too.

A FACT THE PRODUCT DOES NOT HOLD IS ASKED, NEVER ASSUMED. Business income, the gains, the total income and a brought-forward loss are read from the
saved computation where one is named; a directorship, an unlisted share or a signing authority abroad is a question, and an unanswered one leaves the
form "not_told", which is not a refusal and is not a yes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Optional

FITS, NOT_TOLD, RULED_OUT = "fits", "not_told", "ruled_out"

AY_2026_27, TY_2026_27 = "2026-27", "2027-28"
#: The assessment-year label a return carries, for each year whose conditions are held, and the rule they come from.
RULE_FOR = {AY_2026_27: "Rule 12(1) of the Income-tax Rules 1962", TY_2026_27: "Rule 164 of the Income-tax Rules 2026"}

INCOME_LIMIT_PAISE = 50_00_000_00
SMALL_GAIN_PAISE = 1_25_000_00

ITR1, ITR2, ITR3, ITR4, ITR5, ITR6, ITR7 = FORMS = tuple(f"ITR-{n}" for n in range(1, 8))
SIMPLE = (ITR1, ITR4)

#: Who each form is for: rule 12(1)(a), (c), (ca), (d), (e), (f); rule 164(2), (4), (5), (7), (8), (9). ITR-7 is decided by the return, not the person.
_SLAB = frozenset({"individual", "huf"})
_TAKES = {ITR1: frozenset({"individual"}), ITR2: _SLAB, ITR3: _SLAB, ITR4: _SLAB | {"firm"}, ITR5: frozenset({"firm", "llp", "aop", "boi"}),
          ITR6: frozenset({"domestic_company"})}
_WHO = {
    ITR1: "ITR-1 is for an individual.",
    ITR2: "ITR-2 is for an individual or a Hindu undivided family.",
    ITR3: "ITR-3 is for an individual or a Hindu undivided family.",
    ITR4: "ITR-4 is for an individual, a Hindu undivided family or a firm that is not an LLP.",
    ITR5: "ITR-5 is for a person who is not an individual, a Hindu undivided family or a company.",
    ITR6: "ITR-6 is for a company.",
}
_PERSON = {"individual": "an individual", "huf": "a Hindu undivided family", "firm": "a partnership firm", "llp": "an LLP",
           "aop": "an association of persons", "boi": "a body of individuals", "domestic_company": "a company"}

# Four facts the saved computation answers, asked only where no computation is named (or it does not hold the figure).
BUSINESS, PRESUMPTIVE, OVER_LIMIT, BIG_OR_OTHER_GAIN = "business", "presumptive", "over_50_lakh", "big_or_other_gain"
LOSSES, NOT_ORDINARILY_RESIDENT, EXEMPT_RETURN = "losses", "not_ordinarily_resident", "exempt_return"


@dataclass(frozen=True)
class Question:
    """One fact, asked in a person's words."""
    code: str
    ask: str
    #: Said when the answer rules a form out: "The client <because>".
    because: str
    #: The simple forms a yes rules out, by year. A year not named does not ask it.
    rules_out: Mapping[str, tuple]
    #: The persons it can be true of, or None for anybody.
    persons: Optional[frozenset] = None


def _q(code: str, ask: str, because: str, ay: tuple = SIMPLE, ty: tuple = SIMPLE, persons: Optional[frozenset] = None) -> Question:
    return Question(code, ask, because, {AY_2026_27: ay, TY_2026_27: ty}, persons)


_AN_INDIVIDUAL = frozenset({"individual"})

#: In the rule's order. The letters are the proviso to rule 12(1)(a), the proviso to rule 12(1)(ca), and rule 164(3) and (6).
QUESTIONS: tuple[Question, ...] = (
    # Opening words of 12(1)(a) and (ca), 164(2) and (5).
    _q(NOT_ORDINARILY_RESIDENT, "Non-resident, or resident but not ordinarily resident", "was not a resident who is ordinarily resident"),
    # (a)(IV); (ca)(IF); 164(3)(k), (6)(h).
    _q(OVER_LIMIT, "Total income above Rs 50 lakh", "has a total income of more than Rs 50 lakh"),
    # See the header. 164(2)(d), (5)(b).
    _q(BIG_OR_OTHER_GAIN, "A capital gain, other than a long-term gain of up to Rs 1,25,000 on listed shares or equity funds",
       "has a capital gain other than a long-term one of up to Rs 1,25,000 on listed shares or equity funds"),
    # (a)(I) to (IB); (ca)(I) to (IB); 164(3)(a) to (c), (6)(a) to (c).
    _q("abroad", "An asset, a signing authority on a bank account, or income, outside India", "has an asset, a signing authority or income outside India"),
    # (a)(IC); (ca)(IC); 164(3)(d), (6)(d).
    _q("shared_with_spouse", "Income shared with a spouse under the Portuguese Civil Code (Goa)", "shares income with a spouse under the Portuguese Civil Code",
       persons=_AN_INDIVIDUAL),
    # (a)(IE); (ca)(ID); 164(3)(f), (6)(f).
    _q("director", "Director of any company", "was a director of a company"),
    # (a)(IF); (ca)(IE); 164(3)(g), (6)(g).
    _q("unlisted_shares", "Held an unlisted equity share at any time in the year", "held an unlisted equity share"),
    # (a)(ii); (ca)(IG); 164(2)(b), (6)(i).
    _q("over_two_houses", "Owns more than two house properties", "owns more than two house properties"),
    # (a)(ii), (iii); (ca)(IH); 164(2)(b) to (d), (6)(j).
    _q(LOSSES, "A loss brought forward from an earlier year, or to be carried forward from this one", "has a loss brought forward or to be carried forward"),
    # (a)(IG); (ca)(IJ); 164(3)(h), (6)(k).
    _q("tds_in_anothers_name", "Income on which the TDS was deducted in someone else's name", "is taxed on income whose TDS is in someone else's name"),
    # (a)(II); (ca)(II); 164(3)(i), (6)(l).
    _q("foreign_tax_relief", "Relief claimed for tax paid outside India", "claims relief for tax paid outside India"),
    # (a)(III); (ca)(III); 164(3)(j), (6)(m).
    _q("agricultural_income", "Agricultural income above Rs 5,000", "has agricultural income of more than Rs 5,000"),
    # (a)(ID); 164(3)(e), (6)(e). Rule 12(1)(ca) does not ask it of ITR-4.
    _q("other_source_expenses", "An expense claimed against income from other sources, apart from the deduction on a family pension",
       "claims an expense against income from other sources", ay=(ITR1,)),
    # (a)(iii); 164(2)(c). Neither rule says it of ITR-4 in these words.
    _q("lottery_or_races", "Winnings from a lottery, or income from race horses", "has winnings from a lottery or income from race horses",
       ay=(ITR1,), ty=(ITR1,)),
    # (a)(VI); (ca)(V): section 115BBE and nothing wider. Section 115BBDA, named beside it, reaches only dividends up to 31 March 2020 (its sub-section
    # (1), ita-1961-pages-0401-0500.txt), so it is not asked.
    _q("unexplained_income", "Unexplained money, investment or spending taxed under section 115BBE", "has income taxed under section 115BBE", ty=()),
    # 164(3)(n), (6)(o): wider than the rule before it.
    _q("special_rate_income", "Any other income taxed at a special rate, such as unexplained money or winnings from online games",
       "has income taxed at a special rate", ay=()),
    # (a)(VII); 164(3)(l). Not said of ITR-4 by either rule.
    _q("cash_withdrawal_tds", "Tax deducted by a bank on cash withdrawals", "had tax deducted on cash withdrawals", ay=(ITR1,), ty=(ITR1,)),
    # (a)(VIII); (ca)(VI); 164(3)(m), (6)(n).
    _q("startup_shares_deferred", "Tax put off on shares given by a start-up employer", "has tax on a start-up employer's shares put off",
       persons=_AN_INDIVIDUAL),
)

#: The three facts that are not a yes-rules-it-out of the simple forms.
OTHER_ASKS = {
    BUSINESS: "Income from a business or profession",
    PRESUMPTIVE: "All of the business income is on a presumptive scheme (section 44AD, 44ADA or 44AE; section 58 from tax year 2026-27)",
    EXEMPT_RETURN: "The return of a trust, institution, political party or other body whose income is exempt (section 139(4A) to (4D); from tax year "
                   "2026-27, section 349 and the matching parts of the new Act)",
}
CODES = frozenset({q.code for q in QUESTIONS} | set(OTHER_ASKS))


@dataclass(frozen=True)
class FormAnswer:
    form: str
    status: str
    because: tuple[str, ...] = ()
    #: The codes whose answers would settle it.
    unanswered: tuple[str, ...] = ()


@dataclass(frozen=True)
class Check:
    year: str
    #: The rule the simple forms' conditions were read from; None for a year whose conditions are not held.
    rule: Optional[str]
    forms: tuple[FormAnswer, ...]
    #: The simplest form that fits with every question answered, else None.
    recommended: Optional[str]
    note: Optional[str] = None

    def of(self, form: str) -> FormAnswer:
        return next(a for a in self.forms if a.form == form)


CONDITIONS_NOT_HELD = (
    "The conditions for ITR-1 and ITR-4 are held here for assessment year 2026-27 and tax year 2026-27 only. For this year, check them in that year's "
    "form instructions.")


def facts_from_computation(computation: Optional[dict]) -> dict[str, bool]:
    """The answers a saved computation holds, read from the inputs it was made from and its total income. A figure it does not hold is not answered."""
    if not isinstance(computation, dict):
        return {}
    out: dict[str, bool] = {}
    total = (computation.get("income") or {}).get("taxable_income_paise")
    if isinstance(total, int):
        out[OVER_LIMIT] = total > INCOME_LIMIT_PAISE
    if (computation.get("assessee") or {}).get("kind") == "cooperative_society":
        out[EXEMPT_RETURN] = False                # its deduction is section 80P's, and it claims no exemption as a trust or institution
    inputs = computation.get("inputs")
    if not isinstance(inputs, dict) or not inputs:
        return out
    presumptive = inputs.get("presumptive_income_paise")
    out[BUSINESS] = presumptive is not None or bool(inputs.get("business_income_paise"))
    if out[BUSINESS]:
        out[PRESUMPTIVE] = presumptive is not None
    out[BIG_OR_OTHER_GAIN] = (bool(inputs.get("capital_gains_stcg_paise")) or bool(inputs.get("capital_gains_ltcg_other_paise"))
                              or bool(inputs.get("capital_gains_before_split")) or (inputs.get("capital_gains_ltcg_paise") or 0) > SMALL_GAIN_PAISE)
    if inputs.get("brought_forward_losses") or inputs.get("losses_against_gains"):
        out[LOSSES] = True
    if inputs.get("is_resident") is False:
        out[NOT_ORDINARILY_RESIDENT] = True
    return out


def _simple(form: str, year: str, person: str, known: Mapping[str, Optional[bool]]) -> FormAnswer:
    out: list[str] = []
    ask: list[str] = []
    business = known.get(BUSINESS)
    if form == ITR1:
        if business:
            out.append("The client has income from a business or profession, which ITR-1 does not take.")
        elif business is None:
            ask.append(BUSINESS)
    else:
        if business is False:
            out.append("The client has no income from a business or profession, which is what ITR-4 is for.")
        elif business is None:
            ask.append(BUSINESS)
        if business is not False:
            if known.get(PRESUMPTIVE) is False:
                out.append("The client's business income is not all on a presumptive scheme, and ITR-4 takes no other kind.")
            elif known.get(PRESUMPTIVE) is None:
                ask.append(PRESUMPTIVE)
    for q in QUESTIONS:
        if form not in q.rules_out[year] or (q.persons is not None and person not in q.persons):
            continue
        if known.get(q.code):
            out.append(f"The client {q.because}, which {form} does not take.")
        elif known.get(q.code) is None:
            ask.append(q.code)
    return FormAnswer(form, RULED_OUT, tuple(out)) if out else FormAnswer(form, NOT_TOLD if ask else FITS, (), tuple(ask))


def _one(form: str, year: str, person: Optional[str], known: Mapping[str, Optional[bool]]) -> FormAnswer:
    exempt, business = known.get(EXEMPT_RETURN), known.get(BUSINESS)
    if form == ITR7:
        if exempt:
            return FormAnswer(form, FITS)
        return (FormAnswer(form, NOT_TOLD, (), (EXEMPT_RETURN,)) if exempt is None
                else FormAnswer(form, RULED_OUT, ("ITR-7 is for a body whose income is exempt, and this return is not one.",)))
    if exempt:
        return FormAnswer(form, RULED_OUT, ("This is the return of a body whose income is exempt, which goes on ITR-7.",))
    if person is None:
        # A trust or a society is no individual, family or company, so ITR-5 is its form unless the return is an exempt body's.
        return FormAnswer(form, NOT_TOLD, (), (EXEMPT_RETURN,)) if form == ITR5 and exempt is None else (
            FormAnswer(form, FITS) if form == ITR5 else FormAnswer(form, RULED_OUT, (_WHO[form],)))
    if person not in _TAKES[form]:
        return FormAnswer(form, RULED_OUT, (f"{_WHO[form]} This client is {_PERSON[person]}.",))
    if form in (ITR5, ITR6):
        return FormAnswer(form, FITS)
    if form in (ITR2, ITR3):
        if business is None:
            return FormAnswer(form, NOT_TOLD, (), (BUSINESS,))
        if business == (form == ITR3):
            return FormAnswer(form, FITS)
        return FormAnswer(form, RULED_OUT, (
            "The client has income from a business or profession, which ITR-2 does not take." if business
            else "The client has no income from a business or profession, which is what ITR-3 is for.",))
    if year not in RULE_FOR:
        # Who the form is for is certain; its conditions in this year are not held.
        if form == ITR1 and business:
            return FormAnswer(form, RULED_OUT, ("The client has income from a business or profession, which ITR-1 does not take.",))
        return FormAnswer(form, NOT_TOLD)
    return _simple(form, year, person, known)


def check(year: str, person: Optional[str], known: Mapping[str, Optional[bool]]) -> Check:
    """Every form against this client and year. `year` is the assessment-year label the return carries ("2027-28" for tax year 2026-27); `person` an
    `assessee.AssesseeKind`, or None for a trust or a society, which that table refuses; `known` the answers held or given, by code."""
    forms = tuple(_one(f, year, person, known) for f in FORMS)
    fits = {a.form for a in forms if a.status == FITS}
    recommended = next((f for f in (ITR7, ITR1, ITR4, ITR2, ITR3, ITR5, ITR6) if f in fits), None)
    # A simpler form still open is said by its questions, so the longer one is not recommended over it as though it had been ruled out.
    open_simple = any(a.form in SIMPLE and a.status == NOT_TOLD for a in forms)
    concerned = person in _TAKES[ITR4]
    return Check(year, RULE_FOR.get(year), forms, None if open_simple and recommended not in SIMPLE else recommended,
                 CONDITIONS_NOT_HELD if concerned and year not in RULE_FOR else None)


def the_ask(code: str) -> str:
    return OTHER_ASKS.get(code) or next(q.ask for q in QUESTIONS if q.code == code)


def in_order(codes: Iterable[str]) -> list[str]:
    """The codes once each, the business questions first and then the rule's order."""
    wanted = set(codes)
    return [c for c in (BUSINESS, PRESUMPTIVE, *(q.code for q in QUESTIONS), EXEMPT_RETURN) if c in wanted]
