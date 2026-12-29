"""
Turn exception findings into the amendments a later return should carry.

domain/gst/exception_report.py says what moved after a period was filed. This
decides what to do about each finding, and produces entries ready for the
amendment tables in domain/gst/amendments.py.

Splitting the two is not tidiness. Finding drift is arithmetic and has one right
answer. Deciding how to declare it is judgement, and some of it belongs to the
CA rather than to us — keeping the decision layer separate is what makes it
possible to say clearly which findings this module resolves and which it
refuses to.

WHAT IT RESOLVES
    amount_changed  -> an amended entry carrying the corrected figures, keyed to
                       the ORIGINAL document number and date.
    particulars_changed -> the same, where what moved is not the tax: a
                       customer's GSTIN, a shipping bill that came later.
    reclassified    -> the same, where the document stays in the section it was
                       filed in (an ordinary supply now one to an SEZ).
    b2cs changes    -> one amended entry in table 10 for the month and place of
                       supply, with every rate that place has.
    operator_drift  -> an entry in Table 14A or 15A for what a filed return said
                       of a supply through an e-commerce operator.

WHAT IT CARRIES FORWARD RATHER THAN AMENDING
    missing_from_return — an invoice dated in the filed period but raised after
    it was filed was never declared, so there is no entry to supersede. It is
    reported in the CURRENT period's ORDINARY table with its own original date.

    This one would otherwise fall through the floor: gstr1_from_books selects by
    date range, so the invoice is outside the current period's window as well as
    inside a closed one. Nothing would ever declare it.

WHAT IT REFUSES TO DECIDE
    missing_from_books — a document was declared and has since been cancelled.
    There is no single correct treatment: amend the entry to nil, or leave it
    and raise a credit note. The two produce different liabilities and different
    trails, and it depends on why it was cancelled. Surfaced as needs_decision
    with the figures, never resolved silently.

    a move to ANOTHER section — filed as a supply to a registered customer and
    now an export. The amendment table of the first has nowhere to say what the
    second needs, and the second's would amend an entry that was never there.
    Until 26-12-2026 this built an amended B2B entry with no customer and no
    figures.

    a new place of supply on a large supply to a consumer: the portal does not
    let an amendment change it (GSTR-1 manual, step 14.3).
"""
from __future__ import annotations

from domain.gst.amendments import SECTION_TABLE, amendment_section_for, build_b2cs_amendment, build_document_amendment
from domain.gst.exception_report import FIXED_IN_AN_AMENDMENT

_HEADS = ("taxable_paise", "cgst_paise", "sgst_paise", "igst_paise", "cess_paise")

_WORDS = {
    "b2b": "supplies to registered customers", "b2cl": "large supplies to consumers in other States", "exp": "exports",
    "cdnr": "notes to registered customers", "cdnur": "notes to unregistered customers",
}


def _entry(section: str, group: str, node: dict, *, finding: dict, why: str) -> dict:
    return {
        "section": section,
        "group": group,
        "node": node,
        "table": SECTION_TABLE[section],
        "reason": why,
        "original_document": finding.get("doc_no") or "",
    }


def _question(finding: dict, section: str, question: str) -> dict:
    """A finding only the CA can settle, with its figures as filed."""
    heads = finding.get("filed") or finding
    return {"doc_no": finding.get("doc_no") or "", "doc_date": finding.get("doc_date") or "", "section": section,
            **{h: int(heads.get(h, 0)) for h in _HEADS}, "question": question}


def propose(exception_report: dict, *, original_period: str) -> dict:
    """Amendments for one filed period's drift.

    `original_period` is the MMYYYY the return was filed for — the month a B2CS
    amendment has to name in `omon`, and the period the CA is correcting.
    """
    report = exception_report or {}
    docs = report.get("documents") or {}

    entries: list[dict] = []
    carry_forward: list[dict] = []
    needs_decision: list[dict] = []

    def _amend(finding: dict, filed_section: str, why: str) -> None:
        """The books' own entry, declared in the amendment table of the section the document was filed in."""
        section = amendment_section_for(filed_section)
        if not section:
            return
        fixed = FIXED_IN_AN_AMENDMENT.get(filed_section)
        if fixed and any(c["what"] == fixed for c in finding.get("changed") or []):
            needs_decision.append(_question(finding, filed_section, (
                f"The books now give this document a different place of supply, and the portal does not let an amendment to "
                f"{_WORDS[filed_section]} change it. How to correct it is for you to decide; nothing is added to the return for it.")))
            return
        entries.append(_entry(
            section, finding.get("books_group") or "",
            build_document_amendment(section, original_no=finding.get("doc_no") or "", original_date=finding.get("doc_date") or "",
                                     corrected=finding.get("books_entry") or {}),
            finding=finding, why=why))

    for finding in docs.get("amount_changed") or []:
        _amend(finding, finding.get("section") or "", "Figures changed after the return was filed.")

    for finding in docs.get("particulars_changed") or []:
        what = ", ".join(c["what"] for c in finding.get("changed") or [])
        _amend(finding, finding.get("section") or "", f"Changed after the return was filed: {what}.")

    for finding in docs.get("reclassified") or []:
        filed, books = finding.get("filed_section") or "", finding.get("books_section") or ""
        if filed == books:
            # Tables 4A, 6B and 6C are one section told apart by the supply type, so 9A can carry the move.
            _amend(finding, filed, "Declared as another type of supply after filing.")
        elif amendment_section_for(filed):
            needs_decision.append(_question(finding, filed, (
                f"This document was declared in {_WORDS.get(filed, filed)} and the books now make it {_WORDS.get(books, books)}. An amendment "
                f"corrects an entry inside the table it was filed in and cannot move it to another. Whether to amend the filed entry to nil and "
                f"declare the supply afresh is for you to decide; nothing is added to the return for it.")))

    for row in (report.get("b2cs") or {}).get("restated") or []:
        pos = row.get("place_of_supply") or ""
        entries.append({
            "section": "b2csa",
            "group": "",
            "node": build_b2cs_amendment(original_month=original_period, supply_type=row.get("supply_type") or "",
                                         place_of_supply=pos, rows=row.get("rows") or []),
            "table": SECTION_TABLE["b2csa"],
            "reason": "B2C-others totals changed after the return was filed.",
            "original_document": f"{original_period} · {pos}",
        })

    for finding in docs.get("missing_from_return") or []:
        carry_forward.append({
            "doc_no": finding.get("doc_no") or "",
            "doc_date": finding.get("doc_date") or "",
            "section": finding.get("section") or "",
            "counterparty": finding.get("counterparty") or "",
            **{h: int(finding.get(h, 0)) for h in _HEADS},
            "reason": ("Raised after the period was filed, so it was never declared. "
                       "There is no entry to amend — it belongs in this period's "
                       "ordinary table, with its own original date."),
        })

    for finding in docs.get("missing_from_books") or []:
        needs_decision.append(_question(finding, finding.get("section") or "", (
            "This document was declared in the filed return and is no longer in the books. Amend the entry to nil, or leave it and raise a credit "
            "note? The two produce different liabilities, and which is right depends on why it was cancelled.")))

    # Supplies through e-commerce operators (`domain/gst/operator_amendments`). What the portal finds by its month is given the month here.
    drift = report.get("operator_drift") or {}
    for found in drift.get("entries") or []:
        entry = {k: v for k, v in found.items() if k != "by_month"}
        entries.append({**entry, "node": {"omon": original_period, **found["node"]} if found.get("by_month") else found["node"]})
    carry_forward.extend(drift.get("carry_forward") or [])
    needs_decision.extend({"section": "", **q} for q in drift.get("questions") or [])

    return {
        "original_period": original_period,
        "entries": entries,
        "carry_forward": carry_forward,
        "needs_decision": needs_decision,
        "counts": {
            "amendments": len(entries),
            "carry_forward": len(carry_forward),
            "needs_decision": len(needs_decision),
        },
        "rule": "CGST Act §37 — a filed GSTR-1 is corrected by amending it in a "
                "later period's return, never by revising it. Until the same period's "
                "GSTR-3B is filed, FORM GSTR-1A is the nearer way (the proviso to Rule "
                "59(1)), and has a list of its own.",
        # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This proposes; nothing is
        # added to any return until the CA confirms it.
        "ca_review_required": True,
    }
