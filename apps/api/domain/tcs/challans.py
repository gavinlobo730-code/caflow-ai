"""Which challans pay over tax COLLECTED, and the rule that keeps them apart from the ones that pay over tax deducted (POST-A-590).

Both kinds are rows of `tds_challans`: they are one challan (281) paid on one screen, told apart by what it is paid for. A challan of tax collected carries the section
`206C`, the 1961 Act's, in every year, as every stored section does (`domain/tds/vocabulary`). Everything that asks "has the tax DEDUCTED been deposited?" leaves these
out, and everything that asks it of the tax COLLECTED reads these alone: counted together, a deposit of one would show the other as paid.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

SECTION = "206C"
#: What a person calls it, by either Act's number. A row typed "394" or "206C(1)" is the same deposit.
_BY_ANY_NAME = ("206C", "394")


def is_collection(section: Optional[str]) -> bool:
    text = str(section or "").upper().replace(" ", "").split("(")[0]
    return text in _BY_ANY_NAME


def of_deductions(challans: Iterable[Mapping[str, Any]]) -> list[Any]:
    """The challans that pay over tax deducted: every one that is not of tax collected."""
    return [c for c in challans if not is_collection(c.get("section"))]


def of_collections(challans: Iterable[Mapping[str, Any]]) -> list[Any]:
    """The challans that pay over tax collected, each under the one section they are matched by."""
    return [{**c, "section": SECTION} for c in challans if is_collection(c.get("section"))]
