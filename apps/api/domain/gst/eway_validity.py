"""
How long an e-way bill is valid for — Rule 138(10) of the CGST Rules.

WHAT WAS WRONG (SALES-28)
    `ewb_valid_upto` arrives on `RecordEWBGeneratedRequest` as a string the CA
    TYPES, re-keyed off the portal. `distance_km` is captured on
    `GenerateEWBRequest`, stored by migration 156, and read by nothing. So the
    validity the product holds is whatever somebody copied by hand, and the one
    input that determines it sits unused beside it.

    That matters because an expired e-way bill is not a paperwork problem: the
    consignment is liable to detention and the goods and conveyance to seizure
    under §129. A CA who cannot see a bill about to expire cannot extend it,
    and Rule 138(10)'s own proviso allows extension only within eight hours
    either side of expiry.

THE RULE
    Rule 138(10), as amended by Notification 94/2020-Central Tax with effect
    from 01-01-2021:

      * ordinary cargo — one day for the first 200 km, and one further day for
        every 200 km "or part thereof" after that;
      * Over Dimensional Cargo, and multimodal movement where one leg is by
        ship — one day for the first 20 km, and one further day for every 20 km
        or part thereof. Only the ODC half is decided here; the ship half
        cannot be, and SHIP_MULTIMODAL_CAVEAT below says why.

    "One day" is not twenty-four hours. The Explanation to the rule counts a
    day as the period expiring at MIDNIGHT of the day immediately following the
    date of generation, so a bill generated at 23:55 has almost none of its
    first day left. Computing it as `generated + 24h` overstates validity on
    every bill and understates it on none — the direction that gets a lorry
    detained.

    ⚠️ READ AGAIN ON 24-12-2026 (POST-A-732), AND NOT SETTLED. The paragraph
    above, and "23:55 leaves five minutes" in `validity_for`, take "midnight of
    the day immediately following the date of generation" to be the midnight at
    which the day of generation ENDS. The same words can mean the midnight at
    which the FOLLOWING day ends, and NIC's own sample response reads that way
    if it was a one-day bill (EwbDt 2020-08-05 15:18:00, EwbValidTill
    2020-08-06 23:59:00, docs/compliance/sources/e-invoice/
    generate-irn-api-and-validations.txt; the sample does not show its
    distance, so it settles nothing alone). WHAT IS SERVED follows the second
    reading: every caller takes the DATE of `valid_upto`, which is the day of
    generation plus the days granted, and treats the bill as valid through that
    day, as the recorded `ewb_valid_upto` is ("the last day the bill is valid,
    as the portal printed it"). So the TIME OF DAY of `valid_upto` is not a
    moment of expiry and must not be read as one. The document that settles it
    is the e-way bill portal's FAQ on how a day of validity is counted, which is
    not stored (the site refuses this container). Until then nothing is changed
    in the arithmetic and the portal's printed date stays the authority.
    The extension is "within eight hours from the time of its expiry" (the third
    proviso, as stored), not "eight hours either side" as the header says.

READ ON 30-11-2026 (POST-C-071), in CBIC's own copy of Notification
    94/2020-Central Tax ("in rule 138, in sub-rule (10), with effect from the
    1st day of January, 2021 ... for the figures and letters '100 km.', the
    figures and letters '200 km.' shall be substituted", in serial numbers 1
    and 2) and in Rule 138(10) as consolidated to 01-06-2021 by the GST Council
    Secretariat: serial numbers 3 and 4 give "Upto 20 km" and "every 20 km. or
    part thereof" to "Over Dimensional Cargo [or multimodal shipment in which
    at least one leg involves transport by ship]" (inserted by 31/2019-CT), and
    Explanation 1 counts "each day ... as the period expiring at midnight of
    the day immediately following the date of generation". Every figure here
    matched. The consolidation says it has no legal force, so a later
    amendment to the rule would not show in it; `validity_source` is still
    returned beside every answer, because the portal's own validity date is the
    authority for a consignment and this is a computation of it.

WHAT THIS DELIBERATELY DOES NOT DO
    It does not decide whether an e-way bill is REQUIRED — that is
    `domain/gst/eway.py`, which measures the consignment value against the
    ₹50,000 threshold of Rule 138(1). Nor does it extend a bill: Rule 138(10)'s
    proviso allows that only in a narrow window around expiry and only by the
    transporter on the portal, so it is a fact to record, never an action to
    take here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

#: Rule 138(10) — km covered by the first day, and by each further day.
ORDINARY_SLAB_KM = 200
#: Over Dimensional Cargo, and multimodal movement with a leg by ship.
ODC_SLAB_KM = 20

#: THE VALUE THE DATABASE ACTUALLY HOLDS. `eway_bill_records.vehicle_type` is
#: CHECK-constrained to 'regular' or 'over_dimensional' (migration 156, restated
#: in 319), which is the portal's own Regular/Over Dimensional Cargo choice. An
#: earlier draft of this module matched on invented spellings — 'odc',
#: 'over_dimensional_cargo' — and would have silently given every ODC
#: consignment the 200 km slab while looking as though it handled them.
ODC_VEHICLE_TYPE = "over_dimensional"

#: What to tell a reader about where the figure came from. Returned on every
#: answer, so no screen can present a computed date as the portal's own.
VALIDITY_SOURCE_COMPUTED = "computed from distance under Rule 138(10)"

#: THE SHIP CASE IS NOT DECIDED HERE, AND THE ERROR DIRECTION IS WHY.
#: The 20 km slab reaches ODC "or multimodal shipment in which at least one leg
#: involves transport by ship". `transport_mode` holds ONE mode ('road', 'rail',
#: 'air', 'ship'), so a ship leg of a multimodal movement and a movement wholly
#: by ship are the same row. Taking the 20 km slab yields MORE days, so guessing
#: multimodal on a movement that was not would show a CA a bill as live after it
#: expired — and an expired e-way bill is §129 detention, not paperwork. The
#: literal reading agrees: a single-mode ship movement is not multimodal. So the
#: ordinary slab applies and the caveat below is returned beside the answer.
SHIP_MULTIMODAL_CAVEAT = (
    "Computed on the ordinary 200 km slab. If this movement is multimodal with a "
    "leg by ship, Rule 138(10) gives it the 20 km slab and more days than shown — "
    "take the expiry from the portal.")


@dataclass(frozen=True)
class EwayValidity:
    days: int
    valid_upto: datetime
    slab_km: int
    source: str = VALIDITY_SOURCE_COMPUTED
    caveat: Optional[str] = None


def slab_km_for(vehicle_type: Optional[str] = None) -> int:
    """The km slab Rule 138(10) gives this consignment.

    Keyed on the stored `vehicle_type` rather than a boolean, because the portal
    asks for a vehicle TYPE and a caller passing the value it already holds
    cannot get the polarity backwards. Anything that is not the ODC value —
    including None — takes the ordinary slab, which is the direction that cannot
    overstate validity.
    """
    return ODC_SLAB_KM if (vehicle_type or "").strip().lower() == ODC_VEHICLE_TYPE else ORDINARY_SLAB_KM


def days_for(distance_km: int, *, vehicle_type: Optional[str] = None) -> int:
    """Days of validity for a distance, under Rule 138(10).

    One day for the first slab and one for every part-slab after it, which is
    `ceil(distance / slab)` with a floor of 1 — a zero or negative distance is
    still a movement, and the rule grants no bill less than one day.
    """
    slab = slab_km_for(vehicle_type)
    km = int(distance_km or 0)
    if km <= 0:
        return 1
    # Ceiling division on integers — no float, for the same reason money never
    # uses one: 600/200 must be exactly 3, not 2.9999999999999996.
    return max(1, -(-km // slab))


def validity_for(distance_km: int, generated_at: datetime, *,
                 vehicle_type: Optional[str] = None,
                 transport_mode: Optional[str] = None) -> EwayValidity:
    """When a bill generated at `generated_at` expires.

    MIDNIGHT, per the Explanation, not a rolling 24 hours: the first day ends
    at 00:00 on the day after generation, and each further day adds another
    calendar day. Generation at 23:55 therefore leaves five minutes of the
    first day, which is what the rule says and what the portal does.
    """
    days = days_for(distance_km, vehicle_type=vehicle_type)
    slab = slab_km_for(vehicle_type)
    # Midnight ENDING the day of generation, then one midnight per day granted.
    first_midnight = datetime.combine(generated_at.date() + timedelta(days=1),
                                      datetime.min.time(), tzinfo=generated_at.tzinfo)
    caveat = (SHIP_MULTIMODAL_CAVEAT
              if slab == ORDINARY_SLAB_KM and (transport_mode or "").strip().lower() == "ship"
              else None)
    return EwayValidity(days=days,
                        valid_upto=first_midnight + timedelta(days=days - 1),
                        slab_km=slab, caveat=caveat)


def expiry_gap(distance_km: Optional[int]) -> Optional[str]:
    """Why validity could not be computed for this bill, or None.

    Distance is the only input the rule takes, and it is optional on
    `GenerateEWBRequest`. Without it the answer is refused rather than guessed:
    a validity presented as known and wrong is what gets a consignment
    detained, and the CA can read the real date off the portal.
    """
    if distance_km is None or int(distance_km or 0) <= 0:
        return ("The distance was not recorded, so this bill's validity cannot be "
                "computed under Rule 138(10). Take the expiry date from the portal, "
                "or record the distance and it will be worked out here.")
    return None
