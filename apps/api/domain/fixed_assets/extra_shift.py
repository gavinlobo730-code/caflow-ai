"""Extra shift depreciation (Companies Act 2013, Schedule II Part C, Note 6; POST-A-597).

The useful lives of Schedule II are for single shift working. Note 6: "Except for assets in respect of which no extra shift depreciation is
permitted (indicated by NESD in Part C above), if an asset is used for any time during the year for double shift, the depreciation will
increase by 50% for that period and in case of the triple shift the depreciation shall be calculated on the basis of 100% for that period."

WHICH CLASSES. The Schedule marks most classes NESD. Those it does NOT mark are the seventeen below, all of them plant and machinery (Part C,
item IV), read off the stored text (docs/compliance/sources/companies-act/companies-act-2013-schedule-ii.txt) and checked by eye against the
printed pages 274 to 276 of the India Code copy on 23-12-2026. An asset bears extra shift depreciation only where the CA has said which of
these it is: the product's own category ("Plant & Machinery") covers NESD classes too, so it is never assumed.

THE PERIOD is counted in DAYS of a month, because that is how a shift register is kept and depreciation is charged a month at a time. A day on
double shift adds half a day's depreciation and one on triple shift a whole day's, off the month's share before anything else.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

#: The one category of the product these classes fall in.
CATEGORY = "Plant & Machinery"

NOTE_6 = ("Schedule II, Part C, Note 6: \"if an asset is used for any time during the year for double shift, the depreciation will increase by "
          "50% for that period and in case of the triple shift the depreciation shall be calculated on the basis of 100% for that period\", "
          "except for a class marked NESD.")


@dataclass(frozen=True)
class ShiftClass:
    key: str
    item: str                 # where it stands in Part C, "IV(i)(a)"
    label: str
    useful_life_years: int


#: Part C's classes of plant and machinery that are NOT marked NESD.
CLASSES: tuple[ShiftClass, ...] = (
    ShiftClass("general", "IV(i)(a)", "Plant and machinery other than continuous process plant, not covered under specific industries", 15),
    ShiftClass("film_production", "IV(ii)(a)1", "Machinery used in the production and exhibition of cinematograph films", 13),
    ShiftClass("film_projection", "IV(ii)(a)2", "Projecting equipment for exhibition of films", 13),
    ShiftClass("glass_furnaces", "IV(ii)(b)1", "Glass manufacturing: recuperative and regenerative glass melting furnaces", 13),
    ShiftClass("steel_sinter_plant", "IV(ii)(g)1", "Steel: sinter plant", 20),
    ShiftClass("steel_blast_furnace", "IV(ii)(g)2", "Steel: blast furnace", 20),
    ShiftClass("steel_coke_ovens", "IV(ii)(g)3", "Steel: coke ovens", 20),
    ShiftClass("steel_rolling_mill", "IV(ii)(g)4", "Steel: rolling mill in steel plant", 20),
    ShiftClass("steel_converter", "IV(ii)(g)5", "Steel: basic oxygen furnace converter", 25),
    ShiftClass("metals_roll_grinder", "IV(ii)(h)7", "Non-ferrous metals: roll grinder", 40),
    ShiftClass("metals_soaking_pit", "IV(ii)(h)8", "Non-ferrous metals: soaking pit", 30),
    ShiftClass("metals_annealing_furnace", "IV(ii)(h)9", "Non-ferrous metals: annealing furnace", 30),
    ShiftClass("metals_rolling_mills", "IV(ii)(h)10", "Non-ferrous metals: rolling mills", 30),
    ShiftClass("metals_surface_miner", "IV(ii)(h)12", "Non-ferrous metals: surface miner, ripper dozer, etc., used in mines", 25),
    ShiftClass("construction_concreting", "IV(ii)(k)1", "Civil construction: concreting, crushing, piling equipments and road making equipments", 12),
    ShiftClass("construction_heavy_lift", "IV(ii)(k)2", "Civil construction: heavy lift equipments (cranes)", 20),
    ShiftClass("construction_earth_moving", "IV(ii)(k)4", "Civil construction: earth-moving equipments", 9),
)
_BY_KEY = {c.key: c for c in CLASSES}


def shift_class(key: Optional[str]) -> Optional[ShiftClass]:
    return _BY_KEY.get(key or "")


@dataclass(frozen=True)
class ShiftDays:
    """The days of one month an asset worked more than one shift. No day is in both."""
    double: int = 0
    triple: int = 0

    @property
    def any(self) -> bool:
        return bool(self.double or self.triple)

    @property
    def total(self) -> int:
        return self.double + self.triple

    def words(self) -> str:
        said = [f"{n} day{'s' if n != 1 else ''} on {name} shift" for n, name in ((self.double, "double"), (self.triple, "triple")) if n]
        return " and ".join(said)


SINGLE_SHIFT = ShiftDays()


def uplift(month_share_paise: int, days_in_month: int, days: ShiftDays) -> int:
    """What the days add to the month's charge. `month_share_paise` is the WHOLE month's share of the year's figure, before any part month, so a
    day costs the same whichever day it is. Floored, as every charge is."""
    if not days.any or month_share_paise <= 0:
        return 0
    return month_share_paise * (50 * days.double + 100 * days.triple) // (100 * days_in_month)
