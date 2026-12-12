"""
CGST Rule 42: input tax credit on INPUTS AND INPUT SERVICES used partly for exempt supplies or for non-business purposes, and its
reversal, monthly, with an annual true-up.

THE PRIMARY TEXT. Read from `docs/compliance/sources/gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt` (the CGST
Rules as consolidated to 26-12-2022, fetched by the owner on 05-12-2026). Graded [P] as that text stands; an amendment to Rule 42 after
26-12-2022 is not in it, and none is known.

THE MONTHLY WORKING, RULE 42(1). The letters are the rule's own, computed separately for each head (42(1)(l): central tax, State or
Union territory tax, integrated tax):

    T   total input tax on inputs and input services in the tax period                               42(1)(a)
    T1  of T, on those used exclusively for purposes other than business                            42(1)(b)
    T2  of T, on those used exclusively for exempt supplies                                          42(1)(c)
    T3  of T, on which credit is not available under section 17(5)                                  42(1)(d)
    C1  = T - (T1 + T2 + T3), the credit to the electronic credit ledger                            42(1)(e)
    T4  of C1, on those used exclusively for supplies other than exempt, zero-rated included        42(1)(f)
    C2  = C1 - T4, the common credit                                                                 42(1)(h)
    D1  = (E / F) x C2, the common credit attributable to exempt supplies                           42(1)(i)
    D2  = 5% of C2, where common inputs are used partly for non-business purposes                  42(1)(j)
    C3  = C2 - (D1 + D2), the eligible common credit                                                 42(1)(k)
    D1 + D2 is reversed in FORM GSTR-3B (or through DRC-03)                                          42(1)(m)

    E   the aggregate value of exempt supplies during the tax period
    F   the total turnover in the State during the tax period
    Where there is no turnover in the period, or it is not available, E/F is the last tax period's for which it is (the second
    proviso to 42(1)(i)): a different period's figures, so they are never taken by themselves; the caller passes them.

WHO DETERMINES T1 TO T4. Rule 42(1)(g): "'T1', 'T2', 'T3' and 'T4' shall be determined and declared by the registered person ... at
summary level in FORM GSTR-3B". They are the CA's determination of how each purchase is used, which no ledger holds, so this module
takes them and never guesses: assuming a purchase is common reverses credit section 16(1) gives, and assuming it exclusively taxable
leaves a reversal unpaid with interest running on it (the same reasoning as Rule 43's unclassified asset).

THE ANNUAL TRUE-UP, RULE 42(2). The credit is "calculated finally for the financial year" before the due date of the September return
following the year, in the same manner, and (a) a final D1 + D2 above the year's monthly D1 + D2 is reversed by that September return
with interest under section 50(1) "for the period starting from the first day of April of the succeeding financial year till the date
of payment"; (b) a final D1 + D2 below it is claimed back as credit by then.

ROUNDING. The rule names no rounding. Each figure is rounded to the paisa, half up, and said so; the difference is at most half a paisa
a head a period.

NOT MODELLED, AND SAID ON EVERY ANSWER:
  * the real-estate sub-rules (42(1)(f)'s Explanation, the first proviso to 42(1)(i), 42(3) to 42(6)), which compute E/F from carpet
    areas project by project: a promoter's working needs the project register, which the product does not hold;
  * the Explanation to 42(1)(i), which takes duties under entries 84 and 92A of List I and 51 and 54 of List II out of E and F (the
    same limit Rule 43's working names);
  * the proviso to 42(1)(m), which lets credit identified at invoice level go into T1, T2 and T4 directly: that is how T1 to T4 are
    determined, and it is the CA's to apply.

WHAT IT DOES NOT DO: post anything or file anything. D1 + D2 reaches Table 4(B)(1) only when the CA raises the reversal and registers
it with ground 'rule_42' (`services/itc_register_service`, which has accepted the ground since migration 362).
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Mapping

HEADS = ("igst", "cgst", "sgst")

#: Rule 42(1)(j): D2 is five per cent of C2 (500 basis points).
NON_BUSINESS_SHARE_BPS = 500

NOT_MODELLED = [
    "The real-estate sub-rules (the Explanation to 42(1)(f), the first proviso to 42(1)(i) and sub-rules (3) to (6)) compute E/F from "
    "carpet areas project by project; a promoter's working needs the project register, which is not held, so it is not computed here.",
    "The Explanation to 42(1)(i) takes duties under entries 84 and 92A of List I and 51 and 54 of List II out of E and F; nothing here "
    "separates them, so a client dealing in those goods needs E and F adjusted by hand.",
    "Each figure is rounded to the paisa, half up; the rule names no rounding.",
]


class Rule42Error(ValueError):
    """A working that cannot be computed, in words."""


@dataclass(frozen=True)
class Declared:
    """The period's input tax on inputs and input services for one head, as the registered person determines it (42(1)(a) to (f))."""
    t: int
    t1: int = 0
    t2: int = 0
    t3: int = 0
    t4: int = 0


@dataclass
class HeadWorking:
    c1: int
    c2: int
    d1: int
    d2: int
    c3: int
    reversal: int


@dataclass
class Working:
    heads: dict[str, HeadWorking]
    exempt_paise: int
    total_turnover_paise: int
    non_business_common: bool
    reversal_total_paise: int
    caveats: list[str] = field(default_factory=lambda: list(NOT_MODELLED))


def _half_up(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def _check(head: str, d: Declared) -> None:
    for name in ("t", "t1", "t2", "t3", "t4"):
        if getattr(d, name) < 0:
            raise Rule42Error(f"{name.upper()} for {head.upper()} is negative; each figure is an amount of input tax.")
    if d.t1 + d.t2 + d.t3 > d.t:
        raise Rule42Error(f"For {head.upper()}, T1 + T2 + T3 is more than T: each is a part of the period's input tax.")
    if d.t4 > d.t - (d.t1 + d.t2 + d.t3):
        raise Rule42Error(f"For {head.upper()}, T4 is more than C1 (T less T1, T2 and T3): T4 is a part of the credit taken.")


def compute(declared: Mapping[str, Declared], *, exempt_paise: int, total_turnover_paise: int,
            non_business_common: bool) -> Working:
    """Rule 42(1) for one tax period, head by head."""
    if exempt_paise < 0 or total_turnover_paise < 0:
        raise Rule42Error("E and F are values of supplies and cannot be negative.")
    if total_turnover_paise == 0:
        raise Rule42Error(
            "The total turnover in the State (F) is nil for this period, so E/F cannot be worked out. The second proviso to Rule "
            "42(1)(i) takes E and F from the last tax period for which turnover is available: look them up and send them.")
    if exempt_paise > total_turnover_paise:
        raise Rule42Error("The exempt turnover (E) is more than the total turnover in the State (F), of which it is a part.")
    heads: dict[str, HeadWorking] = {}
    for head in HEADS:
        d = declared.get(head) or Declared(t=0)
        _check(head, d)
        c1 = d.t - (d.t1 + d.t2 + d.t3)
        c2 = c1 - d.t4
        d1 = _half_up(Decimal(exempt_paise) * Decimal(c2) / Decimal(total_turnover_paise))
        d2 = _half_up(Decimal(c2) * NON_BUSINESS_SHARE_BPS / 10000) if non_business_common else 0
        heads[head] = HeadWorking(c1=c1, c2=c2, d1=d1, d2=d2, c3=c2 - (d1 + d2), reversal=d1 + d2)
    return Working(heads=heads, exempt_paise=exempt_paise, total_turnover_paise=total_turnover_paise,
                   non_business_common=non_business_common, reversal_total_paise=sum(h.reversal for h in heads.values()))


@dataclass
class TrueUp:
    """Rule 42(2) for one head: the final D1 + D2 for the year against the monthly D1 + D2 already reversed."""
    final_paise: int
    reversed_monthly_paise: int
    further_reversal_paise: int
    credit_back_paise: int


def true_up(final: Working, reversed_monthly: Mapping[str, int]) -> dict[str, TrueUp]:
    """Rule 42(2)(a) and (b): `final` is `compute` run on the year's own figures (T to T4, E and F for the financial year); what was
    reversed month by month is what the CA declared in the year's returns. A further reversal carries section 50(1) interest from 1 April
    of the next year to the date of payment (the caller states the date); a credit back is claimed by the September return."""
    out: dict[str, TrueUp] = {}
    for head in HEADS:
        done = int(reversed_monthly.get(head) or 0)
        if done < 0:
            raise Rule42Error(f"The {head.upper()} reversed during the year cannot be negative.")
        f = final.heads[head].reversal
        out[head] = TrueUp(final_paise=f, reversed_monthly_paise=done,
                           further_reversal_paise=max(f - done, 0), credit_back_paise=max(done - f, 0))
    return out
