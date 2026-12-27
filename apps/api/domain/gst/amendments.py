"""
GSTR-1 amendment tables — declaring a correction to a return already filed.

THE RULE
    CGST Act §37: a filed GSTR-1 cannot be revised. A mistake in it is corrected
    by declaring an amended entry in a LATER period's return, in that return's
    amendment tables. The original entry stays as filed, for ever; the amendment
    supersedes it.

    Every amended entry therefore has to carry the identity of the entry it
    replaces — the ORIGINAL document number and date, or for B2C-others the
    original month. Without that, GSTN has nothing to match the amendment
    against and rejects it.

WHICH TABLES THIS BUILDS
    9A  b2ba   amended B2B invoices
        b2cla  amended B2CL invoices
        expa   amended export invoices
    9C  cdnra  amended credit/debit notes to registered persons
        cdnura amended credit/debit notes to unregistered persons
    10  b2csa  amended B2C-others, one entry for each month and place of supply
               with every rate in it
    14A supecoa and 15A ecoma, supplies through e-commerce operators: `domain/gst/operator_amendments`

WHICH IT DOES NOT
    Table 11 is advances received and adjusted (`at` / `txpd`). It is not an
    amendment table at all — it reports advance money against which no invoice
    has yet been raised, sourced from receipts rather than from any correction.
    Building it is a separate feature with a separate data source.

    Table 9B (cdnr / cdnur) is the ORIGINAL credit/debit note table, and
    gstr1_builder.py already produces it.

THE CASE THAT IS NOT AN AMENDMENT AT ALL
    An invoice dated inside a filed period but raised after that period was
    filed was never declared. There is nothing to amend — 9A supersedes an
    entry, and no entry exists. It is declared in the CURRENT period's ORDINARY
    table, carrying its own original date.

    That matters more than it sounds: gstr1_from_books selects by date range, so
    such an invoice falls outside the current period's window too. Left to the
    ordinary machinery it would be declared in no return, ever. It has to be
    carried forward deliberately, which is what `missed_documents` does.

NOTHING HERE DECIDES ANYTHING
    A cancellation after filing has no single correct treatment — amend the
    entry to nil, or raise a credit note — and the choice changes what the
    client owes. Those are surfaced as needing a decision rather than resolved.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
"""
from __future__ import annotations

from typing import Any, Optional

from domain.gst import operator_amendments
from domain.gst.gstr1_items import FLAT_ROW_SECTIONS, as_flat_rows, as_wrapped_rows, heads
from domain.gst.money import paise_to_rupees_2dp as _rupees

# Which amendment section corrects which original table.
_AMEND_SECTION = {
    "b2b": "b2ba",
    "b2cl": "b2cla",
    "exp": "expa",
    "cdnr": "cdnra",
    "cdnur": "cdnura",
}

# The GSTR-1 table number each section belongs to, for the CA reading the
# proposal rather than the JSON.
SECTION_TABLE = {
    "b2ba": "9A", "b2cla": "9A", "expa": "9A",
    "cdnra": "9C", "cdnura": "9C",
    "b2csa": "10",
    **operator_amendments.SECTION_TABLE,
}

#: The two whose entries are notes, keyed on the note's own number.
NOTE_AMENDMENT_SECTIONS = ("cdnra", "cdnura")


def amendment_section_for(original_section: str) -> Optional[str]:
    """The amendment table that corrects an entry originally filed in `section`."""
    return _AMEND_SECTION.get(original_section)


def _gstn_date(iso_or_gstn: str) -> str:
    """Dates in a payload are already DD-MM-YYYY; an ISO date is converted.

    Amendments are built from two sources — a frozen payload (GSTN format) and
    the books (ISO) — and sending the wrong one is the kind of error GSTN
    rejects the whole return for.
    """
    s = str(iso_or_gstn or "").strip()
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}-{s[5:7]}-{s[0:4]}"
    return s


def build_document_amendment(section: str, *, original_no: str, original_date: str, corrected: dict) -> dict:
    """One amended document: the entry it supersedes, and the corrected entry in full.

    AN AMENDMENT RE-DECLARES THE WHOLE ENTRY, so `corrected` is the entry the books now build for that document and every particular of it is
    carried: the rate rows, the place of supply, reverse charge, the supply type, an export's shipping bill. Until 26-12-2026 (POST-A-803) this
    was rebuilt from the document's five totals, so an 18% invoice was amended to one row at a rate of nil with its tax beside it, a registered
    customer's GSTIN stood where the place of supply belongs, and every note was a credit note.

    The original reference is `oinum` / `oidt`, or `ont_num` / `ont_dt` for a note: a different key for the same idea, and the portal takes only
    the one the section uses. They are the ORIGINAL values even when the correction changed the document's own date, because they are what
    the portal finds the filed entry by. Field names from GSTN's Returns Offline Tool V3.2.4, `utility/returnStructure.js`, `getInv`.
    """
    is_note = section in NOTE_AMENDMENT_SECTIONS
    node = {k: v for k, v in (corrected or {}).items() if k != "itms"}
    node["ont_num" if is_note else "oinum"] = original_no
    node["ont_dt" if is_note else "oidt"] = _gstn_date(original_date)
    rows = (corrected or {}).get("itms")
    node["itms"] = as_flat_rows(rows) if section in FLAT_ROW_SECTIONS else as_wrapped_rows(rows)
    return node


def build_b2cs_amendment(*, original_month: str, supply_type: str, place_of_supply: str, rows: list[dict]) -> dict:
    """Table 10's correction of one month's supplies to consumers in one place of supply (`b2csa`).

    `omon` is the month being corrected. The table carries no document number, and the portal finds the filed figures by the month and the place of
    supply and opens all of them together (GSTR-1 manual, "10 - Amended B2C (Others)", step 18.2), so `rows` is EVERY rate that place now has,
    with a nil row for a rate that was filed and is gone. One entry holding the rates in `itms` is the tool's shape (case 'b2csa'); a
    row of its own per rate, with no `itms`, is what this wrote until 26-12-2026.
    """
    return {
        "omon": original_month,
        "sply_ty": supply_type,
        "typ": "OE",
        "pos": place_of_supply,
        "itms": [
            {"txval": _rupees(int(r.get("taxable_paise", 0))), "rt": r.get("rate"),
             **heads(is_interstate=supply_type == "INTER", igst_paise=int(r.get("igst_paise", 0)),
                     cgst_paise=int(r.get("cgst_paise", 0)), sgst_paise=int(r.get("sgst_paise", 0)),
                     cess_paise=int(r.get("cess_paise", 0)))}
            for r in rows
        ],
    }


def group_amendments(entries: list[dict]) -> dict:
    """Amendment nodes into the grouped sections GSTN expects.

    b2ba and cdnra group by counterparty GSTIN, b2cla by place of supply, expa
    by export type; cdnura and b2csa are flat. Getting the grouping wrong is not
    cosmetic — GSTN validates the shape and rejects the return.

    `entries` are {section, group, node} triples so the grouping rule lives here
    once rather than at each call site.
    """
    grouped: dict[str, Any] = {}
    for entry in entries:
        section = entry["section"]
        node = entry["node"]

        if section in operator_amendments.SECTION_TABLE:
            operator_amendments.add_to_section(grouped, entry)
            continue
        if section in ("cdnura", "b2csa"):
            grouped.setdefault(section, []).append(node)
            continue

        group_value = entry.get("group") or ""
        buckets = grouped.setdefault(section, [])
        list_key = "nt" if section == "cdnra" else "inv"
        group_key = {"b2ba": "ctin", "cdnra": "ctin",
                     "b2cla": "pos", "expa": "exp_typ"}[section]

        for bucket in buckets:
            if bucket.get(group_key) == group_value:
                bucket[list_key].append(node)
                break
        else:
            buckets.append({group_key: group_value, list_key: [node]})

    return grouped


def merge_into_payload(payload: dict, amendment_sections: dict) -> dict:
    """Fold amendment sections into a period's GSTR-1 payload.

    Returns a new dict rather than mutating: the caller usually still needs the
    un-amended payload to show the CA what changed, and a payload that quietly
    grew extra tables is a hard thing to reason about.

    An empty section is omitted entirely. GSTN treats a present-but-empty
    amendment table as a declaration that there are no amendments, which is a
    different statement from not amending anything, and some validators reject
    it outright.
    """
    out = dict(payload or {})
    for section, rows in (amendment_sections or {}).items():
        if rows:
            out[section] = rows
    return out
