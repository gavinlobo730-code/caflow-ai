"""ITR filing demo — the e-filing portal walk-through.

THE REAL CHANNEL THIS MIMICS
    incometax.gov.in → the prepared return's computation summary → the §140
    verification declaration and the signatory's capacity → e-Verify with
    Aadhaar OTP or EVC, or sign with DSC, in the manner Rule 12(3) allows the
    taxpayer → transmission → the e-filing acknowledgement number and the
    ITR-V. The portal's menu path and the acknowledgement number's length are
    in no source read, so neither is stated (POST-A-733 (22)).

    ITR is the ONE filing in this package that software genuinely CAN
    transmit in India today: an e-Return Intermediary (ERI) registered with
    the Income Tax Department files on the taxpayer's behalf through the
    department's ERI APIs (the e-filing portal's ERI API specification v1.1,
    stored in docs/compliance/sources/income-tax/). real_channel says so —
    software_permitted is True
    here and nowhere else. PracticeSync is not yet a registered ERI, which is
    exactly why this is a demo.

    Verification (IT Act §140): the return is verified by the taxpayer —
    self, karta for an HUF, managing director for a company, partner for a
    firm, or an authorised signatory — never by the CA's firm. E-verification,
    or the signed ITR-V received at CPC Bengaluru, is due within 30
    days of transmission; verified later, the date of verification is the date
    the return is furnished and all the consequences of late filing follow;
    never verified, it is treated as invalid (CBDT Notifications 05/2022
    and 02/2024). The warning stage carries the clock.

THE RETURN FILE, AND THE STAGE THAT EXISTS TO SHOW WHAT IS MISSING
    Most Indian CAs do not fill an ITR in the browser: their software emits
    the Department's JSON and they upload it. So the honest question this
    walk-through has to answer is "could PracticeSync hand me that file?",
    and the answer is a specific no with named parts — which is more useful
    to a CA evaluating the product than any amount of ceremony.

    The stage reads the answer out of domain/income_tax/itr_json.py rather
    than restating it, so it cannot go stale the way the old copy did. That
    copy said there was "no ITR JSON generator"; the Department's schemas for
    AY 2026-27 have since been downloaded by hand and committed, and every
    field path is verified against them by tests/test_itr_schema_paths.py. Two
    things are genuinely missing and both are named:

      SW########. Every schema requires CreationInfo.SWCreatedBy and
      CreationInfo.JSONCreatedBy to match a software-provider id, and
      REJECTS a file without one whatever else it contains. The id comes from
      the Third Party Software Utility Developer registration on the e-filing
      portal: on the Department's approval it is emailed with a secret key
      (the portal's manual for that registration, stored beside the ERI
      sources) — not from ERI registration (POST-A-733 (19)).
      itr_json.software_provider_id() reads it from ITR_SOFTWARE_PROVIDER_ID
      and returns None until one is issued. A registration, not code.

      A WHOLE RETURN. ITRPayload carries the tax figures. A file the portal
      accepts also needs PersonalInfo, FilingStatus, Verification and bank
      details, and for ITR-3/5/6 the balance sheet and profit-and-loss
      schedules. Emitting the fragment would produce something that looks
      like a return and fails at upload.

ref: {"filing_id": <itr_filings.id>} — the prepared filing the CA is walking
through. The demo is gated on status == 'ready_for_filing', the last stop
before 'filed' in domain/income_tax/itr_workflow.py's state machine: a draft
has not finished review, and a filed return has nothing left to walk through.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

from domain.income_tax import itr_json, return_verification
from domain.income_tax.act_2025 import return_year
from domain.income_tax.itr_schema import LATEST_ASSESSMENT_YEAR

from domain.compliance import dates_in_force
from services.filing_demo import common


#: A return under the Income-tax Act 2025: the thirty days are two notifications under the 1961 Act's scheme, and none is held for the new Act.
_VERIFY_UNDER_THE_2025_ACT = (
    "After transmission, the return must be verified: e-verified, or signed and posted to CPC Bengaluru. This return is under the "
    "Income-tax Act 2025, and no notification giving a time to verify such a return is held, so no days are stated here. Verify it at once."
)


def _return_file_stage(itr_form: str, assessment_year: str) -> dict:
    """What PracticeSync could hand a CA to upload, and what is missing.

    Every row is READ from domain/income_tax/itr_json.py — the schema mapping
    it holds and the provider id it looks for — rather than restated here.
    That module is the authority on what would be refused and why; a
    walk-through that copies its answer goes stale the moment the answer
    changes, which is exactly what happened to the sentence this replaces.
    """
    mapping = itr_json.mapping_for(itr_form, assessment_year or LATEST_ASSESSMENT_YEAR)
    provider = itr_json.software_provider_id()

    if mapping is not None and mapping.verified and mapping.paths:
        schema_file = mapping.schema_file or "the committed schema"
        schema_state = (
            f"Held and verified — {schema_file}, {len(mapping.paths)} field "
            "paths resolved against it and re-checked by "
            "tests/test_itr_schema_paths.py on every run.")
    else:
        schema_state = (
            "Not held for this form and year. The Department publishes a new JSON "
            "schema per form per assessment year; it is downloaded by hand, "
            "not generated.")

    if provider:
        # Reachable only where a real id has been issued and configured. Say
        # it is present, never print it — it identifies the provider.
        provider_state = ("Configured. This is the one thing that used to "
                          "stop a file being produced.")
    else:
        provider_state = (
            "NOT HELD. A file whose CreationInfo does not carry one is "
            "rejected at upload whatever else it contains. It comes from the "
            "Third Party Software Utility Developer registration on the "
            "e-filing portal: once the Department approves it, the id is "
            "emailed with a secret key (the portal's manual for that "
            "registration) — a compliance step, not a coding one.")

    return common.table_stage(
        "The return file — what is ready, and what is not",
        "Most CAs file an ITR by uploading the Department's JSON rather than "
        "typing the return into the browser, so this is the honest state of "
        "that file for "
        f"{itr_form}, {return_year(assessment_year) if assessment_year else 'this year'}. It is read out of "
        "domain/income_tax/itr_json.py, which refuses to write a file rather "
        "than write a plausible one — the figures below are correct and "
        "correctly placed, and that is not the same as a return.",
        ["What the portal needs", f"State in {PRODUCT_NAME} today"],
        [
            [{"text": f"The Department's JSON schema for {itr_form}"},
             {"text": schema_state}],
            [{"text": "CreationInfo.SWCreatedBy and JSONCreatedBy "
                      "(a SW######## software-provider id)"},
             {"text": provider_state}],
            [{"text": "PersonalInfo, FilingStatus, Verification, bank details"},
             {"text": "Not in the computed payload. These are the taxpayer's "
                      "own particulars and belong to the return, not to the "
                      "computation."}],
            [{"text": "Balance sheet and profit-and-loss schedules "
                      "(ITR-3, ITR-5, ITR-6)"},
             {"text": "Not in the computed payload. The books hold them; "
                      "assembling them into the form's schedules is not "
                      "built."}],
        ],
        footer=[{"text": "So: the figures are ready to key into the "
                         f"Department's own offline utility, and {PRODUCT_NAME} "
                         "will not emit a .json that looks like a return and "
                         "fails at upload."},
                {"text": ""}],
        cta="Proceed to verification",
    )


def _figures_from_snapshot(db, firm_id: str, client_id: str, filing: dict):
    """The computation the return is filed on, via the fallback chain:
    the filing's pinned snapshot → the latest snapshot for this client and
    financial year → zeros with an explicit note. Read-only, and each step is
    a single-row select — never per-line transaction data.

    The by-year query mirrors domain/income_tax/computation_workspace.py::
    list_snapshots (same table, same scope, version DESC) with LIMIT 1 —
    that helper cannot be called directly because it resolves its own
    Supabase client instead of taking this builder's read-only handle.
    """
    snap = None
    source_note = None

    snap_id = filing.get("computation_snapshot_id")
    if snap_id:
        rows = (db.table("tax_computation_snapshots").select("*")
                .eq("id", str(snap_id)).eq("firm_id", firm_id)
                .eq("client_id", client_id).limit(1).execute().data) or []
        if rows:
            snap = rows[0]
            source_note = ("Figures from the computation snapshot this "
                           f"filing pins (v{snap.get('version') or 1}).")

    if snap is None:
        rows = (db.table("tax_computation_snapshots").select("*")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("financial_year", filing.get("financial_year") or "")
                .order("version", desc=True).limit(1).execute().data) or []
        if rows:
            snap = rows[0]
            source_note = ("Figures from the latest computation snapshot for "
                           f"this year (v{snap.get('version') or 1}) — the "
                           "filing does not pin one.")

    if snap is None:
        snap = {}
        source_note = ("No computation snapshot yet — figures show as zero. "
                       "Compute the tax in the workspace first for a demo "
                       "with this client's real numbers.")

    def paise(col: str) -> int:
        return int(snap.get(col) or 0)

    # net_payable_paise is negative for a refund (domain/income_tax/
    # itr_engine.py: "negative = refund"; is_refund mirrors that sign). The
    # refund-or-payable line leads because it is the number the client asks
    # about; the magnitude is shown and the label carries the direction.
    net = paise("net_payable_paise")
    payable = (snap.get("computation_json") or {}).get("payable") or {}
    abroad = int(payable.get("relief_90_90a_paise") or 0) + int(payable.get("relief_91_paise") or 0)
    deferred, due_now = int(payable.get("startup_esop_tax_deferred_paise") or 0), int(payable.get("startup_esop_tax_due_now_paise") or 0)
    is_refund = bool(snap.get("is_refund"))
    headline = {"label": "Refund due" if is_refund else "Net tax payable",
                "paise": abs(net) if is_refund else net}

    figures = [
        headline,
        {"label": "Taxable income", "paise": paise("taxable_income_paise")},
        {"label": "Tax liability", "paise": paise("tax_liability_paise")},
        *([{"label": "Tax put off on a start-up's shares", "paise": deferred}] if deferred else []),
        *([{"label": "Tax put off earlier, payable now", "paise": due_now}] if due_now else []),
        *([{"label": "Credit for tax paid abroad", "paise": abroad}] if abroad else []),
        {"label": "TDS deducted", "paise": paise("tds_deducted_paise")},
        {"label": "Advance tax paid", "paise": paise("advance_tax_paid_paise")},
    ]
    return figures, source_note


def _due_date_line(financial_year: str) -> str | None:
    """§139(1) due dates via services/compliance_engine.py::itr_due_date —
    the single source for every statutory date. The filing row does not say
    whether audit applies or whether there is business income, so every date
    that could apply is stated rather than one guessed."""
    try:
        # financial_year is stored as e.g. "2025-26"; the FY ends 31 March
        # of the starting year + 1.
        fy_end = int(str(financial_year)[:4]) + 1
    except (TypeError, ValueError):
        # A year label that cannot be read: the walk-through shows no due-date line rather than a wrong one.
        return None
    # The dates in force, a recorded extension included (POST-A-624).
    non_audit = dates_in_force.itr(fy_end, is_audit=False)
    audit = dates_in_force.itr(fy_end, is_audit=True)
    business = dates_in_force.itr(fy_end, business_income_not_audited=True)
    audit_text = audit.strftime('%d %b %Y') + dates_in_force.itr_extended_from(fy_end, audit, is_audit=True)
    if business != non_audit:
        # Row 3 of Explanation 2 as substituted by the Finance Act 2026.
        return (f"Due date under §139(1): {non_audit.strftime('%d %b %Y')}{dates_in_force.itr_extended_from(fy_end, non_audit)}; "
                f"{business.strftime('%d %b %Y')}{dates_in_force.itr_extended_from(fy_end, business, business_income_not_audited=True)} "
                f"with income from business or profession whose accounts are not required to be audited; "
                f"{audit_text} where audit applies.")
    return (f"Due date under §139(1): {non_audit.strftime('%d %b %Y')}{dates_in_force.itr_extended_from(fy_end, non_audit)}, or "
            f"{audit_text} where audit applies.")


def build(db, firm_id: str, client_id: str, ref: dict) -> dict:
    """ref: {"filing_id": <itr_filings.id>}. Read-only: a filing header row
    and at most one snapshot row — no writes of any kind."""
    filing_id = str(ref.get("filing_id") or "")
    if not filing_id:
        raise ValueError("itr demo needs ref.filing_id")

    rows = (db.table("itr_filings").select("*")
            .eq("id", filing_id).eq("firm_id", firm_id)
            .eq("client_id", client_id).limit(1).execute().data) or []
    if not rows:
        raise ValueError("ITR filing not found")
    filing = rows[0]

    status = filing.get("status") or ""
    if status == "filed":
        raise ValueError(
            "This return is already recorded as filed — there is nothing "
            "left to walk through.")
    if status != "ready_for_filing":
        raise ValueError(
            f"This ITR is not ready for filing yet — its status is "
            f"'{status}'. Complete review and partner review to reach "
            "'ready_for_filing' first.")

    itr_form = filing.get("itr_form") or "ITR"
    ay = filing.get("assessment_year") or ""
    fy = filing.get("financial_year") or ""

    figures, source_note = _figures_from_snapshot(db, firm_id, client_id, filing)
    due_line = _due_date_line(fy)

    summary_note = ("On the portal this is the computation summary shown "
                    "before verification. " + source_note
                    + (f" {due_line}" if due_line else ""))

    # IT Act §140A: where tax is still payable after TDS and advance tax, the
    # assessee pays it — with §234A/B/C interest — BEFORE furnishing the
    # return, by challan on e-Pay Tax. There is no payment stage in this
    # walk-through because there is none in the filing flow either: the
    # challan is a separate act on the portal and the return simply will not
    # validate until it is done. Said on the screen rather than left to be
    # discovered, and only where the return actually shows tax payable —
    # telling a refund case to pay something would be worse than silence.
    headline = figures[0] if figures else {}
    if headline.get("label") == "Net tax payable" and int(
            headline.get("paise") or 0) > 0:
        summary_note += (
            " This return still shows tax payable, so the self-assessment "
            "tax under IT Act §140A — with any interest under §234A, §234B "
            "and §234C — is paid by challan on e-Pay Tax BEFORE the return "
            "is furnished. That is a separate act on the portal, which is "
            "why there is no payment step in this sequence.")

    stages = [
        common.summary_stage(
            f"{itr_form} · {return_year(ay)}",
            summary_note,
            figures,
            cta="Proceed",
        ),
        # The return FILE, and what is missing from it. Placed here because
        # this is where it sits in the real journey — the software's output
        # is what the CA carries to the portal — and because a CA evaluating
        # PracticeSync is entitled to the answer before the ceremony, not
        # buried in a transmit step nobody reads.
        _return_file_stage(itr_form, str(ay)),
        # CBDT Notifications 05/2022 and 02/2024 (Directorate of Systems, under Rule 14 of the CPR Scheme 2011), both stored: thirty
        # days from the upload to e-verify or submit the ITR-V; verified later, the day of verification is the day of furnishing and
        # the consequences of late filing follow; never verified, the return is invalid (2/2024 para 5). SPEED POST ONLY AND THE DAY OF
        # DISPATCH were 5/2022's paras 7 and 8, which 2/2024 changed from 1-4-2024: any mode of post, and the day CPC RECEIVES it. This
        # step still said the old rule until POST-A-908 (26-12-2026).
        common.warning_stage(
            _VERIFY_UNDER_THE_2025_ACT if return_verification.is_under_the_2025_act(fy) else
            "After transmission, the return must be verified within 30 "
            "days: e-verified, or the signed ITR-V posted to CPC "
            "Bengaluru, where the day it is received counts. Verified "
            "after the 30 days, the date of verification is treated as "
            "the date the return was furnished, and all the consequences "
            "of filing late follow; never verified, the return is treated "
            "as invalid (CBDT Notification 02/2024, paras 2 to 5)."
        ),
        common.declaration_stage(
            # The ITR verification block's own wording, verbatim (the name
            # and father's-name blanks are the portal's to fill; the
            # capacity blank is the dropdown below, as on the form).
            "I solemnly declare that to the best of my knowledge and "
            "belief, the information given in the return and the schedules "
            "thereto is correct and complete and is in accordance with the "
            "provisions of the Income-tax Act, 1961. I further declare that "
            "I am making this return in my capacity as indicated below and "
            "I am also competent to make this return and verify it.",
            "Capacity of the person verifying (IT Act §140)",
            # §140: who may verify, by constitution of the taxpayer.
            ["Self (the taxpayer)",
             "Karta (Hindu Undivided Family)",
             "Managing director (company)",
             "Partner (firm / LLP)",
             "Authorised signatory"],
            "This is the taxpayer's verification, not the firm's. "
            f"{PRODUCT_NAME} prepares the return; the taxpayer (or the §140 "
            "signatory) verifies it — which is why filing can never be a "
            "single button on this side.",
        ),
        common.signature_stage([
            {"key": "aadhaar_otp", "label": "e-Verify with Aadhaar OTP",
             "otp": True,
             "note": "OTP to the mobile number linked with the signatory's "
                     "Aadhaar"},
            # The e-filing portal's home page names the ways to verify (the owner's screenshot of 16-12-2026, POST-A-733's
            # addendum): Aadhaar OTP, net banking, bank or demat account, digital signature, or the ITR-V.
            {"key": "evc", "label": "e-Verify with EVC", "otp": True,
             "note": "An electronic verification code, through net banking, "
                     "a pre-validated bank account or a demat account (the "
                     "e-filing portal's home page)"},
            # Income-tax Rules 1962, Rule 12(3), the Table, read 17-12-2026 (POST-A-733 (20), POST-A-728 (4)).
            {"key": "dsc", "label": "Verify with DSC", "otp": False,
             "note": "Digital signature. Rule 12(3) of the Income-tax Rules "
                     "says who must use it: a company always; a firm, LLP or "
                     "other ITR-5 filer whose accounts are audited under "
                     "section 44AB; a political party filing ITR-7. An "
                     "audited individual or HUF may use a digital signature "
                     "or an EVC, and most others a digital signature, an EVC "
                     "or the ITR-V"},
        ]),
        common.otp_stage(
            "An OTP would now be sent to the signatory's registered mobile "
            "for e-verification.",
            f"The code is entered on incometax.gov.in, never here. {PRODUCT_NAME}"
            " has no field that takes an OTP and will not have one when"
            " filing is real — a box in your practice software that"
            " accepts a portal credential is a credential-capture"
            " surface whatever it is labelled.",
        ),
        common.transmit_stage([
            # Honest about the missing artefact, and specific about WHY —
            # the schemas are held and the paths verified; what is missing is
            # the SW######## provider id and the non-computed half of the
            # return. The "return file" stage above carries the detail; this
            # step must not quietly claim the file exists.
            {"key": "assemble",
             "label": f"Return file — NOT produced by {PRODUCT_NAME} "
                      "(no SW######## provider id); on a real filing this is "
                      "the JSON you upload"},
            {"key": "authenticate",
             "label": "Authenticating with the e-filing portal "
                      "(incometax.gov.in)"},
            {"key": "upload", "label": "Uploading return"},
            {"key": "verify", "label": "Registering e-verification"},
            {"key": "acknowledge",
             "label": "Receiving acknowledgement (ITR-V)"},
        ]),
        common.result_stage(
            "Income Tax Department",
            "e-Filing Acknowledgement Number",
            common.specimen_itr_ack(filing_id),
            f"{itr_form} for {return_year(ay)} — on the real portal an acknowledgement "
            + ("number is issued with the ITR-V, and the return is then verified."
               if return_verification.is_under_the_2025_act(fy) else
               "number is issued with the ITR-V, and verification within 30 "
               "days keeps the date of transmission as the date of filing."),
            [
                "Nothing was filed.",
                ("On a real filing, the ITR-V acknowledgement is generated at transmission, and the return must then be e-verified. No time "
                 "limit for a return under the Income-tax Act 2025 is held."
                 if return_verification.is_under_the_2025_act(fy) else
                 "On a real filing, the ITR-V acknowledgement is generated "
                 "at transmission and verification must follow within 30 "
                 "days; verified later, the date of verification becomes the "
                 "date of filing (CBDT Notification 02/2024, para 2(ii))."),
                "To file for real: prepare and upload the return on "
                "incometax.gov.in, e-verify it, then enter the "
                "acknowledgement number here with Record Acknowledgement.",
            ],
        ),
    ]

    return common.envelope(
        "itr",
        f"File {itr_form}",
        f"{return_year(ay)} · FY {fy}",
        filing_id,
        {
            "how": "Filed on incometax.gov.in and verified per IT Act §140 "
                   "with Aadhaar OTP, EVC or DSC. Software CAN transmit an "
                   "ITR today: a registered e-Return Intermediary (ERI) "
                   "files through the department's ERI APIs.",
            "software_permitted": True,
            "note": f"{PRODUCT_NAME} is not yet a registered ERI — which is "
                    "exactly why this is a demo. Until registration, the CA "
                    "files on the portal and records the acknowledgement "
                    "number here.",
        },
        # What changes when this is real. ITR is the flow where the answer is
        # longest, because it is the only one where software is genuinely
        # permitted — so the gate is worth naming precisely rather than as
        # "registration". What the ERI page asks is the portal's own list (efiling-eri-registration-help.txt); the four
        # "serial gates" the close used to name (a Rs 1 crore net worth, an ISA/CISA certificate, UAT certification, four
        # Indian static IPs) are in no source read and went to the ERI route research (POST-A-733 (23)).
        "Two registrations. The Third Party Software Utility Developer "
        "registration on the e-filing portal gives the SW######## "
        "software-provider id that every ITR JSON must name in CreationInfo, "
        "emailed with a secret key once the Department approves it; without "
        "it a file is rejected at upload however correct the figures are. "
        "An e-Return Intermediary registration is what lets software file "
        "for a taxpayer: for a Type 2 or Type 3 ERI the portal asks for an "
        "undertaking, a bank guarantee and an audit report, and the "
        "application waits for the Registrar's approval. What else it "
        "takes is still being confirmed. On the day both are "
        f"done, {PRODUCT_NAME} produces the return file and transmits it, and "
        "the CA stops re-keying the computation into an offline utility. "
        "What does NOT change: verification stays the taxpayer's under §140, "
        "and the 30-day clock still runs from transmission.",
        stages,
    )
