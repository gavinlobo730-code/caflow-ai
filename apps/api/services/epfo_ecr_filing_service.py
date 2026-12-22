"""
Reading and writing what the CA filed with EPFO, so the sequence can be known.

WHAT THIS IS FOR

`domain/payroll/ecr_sequence.py` decides which returns a wage month still needs
and what is blocking it. It is pure: it takes months and filings and returns an
answer. This module is the only thing that turns database rows into those
inputs, and the only thing that writes a filing down.

WHY THE CA TYPES THIS IN

There is no EPFO API. None — not for ECR upload, not for challan generation, not
for UAN allotment (docs/compliance/04-mca-epfo-esic.md; the clearest evidence is
a documented case of an employer driving the portal with RPA). So the product
cannot observe that a return was filed. It can only be told.

That makes the recording step the load-bearing one. A CA who never records a
filing sees every month as outstanding, which is annoying but safe. A CA who
records one that did not happen sees a month as clear that the portal will
block, which is the failure this whole feature exists to prevent — so
`record_filing` writes what it is told and never infers a filing from anything
else happening, and in particular NOT from a run being finalised. Finalising a
run closes the books; it does not upload anything.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing in this module transmits
# anything to EPFO. It records what a human did on the portal, after they did it.
"""
from __future__ import annotations

import logging
from typing import Optional

from core.ist_clock import ist_now, ist_today
from domain.payroll import ecr_sequence as seq
from core.db_provider import privileged_for
from core.observability import capture_soft_failure

_logger = logging.getLogger("caflow.epfo_ecr")

# The table name is written out in full at every call site rather than held in a
# constant here. tests/test_backend_columns_exist_pg.py reads table and column
# names as source text and cannot follow a variable, so a constant would hide
# every column on this table from the check that catches a rename breaking a
# query. Two extra characters of typing against a silent class of bug.

#: Run statuses that mean a wage month's figures are settled and the month is
#: therefore one EPFO expects a return for. A draft run is not a month that is
#: outstanding at the portal — nothing has been closed yet.
FINALISED_RUN_STATUSES = ("finalized", "paid")


class ECRFilingError(ValueError):
    """A filing that cannot be recorded as given."""


def _member_rows(members) -> list[dict]:
    return [m.as_dict() for m in (members or [])]


def _members_from_row(raw) -> tuple[seq.FiledMember, ...]:
    """Rehydrate the frozen figures, skipping anything malformed.

    Skipping rather than raising: this is read on every ECR build, and one bad
    member entry must not make a client's whole filing history unreadable. A
    skipped member reads as "not on any approved return", which recommends a
    Supplementary — the safe direction, since filing a Supplementary for a
    member already on the Regular is visible at the portal, while omitting one
    is not.
    """
    out: list[seq.FiledMember] = []
    for m in (raw or []):
        if not isinstance(m, dict):
            continue
        uan = str(m.get("uan") or "").strip()
        if not uan:
            continue
        try:
            out.append(seq.FiledMember(
                uan=uan,
                epf_wages=int(m.get("epf_wages") or 0),
                epf_contribution=int(m.get("epf_contribution") or 0),
                eps_contribution=int(m.get("eps_contribution") or 0)))
        except (TypeError, ValueError) as unreadable:
            # A member of a recorded filing whose figures are not whole numbers was not written by this product's ECR build, which
            # stores integers. The member is left out of the comparison, and that is said, because a member missing from it can hide
            # a gap in the sequence. The UAN is not sent with the report (POST-A-505).
            capture_soft_failure(unreadable, operation="epfo_ecr.filed_member_unreadable")
            continue
    return tuple(out)


def members_from_ecr(ecr) -> tuple[seq.FiledMember, ...]:
    """The three comparable figures off a built ECRFile.

    Taken from the file that is about to be uploaded rather than from the
    payslips, so what gets frozen is what was actually filed. The two agree
    today; if they ever stop agreeing, the file is the thing EPFO holds.

    `epf_contribution` is the file's column 7, the employee's share alone (POST-A-517); see domain/payroll/ecr_sequence.FiledMember
    for what a row frozen before that change holds.
    """
    return tuple(seq.FiledMember(
        uan=m.uan, epf_wages=m.epf_wages,
        epf_contribution=m.epf_contribution,
        eps_contribution=m.eps_contribution) for m in ecr.members)


def read_filings(db, *, firm_id: str, client_id: str) -> list[seq.RecordedFiling]:
    """Every live filing recorded for a client, as the domain's own type."""
    if not db or not client_id:
        return []
    rows = (privileged_for(db).table("epfo_ecr_filings")
            .select("wage_month, return_type, status, members, declared_kind")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .is_("deleted_at", "null")
            .execute().data) or []
    return [seq.RecordedFiling(
        wage_month=str(r.get("wage_month") or ""),
        return_type=str(r.get("return_type") or ""),
        status=str(r.get("status") or ""),
        members=_members_from_row(r.get("members")),
        declared=str(r["declared_kind"]) if r.get("declared_kind") in seq.DECLARED_KINDS else None) for r in rows]


def settled_filing_for_month(db, *, firm_id: str, client_id: str, wage_month: str) -> Optional[dict]:
    """The latest live APPROVED return recorded for a wage month, as a plain row, or None.

    What the hand-off panel shows as "recorded as filed". It asks for the APPROVED row only, and the caller asks it only when the
    month needs nothing further: a Regular that is submitted but not approved still blocks the next month, and the form that records
    the approval has to stay on the screen until it is. (The hand-off used to build this by calling `.get` on the dataclasses
    `read_filings` returns, which raised the moment any filing was recorded for the client, so its panel could never show one.)
    """
    if not db or not client_id or not seq.is_month(wage_month):
        return None
    rows = (privileged_for(db).table("epfo_ecr_filings")
            .select("id, wage_month, return_type, status, return_file_id, trrn, submitted_on, approved_on")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("wage_month", wage_month).eq("status", seq.APPROVED)
            .is_("declared_kind", "null").is_("deleted_at", "null")
            .order("approved_on", desc=True).order("id", desc=True)
            .limit(1).execute().data) or []
    return dict(rows[0]) if rows else None


def finalised_months(db, *, firm_id: str, client_id: str) -> list[str]:
    """Wage months this client has a finalised or paid run for.

    One half of what "outstanding" rests on; the other is the months the CA
    declared (`declare_month`). A month in neither will still block the upload,
    and callers surface that rather than presenting an empty list as "nothing
    owing" — see Sequence.note.
    """
    if not db or not client_id:
        return []
    rows = (privileged_for(db).table("payroll_runs").select("month, status")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .in_("status", list(FINALISED_RUN_STATUSES))
            .execute().data) or []
    return sorted({str(r.get("month") or "") for r in rows
                   if seq.is_month(r.get("month"))})


def latest_unreleased_month(db, *, firm_id: str, client_id: str) -> Optional[str]:
    """The most recent wage month with a DRAFT or REVIEW run, or None.

    apex-payroll-yearend-11. `finalised_months` answering `[]` is genuinely
    ambiguous: it is what a client with no payroll run of any status looks
    like, and it is also what a client with a draft sitting right there on the
    Month selector looks like — "no month has been run here yet" is honest
    about the first and misleading about the second, since a run genuinely
    exists. This is the one extra fact `outstanding_note` needs to tell them
    apart; it names no return type and decides nothing about EPFO's sequence,
    which stays exactly `finalised_months`'s question.
    """
    if not db or not client_id:
        return None
    rows = (privileged_for(db).table("payroll_runs").select("month, status")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .not_.in_("status", list(FINALISED_RUN_STATUSES))
            .execute().data) or []
    months = {str(r.get("month") or "") for r in rows if seq.is_month(r.get("month"))}
    return max(months) if months else None


def record_filing(
    db, *, firm_id: str, client_id: str, wage_month: str, return_type: str,
    status: str = seq.SUBMITTED, submitted_on: Optional[str] = None,
    approved_on: Optional[str] = None, trrn: Optional[str] = None,
    return_file_id: Optional[str] = None,
    run_id: Optional[str] = None, members=(), recorded_by: Optional[str] = None,
) -> dict:
    """Write down a return the CA filed at the portal.

    `return_file_id` is the RETURN's own reference, the one the portal gives when the file passes its checks; `trrn` is the
    CHALLAN's, issued when the dues are prepared for payment after the return is approved (migration 769, POST-A-518).

    Refuses before it writes rather than letting the CHECK constraints do it, so
    the CA gets a sentence about EPFO instead of a Postgres error — the same
    reason models/common wraps a database refusal.

    Updating in place on (client_id, wage_month, 'regular') is deliberate and
    only applies to a Regular: recording the submission and then the approval is
    two entries about ONE return, and the partial unique index would reject the
    second anyway. A Supplementary or a Revised is a new row every time, because
    a month can genuinely need several of either.
    """
    if not seq.is_month(wage_month):
        raise ECRFilingError(
            f"{wage_month!r} is not a wage month. Use YYYY-MM — the month whose "
            f"contributions the return reports, not the month you filed it in.")
    if return_type not in (seq.REGULAR, seq.SUPPLEMENTARY, seq.REVISED):
        raise ECRFilingError(
            f"{return_type!r} is not an EPFO return type. It is one of "
            f"{seq.REGULAR} (every active member for the month), "
            f"{seq.SUPPLEMENTARY} (members registered after the Regular was "
            f"approved) or {seq.REVISED} (figures already submitted, corrected).")
    if status not in (seq.SUBMITTED, seq.APPROVED):
        raise ECRFilingError(
            f"{status!r} is not a filing state. A return is {seq.SUBMITTED} "
            f"until EPFO validates it and {seq.APPROVED} after — and only an "
            f"approved return clears the month for the next one.")

    submitted = submitted_on or ist_today().isoformat()
    if status == seq.APPROVED and not approved_on:
        # An approved return needs a date; defaulting it to the submission date
        # is the honest fallback for a CA recording both at once, and the CHECK
        # would otherwise refuse the row with nothing useful to say.
        approved_on = submitted
    if approved_on and approved_on < submitted:
        raise ECRFilingError(
            "A return cannot be approved before it was submitted.")

    row = {
        "firm_id": firm_id, "client_id": client_id, "wage_month": wage_month,
        "return_type": return_type, "status": status,
        "submitted_on": submitted, "members": _member_rows(members),
    }
    if approved_on:
        row["approved_on"] = approved_on
    if trrn:
        row["trrn"] = str(trrn).strip()
    if return_file_id and str(return_file_id).strip():
        row["return_file_id"] = str(return_file_id).strip()
    if run_id:
        row["run_id"] = run_id
    if recorded_by:
        row["recorded_by"] = recorded_by

    if return_type == seq.REGULAR:
        existing = (privileged_for(db).table("epfo_ecr_filings").select("id, declared_kind")
                    .eq("client_id", client_id).eq("wage_month", wage_month)
                    .eq("return_type", seq.REGULAR)
                    .is_("deleted_at", "null")
                    .limit(1).execute().data) or []
        if existing and existing[0].get("declared_kind"):
            raise ECRFilingError(
                f"{wage_month} is declared as {seq.DECLARED_KINDS[existing[0]['declared_kind']]['label'].lower()}. Withdraw that declaration "
                "under Outputs before recording a return prepared here for the same month.")
        if existing:
            privileged_for(db).table("epfo_ecr_filings").update(row).eq("id", existing[0]["id"]).execute()
            row["id"] = existing[0]["id"]
            return row

    inserted = (privileged_for(db).table("epfo_ecr_filings").insert(row).execute().data) or []
    if inserted and inserted[0].get("id"):
        row["id"] = inserted[0]["id"]
    return row


def declare_month(
    db, *, firm_id: str, client_id: str, wage_month: str, kind: str, done: bool, done_on: Optional[str] = None,
    return_file_id: Optional[str] = None, trrn: Optional[str] = None, recorded_by: Optional[str] = None,
) -> dict:
    """Write down a wage month that was not run here (POST-B-165): its payroll was run elsewhere, or it had no employees.

    It is the CA's statement and is stored as one, with no run and no members. Declaring the same month again replaces what was said, which is how
    a pending month becomes done. A month that WAS run here is refused: its return is recorded on the File tab, from the file itself."""
    if not seq.is_month(wage_month):
        raise ECRFilingError(f"{wage_month!r} is not a wage month. Use YYYY-MM, for example 2026-04.")
    if kind not in seq.DECLARED_KINDS:
        raise ECRFilingError("Say whether the month was run elsewhere or had no employees.")
    if wage_month > ist_today().isoformat()[:7]:
        raise ECRFilingError(f"{wage_month} has not begun, so there is nothing to declare for it.")
    if done and not done_on:
        raise ECRFilingError("Enter the date the portal shows for it.")
    if wage_month in finalised_months(db, firm_id=firm_id, client_id=client_id):
        raise ECRFilingError(f"{wage_month} was run and finalised here, so it is not a month to declare. Record its return on the File tab.")

    live = (privileged_for(db).table("epfo_ecr_filings").select("id, declared_kind")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("wage_month", wage_month)
            .eq("return_type", seq.REGULAR).is_("deleted_at", "null").limit(1).execute().data) or []
    if live and not live[0].get("declared_kind"):
        raise ECRFilingError(f"A return is already recorded for {wage_month}.")
    values = {
        "declared_kind": kind, "status": seq.APPROVED if done else seq.PENDING,
        "submitted_on": done_on if done else None, "approved_on": done_on if done else None,
        "return_file_id": (str(return_file_id or "").strip() or None) if done and kind == seq.RUN_ELSEWHERE else None,
        "trrn": (str(trrn or "").strip() or None) if done else None,
    }
    if live:
        (privileged_for(db).table("epfo_ecr_filings").update({
            "declared_kind": values["declared_kind"], "status": values["status"], "submitted_on": values["submitted_on"],
            "approved_on": values["approved_on"], "return_file_id": values["return_file_id"], "trrn": values["trrn"],
         }).eq("firm_id", firm_id).eq("client_id", client_id).eq("id", live[0]["id"]).execute())
        return {"id": live[0]["id"], "wage_month": wage_month, "return_type": seq.REGULAR, **values}
    inserted = (privileged_for(db).table("epfo_ecr_filings").insert({
        "firm_id": firm_id, "client_id": client_id, "wage_month": wage_month, "return_type": seq.REGULAR, "members": [],
        "declared_kind": values["declared_kind"], "status": values["status"], "submitted_on": values["submitted_on"],
        "approved_on": values["approved_on"], "return_file_id": values["return_file_id"], "trrn": values["trrn"],
        "recorded_by": recorded_by,
    }).execute().data) or [{}]
    return {"id": inserted[0].get("id"), "wage_month": wage_month, "return_type": seq.REGULAR, **values}


def retract_filing(db, *, firm_id: str, filing_id: str,
                   at_iso: Optional[str] = None) -> bool:
    """Soft-delete a filing recorded in error.

    Never a hard delete: retracting a Regular un-blocks every later month, and
    a row that simply vanished would leave no record that the sequence had
    changed or who changed it.
    """
    res = (privileged_for(db).table("epfo_ecr_filings")
           .update({"deleted_at": at_iso or ist_now().isoformat()})
           .eq("id", filing_id).eq("firm_id", firm_id)
           .is_("deleted_at", "null").execute().data)
    return bool(res)
