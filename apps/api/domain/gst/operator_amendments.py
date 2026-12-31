"""GSTR-1 Tables 14A and 15A: correcting what a filed return said of supplies through e-commerce operators (POST-A-916).

WHERE THE SHAPE AND THE LIMITS COME FROM
    GSTN's Returns Offline Tool V3.2.4, `utility/returnStructure.js` (`supecoa` is `{"clttxa": [...], "paytxa": [...]}`; `ecoma` is `{"b2ba", "b2ca", "urp2ba",
    "urp2ca"}`), and GSTN's GSTR-1 manual, steps 21 and 22:
      * 14A finds the filed row by its month and the operator's GSTIN, and the operator, the net value and the taxes may be revised;
      * 15A finds a document by its number, and its supplier, recipient, date, place of supply and items may be revised;
      * a consumer row is found by its month, supplier and place of supply; a new place of supply may be added for a supplier who has a row, and one that
        should not be there is saved at nil;
      * a record that was never filed is not there to amend, and one tab's record cannot become another's.
    So a row nothing was filed for, a document gone from the books and one that moved to another tab are asked of the CA and never drafted.

WHAT AN ENTRY IS
    The whole of what the books now say, beside what the portal finds the filed entry by (`omon`, `oetin`, `oinum` with `oidt`), as every other amendment is.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterator, Mapping, Optional

from domain.gst import gstr1_items
from domain.gst.gstr1_operator_tables import NEW_ROW
from domain.gst.money import paise_to_rupees_2dp as _rupees

SECTION_TABLE = {"supecoa": "14A", "ecoma": "15A"}
#: Of each document tab: its filed key, and the GSTINs that say whose it is.
_DOCUMENT_TABS = {"b2ba": ("b2b", ("stin", "rtin")), "urp2ba": ("urp2b", ("rtin",))}
_FLAT_TABS = {"b2ca": "b2c", "urp2ca": "urp2c"}
_NATURES = {"clttxa": "clttx", "paytxa": "paytx"}
_FIGURES_14 = ("suppval", "igst", "cgst", "sgst", "cess")
_HEADS = ("txval", "iamt", "camt", "samt", "csamt")
_REPORTED = ("taxable_paise", "igst_paise", "cgst_paise", "sgst_paise", "cess_paise")
_TAB_WORDS = {"b2ba": "a registered supplier and a registered recipient", "urp2ba": "an unregistered supplier and a registered recipient"}
_SEP = "|"


def _paise(value: Any) -> int:
    """A figure of the file, which is in rupees, as paise; a rate in hundredths of a per cent the same way."""
    return int((Decimal(str(value or 0)) * 100).to_integral_value())


def changes(filed: Optional[Mapping[str, Any]], books: Optional[Mapping[str, Any]]) -> dict:
    """What moved in Tables 14 and 15 since the return was filed: `entries` to amend, `carry_forward` never declared, `questions` for the CA.

    An entry the portal finds by its month has `by_month` set and no `omon` in its node: only the caller knows the month."""
    out: dict[str, list] = {"entries": [], "carry_forward": [], "questions": []}
    _table_14(filed or {}, books or {}, out)
    _documents(filed or {}, books or {}, out)
    _consumer_rows(filed or {}, books or {}, out)
    return out


def _entry(section: str, group: str, node: dict, *, about: str, why: str, by_month: bool = False) -> dict:
    return {"section": section, "group": group, "node": node, "table": SECTION_TABLE[section], "original_document": about, "reason": why, "by_month": by_month}


def _question(about: str, day: str, party: str, figures: Mapping[str, int], question: str) -> dict:
    return {"doc_no": about, "doc_date": day, "counterparty": party, **{name: int(figures.get(h, 0)) for name, h in zip(_REPORTED, _HEADS, strict=True)}, "question": question}


# ── Table 14A ────────────────────────────────────────────────────────────────

def _operators(payload: Mapping[str, Any], key: str) -> dict[str, dict[str, int]]:
    return {str(row.get("etin") or ""): {f: _paise(row.get(f)) for f in _FIGURES_14} for row in (payload.get("supeco") or {}).get(key) or []}


def _table_14(filed: Mapping[str, Any], books: Mapping[str, Any], out: dict) -> None:
    for tab, key in _NATURES.items():
        was, now = _operators(filed, key), _operators(books, key)
        renamed = _renamed({e: f for e, f in was.items() if e not in now}, {e: f for e, f in now.items() if e not in was})
        for operator in sorted(was):
            new = renamed.get(operator, operator)
            figures = now.get(new) or dict.fromkeys(_FIGURES_14, 0)
            if new == operator and figures == was[operator]:
                continue
            why = f"The operator's GSTIN is now {new}." if new != operator else "The operator's total changed after the return was filed."
            if tab == "paytxa":
                why += " The tax columns are nil because the operator pays it: add its figures on the portal if you gave them there."
            out["entries"].append(_entry("supecoa", tab, {"oetin": operator, "etin": new, **{f: _rupees(figures[f]) for f in _FIGURES_14}},
                                         about=f"Table 14 · {operator}", why=why, by_month=True))
        for operator in sorted(set(now) - set(was) - set(renamed.values())):
            figures = now[operator]
            out["questions"].append(_question(f"Table 14 · {operator}", "", operator, dict(zip(_HEADS, (figures[f] for f in _FIGURES_14), strict=True)), (
                "The return was filed with no row for this e-commerce operator. Table 14A corrects a row that was filed, and nothing we have read says where one that was "
                "left out goes. Settle it on the portal.")))


def _renamed(gone: dict[str, dict], come: dict[str, dict]) -> dict[str, str]:
    """{filed operator: the one the books give in its place}, only where the figures are the same and leave no doubt which is which."""
    out = {}
    for operator, figures in gone.items():
        same = [e for e, f in come.items() if f == figures]
        if len(same) == 1 and sum(1 for f in gone.values() if f == figures) == 1 and any(figures.values()):
            out[operator] = same[0]
    return out


# ── Table 15A, documents ─────────────────────────────────────────────────────

def _held_documents(payload: Mapping[str, Any]) -> dict[str, tuple[str, dict[str, str], dict]]:
    """{document number: (its amendment tab, whose it is, the document)}."""
    out = {}
    for tab, (key, parties) in _DOCUMENT_TABS.items():
        for group in (payload.get("ecom") or {}).get(key) or []:
            for doc in group.get("inv") or []:
                out[str(doc.get("inum") or "")] = (tab, {p: str(group.get(p) or "") for p in parties}, doc)
    return out


def _figures(doc: Mapping[str, Any]) -> dict[str, int]:
    out = dict.fromkeys(_HEADS, 0)
    for item in doc.get("itms") or []:
        row = gstr1_items.item_detail(item)
        for h in _HEADS:
            out[h] += _paise(row.get(h))
    return out


def _says(tab: str, parties: Mapping[str, str], doc: Mapping[str, Any]) -> tuple:
    """All that a filed document declares, in a form that does not turn on how a number was written."""
    by_rate = sorted((_paise(row.get("rt")), *(_paise(row.get(h)) for h in _HEADS)) for row in map(gstr1_items.item_detail, doc.get("itms") or []))
    return (tab, sorted(parties.items()), *(str(doc.get(k) or "") for k in ("idt", "pos", "sply_ty", "inv_typ")), _paise(doc.get("val")), by_rate)


def _documents(filed: Mapping[str, Any], books: Mapping[str, Any], out: dict) -> None:
    was, now = _held_documents(filed), _held_documents(books)
    for number in sorted(was):
        tab, parties, doc = was[number]
        day, party = str(doc.get("idt") or ""), parties.get("stin") or parties["rtin"]
        if number not in now:
            out["questions"].append(_question(number, day, party, _figures(doc), (
                "This document was declared in Table 15 of the filed return and the books no longer have it there. Amend the entry to nil, or leave it? Which is right "
                "depends on why it went.")))
            continue
        if _says(*now[number]) == _says(tab, parties, doc):
            continue
        new_tab, new_parties, new = now[number]
        if new_tab != tab:
            out["questions"].append(_question(number, day, party, _figures(doc), (
                f"This was declared in Table 15 as between {_TAB_WORDS[tab]} and the books now make it one between {_TAB_WORDS[new_tab]}. The portal corrects an entry inside "
                "its own part of the table and cannot move it. How to correct it is for you to decide.")))
            continue
        node = {**{k: v for k, v in new.items() if k != "itms"}, "oinum": number, "oidt": day, "itms": gstr1_items.as_wrapped_rows(new.get("itms")), **NEW_ROW}
        out["entries"].append(_entry("ecoma", _SEP.join((tab, *new_parties.values())), node, about=number, why="Changed after the return was filed."))
    for number in sorted(set(now) - set(was)):
        _tab, parties, doc = now[number]
        out["carry_forward"].append({
            "doc_no": number, "doc_date": str(doc.get("idt") or ""), "section": "ecom", "counterparty": parties.get("stin") or parties["rtin"],
            **dict(zip(_REPORTED, _figures(doc).values(), strict=True)),
            "reason": "Not in Table 15 of the filed return, so there is no entry to amend. It belongs in this period's Table 15, with its own original date."})


# ── Table 15A, supplies to consumers ─────────────────────────────────────────

def _consumer_places(payload: Mapping[str, Any], key: str) -> dict[tuple[str, str, str], dict[int, dict[str, int]]]:
    """{(supplier, place of supply, INTER or INTRA): {rate in hundredths: its five figures}}."""
    out: dict = {}
    for row in (payload.get("ecom") or {}).get(key) or []:
        place = out.setdefault((str(row.get("stin") or ""), str(row.get("pos") or ""), str(row.get("sply_ty") or "")), {})
        into = place.setdefault(_paise(row.get("rt")), dict.fromkeys(_HEADS, 0))
        for h in _HEADS:
            into[h] += _paise(row.get(h))
    return out


def _consumer_rows(filed: Mapping[str, Any], books: Mapping[str, Any], out: dict) -> None:
    for tab, key in _FLAT_TABS.items():
        was, now = _consumer_places(filed, key), _consumer_places(books, key)
        suppliers = {supplier for supplier, _pos, _type in was}
        for place in sorted(set(was) | set(now)):
            before, after = was.get(place) or {}, now.get(place) or {}
            if before == after:
                continue
            supplier, pos, supply_type = place
            about = f"Table 15 · {supplier or 'suppliers with no GSTIN'} · {pos}"
            if supplier not in suppliers:
                total = {h: sum(f[h] for f in after.values()) for h in _HEADS}
                out["questions"].append(_question(about, "", supplier, total, (
                    "The return was filed with no supplies to consumers for this supplier, so there is no entry for Table 15A to correct. Settle it on the portal.")))
                continue
            # The portal opens the place as a whole: every rate it now has, and at nil each rate it no longer has.
            rows = {rate: after.get(rate) or dict.fromkeys(_HEADS, 0) for rate in sorted(set(before) | set(after))}
            node = {"pos": pos, "sply_ty": supply_type, "itms": [
                {"rt": rate / 100, "txval": _rupees(f["txval"]),
                 **gstr1_items.heads(is_interstate=supply_type == "INTER", igst_paise=f["iamt"], cgst_paise=f["camt"], sgst_paise=f["samt"], cess_paise=f["csamt"])}
                for rate, f in rows.items()], **NEW_ROW}
            out["entries"].append(_entry("ecoma", _SEP.join((tab, *([supplier] if tab == "b2ca" else []))), node, about=about, by_month=True,
                                         why="The totals of supplies to consumers changed after the return was filed."))


# ── The two sections of a file ───────────────────────────────────────────────

def add_to_section(grouped: dict, entry: Mapping[str, Any]) -> None:
    """One entry into the section's own shape."""
    tab, *parties = str(entry.get("group") or "").split(_SEP)
    rows: list[dict[str, Any]] = grouped.setdefault(entry["section"], {}).setdefault(tab, [])
    keys, inside = _WHOSE[tab]
    if not keys:
        rows.append(entry["node"])
        return
    whose = dict(zip(keys, parties, strict=True))
    bucket = next((b for b in rows if all(b.get(k) == v for k, v in whose.items())), None)
    if bucket is None:
        bucket = dict[str, Any](whose)
        bucket[inside] = []
        rows.append(bucket)
    bucket[inside].append(entry["node"])


#: Of each tab: the GSTINs its groups are kept under and the name of the list inside one; no GSTIN is a tab whose rows are not grouped.
_WHOSE: dict[str, tuple[tuple[str, ...], str]] = {
    "clttxa": ((), ""), "paytxa": ((), ""), "b2ba": (("stin", "rtin"), "inv"), "urp2ba": (("rtin",), "inv"), "b2ca": (("stin",), "posItms"), "urp2ca": ((), "")}


def entries_of(payload: Optional[Mapping[str, Any]]) -> Iterator[dict]:
    """Every entry a payload's Tables 14A and 15A hold, as `changes` gives them: {section, group, node}."""
    for section in SECTION_TABLE:
        for tab, rows in ((payload or {}).get(section) or {}).items():
            keys, inside = _WHOSE[tab]
            for row in rows or []:
                if keys:
                    group = _SEP.join((tab, *(str(row.get(k) or "") for k in keys)))
                    yield from ({"section": section, "group": group, "node": node} for node in row.get(inside) or [])
                else:
                    yield {"section": section, "group": tab, "node": row}


# ── What an amendment changed, for the annual return ─────────────────────────

@dataclass(frozen=True)
class Amended:
    """One entry of Table 14A(b) or 15A: what it replaces, what it now stands as, and its new figures in paise."""
    was: tuple
    now: tuple
    figures: Mapping[str, int]
    is_through_an_operator: bool
    about: str
    #: The month the entry is found by, or "" for a document, which has a day.
    month: str = ""
    dated: str = ""


def _summed(rows: Any) -> dict[str, int]:
    return _figures({"itms": rows})


def declared(payload: Optional[Mapping[str, Any]], period: str) -> Iterator[tuple[tuple, dict[str, int]]]:
    """(what an amendment would find it by, its figures) for every row of Tables 14(b) and 15 of one return. Table 14(a) repeats other tables and is left out."""
    for operator, f in _operators(payload or {}, "paytx").items():
        yield ("14b", period, operator), dict(zip(_HEADS, (f[k] for k in _FIGURES_14), strict=True))
    for number, (_tab, _parties, doc) in _held_documents(payload or {}).items():
        yield ("15", number), _figures(doc)
    for key in _FLAT_TABS.values():
        for (supplier, pos, supply_type), by_rate in _consumer_places(payload or {}, key).items():
            yield ("15", period, supplier, pos, supply_type), {h: sum(f[h] for f in by_rate.values()) for h in _HEADS}


def amended(payload: Optional[Mapping[str, Any]]) -> Iterator[Amended]:
    """Every entry of Tables 14A(b) and 15A of one return."""
    for e in entries_of(payload):
        node, tab, *parties = e["node"], *str(e["group"]).split(_SEP)
        month = str(node.get("omon") or "")
        if tab == "clttxa":
            continue
        if tab == "paytxa":
            was, now = (("14b", month, str(node.get(k) or "")) for k in ("oetin", "etin"))
            figures = {h: _paise(node.get(f)) for h, f in zip(_HEADS, _FIGURES_14, strict=True)}
            yield Amended(was, now, figures, True, f"e-commerce operator {was[2]}, {month}", month=month)
        elif tab in _DOCUMENT_TABS:
            number = str(node.get("oinum") or "")
            yield Amended(("15", number), ("15", str(node.get("inum") or number)), _summed(node.get("itms")), False, number, dated=str(node.get("oidt") or ""))
        else:
            place = ("15", month, parties[0] if parties else "", str(node.get("pos") or ""), str(node.get("sply_ty") or ""))
            yield Amended(place, place, _summed(node.get("itms")), False, f"supplies to consumers under Table 15, {month}", month=month)
