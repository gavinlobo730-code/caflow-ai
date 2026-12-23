"""The name an asset's Income-tax block is recorded under, held to the ten blocks there are and Land (POST-B-220).

IT Act 1961 s.2(11), and s.2(17) of the 2025 Act in the same words: a block of assets is a group of assets falling within a CLASS (buildings,
machinery, plant or furniture; or intangible assets) "in respect of which the same percentage of depreciation is prescribed". The percentages
are Appendix I's, and every one it gives a class is a row of the return's Schedule DPM or DOA. So the list is READ from the return's own rows
(`itr_depreciation_rows`) and not typed here, and a test holds it to the stored Appendix I. LAND is on the list without a rate: Schedule DOA
gives it a row, and no percentage is prescribed for it.

WHY A NAME AND NOT A CODE. `fixed_assets.it_block_key` and `income_tax_asset_blocks.block_key` were free text and are matched to each other as
text: an asset whose name differed from the block's by a word fell out of the working. What is on file stays as it is. `settle` gives a newly
typed name ONE spelling, in this order: the client's own, where a block or an asset of theirs already carries the name or another name for the
same class at the same rate (one block may not be split in two by its spelling); else the return's.

WHAT IT REFUSES. A name that is neither the client's nor a class at a rate the return has. It is not guessed at: which block an asset falls in
is the CA's decision, and the sentence lists what can be said.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable, Optional

from domain.income_tax import itr_depreciation_rows as itr_rows
from domain.spreadsheet_cells import fold_name


@dataclass(frozen=True)
class BlockName:
    key: str               # "Plant and machinery 15%": what an asset and a block are recorded under
    nature: str            # the return's own key for the class, "PlantMachinery"
    rate_percent: Optional[int]  # None for Land
    itr_schedule_row: str  # "PlantMachinery.Rate15"


@lru_cache(maxsize=1)
def blocks() -> tuple[BlockName, ...]:
    """The ten blocks and Land, in the return's order."""
    return tuple(BlockName(key=itr_rows.NATURE_CAPTIONS[r.nature] + ("" if r.rate_percent is None else f" {r.rate_percent}%"), nature=r.nature,
                           rate_percent=r.rate_percent, itr_schedule_row=r.key)
                 for r in itr_rows.rows_for("ITR-3"))


#: How a class is written in practice, folded -> the return's key. The words Appendix I and the return use, their plurals and either order, and
#: the things Appendix I lists UNDER a class that a practice names a block after (item III(5) is "Computers including computer software").
_CLASS = {
    "plant and machinery": "PlantMachinery", "machinery and plant": "PlantMachinery", "machinery": "PlantMachinery", "plant": "PlantMachinery",
    "p and m": "PlantMachinery", "computers": "PlantMachinery", "computer": "PlantMachinery", "computers and software": "PlantMachinery",
    "computers including computer software": "PlantMachinery", "motor cars": "PlantMachinery", "motor car": "PlantMachinery",
    "vehicles": "PlantMachinery", "motor vehicles": "PlantMachinery",
    "building": "Building", "buildings": "Building",
    "furniture and fittings": "FurnitureFittings", "furniture and fixtures": "FurnitureFittings", "furniture": "FurnitureFittings",
    "intangible assets": "IntangibleAssets", "intangible": "IntangibleAssets", "intangibles": "IntangibleAssets",
    "ships": "Ships", "ship": "Ships", "vessels": "Ships", "ships and vessels": "Ships",
}
_NAME_AND_RATE = re.compile(r"^(?P<name>.*?)[\s,@(-]*(?P<rate>\d{1,3})(?:\.0+)?\s*(?:%|per ?cent)\)?$")


def read(text: str) -> Optional[BlockName]:
    """The block a name and a rate describe ("P&M @ 15%"), or None. A name in brackets after the class is a remark and is not read."""
    folded = fold_name(text)
    if folded in ("land", "land 0%"):
        return next(b for b in blocks() if b.rate_percent is None)
    m = _NAME_AND_RATE.match(folded)
    if not m:
        return None
    words = " ".join(re.sub(r"\([^)]*\)", " ", m["name"].replace("&", " and ")).split()).strip(" ,-")
    nature = _CLASS.get(words)
    return next((b for b in blocks() if b.nature == nature and b.rate_percent == int(m["rate"])), None)


def settle(text: Optional[str], held: Iterable[str] = ()) -> tuple[Optional[str], Optional[str]]:
    """(the name to record, None), (None, why not), or (None, None) for a blank. `held` are the names this client's blocks and assets carry."""
    given = " ".join(str(text or "").split())
    if not given:
        return None, None
    names = sorted({str(h) for h in held if h})
    own = next((h for h in names if fold_name(h) == fold_name(given)), None)
    if own:
        return own, None
    block = read(given)
    if block is None:
        return None, (f"\"{given}\" is not an Income-tax block. A block is a class of assets at one rate (section 2(11)): use one of "
                      + ", ".join(b.key for b in blocks()) + (", or a block this client already has (" + ", ".join(names) + ")" if names else "")
                      + ".")
    return next((h for h in names if read(h) == block), block.key), None
