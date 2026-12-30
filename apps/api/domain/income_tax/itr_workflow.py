"""
ITR Preparation Workflow — Draft → Review → Partner Review → Ready for Filing → Filed.

THREE KINDS OF RETURN, and the rules over them are not written here either:
`domain/income_tax/return_type.py` holds the s. 139(1) / s. 139(5) / s. 139(8A)
vocabulary, the two windows and s. 140B's additional-tax bands. Until migration
381 this table had no column saying which kind a filing was, and migration
319's UNIQUE could not have held a second return beside the original anyway —
so a revised return, which is an ordinary week's work, had nowhere to go.

ALL SEVEN FORMS, and the list is not written here (IT-23). `itr_json.ITR_FORMS`
is derived from the `ITRForm` Literal that `itr_json`'s own field mappings and
`itr_schema.SCHEMA_FILES` are keyed on, so a form this module accepts is one the
product can actually map and validate. This docstring used to say "Supports
ITR-3, ITR-5, ITR-6, ITR-7" and the filing screen offered exactly those four —
so a SALARIED client (ITR-1/ITR-2) or a PRESUMPTIVE one (ITR-4) could not have a
filing record created at all, which is most of a typical practice's ITR volume,
while the mappings and the committed schemas for all seven sat unused.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
All filing workflow transitions require explicit CA confirmation.
IT Act 1961 — Section 139 (Return of Income), Section 140 (Verification of Return).
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from domain.income_tax import return_type as RT
from core import db_provider
from core.db_provider import privileged_for

_logger = logging.getLogger("caflow.itr.workflow")
_USE_MOCK = not os.environ.get("SUPABASE_URL")

_MOCK_FILINGS: dict[str, dict] = {}
_MOCK_VERSIONS: dict[str, list] = {}

# Valid workflow transitions
_TRANSITIONS: dict[str, list[str]] = {
    "draft":             ["review"],
    "review":            ["draft", "partner_review"],
    "partner_review":    ["review", "ready_for_filing"],
    "ready_for_filing":  ["filed"],
    "filed":             [],  # Terminal — immutable
}

#: The states from which a filing may become `filed`, DERIVED from the table
#: above rather than restated. `record_filing_acknowledgement` used to write
#: `status = "filed"` with no read of the current status at all, so a DRAFT
#: could be marked filed — past the review and the partner review the workflow
#: exists to require, and past the tax screen's own promise that partner review
#: is mandatory before Ready for Filing (IT-23).
_MAY_BECOME_FILED: frozenset[str] = frozenset(
    s for s, nxt in _TRANSITIONS.items() if "filed" in nxt)
#: The same set for a reader outside this module (the filing walk-through's record step checks it before it records).
MAY_BECOME_FILED = _MAY_BECOME_FILED


class ITRWorkflowError(ValueError):
    """A refusal the CA should see as a refusal, not as a 500.

    A ValueError so every existing `except ValueError` in the routers keeps
    answering 400 — this only names the kind.
    """


_supabase = db_provider.request_db


def supported_forms() -> tuple[str, ...]:
    """The forms a filing may be created for — `itr_json`'s list, not a copy."""
    from domain.income_tax.itr_json import ITR_FORMS
    return ITR_FORMS


def validated_form(itr_form: str) -> str:
    """The form as the product spells it, or a refusal naming the seven.

    Case- and space-tolerant on the way in ("itr-4", " ITR-4 ") because a CA
    types it, and CANONICAL on the way out, because the value is stored and
    then filtered on: two spellings of one form read as two forms once
    `itr_filings` holds both.
    """
    canonical = (itr_form or "").strip().upper()
    forms = supported_forms()
    if canonical not in forms:
        raise ITRWorkflowError(
            f"{itr_form!r} is not an ITR form this product prepares. "
            f"Choose one of: {', '.join(forms)}.")
    return canonical


def _earlier_receipt(firm_id: str, return_type: str,
                     original_filing_id: str | None,
                     acknowledgement_number: str | None,
                     filing_date: str | None) -> tuple[str | None, str | None]:
    """The earlier return's receipt, SERVED where we hold it and refused where
    nobody does (migration 381).

    s. 139(5) reaches a person "having furnished a return", and both the
    revised return and ITR-U carry the earlier receipt's number and date as
    fields of their own — a return without them cannot be filed. So they are
    required on those two kinds.

    Where the caller names an `original_filing_id` this product prepared and
    that filing carries an acknowledgement, it is READ off that row rather than
    re-typed — the same reasoning `domain/tds/deductor.resolve` gives for the
    TAN. A value the caller supplied still wins, because a CA correcting a
    mis-keyed acknowledgement must be able to.
    """
    if return_type not in RT.NEEDS_THE_EARLIER_RECEIPT:
        # Meaningless on an original, and stored as absent rather than as
        # whatever a caller happened to send.
        return None, None
    ack = (acknowledgement_number or "").strip() or None
    when = (filing_date or "").strip() or None
    if (not ack or not when) and original_filing_id:
        earlier = get_filing(firm_id, str(original_filing_id)) or {}
        ack = ack or (earlier.get("acknowledgement_number") or None)
        when = when or (str(earlier["filing_date"])[:10]
                        if earlier.get("filing_date") else None)
    missing = [name for name, value in
               (("acknowledgement number", ack), ("filing date", when))
               if not value]
    if missing:
        raise ITRWorkflowError(
            f"A {return_type} return under {RT.SECTION_FOR_TYPE[return_type]} "
            f"re-declares a year already declared, and the form carries the "
            f"earlier return's receipt. Missing: {', '.join(missing)}. Give "
            f"them, or name the original filing prepared here.")
    return ack, when


def create_itr_filing(
    firm_id: str,
    client_id: str,
    financial_year: str,
    assessment_year: str,
    itr_form: str,
    created_by: str,
    computation_snapshot_id: str | None = None,
    notes: str | None = None,
    return_type: str = "original",
    original_filing_id: str | None = None,
    original_acknowledgement_number: str | None = None,
    original_filing_date: str | None = None,
) -> dict:
    itr_form = validated_form(itr_form)
    kind = RT.validated_return_type(return_type)
    if kind == "original":
        original_filing_id = None
    ack, ack_date = _earlier_receipt(
        firm_id, kind, original_filing_id,
        original_acknowledgement_number, original_filing_date)
    if _USE_MOCK:
        row: dict = {
            "id": str(uuid4()),
            "firm_id": firm_id,
            "client_id": client_id,
            "financial_year": financial_year,
            "assessment_year": assessment_year,
            "itr_form": itr_form,
            "status": "draft",
            "return_type": kind,
            "original_filing_id": original_filing_id,
            "original_acknowledgement_number": ack,
            "original_filing_date": ack_date,
            "computation_snapshot_id": computation_snapshot_id,
            "notes": notes,
            "created_by": created_by,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        _MOCK_FILINGS[row["id"]] = row
        return row

    sb = _supabase()
    row = {
        "firm_id": firm_id,
        "client_id": client_id,
        "financial_year": financial_year,
        "assessment_year": assessment_year,
        "itr_form": itr_form,
        "status": "draft",
        "return_type": kind,
        "original_filing_id": original_filing_id,
        "original_acknowledgement_number": ack,
        "original_filing_date": ack_date,
        "computation_snapshot_id": computation_snapshot_id,
        "notes": notes,
        "created_by": created_by,
    }
    res = sb.table("itr_filings").insert(row).execute()
    return res.data[0] if res.data else row


def already_furnished_updated_return(firm_id: str, client_id: str,
                                     financial_year: str,
                                     exclude_filing_id: str | None = None
                                     ) -> Optional[str]:
    """The sentence to WARN with where an updated return has already been
    furnished for this year, or None.

    s. 139(8A)'s proviso bars a SECOND updated return for an assessment year.
    That bar is about a return FURNISHED, not a draft being prepared, which is
    why migration 381 puts no unique index on it — a constraint cannot see the
    difference and would refuse a CA who deleted a draft and started again.

    A WARNING rather than a refusal, and that is deliberate. The bar has
    provisos this product cannot evaluate, the portal enforces it anyway, and
    the cost of being wrong runs the two ways round: refusing wrongly stops a
    CA doing lawful work in the product at all, while allowing wrongly costs a
    portal rejection they see immediately.
    """
    rows = list_itr_filings(firm_id, client_id)
    for f in rows:
        if str(f.get("id")) == str(exclude_filing_id or ""):
            continue
        if (f.get("financial_year") == financial_year
                and (f.get("return_type") or "original") == "updated"
                and f.get("status") == "filed"):
            return (
                f"An updated return for FY {financial_year} is already recorded "
                f"as filed"
                + (f" (acknowledgement {f['acknowledgement_number']})"
                   if f.get("acknowledgement_number") else "")
                + ". s. 139(8A) bars a second updated return for an assessment "
                  "year — check before furnishing this one.")
    return None


def list_itr_filings(firm_id: str, client_id: str) -> list[dict]:
    if _USE_MOCK:
        return [f for f in _MOCK_FILINGS.values()
                if f["firm_id"] == firm_id and f["client_id"] == client_id]
    sb = _supabase()
    res = sb.table("itr_filings").select("*").eq("firm_id", firm_id).eq(
        "client_id", client_id
    ).order("created_at", desc=True).execute()
    return res.data or []


def get_filing(firm_id: str, filing_id: str) -> dict | None:
    """Fetch a single ITR filing by id, scoped to firm_id. Used by the
    router to resolve the filing's client before checking assignment scope."""
    if _USE_MOCK:
        f = _MOCK_FILINGS.get(filing_id)
        return f if f and f.get("firm_id") == firm_id else None
    sb = _supabase()
    res = sb.table("itr_filings").select("*").eq(
        "id", filing_id
    ).eq("firm_id", firm_id).execute()
    return res.data[0] if res.data else None


def _pinned_snapshot_is_unreviewed(firm_id: str, filing: dict) -> Optional[str]:
    """The refusal sentence, or None (IT-30).

    `itr_filings.computation_snapshot_id` PINS the computation a return is
    built on. Nothing read it. So a filing walked draft → review →
    partner_review → ready_for_filing → filed while the computation behind it
    sat at status "draft" for ever — which it did for every snapshot in the
    product, because `POST /api/itr/snapshots/{id}/review` had no caller at all
    and the only path to "reviewed" was unreachable.

    A FILING THAT PINS NOTHING IS ALLOWED THROUGH, and named rather than
    refused. `computation_snapshot_id` is nullable and always has been: a CA
    who computed outside this product and is recording the return here has no
    snapshot to pin, and refusing them would make the pin mandatory by
    accident. What is refused is the case where a snapshot IS pinned and has
    not been checked — the return is built on a computation nobody has signed
    off, and the CA can sign it off in one click on the computation screen.
    """
    snapshot_id = (filing or {}).get("computation_snapshot_id")
    if not snapshot_id:
        return None
    snapshot = _snapshot_status(firm_id, str(snapshot_id))
    if snapshot is None:
        # The pin points at a row this firm cannot see. Not this function's
        # refusal to make — the FK and RLS are — so it does not invent one.
        return None
    if snapshot == "reviewed":
        return None
    return (
        f"This filing is built on computation snapshot {snapshot_id}, which is "
        f"still '{snapshot}'. Mark the computation reviewed on the Tax "
        "Computation screen before moving the filing on — a return cannot be "
        "reviewed while the figures behind it have not been."
    )


def _snapshot_status(firm_id: str, snapshot_id: str) -> Optional[str]:
    """The pinned snapshot's status, or None where there is no such row."""
    from domain.income_tax import computation_workspace as cw
    if _USE_MOCK:
        snap = cw._MOCK_SNAPSHOTS.get(snapshot_id)
        return str(snap.get("status")) if snap else None
    rows = (_supabase().table("tax_computation_snapshots").select("status")
            .eq("id", snapshot_id).eq("firm_id", firm_id).limit(1)
            .execute().data) or []
    return str(rows[0].get("status")) if rows else None


def _the_updated_row(res, what: str) -> dict:
    """The row an update returned, or a refusal when it matched none.

    An update that matched no row is not a success with nothing to show: the filing was removed in the meantime, or the
    caller's row security refused to let them change it, and PostgREST answers both with an empty list. Answering `{}` as a
    success told the screen the return had moved, and let the acknowledgement path go on to close the calendar's
    obligation for a return that was never marked filed."""
    rows = getattr(res, "data", None) or []
    if not rows:
        raise ITRWorkflowError(
            f"Could not {what} this filing: it may have been removed, or your access does not let you change it. "
            "Nothing was changed.")
    return rows[0]


def _where_the_status_went(sb, res, firm_id: str, filing_id: str, current: str):
    """(status, acknowledgement number) now on file when an update conditional on `current` matched no row because somebody else moved the
    filing first, else None (the row is gone, or its status is still `current` and something else refused the write)."""
    if getattr(res, "data", None):
        return None
    rows = sb.table("itr_filings").select("status, acknowledgement_number").eq("id", filing_id).eq("firm_id", firm_id).limit(1).execute().data or []
    if rows and (rows[0].get("status") or "") != current:
        return rows[0].get("status") or "", rows[0].get("acknowledgement_number")
    return None


def _refuse_a_step_from_a_moved_status(sb, res, firm_id: str, filing_id: str, current: str) -> None:
    """Raise, in words, when the step that was just taken matched no row because the status it started from had moved (POST-A-367)."""
    moved = _where_the_status_went(sb, res, firm_id, filing_id, current)
    if moved:
        raise ValueError(
            f"This return was moved from '{current}' to '{moved[0]}' while you were working on it. "
            "Reload it and take the step again from there. Nothing was changed.")


def pin_computation(firm_id: str, filing_id: str, snapshot_id: str) -> dict:
    """Pin a saved computation to a filing that has none (POST-A-368). The pin is the record of what a return was built on, so it is set once and
    never replaced: the update names the empty pin as its condition, and a filing that already has one is refused in words."""
    if _USE_MOCK:
        filing = _MOCK_FILINGS.get(filing_id)
        if not filing or filing.get("firm_id") != firm_id:
            raise ITRWorkflowError("Filing not found")
        if filing.get("computation_snapshot_id"):
            raise ITRWorkflowError("This return is already built on a saved computation, and that is not changed once it is set.")
        filing["computation_snapshot_id"] = snapshot_id
        filing["updated_at"] = datetime.now(timezone.utc).isoformat()
        return filing
    sb = _supabase()
    res = sb.table("itr_filings").update({
        "computation_snapshot_id": snapshot_id, "updated_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", filing_id).eq("firm_id", firm_id).is_("computation_snapshot_id", "null").execute()
    if not (res.data or []):
        existing = get_filing(firm_id, filing_id)
        if existing and existing.get("computation_snapshot_id"):
            raise ITRWorkflowError("This return is already built on a saved computation, and that is not changed once it is set.")
        raise ITRWorkflowError("Could not pin the computation to this filing: it may have been removed, or your access does not let you change it. "
                               "Nothing was changed.")
    return res.data[0]


def set_verification(firm_id: str, filing_id: str, how: str | None, on: str | None) -> dict:
    """Store how and when a filed return was verified, or clear both (POST-A-908). The rule is `return_verification`'s and is asked before
    this; the update names what was read as its condition, so two people recording at once do not write over each other."""
    from domain.day_text import day_text
    stamp = datetime.now(timezone.utc).isoformat()
    if _USE_MOCK:
        filing = _MOCK_FILINGS.get(filing_id)
        if not filing or filing.get("firm_id") != firm_id:
            raise ITRWorkflowError("Filing not found")
        filing.update({"verified_how": how, "verified_on": on, "updated_at": stamp})
        return filing
    sb = _supabase()
    q = sb.table("itr_filings").update({"verified_how": how, "verified_on": on, "updated_at": stamp}).eq(
        "id", filing_id).eq("firm_id", firm_id).eq("status", "filed")
    res = (q.is_("verified_on", "null") if on else q.not_.is_("verified_on", "null")).execute()
    if not (res.data or []):
        now = get_filing(firm_id, filing_id) or {}
        if on and now.get("verified_on"):
            raise ITRWorkflowError(f"This return was recorded as verified on {day_text(now['verified_on'])} just now. Nothing was changed.")
    return _the_updated_row(res, "record the verification on" if on else "take back the verification of")


def _not_filed_by_a_transition(new_status: str) -> None:
    """Refuse the one step the state machine permits but a transition may not take: becoming `filed`.

    Asked AFTER the table has judged the step, so a skip (draft straight to filed) is still refused as the skip it is
    and only the legitimate move from ready-for-filing reaches this sentence."""
    if new_status == "filed":
        raise ITRWorkflowError(
            "A return is marked filed by recording its acknowledgement: enter the acknowledgement number and the date "
            "it was filed on the income-tax portal.")


def transition_itr_status(
    firm_id: str,
    filing_id: str,
    new_status: str,
    actor_id: str,
    notes: str | None = None,
) -> dict:
    """
    Move ITR filing through workflow. Validates transition is allowed.

    THE LAST STEP IS NOT A TRANSITION. A return becomes `filed` when its acknowledgement is recorded
    (`record_filing_acknowledgement`), because "filed" is a fact about what the portal did and the number and the date
    are the proof. This used to take `new_status="filed"` like any other step, and the filing screen offered it ("Move
    to Filed" beside the acknowledgement form): the return went terminal with no acknowledgement and no date, and
    the acknowledgement could never be recorded afterwards, since a filed return is refused a second one. The table
    below still lists `filed` as what `ready_for_filing` leads to, because the acknowledgement path derives which states
    may become filed from it.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    if _USE_MOCK:
        filing = _MOCK_FILINGS.get(filing_id)
        if not filing:
            raise ValueError("Filing not found")
        allowed = _TRANSITIONS.get(filing["status"], [])
        if new_status not in allowed:
            raise ValueError(f"Cannot transition from '{filing['status']}' to '{new_status}'")
        _not_filed_by_a_transition(new_status)
        if filing["status"] == "draft":
            unreviewed = _pinned_snapshot_is_unreviewed(firm_id, filing)
            if unreviewed:
                raise ValueError(unreviewed)
        filing["status"] = new_status
        filing["updated_at"] = datetime.now(timezone.utc).isoformat()
        if new_status == "review":
            filing["reviewed_by"] = actor_id
            filing["reviewed_at"] = datetime.now(timezone.utc).isoformat()
        elif new_status == "partner_review":
            filing["partner_reviewed_by"] = actor_id
            filing["partner_reviewed_at"] = datetime.now(timezone.utc).isoformat()
        return filing

    sb = _supabase()
    existing = sb.table("itr_filings").select(
        "status, computation_snapshot_id"
    ).eq("id", filing_id).eq("firm_id", firm_id).maybe_single().execute()
    if not existing.data:
        raise ValueError("Filing not found")

    current = existing.data["status"]
    allowed = _TRANSITIONS.get(current, [])
    if new_status not in allowed:
        raise ValueError(f"Cannot transition from '{current}' to '{new_status}'")
    _not_filed_by_a_transition(new_status)

    # ONLY ON THE WAY OUT OF DRAFT. Once a filing is in review the snapshot
    # question has been answered, and re-asking it would block the
    # review → draft step a reviewer uses to send a return back.
    if current == "draft":
        unreviewed = _pinned_snapshot_is_unreviewed(firm_id, existing.data)
        if unreviewed:
            raise ValueError(unreviewed)

    update: dict = {
        "status": new_status,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if notes:
        update["notes"] = notes
    if new_status == "review":
        update["reviewed_by"] = actor_id
        update["reviewed_at"] = datetime.now(timezone.utc).isoformat()
    elif new_status == "partner_review":
        update["partner_reviewed_by"] = actor_id
        update["partner_reviewed_at"] = datetime.now(timezone.utc).isoformat()

    # The status read above is the update's condition (POST-A-367): a step taken from a status somebody else has just changed would
    # otherwise overwrite it, and the case that matters is a return that was recorded as filed in the same moment.
    res = sb.table("itr_filings").update(update).eq("id", filing_id).eq(
        "firm_id", firm_id
    ).eq("status", current).execute()
    _refuse_a_step_from_a_moved_status(sb, res, firm_id, filing_id, current)
    return _the_updated_row(res, "move the return on")


def save_itr_version(
    firm_id: str,
    filing_id: str,
    json_payload: dict,
    created_by: str,
) -> dict:
    """Save an immutable JSON snapshot of the ITR payload."""
    if _USE_MOCK:
        versions = _MOCK_VERSIONS.setdefault(filing_id, [])
        version_num = len(versions) + 1
        ver = {
            "id": str(uuid4()),
            "firm_id": firm_id,
            "itr_filing_id": filing_id,
            "version": version_num,
            "json_payload": json_payload,
            "created_by": created_by,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        versions.append(ver)
        return ver

    sb = _supabase()
    # F4 fix: verify the filing itself belongs to this firm before touching its
    # version history at all -- without this, a firm that merely knew/guessed
    # another firm's filing_id could both read that firm's version count and
    # insert a version row against its filing_id (matches the ownership check
    # transition_itr_status already does above; a version has no owner of its
    # own, so a firm_id-only filter on itr_filing_versions isn't enough).
    filing = sb.table("itr_filings").select("id").eq("id", filing_id).eq(
        "firm_id", firm_id
    ).maybe_single().execute()
    if not filing.data:
        raise ValueError("Filing not found")

    existing = sb.table("itr_filing_versions").select("version").eq(
        "itr_filing_id", filing_id
    ).execute()
    version_num = (max((r["version"] for r in existing.data), default=0) + 1) if existing.data else 1

    row = {
        "firm_id": firm_id,
        "itr_filing_id": filing_id,
        "version": version_num,
        "json_payload": json_payload,
        "created_by": created_by,
    }
    res = privileged_for(sb).table("itr_filing_versions").insert(row).execute()
    return res.data[0] if res.data else row


def record_filing_acknowledgement(
    firm_id: str,
    filing_id: str,
    acknowledgement_number: str,
    filing_date: str,
    actor_id: str,
) -> dict:
    """
    Record ITR filing acknowledgement after CA submits on portal.

    THE STATE MACHINE APPLIES HERE TOO (IT-23). This wrote `status = "filed"`
    with no read of the current status, so a DRAFT could be marked filed —
    past the review and the partner review `_TRANSITIONS` exists to require,
    and past the tax screen's own promise that partner review is mandatory
    before Ready for Filing. The permitted states are DERIVED from that table,
    not restated, so a change to the workflow reaches this path too.

    An ALREADY-FILED return is refused rather than silently overwritten: the
    acknowledgement number is a fact about what the portal did, and quietly
    replacing one loses the record of the first filing. The refusal names the
    number on file so the CA can see whether it actually differs. Correcting a
    genuinely mistyped acknowledgement, and recording a §139(5) revised return
    beside its original, both need a path this does not have — see IT-23's
    remaining half.

    # CA REVIEW REQUIRED — This must only be called after CA manually files on Income Tax Portal
    """
    def _refuse(current: str, existing_ack) -> None:
        if current == "filed":
            raise ITRWorkflowError(
                "This return is already recorded as filed"
                + (f" under acknowledgement {existing_ack}" if existing_ack else "")
                + ". Recording a second acknowledgement would overwrite what the "
                  "portal did the first time.")
        raise ITRWorkflowError(
            f"This return is '{current}'. An acknowledgement can only be recorded "
            f"once it is {' or '.join(sorted(_MAY_BECOME_FILED))} — the review and "
            f"partner review come first.")

    if _USE_MOCK:
        filing = _MOCK_FILINGS.get(filing_id)
        if not filing:
            raise ITRWorkflowError("Filing not found")
        if filing.get("status") not in _MAY_BECOME_FILED:
            _refuse(filing.get("status") or "", filing.get("acknowledgement_number"))
        filing["acknowledgement_number"] = acknowledgement_number
        filing["filing_date"] = filing_date
        filing["status"] = "filed"
        filing["updated_at"] = datetime.now(timezone.utc).isoformat()
        return filing

    sb = _supabase()
    existing = sb.table("itr_filings").select(
        "status, acknowledgement_number"
    ).eq("id", filing_id).eq("firm_id", firm_id).limit(1).execute()
    rows = existing.data or []
    if not rows:
        raise ITRWorkflowError("Filing not found")
    current = rows[0].get("status") or ""
    if current not in _MAY_BECOME_FILED:
        _refuse(current, rows[0].get("acknowledgement_number"))

    # The update names the status that was just read as its condition (POST-A-367): two submits at the same moment both pass the read
    # above, and without the condition the second would overwrite the first's acknowledgement number and date with its own, which is
    # exactly what the refusal above exists to prevent. Whoever loses the race matches no row and is told what is on file.
    res = sb.table("itr_filings").update({
        "acknowledgement_number": acknowledgement_number,
        "filing_date": filing_date,
        "status": "filed",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", filing_id).eq("firm_id", firm_id).eq("status", current).execute()
    moved = _where_the_status_went(sb, res, firm_id, filing_id, current)
    if moved:
        _refuse(*moved)
    return _the_updated_row(res, "record the acknowledgement on")
