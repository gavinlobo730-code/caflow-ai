"""The upload pack for a quarterly TDS statement: what the CA does after this product has prepared the figures (POST-A-476).

WHY A PACK AND NOT A WALK-THROUGH. No source read describes a way for software to furnish a TDS statement (docs/compliance/09, the
filing access table: "No route confirmed"), so the walk-through that simulated one was retired on 17-12-2026 on the owner's
decision of 16-12-2026, and the product instead hands the CA everything the furnishing needs, said once, from the texts read.

EVERY SENTENCE HERE IS FROM A TEXT READ, OR SAYS IT IS NOT (read 18-12-2026, IST; docs/compliance/sources/income-tax/):
    * The statement: s.200(3) of the 1961 Act with Rule 31A for a quarter up to March 2026; s.397(3)(b) of the 2025 Act with rule 219
      of the Income-tax Rules 2026 from April 2026 (the forms 24Q, 26Q, 27Q, 27EQ become 138, 140, 144, 143: `vocabulary`).
    * The fee: s.234E (1961) and s.427 (2025), the same words in both: Rs 200 for every day the failure continues, not more than the
      tax deductible or collectible, and paid before the statement is delivered.
    * The correction: s.397(3)(f) of the 2025 Act, a correction statement within two years from the end of the tax year in which the
      statement was due, which reaches a statement due under s.200 of the 1961 Act too.
    * How it is furnished, for a 1961-Act quarter: Rule 31A(3), on paper, electronically under a digital signature, or electronically
      with Form 27A or electronic verification; a government office, a company, a deductor audited under s.44AB in the preceding year,
      or a statement of twenty or more deductee records must use one of the two electronic ways; any other deductor may choose. The
      2026 Rules' counterpart of sub-rule (3) is not in the pages read, and the pack says so for a 2025-Act quarter.
    * The utilities: the RPU prepares the statement and the FVU validates it and generates Form 27A, and a TIN Facilitation Centre
      takes it for a provisional receipt (Protean's pages, graded READ in docs/compliance/09).
    * The upload, for a 2025-Act quarter: the e-filing portal's own user manuals of Forms 138, 140, 143 and 144, read 27-12-2026. For a
      1961-Act quarter the only manual of the portal found is of 2016-2020, so the pack says its menus may have moved.
    * The list of paid challans (the CSI file): the file formats make it compulsory, and the portal's e-Pay Tax questions say where a TAN
      user downloads it (read 27-12-2026).

WHAT IT DOES NOT DO: build the statement file (`domain/tds/statement_file` does, where `no_file_because` has no reason), or say whether any of it
has been done. The due date comes from `dates_in_force`, so a recorded extension moves it here too.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits.
"""
from __future__ import annotations

from datetime import date

from domain.compliance import dates_in_force
from domain.tds import vocabulary

#: The four statement kinds, by the routing key the register stores on both sides of the 2026 fork.
ROUTING_KEYS = ("24Q", "26Q", "27Q", "27EQ")
_OBLIGATION_TYPE = {"24Q": "TDS24Q", "26Q": "TDS26Q", "27Q": "TDS27Q", "27EQ": "TDS27EQ"}
_ACT_2025_FROM_FY_START = 2026
_FORM_NUMBER_2025 = {"24Q": "138", "26Q": "140", "27Q": "144", "27EQ": "143"}


def _fy_start(financial_year: str) -> int:
    return int(str(financial_year)[:4])


def _statement_label(financial_year: str, routing_key: str) -> str:
    vocab = vocabulary.vocabulary_for(financial_year)
    kind = {"24Q": vocabulary.SALARY, "26Q": vocabulary.RESIDENT_NON_SALARY, "27Q": vocabulary.NON_RESIDENT,
            "27EQ": vocabulary.TCS}.get(routing_key)
    return vocab.statement(kind) if kind is not None else routing_key


def no_file_because(routing_key: str, financial_year: str, quarter: str) -> str | None:
    """Why this product does not build this statement's file, or None where it does (`domain/tds/statement_file`, POST-B-132)."""
    new_act = _fy_start(financial_year) >= _ACT_2025_FROM_FY_START
    if routing_key in ("26Q", "27Q") or (routing_key == "27EQ" and new_act):
        return None
    if routing_key == "27EQ":
        return "The file of the old Form 27EQ is not built here: tax collected before 1 April 2026 is not worked out here."
    if routing_key == "24Q" and not new_act:
        return "The file of the old Form 24Q is not built here: it asks each employee's cess apart from the tax, which a payslip does not keep."
    if routing_key == "24Q":
        return ("The fourth quarter's file is not built here: it carries each employee's salary details, and the format held here covers the first "
                "three quarters only.") if quarter == "Q4" else None
    raise ValueError(f"{routing_key!r} is not a statement kind.")


def statement_pack(*, financial_year: str, quarter: str, routing_key: str) -> dict:
    """The pack for one statement of one quarter. `routing_key` is 24Q, 26Q, 27Q or 27EQ (the stored key, whatever the period)."""
    if routing_key not in ROUTING_KEYS:
        raise ValueError(f"{routing_key!r} is not a TDS statement kind: one of {', '.join(ROUTING_KEYS)}.")
    if quarter not in ("Q1", "Q2", "Q3", "Q4"):
        raise ValueError(f"{quarter!r} is not a quarter: Q1 to Q4.")
    new_act = _fy_start(financial_year) >= _ACT_2025_FROM_FY_START
    fye = _fy_start(financial_year) + 1
    due: date = dates_in_force.tds_return(quarter, fye, _OBLIGATION_TYPE[routing_key])
    form = _statement_label(financial_year, routing_key)
    statute = ("section 397(3)(b) of the Income-tax Act 2025 and rule 219 of the Income-tax Rules 2026" if new_act
               else "section 200(3) of the Income-tax Act 1961 and Rule 31A of the Income-tax Rules 1962")
    if routing_key == "27EQ" and not new_act:
        statute = "the proviso to section 206C(3) of the Income-tax Act 1961 and Rule 31AA of the Income-tax Rules 1962"
    fee_section = "section 427" if new_act else "section 234E"
    number = _FORM_NUMBER_2025[routing_key]
    upload = [
        {"text": "Put the FVU's file in a .zip and sign in to the e-filing portal under the TAN. Go to e-File, Income Tax Forms, File Income Tax "
                 f"Forms, then Deduction and Collection at source (Form TDS/TCS), and choose Form {number}, the tax year, the quarter and Regular. "
                 "Upload the .zip and e-verify it.",
         "source": f"the e-filing portal's Form {number} user manual"},
        {"text": "Look under e-File, Income Tax Forms, View Filed Forms: the portal accepts or rejects the statement after checking it, and says why.",
         "source": f"the e-filing portal's Form {number} user manual"},
    ] if new_act else [
        {"text": "Furnish it electronically under a digital signature, or electronically with Form 27A or electronic verification, or "
                 "take it with the signed Form 27A to a TIN Facilitation Centre for a provisional receipt.",
         "source": "Rule 31A(3)(i) of the Income-tax Rules 1962; Protean's pages for the TIN Facilitation Centre"},
    ]
    no_file = no_file_because(routing_key, financial_year, quarter)
    prepare = ("Prepare the statement file below, or key the figures on this screen into the Return Preparation Utility (RPU)." if no_file is None
               else f"Prepare the statement in the Return Preparation Utility (RPU), or other software that writes the same file, from the figures on this "
                    f"screen. {no_file}")
    steps = [
        {"text": prepare, "source": "Protean's pages for the RPU and the FVU"},
        {"text": "Validate it with the File Validation Utility (FVU). It asks for your list of paid challans, the CSI file, which the e-filing "
                 "portal gives a TAN user under e-Pay Tax. The FVU produces the file that is furnished and Form 27A.",
         "source": "the Department's statement file format; the e-filing portal's e-Pay Tax questions"},
        *upload,
        {"text": "Record the statement here as filed, with the token or provisional receipt number and the date, when it is accepted.",
         "source": "this product"},
    ]
    who_must_go_electronic = (
        "A government office, a company, a deductor whose accounts were audited under section 44AB in the preceding year, or a "
        "statement with twenty or more deductee records must be furnished in one of the two electronic ways; any other deductor may "
        "choose paper or either electronic way (Rule 31A(3)(ii) and (iii) of the 1962 Rules).")
    if new_act:
        who_must_go_electronic += (" That is the 1962 Rules' provision: the 2026 Rules' counterpart for a quarter from April 2026 is "
                                   "not in the pages read here, so check it before relying on the paper option.")
    return {
        "financial_year": financial_year, "quarter": quarter, "routing_key": routing_key, "form": form,
        "statute": statute,
        "due_date": due.isoformat(),
        "fee": (f"Late: {fee_section} charges Rs 200 for every day the statement is late, not more than the tax deductible or "
                "collectible, and the fee is paid before the statement is delivered."),
        "steps": steps,
        "who_must_go_electronic": who_must_go_electronic,
        "correction": ("A statement already furnished is corrected by a correction statement within two years from the end of the "
                       "tax year in which it was due (section 397(3)(f) of the Income-tax Act 2025, which reaches a statement due "
                       "under section 200 of the 1961 Act too)."),
        "not_confirmed": None if new_act else (
            "The e-filing portal's own manual for this period, of 2020, puts the upload under TDS, Upload TDS after signing in with the TAN. Its menus "
            "may have moved since."),
        "file_built": no_file is None,
        "ca_review_required": True,
    }
