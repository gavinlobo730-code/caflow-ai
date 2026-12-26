"""What a quarterly filer furnished through the Invoice Furnishing Facility, and the quarter's GSTR-1 file without it (POST-A-850).

THE RULE. CGST Rule 59(3): "The details of outward supplies furnished using the IFF, for the first and second months of a quarter, shall not be
furnished in FORM GSTR-1 for the said quarter" (docs/compliance/sources/gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt).

THE FILE LEAVES THEM OUT AND THE RETURN KEPT HERE DOES NOT. The quarter's outward supplies are declared in two places, the facility and FORM GSTR-1,
and the portal fills Table 3.1 of the GSTR-3B from both. Everything here that reads a saved GSTR-1 (the tie to the GSTR-3B, the comparison with the
books after filing, the annual return, the amendments a later return owes) asks what was DECLARED for the quarter, so the saved return stays the whole
of it. Only the file that is uploaded, and the totals that go with it, are what is left after the facility.

TABLES 12 AND 13 STAY WHOLE. Rule 59(3) takes out what was furnished, and the facility has neither table (Rule 59(5)).

A DOCUMENT CHANGED AFTER IT WAS FURNISHED IS STILL FURNISHED. It is left out of the file, because the portal already holds it, and named: its
correction is a line of Table 9A (9C for a note), never a second first-time line. So a document is found again by its kind and its number, which no two
of a taxpayer's documents of one kind share in a year (CGST Rule 46(b)), not by its customer or its amount.

It reads nothing and writes nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterator, Optional, Sequence

#: The facility's own sections (`domain/gst/iff.SECTIONS_IN_IFF`): where the documents of one customer sit, and what each is numbered by.
_LIST = {"b2b": "inv", "cdnr": "nt", "b2ba": "inv", "cdnra": "nt"}
_NUMBER = {"b2b": "inum", "cdnr": "nt_num", "b2ba": "inum", "cdnra": "nt_num"}
_DATE = {"b2b": "idt", "cdnr": "nt_dt", "b2ba": "idt", "cdnra": "nt_dt"}
_KIND = {"b2b": "Invoice", "b2ba": "Amended invoice (Table 9A)"}
_NOTE = {"C": "Credit note", "D": "Debit note"}
_CORRECT_IN = {"b2b": "Table 9A", "cdnr": "Table 9C", "b2ba": "Table 9A", "cdnra": "Table 9C"}
HEADS = (("taxable", "txval"), ("igst", "iamt"), ("cgst", "camt"), ("sgst", "samt"))


def _paise(value: object) -> int:
    return int((Decimal(str(value or 0)) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _nodes(payload: dict) -> Iterator[tuple[str, dict, dict]]:
    """(section, the customer's group, the document) for every document of the facility's sections in a GSTR-1 or facility payload."""
    for section, key in _LIST.items():
        for group in payload.get(section) or []:
            for node in (group or {}).get(key) or []:
                yield section, group, node


def key_of(section: str, node: dict) -> str:
    """What a document is found again by: its section, whether it is a credit or a debit note, and its number."""
    kind = str(node.get("ntty") or "") if section in ("cdnr", "cdnra") else ""
    return "|".join((section, kind, str(node.get(_NUMBER[section]) or "")))


def _label(section: str, node: dict) -> str:
    if section in _KIND:
        return _KIND[section]
    note = _NOTE.get(str(node.get("ntty") or ""), "Note")
    return note if section == "cdnr" else f"Amended {note.lower()} (Table 9C)"


def amounts(section: str, node: dict) -> dict[str, int]:
    """What one document adds to the return's two totals, in paise. Those totals are its INVOICES' (`gstr1_builder.build_gstr1`): a note is declared in a
    table of its own and an amendment is no supply of the period, so both add nothing to them."""
    out = {name: 0 for name, _ in HEADS}
    if section != "b2b":
        return out
    for item in node.get("itms") or []:
        detail = (item or {}).get("itm_det") or {}
        for name, key in HEADS:
            out[name] += _paise(detail.get(key))
    return out


def documents(payload: dict) -> list[dict]:
    """The documents of a facility payload, as they are recorded: each with the very line that was furnished, so a later change can be seen."""
    return [{"key": key_of(section, node), "section": section, "kind": _label(section, node), "number": str(node.get(_NUMBER[section]) or ""),
             "date": str(node.get(_DATE[section]) or ""), "ctin": str(group.get("ctin") or ""), "value_paise": _paise(node.get("val")),
             "node": node} for section, group, node in _nodes(payload)]


@dataclass(frozen=True)
class FurnishedMonth:
    """One month recorded as furnished."""
    period: str
    furnished_on: str
    documents: Sequence[dict]


@dataclass
class QuarterFile:
    """The quarter's file after what was furnished is taken out."""
    payload: dict
    left_out: list[dict] = field(default_factory=list)
    changed: list[dict] = field(default_factory=list)
    amounts_left_out: dict[str, int] = field(default_factory=lambda: {name: 0 for name, _ in HEADS})


def _gone(doc: dict, month: FurnishedMonth) -> dict:
    return {"reference_no": doc["number"], "kind": doc["kind"], "furnished_for": month.period,
            "reason": (f"Furnished through the facility for {month.period[:2]}/{month.period[2:]} to {doc['ctin']}, and not among this quarter's documents "
                       f"to registered customers any more. The portal still holds it: correct it in {_CORRECT_IN[doc['section']]}.")}


def _changed(doc: dict, month: FurnishedMonth, group: dict) -> Optional[dict]:
    now, then = group["_node"], doc["node"]
    if now == then and group["_ctin"] == doc["ctin"]:
        return None
    what = (f"to {doc['ctin']} and is now to {group['_ctin'] or 'no GSTIN'}" if group["_ctin"] != doc["ctin"]
            else "and has been changed in the books since")
    return {"reference_no": doc["number"], "kind": doc["kind"], "furnished_for": month.period,
            "reason": (f"Furnished through the facility for {month.period[:2]}/{month.period[2:]} {what}. It is left out of this file because the portal "
                       f"already holds it as furnished; declare the correction in {_CORRECT_IN[doc['section']]}.")}


def without_furnished(payload: dict, months: Sequence[FurnishedMonth]) -> QuarterFile:
    """`payload` (a quarter's GSTR-1) less every document recorded as furnished for one of its months. The input is not changed."""
    now: dict[str, dict[str, Any]] = {key_of(s, node): {"_node": node, "_ctin": str(group.get("ctin") or ""), "_section": s} for s, group, node in _nodes(payload)}
    out = QuarterFile(payload=dict(payload))
    taken: set[str] = set()
    for month in months:
        for doc in month.documents:
            found = now.get(doc["key"])
            if found is None:
                out.changed.append(_gone(doc, month))
                continue
            if doc["key"] in taken:
                continue
            taken.add(doc["key"])
            out.left_out.append({k: doc[k] for k in ("key", "kind", "number", "date", "ctin", "value_paise")} | {"furnished_for": month.period})
            for name, paise in amounts(found["_section"], found["_node"]).items():
                out.amounts_left_out[name] += paise
            if told := _changed(doc, month, found):
                out.changed.append(told)
    for section, key in _LIST.items():
        if section not in payload:
            continue
        kept = [{**g, key: [n for n in g.get(key) or [] if key_of(section, n) not in taken]} for g in payload[section]]
        kept = [g for g in kept if g[key]]
        if kept:
            out.payload[section] = kept
        else:
            out.payload.pop(section)
    return out
