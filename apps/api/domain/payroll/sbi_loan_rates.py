"""
What the State Bank of India says it charged on the first day of a year, by kind of loan (POST-A-761).

WHY THIS TABLE AND NOT THE MCLR. Rule 3(7)(i) of the Income-tax Rules 1962, and Sl. No. 1 of Table IV under rule 15(5) of the
Income-tax Rules 2026, value an interest-free or cheap loan to an employee at the rate "charged ... by the State Bank of India ...
as on the 1st day of the relevant" year "in respect of loans ... for the same purpose". The MCLR is the benchmark a loan's rate is
built on (the rate is the MCLR or the external benchmark PLUS a spread), so it is not a rate charged on a loan for any purpose.

SBI publishes exactly the figures the rule asks for, on its page "Interest Rates for the purpose of computing perquisite valuation".
Read on 22-12-2026 (IST) and stored: docs/compliance/sources/sbi/interest-rates-perquisite-calculation-2026-12-22.txt. The home-loan
sheets for 2025 and 2026 are pictures on that page and were transcribed by eye; the rest is the page's own text.

NOTHING HERE IS CHOSEN FOR THE CA. A home loan has one figure for each kind; a personal, car or education loan has a range, because
SBI prices those by the borrower and the scheme. So the table is SHOWN and the CA types the one rate that is the same purpose as
the loan. A year not transcribed is said, never filled from its neighbour.
"""
from __future__ import annotations

from dataclasses import dataclass

SOURCE = "State Bank of India, “Interest Rates for the purpose of computing perquisite valuation”"


@dataclass(frozen=True)
class SbiRate:
    kind: str
    low_bps: int
    high_bps: int            # equal to low_bps where SBI states one figure

    def words(self) -> str:
        low, high = f"{self.low_bps / 100:.2f}%", f"{self.high_bps / 100:.2f}%"
        return f"{self.kind} {low}" if self.low_bps == self.high_bps else f"{self.kind} {low} to {high}"


RATES_BY_FY: dict[str, tuple[SbiRate, ...]] = {
    # As on 1 April 2025.
    "2025-26": (
        SbiRate("Home loan", 825, 825),
        SbiRate("Home loan, Maxgain (overdraft)", 845, 845),
        SbiRate("Top-up on a home loan", 855, 855),
        SbiRate("Loan against property", 975, 975),
        SbiRate("Personal loan", 1030, 1530),
        SbiRate("Car loan", 920, 1015),
        SbiRate("Two-wheeler loan", 1335, 1485),
        SbiRate("Education loan (Student Loan scheme)", 990, 1090),
    ),
    # As on 1 April 2026.
    "2026-27": (
        SbiRate("Home loan", 725, 725),
        SbiRate("Home loan, Maxgain (overdraft)", 775, 775),
        SbiRate("Top-up on a home loan", 775, 775),
        SbiRate("Loan against property", 895, 895),
        SbiRate("Personal loan", 1000, 1500),
        SbiRate("Car loan", 870, 985),
        SbiRate("Two-wheeler loan", 1170, 1570),
        SbiRate("Education loan (Student Loan scheme)", 890, 990),
    ),
}


def rates_sentence(fy: str) -> str:
    """SBI's published figures for the year, or that this year's are not held here."""
    held = RATES_BY_FY.get(fy)
    if not held:
        return (f"SBI's figures for 1 April {str(fy)[:4]} are not held here. SBI publishes them on its page “Interest Rates for the "
                "purpose of computing perquisite valuation”, year by year.")
    return (f"SBI's own published figures for 1 April {str(fy)[:4]} are: " + "; ".join(r.words() for r in held)
            + ". Where SBI gives a range it depends on the borrower and the scheme. Enter the rate for the same purpose as this loan.")
