"""What GSTN's own GSTR-3B Excel utility refuses in a figure, asked of the file before the CA uploads it (POST-A-803).

THE SOURCE
    `GSTR3B_Excel_Utility_V5.8.xlsm`, sheet module "GSTR-3B": `Validate_json`, `isValidAmount`, `isAfterEcoSupGoLive`, `isAfterPartCGoLive` and
    `removeInterSupValidation`, stored as `docs/compliance/sources/gst-offline-utilities/gstr3b-excel-utility-v5.8-sheet1.bas.txt`.

WHICH BOX MAY BE BELOW NIL, AND WHEN
    A month whose credit notes exceed its invoices has a figure below nil in Table 3.1, and the portal's own form takes one (GSTR-3B manual, 4.1:
    "set them to zero or negative except ITC"). The utility is narrower and its months are its own: from September 2024 to March 2025 it takes one in
    Tables 3.1, 3.2 and 4; from January 2023 onwards, those months apart, only in 4(A) and 4(D)(2); in any other case in none. Table 5 and 5.1 never.

EVERY ANSWER IS A WARNING. The utility is one of two ways in, and the figure is right as computed: the CA is told which box to look at and where to
type it. An empty list has NOT been accepted by the portal. The utility itself was run on 26-12-2026 and took 49 returns of ours
(`tests/fixtures/gstn_tools/README.md`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Optional

_HEADS = {"txval": "taxable value", "iamt": "IGST", "camt": "CGST", "samt": "SGST", "csamt": "cess"}
#: `9999999999999.99`, both ways, in the whole rupees the return is declared in (CGST Act s.170).
_LARGEST = 9_999_999_999_999

_OUTWARD = {"osup_det": "3.1(a)", "osup_zero": "3.1(b)", "osup_nil_exmp": "3.1(c)", "isup_rev": "3.1(d)", "osup_nongst": "3.1(e)"}
_CREDIT = (
    ("itc_avl", {"IMPG": "4(A)(1)", "IMPS": "4(A)(2)", "ISRC": "4(A)(3)", "ISD": "4(A)(4)", "OTH": "4(A)(5)"}),
    ("itc_rev", {"RUL": "4(B)(1)", "OTH": "4(B)(2)"}),
    ("itc_inelg", {"RUL": "4(D)(1)", "OTH": "4(D)(2)"}),
)
#: The utility's array for January 2023 onwards: C31 to F35 (Table 4(A)) and C42 to F42 (4(D)(2)).
_BELOW_NIL_IN_CREDIT = frozenset({"4(A)(1)", "4(A)(2)", "4(A)(3)", "4(A)(4)", "4(A)(5)", "4(D)(2)"})


@dataclass(frozen=True)
class Finding:
    box: str
    message: str


def _month(period: str) -> Optional[tuple[int, int]]:
    p = (period or "").strip()
    return (int(p[2:]), int(p[:2])) if len(p) == 6 and p.isdigit() else None


def _may_be_below_nil(box: str, table: str, when: tuple[int, int]) -> bool:
    if table in ("3.1", "3.2", "4") and (2024, 9) <= when <= (2025, 3):
        return True
    return when >= (2023, 1) and box in _BELOW_NIL_IN_CREDIT


def _cells(payload: dict) -> Iterator[tuple[str, str, str, int]]:
    """(table, box, head, figure) for every figure the utility holds to `isValidAmount`."""
    for key, box in _OUTWARD.items():
        for head, name in _HEADS.items():
            yield "3.1", box, name, int(((payload.get("sup_details") or {}).get(key) or {}).get(head) or 0)
    for rows in (payload.get("inter_sup") or {}).values():
        for row in rows or []:
            for head in ("txval", "iamt"):
                yield "3.2", f"3.2, State {row.get('pos')}", _HEADS[head], int(row.get(head) or 0)
    credit = payload.get("itc_elg") or {}
    for key, boxes in _CREDIT:
        for row in credit.get(key) or []:
            for head in ("iamt", "camt", "samt", "csamt"):
                yield "4", boxes.get(row.get("ty"), "4"), _HEADS[head], int(row.get(head) or 0)
    for row in (payload.get("inward_sup") or {}).get("isup_details") or []:
        for head, name in (("inter", "supplies from other States"), ("intra", "supplies within the State")):
            yield "5", "5", name, int(row.get(head) or 0)
    for head in ("iamt", "camt", "samt", "csamt"):
        yield "5.1", "5.1", f"{_HEADS[head]} interest", int(((payload.get("intr_ltfee") or {}).get("intr_details") or {}).get(head) or 0)


def findings(payload: Optional[dict]) -> list[Finding]:
    """Every figure of a GSTR-3B file the department's Excel utility would refuse for that month, and why."""
    payload = payload or {}
    when = _month(str(payload.get("ret_period") or ""))
    if when is None:
        return []
    below: dict[str, list[str]] = {}
    out: list[Finding] = []
    for table, box, name, figure in _cells(payload):
        if abs(figure) > _LARGEST:
            out.append(Finding(box, f"Box {box}: the {name} is larger than the return can carry. Check the documents behind it."))
        elif figure < 0 and not _may_be_below_nil(box, table, when):
            below.setdefault(box, []).append(name)
    for box, names in below.items():
        out.append(Finding(box, (
            f"Box {box} is below nil ({', '.join(names)}). That is what the month's documents add up to, but the GST department's Excel utility takes "
            "no figure below nil in this box for this month, so it may refuse the file. Check this box on the portal's own form instead.")))

    # Table 3.2 is OF the supplies in 3.1(a) and 3.1.1(i); the utility compares their IGST until 3.2 leaves the file in November 2025.
    inter_state = sum(int(r.get("iamt") or 0) for rows in (payload.get("inter_sup") or {}).values() for r in rows or [])
    declared = (int(((payload.get("sup_details") or {}).get("osup_det") or {}).get("iamt") or 0)
                + int(((payload.get("eco_dtls") or {}).get("eco_sup") or {}).get("iamt") or 0))
    if inter_state and inter_state > declared:
        out.append(Finding("3.2", (
            "Table 3.2's IGST is more than the IGST in 3.1(a), and the GST department's Excel utility refuses that: 3.2 is a part of 3.1(a). "
            "A credit note to a registered customer in another State can cause it. Check the month's inter-State credit notes.")))
    return out
