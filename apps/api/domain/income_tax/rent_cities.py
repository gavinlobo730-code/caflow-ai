"""The cities where the house-rent exemption counts one-half of the salary, and not 40 per cent., in each year.

IT Rules 1962, rule 2A(c)(i): "where such accommodation is situate at Bombay, Calcutta, Delhi or Madras, one-half of the amount of salary due to the assessee".
Income-tax Rules 2026, rule 279(1)(c), Table, Sl. No. 1, for the Income-tax Act 2025 (Schedule III, Table: Sl. No. 11), which governs from tax year 2026-27:
"Mumbai, Kolkata, Delhi, Chennai, Hyderabad, Pune, Ahmedabad and Bengaluru", 50 per cent.; "Any other place", 40 per cent.

Both texts are stored (docs/compliance/sources/income-tax/). Every screen asked about the first four cities in every year, so an employee renting in Hyderabad,
Pune, Ahmedabad or Bengaluru in 2026-27 answered no and was left the lower limit: too little exempt, and too much tax withheld.
"""
from __future__ import annotations

from domain.income_tax.act_2025_places import FROM_YEAR

UNDER_THE_1962_RULES: tuple[str, ...] = ("Delhi", "Mumbai", "Kolkata", "Chennai")
UNDER_THE_2026_RULES: tuple[str, ...] = UNDER_THE_1962_RULES + ("Hyderabad", "Pune", "Ahmedabad", "Bengaluru")


def half_salary_cities(fy: str) -> tuple[str, ...]:
    return UNDER_THE_2026_RULES if fy >= FROM_YEAR else UNDER_THE_1962_RULES


def named(cities: tuple[str, ...], joined: str) -> str:
    return f"{', '.join(cities[:-1])} {joined} {cities[-1]}"
