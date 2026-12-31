"""The keying sheet — every computed figure, and the box it goes in (IT-17).

WHAT WAS WRONG

    `itr_json.itr_field_placements` has said "this number goes in this field"
    since IT-17's first half, checked against the Department's own committed
    schemas. `POST /api/income-tax/itr/field-placements` exposed it — and a
    grep across `apps/web` returned NOTHING, so no screen reached it and a CA
    transcribing a return into the Department's offline utility was still doing
    it from memory. The same `capital_wip` / `fx_revaluation_service` /
    §115BAC(6) shape this repository keeps finding: built, tested, reachable
    from nowhere.

    And the answer covered the fourteen TAX-COMPUTATION totals alone. The
    figures the product computes head by head — salary after §16, each capital
    head after the brought-forward loss it absorbed, the Chapter VI-A sections
    IT-32 built — had no field mapping at all, which is most of Part B-TI and
    all of Schedule VI-A.

WHAT THIS MODULE IS FOR

    It turns a computation into the two dicts `build_itr_payload` now takes.
    It DERIVES NOTHING: every figure here was computed by `itr_engine`, and the
    module's whole job is to say which computed figure answers which payload
    key. A derivation here would be a second income-tax engine, reachable from
    a screen, agreeing with the first until it did not.

WHY IT READS THE SNAPSHOT'S `computation_json` AND NOT THE COLUMNS

    `tax_computation_snapshots` carries `gross_salary_paise`,
    `business_income_paise` and `other_income_paise` as columns, and every one
    of them is an INPUT. The form asks for income CHARGEABLE UNDER THE HEAD:
    salary after the §16(ia) standard deduction, business after the
    disallowances added back and the presumptive substitution, each capital
    head at nil where it is a loss. The losses set off are lines of their own
    below the heads (Part B-TI items 7 and 9), so the heads are BEFORE them:
    until 23-12-2026 they were after, and the sheet took a brought-forward
    loss off twice. Keying the
    inputs would put pre-relief figures under a heading that means something
    else — and the figures are only a few thousand rupees apart, which is the
    kind of wrong that survives a review.

    So the heads come off `income_heads_paise`, which the engine records at the
    point it computes gross total income, and which the compute endpoint now
    serves.

THE SHEET IS BUILT OVER A FILING'S PINNED SNAPSHOT

    `itr_filings.computation_snapshot_id` is what IT-30 made reachable, and it
    is the right source precisely because it is pinned: what a CA keys is then
    the computation that was reviewed, not whatever the screen last recomputed.
    A filing that pins NOTHING is allowed (the column is nullable, and a CA who
    computed outside the product has no snapshot) — that is REFUSED with a
    sentence naming the pin, not answered with an empty sheet.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to the Income Tax Portal
"""
from __future__ import annotations

from typing import Any, Optional

from domain.income_tax.current_year_set_off import HEAD_WORDS
from domain.income_tax.itr_json import (
    INCOME_HEAD_KEYS, ITRForm, build_itr_payload, mapping_for,
    itr_field_placements)
from domain.income_tax.itr_schema import LATEST_ASSESSMENT_YEAR, SchemaUnavailable, resolve
from domain.money_sentence import rupee_whole_text

#: A filing with no pinned snapshot has no computation to key. Refused rather
#: than answered with zeros: a sheet of zeros reads as a computed return.
NO_SNAPSHOT_PINNED = (
    "This filing pins no computation snapshot, so there is nothing to key. "
    "Compute the return on the Tax Computation tab and pin the snapshot to the "
    "filing first."
)
NO_COMPUTATION_STORED = (
    "The pinned snapshot holds no stored computation, so the figures cannot be "
    "read back. Recompute on the Tax Computation tab — the snapshot it saves "
    "carries the whole working."
)

#: WHICH COMPUTED FIGURE ANSWERS WHICH SCHEDULE VI-A BOX.
#:
#: The five on the left are the engine's own long-standing per-section totals;
#: everything else comes off `chapter_vi_a_lines`, which IT-32 added and which
#: carries one entry per section with what limited it.
#:
#: §80CCD(2) — the EMPLOYER's contribution — is deliberately absent. It has its
#: own box (`Section80CCDEmployer`) and its own sub-section, it survives
#: §115BAC(2) where §80CCD(1B) does not, and folding the two would key one
#: figure into the other's field.
_VIA_FROM_RESULT: dict[str, str] = {
    "deduction_80c": "s80c_paise",
    "deduction_80ccd1b": "s80ccd_paise",
    "deduction_80d": "s80d_paise",
    "deduction_80g": "s80g_paise",
    "deduction_80tta": "s80tta_paise",
    "deduction_80p": "s80p_paise",
}

#: `chapter_vi_a_lines[].section` -> payload key. The section labels are the
#: module's own (`chapter_vi_a.compute` sets them), so this is a rename and not
#: a parse: a section it does not know is IGNORED rather than guessed into a
#: neighbouring box, and `unplaced_sections` names it.
_VIA_FROM_LINES: dict[str, str] = {
    "80E": "deduction_80e",
    "80EE": "deduction_80ee",
    "80EEA": "deduction_80eea",
    "80DD": "deduction_80dd",
    "80DDB": "deduction_80ddb",
    "80U": "deduction_80u",
    "80GG": "deduction_80gg",
}


def chapter_vi_a_from_computation(computation: dict) -> tuple[dict, list]:
    """The Schedule VI-A figures, by payload key, plus what could not be placed.

    A section with a computed ZERO is still placed: the form has a box for it
    and a nil in a box a CA looked at is a different statement from a box left
    blank. A section this module does not know is NOT placed and is named — the
    `table_4a_gaps` discipline, because a figure keyed into the wrong box is
    worse than a figure keyed by hand.
    """
    deductions = (computation or {}).get("deductions") or {}
    out: dict[str, int] = {}
    for key, source in _VIA_FROM_RESULT.items():
        value = deductions.get(source)
        if isinstance(value, int):
            out[key] = value
    unplaced: list[str] = []
    for line in (deductions.get("chapter_vi_a_lines") or []):
        section = str((line or {}).get("section") or "").strip().upper()
        box = _VIA_FROM_LINES.get(section)
        if box is None:
            if section:
                unplaced.append(section)
            continue
        out[box] = int((line or {}).get("allowed_paise") or 0)
    return out, sorted(set(unplaced))


def income_heads_from_computation(computation: dict) -> dict:
    """The Part B-TI heads, by payload key.

    Read off what the engine recorded, never re-derived. A key the computation
    does not carry is OMITTED rather than sent as zero — `build_itr_payload`
    leaves an omitted head off the sheet entirely, which is the honest answer
    where nobody holds the figure and is quite different from an instruction to
    key nil.
    """
    heads = (computation or {}).get("income_heads") or {}
    return {k: int(heads[k]) for k in INCOME_HEAD_KEYS
            if isinstance(heads.get(k), int)}


#: What the sheet cannot fill in, said once so three places quote one sentence.
INTEREST_IS_NOT_ON_THE_COMPUTATION = (
    "§234A, §234B and §234C are nil on this sheet — the computation does not "
    "carry them. They are computed on the Advance Tax screen, which asks the "
    "four facts the return itself cannot supply (the §139(1) due date, the "
    "date the return was furnished, the TDS credit and any §89/90/91 relief), "
    "and are keyed from there."
)
SELF_ASSESSMENT_TAX_HAS_NO_SOURCE = (
    "§140A self-assessment tax is nil on this sheet — no Challan 280 is "
    "recorded for this client and year. Record it on the Advance Tax screen "
    "(IT-13) and the figure lands here; until then it is keyed from the "
    "challan itself."
)
#: Where the figure DID come from. Said on the sheet rather than left to look
#: computed: §140A tax is the one total here that is not a derivation from the
#: return at all — it is a payment somebody made at a bank, and a CA checking
#: the sheet against Schedule IT needs to know it is the challans' own total
#: rather than a balancing figure.
SELF_ASSESSMENT_TAX_IS_THE_CHALLANS = (
    "§140A self-assessment tax on this sheet is the total of the {count} "
    "Challan 280 record(s) held for this client and year. Schedule IT declares "
    "each one separately with its own BSR code, date and serial number — this "
    "is their sum, not a row."
)


def tax_figures_from_computation(
    computation: dict,
    snapshot: dict,
    self_assessment_tax_paise: int = 0,
) -> dict:
    """The tax-computation totals, as `build_itr_payload` names them.

    The rename lives here, in one place, so the router and the screen hold none
    of it — and TWO of the fourteen come off the SNAPSHOT rather than the
    computation, which is not an inconsistency: `tds_deducted_paise` and
    `advance_tax_paid_paise` are what the CA told the computation, and the
    compute response reports only their SUM (`tds_and_advance_paise`), which the
    form keeps in two different schedules.

    `tax_on_total_income` is `tax_before_cess_paise`, which excludes BOTH
    surcharge and cess — the schema's `TaxPayableOnTotInc` is the same figure,
    and the two travel in their own boxes beside it.
    """
    c = computation or {}
    snap = snapshot or {}
    income = c.get("income") or {}
    tax = c.get("tax") or {}
    payable = c.get("payable") or {}
    return {
        "gross_total_income_paise": int(income.get("gross_total_paise") or 0),
        # What was allowed: the form limits its own total to the income without what is taxed at special rates.
        "total_deductions_paise": int(income.get("total_deductions_paise") or 0) - int(income.get("deductions_not_used_paise") or 0),
        "total_income_paise": int(income.get("taxable_income_paise") or 0),
        "tax_on_total_income_paise": int(tax.get("tax_before_cess_paise") or 0),
        "rebate_87a_paise": int(tax.get("rebate_87a_paise") or 0),
        "surcharge_paise": int(tax.get("surcharge_paise") or 0),
        "cess_paise": int(tax.get("cess_paise") or 0),
        "total_tax_paise": int(tax.get("total_tax_paise") or 0),
        "relief_90_90a_paise": int(payable.get("relief_90_90a_paise") or 0),
        "relief_91_paise": int(payable.get("relief_91_paise") or 0),
        "tax_deferred_startup_esop_paise": int(payable.get("startup_esop_tax_deferred_paise") or 0),
        "tax_deferred_due_now_paise": int(payable.get("startup_esop_tax_due_now_paise") or 0),
        "donations_115bbc_paise": int((c.get("trust") or {}).get("anonymous_donations_115bbc_paise") or 0),
        "income_115bbi_paise": int((c.get("trust") or {}).get("specified_income_115bbi_paise") or 0),
        "tds_tcs_paise": int(snap.get("tds_deducted_paise") or 0),
        "advance_tax_paid_paise": int(snap.get("advance_tax_paid_paise") or 0),
        # Both nil, and both SAID rather than left to look computed — see the
        # two sentences above. A zero a CA has been told about is a box to fill
        # in; a zero they have not is a figure they will file.
        # PASSED IN, never read here. `services/self_assessment_service` totals
        # the challans; this module derives nothing and a test walks its AST to
        # keep it that way. A caller that holds no challans passes nothing and
        # gets the nil the gap above explains.
        "self_assessment_tax_paise": int(self_assessment_tax_paise or 0),
        "interest_234a_paise": 0,
        "interest_234b_paise": 0,
        "interest_234c_paise": 0,
    }


#: The engine's key for a loss of the year, and the payload key of the head whose box it belongs to.
_LOSS_HEAD_KEYS = {"house_property": "house_property", "other_sources": "other_sources", "business": "business_income"}

#: What rule 12 of the Income-tax Rules 1962 says of a loss to be carried forward, for the two forms that take none (read 25-12-2026
#: in the stored Rules: clause (a)(ii) of sub-rule (1), and item (IH) of the proviso to clause (ca)).
_NO_LOSS_TO_CARRY = {
    "ITR-1": "rule 12(1)(a)(ii) of the Income-tax Rules 1962 gives ITR-1 to a person who \"does not have any brought forward loss "
             "or loss to be carried forward under the head\"",
    "ITR-4": "the proviso to rule 12(1)(ca) of the Income-tax Rules 1962 shuts ITR-4 to a person who \"has any brought forward "
             "loss or loss to be carried forward under any head of income\"",
}


def _takes_a_minus_figure(form: str, path: Optional[str], assessment_year: str) -> bool:
    """Whether the Department's schema lets this box hold a figure below nil: an integer field with no minimum, or one below nil."""
    if not path:
        return False
    try:
        leaf = resolve(form, path, assessment_year)
    except SchemaUnavailable:
        return False
    if not leaf or leaf.get("type") != "integer":
        return False
    floor = leaf.get("minimum")
    return not isinstance(floor, (int, float)) or floor < 0


def losses_of_the_year_in_their_own_box(form: str, computation: Optional[dict],
                                        assessment_year: str = LATEST_ASSESSMENT_YEAR) -> tuple[dict[str, int], list[str]]:
    """A loss of the year on a form with no line for one: the minus figure for the head's own box, and what the sheet says of it.

    ITR-2, 3, 5 and 6 take a loss of the year off BELOW the heads (Part B-TI's `CurrentYearLoss`), and their head boxes are nil
    where the head is a loss: `IncomeFromHP` carries "minimum": 0. ITR-1 and ITR-4 have no such line, and their House Property
    field takes one (`TotalIncomeChargeableUnHP` carries no minimum, and the two years before it `TotalIncomeOfHP` carries minus
    2,00,000, the most of it section 71(3A) sets off): the loss is keyed there as a minus figure, which is the commonest
    loss there is (the interest on a home loan for a house the client lives in). Until 25-12-2026 the sheet showed that box as
    nil with the loss on a line the form does not have, so a CA keying it left the loss out. Which box takes a minus figure is
    ASKED OF THE SCHEMA, never listed by form.

    Nothing is derived: the figure is the engine's own set-off, read off the computation's `current_year` lines.
    """
    mapping = mapping_for(form, assessment_year)
    if not mapping or "current_year_set_off" in mapping.paths:
        return {}, []
    by_words = {HEAD_WORDS[k]: (k, payload_key) for k, payload_key in _LOSS_HEAD_KEYS.items()}
    own_box: dict[str, int] = {}
    said: list[str] = []
    for line in ((computation or {}).get("current_year") or {}).get("lines") or []:
        words = str(line.get("head") or "")
        if words not in by_words:
            continue
        _, payload_key = by_words[words]
        set_off = sum(int(a.get("amount_paise") or 0) for a in line.get("against") or [])
        left = int(line.get("left_paise") or 0)
        if set_off > 0 and _takes_a_minus_figure(form, mapping.paths.get(payload_key), assessment_year):
            own_box[payload_key] = -set_off
            said.append(
                f"The {words} loss of {rupee_whole_text(set_off)} set off this year is on this sheet as a minus figure in the head's "
                f"own box: {form} has no separate line for a loss of the year, and the Department's schema lets that box take one.")
        elif set_off > 0:
            said.append(
                f"The {words} loss of {rupee_whole_text(set_off)} set off this year has no place on {form}: the form has no line "
                f"for a loss of the year, and the Department's schema lets the head's own box take no minus figure. Check that "
                f"{form} is the form for this client.")
        if left > 0 and form in _NO_LOSS_TO_CARRY:
            said.append(
                f"{rupee_whole_text(left)} of the {words} loss is left after the year's set-off. If it is to be carried forward, "
                f"{form} is not the form for this client: {_NO_LOSS_TO_CARRY[form]}.")
    return own_box, said


def keying_sheet(
    *,
    form: ITRForm,
    assessment_year: str,
    computation: Optional[dict],
    snapshot: Optional[dict] = None,
    self_assessment_tax_paise: int = 0,
    self_assessment_challan_count: int = 0,
) -> dict[str, Any]:
    """The whole sheet: every figure, its box, and what has no box.

    `gaps` is the honest half. A head the computation does not carry is simply
    absent from the sheet; a section this module could not place is NAMED; and
    where the schema has no field the placement itself says which of the two
    reasons applies — the form has no such box, or nobody has mapped it.
    """
    gaps: list[str] = []
    if not computation:
        return {
            "form": form, "assessment_year": assessment_year,
            "placements": [], "schema_is_verified": False,
            "notes": [], "gaps": [NO_COMPUTATION_STORED],
        }

    via, unplaced = chapter_vi_a_from_computation(computation)
    if unplaced:
        gaps.append(
            "No Schedule VI-A box is mapped for "
            + ", ".join(f"§{s}" for s in unplaced)
            + ". The figures are on the computation and have to be keyed by "
              "hand.")
    heads = income_heads_from_computation(computation)
    own_box, said_of_losses = losses_of_the_year_in_their_own_box(form, computation, assessment_year)
    heads.update({k: v for k, v in own_box.items() if k in heads})
    gaps.extend(said_of_losses)
    missing_heads = [k for k in INCOME_HEAD_KEYS if k not in heads]
    if missing_heads:
        gaps.append(
            "This computation records no figure for "
            + ", ".join(k.replace("_", " ") for k in missing_heads)
            + ", so those lines are not on the sheet. A firm, LLP or company "
              "is taxed on one figure and has no heads at all, which is the "
              "usual reason.")

    gaps.append(INTEREST_IS_NOT_ON_THE_COMPUTATION)
    # TWO SENTENCES, NOT ONE WITH A ZERO IN IT. "Nothing records a challan" and
    # "this is the total of the challans that are recorded" are different facts
    # and send a CA to different places; the count is what tells them apart,
    # never the amount — a challan recorded for nil is still a challan, and a
    # sheet reading "no challan is recorded" over a record somebody entered is
    # the kind of wrong that survives a review.
    if self_assessment_challan_count:
        gaps.append(SELF_ASSESSMENT_TAX_IS_THE_CHALLANS.format(
            count=self_assessment_challan_count))
    else:
        gaps.append(SELF_ASSESSMENT_TAX_HAS_NO_SOURCE)

    payload = build_itr_payload(
        form=form, assessment_year=assessment_year,
        income_heads_paise=heads, chapter_vi_a_paise=via,
        **tax_figures_from_computation(
            computation, snapshot or {},
            self_assessment_tax_paise=self_assessment_tax_paise))
    placements = itr_field_placements(payload)
    unmapped = [p["label"] for p in placements if p["not_mapped"]]
    if unmapped:
        gaps.append(
            "No field path is mapped on this form for "
            + ", ".join(unmapped)
            + ". That is work outstanding here, NOT a statement that the form "
              "has no box — find the field in the Department's utility and key "
              "it by hand.")
    return {
        "form": payload.form,
        "assessment_year": payload.assessment_year,
        "placements": placements,
        "schema_is_verified": payload.schema_is_verified,
        "notes": list(payload.notes),
        "gaps": gaps,
    }
