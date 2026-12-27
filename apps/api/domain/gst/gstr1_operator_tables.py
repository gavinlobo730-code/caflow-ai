"""GSTR-1 Tables 14 and 15: supplies made through e-commerce operators (POST-B-094).

WHERE THE SHAPE COMES FROM
    GSTN's own Returns Offline Tool V3.2.4, `utility/returnStructure.js`: `supeco` is `{"clttx": [...], "paytx": [...]}`, one row per operator
    (`etin`, `suppval` and the four heads), and `ecom` is `{"b2b", "b2c", "urp2b", "urp2c"}`, the four pairs of a registered or unregistered
    supplier (`stin`) and recipient (`rtin`). A row to a registered recipient is a document with its own `itms`; a row to a consumer is flat, one
    per supplier, place of supply and rate.

TABLE 14 IS NET
    Its column is "Net value of supplies". A credit note issued against a marked invoice is taken off the operator's row and a debit note is added.

TABLE 15 TAKES NO CREDIT OR DEBIT NOTE THAT WE HAVE READ
    Its columns are documents and rates, and neither the form's instructions nor GSTN's FAQs say where a note on one goes: Table 9B is of the
    tables 4 and 6 (instruction 10), and GSTR-3B 3.1.1(i) is filled from Tables 15 and 15A alone. So a note is NAMED and left out of the file.
"""
from __future__ import annotations

from typing import Any, Callable, Iterator, Mapping, Sequence

from domain.gst import ecommerce_operator as eco
from domain.gst import gstr1_items
from domain.gst.money import paise_to_rupees_2dp as _rupees
from domain.money_sentence import rupee_text

#: GSTN's offline tool marks each new row of Tables 15 and 15A with this, and of these two tables alone it leaves out of the file it makes any row without it
#: (`service/offline.js`, "upload generate file"). It opens and adds up a file that lacks the mark, and then drops the table without a word.
NEW_ROW = {"flag": "N"}

GAP_OPERATOR_NOTE = "ECO_NOTE"
GAP_OPERATOR_TAX_NOT_HELD = "ECO_TAX_NOT_HELD"

_HEADS = (("igst", "igst_paise"), ("cgst", "cgst_paise"), ("sgst", "sgst_paise"), ("cess", "cess_paise"))


def of_kind(documents: Sequence[Any], kind: str) -> list[Any]:
    return [d for d in documents if d.ecommerce_supply == kind]


def of_the_other_tables(documents: Sequence[Any]) -> list[Any]:
    """What Tables 4 to 10 may hold: everything but a supply on which an operator pays the tax."""
    return [d for d in documents if d.ecommerce_supply not in (eco.PAYS_TAX, eco.CLIENT_IS_OPERATOR)]


def invoices_of_table_15(documents: Sequence[Any]) -> list[Any]:
    return [d for d in of_kind(documents, eco.CLIENT_IS_OPERATOR) if d.transaction_type == "sales_invoice"]


def sections(documents: Sequence[Any], **the_builders: Callable) -> dict:
    """The two blocks, each only where the period has something for it (`table_15` says what `the_builders` are)."""
    blocks = {"supeco": table_14(documents), "ecom": table_15(documents, **the_builders)}
    return {name: block for name, block in blocks.items() if block}


def table_14(documents: Sequence[Any]) -> dict:
    """The `supeco` block: a row per operator, and nothing where the period had none."""
    out: dict = {}
    for key, kind in (("clttx", eco.COLLECTS_TCS), ("paytx", eco.PAYS_TAX)):
        rows: dict[str, dict[str, int]] = {}
        for d in of_kind(documents, kind):
            sign = -1 if d.transaction_type == "credit_note" else 1
            row = rows.setdefault(d.ecommerce_gstin or "", {"suppval": 0, **{h: 0 for h, _ in _HEADS}})
            row["suppval"] += sign * d.taxable_amount_paise
            for head, field in _HEADS:
                row[head] += sign * getattr(d, field)
        if rows:
            out[key] = [{"etin": etin, **{k: _rupees(v) for k, v in row.items()}} for etin, row in sorted(rows.items())]
    return out


def table_15(documents: Sequence[Any], *, items: Callable[[Any], list], by_rate: Callable[[Any], dict], is_inter_state: Callable[[Any], bool],
             invoice_type: Callable[[Any], str], day: Callable[[str], str]) -> dict:
    """The `ecom` block, from the invoices this client issued as the operator. The callables are the builder's own, so a document is laid out
    here as it is in Table 4. `by_rate` gives a document's [value, IGST, CGST, SGST, cess] in paise for each rate."""
    b2b: dict[tuple, list] = {}
    urp2b: dict[str, list] = {}
    flat: dict[tuple, list[int]] = {}
    for d in invoices_of_table_15(documents):
        supplier, inter = d.ecommerce_gstin or "", is_inter_state(d)
        if d.party_gstin:
            entry = {
                "inum": d.reference_no, "idt": day(d.transaction_date),
                "val": _rupees(d.taxable_amount_paise + d.cgst_paise + d.sgst_paise + d.igst_paise + d.cess_paise + d.round_off_paise),
                "pos": d.place_of_supply or "", "sply_ty": "INTER" if inter else "INTRA", "inv_typ": invoice_type(d), "itms": items(d), **NEW_ROW}
            (b2b.setdefault((supplier, d.party_gstin), []) if supplier else urp2b.setdefault(d.party_gstin, [])).append(entry)
            continue
        for rate, figures in by_rate(d).items():
            row = flat.setdefault((supplier, d.place_of_supply or "", rate, inter), [0, 0, 0, 0, 0])
            for k, paise in enumerate(figures):
                row[k] += paise
    out: dict = {}
    if b2b:
        out["b2b"] = [{"stin": s, "rtin": r, "inv": inv} for (s, r), inv in b2b.items()]
    consumer = [({"stin": s} if s else {}) | {
                    "pos": pos, "sply_ty": "INTER" if inter else "INTRA", "rt": rate, "txval": _rupees(txval),
                    **gstr1_items.heads(is_interstate=inter, igst_paise=igst, cgst_paise=cgst, sgst_paise=sgst, cess_paise=cess), **NEW_ROW}
                for (s, pos, rate, inter), (txval, igst, cgst, sgst, cess) in flat.items()]
    for key, rows in (("b2c", [r for r in consumer if "stin" in r]), ("urp2c", [r for r in consumer if "stin" not in r])):
        if rows:
            out[key] = rows
    if urp2b:
        out["urp2b"] = [{"rtin": r, "inv": inv} for r, inv in urp2b.items()]
    return out


UNREGISTERED_SUPPLIERS = "suppliers with no GSTIN"
_VALUE_KEYS = ("txval", "iamt", "camt", "samt", "csamt")


def table_15_rows(payload: Mapping[str, Any] | None) -> Iterator[tuple[str, dict, dict | None]]:
    """(supplier's GSTIN or "", a flat row or a document's item detail, the document it is of or None) for all that a payload's Table 15 holds."""
    ecom = (payload or {}).get("ecom") or {}
    for key in ("b2b", "urp2b"):
        for group in ecom.get(key) or []:
            for doc in group.get("inv") or []:
                for item in doc.get("itms") or []:
                    yield str(group.get("stin") or ""), gstr1_items.item_detail(item), doc
    for key in ("b2c", "urp2c"):
        for row in ecom.get(key) or []:
            yield str(row.get("stin") or ""), row, None


def totals(payload: Mapping[str, Any] | None, paise: Callable[[Any], int]) -> dict[tuple[str, str], dict[str, int]]:
    """{(table, the other party): the five figures in paise} for a payload's Tables 14 and 15, under the portal's own keys."""
    out: dict[tuple[str, str], dict[str, int]] = {}
    for key, table in (("clttx", "14(a)"), ("paytx", "14(b)")):
        for row in ((payload or {}).get("supeco") or {}).get(key) or []:
            into = out.setdefault((table, str(row.get("etin") or "")), dict.fromkeys(_VALUE_KEYS, 0))
            for name, theirs in zip(_VALUE_KEYS, ("suppval", "igst", "cgst", "sgst", "cess"), strict=True):
                into[name] += paise(row.get(theirs))
    for supplier, row, _doc in table_15_rows(payload):
        into = out.setdefault(("15", supplier or UNREGISTERED_SUPPLIERS), dict.fromkeys(_VALUE_KEYS, 0))
        for name in _VALUE_KEYS:
            into[name] += paise(row.get(name))
    return out


def gaps(documents: Sequence[Any]) -> list[dict]:
    """What the two tables do not hold, each with the document it is about."""
    out = [{
        "kind": GAP_OPERATOR_NOTE, "reference_no": d.reference_no,
        "reason": ("This note adjusts an invoice this client issued as the e-commerce operator (section 9(5)). Table 15 has no column for a note and "
                   "nothing we have read says where one goes, so it is not in the file. Declare it on the portal."),
    } for d in of_kind(documents, eco.CLIENT_IS_OPERATOR) if d.transaction_type != "sales_invoice"]
    paid_by_others = of_kind(documents, eco.PAYS_TAX)
    if paid_by_others:
        value = sum((-1 if d.transaction_type == "credit_note" else 1) * d.taxable_amount_paise for d in paid_by_others)
        out.append({
            "kind": GAP_OPERATOR_TAX_NOT_HELD, "reference_no": "",
            "reason": (f"Table 14(b) declares {rupee_text(value)} of supplies on which the e-commerce operator pays the tax. The table also has columns for "
                       "that tax. The operator pays it and this client's books do not hold it, so the file gives nil: add it on the portal if you have "
                       "the operator's statement."),
        })
    return out
