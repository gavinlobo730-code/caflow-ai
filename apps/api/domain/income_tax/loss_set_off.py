"""Setting off a BROUGHT-FORWARD loss — which head it may reach, and which it may not.

IT-10. brought_forward_losses has existed since migration 156, create_bf_loss
and utilize_bf_loss write it, POST /api/itr/bf-losses records one and the
computation screen DISPLAYS them — and ITRComputeRequest had no field for them
at all, so ITREngine.compute never read one. A CA could record a carried-forward
loss, see it on the screen, and watch it change the computed tax by exactly
nothing.

WHY THIS IS A MODULE AND NOT A LINE IN THE ENGINE

A brought-forward loss is not one rule. Each head carries its own section, and
the sections differ in what they will reach:

    business            §72     against business income ONLY. Not salary — a
                                carried-forward business loss has never been
                                available against salary, and §71(2A) bars even
                                the CURRENT year's.
    speculation         §73     against SPECULATION income only, which is a
                                separate head this engine does not model.
                                REFUSED rather than set off against ordinary
                                business income, which is the mistake §73(1)
                                exists to prevent.
    capital_short_term  §74(1)(a)  against capital gains — short OR long.
    capital_long_term   §74(1)(b)  against LONG-TERM capital gains only.
    house_property      §71B    against income from house property only.
    specified_business  §73A(2) against the income of a business specified in
                                §35AD only, which this engine does not model as
                                a separate head: carried forward, and said.
    unabsorbed_         §32(2)  not a loss at all but the YEAR'S OWN allowance:
      depreciation              see below.
    other               —       the head is not identified, so no section can
                                be applied. REFUSED and named.

THE RULE THAT MATTERS MOST, BECAUSE GETTING IT WRONG IS EXPENSIVE AND QUIET

A capital loss does not relieve other income. §71(3) says it for the current
year and §74 carries it forward on the same terms, and the engine already
floors each capital head at zero for exactly this reason — the comment there
records a ₹5,00,000 short-term loss against a ₹20,00,000 salary cutting the
year's tax from ₹1,92,400 to ₹88,400. A brought-forward capital loss allowed
to touch salary would reopen that hole from the other side, and it would look
entirely reasonable on the screen.

ORDER, AND WHY IT IS NOT ARBITRARY

Long-term losses are set off BEFORE short-term ones. A long-term loss can only
ever reach long-term gains (§74(1)(b)); a short-term loss can reach either
(§74(1)(a)). Taking the short-term one first can consume the long-term gain
that was the long-term loss's only home, and strand it for another year — the
same relief, deferred, for no reason but ordering.

UNABSORBED DEPRECIATION (POST-A-074; §32(2), read in the stored Act)

It is "added to the amount of the allowance for depreciation for the following
previous year and deemed to be part of that allowance". Three things follow
from those words and from the sections they name:
    * §72(2) gives effect to a brought-forward BUSINESS LOSS first, so this one
      goes last;
    * what business income cannot take is a business loss of the YEAR, which
      §71(1) sets off against house property and other sources, §71(2A) does not
      let near salary, and §71(2) lets the assessee set against capital gains
      if they choose. The form for AY 2026-27 agrees: Schedule BFLA has a
      column for brought-forward depreciation in every row, and the portal's
      rule 589 adds it from row 2(ii), after salary;
    * §44AD(2) deems the year's §30-to-§38 deductions already allowed, and this
      is one, so a presumptive income takes none of it.
§139(3) with §80 does not reach it: §80 names §72, §73, §73A, §74 and §74A. Nor
does it reach a HOUSE-PROPERTY loss, because §80 does not name §71B and §139(3)
speaks only of business and capital-gains losses (read 25-12-2026; s.121 of the
2025 Act leaves its house-property section, 110, out in the same way).

THE NEW REGIME BARS PART OF SOME LOSSES. §115BAC(2)(ii)(a) and, for a company,
§115BAA(2)(ii), do not set off a loss or depreciation "attributable to" the
deductions they withdraw (additional depreciation, §35AD and others), and treat
it as already used. (§115BAB(2)(c)(ii) speaks only of a loss taken over under
§72A, which no record here holds.) No record says which part that is, so the set-off
is made and the CA is TOLD, with where to take the barred part off.

WHAT THIS MODULE WILL NOT DECIDE

§139(3) with §80: a loss may be carried forward only if the return for the year
of the loss was furnished by the §139(1) due date. That is a fact about a PAST
return, and the row's `source_itr_ack` is the only trace of it the product
holds. A loss with no acknowledgement is set off and WARNED about, never
silently disallowed: the CA knows whether they filed on time and the software
does not, and refusing on absence would deny relief that is very often due.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional

from domain.income_tax.act_2025 import return_year
from domain.income_tax.current_year_set_off import GAINS, HEAD_WORDS, take


#: The stored vocabulary — brought_forward_losses_loss_type_check (migration
#: 319 records what production enforced; 871 adds the last two). Kept as a constant so a type added to
#: the CHECK without a rule here fails loudly rather than falling through.
KNOWN_LOSS_TYPES = frozenset({
    "business", "speculation", "capital_short_term",
    "capital_long_term", "house_property", "other",
    "unabsorbed_depreciation", "specified_business",
})

#: Carried forward whenever the return was filed: §80 names neither §71B nor §32(2). See the module docstring.
_KEPT_WHATEVER_THE_RETURN_DATE = frozenset({"unabsorbed_depreciation", "house_property"})

#: Each concessional regime that bars part of a loss: its words for a sentence, and the types that can come from a deduction it withdraws.
#: §115BAC withdraws the §24(b) interest of a self-occupied house, so a house-property loss can; §115BAA does not. A capital loss never can.
CONCESSIONAL = {
    "115BAC": ("Section 115BAC(2)(ii)(a)", frozenset({"business", "unabsorbed_depreciation", "house_property"})),
    "115BAA": ("Section 115BAA(2)(ii)", frozenset({"business", "unabsorbed_depreciation"})),
    # A co-operative society's two (POST-C-104): the same words, s.115BAD(2)(ii) and s.115BAE(2)(c)(ii).
    "115BAD": ("Section 115BAD(2)(ii)", frozenset({"business", "unabsorbed_depreciation"})),
    "115BAE": ("Section 115BAE(2)(c)(ii)", frozenset({"business", "unabsorbed_depreciation"})),
}


@dataclass(frozen=True)
class BroughtForwardLoss:
    """One row of brought_forward_losses, as the engine needs it."""
    loss_type: str
    #: What is left of it — remaining_amount_paise, not the original.
    amount_paise: int
    assessment_year: str | None = None
    #: The LAST assessment year in which the loss may still be set off,
    #: inclusive. §72(3) allows eight assessment years immediately succeeding
    #: the one the loss was first computed for, and the column stores the end
    #: of that run rather than the year after it.
    expiry_assessment_year: str | None = None
    is_expired: bool = False
    #: The acknowledgement of the return that first reported the loss. Its
    #: absence is a warning, never a refusal — see the module docstring.
    source_itr_ack: str | None = None
    #: The stored row this figure came from, when it came from one. The set-off
    #: line carries it back out, which is how a filed return knows WHICH loss it
    #: used (domain/income_tax/loss_utilisation.py). None for a loss typed in.
    loss_id: str | None = None


@dataclass(frozen=True)
class SetOffLine:
    """What happened to one loss, and under which section."""
    loss_type: str
    section: str
    offered_paise: int
    set_off_paise: int
    carried_forward_paise: int
    against: tuple[str, ...]
    reasons: tuple[str, ...]
    loss_id: str | None = None


@dataclass
class SetOffResult:
    business_income_paise: int
    house_property_income_paise: int
    stcg_paise: int
    ltcg_paise: int
    ltcg_other_paise: int
    other_sources_income_paise: int = 0
    total_set_off_paise: int = 0
    lines: list[SetOffLine] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _ay_end_year(assessment_year: str | None) -> int | None:
    """The closing year of an 'AAAA-BB' label, or None if it is not one."""
    text = str(assessment_year or "").strip()
    if len(text) < 4 or not text[:4].isdigit():
        return None
    return int(text[:4]) + 1


def _is_available(loss: BroughtForwardLoss, assessment_year: str | None) -> tuple[bool, str]:
    if loss.is_expired:
        # NAME THE HEAD'S OWN SECTION. This used to say "§72(3)/§74's eight
        # assessment years" for every head, speculation included — and §73(4)
        # gives a speculation loss FOUR. Two sections quoted at a third is how
        # four silently becomes eight on a screen a CA reads.
        from domain.income_tax.loss_carry_forward import rule_for
        rule = rule_for(loss.loss_type)
        if rule is not None and rule.years is not None:
            return False, (f"The loss is marked expired: {rule.section} allows "
                           f"{rule.years} assessment years and they have run out.")
        return False, ("The loss is marked expired, so it is no longer "
                       "available.")
    if loss.amount_paise <= 0:
        return False, "Nothing remains of this loss to set off."
    here = _ay_end_year(assessment_year)
    arose = _ay_end_year(loss.assessment_year)
    if here is not None and arose is not None and here <= arose:
        # A loss is carried forward to the FOLLOWING assessment year (1961 Act ss.71B, 72(1), 73(2), 73A(2), 74(1); 2025 Act ss.110(1),
        # 111(1)(a), 112(1): "the following tax year"), so a loss of AY 2024-25 is first set off in AY 2025-26 (POST-A-368).
        return False, (f"The loss arose in {return_year(loss.assessment_year)} and is carried forward to the following year, so it "
                       f"is first set off in the year after; this computation is for {return_year(assessment_year)}.")
    last = _ay_end_year(loss.expiry_assessment_year)
    if here is not None and last is not None and here > last:
        return False, (f"The loss could be carried forward only to "
                       f"{return_year(loss.expiry_assessment_year)}, and this computation is "
                       f"for {return_year(assessment_year)}.")
    return True, ""


#: The two capital losses: section, the gains each reaches, in the order they are taken, and why no further.
_GAINS_REACHED: dict[str, tuple[str, tuple[str, ...], str]] = {
    "capital_long_term": ("§74(1)(b)", ("ltcg", "ltcg_other"), (
        "§74(1)(b) allows a long-term capital loss to be set off only "
        "against a LONG-TERM capital gain. Short-term gains are not "
        "available to it, and no other head is.")),
    "capital_short_term": ("§74(1)(a)", ("stcg", "ltcg", "ltcg_other"), (
        "§74(1)(a) allows a short-term capital loss against capital "
        "gains of either kind — but under no other head. §71(3) denies "
        "a capital loss any relief against salary, business or other "
        "income, and §74 carries it forward on the same terms.")),
}

#: The kinds this computation holds no income for: section, why nothing is set off, and the warning.
_CARRIED_WHOLE: dict[str, tuple[str, str, str]] = {
    "speculation": ("§73", (
        "§73(1) allows a speculation loss to be set off only against "
        "profits of another SPECULATION business. This engine does not "
        "model speculation as a separate head, so it is carried forward "
        "in full rather than set off against ordinary business income — "
        "which is the very thing the section prevents."), (
        "A brought-forward speculation loss was carried forward rather "
        "than set off: §73 needs a speculation-income head this "
        "computation does not hold.")),
    "specified_business": ("§73A(2)", (
        "§73A(2) sets this loss off only against the income of a business specified in §35AD. This computation holds no separate "
        "figure for such a business, so the loss is carried forward in full. It never expires."), (
        "A brought-forward loss of a specified business was carried forward rather than set off: §73A needs the income of a "
        "§35AD business, which this computation does not hold separately.")),
    "other": ("—", (
        "The head this loss arose under is not identified, so no "
        "section can be applied to it. Record it as business, "
        "speculation, house property or capital (short or long) and it "
        "will be set off under §72, §73, §71B or §74."), (
        "A brought-forward loss recorded as 'other' was not set off: "
        "its head decides which section reaches it.")),
}


def _take_from_gains(result: SetOffResult, offered: int, reach: tuple[str, ...]) -> tuple[int, tuple[str, ...]]:
    """Take a capital loss from the gains it reaches, in that order: what was used, and from which."""
    remaining, against = offered, []
    for name in reach:
        used = min(remaining, getattr(result, f"{name}_paise"))
        if used > 0:
            setattr(result, f"{name}_paise", getattr(result, f"{name}_paise") - used)
            remaining -= used
            against.append(name)
    return offered - remaining, tuple(against)


def apply_brought_forward_losses(
    *,
    losses: list[BroughtForwardLoss],
    business_income_paise: int,
    house_property_income_paise: int,
    stcg_paise: int,
    ltcg_paise: int,
    ltcg_other_paise: int,
    assessment_year: str | None = None,
    other_sources_income_paise: int = 0,
    allowed_against_gains: Optional[Mapping[str, int]] = None,
    regime_section: Optional[str] = None,
    income_is_presumptive: bool = False,
) -> SetOffResult:
    """Set each loss off against the head its own section allows, and no other.

    The head figures come in as `current_year_set_off` left them, each nil or
    more: a loss of the year itself is set off first (ITR-3 fills Schedule CYLA
    before Schedule BFLA). `allowed_against_gains` is the CA's own word on how
    much of a business-head loss may go against each capital gain, and
    `regime_section` is the concessional regime, a key of `CONCESSIONAL`.
    """
    result = SetOffResult(
        business_income_paise=business_income_paise,
        house_property_income_paise=house_property_income_paise,
        stcg_paise=stcg_paise,
        ltcg_paise=ltcg_paise,
        ltcg_other_paise=ltcg_other_paise,
        other_sources_income_paise=max(0, other_sources_income_paise),
    )
    bars, may_be_barred = CONCESSIONAL.get(str(regime_section), ("", frozenset()))
    barred_said = False

    def _record(loss: BroughtForwardLoss, section: str, used: int,
                against: tuple[str, ...], reasons: list[str]) -> None:
        result.total_set_off_paise += used
        result.lines.append(SetOffLine(
            loss_type=loss.loss_type, section=section,
            offered_paise=max(0, loss.amount_paise), set_off_paise=used,
            carried_forward_paise=max(0, loss.amount_paise) - used,
            against=against, reasons=tuple(reasons), loss_id=loss.loss_id,
        ))

    # LONG-TERM FIRST. A long-term loss has only one home; a short-term one has
    # two. Taking the short-term loss first can eat the long-term gain and
    # strand the long-term loss for another year.
    # Unabsorbed depreciation LAST: §72(2) gives effect to the business loss first.
    order = {"capital_long_term": 0, "capital_short_term": 1, "unabsorbed_depreciation": 3}
    for loss in sorted(losses, key=lambda l: order.get(l.loss_type, 2)):
        kind = str(loss.loss_type or "").strip().lower()
        offered = max(0, loss.amount_paise)

        if kind not in KNOWN_LOSS_TYPES:
            _record(loss, "—", 0, (), [
                f"'{loss.loss_type}' is not a loss type this engine has a rule "
                f"for, so no section can be applied to it and nothing is set "
                f"off. Record it under one of: "
                f"{', '.join(sorted(KNOWN_LOSS_TYPES))}."])
            result.warnings.append(
                f"A brought-forward loss of an unknown type ('{loss.loss_type}') "
                f"was not set off.")
            continue

        available, why_not = _is_available(loss, assessment_year)
        if not available:
            _record(loss, _SECTION_FOR.get(kind, "—"), 0, (), [why_not])
            continue

        if kind in may_be_barred and not barred_said:
            barred_said = True
            result.warnings.append(
                f"{bars} does not set off a loss or depreciation that comes from a deduction this regime withdraws "
                "(additional depreciation and section 35AD among them), and treats it as already used. The record does not say whether "
                "any part of these does, so the whole is offered. If part of one does, record that part on the loss as used by hand first.")

        if loss.source_itr_ack in (None, "") and kind not in _KEPT_WHATEVER_THE_RETURN_DATE:
            result.warnings.append(
                f"The {kind.replace('_', ' ')} loss carries no acknowledgement of "
                f"the return that first reported it. §139(3) with §80 allows a "
                f"loss to be carried forward only where that return was furnished "
                f"by the §139(1) due date — it has been set off, and that is the "
                f"one fact to confirm before filing.")

        if kind == "business":
            used = min(offered, result.business_income_paise)
            result.business_income_paise -= used
            _record(loss, "§72", used, ("business",), [
                "§72 allows a carried-forward business loss against the profits "
                "and gains of business or profession, and nothing else — not "
                "salary, which §71(2A) bars even for the current year."])

        elif kind == "unabsorbed_depreciation":
            _set_off_depreciation(result, loss, offered, _record, dict(allowed_against_gains or {}), income_is_presumptive)

        elif kind == "house_property":
            used = min(offered, result.house_property_income_paise)
            result.house_property_income_paise -= used
            _record(loss, "§71B", used, ("house_property",), [
                "§71B carries a house-property loss forward for eight "
                "assessment years, to be set off against income under that "
                "head and no other."])

        elif kind in _GAINS_REACHED:
            section, reach, reason = _GAINS_REACHED[kind]
            used, against = _take_from_gains(result, offered, reach)
            _record(loss, section, used, against, [reason])

        else:
            section, reason, warning = _CARRIED_WHOLE[kind]
            _record(loss, section, 0, (), [reason])
            result.warnings.append(warning)

    return result


def _set_off_depreciation(result: SetOffResult, loss: BroughtForwardLoss, offered: int, write_line, gains_allowed: dict[str, int],
                          income_is_presumptive: bool) -> None:
    """§32(2), in the order the module's docstring reads out of the Act."""
    from domain.money_sentence import rupee_text
    if income_is_presumptive:
        write_line(loss, "§32(2)", 0, (), [
            "This is the year's own depreciation allowance (§32(2)), and a presumptive income is worked out as if every deduction under "
            "§30 to §38 had already been allowed (§44AD(2), and §44ADA and §44AE alike), so none of it is set off."])
        result.warnings.append(
            "Unabsorbed depreciation was not set off, because the business income is presumptive. The Act does not say in terms whether what "
            "was not set off is still carried forward after such a year: decide that before the next year uses it.")
        return
    heads = {"business": result.business_income_paise, "house_property": result.house_property_income_paise,
             "other_sources": result.other_sources_income_paise, "stcg": result.stcg_paise, "ltcg": result.ltcg_paise,
             "ltcg_other": result.ltcg_other_paise}
    taken = take(heads, offered, ("business", "house_property", "other_sources"))
    left = offered - sum(n for _, n in taken)
    limits = {g: max(0, int(gains_allowed.get(g) or 0)) for g in GAINS}
    from_gains = take(heads, left, GAINS, limits)
    taken, left = taken + from_gains, left - sum(n for _, n in from_gains)
    result.business_income_paise, result.house_property_income_paise = heads["business"], heads["house_property"]
    result.other_sources_income_paise = heads["other_sources"]
    result.stcg_paise, result.ltcg_paise, result.ltcg_other_paise = heads["stcg"], heads["ltcg"], heads["ltcg_other"]
    reasons = ["§32(2) makes it part of the year's own depreciation, after any business loss brought forward (§72(2)). What business income "
               "cannot take goes against the other heads (§71(1)), and never against salary (§71(2A))."]
    if taken:
        reasons.append("Set off: " + ", ".join(f"{rupee_text(n)} against {HEAD_WORDS[h]}" for h, n in taken) + ".")
    gains = sum(heads[g] for g in GAINS)
    if left and gains:
        reasons.append(f"§71(2) lets the {rupee_text(left)} left be set off against the capital gains of {rupee_text(gains)} too, which are "
                       "taxed at their own rates: say how much goes against which gain, or leave it to be carried forward. It never expires.")
    write_line(loss, "§32(2)", offered - left, tuple(h for h, _ in taken), reasons)


_SECTION_FOR = {
    "business": "§72",
    "speculation": "§73",
    "house_property": "§71B",
    "capital_short_term": "§74(1)(a)",
    "capital_long_term": "§74(1)(b)",
    "other": "—",
    "unabsorbed_depreciation": "§32(2)",
    "specified_business": "§73A(2)",
}
