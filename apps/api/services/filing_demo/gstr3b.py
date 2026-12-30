"""GSTR-3B filing demo — the summary return, and the only one that PAYS.

THE REAL CHANNEL THIS MIMICS
    gst.gov.in → Returns Dashboard → GSTR-3B → Prepare Online → SAVE →
    PREVIEW DRAFT → the form's tables in its own order (3.1 outward supplies,
    4 eligible ITC, 5.1 interest and late fee) → PROCEED TO PAYMENT, which is
    Table 6.1: set the liability off against the electronic credit ledger and
    pay whatever is left in cash → PROCEED TO FILE → the declaration and the
    authorised signatory → FILE GSTR-3B WITH DSC / WITH EVC → select the
    certificate and SIGN, or the OTP sent to the signatory's registered mobile
    and email → the success message, and the status Filed (GSTN's GSTR-3B
    manual, stored in docs/compliance/sources/gstn-faqs/). Where the TAX
    LIABILITY BREAKUP, AS APPLICABLE table has auto-populated values it is
    saved before the declaration (manual step 24).

    THE PAYMENT STEP IS WHY THIS FLOW EXISTS. GSTR-1 declares outward supplies
    and pays nothing; GSTR-3B is where the liability is discharged (CGST Act
    §39 with §49), and Table 6.1 is the screen the CA actually makes a decision
    on — how much of the liability the credit ledger covers, and how much has
    to be found in cash by challan (PMT-06) before the return can be filed at
    all. Flattening that into a single "net tax" figure hides the decision,
    which is exactly what a CA comes to this walk-through to see.

    Software may not transmit this today. As far as has been confirmed,
    software reaches GSTN's return APIs through a GST Suvidha Provider (the
    filing access table, docs/compliance/09); whether any other route exists
    is the GST route research (POST-C-171, POST-B-247), so real_channel
    hedges it (POST-A-733 (14)).

WHERE TABLE 4 ACTUALLY COMES FROM — IMS
    A walk-through that opens on the saved return skips the step a recipient's
    month now turns on: supplier documents land on the recipient's Invoice
    Management System (IMS) dashboard and are Accepted, Rejected or kept
    Pending, and GSTR-2B, which auto-populates Table 4(A), reflects what was
    done there. A stage before Table 4 carries this, and every mechanic it
    states cites GSTN's own IMS FAQs by question, read on 8-12-2026 and stored
    in docs/compliance/sources/gstn-faqs (POST-A-598). It deliberately does not
    repeat the trade press's "IMS is mandatory" or "silence is deemed rejection
    from 01-04-2026": the FAQs say silence is deemed ACCEPTED.

TABLE 4, AS THE PORTAL HAS LAID IT OUT SINCE 01-09-2022
    Notification 14/2022-Central Tax read with Circular 170/02/2022-GST:

      4(A)     GROSS. It is auto-populated from GSTR-2B, so blocked credit
               stays IN it — netting §17(5) out of 4(A) breaks the tie-up with
               the portal's own 2B figure, which is the mismatch that draws a
               notice.
      4(B)(1)  reversals "absolute in nature and not reclaimable" — CGST Rules
               38/42/43 and CGST Act §17(5).
      4(B)(2)  the reclaimable ones — Rule 37/37A, §16(2)(b) and (c).
      4(C)   = 4(A) − 4(B). §17(5) sits in 4(B)(1) and is NOT repeated in 4(D).

    domain/gst/gstr3b_computer.py carries the circular's wording and is the
    authority. This module computes nothing: it displays what the saved return
    already worked out.

TABLE 6 SETS OFF 4(C), NEVER 4(A)
    CGST Act §49(4) permits payment only out of credit available in the
    electronic credit ledger, and credit reversed in this very return is not
    available. Offering 4(A) as the credit that pays the tax is the classic
    error: it understates the cash the client has to find by the whole of the
    reversal, and the shortfall is discovered as interest under §50.

ref: {"return_id": <gstr3b_returns.id>} — the saved return the CA is walking
through. It must be ca_approved: the walk-through starts where filing does.
Read-only end to end — this module performs no write of any kind.
"""
from __future__ import annotations
from typing import Any
from core.brand import PRODUCT_NAME

from domain.day_text import day_text
from services.filing_demo import common

# The three tax heads, in the form's own order. Cess has no line in the saved
# working's Table 4 or Table 6 views, so it is not invented here.
_HEADS = (("IGST", "igst"), ("CGST", "cgst"), ("SGST", "sgst"))


def _p(d, key: str) -> int:
    """One paise figure out of a saved working sub-dict. Integer paise only —
    a missing key is 0, never None and never a float."""
    return int((d or {}).get(key) or 0)


def _due_date(client_id: str, firm_id: str, period: str, clock: str = "deadline") -> str:
    """GSTR-3B's due date for this period, from the single authority.

    services/compliance_engine.py::gstr3b_due_date is the only place any GST
    due date is stated in this codebase, and it is not restated here: the 20th
    is a MONTHLY filer's date, and a QRMP filer (Rule 61A) is due the 22nd or
    24th of the month following the QUARTER depending on their state. Quoting
    the wrong one is not a display bug — §47 charges ₹50 a day.

    Returns "" rather than raising: a malformed period costs the walk-through
    its due-date line, not the walk-through.

    The date in force, a recorded extension included (POST-A-624); `clock`
    asks for the late fee's instead, which an extension moves only where its
    notification says so.
    """
    try:
        from domain.compliance import dates_in_force
        from services.compliance_obligation_service import gst_profile_for
        frequency, state_code = gst_profile_for(client_id, firm_id)
        return dates_in_force.gstr3b(int(period[2:]), int(period[:2]),
                                     frequency, state_code, clock=clock).isoformat()
    except (ValueError, TypeError, IndexError):
        # A malformed period costs the walk-through its due-date line, not the walk-through (docstring).
        return ""


def _annual_return_filed(client_id: str, firm_id: str, fy: str):
    """The date this client's GSTR-9 for `fy` was furnished, or None.

    Reads the same store `services/gst_amendment_service.annual_returns_filed`
    reads, through that one function, so the demo and the real engine cannot
    disagree about when a window shut. Returns None on anything missing — this
    is a walk-through, and a lookup it cannot make costs it the earlier date,
    never the page.
    """
    if not client_id or not firm_id:
        return None
    try:
        from core.supabase_client import get_supabase
        from services.gst_amendment_service import annual_returns_filed_safely
        return annual_returns_filed_safely(get_supabase(), firm_id, client_id).get(fy)
    except Exception:                                             # noqa: BLE001
        return None


def _correction_window(period: str, client_id: str = "", firm_id: str = "") -> str:
    """When this period stops being correctable at all, per
    compliance_engine.correction_window_closes (CGST §37(3)/§39(9)/§16(4)).

    Never november_30_cutoff: that is only the statutory outer limit, and on
    its own it tells a CA a correction is available when the client's early
    GSTR-9 has already shut the window.

    AND THE CLIENT'S OWN GSTR-9 IS NOW LOOKED UP (GST-09). Passing no annual
    return date meant this always returned the 30 November limit — the very
    thing the paragraph above says not to show — with the "whichever is
    EARLIER" half surviving only as prose beside it. A walk-through whose
    stated purpose is portal fidelity should not need a footnote to be right.
    The ids are optional so a caller without them still gets the outer limit
    rather than an error.
    """
    try:
        from services.compliance_engine import correction_window_closes
        month, year = int(period[:2]), int(period[2:])
        # Financial year is April to March, so a period in Jan–Mar belongs to
        # the FY that ENDS in its own calendar year.
        fy_end = year + 1 if month >= 4 else year
        filed = _annual_return_filed(client_id, firm_id, f"{fy_end - 1}-{str(fy_end)[2:]}")
        return correction_window_closes(fy_end, filed).isoformat()
    except (ValueError, TypeError, IndexError):
        # A malformed period costs the walk-through this one line, not the walk-through.
        return ""


def _operator_stage(working: dict) -> list[dict]:
    """Table 3.1.1, only where the return has something in it (POST-B-094)."""
    through = working.get("operator_3_1_1") or {}
    as_operator = through.get("as_operator") or {}
    if not any(int(v or 0) for v in as_operator.values()) and not _p(through, "through_operator_paise"):
        return []
    dash = {"text": "—"}
    return [common.table_stage(
        "Table 3.1.1 — Supplies through an e-commerce operator",
        "Services on which the operator pays the tax in the supplier's place (CGST Act §9(5)). Nothing here is repeated in Table 3.1 "
        "(Notification 14/2022-Central Tax), and the tax in row (i) is paid in cash, never from credit (Circular 167/23/2021-GST, Q.7).",
        ["", "Taxable value", "IGST", "CGST", "SGST"],
        [
            [{"text": "(i) Supplies on which this client, as the operator, pays the tax"},
             *({"paise": _p(as_operator, k)} for k in ("taxable_value_paise", "igst_paise", "cgst_paise", "sgst_paise"))],
            [{"text": "(ii) Supplies made through an operator who pays the tax"},
             {"paise": _p(through, "through_operator_paise")}, dash, dash, dash],
        ],
    )]


def _paid_in_cash(net_payable: dict) -> tuple[list[list[dict[str, Any]]], int]:
    """(the Table 6.1 rows no credit may pay, what they come to). A row whose tax is nil is not drawn."""
    rows: list[list[dict[str, Any]]] = []
    total = 0
    for label, key in (("Reverse charge (3.1(d))", "rcm_cash_paise"), ("As e-commerce operator (3.1.1(i))", "operator_cash_paise")):
        cash = _p(net_payable, key)
        if cash:
            rows.append([{"text": label}, {"paise": cash}, {"text": "—"}, {"text": "—"}, {"paise": cash}])
            total += cash
    return rows, total


def _table_3_1_stage(*, dash: dict[str, str], outward: Any | dict, rcm: Any | dict, zero_rated_igst: dict[str, int] | dict[str, str]) -> dict:
    """Table 3.1: what the client supplied, and what it owes tax on as the recipient."""
    return common.table_stage(
        "Table 3.1 — Outward supplies and inward supplies liable to reverse charge",
        "Declared under CGST Act §39. 3.1(d) is tax the RECIPIENT self-assesses "
        "under §9(3)/(4) and pays in cash — §49(4) does not let the credit "
        "ledger discharge it — and the credit for it comes back in Table "
        "4(A)(3). "
        # GSTN advisory 606 of 07-06-2025, live from the JULY 2025 tax period,
        # and Table 3.2 from the NOVEMBER 2025 period (GSTN advisory 640 of
        # 05-12-2025); both stored in docs/compliance/sources/gstn-advisories/.
        # Worth stating on the screen rather than in a comment: a CA who last
        # filed before it still expects to be able to type over these boxes,
        # and the answer to "the figure is wrong" is now GSTR-1A, not this
        # table. The advisory locks the liability "auto-populated based on the
        # outward supplies declared in GSTR-1/ GSTR-1A/ IFF", which the manual
        # (7.3) says is rows (a), (b), (c) and (e); row (d) is auto-drafted
        # from GSTR-2B and no advisory read locks it, so the note no longer
        # says "these rows" of all five (POST-A-733 (5)).
        "ON THE PORTAL ROWS (a), (b), (c) AND (e) ARE NOT EDITABLE: they are "
        "auto-populated from the period's GSTR-1 / GSTR-1A / IFF and locked "
        "from the July 2025 tax period (GSTN advisory 606 of 07-06-2025), and "
        "Table 3.2 from the November 2025 period (GSTN advisory 640 of "
        "05-12-2025). A wrong outward figure is corrected by filing GSTR-1A "
        "for the same period BEFORE this return — not by editing it here. "
        "Row (d) is auto-populated from GSTR-2B (GSTN's GSTR-3B manual), and "
        "no advisory read locks it.",
        ["", "Taxable value", "IGST", "CGST", "SGST"],
        [
            [{"text": "(a) Outward taxable supplies (other than zero rated, "
                      "nil rated and exempted)"},
             {"paise": _p(outward, "taxable_value_paise")},
             {"paise": _p(outward, "taxable_igst_paise")},
             {"paise": _p(outward, "taxable_cgst_paise")},
             {"paise": _p(outward, "taxable_sgst_paise")}],
            [{"text": "(b) Outward taxable supplies (zero rated)"},
             {"paise": _p(outward, "zero_rated_paise")}, zero_rated_igst, dash, dash],
            [{"text": "(c) Other outward supplies (nil rated, exempted)"},
             {"paise": _p(outward, "nil_exempt_paise")}, dash, dash, dash],
            [{"text": "(d) Inward supplies (liable to reverse charge)"},
             {"paise": _p(rcm, "taxable_value_paise")},
             {"paise": _p(rcm, "igst_paise")},
             {"paise": _p(rcm, "cgst_paise")},
             {"paise": _p(rcm, "sgst_paise")}],
            # (e) is not (c). A nil-rated or exempt supply is one GST reaches
            # and then charges at nil or relieves under §11; a non-GST supply
            # is outside the levy altogether — §9(1) and §9(2) exclude
            # petroleum products and alcoholic liquor for human consumption,
            # and Schedule III puts a further list outside "supply".
            [{"text": "(e) Non-GST outward supplies"},
             {"paise": _p(outward, "non_gst_paise")}, dash, dash, dash],
        ],
    )


def _ims_stage() -> dict:
    """What the portal asks before Table 4 can be believed: the Invoice Management System."""
    return common.table_stage(
        "Before Table 4 — IMS and GSTR-2B",
        "Where the credit below comes from. A document a supplier saves in "
        "GSTR-1, GSTR-1A or IFF appears on the recipient's Invoice Management "
        "System (IMS) dashboard at once (GSTN's IMS FAQs, Q6), and what the CA "
        "does there, or does not do, shapes GSTR-2B, which auto-populates "
        "Table 4(A). So open IMS before Table 4. THE TIMING IS THE THING TO "
        "CHECK: the draft GSTR-2B is generated on the 14th of the following "
        "month from the actions standing then (Q23). An action can still be "
        "taken until this return is filed, but it reaches Table 4 only if "
        "GSTR-2B is recomputed, which is then mandatory and can be done any "
        "number of times before filing (Q24, Q26, Q29). A quarterly taxpayer "
        "gets one GSTR-2B for the quarter, generated on the 14th of the month "
        "after it (Q27). Reverse-charge records do not pass through IMS and "
        "go straight to GSTR-2B (Q8). For imports the same page gives two "
        "answers: Q8 lists ICEGATE documents with them, and its Import of "
        "Goods part says bills of entry are shown in IMS and reach GSTR-2B "
        "when accepted or left with no action. "
        f"{PRODUCT_NAME} does not act on IMS: this happens on the portal, and "
        "this step is here so it is not skipped by accident. The FAQs are "
        "GSTN's, from its tutorial site, read on 8 December 2026.",
        ["Action on the record", "What it does to this return"],
        [
            [{"text": "Accept"},
             {"text": "The document goes to the ITC Available part of GSTR-2B "
                      "and its credit auto-populates Table 4(A) below "
                      "(GSTN's IMS FAQs, Q14)."}],
            [{"text": "Reject"},
             {"text": "It goes to the ITC Rejected part of GSTR-2B and does "
                      "not reach Table 4(A) (Q14). Rejecting a supplier's "
                      "credit note, once this return is filed, adds the "
                      "liability back to the supplier's GSTR-3B of the next "
                      "tax period (Q34)."}],
            [{"text": "Pending"},
             {"text": "Neither accepted nor rejected: it reaches neither "
                      "GSTR-2B nor this return, and stays on the dashboard "
                      "until it is accepted or rejected or the time limit in "
                      "section 16(4) of the CGST Act passes (Q14, Q21). From "
                      "the October 2025 tax period four kinds of record may "
                      "be kept Pending for ONE tax period only (a month, or "
                      "a quarter for a quarterly taxpayer): a credit note or "
                      "its upward amendment; a downward amendment of a "
                      "credit note whose original was rejected; a downward "
                      "amendment of an invoice or debit note whose original "
                      "was accepted and whose GSTR-3B is filed; and an "
                      "e-commerce document's downward amendment on the same "
                      "terms. The period counts from the one in which the "
                      "supplier communicated the record, for records filed "
                      "after the change was rolled out (GSTN advisory 624 of "
                      "23-09-2025)."}],
            [{"text": "No action"},
             {"text": "Silence is not neutral: a record with no action is "
                      "deemed accepted when GSTR-2B is generated (Q10, Q14), "
                      "so it takes in whatever every supplier filed, "
                      "including what should have been rejected. That is the "
                      "reason to open IMS at all."}],
        ],
    )


def _table_4_stage(*, itc: Any | dict, permanent: Any | dict, reclaimable: Any | dict) -> dict:
    """Table 4: the credit available, what is given back, and what is left to spend."""
    return common.table_stage(
        "Table 4 — Eligible ITC",
        "Notification 14/2022-Central Tax with Circular 170/02/2022-GST, on "
        "the portal from the August 2022 tax period. 4(A) is GROSS — the portal "
        "auto-populates it from GSTR-2B, so blocked credit stays in it and "
        "netting §17(5) out would break the tie-up. §17(5) is declared in "
        "4(B)(1) and is NOT repeated in 4(D). "
        # Read 19-12-2026 (IST), POST-A-729: GSTN advisory 535 of 17-10-2024 locked the liability auto-populated from GSTR-1/1A/IFF and said
        # the auto-populated ITC would be locked "from a later date" by an advisory of its own; none of advisories 536 to 694 (to
        # 01-12-2026) does so. Advisory 643 of 29-12-2025 announced two checks "shortly" instead, quoted below. Both stored in
        # docs/compliance/sources/gstn-advisories/.
        "ON THE PORTAL TABLE 4 STAYS EDITABLE: GSTN locked the auto-populated "
        "liability, and said the auto-populated credit would be locked later by an "
        "advisory of its own (advisory 535 of 17-10-2024); none had done so by "
        "advisory 694 of 01-12-2026. Two checks were announced instead (advisory 643 "
        "of 29-12-2025, to apply shortly): credit reclaimed in 4(D)(1) may not exceed "
        "the closing balance of the Electronic Credit Reversal and Re-claimed "
        "Statement plus this return's 4(B)(2), and reverse-charge credit in 4(A)(2) "
        "and 4(A)(3) may not exceed the tax paid in 3.1(d) plus the closing balance "
        "of the RCM Liability/ITC Statement.",
        ["", "IGST", "CGST", "SGST"],
        [
            [{"text": "4(A) ITC available (gross, as auto-populated from GSTR-2B)"},
             {"paise": _p(itc, "avail_igst_paise")},
             {"paise": _p(itc, "avail_cgst_paise")},
             {"paise": _p(itc, "avail_sgst_paise")}],
            [{"text": "4(B)(1) ITC reversed — absolute, not reclaimable "
                      "(Rules 38/42/43, §17(5))"},
             {"paise": _p(permanent, "igst_paise")},
             {"paise": _p(permanent, "cgst_paise")},
             {"paise": _p(permanent, "sgst_paise")}],
            [{"text": "4(B)(2) ITC reversed — reclaimable "
                      "(Rule 37/37A, §16(2)(b)/(c))"},
             {"paise": _p(reclaimable, "igst_paise")},
             {"paise": _p(reclaimable, "cgst_paise")},
             {"paise": _p(reclaimable, "sgst_paise")}],
        ],
        footer=[{"text": "4(C) Net ITC available (4A − 4B)"},
                {"paise": _p(itc, "net_igst_paise")},
                {"paise": _p(itc, "net_cgst_paise")},
                {"paise": _p(itc, "net_sgst_paise")}],
    )


def _payment_rows(*, itc: Any | dict, net_payable: Any | dict, outward: Any | dict, rec: Any) -> tuple[list[list[dict[str, Any]]], int, int, int, int]:
    """Table 6.1 head by head: what is owed, what the credit pays and what is left in cash, with the four totals."""
    # ── Stage 6: Table 6.1 — THE PAYMENT STAGE ───────────────────────────────
    # The reason GSTR-3B has a step GSTR-1 does not, and the one screen this
    # whole walk-through exists to put in front of a CA.
    #
    # THE CREDIT COLUMN IS 4(C) AND ONLY 4(C). CGST Act §49(4) permits payment
    # out of credit "available in the electronic credit ledger", and credit
    # reversed in this same return is not available — spending it here would
    # use the same rupee twice. domain/gst/gstr3b_computer.py performs the
    # §49(5) set-off on itc_net_* for exactly this reason; nothing is
    # re-computed here, the saved net_payable IS that set-off's answer.
    pay_rows: list[list[dict[str, Any]]] = []
    total_liability = total_credit = total_itc_paid = total_cash = 0
    for label, head in _HEADS:
        head_liability = _p(outward, f"taxable_{head}_paise")
        if head == "igst":
            # A zero-rated supply made ON PAYMENT OF TAX (IGST §16(4)) carries
            # real IGST — refunded later under §54, but a liability in THIS
            # return, and Table 6.1 on the portal includes it. Nil under an
            # LUT or bond (§16(3)), so this adds nothing for most clients
            # and everything for an exporter who does not use one. Without it
            # the liability column understates and `paid_by_itc` below floors
            # to a figure the portal would not show.
            head_liability += _p(outward, "zero_rated_igst_paise")
        # 4(C) — never 4(A) — PLUS what the electronic credit ledger opened the
        # period with (gst-06). The saved return records the opening it was set
        # off against, so a head the ledger paid from its brought-forward balance
        # does not render as "paid through ITC" more than the credit shown.
        # Nil where the return was saved before that was recorded, or where
        # nobody had stated an opening (the set-off then assumed nil, which is
        # exactly what the column holds).
        credit_available = (_p(itc, f"net_{head}_paise")
                            + _p(rec, f"credit_opening_{head}_paise"))
        cash = _p(net_payable, f"{head}_paise")
        # What the credit actually discharged, as the difference between the
        # liability and what Table 6 leaves payable. Floored at zero so a
        # liability smaller than the residual — which would be a bug upstream
        # — can never render as a negative contribution from the ledger.
        paid_by_itc = max(head_liability - cash, 0)
        pay_rows.append([
            {"text": label},
            {"paise": head_liability},
            {"paise": credit_available},
            {"paise": paid_by_itc},
            {"paise": cash},
        ])
        total_liability += head_liability
        total_credit += credit_available
        total_itc_paid += paid_by_itc
        total_cash += cash

    # Reverse charge, as its own row rather than folded into the heads above.
    # §49(4) permits the electronic credit ledger to pay only "output tax", and
    # §2(82) defines output tax as EXCLUDING "tax payable by him on reverse
    # charge basis" — so this line has a liability and a cash figure and a
    # PERMANENT DASH in the credit columns. The note under this table already
    # said the 3.1(d) tax is paid in cash separately; the row is what makes
    # that visible in the total a CA carries to the challan.
    # Table 3.1.1(i)'s tax follows, in cash for the same reason a reader needs to see: no credit pays it (Circular 167/23/2021-GST, Q.7).
    cash_rows, cash_only = _paid_in_cash(net_payable)
    pay_rows.extend(cash_rows)
    total_liability += cash_only
    total_cash += cash_only
    return pay_rows, total_cash, total_credit, total_itc_paid, total_liability


def _the_last_stages(*, freeze: str, gstin: str, period: str, return_id: str) -> list[dict]:
    """What follows the payment: the warning, the declaration, the two ways to sign, and what the portal answers."""
    return [
        common.warning_stage(freeze),
        common.declaration_stage(
            # FORM GSTR-3B's verification, verbatim — the wording the portal
            # puts beside the checkbox. Shown because it is the moment that
            # matters: the person ticking it is making a statement to the
            # department, and paraphrasing it would misrepresent what they
            # are affirming.
            "I/We hereby solemnly affirm and declare that the information "
            "given herein above is true and correct to the best of my/our "
            "knowledge and belief and nothing has been concealed therefrom.",
            "Authorised signatory",
            ["Authorised signatory on the GST registration"],
            f"This is the taxpayer's signatory, not the firm's. {PRODUCT_NAME} "
            "prepares the return; the taxpayer signs it — and it is the "
            "taxpayer's own cash and credit ledgers that discharge the "
            "liability, which is why filing can never be a single button on "
            "this side.",
        ),
        common.signature_stage([
            {"key": "evc", "label": "File with EVC", "otp": True,
             "note": "OTP to the authorised signatory's registered mobile and email. The notified modes also include an Aadhaar-based code and one "
                     "generated through a net-banking login (Notification 6/2017-Central Tax as amended by 11/2017, under Rule 26(1))"},
            # GSTN's GSTR-3B manual, step 25.1: PROCEED, select the certificate, SIGN (POST-A-733 (13), POST-A-728 (4)).
            {"key": "dsc", "label": "File with DSC", "otp": False,
             "note": "Select the signatory's registered digital signature "
                     "certificate and sign; the portal asks for nothing more "
                     "(GSTN's GSTR-3B manual)"},
        ]),
        common.otp_stage(
            "An OTP would now be sent to the authorised signatory's mobile "
            "and email as registered on the GST portal.",
            f"The code is entered on gst.gov.in, never here. {PRODUCT_NAME}"
            " has no field that takes an OTP and will not have one when"
            " filing is real — a box in your practice software that"
            " accepts a portal credential is a credential-capture"
            " surface whatever it is labelled.",
        ),
        common.transmit_stage([
            {"key": "validate", "label": "Validating return against the GSTN schema"},
            {"key": "authenticate", "label": "Authenticating with the GST portal"},
            {"key": "upload", "label": "Uploading return payload"},
            {"key": "process", "label": "Awaiting GSTN processing"},
            {"key": "acknowledge", "label": "Receiving acknowledgement"},
        ]),
        common.result_stage(
            "GSTN",
            "Application Reference Number (ARN)",
            common.specimen_gstn_arn(gstin, period, return_id),
            # The manual: "The success message is displayed" and "The status of Form GSTR-3B is changed to Filed"; the ledgers are
            # debited at MAKE PAYMENT/POST CREDIT TO LEDGER, before filing. "This ARN would arrive by SMS and email" was in no source
            # read (POST-A-733 (11)).
            f"GSTR-3B for {period} — on the real portal a success message is "
            "displayed and the return's status changes to Filed; the "
            "electronic cash and credit ledgers were debited at the payment "
            "step before it (GSTN's GSTR-3B manual).",
            [
                "Nothing was filed. No tax was paid and no ledger moved.",
                "To file for real: pay any cash balance by challan (PMT-06), "
                "then file and sign GSTR-3B on gst.gov.in, and record the real "
                "ARN against this return here — that is what writes the filing "
                "record the period lock reads.",
            ],
        ),
    ]


def build(db, firm_id: str, client_id: str, ref: dict) -> dict:
    """ref: {"return_id": <gstr3b_returns.id>} — see the module docstring.

    Read-only: one select, no writes of any kind. Every figure below is an
    integer paise value read straight off the saved return.
    """
    return_id = str(ref.get("return_id") or "")
    if not return_id:
        raise ValueError("gstr3b demo needs ref.return_id")

    rows = (db.table("gstr3b_returns").select("*")
            .eq("id", return_id).eq("firm_id", firm_id)
            .eq("client_id", client_id).limit(1).execute().data) or []
    if not rows:
        raise ValueError("GSTR-3B return not found")
    rec = rows[0]

    # The same gate the screen applies, and for the same reason: filing starts
    # from an approved return. A submitted one already carries its real ARN and
    # the filing record the period lock reads, so walking it through a
    # ceremony that ends in a specimen ARN would be actively confusing.
    status = str(rec.get("status") or "")
    if status == "submitted":
        raise ValueError(
            "This GSTR-3B is already recorded as filed, with its real ARN — "
            "there is nothing left to walk through.")
    if status != "ca_approved":
        raise ValueError(
            f"This GSTR-3B is still '{status or 'unsaved'}'. The walk-through "
            "starts where filing does — from a CA-approved return.")

    period = str(rec.get("period") or "")
    gstin = str(rec.get("gstin") or "")

    # summary_json is what gst_return_service.gstr3b_from_books called
    # `working`: the return's table-by-table figures in paise. A return created
    # by hand from the + New GSTR-3B form has none, which costs the tables
    # their per-head detail and nothing else.
    working = rec.get("summary_json") or {}
    outward = working.get("outward") or {}
    rcm = working.get("rcm_inward") or {}
    itc = working.get("itc") or {}
    reversal = working.get("itc_reversal") or {}
    permanent = reversal.get("permanent_paise") or {}
    reclaimable = reversal.get("reclaimable_paise") or {}
    net_payable = working.get("net_payable") or {}
    utilisation = working.get("itc_utilisation") or {}

    liability = int(rec.get("tax_liability_paise") or 0)
    itc_claimed = int(rec.get("itc_claimed_paise") or 0)
    net_tax = int(rec.get("net_tax_paise") or 0)
    carried_forward = _p(utilisation, "carried_forward_paise")

    due = _due_date(client_id, firm_id, period)
    window_closes = _correction_window(period, client_id, firm_id)

    # ── Stage 1: the saved return, as the portal shows it ────────────────────
    note = ("On the portal this is the saved return, after Prepare Online and "
            "Save, with a Preview Draft PDF beside it.")
    if not working:
        note += (" This return was saved without its table-by-table working, "
                 "so the per-head tables that follow are nil — the header "
                 "figures above are all it carries, and nothing is invented "
                 "to fill the gap.")

    figures = [
        {"label": "Tax liability (Table 3.1)", "paise": liability},
        # 4(C), not 4(A) — see the module docstring. This is what the return
        # claims, and what Table 6.1 below is allowed to spend.
        {"label": "ITC claimed (Table 4(C))", "paise": itc_claimed},
        {"label": "Net tax payable in cash (Table 6)", "paise": net_tax},
        {"label": "Credit carried forward", "paise": carried_forward},
    ]
    if due:
        figures.append({"label": "Due date (CGST Act §39)", "text": due})

    stages = [
        common.summary_stage(
            f"GSTR-3B · {period}", note, figures, cta="Proceed"),
    ]

    # ── Stage 2: Table 3.1 ───────────────────────────────────────────────────
    # Rows (a)–(e) of the form. (e) used to be absent here, with a comment
    # saying non-GST outward supplies were "not tracked upstream" — true when
    # written, and false since GST-06 gave `gstr3b_computer` the accumulator
    # it had been missing. It is a real figure now, so the walk-through shows
    # it: a demo that omits a line the live return carries teaches the wrong
    # form.
    #
    # A dash means "this line carries no figure of that kind": exempt supplies
    # bear no output tax, and a zero-rated one bears IGST or none.
    dash = {"text": "—"}
    zero_rated_igst = {"paise": _p(outward, "zero_rated_igst_paise")} if _p(outward, "zero_rated_igst_paise") else dash
    stages.append(_table_3_1_stage(dash=dash, outward=outward, rcm=rcm, zero_rated_igst=zero_rated_igst))

    stages.extend(_operator_stage(working))

    # ── Stage 3: IMS, which is where Table 4 actually comes from ─────────────
    #
    # The step a recipient's month now turns on, and the one a walk-through
    # that starts at "the saved return" silently skips: open IMS before Table 4,
    # because what is done there shapes GSTR-2B, which auto-populates 4(A).
    #
    # EVERY MECHANIC IS GSTN'S OWN FAQ, CITED BY QUESTION (POST-A-598). The IMS
    # FAQs on GSTN's tutorial site were read on 8-12-2026 and are stored in
    # docs/compliance/sources/gstn-faqs/ims-faqs.txt; each sentence below that
    # says what IMS or GSTR-2B does names the question it comes from, and
    # tests/test_filing_demo_gstr3b.py checks every cited question exists and
    # says it. The Pending window from the October 2025 tax period is GSTN
    # advisory 624 of 23-09-2025, stored in docs/compliance/sources/
    # gstn-advisories/ since 16-12-2026, and is stated as the advisory states
    # it, in place of FAQ 11's list (POST-A-733 (12)).
    #
    # The trade press says "IMS became mandatory on 01-10-2025" and that "from
    # 01-04-2026 silence is deemed REJECTION". The FAQs say no action is deemed
    # ACCEPTED (Q10, Q14) and nothing makes IMS compulsory, so neither claim is
    # repeated, and the stage teaches what a CA must DO.
    stages.append(_ims_stage())

    # ── Stage 4: Table 4 ─────────────────────────────────────────────────────
    # The layout Notification 14/2022 with Circular 170/02/2022-GST put on the
    # portal from 01-09-2022. 4(C) is the FOOTER because it is the total line
    # the rows above add up to, and because it is the only figure Table 6.1 is
    # allowed to spend.
    stages.append(_table_4_stage(itc=itc, permanent=permanent, reclaimable=reclaimable))

    # ── Stage 5: Table 5.1 ───────────────────────────────────────────────────
    # Nil in this walk-through, and said so plainly. Both turn on the day the return is filed, which a walk-through does not have;
    # Compute from Books takes that day and works both out (`domain/gst/late_filing`). It used to say the product computed neither,
    # which stopped being true when it did (POST-A-599).
    interest_note = ("Both turn on the day the return is filed, which this walk-through does not ask, so both show nil here. Compute from "
                     "Books works them out for a date you give it, and the portal's own figures govern. Both are payable in CASH: "
                     "§49(4) lets the credit ledger pay output tax only, and "
                     "interest and fee are neither. On the portal, RE-COMPUTE INTEREST works the interest out again on the latest figures, as "
                     "often as it is clicked, and the figure it gives is then entered and saved (GSTN's GSTR-3B manual, step 12.2).")
    fee_from = _due_date(client_id, firm_id, period, clock="late_fee") if due else ""
    if fee_from:
        interest_note += (f" Late fee runs from this return's due date, {day_text(fee_from)}." if fee_from == due else
                          f" The due date was extended to {day_text(due)}, but the notification does not say it moves the late fee, "
                          f"so the late fee runs from {day_text(fee_from)}.")
    stages.append(common.table_stage(
        "Table 5.1 — Interest and late fee",
        interest_note,
        ["", "In this return", "Who fills it on the portal"],
        [
            # GSTN's GSTR-3B manual, step 12: interest is computed and auto-populated by the portal from the tax-period-wise breakup
            # and "can be edited by the taxpayer", a reduction beyond the allowed limit disabling CONFIRM; late fee is "auto calculated
            # by the system based on the date of filing and the due date". "Not editable" was in no source read (POST-A-733 (7), (8)).
            [{"text": "Interest (CGST Act §50)"}, {"paise": 0},
             {"text": "Computed and filled in by the portal; the taxpayer "
                      "may change it, and a reduction beyond the limit the "
                      "portal allows is refused (GSTN's GSTR-3B manual)"}],
            [{"text": "Late fee (CGST Act §47)"}, {"paise": 0},
             {"text": "Computed by the portal from the due date and the date "
                      "of filing (GSTN's GSTR-3B manual)"}],
        ],
    ))

    pay_rows, total_cash, total_credit, total_itc_paid, total_liability = _payment_rows(itc=itc, net_payable=net_payable, outward=outward, rec=rec)

    payment_note = (
        "The portal's PROCEED TO PAYMENT screen. The credit set off here is "
        "Table 4(C) — what is left AFTER the 4(B) reversals — and never 4(A), "
        "PLUS whatever the electronic credit ledger already held when the "
        "period opened (credit an earlier return left unspent is still in the "
        "ledger and pays output tax before any cash is due): "
        "CGST Act §49(4) permits payment only out of credit available in the "
        "electronic credit ledger, and credit reversed in this same return is "
        "not available. Cross-utilisation: §49(5)(a) requires IGST credit to "
        "be used against IGST first, and Rule 88A (inserted by Notification "
        "16/2019-Central Tax of 29-03-2019) then allows the "
        "balance against CGST and SGST \"in any order\". The portal fills in "
        "the credit to be used with the use it computes under these rules, "
        "and the taxpayer may change it (GSTN's GSTR-3B manual). Its offset "
        "can be used once for a tax period and never in part: the whole "
        "liability is offered for set-off at once. "
        "The split shown here is the one the saved working computed "
        "(domain/gst/gstr3b_computer.py), not a rule this walk-through "
        "re-derives; on the portal the taxpayer may choose a different "
        "permissible split and the cash column will change. Anything in the "
        "cash column is paid "
        "by challan (PMT-06) before the return can be filed. The "
        "reverse-charge tax in 3.1(d) is its own row and is paid in cash "
        "whatever credit is available: §49(4) permits the credit ledger to "
        "pay only \"output tax\", and §2(82) defines that as EXCLUDING \"tax "
        "payable by him on reverse charge basis\" — which is why its credit "
        "columns are dashes rather than zeroes.")
    stages.append(common.table_stage(
        "Table 6.1 — Payment of tax",
        payment_note,
        ["Head", "Liability (3.1(a))", "Credit available (opening + 4C)",
         "Paid through ITC", "Paid in cash"],
        pay_rows,
        footer=[{"text": "Total"}, {"paise": total_liability},
                {"paise": total_credit}, {"paise": total_itc_paid},
                {"paise": total_cash}],
        cta="Proceed to file",
    ))

    # ── The moment of no return, then the ceremony ───────────────────────────
    freeze = ("Once filed, GSTR-3B for this period cannot be revised. A "
              "correction is declared in a later period's return (CGST Act "
              "§39(9))")
    if window_closes:
        freeze += (f", and only while the correction window is open — "
                   f"{day_text(window_closes)}, or the date GSTR-9 for that year is "
                   "furnished, whichever is EARLIER. Filing the annual return "
                   "early shuts this window early.")
    else:
        freeze += ", and only while the correction window is open."
    freeze += common.THREE_YEAR_BAR

    # (9) GSTN's GSTR-3B manual, step 24 and part B: where the TAX LIABILITY BREAKUP, AS APPLICABLE table has auto-populated values
    # its values (system-computed or changed) are SAVED before the verification checkbox and Proceed to File are enabled; where it
    # has none, opening it is not mandatory. A walk-through that went from payment straight to the declaration skipped a step the
    # portal will not let a CA skip (POST-A-733 (9)).
    stages.append(common.table_stage(
        "Tax liability breakup, as applicable",
        "After payment, and before the declaration. The portal's TAX "
        "LIABILITY BREAKUP, AS APPLICABLE table splits this return's tax by "
        "the tax period it belongs to, and the portal computes interest on "
        "the positive figures in it (GSTN's GSTR-3B manual, step 24).",
        ["When the breakup table", "What the portal asks"],
        [
            [{"text": "has auto-populated values"},
             {"text": "Save the breakup, as computed or as changed; until it "
                      "is saved the declaration checkbox and Proceed to File "
                      "stay disabled. Only positive figures may be entered "
                      "for an earlier period."}],
            [{"text": "has none"},
             {"text": "Proceed to File directly; opening the breakup is not "
                      "required."}],
        ],
    ))

    stages += _the_last_stages(freeze=freeze, gstin=gstin, period=period, return_id=return_id)

    return common.envelope(
        "gstr3b",
        "File GSTR-3B",
        f"{gstin} · {period}",
        return_id,
        {
            "how": "Filed on gst.gov.in with the taxpayer's DSC or EVC, after "
                   "the cash portion of the liability is paid by challan "
                   "(PMT-06). As far as has been confirmed, software reaches "
                   "GSTN's return APIs through a GST Suvidha Provider (GSP), "
                   "which the portal lists; whether any other route exists is "
                   "still being confirmed.",
            "software_permitted": False,
            "note": "Software filing needs an arrangement with a GSP: GSP "
                    "empanelment closed with its fifth batch on 25-07-2024, "
                    "so a new provider's route is a contract under one "
                    "(gstn.org.in, read 16-12-2026) — a commercial and "
                    "compliance step, not a coding one. Until then, "
                    f"{PRODUCT_NAME} prepares and the CA files.",
        },
        # What changes when this is real. Two things stay put and it is worth
        # being explicit about both, because a CA reading a roadmap assumes
        # "filing from the software" means the software does everything: the
        # CASH leg is still a challan the taxpayer pays from their own bank,
        # and the SIGNATURE is still the taxpayer's on the portal.
        "One arrangement changes this screen: access to GSTN's return APIs, "
        "which as far as has been confirmed is reached through a GST Suvidha "
        "Provider (GSP). On the day it is in place these same stages stay "
        f"and the last one stops being a specimen: {PRODUCT_NAME} files the "
        "return and records the real ARN itself. Two steps do NOT move. The "
        "cash in Table 6.1 is still paid by the taxpayer's own challan "
        "(PMT-06) before the return can be filed, and the return is still "
        "signed by the taxpayer's DSC or EVC on gst.gov.in — this app will "
        "not hold either. So the day that access arrives, the CA stops re-keying "
        "figures into the portal and keeps doing exactly the two things that "
        "are theirs to do.",
        stages,
    )
