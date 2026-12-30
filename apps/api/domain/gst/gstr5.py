"""FORM GSTR-5, the monthly return of a non-resident taxable person (CGST Act s.39(5), rule 63), laid out from a month's own documents (POST-A-966).

WHOSE RETURN IT IS
    A person with no fixed place of business in India who supplies here is registered before the first supply (s.24(v)) for the days asked for, ninety at first (s.27). It files neither
    GSTR-1 nor GSTR-3B: one return a month says what it sold, what it imported and what it pays.

THE FORM AND WHAT CHANGED IN IT, all stored in `docs/compliance/sources/gst-notifications`
    The form with its instructions as on 23-04-2019 (`form-gstr-5-as-on-2019-04-23.txt`). Notification 79/2020-Central Tax, item 9: Table 10 is headed "(including reverse charge
    liability, if any)" and has a row 10C for it. Notification 12/2024-Central Tax, item 35: Rs 2.5 lakh becomes Rs 1 lakh in Tables 6 and 7B from 1-8-2024, the limit GSTR-1 took
    the same day, so `classifier.b2cl_threshold_paise` decides both. Notification 5/2026-Central Tax, item 52, and before it s.39(5) itself: the thirteenth and not the twentieth.

ONLY AN IMPORT GIVES CREDIT
    s.17(5)(f): no credit on "goods or services or both received by a non-resident taxable person except on goods imported by him". Table 3 is therefore the only table with credit in
    it, and Table 11 spends integrated tax and cess credit and no other. Tax payable on reverse charge is no output tax (s.2(82)), so credit never pays it (s.49(4)): it is cash.

WHAT THE FORM HAS NO TABLE FOR
    Exports, supplies at a nil rate or outside GST, advances, and a sale whose buyer pays the tax. Each is named (`no_table_for`) and none is put in a table that is not its own.

THE FIGURES COME IN AS THE GSTR-1 BUILD'S OWN SECTIONS, so that what a non-resident sold is classified by the rules every other registration's sales are. What is returned is paise.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: the CA keys the return on the portal.
"""
from __future__ import annotations

import copy
from typing import Any, Iterable, Mapping, Optional, Sequence

from domain.gst.eway_upload_file import STATES
from domain.gst.exception_report import doc_key, rupees_to_paise
from domain.gst.gstr1_items import item_detail

HEADS = ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise")
#: What the four heads are called in the form's Tables 11 and 12.
HEAD_NAMES = {"igst_paise": "Integrated tax", "cgst_paise": "Central tax", "sgst_paise": "State or UT tax", "cess_paise": "Cess"}

#: The sections of a GSTR-1 build that a GSTR-5 has a table for, which is also what is kept of a return recorded as filed.
SECTIONS = ("b2b", "b2cl", "b2cs", "cdnr", "cdnur")

#: Notes to consumers that this form has no table for: GSTR-1's own codes for a note against an export.
_EXPORT_NOTES = ("EXPWP", "EXPWOP")

_RUPEE = 100


def _state(code: Any) -> str:
    said = str(code or "").strip()
    return f"{said} {STATES[said]}" if said in STATES else said


def _iso(day: Any) -> str:
    """A date as the payload writes it (DD-MM-YYYY), as the rest of the product does."""
    s = str(day or "").strip()
    return f"{s[6:10]}-{s[3:5]}-{s[0:2]}" if len(s) == 10 and s[2] == "-" and s[5] == "-" else s


def _figures(det: Mapping[str, Any]) -> dict[str, Any]:
    return {"rate": float(det.get("rt") or 0), "taxable_paise": rupees_to_paise(det.get("txval")), "igst_paise": rupees_to_paise(det.get("iamt")),
            "cgst_paise": rupees_to_paise(det.get("camt")), "sgst_paise": rupees_to_paise(det.get("samt")), "cess_paise": rupees_to_paise(det.get("csamt"))}


def _rows(entry: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [_figures(item_detail(i)) for i in entry.get("itms") or []]


def by_rate(rows: Iterable[tuple[int, Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """Rows summed for each rate, each with its sign: +1 what is owed, -1 what is given back."""
    out: dict[Any, dict[str, Any]] = {}
    for sign, row in rows:
        held = out.setdefault(row["rate"], {"rate": row["rate"], "taxable_paise": 0, **{h: 0 for h in HEADS}})
        for h in ("taxable_paise", *HEADS):
            held[h] += sign * int(row.get(h) or 0)
    return sorted((r for r in out.values() if any(r[h] for h in ("taxable_paise", *HEADS))), key=lambda r: (r["rate"] is None, r["rate"] or 0))


def _document(entry: Mapping[str, Any], *, party: str, place: str, number: str = "inum", dated: str = "idt") -> dict[str, Any]:
    return {"gstin": party, "number": str(entry.get(number) or "").strip(), "dated": _iso(entry.get(dated)), "value_paise": rupees_to_paise(entry.get("val")),
            "place_of_supply": _state(place), "rows": _rows(entry)}


def _the_buyer_pays(entry: Mapping[str, Any]) -> bool:
    return str(entry.get("rchrg") or "").upper() == "Y"


def _without(document: Mapping[str, Any], what: str, why: str) -> dict[str, Any]:
    return {"what": what, "number": document["number"], "dated": document["dated"], "taxable_paise": sum(r["taxable_paise"] for r in document["rows"]), "why": why}


#: Why a document is in none of the tables. Said beside each.
EXPORT = "The form has no table for an export."
BUYER_PAYS = "The buyer pays the tax on this supply (reverse charge), and the form has nowhere to say so."
NIL = "The form asks for taxable supplies only, so a nil-rated, exempt or non-GST supply is in none of its tables."
ADVANCE = "The form has no table for tax on an advance."


def outward(payload: Mapping[str, Any], originals: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Tables 5, 6, 7 and 8B from a month's sections, and what no table takes.

    `originals` is, by note number, the invoice a credit or debit note corrects: {"number", "dated"}. Table 8 asks for it and the section does not carry it.
    """
    five: list[dict[str, Any]] = []
    six: list[dict[str, Any]] = []
    eight_b: list[dict[str, Any]] = []
    none: list[dict[str, Any]] = []
    for group in payload.get("b2b") or []:
        for inv in group.get("inv") or []:
            doc = _document(inv, party=str(group.get("ctin") or ""), place=str(inv.get("pos") or ""))
            if _the_buyer_pays(inv):
                none.append(_without(doc, "Sale", BUYER_PAYS))
            else:
                five.append(doc)
    for group in payload.get("b2cl") or []:
        six.extend(_document(inv, party="", place=str(group.get("pos") or "")) for inv in group.get("inv") or [])
    inside: list[dict[str, Any]] = []
    across: list[dict[str, Any]] = []
    for row in payload.get("b2cs") or []:
        said = {"place_of_supply": _state(row.get("pos")), **_figures(row)}
        (across if row.get("sply_ty") == "INTER" else inside).append(said)
    for group in payload.get("cdnr") or []:
        for note in group.get("nt") or []:
            doc = _note(note, str(group.get("ctin") or ""), originals)
            if _the_buyer_pays(note):
                none.append(_without(doc, doc["kind"], BUYER_PAYS))
            else:
                eight_b.append(doc)
    for note in payload.get("cdnur") or []:
        doc = _note(note, "", originals)
        if note.get("typ") in _EXPORT_NOTES:
            none.append(_without(doc, doc["kind"], EXPORT))
        else:
            eight_b.append(doc)
    for group in payload.get("exp") or []:
        none.extend(_without(_document(inv, party="", place=""), "Export", EXPORT) for inv in group.get("inv") or [])
    for row in (payload.get("nil") or {}).get("inv") or []:
        paise = sum(rupees_to_paise(row.get(k)) for k in ("nil_amt", "expt_amt", "ngsup_amt"))
        if paise:
            none.append({"what": "Nil-rated, exempt or non-GST supplies", "number": "", "dated": "", "taxable_paise": paise, "why": NIL})
    for row in payload.get("at") or []:
        paise = sum(rupees_to_paise(i.get("ad_amt")) for i in row.get("itms") or [])
        none.append({"what": "Advance received", "number": "", "dated": "", "taxable_paise": paise, "why": ADVANCE})
    return {"table_5": five, "table_6": six, "table_7a": _in_order(inside), "table_7b": _in_order(across), "table_8b": eight_b, "no_table_for": none}


def _in_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted((r for r in rows if any(r[h] for h in ("taxable_paise", *HEADS))), key=lambda r: (r["place_of_supply"], r["rate"]))


def _note(note: Mapping[str, Any], party: str, originals: Mapping[str, Mapping[str, Any]] | None) -> dict[str, Any]:
    doc = _document(note, party=party, place=str(note.get("pos") or ""), number="nt_num", dated="nt_dt")
    was = (originals or {}).get(doc["number"]) or {}
    return {**doc, "kind": "Credit note" if note.get("ntty") == "C" else "Debit note", "original_number": was.get("number") or "", "original_dated": was.get("dated") or ""}


def _sign_of(document: Mapping[str, Any]) -> int:
    return -1 if document.get("kind") == "Credit note" else 1


# ── Table 3: goods imported, bill of entry by bill of entry ───────────────────

def _rate_charged(value_paise: int, tax_paise: int) -> Optional[float]:
    """The rate a bill of entry's tax was charged at. The document holds the tax and not the rate, and Customs rounds the tax to a rupee, so a quarter of a per cent. that gives the tax to
    within one rupee is the rate; failing that, what the two figures say."""
    if value_paise <= 0:
        return None
    said = tax_paise * 100 / value_paise
    nearest = round(said * 4) / 4
    return nearest if abs(round(value_paise * nearest / 100) - tax_paise) <= _RUPEE else round(said, 2)


def _value_taxed(row: Mapping[str, Any]) -> int:
    """What integrated tax is charged on: the assessed value and the customs duties with it (Customs Tariff Act s.3(8))."""
    return sum(int(row.get(k) or 0) for k in ("assessable_value_paise", "basic_customs_duty_paise", "social_welfare_surcharge_paise", "other_duty_paise"))


def _credit(row: Mapping[str, Any], head: str) -> int:
    return max(int(row.get(f"{head}_paise") or 0) - int(row.get(f"ineligible_{head}_paise") or 0), 0)


def _import_row(row: Mapping[str, Any]) -> dict[str, Any]:
    value, igst = _value_taxed(row), int(row.get("igst_paise") or 0)
    return {"rate": _rate_charged(value, igst), "taxable_paise": value, "igst_paise": igst, "cess_paise": int(row.get("cess_paise") or 0), "itc_igst_paise": _credit(row, "igst"),
            "itc_cess_paise": _credit(row, "cess")}


def imports(bills: Iterable[Mapping[str, Any]], items: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """Table 3. `items` is each bill's own items where they are recorded, which is how one bill has two rates."""
    out = []
    for b in bills:
        rows: dict[Any, dict[str, Any]] = {}
        for r in map(_import_row, items.get(str(b.get("id"))) or [b]):
            held = rows.setdefault(r["rate"], {"rate": r["rate"], **{k: 0 for k in r if k != "rate"}})
            for k in held:
                if k != "rate":
                    held[k] += r[k]
        value = _value_taxed(b)
        out.append({"number": str(b.get("be_number") or "").strip(), "dated": str(b.get("be_date") or "")[:10], "port_code": str(b.get("port_code") or "").strip().upper(),
                    "assessable_paise": int(b.get("assessable_value_paise") or 0), "value_paise": value + int(b.get("igst_paise") or 0) + int(b.get("cess_paise") or 0),
                    "rows": sorted(rows.values(), key=lambda r: (r["rate"] is None, r["rate"] or 0))})
    return out


def credit_of(table_3: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    rows = [r for b in table_3 for r in b["rows"]]
    return {"igst_paise": sum(r["itc_igst_paise"] for r in rows), "cess_paise": sum(r["itc_cess_paise"] for r in rows)}


def portal_would_refuse(table_3: Iterable[Mapping[str, Any]]) -> list[str]:
    """Instruction 5: "six digits port code and seven digits bill of entry number"."""
    out = []
    for b in table_3:
        wrong = [w for w, bad in (("a port code of six characters", len(b["port_code"]) != 6), ("a bill of entry number of seven digits", not (len(b["number"]) == 7 and b["number"].isdigit()))) if bad]
        if wrong:
            out.append(f"Bill of entry {b['number'] or '(no number)'}: the form asks for {' and '.join(wrong)}.")
    return out


# ── Tables 8A, 8C and 9: what an earlier month's return said and the books no longer do ──

def amendments(entries: Iterable[Mapping[str, Any]], said_before: Mapping[str, Any]) -> dict[str, Any]:
    """Tables 8A, 8C and 9 for one earlier month, with the difference each makes to the tax, by rate.

    `entries` is `amendment_proposal.propose`'s, and `said_before` the sections that month's return holds now (`as_last_said`).
    """
    eight_a: list[dict[str, Any]] = []
    eight_c: list[dict[str, Any]] = []
    nine: list[dict[str, Any]] = []
    moved: list[tuple[int, Mapping[str, Any]]] = []
    held = _documents_by_key(said_before)
    for e in entries:
        node, section = e["node"], e["section"]
        if section == "b2csa":
            rows = [_figures(item_detail(i)) for i in node.get("itms") or []]
            was = [_figures(r) for r in said_before.get("b2cs") or [] if r.get("sply_ty") == node.get("sply_ty") and str(r.get("pos") or "") == str(node.get("pos") or "")]
            nine.append({"month": str(node.get("omon") or ""), "inter_state": node.get("sply_ty") == "INTER", "place_of_supply": _state(node.get("pos")), "rows": rows})
            moved += [(1, r) for r in rows] + [(-1, r) for r in was]
            continue
        note = section in ("cdnra", "cdnura")
        doc = _document(node, party=str(e.get("group") or "") if section in ("b2ba", "cdnra") else "", place=str(node.get("pos") or (e.get("group") if section == "b2cla" else "") or ""),
                        number="nt_num" if note else "inum", dated="nt_dt" if note else "idt")
        before = held.get(doc_key("note" if note else "invoice", node.get("ont_num") or node.get("oinum")), {"gstin": "", "sign": 1, "rows": []})
        doc = {**doc, "kind": ("Credit note" if node.get("ntty") == "C" else "Debit note") if note else "Invoice", "original_gstin": before["gstin"],
               "original_number": str(node.get("ont_num") or node.get("oinum") or ""), "original_dated": _iso(node.get("ont_dt") or node.get("oidt")), "why": str(e.get("reason") or "")}
        (eight_c if note else eight_a).append(doc)
        moved += [(_sign_of(doc), r) for r in doc["rows"]] + [(-before["sign"], r) for r in before["rows"]]
    return {"table_8a": eight_a, "table_8c": eight_c, "table_9": nine, "moved": moved}


def _documents_by_key(sections: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    out = {}
    for section, listed, number in (("b2b", "inv", "inum"), ("b2cl", "inv", "inum"), ("cdnr", "nt", "nt_num")):
        for group in sections.get(section) or []:
            for d in group.get(listed) or []:
                out[doc_key("note" if listed == "nt" else "invoice", d.get(number))] = {"gstin": str(group.get("ctin") or ""), "sign": -1 if d.get("ntty") == "C" else 1, "rows": _rows(d)}
    for d in sections.get("cdnur") or []:
        out[doc_key("note", d.get("nt_num"))] = {"gstin": "", "sign": -1 if d.get("ntty") == "C" else 1, "rows": _rows(d)}
    return out


def as_last_said(sections: Mapping[str, Any], month: str, later: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """What the portal holds for `month` (MMYYYY) now: its own return, with every amendment a LATER return made to it. Without this a correction already made would be offered again in every
    return after it, and its tax charged each time.

    `later` is the amendment sections of the later returns, oldest first.
    """
    held = copy.deepcopy({k: list(sections.get(k) or []) for k in SECTIONS})
    for said in later:
        for group in said.get("b2ba") or []:
            for d in group.get("inv") or []:
                _replace(held["b2b"], "inv", "inum", "ctin", group.get("ctin"), d, d.get("oinum"))
        for group in said.get("b2cla") or []:
            for d in group.get("inv") or []:
                _replace(held["b2cl"], "inv", "inum", "pos", group.get("pos"), d, d.get("oinum"))
        for group in said.get("cdnra") or []:
            for d in group.get("nt") or []:
                _replace(held["cdnr"], "nt", "nt_num", "ctin", group.get("ctin"), d, d.get("ont_num"))
        for d in said.get("cdnura") or []:
            was = doc_key("note", d.get("ont_num"))
            if any(doc_key("note", n.get("nt_num")) == was for n in held["cdnur"]):
                held["cdnur"] = [n for n in held["cdnur"] if doc_key("note", n.get("nt_num")) != was] + [_as_declared(d)]
        for d in said.get("b2csa") or []:
            if str(d.get("omon") or "") == month:
                held["b2cs"] = [r for r in held["b2cs"] if (r.get("sply_ty"), str(r.get("pos") or "")) != (d.get("sply_ty"), str(d.get("pos") or ""))]
                held["b2cs"] += [{"sply_ty": d.get("sply_ty"), "typ": d.get("typ"), "pos": d.get("pos"), **{k: v for k, v in item_detail(i).items() if k != "num"}} for i in d.get("itms") or []]
    return {k: v for k, v in held.items() if v}


def _as_declared(node: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in node.items() if k not in ("oinum", "oidt", "ont_num", "ont_dt")}


def _replace(groups: list[dict[str, Any]], listed: str, number: str, grouped_by: str, group: Any, node: Mapping[str, Any], original: Any) -> None:
    """The document `original` names, replaced by the amended one, under the party or place it now names. A document this month's return never held is another month's and is left."""
    was = doc_key("", original)
    if not any(doc_key("", d.get(number)) == was for g in groups for d in g.get(listed) or []):
        return
    for g in groups:
        g[listed] = [d for d in g.get(listed) or [] if doc_key("", d.get(number)) != was]
    home = next((g for g in groups if g.get(grouped_by) == group), None)
    if home is None:
        home = {grouped_by: group, listed: []}
        groups.append(home)
    home[listed].append(_as_declared(node))
    groups[:] = [g for g in groups if g[listed]]


# ── Tables 10 and 11: what is owed, and what pays it ─────────────────────────

def total_liability(tables: Mapping[str, Any], moved: Iterable[tuple[int, Mapping[str, Any]]], reverse_charge: Iterable[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Table 10, by rate: 10A on what was sold, with the notes and what the amendments move, and 10C on what is taxed on reverse charge. 10B is a credit taken back in Table 4, and nothing here
    changes a bill of entry once it is posted, so it is never filled."""
    documents = [*tables["table_5"], *tables["table_6"], *tables["table_8b"]]
    sold = [(_sign_of(d), r) for d in documents for r in d["rows"]] + [(1, r) for r in (*tables["table_7a"], *tables["table_7b"])]
    return {"a": by_rate([*sold, *moved]), "c": by_rate((1, r) for r in reverse_charge)}


def heads_of(rows: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    kept = list(rows)
    return {h: sum(int(r[h]) for r in kept) for h in HEADS}


def paid(sold: Mapping[str, int], reverse_charge: Mapping[str, int], credit: Mapping[str, int]) -> dict[str, Any]:
    """Table 11: each head's tax, what credit pays of it and what is paid in cash.

    Integrated tax credit goes to integrated tax first and what is left to central and State tax "in any order" (s.49(5)(a), rule 88A; halved where both are owed, as this product halves it on a
    GSTR-3B). Cess credit pays cess (s.11(2) of the Compensation Act). A head whose notes exceed its sales owes nothing, and what is below nothing is named: no text says what becomes of it.
    """
    owed = {h: max(int(sold.get(h) or 0), 0) for h in HEADS}
    igst, cess = max(int(credit.get("igst_paise") or 0), 0), max(int(credit.get("cess_paise") or 0), 0)
    by_igst = {h: 0 for h in HEADS}
    by_igst["igst_paise"] = min(igst, owed["igst_paise"])
    left = igst - by_igst["igst_paise"]
    central = min(left // 2, owed["cgst_paise"])
    state = min(left - central, owed["sgst_paise"])
    central = min(left - state, owed["cgst_paise"])
    by_igst["cgst_paise"], by_igst["sgst_paise"] = central, state
    by_cess = min(cess, owed["cess_paise"])
    rows = []
    for h in HEADS:
        from_cess = by_cess if h == "cess_paise" else 0
        on_reverse = int(reverse_charge.get(h) or 0)
        rows.append({"head": h, "name": HEAD_NAMES[h], "payable_paise": owed[h] + on_reverse, "cash_paise": owed[h] - by_igst[h] - from_cess + on_reverse, "igst_credit_paise": by_igst[h],
                     "cess_credit_paise": from_cess})
    return {"rows": rows, "credit_left": {"igst_paise": left - central - state, "cess_paise": cess - by_cess},
            "below_nothing": {h: int(sold.get(h) or 0) for h in HEADS if int(sold.get(h) or 0) < 0}}
