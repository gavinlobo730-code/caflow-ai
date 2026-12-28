"""FORM GSTR-1A: what a filed GSTR-1 left out or said wrongly, by the table it is entered in, and what the return says once it has been (POST-B-097).

THE TEXT (`docs/compliance/sources/gst-notifications/`)
    The proviso to rule 59(1) (Notification 12/2024-Central Tax, in force 10-07-2024): after the GSTR-1 of a tax period is furnished "but before filing of return in FORM
    GSTR-3B for the said tax period", a person may "amend or furnish additional details of outward supplies" of that period in FORM GSTR-1A. The form's own instructions:
      2    it is open from the due date of the GSTR-1 or the day it was filed, whichever is later, until the GSTR-3B of the same period is filed;
      4    an amendment that changes the recipient's GSTIN is not allowed in it;
      5    what it declares reaches the recipient in the next open GSTR-2B;
      6    additional documents go in Tables 4A, 4B, 5, 6 and 9B; a place of supply with any rate already declared in Table 7 or 11 is corrected in Table 10 or 11(II) and never
           added to; Table 8 takes only additional details; Table 12 takes the differential part, with a minus sign where it falls; 9A and 9C amend a document.
    GSTN's FAQs: it "can be filed only once for a particular tax period".

WHAT THIS IS NOT. No schema of the form's upload file has been read, so nothing here writes one: the CA types these entries on the portal. Where the text gives no way to say
something (a document filed and since cancelled, one that moved to another table, a nil-rated total that fell) the entry is asked of the CA with the reason, never drafted.

WHY THE RESULT IS KEPT. A filed GSTR-1 is what later months are compared with. Once a GSTR-1A is filed, what the portal holds is the two together, and comparing with the first
alone would propose the same correction again in the next month's Table 9A. `amended` is the return as the two leave it, from the entries the CA says were entered.
"""
from __future__ import annotations

import copy
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Optional

from domain.gst import exception_report as drift
from domain.gst.exception_report import rupees_to_paise as paise
from domain.gst.gstr1_builder import table_12_rows
from domain.gst.gstr1_items import item_detail

#: The day the proviso came into force. No GSTR-1A can have been filed before it.
IN_FORCE_FROM = "2024-07-10"

ADD, AMEND, ASK = "add", "amend", "ask"
HEADS = ("taxable_paise", "igst_paise", "cgst_paise", "sgst_paise", "cess_paise")
_KEYS = dict(zip(HEADS, ("txval", "iamt", "camt", "samt", "csamt"), strict=True))
_NIL_COLUMNS = (("nil_amt", "nil rated"), ("expt_amt", "exempted"), ("ngsup_amt", "non-GST"))
_NIL_ROWS = {"INTRB2B": ("8A", "inter-State supplies to registered persons"), "INTRAB2B": ("8B", "intra-State supplies to registered persons"),
             "INTRB2C": ("8C", "inter-State supplies to unregistered persons"), "INTRAB2C": ("8D", "intra-State supplies to unregistered persons")}

RECIPIENT_CHANGED = ("The books now give this document another recipient. GSTR-1A does not take a change of the recipient's GSTIN (instruction 4 of the form): correct it in Table 9A or 9C "
                     "of a later month's GSTR-1.")
PLACE_CHANGED = ("The books now give this large supply to a consumer another place of supply, which the portal does not let an amendment change. How to correct it is for you to decide.")
GONE = ("This was declared in the filed GSTR-1 and is no longer in the books. Amend the entry to nil here, or leave it and issue a credit note? They give different liabilities, and which is "
        "right depends on why it went. Tick it only if you amended it to nil.")
NIL_FELL = ("The books now give less than was filed. GSTR-1A's Table 8 takes only additional details, and the form has no table that amends one. Settle it on the portal.")
OPERATOR_DOCUMENT = ("This was left out of Table 15 of the filed GSTR-1. The form's instructions let a missed supply be added there only for unregistered recipients, and say nothing of one to a "
                     "registered recipient. Settle it on the portal.")
NOT_OURS_TO_WRITE = ("GSTR-1A is entered on the portal by hand from this list. We have read no description of a file it accepts, so none is offered.")
TABLE_13 = ("The form also has Table 13 (documents issued) and its instructions do not say what to enter there. If you added a document, check that the number ranges you declared still "
            "cover it.")


def _table_of(section: str, entry: Mapping[str, Any]) -> str:
    """The ordinary table a document is added in."""
    if section == "b2b":
        if str(entry.get("rchrg") or "").upper() == "Y":
            return "4B"
        kind = str(entry.get("inv_typ") or "").upper()
        return "6B" if kind.startswith("SEW") else "6C" if kind == "DE" else "4A"
    return {"b2cl": "5", "exp": "6A", "cdnr": "9B", "cdnur": "9B"}[section]


def _rate_rows(entry: Mapping[str, Any]) -> list[dict]:
    rows = [{"rate": float(d.get("rt") or 0), **{h: paise(d.get(k)) for h, k in _KEYS.items()}} for d in map(item_detail, entry.get("itms") or [])]
    return sorted(rows, key=lambda r: r["rate"])


def _total(rows: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    rows = list(rows)
    return {h: sum(int(r[h]) for r in rows) for h in HEADS}


def _document(key: str, section: str, party: str, entry: Mapping[str, Any], *, action: str, table: str, why: str, original: Optional[Mapping[str, Any]] = None) -> dict:
    """One document as the form asks for it: every particular, and a row for each rate."""
    note = section in ("cdnr", "cdnur")
    rows = _rate_rows(entry)
    return {
        "key": key, "table": table, "action": action, "why": why, "kind": "note" if note else "invoice",
        "doc_no": str(entry.get("nt_num" if note else "inum") or ""), "doc_date": str(entry.get("nt_dt" if note else "idt") or ""),
        "party": party if section in ("b2b", "cdnr") else "", "place_of_supply": str(entry.get("pos") or (party if section == "b2cl" else "")),
        "note_type": str(entry.get("ntty") or "") if note else "", "reverse_charge": str(entry.get("rchrg") or ""), "supply_type": str(entry.get("inv_typ") or ""),
        "export_payment": party if section == "exp" else str(entry.get("typ") or "") if section == "cdnur" else "",
        "shipping_bill": " ".join(str(entry.get(k) or "") for k in ("sbpcode", "sbnum", "sbdt")).strip(), "value_paise": paise(entry.get("val")),
        "original_no": str((original or {}).get("doc_no") or ""), "original_date": str((original or {}).get("doc_date") or ""),
        "rows": rows, **_total(rows),
    }


def _summary(key: str, table: str, action: str, about: str, rows: list[dict], why: str) -> dict:
    """An entry with no document in it: a total by place of supply, a line of Table 8, a code of Table 12."""
    return {"key": key, "table": table, "action": action, "why": why, "kind": "total", "about": about, "rows": rows, **_total(rows)}


def _documents(filed: Mapping, books: Mapping) -> list[dict]:
    was, now = drift.index_documents(dict(filed)), drift.index_documents(dict(books))
    report = drift.compare_payloads(dict(filed), dict(books))["documents"]
    out: list[dict] = []
    for finding in report["missing_from_return"]:
        doc = now[drift.doc_key(finding["kind"], finding["doc_no"])]
        out.append(_document(drift.doc_key(finding["kind"], finding["doc_no"]), doc["section"], doc["counterparty"], doc["entry"], action=ADD,
                             table=_table_of(doc["section"], doc["entry"]), why="Not in the filed GSTR-1."))
    for name in ("amount_changed", "particulars_changed", "reclassified"):
        for finding in report[name]:
            key = drift.doc_key(finding["kind"], finding["doc_no"])
            out.append(_changed(key, finding, was[key], now[key]))
    for finding in report["missing_from_books"]:
        key = drift.doc_key(finding["kind"], finding["doc_no"])
        old = was[key]
        out.append({**_document(key, old["section"], old["counterparty"], old["entry"], action=ASK, table=finding["declare_in"], why=GONE, original=old), "nil_can_be_entered": True})
    return out


def _changed(key: str, finding: Mapping[str, Any], old: Mapping[str, Any], new: Mapping[str, Any]) -> dict:
    moved = {c["what"] for c in finding.get("changed") or []}
    table = finding["declare_in"]
    action, why = AMEND, "Changed since the GSTR-1 was filed" + (f": {', '.join(sorted(moved))}." if moved else ".")
    if old["section"] != new["section"]:
        action, why = ASK, ("This was filed in one table and the books now put it in another. An amendment corrects an entry inside its own table and cannot move it. How to correct it is for you "
                            "to decide.")
    elif old["section"] in ("b2b", "cdnr") and old["counterparty"] != new["counterparty"]:
        action, why = ASK, RECIPIENT_CHANGED
    elif old["section"] == "b2cl" and drift.FIXED_IN_AN_AMENDMENT["b2cl"] in moved:
        action, why = ASK, PLACE_CHANGED
    return _document(key, new["section"], new["counterparty"], new["entry"], action=action, table=table, why=why, original=old)


# ── Totals by place of supply: Tables 7 and 10, 11 and 11(II) ────────────────

def _places(payload: Mapping[str, Any], section: str) -> dict[tuple[str, str], dict[float, dict[str, int]]]:
    """{(INTER or INTRA, place of supply): {rate: its figures}}. Table 7's rows are one for each rate; Table 11's hold their rates inside."""
    out: dict[tuple[str, str], dict[float, dict[str, int]]] = {}
    for row in payload.get(section) or []:
        place = out.setdefault((str(row.get("sply_ty") or row.get("sply_tp") or ""), str(row.get("pos") or "")), {})
        for item in row.get("itms") or [row]:
            rate = float(item.get("rt") if item.get("rt") is not None else row.get("rt") or 0)
            into = place.setdefault(rate, dict.fromkeys(HEADS, 0))
            for h, k in _KEYS.items():
                into[h] += paise(item.get("ad_amt") if h == "taxable_paise" and "ad_amt" in item else item.get(k))
    return {where: rates for where, rates in out.items() if any(any(f.values()) for f in rates.values())}


def _by_place(filed: Mapping, books: Mapping, section: str, *, added_in: Callable[[str], str], amended_in: str, what: str) -> list[dict]:
    was, now = _places(filed, section), _places(books, section)
    out = []
    for where in sorted(set(was) | set(now)):
        before, after = was.get(where) or {}, now.get(where) or {}
        if before == after:
            continue
        supply_type, pos = where
        # Every rate the place now has; and at nil, one that was filed and is gone.
        rows = [{"rate": r, **(after.get(r) or dict.fromkeys(HEADS, 0))} for r in sorted(set(before) | set(after))]
        about = f"{what}, place of supply {pos or 'not stated'} ({'inter-State' if supply_type == 'INTER' else 'intra-State'})"
        if before:
            out.append(_summary(f"{section}|{supply_type}|{pos}", amended_in, AMEND, about, rows,
                                "This place of supply was declared in the filed GSTR-1, so it is corrected as a whole and nothing is added to it. The figures are the corrected totals."))
        else:
            out.append(_summary(f"{section}|{supply_type}|{pos}", added_in(supply_type), ADD, about, rows, "Nothing was declared for this place of supply."))
    return out


# ── Table 8 ────────────────────────────────────────────────────────────────

def _nil(payload: Mapping[str, Any]) -> dict[str, dict[str, int]]:
    return {str(r.get("sply_ty") or ""): {c: paise(r.get(c)) for c, _ in _NIL_COLUMNS} for r in (payload.get("nil") or {}).get("inv") or []}


def _table_8(filed: Mapping, books: Mapping) -> list[dict]:
    was, now = _nil(filed), _nil(books)
    out = []
    for kind in sorted(set(was) | set(now)):
        more = {c: (now.get(kind) or {}).get(c, 0) - (was.get(kind) or {}).get(c, 0) for c, _ in _NIL_COLUMNS}
        if not any(more.values()):
            continue
        table, words = _NIL_ROWS.get(kind, ("8", kind))
        fell = any(v < 0 for v in more.values())
        entry = _summary(f"nil|{kind}", table, ASK if fell else ADD, f"Nil-rated, exempted and non-GST {words}", [], NIL_FELL if fell else "The additional amount alone, over what was filed.")
        entry["amounts"] = [{"what": what, "paise": more[c]} for c, what in _NIL_COLUMNS if more[c]]
        entry["taxable_paise"] = sum(more.values())
        out.append(entry)
    return out


# ── Table 12 ───────────────────────────────────────────────────────────────

def _codes(payload: Mapping[str, Any]) -> dict[tuple[str, str, str, float], dict[str, float]]:
    out: dict[tuple[str, str, str, float], dict[str, float]] = {}
    said = payload.get("hsn")
    block: Mapping[str, Any] = said if isinstance(said, Mapping) else {}
    for tab in ("data", "hsn_b2b", "hsn_b2c"):
        for row in table_12_rows({tab: block.get(tab)}):
            key = ({"hsn_b2b": "B2B", "hsn_b2c": "B2C"}.get(tab, ""), str(row.get("hsn_sc") or ""), str(row.get("uqc") or ""), float(row.get("rt") or 0))
            into = out.setdefault(key, {"qty": 0.0, **dict.fromkeys(HEADS, 0)})
            into["qty"] = round(into["qty"] + float(row.get("qty") or 0), 3)
            for h, k in _KEYS.items():
                into[h] += paise(row.get(k))
    return out


def _table_12(filed: Mapping, books: Mapping) -> list[dict]:
    was, now = _codes(filed), _codes(books)
    nothing: dict[str, float] = {"qty": 0.0, **dict.fromkeys(HEADS, 0)}
    rows = []
    for key in sorted(set(was) | set(now)):
        more = {f: round((now.get(key) or nothing)[f] - (was.get(key) or nothing)[f], 3) for f in nothing}
        if any(more.values()):
            tab, code, uqc, rate = key
            rows.append({"tab": tab, "code": code, "uqc": uqc, "rate": rate, "quantity": more["qty"], **{h: int(more[h]) for h in HEADS}})
    if not rows:
        return []
    return [_summary("hsn", "12", AMEND, "Summary by HSN or SAC code", rows,
                     "Only the difference from what was filed, with a minus sign where it fell (instruction 6). Enter it to match the other entries you make.")]


# ── Tables 14 and 15 ───────────────────────────────────────────────────────

def _operators(filed: Mapping, books: Mapping) -> list[dict]:
    from domain.gst import operator_amendments
    moved = operator_amendments.changes(filed, books)
    out = []
    for n, e in enumerate(moved["entries"]):
        node = e["node"]
        figures = {h: paise(node.get(k)) for h, k in zip(HEADS, ("suppval", "igst", "cgst", "sgst", "cess"), strict=True)} if e["table"] == "14A" else _total(_rate_rows(node))
        out.append({**_summary(f"operators|{n}", "15A(I)" if "oinum" in node else "15A(II)" if e["table"] == "15A" else e["table"], AMEND, e["original_document"], [], e["reason"]), **figures})
    for q in moved["questions"]:
        # Table 14, and 15 for unregistered recipients, take what was missed; the instructions say so by name. A document that went or moved is the CA's.
        first = "filed with no" in q["question"]
        table = "14" if str(q["doc_no"]).startswith("Table 14") else "15"
        out.append({**_summary(f"operators|q|{q['doc_no']}", table, ADD if first else ASK, q["doc_no"], [], "Nothing was declared for this operator or supplier." if first else q["question"]),
                    **{h: int(q.get(h, 0)) for h in HEADS}})
    out.extend({**_summary(f"operators|c|{c['doc_no']}", "15", ASK, c["doc_no"], [], OPERATOR_DOCUMENT), **{h: int(c.get(h, 0)) for h in HEADS}} for c in moved["carry_forward"])
    return out


def entries(filed: Mapping[str, Any], books: Mapping[str, Any]) -> list[dict]:
    """Everything the books now say that the filed GSTR-1 does not, by the table of FORM GSTR-1A it is entered in."""
    out = [
        *_documents(filed, books),
        *_by_place(filed, books, "b2cs", added_in=lambda t: "7B" if t == "INTER" else "7A", amended_in="10", what="Supplies to unregistered persons"),
        *_table_8(filed, books),
        *_by_place(filed, books, "at", added_in=lambda t: "11A(2)" if t == "INTER" else "11A(1)", amended_in="11(II)", what="Advances received and not yet invoiced"),
        *_by_place(filed, books, "txpd", added_in=lambda t: "11B(2)" if t == "INTER" else "11B(1)", amended_in="11(II)", what="Advances adjusted against this period's supplies"),
        *_operators(filed, books),
        *_table_12(filed, books),
    ]
    return sorted(out, key=lambda e: (_order(e["table"]), e["action"] == ASK, e.get("doc_no") or e.get("about") or ""))


def _order(table: str) -> tuple[int, str]:
    digits = "".join(c for c in table[:2] if c.isdigit())
    return (int(digits or 99), table)


def can_be_entered(entry: Mapping[str, Any]) -> bool:
    """Whether the CA may say this entry was made on the portal: everything drafted, and a document amended to nil."""
    return entry["action"] != ASK or bool(entry.get("nil_can_be_entered"))


# ── What the return says once it is filed ────────────────────────────────────

def amended(filed: Mapping[str, Any], books: Mapping[str, Any], entered: Iterable[str]) -> dict:
    """The filed GSTR-1 with the entries the CA made in the GSTR-1A applied to it. What was not entered stays as it was filed."""
    out = copy.deepcopy(dict(filed))
    chosen = set(entered)
    for e in entries(filed, books):
        if e["key"] not in chosen or not can_be_entered(e):
            continue
        section = e["key"].split("|")[0]
        if e["kind"] in ("invoice", "note"):
            _put_document(out, books, e["key"])
        elif section in ("b2cs", "at", "txpd"):
            _, supply_type, pos = e["key"].split("|")
            _put_place(out, books, section, supply_type, pos)
        elif section == "nil":
            kind = e["key"].split("|")[1]
            kept = [r for r in (out.get("nil") or {}).get("inv") or [] if r.get("sply_ty") != kind]
            out["nil"] = {"inv": kept + [r for r in (books.get("nil") or {}).get("inv") or [] if r.get("sply_ty") == kind]}
        elif section == "hsn":
            _replace(out, books, "hsn")
        else:
            # Tables 14 and 15 are entered from one working, and hold no document of Tables 4 to 9.
            _replace(out, books, "supeco")
            _replace(out, books, "ecom")
    return out


def _replace(out: dict, books: Mapping[str, Any], section: str) -> None:
    if section in books:
        out[section] = copy.deepcopy(books[section])
    else:
        out.pop(section, None)


def _put_place(out: dict, books: Mapping[str, Any], section: str, supply_type: str, pos: str) -> None:
    def here(row: Mapping[str, Any]) -> bool:
        return (str(row.get("sply_ty") or row.get("sply_tp") or ""), str(row.get("pos") or "")) == (supply_type, pos)
    out[section] = [r for r in out.get(section) or [] if not here(r)] + [copy.deepcopy(r) for r in books.get(section) or [] if here(r)]


_GROUPS = {"b2b": ("ctin", "inv", "inum"), "b2cl": ("pos", "inv", "inum"), "exp": ("exp_typ", "inv", "inum"), "cdnr": ("ctin", "nt", "nt_num")}


def _put_document(out: dict, books: Mapping[str, Any], key: str) -> None:
    """The books' entry in place of the filed one; nothing in its place where the books hold none (it was amended to nil)."""
    kind = key.split(":", 1)[0]
    for section, (_, inside, number) in _GROUPS.items():
        if (section == "cdnr") != (kind == "note"):
            continue
        groups = [{**g, inside: [d for d in g.get(inside) or [] if drift.doc_key(kind, d.get(number)) != key]} for g in out.get(section) or []]
        if section in out:
            out[section] = [g for g in groups if g[inside]]
    if kind == "note" and "cdnur" in out:
        out["cdnur"] = [d for d in out["cdnur"] or [] if drift.doc_key(kind, d.get("nt_num")) != key]
    new = drift.index_documents(dict(books)).get(key)
    if new is None:
        return
    entry = copy.deepcopy(new["entry"])
    if new["section"] == "cdnur":
        out.setdefault("cdnur", []).append(entry)
        return
    whose, inside, _ = _GROUPS[new["section"]]
    for group in out.setdefault(new["section"], []):
        if (group.get(whose) or "") == new["counterparty"]:
            group[inside].append(entry)
            return
    out[new["section"]].append({whose: new["counterparty"], inside: [entry]})
