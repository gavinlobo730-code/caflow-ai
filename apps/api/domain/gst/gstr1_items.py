"""The rate rows inside a GSTR-1 entry: which tax heads one carries, and how one is read back (POST-A-803).

WHERE THE SHAPE COMES FROM
    GSTN's own Returns Offline Tool V3.2.4, `utility/returnStructure.js`, `getItm`. For each rate the tool writes the taxable value, the rate and
    the heads that supply is charged under: `iamt` where it is inter-State, `camt` and `samt` where it is intra-State, never the other pair as a
    nil, and `csamt` always. It matters because the tool READS the same thing back: a note whose row holds an `iamt`, even a nil one, is taken for
    an inter-State one where the note names no place of supply (`reformateInv`, case 'cdnr').

    Every section wraps the row in `itm_det` beside a row number, EXCEPT exports (`exp`, `expa`) and the B2C and advances tables, whose rows are flat.
    An export row was written wrapped until 26-12-2026, so the tool read no taxable value and no tax from it.

WHY READING IS HERE TOO
    A return already saved or filed holds the older shape. `item_detail` reads either, so a figure in a stored return is never read as nil.
"""
from __future__ import annotations

from typing import Any, Optional

from domain.gst.money import paise_to_rupees_2dp as _rupees

#: Sections whose rate rows are written flat, with no `itm_det` and no row number.
FLAT_ROW_SECTIONS = frozenset({"exp", "expa", "b2csa", "at", "ata", "txpd", "txpda"})


def heads(*, is_interstate: bool, igst_paise: int, cgst_paise: int, sgst_paise: int, cess_paise: int) -> dict[str, float]:
    """The tax heads of one row, in rupees. A head that was charged is always written, whatever the supply is marked as: leaving a charged tax out of
    the return would hide the contradiction the validator is there to report."""
    out: dict[str, float] = {}
    if is_interstate or igst_paise:
        out["iamt"] = _rupees(igst_paise)
    if not is_interstate or cgst_paise or sgst_paise:
        out["camt"], out["samt"] = _rupees(cgst_paise), _rupees(sgst_paise)
    out["csamt"] = _rupees(cess_paise)
    return out


def item_detail(item: Optional[dict[str, Any]]) -> dict[str, Any]:
    """The figures of one rate row, whether they are under `itm_det` or flat."""
    item = item or {}
    det = item.get("itm_det")
    return det if isinstance(det, dict) else item


def as_flat_rows(itms: Any) -> list[dict[str, Any]]:
    """An entry's rows without the wrapper, which is how an export's are written."""
    return [{k: v for k, v in item_detail(i).items() if k != "num"} for i in itms or []]


def as_wrapped_rows(itms: Any) -> list[dict[str, Any]]:
    """An entry's rows with the wrapper every other document section uses."""
    return [{"num": n, "itm_det": {k: v for k, v in item_detail(i).items() if k != "num"}} for n, i in enumerate(itms or [], start=1)]
