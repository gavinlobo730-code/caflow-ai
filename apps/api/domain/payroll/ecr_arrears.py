"""When a month's PF return counts one-time pay recorded as PF wages, the PF panel says so and quotes EPFO on arrears (POST-A-927).

EPFO's FAQ on ECR 2.0 (December 2016, a Word file on the unified portal's documents page, read 19-11-2026), question 1: an employer who wants
to pay the monthly ECR and arrears can, "but through separate files and the file formats for both are different". The User Manual v3.0 of the
revamped portal (page 4) keeps "File Arrear Return" beside return filing, and the FAQs of 08-10-2025 (question 15, stored) date the
contributions on arrears by the month the arrears are actually paid.

The product adds a one-time earning the CA records AS PF wages (in practice arrears of basic and DA, migration 331) to the month's EPF wages
in the regular file, and makes no arrear file. So the panel names the people and the amounts and sends the CA to the portal's own page. THE FILE
IS NOT CHANGED: whether the revamped portal still takes the 2016 arrear layout has not been read, and that file is POST-A-522, which waits on a
login. Pure, and it states nothing EPFO's papers do not.
"""
from __future__ import annotations

from typing import Sequence

from domain.money_sentence import rupee_text

#: How many people are named before the rest are counted.
NAMED = 10

QUOTE = "through separate files and the file formats for both are different"


def warning(one_time: Sequence[tuple[str, int]]) -> str | None:
    """`one_time` is (the member's name, the one-time pay recorded as PF wages in paise), from the file's own members. None where there is none."""
    held = [(name, paise) for name, paise in one_time if paise > 0]
    if not held:
        return None
    named = ", ".join(f"{name} ({rupee_text(paise)})" for name, paise in held[:NAMED])
    rest = held[NAMED:]
    more = f" and {len(rest)} more ({rupee_text(sum(p for _, p in rest))})" if rest else ""
    who = "1 member" if len(held) == 1 else f"{len(held)} members"
    return (
        f"This month's file counts {rupee_text(sum(p for _, p in held))} of one-time pay recorded as PF wages, for {who}: {named}{more}. It is added "
        "to their PF wages for the month, up to the wage limit where that applies. If it is arrears of wages for an earlier month, check before you "
        f"upload: EPFO's FAQ on ECR 2.0 (December 2016, question 1) has the monthly return and arrears filed \"{QUOTE}\", and only the monthly file "
        "is made here. Look at File Arrear Return on the portal. EPFO's FAQs of 8 October 2025 (question 15) count contributions on arrears as due "
        "for the month in which the arrears are paid.")
