"""Whether a client is a "buyer" under section 194Q in a year (POST-A-612).

Read 18-12-2026 (IST) in the stored texts:
    * 1961 Act s.194Q(1), Explanation: "'buyer' means a person whose total sales, gross receipts or turnover from the business
      carried on by him exceed ten crore rupees during the financial year immediately preceding the financial year in which the
      purchase of goods is carried out, not being a person, as the Central Government may, by notification in the Official Gazette,
      specify for this purpose".
    * 2025 Act s.402(6), Table Sl. No. 1: the same words for a purchase of goods under s.393(1) [Table: Sl. No. 8(ii)], with "tax
      year" for "financial year".
The turnover is the CA's statement (migration 853); nothing here derives it. "Exceed" is strictly more than ten crore rupees. No
notification excluding a person is held, so that limb is said and never assumed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.money_sentence import rupee_whole_text

#: Ten crore rupees, in paise.
BUYER_LIMIT_PAISE = 10_00_00_000_00

NOTIFIED_EXCLUSION = ("A person the Central Government notifies is not a buyer either; no such notification is held here, so "
                      "check the client is not one.")


def preceding_year(fy: str) -> str:
    start = int(str(fy)[:4]) - 1
    return f"{start}-{str(start + 1)[2:]}"


def law_for(fy: str) -> str:
    return "s.402(6), Table Sl. No. 1 of the 2025 Act" if str(fy) >= "2026-27" else "the Explanation to s.194Q(1)"


@dataclass(frozen=True)
class BuyerReading:
    is_buyer: Optional[bool]
    preceding_year: str
    turnover_paise: Optional[int]
    sentence: str


def buyer_reading(purchase_fy: str, preceding_turnover_paise: Optional[int]) -> BuyerReading:
    prev = preceding_year(purchase_fy)
    law = law_for(purchase_fy)
    if preceding_turnover_paise is None:
        return BuyerReading(None, prev, None, (
            f"Whether the client is a buyer under {law} turns on its total sales, gross receipts or turnover from the business in "
            f"{prev}, which is not recorded, so section 194Q is applied as the supplier is marked. Record the turnover on the "
            "client's TDS screen."))
    figure = rupee_whole_text(preceding_turnover_paise)
    if preceding_turnover_paise > BUYER_LIMIT_PAISE:
        return BuyerReading(True, prev, preceding_turnover_paise, (
            f"The client is a buyer under {law}: its turnover in {prev} was {figure}, above "
            f"{rupee_whole_text(BUYER_LIMIT_PAISE)}."))
    return BuyerReading(False, prev, preceding_turnover_paise, (
        f"The client is not a buyer under {law}: its turnover in {prev} was {figure}, not above "
        f"{rupee_whole_text(BUYER_LIMIT_PAISE)}, so nothing is withheld under section 194Q on this purchase."))
