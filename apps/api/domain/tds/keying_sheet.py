"""The TDS keying sheet — every already-computed figure, grouped the way the
government's own Return Preparation Utility (RPU) groups them (TDS-16).

WHY THIS EXISTS BESIDE THE FILE

    Built on 25-09-2026, when the government's file format could not be read from here and a wrong field position gets a whole statement rejected.
    The formats have been read since, and the residents' statement has its file (`domain/tds/statement_file`, POST-B-132). The sheet stays for the
    statements whose file is not built and for a CA who keys: it groups the figures the way the utility's screens ask for them, one Challan Detail
    row per deposit with its Deductee Detail rows underneath.

WHAT THIS MODULE DOES NOT DO

    It derives NOTHING. Every figure here was computed by
    `services.tds_return_service` (which in turn reads posted purchase bills,
    vendor advances or finalised payroll runs — never re-keyed). This module's
    only job is grouping deductee rows under the challan that paid them
    (`bsr_code` + `challan_no` + `challan_date`, already stamped on every
    deductee row by `domain/tds/challan_mapping.py`) and naming what still
    needs a human's own judgement, such as the FVU "Remarks" letter for a nil
    deduction whose reason the books hold only in words.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to TRACES or any government portal.
"""
from __future__ import annotations

from typing import Any

from domain.money_sentence import rupee_text

RECORD_FILE_HEADER = "File Header (FH)"
RECORD_BATCH_HEADER = "Batch Header (BH) — deductor / responsible person"
RECORD_CHALLAN_DETAIL = "Challan Detail (CD)"
RECORD_DEDUCTEE_DETAIL = "Deductee Detail (DD)"

#: The one sentence that has to be on every sheet this module produces —
#: never buried, because the whole point of this module existing rather than
#: a file writer is that a CA must not mistake this for the government's own
#: upload file.
NO_FVU_FILE_IS_PRODUCED = (
    "This is a keying sheet, not the government's own statement file, and this statement's file is not built here yet. Key these figures into the "
    "Department's free Return Preparation Utility (RPU) yourself, in the order below: File Header and Batch Header once, then one Challan Detail block "
    "per deposit with its own Deductee Detail rows underneath. Validate the RPU's own output through the File Validation Utility (FVU) before you "
    "furnish it."
)

#: A statement with a file of its own (POST-B-132) sends the CA there.
THE_FILE_IS_UNDER_THE_FIGURES = (
    "This is a keying sheet, not the government's own statement file. The file itself is prepared on this screen, under the figures. Run it through the Department's File Validation Utility (FVU) before you furnish it."
)
_STATEMENTS_WITH_A_FILE = ("26Q", "140", "27Q", "144", "143")
#: The salary statement has one for the first three quarters of a 2025-Act year (`statement_pack.no_file_because`).
_SALARY_WITH_A_FILE = ("138", ("Q1", "Q2", "Q3"))

#: The "Remarks" column is a published list of letters that say WHY a deduction was nil or below the section's rate (Annexure 6 of each statement's
#: file format, stored in `docs/compliance/sources/protean/`). A certificate is A in every one of them; the rest turn on a reason in words that the
#: books do not sort into the list's own entries, so the letter is the CA's.
REMARK_CODE_NOT_HELD = (
    "{count} deductee row(s) recorded a lower or nil deduction. In the RPU's 'Remarks' column a row under a lower-deduction certificate is A; for "
    "any other row choose the letter for its reason from the utility's own list."
)

PAYMENT_CODE_NOT_HELD = (
    "{count} deductee row(s) (sections {sections}) have no s.393 payment code "
    "filled in: nobody has recorded what the payment was, or the table gives it "
    "none. Each row says which. Record what it was on the supplier or on the "
    "deduction and prepare the statement again; the RPU needs a code on every "
    "row of a Form 138/140/144 statement."
)

#: The heading of the block the rows with nothing deducted go under: both formats take them under a challan of nil, whose rows must each carry a letter.
NIL_CHALLAN = "Nil challan (no tax deducted)"

UNMATCHED_DEDUCTEES = (
    "{count} deductee row(s) carry no matching challan (no BSR code or "
    "challan number recorded against them) and are listed separately below, "
    "outside any Challan Detail block. A deductee row with no challan is a "
    "26AS entry that will read unmatched — resolve this before filing."
)

ORPHAN_CHALLAN_ROWS = (
    "{count} deductee row(s) reference a challan (BSR code {bsr_code}, "
    "number {challan_no}) that is not among the challans this statement "
    "read for the quarter. Listed under their own heading rather than "
    "silently dropped."
)

#: POST-A-078. The statement carries the deductions a CA typed on the TDS screen as deductee rows beside the purchase bills' and advances', so they are on this
#: sheet; nothing records which journal, if any, carries them, so the sheet says which tax the tie-out with the TDS Payable account does not hold.
TYPED_DEDUCTIONS_ON_THIS_SHEET = (
    "{count} deduction(s) typed on the TDS screen for this quarter, with {tds} of tax withheld, are on this sheet as deductee rows, like the purchase bills' and "
    "advances'. Nothing records which journal, if any, carries a typed deduction, so their tax, and any journal passed by hand for it, is outside the tie-out "
    "with the TDS Payable account."
)

#: POST-A-078. A typed deduction whose register row is recorded for another statement, or whose supplier is now recorded as non-resident, is not carried here, and
#: this sheet is what the CA keys from: keying from the sheet alone would leave those deductions off the filed statement without knowing the register holds them.
#: WHY they are left out, and where to key them, is the statement's own sentence (`excluded_typed.reason`), followed here rather than restated: the two reasons send
#: the CA to different places, and a sheet that named only the first said "recorded for another statement" of a row that was not.
TYPED_DEDUCTIONS_NOT_ON_THIS_SHEET = (
    "{count} deduction(s) typed on the TDS screen for this quarter, with {tds} of tax withheld, are not on this sheet. {why}"
)

#: Where the statement sent no sentence of its own for the typed deductions it leaves out.
TYPED_DEDUCTIONS_NOT_ON_THIS_SHEET_NO_REASON = "The statement's note of the typed deductions names them."


def _challan_key(bsr_code: Any, challan_no: Any, challan_date: Any) -> tuple:
    return (str(bsr_code or "").strip(), str(challan_no or "").strip(),
            str(challan_date or "").strip())


def _has_a_file(data: dict) -> bool:
    form, quarter = data.get("form"), data.get("quarter")
    return form in _STATEMENTS_WITH_A_FILE or (form == _SALARY_WITH_A_FILE[0] and quarter in _SALARY_WITH_A_FILE[1])


def build(data: dict) -> dict[str, Any]:
    """The whole sheet, built over what `tds_26q_from_books` / `tds_27q_from_books`
    / `tds_24q_from_books` already computed — `data` is exactly that dict.

    Deliberately takes the already-assembled RESPONSE dict rather than the
    `TDSxxPayload` dataclass: the response is what every caller already has in
    hand (the router returns it, the screen already fetched it), and reading
    it back rather than recomputing means this can never disagree with what
    the CA is already looking at on the Summary/Deductees/Challans tabs.
    """
    deductees = list(data.get("deductees") or [])
    challans = list(data.get("challans") or [])
    gaps: list[str] = []

    grouped: dict[tuple, list[dict]] = {}
    unmatched: list[dict] = []
    untaxed = [d for d in deductees if d.get("remark_flag")]
    for d in deductees:
        if d.get("remark_flag"):
            continue
        key = _challan_key(d.get("bsr_code"), d.get("challan_no"), d.get("challan_date"))
        if not key[0] and not key[1]:
            unmatched.append(d)
            continue
        grouped.setdefault(key, []).append(d)

    challan_sections: list[dict[str, Any]] = []
    seen_keys: set[tuple] = set()
    for c in challans:
        key = _challan_key(c.get("bsr_code"), c.get("challan_no"), c.get("payment_date"))
        seen_keys.add(key)
        challan_sections.append({
            "record_type": RECORD_CHALLAN_DETAIL,
            "challan": c,
            "deductees": grouped.get(key, []),
        })

    # A deductee whose challan reference does not match any challan this
    # statement actually read — named rather than folded into `unmatched`,
    # because the CA needs a different fix (the challan register is short a
    # row) from a deductee with NO reference at all (nothing was deposited
    # against it yet).
    for key, rows in grouped.items():
        if key in seen_keys:
            continue
        challan_sections.append({
            "record_type": RECORD_CHALLAN_DETAIL,
            "challan": None,
            "challan_reference": {"bsr_code": key[0], "challan_no": key[1], "challan_date": key[2]},
            "deductees": rows,
        })
        gaps.append(ORPHAN_CHALLAN_ROWS.format(
            count=len(rows), bsr_code=key[0] or "—", challan_no=key[1] or "—"))

    if untaxed:
        challan_sections.append({"record_type": RECORD_CHALLAN_DETAIL, "challan": None, "nil_challan": NIL_CHALLAN, "deductees": untaxed})

    if unmatched:
        gaps.append(UNMATCHED_DEDUCTEES.format(count=len(unmatched)))

    lower_or_nil = sum(
        1 for d in deductees
        if not d.get("remark_flag") and (d.get("is_lower_deduction") or d.get("non_deduction_reason")))
    # The statement of tax collected carries each row's own letter (`services/tcs_service`), so nothing is left to choose.
    if lower_or_nil and data.get("form") != "143":
        gaps.append(REMARK_CODE_NOT_HELD.format(count=lower_or_nil))

    # TDS-31. A 2025-Act deductee row carries a numeric payment code, and the
    # builders now fill in the ones the Protean specification answers. The rows
    # they could not answer are NAMED here, with the sections, because the RPU
    # asks for a code on every one of them and this sheet is what the CA keys
    # from. Read off `payment_code_gap` and never off a missing `payment_code`:
    # a statement saved before the field existed has neither key, and that is
    # not a row with nothing held — a 1961-Act row has a null `payment_code` and
    # NO gap, because nothing is asked of it.
    uncoded = [d for d in deductees if d.get("payment_code_gap")]
    if uncoded:
        sections = sorted({str(d.get("section_1961") or d.get("section") or "").strip()
                           for d in uncoded} - {""})
        gaps.append(PAYMENT_CODE_NOT_HELD.format(
            count=len(uncoded),
            sections=", ".join(sections) if sections else "unnamed sections"))

    # Only the 26Q build carries the keys (the 27Q and 24Q builders carry no typed rows), and a statement saved before a key existed has none: an absent key is a
    # statement that never looked, which the sheet does not turn into a claim either way.
    carried = data.get("typed_on_statement") or {}
    if int(carried.get("count") or 0) > 0:
        gaps.append(TYPED_DEDUCTIONS_ON_THIS_SHEET.format(
            count=int(carried["count"]), tds=rupee_text(int(carried.get("tds_paise") or 0))))
    typed = data.get("excluded_typed") or {}
    if int(typed.get("count") or 0) > 0:
        why = typed.get("reason")
        gaps.append(TYPED_DEDUCTIONS_NOT_ON_THIS_SHEET.format(
            count=int(typed["count"]), tds=rupee_text(int(typed.get("tds_paise") or 0)),
            why=why.strip() if isinstance(why, str) and why.strip() else TYPED_DEDUCTIONS_NOT_ON_THIS_SHEET_NO_REASON))

    gaps.append(THE_FILE_IS_UNDER_THE_FIGURES if _has_a_file(data) else NO_FVU_FILE_IS_PRODUCED)

    return {
        "form": data.get("form"),
        "act": data.get("act"),
        "financial_year": data.get("financial_year"),
        "quarter": data.get("quarter"),
        "record_types": {
            "file_header": RECORD_FILE_HEADER,
            "batch_header": RECORD_BATCH_HEADER,
            "challan_detail": RECORD_CHALLAN_DETAIL,
            "deductee_detail": RECORD_DEDUCTEE_DETAIL,
        },
        # Batch Header, in RPU terms — the deductor's own identity, keyed once
        # per statement regardless of how many challans or deductees follow.
        "deductor": {
            "tan": data.get("tan"),
            "deductor_name": data.get("deductor_name"),
            "deductor_pan": data.get("deductor_pan"),
            "deductor_address": data.get("deductor_address"),
        },
        "challan_sections": challan_sections,
        "unmatched_deductees": unmatched,
        "deductee_count": len(deductees),
        "challan_count": len(challans),
        "gaps": gaps,
    }
