"""Put FY 2026-27 back as it stood before it was verified, for the tests of what
an UNVERIFIED year says.

FY 2026-27 was read against the Finance Act 2026 and the Income-tax Act 2025 on
05-12-2026 and marked verified (POST-A-626). The warnings an unverified year
carries are still needed, for the next April, so the tests of them now build
their own premise instead of relying on the live registry: FY 2026-27 a
carried-forward copy of FY 2025-26, not verified, and FY 2025-26 the latest
verified year. Exactly the state those tests were written against.
"""
from __future__ import annotations

from dataclasses import replace


def an_unverified_2026_27(monkeypatch) -> None:
    from domain.income_tax import entity_rates, minimum_tax, presumptive, statutory_rates
    for module, table in ((statutory_rates, statutory_rates.RATES_BY_FY),
                          (entity_rates, entity_rates.RATES_BY_FY),
                          (presumptive, presumptive.LIMITS_BY_FY),
                          (minimum_tax, minimum_tax.RATES_BY_FY)):
        monkeypatch.setitem(table, "2026-27", replace(table["2025-26"], fy="2026-27", verified=False))
        monkeypatch.setattr(module, "LATEST_VERIFIED_FY", "2025-26")
