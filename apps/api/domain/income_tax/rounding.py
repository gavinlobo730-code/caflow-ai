"""Total income, and a sum payable or refundable, to the nearest ten rupees (POST-A-928).

THE RULE, read 27-12-2026 in the stored Acts. Section 288A of the 1961 Act: the amount of TOTAL INCOME "shall be rounded off to the nearest
multiple of ten rupees", the paise ignored first, a last figure of five or more going up, "and the amount so rounded off shall be deemed to
be the total income of the assessee for the purposes of this Act". Section 288B: the same for "any amount payable, and the amount of refund
due". Section 516 of the 2025 Act says both in one sentence. CBDT Circular 24/2022, Example 4, is the check: Rs 15,288 becomes Rs 15,290.

WHAT IT REACHES HERE. The total income, before the slabs, the rebate, the surcharge steps and the choice of form are applied to it, because
it is "deemed" the total income for all of them. Then ONE figure at the end: what is left to pay, or the refund.

WHAT IT DOES NOT, and each is left exact on purpose.
  * A part of the working: a head of income, a deduction, the slab tax, surcharge, cess, a capital gain charged at its own rate. The sections
    name the total and the sum payable, not the steps between.
  * TAX DEDUCTED FROM A SALARY. Paragraph 4.6.8(e) of the same circular: "TDS should be deducted and reported accordingly i.e. without
    rounding-off of TDS". Paragraph 9.1 does round the income it is worked on, and the engine is asked for that.
  * An advance-tax instalment: shown exactly, because a figure rounded down would be paid short of the percentage section 234C measures.
  * Interest under sections 234A to 234C: Rule 119A (rule 269 of the 2026 Rules) has its own rounding, of the sum it is worked on.
  * Book profit under section 115JB: the text rounds total income, and nothing read says that a book profit is rounded before the 15 per cent.

Pure integer paise.
"""
from __future__ import annotations

from domain.income_tax.act_2025 import section_label
from domain.money_sentence import rupee_text

TEN_RUPEES_PAISE = 1_000

SECTION_TOTAL_INCOME = "288A"
SECTION_AMOUNT_PAYABLE = "288B"


def nearest_ten_rupees(paise: int) -> int:
    """`paise` to the nearest multiple of ten rupees, the paise ignored first and a last figure of five or more going up. A refund is a
    negative figure here and is rounded by its size, as the sections round "the amount of refund due"."""
    rupees = abs(int(paise)) // 100
    tens = (rupees + 5) // 10
    return tens * TEN_RUPEES_PAISE * (-1 if paise < 0 else 1)


def note(before_paise: int, after_paise: int, section: str, financial_year: str) -> str:
    """The sentence a computation shows under a rounded figure, or "" where the rounding changed nothing."""
    if before_paise == after_paise:
        return ""
    return f"{rupee_text(abs(before_paise))} rounded to the nearest ₹10 ({section_label(section, financial_year)})."
