"""Freight, packing, insurance and other charges on a sales invoice (POST-B-199).

THE ACT, READ (docs/compliance/sources/gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt)
    * s.2(30), the illustration: "Where goods are packed and transported with insurance, the supply of goods, packing materials, transport and
      insurance is a composite supply and supply of goods is a principal supply".
    * s.8(a): a composite supply "shall be treated as a supply of such principal supply".
    * s.15(2)(c): the value of supply includes "incidental expenses, including commission and packing, charged by the supplier to the recipient of
      a supply and any amount charged for anything done by the supplier in respect of the supply ... at the time of, or before delivery".

    So a charge has no HSN and no rate of its own: it is part of the value of the line it goes with, at that line's code and rate, and it is
    not a second quantity of anything.

WHAT THE ACT DOES NOT SAY, AND WHO SAYS IT
    Where one invoice carries goods at several rates, nothing read says how one freight charge is divided between them. The person making the
    invoice names the line it goes with, or enters a charge for each; the product divides nothing. And whether transport was bundled with the goods
    at all is a fact about the bargain: transport sold under a contract of its own is its own supply, billed as an ordinary line.

WHAT A CHARGE LINE IS
    An ordinary invoice line in every total, journal and return, with `charge_kind` set, a quantity of one, no catalogue item, and the HSN,
    GST rate and value-based cess of an ordinary line on the same invoice. A cess charged by quantity is not on it, because it adds no quantity.

    On a CREDIT OR DEBIT NOTE it is the same amount corrected. A note may correct the freight and nothing else, so there it is not asked for a line to
    go with: its code and rate are the ones on the invoice it corrects, and the person raising the note states them as for any other line.

Pure: no database, no clock.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

FREIGHT, PACKING, INSURANCE, OTHER = "freight", "packing", "insurance", "other"
KINDS = (FREIGHT, PACKING, INSURANCE, OTHER)
LABELS = {FREIGHT: "Freight", PACKING: "Packing", INSURANCE: "Insurance", OTHER: "Other charge"}

NOTHING_TO_GO_WITH = ("goes with a line of this invoice, and none has its HSN or SAC code, GST rate and cess rate. A charge for freight, packing or "
                      "insurance is part of the value of what is supplied (CGST Act sections 2(30), 8(a) and 15(2)(c)), so it takes that "
                      "line's code and rate.")


def _get(line: Any, key: str) -> Any:
    return line.get(key) if isinstance(line, Mapping) else getattr(line, key, None)


def is_charge(line: Any) -> bool:
    return bool(_get(line, "charge_kind"))


def _rate_bps(line: Any) -> int:
    bps = _get(line, "gst_rate_bps")
    return int(bps) if bps is not None else int(round(float(_get(line, "gst_rate_percent") or 0) * 100))


def _taxed_as(line: Any) -> tuple[str, int, int]:
    """What decides the tax on a rupee of the line: its code, its rate, and the cess charged on value."""
    return ((_get(line, "hsn_sac") or "").strip(), _rate_bps(line), int(_get(line, "cess_rate_bps") or 0))


def line_it_goes_with(charge: Any, lines: Iterable[Any]) -> Optional[Any]:
    """The first ordinary line taxed as the charge is. Where several are, the tax and the return are the same whichever it is."""
    return next((ln for ln in lines if not is_charge(ln) and _taxed_as(ln) == _taxed_as(charge)), None)


def amount_problem(line: Any, n: Optional[int] = None) -> Optional[str]:
    """Why one line cannot be a charge, whatever it stands beside, or None: it is an amount, so it has no quantity, item, order or cess per unit."""
    if not is_charge(line):
        return None
    what = LABELS.get(str(_get(line, "charge_kind")), "The charge") + (f" (line {n})" if n else "")
    if float(_get(line, "quantity") or 0) != 1 or _get(line, "service_catalogue_id") or _get(line, "sales_order_line_id"):
        return f"{what} is an amount, not a quantity of a product or a line of an order. Send it with a quantity of one and no product."
    if int(_get(line, "cess_specific_paise_per_unit") or 0):
        return f"{what} adds no quantity, so a cess charged by quantity is not on it."
    return None


def problem(lines: Iterable[Any]) -> Optional[str]:
    """Why these lines cannot be one invoice's, or None. Asked of the whole list, because a charge is judged against the others."""
    held = list(lines)
    for n, ln in enumerate(held, 1):
        if not is_charge(ln):
            continue
        why = amount_problem(ln, n)
        if why:
            return why
        if line_it_goes_with(ln, held) is None:
            return f"{LABELS.get(str(_get(ln, 'charge_kind')), 'The charge')} (line {n}) {NOTHING_TO_GO_WITH}"
    return None


def for_a_quantity_summary(lines: Iterable[Mapping[str, Any]]) -> list[dict]:
    """The lines as a summary by HSN and unit counts them (GSTR-1 Table 12): a charge's value goes in the row of the line it goes with, in that
    line's unit, and its quantity of one is not counted."""
    held = [dict(ln) for ln in lines]
    out = []
    for ln in held:
        if is_charge(ln):
            principal = line_it_goes_with(ln, held)
            # A note may correct the charge alone, with none of the goods beside it: value with no quantity, under OTH (others).
            ln = {**ln, "quantity": 0, "unit": principal.get("unit") if principal is not None else "OTH"}
        out.append(ln)
    return out
