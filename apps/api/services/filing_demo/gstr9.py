"""GSTR-9 annual return filing demo — the year-end walk-through.

THE REAL CHANNEL THIS MIMICS
    gst.gov.in → Returns Dashboard → Annual Return → select FY → FORM GSTR-9
    (CGST Act §44 with Rule 80(1)) → tables auto-populated from the year's
    filed GSTR-1 and GSTR-3B → Compute Liabilities → preview → the
    verification declaration and the authorised signatory → FILE GSTR-9 →
    FILE WITH DSC / FILE WITH EVC → select the certificate and SIGN, or the
    OTP sent to the signatory's registered mobile and email → the success
    message and the ARN (GSTN's GSTR-9 manual and FAQs, stored in
    docs/compliance/sources/gstn-faqs/). The portal opens GSTR-9 only after
    EVERY GSTR-1 and GSTR-3B of the FY is filed, and once filed GSTR-9 cannot
    be revised.

    The moment this demo exists to teach: furnishing the annual return CLOSES
    the §37(3)/§39(9)/§16(4) correction window for that FY EARLY. The window
    ends at the EARLIER of 30 November following the FY or the date GSTR-9 is
    furnished — services/compliance_engine.py::correction_window_closes is
    the authority. A CA who files GSTR-9 in July has shut the door on the
    year's corrections four months ahead of the statutory outer limit, so the
    warning stage runs every time, not only when something is missing.

    Software may not transmit this today. As far as has been confirmed,
    software reaches GSTN's return APIs through a GST Suvidha Provider (the
    filing access table, docs/compliance/09); whether any other route exists
    is the GST route research, so real_channel hedges it (POST-A-733 (14)).

ref: {"return_id": <gstr1_returns.id of the GSTR-9 draft>}. GSTR-9 drafts
live in the gstr1_returns store with return_type='gstr9' and
period='FY<financial_year>' (migration 053). They only ever hold status
'draft' — there is no GSTR-9 status endpoint — so the demo is gated on the
row existing, not on a status.
"""
from __future__ import annotations
from typing import Any
from core.brand import PRODUCT_NAME

from domain.compliance import dates_in_force
from services.compliance_engine import november_30_cutoff
from services.filing_demo import common
from domain.money_sentence import rupee_text
from services.gst_return_service import (
    gstr9_fy_periods,
    gstr9_summary_from_returns,
)


#: The dashboard's tiles in the order the manual lists them (part C, steps 14.1 to 14.12), with the draft's row that totals each.
_TILES = (
    ("4", "Advances, inward and outward supplies on which tax is payable", "4N"),
    ("5", "Outward supplies on which tax is not payable", "5N"),
    ("6", "ITC availed", "6O"),
    ("7", "ITC reversed and ineligible ITC", "7I"),
    ("8", "Other ITC related information", "8B"),
    ("9", "Tax paid as declared in returns filed", "9a"),
    ("10, 11, 12 and 13", "Transactions declared in the next year's returns", "next year"),
    ("14", "Differential tax paid on tables 10 and 11", "14 (payable)"),
    ("15", "Demands and refunds", "15"),
    ("16", "Supplies from composition taxpayers, deemed supply and goods sent on approval", "16A"),
    ("17", "HSN wise summary of outward supplies", "hsn"),
    ("18", "HSN wise summary of inward supplies", "hsn_inward"),
)
#: Two tiles total a value, not a tax: 5N is the form's total turnover (4N + 5M - 4G) and 9a is one figure.
_BY_VALUE = ("5N", "9a", "16A")


def _tile_figure(payload: dict, row_code: str) -> dict:
    """The draft's own total for a tile, or words where the draft holds none. A saved draft without its tables holds none of them."""
    tables = (payload or {}).get("tables") or {}
    if row_code == "15":
        stated = [r for r in tables.get("15") or [] if not r.get("note")]
        return {"text": f"{len(stated)} of 7 rows stated" if stated else "Left out, or not stated"}
    if row_code in ("hsn", "hsn_inward"):
        rows = (payload or {}).get(row_code)
        if rows is None:
            return {"text": "Not in this saved draft"}
        return {"text": f"{len(rows)} HSN {'row' if len(rows) == 1 else 'rows'}"}
    if row_code == "next year":
        ten, eleven = (next((r for r in tables.get("10") or [] if r.get("code") == c), None) for c in ("10", "11"))
        if ten is None or eleven is None:
            return {"text": "Not in this saved draft"}
        return {"text": f"{rupee_text(int(ten.get('txval_paise') or 0))} added and {rupee_text(int(eleven.get('txval_paise') or 0))} reduced"
                        + (", and not complete" if ten.get("note") else "")}
    row = next((r for r in tables.get(row_code[:2] if row_code[:2] in ("14", "16") else row_code[0]) or [] if r.get("code") == row_code), None)
    if row is None:
        return {"text": "Not in this saved draft"}
    if row_code in _BY_VALUE:
        return {"paise": int(row.get("txval_paise") or 0)}
    return {"paise": sum(int(row.get(k) or 0) for k in ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise"))}


def _screens(rec: dict) -> list[dict]:
    """What the portal shows between the nil question and Compute Liabilities, and the offline utility's route to the same place (POST-A-630)."""
    payload = rec.get("payload_json") or {}
    total = {"4N": "tax", "6O": "tax", "7I": "tax", "8B": "tax", "5N": "total turnover, Table 4's included", "9a": "tax payable", "14 (payable)": "tax"}
    tiles = common.table_stage(
        "The dashboard, tile by tile",
        "Each tile opens a page: enter or change its figures, SAVE, and go back to the GSTR-9 dashboard (GSTN's GSTR-9 manual, part C). The portal "
        "fills the tables from the year's GSTR-1 and GSTR-3B and lets them be changed, except 6A, 8A and Table 9's cash and credit. For FY 2024-25 "
        "onwards any figure that differs from the portal's own is shown in red, before and after filing. The middle column is this draft's.",
        ["Tile", "In this draft", "What it is"],
        [[{"text": number}, _tile_figure(payload, code),
          {"text": f"{name} ({total[code]}, row {code})" if code in total else name}] for number, name, code in _TILES],
    )
    return [
        common.table_stage(
            "Download first: what the portal has worked out",
            "Before any tile is opened, the dashboard offers the year's figures as files (GSTN's GSTR-9 manual, part B).",
            ["Download", "Why it is wanted"],
            [
                [{"text": "GSTR-9 system computed summary (PDF)"}, {"text": "The figures the portal will put in the tables"}],
                [{"text": "GSTR-1/1A/IFF summary (PDF)"}, {"text": "The year's outward supplies as filed"}],
                [{"text": "GSTR-3B summary (PDF)"}, {"text": "The year's tax and credit as filed"}],
                [{"text": "Table 8A document details (Excel)"},
                 {"text": "Each supplier document behind 8A: from GSTR-2B for FY 2023-24 onwards, from GSTR-2A before it"}],
                [{"text": "Table 12 HSN details (Excel)"}, {"text": "Offered for FY 2024-25 onwards, laid out for Table 17"}],
            ],
        ),
        tiles,
        common.table_stage(
            "Or prepare it offline, in GSTN's utility",
            "The same tables are sheets of GSTN's GSTR-9 offline utility (version 2.2, read from its own macros), and the file it makes is uploaded on the "
            "portal. A return with more than 500 rows in Table 17 or 18 can only be seen or changed there (the manual).",
            ["Step", "In the utility"],
            [
                [{"text": "Home"}, {"text": "The GSTIN and the financial year; no other sheet can be validated while either is blank."}],
                [{"text": "Open downloaded GSTR-9 Json file"},
                 {"text": "Brings in the file downloaded from the portal; the sheets for 6, 8 and 9 refuse to validate without it."}],
                [{"text": "Each sheet"}, {"text": "Validated one at a time; an error is marked in red with its reason, and one left anywhere stops the file."}],
                [{"text": "Generate the JSON"},
                 {"text": "Asks for a confirmation where central and State tax differ, then writes the file to upload on the portal."}],
            ],
        ),
    ]


def _the_stages_with_the_figures(*, due_text: str, fy: str, month_rows: list[list[dict[str, Any]]], summary: dict, totals: Any) -> list[dict]:
    """What the year adds up to: the summary, the twelve months, the outward supplies and the credit."""
    return [
        common.summary_stage(
            f"GSTR-9 · FY {fy}",
            # CGST Act §44 (due date; gstr9_due_date above) and §47(2) (late
            # fee). The first proviso to §44(1) lets the Commissioner exempt a
            # class of taxpayers: Notification 15/2025-Central Tax (read
            # 12-12-2026, POST-A-630) exempts an aggregate turnover up to ₹2
            # crore "for the financial year 2024-25 onwards", so the exemption
            # now stands rather than being renewed year by year.
            f"Annual return under CGST Act §44, due {due_text}. A registered "
            "person whose aggregate turnover is up to ₹2 crore is exempt from "
            "filing it from FY 2024-25 onwards (Notification 15/2025-Central "
            "Tax, under the first proviso to §44(1)); filed late it attracts a "
            "late fee under §47(2). On the portal these figures are "
            "auto-populated from the year's FILED GSTR-1 returns.",
            [
                {"label": "Taxable value (filed GSTR-1)",
                 "paise": totals["taxable_paise"]},
                {"label": "IGST", "paise": totals["igst_paise"]},
                {"label": "CGST", "paise": totals["cgst_paise"]},
                {"label": "SGST", "paise": totals["sgst_paise"]},
                {"label": "Cess", "paise": totals["cess_paise"]},
                {"label": "GSTR-1 filed",
                 "text": f"{summary['gstr1_filed_months']} of 12 months"},
                {"label": "GSTR-3B filed",
                 "text": f"{summary['gstr3b_filed_months']} of 12 months"},
            ],
            cta="Proceed to file",
        ),
        # WHAT THE "ANNUAL RETURN" ACTUALLY IS, WHICH IS NOT ALWAYS ONE FORM.
        # CGST Rule 80: >₹5 crore aggregate turnover must also furnish the
        # SELF-CERTIFIED reconciliation statement in FORM GSTR-9C, ALONG WITH
        # the annual return and by the same 31 December — it is no longer an
        # audit (the CA/CMA certification requirement went in 2021), but it is
        # still a second form and a CA filing for a ₹5-crore-plus client
        # expects to see it. Circular 246/03/2025-GST then attaches the §47(2)
        # late fee to the COMPLETE annual return, so a filed GSTR-9 with the
        # 9C outstanding is still late.
        #
        # THE BANDS ARE SHOWN, THE CLIENT IS NOT PLACED IN ONE. Aggregate
        # turnover under §2(6) is all-India and PAN-level and takes in exempt
        # and non-taxable supplies; the taxable value totalled from this
        # registration's GSTR-1s is a different number and cannot stand in for
        # it. Guessing the band would be the kind of confident wrong answer
        # this package refuses everywhere else.
        common.table_stage(
            "The annual return is up to two forms",
            "CGST Rule 80. GSTR-9C is a SELF-CERTIFIED reconciliation between "
            "the audited accounts and the annual return — since 2021 no "
            "longer certified by a CA or CMA, but still a second form, filed "
            "ALONG WITH GSTR-9 and by the same date. The §47(2) late fee "
            "attaches to the COMPLETE annual return (Circular "
            "246/03/2025-GST), so GSTR-9 filed on time with GSTR-9C "
            "outstanding is still a late annual return. Which band this "
            "client is in is NOT shown, and deliberately: aggregate turnover "
            "under §2(6) is PAN-level and all-India and includes exempt and "
            "non-taxable supplies, so the taxable value totalled from this "
            "registration's own GSTR-1s above is a different number and "
            "cannot decide it.",
            ["Aggregate turnover in the FY", "GSTR-9", "GSTR-9C"],
            [
                [{"text": "Up to ₹2 crore"},
                 {"text": "Exempt from FY 2024-25 onwards (Notification "
                          "15/2025-Central Tax, first proviso to §44(1))"},
                 {"text": "Not required"}],
                [{"text": "Over ₹2 crore, up to ₹5 crore"},
                 {"text": "Mandatory"}, {"text": "Not required"}],
                [{"text": "Over ₹5 crore"},
                 {"text": "Mandatory"},
                 {"text": "Mandatory, self-certified, filed with GSTR-9"}],
            ],
        ),
        common.table_stage(
            "Month-wise filing status",
            # Rule 80(1) CGST Rules with FORM GSTR-9's instructions: the
            # annual return can be filed only after all the FY's GSTR-1 and
            # GSTR-3B are filed. This table is the portal's checklist.
            "The portal opens GSTR-9 only after every GSTR-1 and GSTR-3B of "
            "the financial year is filed.",
            ["Month", "GSTR-1", "GSTR-3B"], month_rows,
        ),
        # (17) GSTN's GSTR-9 manual, step 9: the portal asks first whether a NIL annual return is to be filed, and lists when one
        # may be (POST-A-733 (17)). The option is pre-filled No where GSTR-1 and GSTR-3B data are auto-populated.
        common.table_stage(
            "The portal's first question: a nil annual return?",
            "Before any table, the portal asks whether a nil annual return "
            "is to be filed for the year (GSTN's GSTR-9 manual, step 9). It "
            "is pre-filled No where the year's GSTR-1 and GSTR-3B "
            "figures are auto-populated. A nil return, answered Yes, goes "
            "straight to Compute Liabilities and filing. The manual allows "
            "it only where, in the year, the taxpayer has:",
            ["Condition", ""],
            [
                [{"text": "made no outward supply"}, {"text": "and"}],
                [{"text": "received no goods or services"}, {"text": "and"}],
                [{"text": "no other liability to report"}, {"text": "and"}],
                [{"text": "claimed no credit"}, {"text": "and"}],
                [{"text": "claimed no refund"}, {"text": "and"}],
                [{"text": "received no order creating a demand"}, {"text": "and no late fee is due"}],
            ],
        ),
    ]


def _the_last_stages(*, due_text: str, fy: str, gstin: Any | str, outer_text: str, period: str, return_id: str) -> list[dict]:
    """What follows the figures: the warning, the declaration, the two ways to sign, and what the portal answers."""
    return [
        # THE warning. CGST Act §37(3), §39(9) and §16(4), each amended by
        # the Finance Act 2022 to "30 November following the end of the
        # financial year ... or the furnishing of the relevant annual return,
        # whichever is earlier". compliance_engine.correction_window_closes()
        # is the authority for the earlier-of rule; november_30_cutoff() above
        # supplies only the statutory outer limit quoted in the text.
        common.warning_stage(
            f"Filing GSTR-9 closes the books on FY {fy} early. Corrections "
            "to the year's GSTR-1 and GSTR-3B and any input tax credit still "
            f"to be taken (CGST Act §37(3), §39(9), §16(4)) are available "
            f"only until {outer_text} OR the date this annual return is "
            "furnished, whichever is EARLIER. File GSTR-9 in July and the "
            "correction window shuts in July — months ahead of the statutory "
            "outer limit. GSTR-9 itself, once filed, cannot be revised."
            + common.THREE_YEAR_BAR,
        ),
        common.declaration_stage(
            # FORM GSTR-9's verification — the form's own wording, verbatim,
            # including its anti-profiteering rider (§171 is why it is there).
            "I hereby solemnly affirm and declare that the information given "
            "herein above is true and correct to the best of my knowledge "
            "and belief and nothing has been concealed there from and in "
            "case of any reduction in output tax liability the benefit "
            "thereof has been/will be passed on to the recipient of supply.",
            "Authorised signatory",
            ["Authorised signatory on the GST registration"],
            f"This is the taxpayer's signatory, not the firm's. {PRODUCT_NAME} "
            "prepares the annual return; the taxpayer signs it — which is "
            "why filing can never be a single button on this side.",
        ),
        common.signature_stage([
            {"key": "evc", "label": "File with EVC", "otp": True,
             "note": "OTP to the authorised signatory's registered mobile "
                     "and email"},
            # GSTN's GSTR-9 manual, step 28.1: select the certificate and SIGN (POST-A-733, POST-A-728 (4)).
            {"key": "dsc", "label": "File with DSC", "otp": False,
             "note": "Select the signatory's registered digital signature "
                     "certificate and sign; the portal asks for nothing more "
                     "(GSTN's GSTR-9 manual)"},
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
            {"key": "compute", "label": "Computing liabilities"},
            {"key": "authenticate", "label": "Authenticating with the GST portal"},
            {"key": "file", "label": "Filing annual return"},
            {"key": "acknowledge", "label": "Receiving acknowledgement"},
        ]),
        common.result_stage(
            "GSTN",
            "Application Reference Number (ARN)",
            common.specimen_gstn_arn(gstin, period, return_id),
            # The manual, step 29 and after: the success message and the ARN are displayed, the status changes to Filed, and "an SMS
            # and an email is sent to the taxpayer"; it does not say they carry the ARN (POST-A-733 (16)).
            f"GSTR-9 for FY {fy} — on the real portal a success message and "
            "the ARN are displayed, the return's status changes to Filed, and "
            "an SMS and an email are sent to the taxpayer's registered mobile "
            "and email (GSTN's GSTR-9 manual).",
            [
                "Nothing was filed. The §37(3)/§39(9) correction window for "
                f"FY {fy} is untouched and still runs to its statutory limit.",
                "To file for real: the authorised signatory files FORM GSTR-9 "
                f"on gst.gov.in with DSC or EVC, by {due_text}.",
            ],
        ),
    ]


def build(db, firm_id: str, client_id: str, ref: dict) -> dict:
    """ref: {"return_id": <gstr1_returns.id>} — the saved GSTR-9 draft the CA
    is walking through. Read-only: three header selects (the draft plus at
    most 24 monthly return headers), no writes of any kind."""
    return_id = str(ref.get("return_id") or "")
    if not return_id:
        raise ValueError("gstr9 demo needs ref.return_id")

    rows = (db.table("gstr1_returns").select("*")
            .eq("id", return_id).eq("firm_id", firm_id)
            .eq("client_id", client_id).limit(1).execute().data) or []
    if not rows:
        raise ValueError("GSTR-9 return not found")
    rec = rows[0]
    # The gstr1_returns store also holds monthly GSTR-1 rows (whose stored or
    # defaulted return_type is 'gstr1') — walking one of those through an
    # ANNUAL return ceremony would teach the wrong filing.
    if (rec.get("return_type") or "gstr1") != "gstr9":
        raise ValueError("That return is not a GSTR-9 annual return.")

    # save_gstr9 writes financial_year and period='FY<fy>' together; an older
    # row missing the column still names its FY in the period string.
    fy = str(rec.get("financial_year") or "").strip()
    period = str(rec.get("period") or "")
    if not fy and period.startswith("FY"):
        fy = period[2:]
    fy_periods = gstr9_fy_periods(fy)  # raises a plain sentence on a bad FY
    fy_end_year = int(fy.split("-")[0]) + 1  # FY 2025-26 ends 31 Mar 2026

    gstin = rec.get("gstin") or ""

    # The year's monthly return HEADERS — at most 12 + 12 rows, proportional
    # to the answer (a 12-row month table), never per-line transaction data.
    # The gstr9 draft row itself cannot collide with this select: its period
    # is 'FY2025-26', never one of the twelve MMYYYY strings.
    g1_rows = (db.table("gstr1_returns")
               .select("period,status,return_type,total_taxable_paise,"
                       "total_igst_paise,total_cgst_paise,total_sgst_paise,"
                       "total_cess_paise")
               .eq("firm_id", firm_id).eq("client_id", client_id)
               .in_("period", fy_periods).execute().data) or []
    g3b_rows = (db.table("gstr3b_returns").select("period,status")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .in_("period", fy_periods).execute().data) or []

    summary = gstr9_summary_from_returns(fy, g1_rows, g3b_rows)
    totals = summary["totals"]

    # CGST Act §44: annual return due 31 December following the FY —
    # services/compliance_engine.py::gstr9_due_date is the rule; the date shown
    # is the one in force, a recorded extension included (POST-A-624).
    due = dates_in_force.gstr9(fy_end_year)
    due_text = f"{due.day} {due.strftime('%B')} {due.year}"
    # §37(3)/§39(9)/§16(4) statutory outer limit — the demo quotes it from
    # compliance_engine.november_30_cutoff and states the earlier-of rule that
    # correction_window_closes() applies, rather than hardcoding a date.
    outer = november_30_cutoff(fy_end_year)
    outer_text = f"{outer.day} {outer.strftime('%B')} {outer.year}"

    def _status_text(status) -> str:
        if status == "submitted":
            return "Filed"
        return str(status) if status else "Not filed"

    month_rows = [
        [{"text": m["label"]},
         {"text": _status_text(m["gstr1_status"])},
         {"text": _status_text(m["gstr3b_status"])}]
        for m in summary["months"]
    ]

    stages = _the_stages_with_the_figures(due_text=due_text, fy=fy, month_rows=month_rows, summary=summary, totals=totals)

    missing_g1 = summary["missing_gstr1"]
    missing_g3b = summary["missing_gstr3b"]
    if missing_g1 or missing_g3b:
        parts = []
        if missing_g1:
            parts.append("GSTR-1 for " + ", ".join(missing_g1))
        if missing_g3b:
            parts.append("GSTR-3B for " + ", ".join(missing_g3b))
        stages.append(common.warning_stage(
            # Rule 80(1) precondition again — shown, not refused: the demo
            # teaches what the portal would block, so it walks on where the
            # real portal would stop.
            f"The portal would not open GSTR-9 for FY {fy} yet — still to be "
            f"filed: {'; '.join(parts)}. The real portal stops here until "
            "every monthly return of the year is filed. This demo continues "
            "so the rest of the ceremony can be shown.",
        ))

    stages += _screens(rec)

    # (15) GSTN's GSTR-9 manual, parts E to G and step 25, and FAQs 36 and 37: Compute Liabilities works out any late fee; FILE
    # GSTR-9 is enabled only once no additional cash is needed for the late fee, the Preview Draft GSTR-9 PDF has been opened and
    # the declaration and signatory are chosen; a late return cannot be filed without paying the late fee; and any further tax the
    # return shows is paid AFTER filing through DRC-03, from the electronic cash ledger only (POST-A-733 (15)).
    stages.append(common.table_stage(
        "Compute liabilities, pay any late fee, preview",
        "What the portal asks before FILE GSTR-9 is enabled, and what "
        "happens to any tax the return shows (GSTN's GSTR-9 manual and "
        "FAQs).",
        ["Step", "On the portal"],
        [
            [{"text": "Compute Liabilities"},
             {"text": "Works out any late fee for filing after the due date; "
                      "the late fee tile then opens."}],
            [{"text": "Late fee"},
             {"text": "Paid in cash before filing: a late GSTR-9 cannot be "
                      "filed without it (FAQ 36), and FILE GSTR-9 stays "
                      "disabled while additional cash is needed for it."}],
            [{"text": "Preview Draft GSTR-9 (PDF)"},
             {"text": "Must be opened before FILE GSTR-9 is enabled (manual "
                      "step 25)."}],
            [{"text": "Any further tax the return shows"},
             {"text": "Paid after filing, through Form DRC-03, from the "
                      "electronic cash ledger only; the portal offers the "
                      "link once the return is filed (FAQ 37)."}],
        ],
    ))

    stages += _the_last_stages(due_text=due_text, fy=fy, gstin=gstin, outer_text=outer_text, period=period, return_id=return_id)

    return common.envelope(
        "gstr9",
        "File GSTR-9",
        f"{gstin} · FY {fy}",
        return_id,
        {
            "how": "Filed on gst.gov.in with the taxpayer's DSC or EVC. "
                   "As far as has been confirmed, software reaches GSTN's "
                   "return APIs through a GST Suvidha Provider (GSP), which "
                   "the portal lists; whether any other route exists is "
                   "still being confirmed.",
            "software_permitted": False,
            "note": "Software filing needs an arrangement with a GSP: GSP "
                    "empanelment closed with its fifth batch on 25-07-2024, "
                    "so a new provider's route is a contract under one "
                    "(gstn.org.in, read 16-12-2026) — a commercial and "
                    "compliance step, not a coding one. Until then, "
                    f"{PRODUCT_NAME} prepares and the CA files on the portal.",
        },
        # What changes when this is real — and the honest half is that GSTR-9
        # is the LEAST changed by it. The work in an annual return is the
        # reconciliation, not the upload, and no registration shortens that.
        # "GSTR-9 is one upload a year, so the saving is a few minutes" was an estimate no source supports, and "what a GSP would
        # change" rested on the same unconfirmed route; both went (POST-A-733 (18), (14)).
        "One arrangement changes this screen: access to GSTN's return APIs, "
        "which as far as has been confirmed is reached through a GST Suvidha "
        "Provider (GSP). It would not change where the work is: in an annual "
        "return that is the reconciliation that comes before the upload. "
        "The declaration and the DSC or EVC stay the taxpayer's, on "
        "gst.gov.in.",
        stages,
    )
