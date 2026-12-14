"""TDS quarterly statement (Form 24Q / 26Q) filing demo.

THE REAL CHANNEL THIS MIMICS
    A TDS statement is NOT filed on TRACES — a misconception this product's
    own screens carried until this flow was built. The real sequence, under
    IT Act §200(3) read with Rule 31A:

    prepare the return file (RPU or software) → download the CSI file from
    e-Pay Tax → validate with the FVU (File Validation Utility), which
    cross-checks the statement's challans against the CSI → upload the .fvu
    file on incometax.gov.in, logged in with the DEDUCTOR's TAN → sign with
    DSC or EVC → the acknowledgement is a 15-digit Token number, also called
    the Provisional Receipt Number (PRN). The offline alternative is a
    TIN-FC counter with a signed Form 27A.

    TRACES is post-filing only: Form 16/16A downloads, defaults, and
    correction statements. There is no public filing API — the upload is
    manual on the portal — so real_channel.software_permitted is False.

ref: {"return_id": <tds_returns.id>} — the saved 24Q/26Q row the CA walks
through. It must be ca_approved: the demo starts where the real upload does.
Read-only end to end — this module performs no write of any kind.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

from core.ist_clock import ist_today
from domain.tds import interest as tds_interest
from domain.tds import vocabulary

from services.filing_demo import common
from domain.money_sentence import rupee_text, rupee_whole_text


def _inr(paise: int) -> str:
    """Integer paise → a rupee string for PROSE only (warning sentences).
    Tabular and figure money stays raw paise for the frontend to format —
    this exists because a warning stage carries text, not cells. Whole rupees print without the ".00"; the grouping and the
    sign ("minus ₹…") are `domain/money_sentence`'s."""
    return rupee_whole_text(paise) if int(paise) % 100 == 0 else rupee_text(paise)


def build(db, firm_id: str, client_id: str, ref: dict, *, payroll_readable: bool = True) -> dict:
    """ref: {"return_id": <tds_returns.id>} — see the module docstring.

    `payroll_readable` is whether the CALLER may read payroll. A 24Q's figures
    come from payroll runs, which the database shows only to a person who may,
    so for anyone else the from-books fallback below would find no rows and the
    walk-through would declare "the books show no TDS for this quarter". It is
    not asked instead, and the note says so."""
    return_id = str(ref.get("return_id") or "")
    if not return_id:
        raise ValueError("tds demo needs ref.return_id")

    rows = (db.table("tds_returns").select("*")
            .eq("id", return_id).eq("firm_id", firm_id)
            .eq("client_id", client_id).limit(1).execute().data) or []
    if not rows:
        raise ValueError("TDS return not found")
    rec = rows[0]

    form = str(rec.get("return_type") or "")
    # Migration 037 also allows 27Q (non-resident) and 27EQ (TCS); this
    # walk-through covers the two forms the product computes from books.
    if form not in ("24Q", "26Q"):
        raise ValueError(
            f"This walk-through covers Form 24Q and 26Q; Form {form or '?'} "
            "is not demoed yet.")

    status = str(rec.get("status") or "")
    if status == "filed":
        raise ValueError(
            "This TDS return is already recorded as filed — there is nothing "
            "left to walk through.")
    if status != "ca_approved":
        raise ValueError(
            f"This TDS return is still '{status or 'pending'}'. The "
            "walk-through starts where the real upload does — from a "
            "CA-approved statement.")

    fy = str(rec.get("financial_year") or "")
    quarter = str(rec.get("quarter") or "")

    # THE STORED return_type IS AN INTERNAL KEY; WHAT THE CA READS IS THE
    # PERIOD'S OWN FORM NUMBER. tds_returns.return_type holds "24Q"/"26Q" (and
    # migration 037's CHECK constrains it to those), so the row stays keyed that
    # way — rekeying would orphan every saved return. But this walk-through is
    # meant to be portal-faithful, and from FY 2026-27 the portal shows Form 138
    # and Form 140 under the Income-tax Act 2025. A demo that rehearses a form
    # number the portal no longer accepts teaches the wrong step.
    _kind = (vocabulary.SALARY if form == "24Q"
             else vocabulary.RESIDENT_NON_SALARY)
    _vocab = vocabulary.vocabulary_for(fy) if fy else None
    form_no = _vocab.statement(_kind) if _vocab else form

    # Figures come from the saved row. A quick-created row often carries
    # zeros; the honest fallback is the same from-books computation the
    # Compute screen uses, and if even that fails the demo shows zeros WITH
    # a note — it never invents a number. (The from-books path reads the
    # quarter's posted documents, which is heavier than this module's usual
    # header-row diet; it runs only for a row saved without figures, and the
    # alternative — displaying invented money — is worse than the read.)
    deducted = int(rec.get("total_deductions_paise") or 0)
    deposited = int(rec.get("total_deposits_paise") or 0)
    deductee_count = int(rec.get("deductee_count") or 0)
    figures_note = ""
    not_computed = False
    if deducted == 0 and deposited == 0 and form == "24Q" and not payroll_readable:
        not_computed = True
        # Not asked, and not worded as an answer: zero here means UNKNOWN to this
        # person, which is a different fact from a quarter with no tax withheld.
        figures_note = (
            " This return was saved without computed figures, and working them out "
            "from the books needs access to payroll, which you do not have, so the "
            "amounts shown are not computed.")
    elif deducted == 0 and deposited == 0:
        from services import tds_return_service
        compute = (tds_return_service.tds_24q_from_books if form == "24Q"
                   else tds_return_service.tds_26q_from_books)
        try:
            # Deductor identity fields are display-only in the computed
            # payload and unknown here; blanks change no total.
            books = compute(db, firm_id, client_id, fy, quarter, "", "", "", "")
            deducted = int(books.get("total_tds_deducted_paise") or 0)
            deposited = int(books.get("total_tds_deposited_paise") or 0)
            deductee_count = int(books.get("deductee_count") or 0)
            figures_note = (
                " This return was saved without computed figures, so these "
                "were computed from the posted books just now."
                if deducted or deposited or deductee_count else
                " This return was saved without computed figures and the "
                "books show no TDS for this quarter — the zeros are real, "
                "not placeholders.")
        except Exception:
            figures_note = (
                " This return was saved without computed figures and they "
                "could not be computed from the books, so zeros are shown "
                "rather than invented numbers.")

    # Due date from the single authority — services/compliance_engine.py::
    # tds_return_due_date (Rule 31A) — as it is in force, a recorded extension
    # included (POST-A-624). Never restated as literals here. §234E's fee runs
    # from its own clock, which an extension moves only where its notification
    # says so.
    from domain.compliance import dates_in_force
    from domain.compliance.due_date_extensions import CLOCK_LATE_FEE
    due = fee_from = None
    try:
        # financial_year is "2025-26"; the authority wants the calendar year
        # Mar 31 falls in (FY start year + 1).
        kind = f"TDS{form}" if f"TDS{form}" in dates_in_force.TDS_RETURN_TYPES else None
        due = dates_in_force.tds_return(quarter, int(fy[:4]) + 1, kind)
        fee_from = dates_in_force.tds_return(quarter, int(fy[:4]) + 1, kind, clock=CLOCK_LATE_FEE)
    except (ValueError, KeyError, IndexError):
        due = fee_from = None  # a malformed FY/quarter loses the due-date extras only

    # THE FIGURE MUST AGREE WITH THE TITLE. The title above already reads
    # "Form 138" for a 2026-27 quarter (vocabulary.statement, from the
    # Income-tax Act 2025), and a figure beside it reading "24Q" would look
    # like a contradiction on the same screen — the CA would reasonably ask
    # which one the portal wants. The period's own form number leads; the
    # 1961-Act label is kept beside it in brackets where the two differ,
    # because every stored challan, every earlier return and every
    # conversation with a client still uses it, and both remain valid
    # vocabulary permanently (the transition is a fork, not a migration).
    form_label = form_no if form_no == form else f"{form_no} (was {form})"
    # A figure nobody computed is not zero. For a person who may not read payroll the quarter's amounts are
    # UNKNOWN to them, so the screen says so in the figure itself and not only in the note beside it.
    _unknown = {"text": "Not computed"}
    figures = [
        {"label": "Form", "text": form_label},
        {"label": "TDS deducted", **(_unknown if not_computed else {"paise": deducted})},
        {"label": "TDS deposited", **(_unknown if not_computed else {"paise": deposited})},
        {"label": "Deductees", **(_unknown if not_computed else {"text": str(deductee_count)})},
    ]
    if due is not None:
        figures.append({"label": "Due date (Rule 31A)", "text": due.isoformat()})

    stages = [
        common.summary_stage(
            f"Form {form_no} · {quarter} {fy}",
            "On the e-filing portal this statement travels as an .fvu file, "
            "uploaded under the deductor's TAN login. These are the figures "
            "the FVU-validated file would carry." + figures_note,
            figures,
            cta="Proceed to file",
        ),
    ]

    # The quarter's ITNS 281 challans, deposited through e-Pay Tax. Split by
    # section the way services/tds_return_service.py splits when computing:
    # §192 (salary) challans belong to 24Q, everything else to 26Q.
    challans = (db.table("tds_challans").select("*")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("financial_year", fy).eq("quarter", quarter)
                .execute().data) or []
    # Both section vocabularies, always. A 2026-27 deposit may sit in the table
    # as "192" (this codebase's internal key) or as "392" (copied off the
    # challan the CA paid), and splitting on one name would move a salary
    # challan into the non-salary statement — where it reconciles against
    # nothing.
    _salary_sections = {"192", "392"}
    if form == "24Q":
        challans = [c for c in challans
                    if (c.get("section") or "") in _salary_sections]
    else:
        challans = [c for c in challans
                    if (c.get("section") or "") not in _salary_sections]
    if challans:
        challan_rows = [
            [{"text": str(c.get("challan_no") or "")},
             {"text": str(c.get("bsr_code") or "")},
             {"text": str(c.get("payment_date") or "")},
             {"text": str(c.get("minor_head") or "")},
             {"paise": int(c.get("total_paise") or 0)}]
            for c in challans
        ]
        stages.append(common.table_stage(
            "Challans in this statement",
            "Deposited through e-Pay Tax on incometax.gov.in (challan "
            "ITNS 281). The FVU cross-checks every challan against the CSI "
            "file before the portal will accept the statement.",
            ["Challan no", "BSR code", "Deposit date", "Minor head", "Amount"],
            challan_rows,
            footer=[{"text": "Total"}, {"text": ""}, {"text": ""}, {"text": ""},
                    {"paise": sum(int(c.get("total_paise") or 0) for c in challans)}],
        ))

    # IT Act §234E: ₹200 for every day the statement is late, capped at the
    # TDS amount. Shown only when both the lateness and the cap can be
    # computed honestly from the record — a demo that guesses a fee teaches
    # a wrong number. (§271H's ₹10,000–₹1,00,000 penalty for late/incorrect
    # statements is discretionary and not computable from a row, so the
    # walk-through does not state a figure for it.)
    warning = (
        "Once uploaded and accepted, a TDS statement cannot be withdrawn or "
        "revised. An error in a filed statement is fixed by filing a "
        "correction statement (tracked on TRACES) — the original filing "
        "stands.")
    if due is not None and fee_from is not None and deducted > 0:
        # §234E is computed by domain/tds/interest.py, not here. It used to be
        # a `min(days * 200_00, deducted)` local to this demo — the only place
        # in the product that knew the fee at all (TDS-08) — and the demo is
        # the wrong home for a statutory figure a CA has to pay. The lateness
        # is measured in IST: `date.today()` is UTC in this container, so a
        # statement due today read as one day late for the first five and a
        # half hours of every Indian day.
        fee = tds_interest.fee_234e(
            due_date=fee_from, filed_on=ist_today(), tax_deductible_paise=deducted)
        if fee.applies:
            cap_note = (" capped at the TDS amount," if fee.fee_paise < fee.uncapped_paise
                        else "")
            warning += (
                f" This statement is past its Rule 31A due date "
                f"({fee_from.isoformat()}): the late-filing fee under IT Act "
                f"§234E is ₹200 per day — {_inr(fee.fee_paise)} for "
                f"{fee.days_late} day(s),{cap_note} payable before the "
                "statement is filed.")

    stages += [
        common.warning_stage(warning),
        common.declaration_stage(
            # Form 27A's certification — the form's own wording, verbatim.
            "I/We hereby certify that all the particulars furnished above "
            "are correct and complete.",
            "Person responsible for paying (IT Act §204)",
            ["Person responsible for paying / principal officer"],
            "This certification is the DEDUCTOR's — made by the person "
            "responsible for paying under IT Act §204 — never the CA "
            f"firm's. {PRODUCT_NAME} prepares the statement; the deductor's "
            "own signatory authorises the upload.",
        ),
        common.signature_stage([
            {"key": "dsc", "label": "Upload with DSC", "otp": False,
             "note": "Digital signature registered against the TAN on the "
                     "e-filing portal"},
            {"key": "evc", "label": "Upload with EVC", "otp": True,
             "note": "Electronic verification code to the mobile and email "
                     "registered on the e-filing portal"},
        ]),
        common.otp_stage(
            "An EVC would now be sent to the mobile number and email "
            "registered for the deductor on the e-filing portal.",
            f"The code is entered on incometax.gov.in, never here. {PRODUCT_NAME}"
            " has no field that takes an OTP and will not have one when"
            " filing is real — a box in your practice software that"
            " accepts a portal credential is a credential-capture"
            " surface whatever it is labelled.",
        ),
        common.transmit_stage([
            {"key": "generate", "label": "Return file generated"},
            {"key": "csi", "label": "CSI file downloaded from e-Pay Tax"},
            {"key": "fvu", "label": "FVU validation passed — challans "
                                    "matched against CSI"},
            {"key": "upload", "label": "Uploaded to the e-filing portal "
                                       "(TAN login)"},
            {"key": "accept", "label": "Portal accepted the statement"},
        ]),
        common.result_stage(
            "Income Tax Department",
            "Token number / Provisional Receipt Number (PRN)",
            common.specimen_tds_prn(return_id),
            f"Form {form_no} for {quarter} {fy} — on the real portal this Token "
            "would appear under e-File → View Filed Forms, and TRACES would "
            "pick the statement up for Form 16/16A once processed.",
            [
                "Nothing was filed.",
                "To file for real: generate the return file, validate it "
                "with the FVU using the CSI from e-Pay Tax, upload the .fvu "
                "on incometax.gov.in under the deductor's TAN login, then "
                "record the Token/PRN here with Mark as Filed.",
            ],
        ),
    ]

    return common.envelope(
        "tds",
        f"File Form {form_no} (TDS)",
        f"{fy} · {quarter}",
        return_id,
        {
            "how": "Prepared as a return file, validated with the FVU "
                   "against the CSI from e-Pay Tax, and uploaded on "
                   "incometax.gov.in under the deductor's TAN login, signed "
                   "with DSC or EVC. TRACES is post-filing only — Form "
                   "16/16A, defaults and correction statements.",
            "software_permitted": False,
            "note": "There is no public filing API for TDS statements — the "
                    ".fvu upload is manual on the e-filing portal (or a "
                    "TIN-FC counter with a signed Form 27A).",
        },
        # What changes when this is real — and here the honest answer is that
        # NO registration unlocks it, which is a different answer from every
        # other flow and worth saying rather than implying a roadmap that has
        # no gate to pass. The Department publishes no filing API for TDS
        # statements at all; the upload is a human act on the portal.
        f"Nothing {PRODUCT_NAME} can register for changes this one, and that is "
        "worth being straight about: the Income Tax Department publishes no "
        "filing API for TDS statements, so the .fvu upload under the "
        "deductor's TAN login stays a human act on incometax.gov.in (or a "
        "TIN-FC counter with a signed Form 27A). An ERI registration — the "
        "one that would let software file an ITR — does not reach quarterly "
        f"statements. What {PRODUCT_NAME} can do, and is where the effort "
        "belongs, is everything up to the upload: the statement, the challan "
        "reconciliation the FVU will run, and the §234E exposure before it "
        "is charged rather than after.",
        stages,
    )
