"""At which rates a trust's income is charged (POST-C-104).

READ in the stored Acts (docs/compliance/sources/income-tax/ita-1961-pages-0601-0700.txt, ss.161 to 164A; income-tax-act-2025.txt, ss.303 to 308 and 334):

  a CHARITABLE or religious trust ... s.164(2): what s.11 and s.12 do not exempt is charged "as if the relevant income not so exempt were the income of an
      association of persons". The proviso's maximum marginal rate for a benefit or an investment that s.13(1)(c) or (d) catches gives way to s.115BBI's thirty
      per cent., which applies "notwithstanding anything contained in any other provision of this Act". From tax year 2026-27 s.334(1)(b).
  a PRIVATE trust, the beneficiaries' shares known ... s.161(1): charged "in like manner and to the same extent" as each beneficiary would be. That is not one
      tax on one total, so it is not worked out here.
  a PRIVATE trust with profits of a business ... s.161(1A): the maximum marginal rate on the whole, but for a trust by will for a dependent relative.
  a PRIVATE trust, the shares not known ... s.164(1): the maximum marginal rate, or the rates of an association of persons in the four cases of its proviso.
  an ORAL trust ... s.164A: the maximum marginal rate.

Which of these a trust is turns on its deed and its beneficiaries, which no record here holds. Each is asked, and an unanswered one is refused.
"""
from __future__ import annotations

from typing import Optional

from domain.income_tax.aop_boi import BASIS_MAXIMUM_MARGINAL_RATE, BASIS_SLAB, Basis
from domain.tds.vocabulary import ACT_2025, act_for_fy

NATURES: dict[str, str] = {"charitable": "Charitable or religious", "private": "Private, for named or known people"}

#: The proviso to s.164(1); s.307(2) of the 2025 Act. The last is also the proviso to s.161(1A) and s.307(4).
EXCEPTIONS: dict[str, str] = {
    "none": "None of these",
    "no_other_income": "No beneficiary has other income over the exemption limit, or is a beneficiary of another trust",
    "by_will": "Declared by will, and the only trust that person declared",
    "before_1970": "Made before 1 March 1970 for dependent relatives or family, and accepted as genuine",
    "employee_fund": "A provident, pension, gratuity or similar fund for a business's employees",
    "will_for_dependent": "Declared by will only for a dependent relative, and the only trust that person declared",
}
#: The two that are a trust by will: a business's profits leave only the second its rates.
_WILL_FOR_DEPENDENT = "will_for_dependent"

UNSTATED_NATURE = ("Say whether this is a charitable or religious trust, or a private one: the law charges the two in different ways, and the client's record "
                   "does not say which it is.")
UNSTATED_DEED = ("Say whether the trust was declared in writing. Tax on a trust that was not is charged at the maximum marginal rate.")
UNSTATED_SHARES = ("Say whether the deed names the beneficiaries and gives each one's share. A private trust is charged as each beneficiary would be where it does, and "
                   "at the maximum marginal rate where it does not.")
UNSTATED_EXCEPTION = ("Say whether one of the exceptions applies. The beneficiaries' shares are not known, so the maximum marginal rate applies unless one does.")

#: Said on every charitable trust: the higher rate s.167B sets for an association is not taken from it.
CAVEAT_1961 = ("§164(2) charges a charitable trust at the rates of an association of persons and says itself when the maximum marginal rate applies instead, so §167B, "
               "which asks about the shares of an association's members, is not applied.")
CAVEAT_2025 = ("s.334(1)(b) of the Income-tax Act 2025 charges the taxable regular income \"at the rate applicable ... under other provisions of this Act\". The rates of an "
               "association of persons are used, as the Finance Act 2026 names s.334 in the row for one.")


def _place(new_act: bool, old: str, new: str) -> str:
    return f"{new} of the Income-tax Act 2025" if new_act else old


def _top(section: str, reason: str) -> Basis:
    return Basis(BASIS_MAXIMUM_MARGINAL_RATE, section, reason + " The whole income is charged at the maximum marginal rate, from the first rupee.")


def _with_business(section: str, shares_known: bool, exception: Optional[str], new_act: bool) -> tuple[Optional[Basis], Optional[str]]:
    if exception is None:
        return None, UNSTATED_EXCEPTION
    if exception != _WILL_FOR_DEPENDENT:
        return _top(section, "The income includes profits of a business."), None
    if shares_known:
        return None, _as_each_beneficiary(new_act)
    return Basis(BASIS_SLAB, _place(new_act, "§164(1), second proviso", "s.307(4)"),
                 "The profits come to a trust by will for a dependent relative alone, so the rates of an association of persons apply."), None


def _as_each_beneficiary(new_act: bool) -> str:
    return ("The beneficiaries and their shares are known, so the tax is what each beneficiary would pay on their own share "
            f"({_place(new_act, '§161(1)', 's.304(1)(b)')}). That is a computation for each of them and not one on the trust's total, so nothing is worked out here: compute each "
            "beneficiary with their share added.")


def resolve(*, nature: Optional[str], in_writing: Optional[bool], shares_known: Optional[bool], exception: Optional[str], has_business: bool,
            fy: Optional[str]) -> tuple[Optional[Basis], Optional[str]]:
    """(basis, refusal). Exactly one of the two is None."""
    from domain.income_tax.statutory_rates import current_fy
    new_act = act_for_fy(fy or current_fy()) == ACT_2025
    if nature not in NATURES:
        return None, UNSTATED_NATURE
    if nature == "charitable":
        return Basis(BASIS_SLAB, _place(new_act, "§164(2)", "s.334(1)(b)"),
                     "What is not exempt is charged at the rates of an association of persons, without the §87A rebate, which reaches only a resident individual."), None
    if in_writing is None:
        return None, UNSTATED_DEED
    if not in_writing:
        return _top(_place(new_act, "§164A", "s.308(1)"), "The trust was not declared in writing."), None
    if shares_known is None:
        return None, UNSTATED_SHARES
    if has_business:
        return _with_business(_place(new_act, "§161(1A)", "s.307(3)"), shares_known, exception, new_act)
    if shares_known:
        return None, _as_each_beneficiary(new_act)
    if exception is None:
        return None, UNSTATED_EXCEPTION
    if exception == "none":
        return _top(_place(new_act, "§164(1)", "s.307(1)"), "The beneficiaries' shares are not known."), None
    return Basis(BASIS_SLAB, _place(new_act, "§164(1), proviso", "s.307(2)"),
                 f"The beneficiaries' shares are not known, but an exception applies ({EXCEPTIONS[exception][0].lower()}{EXCEPTIONS[exception][1:]}), so the rates of an "
                 "association of persons apply."), None


def caveats(nature: Optional[str], fy: Optional[str]) -> list[str]:
    from domain.income_tax.statutory_rates import current_fy
    if nature != "charitable":
        return []
    return [CAVEAT_2025 if act_for_fy(fy or current_fy()) == ACT_2025 else CAVEAT_1961]
