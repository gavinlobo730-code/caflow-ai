"""The month an asset is sold in (Companies Act 2013, Schedule II Part C, Note 2; POST-A-113).

Note 2: "Where, during any financial year, any addition has been made to any asset, or where any asset has been sold, discarded, demolished or
destroyed, the depreciation on such assets shall be calculated on a pro rata basis from the date of such addition or, as the case may be, up
to the date on which such asset has been sold, discarded, demolished or destroyed."

So the days of the month before the sale are charged. WHETHER THE DAY OF THE SALE IS ONE OF THEM the words "up to the date" do not settle, and
the product does not settle it for the CA: both readings are worked out and shown, and the one they choose is recorded with the disposal. Where
the two come to the same amount there is nothing to choose.

WHAT WAS CHARGED FOR DAYS AFTER THE SALE COMES BACK WITH IT. A month is charged at its end, and a sale in it is often recorded later, so the
month of the sale, and months after it, may be charged already. The entry dated the day of the sale is then the difference between the days up
to the sale and what those months charged, a credit to the expense. That is right only inside one financial year: a month charged in the next
year belongs to that year's accounts, so it is reversed there first, as every other correction of it.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from typing import Callable, Optional

from domain.money_sentence import rupee_text

NOTE_2 = ("Schedule II, Part C, Note 2: where an asset has been sold, discarded, demolished or destroyed, depreciation is calculated pro rata "
          "\"up to the date on which such asset has been sold, discarded, demolished or destroyed\".")


@dataclass(frozen=True)
class Reading:
    day_counted: bool
    days: int
    depreciation_paise: int          # for the days of the month up to the sale
    adjustment_paise: int            # what the entry dated the day of the sale charges, or takes back where negative


@dataclass(frozen=True)
class MonthOfSale:
    month: str                       # "2026-10"
    days_in_month: int
    already_charged_paise: int = 0   # by the entries of this month and any after it
    readings: tuple[Reading, ...] = ()

    @property
    def choice_needed(self) -> bool:
        return len({r.adjustment_paise for r in self.readings}) > 1

    def settle(self, day_counted: Optional[bool]) -> Optional[Reading]:
        """The reading to charge. None where the asset bears no depreciation. Raises ValueError, in words, where a choice is still to be made."""
        if day_counted is None and self.choice_needed:
            with_day, without = self.readings
            raise ValueError(
                f"Say whether the day of the sale is counted. Depreciation runs \"up to the date\" of the sale (Schedule II Part C Note 2), which "
                f"does not settle it: {with_day.days} days, {rupee_text(with_day.depreciation_paise)}, with the day, or {without.days} days, "
                f"{rupee_text(without.depreciation_paise)}, without it.")
        return next((r for r in self.readings if r.day_counted is day_counted), self.readings[0] if self.readings else None)


def _parts(iso: str) -> tuple[int, int, int]:
    return int(iso[:4]), int(iso[5:7]), int(iso[8:10])


def _year_begins(iso: str) -> int:
    """The calendar year the financial year of a day begins in."""
    y, m = int(iso[:4]), int(iso[5:7])
    return y if m >= 4 else y - 1


def _words(iso: str) -> str:
    return f"{int(iso[8:10])} {calendar.month_name[int(iso[5:7])]} {iso[:4]}"


def cannot_be_charged_to(disposal_date: str, purchase_date: str, posted_through: Optional[str], brought_over_on: Optional[str]) -> Optional[str]:
    """Why the days up to this sale cannot be worked out yet, in a sentence, or None. Asked once every earlier month is charged."""
    if disposal_date < purchase_date:
        return f"The asset was bought on {_words(purchase_date)}, after this date."
    if brought_over_on and str(brought_over_on)[:10] > disposal_date:
        return (f"The asset was brought over with its depreciation stated as at {_words(str(brought_over_on))}, after this date, so it was still held "
                "then. Date the disposal after that, or correct the opening register.")
    posted = str(posted_through or "")[:7]
    if posted and _year_begins(posted) > _year_begins(disposal_date):
        return (f"Depreciation is posted through {calendar.month_name[int(posted[5:7])]} {posted[:4]}, in the financial year after this sale. That year's "
                f"charge is taken back in that year: reverse {posted} first, and each month back to the April, then record the sale.")
    return None


def work_out(disposal_date: str, purchase_date: str, already_charged_paise: int, charge_for: Callable[[int, int], int]) -> MonthOfSale:
    """Both readings of the month of the sale. `charge_for(days, days_in_month)` is what that many days of the month cost."""
    y, m, day = _parts(disposal_date)
    month, days_in_month = disposal_date[:7], calendar.monthrange(y, m)[1]
    first = _parts(purchase_date)[2] if purchase_date[:7] == month else 1
    readings = []
    for counted, days in ((True, day - first + 1), (False, day - first)):
        charge = charge_for(days, days_in_month)
        readings.append(Reading(counted, days, charge, charge - already_charged_paise))
    return MonthOfSale(month, days_in_month, already_charged_paise, tuple(readings))
