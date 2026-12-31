"""A brought-forward loss is offered from the record and used by the return that is filed (POST-A-073, IT-10's other half).

Two moments, one rule (`domain/income_tax/loss_utilisation.py`, which reads nothing):

    COMPUTE. A loss the screen names by its record id is offered at what the record says THIS year may use (the loss less the uses of OTHER
    years' returns), not at the figure the browser sent, and only for the client being computed. The computation response names every loss it
    changed and says why in a sentence. A loss with no id is a figure the CA typed and is computed exactly as it always was.

    FILING. When a return's acknowledgement is recorded, the losses the pinned computation set off are written back to their records: the use
    is stored per filing and per financial year, and a revised or an updated return replaces the earlier use for the same year. The write NEVER FAILS
    THE ACKNOWLEDGEMENT (the CA has said the return is filed) and each loss is written, or refused, on its own: whatever was not written comes
    back in the answer, loss by loss, with the reason.

WHAT IT DELIBERATELY DOES NOT DO
    * It does not trust the snapshot's amounts beyond the loss itself. The snapshot is what the CA's screen sent, so the ids in it are looked up
      among THIS CLIENT'S records only (a forged id for another client's loss spends nothing), the amount is capped at what the record could
      still take, and a cap is said aloud: a return that used more than its record could take means two returns together used more than the loss.
    * AN UPDATED RETURN (§139(8A); s.263(6) of the 2025 Act) replaces the year's use like a revised return, and stands over both: it is a whole
      return of the year's income whose tax is worked out in full and credited with what the earlier return took (§140B(2)); read 18-12-2026,
      POST-A-366. Two things about it are SAID and not refused, because the return is filed: one that sets off more of a loss than the return
      it updates (an updated return may not decrease the tax the earlier return determined, the first proviso to §139(8A), s.263(6)(c)(ii)),
      and one for a year a loss on record arose in (if it reduces that loss, an updated return is due for each later year that set off the
      part that goes, the seventh proviso to §139(8A), s.263(6)(e)).
    * It does not write when the caller may approve a return but not change loss records (the table's own write policy asks for the compute
      tier), and says so, rather than leaving row security to answer with no row and no error.
    * A revised return (§139(5)) replaces the original's use for the year: it is the year's return corrected for "any omission or any wrong
      statement therein" (read 18-12-2026, owner-list S21 answered). An original acknowledged AFTER the revised return that replaced it does
      not write over it, and neither return writes over an updated return.
    * It does not touch a loss the pinned computation does not list, except to clear the use an earlier return of the SAME year had recorded
      when this one (a revised return) used none of it.
    * It writes only for a filing created from a saved computation. A filing that was not can have its saved computation pinned afterwards and
      its loss records written again; and a person can record a year's use BY HAND, or take an entry back, on the Tax Computation screen
      (`record_year_use`, `take_back_use`; POST-A-368). A hand entry ranks below a return's, so the return's write replaces it.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: this records the use of a loss by a return the CA has already filed on the portal. It transmits
# nothing.
"""
from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from core.authz import can_access_client
from core.ist_clock import assessment_year_for
from core.permissions import can_user
from domain.income_tax import computation_workspace as workspace
from domain.income_tax.act_2025 import return_year
from domain.income_tax.loss_utilisation import (
    HAND_RECORDED, MANUAL, HeldByReturn, MoreThanTheRecordCanTake, NoSuchEntry, OutsideTheRecordsYears, Superseded, after_filing,
    available_for_year_paise, baseline_paise, entries_of, holds_entry_for, is_earlier_year, later_uses, record_by_hand, take_back,
    used_in_year_paise, uses_view,
)
from domain.money_sentence import rupee_text

_logger = logging.getLogger("caflow.tax.bf_loss")

#: What `write_back_filing` answers. Its own word for each, because "nothing was written" has several causes and a screen that shows one
#: sentence for all of them hides the one the CA can act on.
WRITTEN = "written"
UNCHANGED = "unchanged"
NOT_WRITTEN = "not_written"
#: The client has no loss on record, or the return set off none: there is nothing to say, and a screen shows no note.
NO_LOSSES = "no_losses"

#: What the engine's `BroughtForwardLoss` takes from a typed-in loss besides `loss_id`.
_ENGINE_KEYS = ("loss_type", "amount_paise", "assessment_year", "expiry_assessment_year", "is_expired", "source_itr_ack")

#: The return kinds a write-back acts on: every kind of return of income (`return_type.RETURN_TYPES`).
_KINDS_WRITTEN_BACK = frozenset({"original", "revised", "updated"})

#: Said wherever the answer is "this was not recorded": where a person can put a record right.
_WHERE_TO_CORRECT = "A loss record can be corrected on the Tax Computation screen, under the loss."


class LossNotFound(Exception):
    """A loss id the caller may not use for this client: absent, another firm's, another client's, or a client outside the caller's
    assignment. One sentence for all of them, so the answer does not say which clients exist."""


class DuplicateLoss(Exception):
    """The same loss record named twice in one computation, which would offer it twice."""


class ClientNotNamed(Exception):
    """A loss named by record id in a computation that names no client."""


def _words(loss_type: Any) -> str:
    return str(loss_type or "").replace("_", " ").strip() or "brought-forward"


def _name(row: Mapping[str, Any]) -> str:
    return f"{_words(row.get('loss_type'))} loss of {return_year(row.get('assessment_year') or 'unknown')}"


def _offer_note(row: Mapping[str, Any], offered: int, sent: int, financial_year: str) -> str:
    """Why the figure offered is not the figure the screen held, in the order a CA would ask: what the record holds, what it shows as used
    elsewhere, and what this very year's own earlier return used (offered back because that year is being computed again)."""
    original = int(row.get("original_amount_paise") or 0)
    same_year = used_in_year_paise(row, financial_year)
    text = (f"The {_name(row)} is offered at {rupee_text(offered)} for FY {financial_year}: the record holds {rupee_text(original)} and "
            f"shows {rupee_text(max(0, original - offered))} as already used by returns for other years or recorded by hand")
    if same_year:
        own_by_hand = any(e["return_type"] == MANUAL and e["financial_year"] == financial_year.strip() for e in entries_of(row).values())
        what = "recorded by hand for" if own_by_hand else "used by the return for"
        text += (f", and the {rupee_text(same_year)} {what} FY {financial_year} itself is offered back because that "
                 "year is being computed again")
    return f"{text}. The figure on the screen, {rupee_text(sent)}, was not used."


def _later_years_sentence(row: Mapping[str, Any], financial_year: str) -> Optional[str]:
    """Says which later years' returns have taken part of this loss, or None when none has (POST-A-367). The figure offered leaves their use
    out; the sentence names it, because using more of the loss for this year may mean that later return has to be revised. The record takes
    no view on which year should have had the loss first."""
    later = later_uses(row, financial_year)
    if not later:
        return None
    parts = ", ".join(f"FY {item['financial_year']}: {rupee_text(item['amount_paise'])}" for item in later)
    by_hand = [i["return_type"] == MANUAL for i in later]
    if all(by_hand):
        who, revise = "The uses recorded by hand for later years", "what was recorded for those years"
    elif any(by_hand):
        who, revise = "The returns for later years, and the uses recorded by hand for some of them,", "that later return, or what was recorded for it,"
    else:
        who, revise = "The returns for later years", "that later return"
    return (f"{who} have already used part of this loss ({parts}), and that use is left out of the figure offered. "
            f"Using more of it for this year may mean {revise} has to be revised; the record shows the arithmetic and takes no "
            "view on which year should have had it.")


def _unrecorded_returns(current_user: Mapping[str, Any], client_id: str, financial_year: str,
                        rows: Mapping[str, Mapping[str, Any]]) -> dict[str, list[dict]]:
    """For each loss record id in `rows`, the earlier-year returns recorded as filed whose saved computation set off part of that loss and
    which the record does not show (POST-A-367). A return acknowledged before the write-back existed, or one whose write was refused, leaves
    exactly this: next year's computation is then offered the whole loss again. Only a computation that names the loss by its record id can
    be told here; one that does not (saved before the ids) is not guessed at.

    Reading is advisory: a failure to read returns nothing and is reported, never raised into the computation.
    """
    from core.observability import capture_soft_failure
    from domain.income_tax import itr_workflow
    found: dict[str, list[dict]] = {}
    try:
        for filing in itr_workflow.list_itr_filings(current_user["firm_id"], client_id):
            fy = str(filing.get("financial_year") or "").strip()
            kind = str(filing.get("return_type") or "original").strip().lower() or "original"
            if (filing.get("status") != "filed" or kind not in _KINDS_WRITTEN_BACK or not filing.get("computation_snapshot_id")
                    or not is_earlier_year(fy, financial_year)):
                continue
            snapshot = workspace.get_snapshot(current_user["firm_id"], str(filing.get("computation_snapshot_id")))
            if (not snapshot or str(snapshot.get("client_id") or "") != str(client_id)
                    or str(snapshot.get("financial_year") or "").strip() != fy):
                continue
            unnamed: dict[str, int] = {}
            for line in _lines_of(snapshot.get("computation_json")) or []:
                loss_id = str(line.get("loss_id") or "")
                row = rows.get(loss_id)
                set_off = int(line.get("set_off_paise") or 0)
                if not loss_id and set_off > 0:
                    unnamed[str(line.get("loss_type") or "")] = unnamed.get(str(line.get("loss_type") or ""), 0) + set_off
                    continue
                if row is None or set_off <= 0 or holds_entry_for(row, str(filing.get("id")), fy, kind):
                    continue
                by_hand = sum(e["amount_paise"] for e in entries_of(row).values() if e["return_type"] == MANUAL and e["financial_year"] == fy)
                found.setdefault(loss_id, []).append({
                    "filing_id": str(filing.get("id")), "financial_year": fy, "set_off_paise": set_off,
                    "acknowledgement_number": filing.get("acknowledgement_number"),
                    **({"recorded_by_hand_paise": by_hand} if by_hand else {}),
                })
            _add_unnamed(found, unnamed, rows, filing, fy, kind)
    except Exception as exc:                                          # noqa: BLE001
        capture_soft_failure(exc, operation="bf_loss_service._unrecorded_returns",
                             firm_id=current_user.get("firm_id"), client_id=client_id)
        return {}
    return found


def _add_unnamed(found: dict[str, list[dict]], unnamed: Mapping[str, int], rows: Mapping[str, Mapping[str, Any]],
                 filing: Mapping[str, Any], fy: str, kind: str) -> None:
    """An earlier return whose saved computation set off a loss WITHOUT naming its record (saved before the ids, or a loss typed in): it
    cannot be told whether it was this loss, so it is named on every loss of the same kind that could have been used that year and whose
    record holds nothing for it, with the figure and the doubt (POST-A-367 item (3), the decision taken 18-12-2026: SAY it rather than
    match by kind and move a figure). A loss whose year a person has recorded by hand is left alone: that person has answered it."""
    for loss_type, set_off in unnamed.items():
        for loss_id, row in rows.items():
            if str(row.get("loss_type") or "") != loss_type or holds_entry_for(row, str(filing.get("id")), fy, kind):
                continue
            if not is_earlier_year(_fy_of_assessment_year(str(row.get("assessment_year") or "")), fy):
                continue
            if any(e["financial_year"] == fy for e in entries_of(row).values()):
                continue
            found.setdefault(loss_id, []).append({
                "filing_id": str(filing.get("id")), "financial_year": fy, "set_off_paise": set_off,
                "acknowledgement_number": filing.get("acknowledgement_number"), "names_no_record": True,
            })


def _fy_of_assessment_year(ay: str) -> str:
    """The financial year an assessment year assesses ('2024-25' for AY '2025-26'), or '' for a label that is not one."""
    if not (isinstance(ay, str) and len(ay) >= 4 and ay[:4].isascii() and ay[:4].isdigit()):
        return ""
    start = int(ay[:4]) - 1
    return f"{start}-{str(start + 1)[-2:]}"


def uses_by_loss(current_user: Mapping[str, Any], client_id: str, rows: list[dict]) -> dict[str, dict]:
    """For each of the client's loss records, where it went: `loss_utilisation.uses_view` over the record and the client's filings, so the
    list of losses can say which return holds which part (POST-A-368). Reads only. A failure to read the filings is reported and leaves the
    items without an acknowledgement number and without a verdict on whether the return is still on file; it never fails the list."""
    from core.observability import capture_soft_failure
    from domain.income_tax import itr_workflow
    filings: Optional[dict[str, dict]]
    try:
        filings = {str(f.get("id")): f for f in itr_workflow.list_itr_filings(current_user["firm_id"], client_id)}
    except Exception as exc:                                          # noqa: BLE001
        capture_soft_failure(exc, operation="bf_loss_service.uses_by_loss", firm_id=current_user.get("firm_id"), client_id=client_id)
        filings = None
    return {str(r.get("id")): uses_view(r, filings) for r in rows}


def _unrecorded_sentence(items: list[dict]) -> str:
    named = [i for i in items if not i.get("names_no_record")]
    unnamed = [i for i in items if i.get("names_no_record")]
    said = _named_sentence(named) if named else ""
    if unnamed:
        parts = "; ".join(
            f"FY {i['financial_year']}" + (f" (acknowledgement {i['acknowledgement_number']})" if i.get("acknowledgement_number") else "")
            + f", {rupee_text(i['set_off_paise'])}" for i in unnamed)
        said = (f"{said} " if said else "") + (
            f"A return recorded as filed set off a loss of this kind without naming its loss record: {parts}. Whether it was this loss "
            "cannot be told, so the figure offered does not count it. If it was, record that year's use under the loss.")
    return said


def _named_sentence(items: list[dict]) -> str:
    parts = "; ".join(
        f"FY {item['financial_year']}"
        + (f" (acknowledgement {item['acknowledgement_number']})" if item.get("acknowledgement_number") else "")
        + f", {rupee_text(item['set_off_paise'])}"
        for item in items)
    held = [i for i in items if i.get("recorded_by_hand_paise")]
    if held:
        by_hand = "; ".join(f"FY {i['financial_year']}: {rupee_text(i['recorded_by_hand_paise'])}" for i in held)
        return (f"A return recorded as filed set off part of this loss, but the loss record shows what was recorded by hand for that year "
                f"instead of what the return used: {parts}. Recorded by hand: {by_hand}. Until the record is updated from that return "
                "(Tax Filing, Brought-forward losses), which replaces the hand entry, the figure offered counts the hand figure as used.")
    return (f"A return recorded as filed set off part of this loss, but the loss record does not show it: {parts}. Until the record is updated "
            "from that return (Tax Filing, Brought-forward losses), the figure offered counts that part as unused.")


def resolve_for_compute(current_user: Mapping[str, Any], losses: list[dict], financial_year: str,
                        client_id: Optional[str] = None) -> tuple[list[dict], list[dict]]:
    """(the losses to compute with, a note for each one whose figure the record changed).

    Each item is a dict with the keys of `BroughtForwardLossInput` and an optional `id`. An item with an id is read from its record, which
    must be THIS client's: the type, assessment year, expiry, acknowledgement and expired flag are the RECORD's (an id means the stored row,
    so a request cannot attach one loss's use to another's head), and the amount is `available_for_year_paise`. A loss with nothing to offer
    that the screen also held at nothing has nothing to say and is left out. An item without an id is returned untouched.
    """
    out: list[dict] = []
    notes: list[dict] = []
    seen: set[str] = set()
    rows: dict[str, Mapping[str, Any]] = {}
    offered_by_id: dict[str, tuple[int, int]] = {}
    for item in losses:
        loss_id = str(item.get("id") or "").strip()
        if not loss_id:
            out.append({k: item.get(k) for k in _ENGINE_KEYS} | {"loss_id": None, "is_expired": bool(item.get("is_expired"))})
            continue
        if not client_id:
            raise ClientNotNamed("A loss named by its record needs the client it belongs to. Send the client with the computation.")
        if loss_id in seen:
            raise DuplicateLoss("The same loss record was sent twice, which would offer it twice. Send each recorded loss once.")
        seen.add(loss_id)
        row = workspace.get_bf_loss(current_user["firm_id"], loss_id)
        if (not row or str(row.get("client_id")) != str(client_id) or not can_access_client(dict(current_user), row.get("client_id"))):
            raise LossNotFound("Loss record not found")
        offered = available_for_year_paise(row, financial_year)
        sent = int(item.get("amount_paise") or 0)
        if offered == 0 and sent == 0:
            continue
        rows[loss_id] = row
        offered_by_id[loss_id] = (sent, offered)
        out.append({
            "loss_type": row.get("loss_type") or item.get("loss_type"),
            "amount_paise": offered,
            "assessment_year": row.get("assessment_year") or item.get("assessment_year"),
            "expiry_assessment_year": row.get("expiry_assessment_year"),
            "is_expired": bool(row.get("is_expired") or item.get("is_expired")),
            "source_itr_ack": row.get("source_itr_ack"),
            "loss_id": loss_id,
        })
        if offered != sent:
            notes.append({"loss_id": loss_id, "sent_paise": sent, "offered_paise": offered,
                          "note": _offer_note(row, offered, sent, financial_year)})
    return out, _with_what_the_record_says_about_other_years(current_user, notes, rows, offered_by_id, financial_year, client_id)


def _with_what_the_record_says_about_other_years(current_user: Mapping[str, Any], notes: list[dict], rows: Mapping[str, Mapping[str, Any]],
                                                 offered_by_id: Mapping[str, tuple[int, int]], financial_year: str,
                                                 client_id: Optional[str]) -> list[dict]:
    """The notes with two more facts added to each loss they apply to (POST-A-367): a later year's return has taken part of the loss, and an
    earlier return recorded as filed is missing from the record. One note per loss, so the screen's list stays one line per loss."""
    if not rows or not client_id:
        return notes
    unrecorded = _unrecorded_returns(current_user, str(client_id), financial_year, rows)
    by_id = {n["loss_id"]: n for n in notes}
    for loss_id, row in rows.items():
        extra = [text for text in (_later_years_sentence(row, financial_year),
                                   _unrecorded_sentence(unrecorded[loss_id]) if loss_id in unrecorded else None) if text]
        if not extra:
            continue
        if loss_id in by_id:
            by_id[loss_id]["note"] = " ".join([by_id[loss_id]["note"], *extra])
        else:
            sent, offered = offered_by_id[loss_id]
            notes.append({"loss_id": loss_id, "sent_paise": sent, "offered_paise": offered, "note": " ".join(extra)})
            by_id[loss_id] = notes[-1]
        if loss_id in unrecorded:
            by_id[loss_id]["unrecorded_returns"] = unrecorded[loss_id]
        if later_uses(row, financial_year):
            by_id[loss_id]["later_years"] = later_uses(row, financial_year)
    return notes


def _lines_of(computation: Any) -> Optional[list[dict]]:
    """The set-off lines of a saved computation, or None when it holds none in the shape this reads (which is not the same as holding none)."""
    if not isinstance(computation, Mapping):
        return None
    brought = computation.get("brought_forward")
    if not isinstance(brought, Mapping):
        return None
    lines = brought.get("lines")
    return [ln for ln in lines if isinstance(ln, dict)] if isinstance(lines, list) else None


def _answer(state: str, message: str, losses: Optional[list[dict]] = None) -> dict:
    return {"state": state, "message": message, "losses": losses or []}


def write_back_filing(current_user: Mapping[str, Any], filing: Mapping[str, Any]) -> dict:
    """Record what the filed return used of each brought-forward loss, and say what was and was not recorded. Never raises."""
    from core.observability import capture_soft_failure
    try:
        return _write_back(current_user, filing)
    except Exception as exc:                                          # noqa: BLE001
        capture_soft_failure(exc, operation="bf_loss_service.write_back_filing",
                             firm_id=current_user.get("firm_id"), client_id=filing.get("client_id"))
        return _answer(NOT_WRITTEN, "The acknowledgement is recorded, but the brought-forward loss records could not be updated just now, "
                                    "and some may have been. Check each loss on the Tax Computation screen.")


def _refusal_before_reading(filing: Mapping[str, Any]) -> Optional[dict]:
    """The answer for a filing that cannot be written back at all, or None when it can be tried."""
    kind = str(filing.get("return_type") or "original").strip().lower() or "original"
    if kind not in _KINDS_WRITTEN_BACK:
        return _answer(NOT_WRITTEN, f"The filing names a kind of return this does not know ({kind}), so no brought-forward loss record was "
                                    f"changed. {_WHERE_TO_CORRECT}")
    if not (filing.get("id") and filing.get("client_id") and str(filing.get("financial_year") or "").strip()):
        return _answer(NOT_WRITTEN, "The filing does not say which client and year it is for, so no loss record was changed.")
    if not filing.get("computation_snapshot_id"):
        return _answer(NOT_WRITTEN, "This return was not created from a saved computation, so nothing says which losses it used and no loss "
                                    "record was changed. Choose the saved computation on the return, then update the loss records from it.")
    return None


def _snapshot_lines(firm_id: str, filing: Mapping[str, Any]) -> tuple[Optional[list[dict]], Optional[dict]]:
    """(the pinned computation's set-off lines, None) or (None, the answer for a computation that cannot be trusted for this return)."""
    snapshot = workspace.get_snapshot(firm_id, str(filing.get("computation_snapshot_id")))
    if not snapshot or str(snapshot.get("client_id") or "") != str(filing.get("client_id")):
        return None, _answer(NOT_WRITTEN, "The saved computation this return is built on could not be read for this client, so no loss "
                                          "record was changed.")
    financial_year = str(filing.get("financial_year") or "").strip()
    if str(snapshot.get("financial_year") or "").strip() != financial_year:
        return None, _answer(NOT_WRITTEN, f"The saved computation is for FY {snapshot.get('financial_year')} and the return is for FY "
                                          f"{financial_year}, so no loss record was changed.")
    lines = _lines_of(snapshot.get("computation_json"))
    if lines is None:
        return None, _answer(NOT_WRITTEN, "The saved computation does not list its brought-forward losses in a form this can read, so no "
                                          f"loss record was changed. {_WHERE_TO_CORRECT}")
    return lines, None


def _uses_in(lines: list[dict]) -> tuple[dict[str, int], int, int]:
    """(paise set off per loss record id, how many lines named no record, how much those set off)."""
    used_by_loss: dict[str, int] = {}
    typed_in = typed_in_used = 0
    for ln in lines:
        loss_id = str(ln.get("loss_id") or "").strip()
        used = max(0, int(ln.get("set_off_paise") or 0))
        if loss_id:
            used_by_loss[loss_id] = used_by_loss.get(loss_id, 0) + used
        else:
            typed_in += 1
            typed_in_used += used
    return used_by_loss, typed_in, typed_in_used


def _already_what_it_should_be(row: Mapping[str, Any], columns: Mapping[str, Any]) -> bool:
    return (columns["utilisations"] == entries_of(row)
            and columns["utilized_amount_paise"] == int(row.get("utilized_amount_paise") or 0)
            and columns["remaining_amount_paise"] == int(row.get("remaining_amount_paise") or 0))


def _after_a_refused_write(firm_id: str, loss_id: str, before: Mapping[str, Any], filing: Mapping[str, Any], used: int) -> tuple[str, str]:
    """(state, sentence) for a write that matched no row, told apart by reading the record again: it now holds exactly what this write would
    have stored (a second submit of the same acknowledgement got there first), its totals moved (a hand edit or another write landed first),
    or they did not (the row is not writable by this caller, which row security answers with no row and no error)."""
    now = workspace.get_bf_loss(firm_id, loss_id) or {}
    would_store: Optional[dict] = None
    try:
        would_store = after_filing(now, str(filing["id"]), str(filing["financial_year"]).strip(), used,
                                   str(filing.get("return_type") or "original"))
    except Superseded:
        would_store = None          # a revised return holds the year: this write could not have been stored, so it is not "already right"
    if would_store is not None and _already_what_it_should_be(now, would_store):
        return UNCHANGED, ""
    if not workspace.bf_loss_reads_as(dict(before), now):
        return NOT_WRITTEN, "the loss record changed while this was being written, so it was left as it was."
    return NOT_WRITTEN, "this loss record could not be written with your access, so it was left as it was."


def _more_than_the_return_it_updates(row: Mapping[str, Any], filing: Mapping[str, Any], fy: str, recorded: int, said: str) -> str:
    """The sentence for an UPDATED return that sets off more of a loss than the year's earlier return did, joined to what is already said.

    An updated return may not decrease the total tax liability the earlier return determined (the first proviso to s.139(8A), clause (b);
    s.263(6)(c)(ii) of the 2025 Act), and setting off more of a loss lowers the income the tax is on. Whether the tax fell is the whole return's
    question, which this does not hold, so it is SAID with the figure and nothing is refused: the return is filed. Said only where an earlier
    return of the year is on record to compare with."""
    if str(filing.get("return_type") or "").strip().lower() != "updated":
        return said
    earlier = [e["amount_paise"] for fid, e in entries_of(row).items()
               if fid != str(filing.get("id")) and e["financial_year"] == fy and e["return_type"] in ("original", "revised")]
    if not earlier or recorded <= max(earlier):
        return said
    more = (f"this updated return sets off {rupee_text(recorded - max(earlier))} more of this loss than the return it updates. An updated "
            "return may not decrease the tax the earlier return determined (the first proviso to section 139(8A); section 263(6)(c)(ii) of "
            "the Income-tax Act 2025), so check that the return's tax did not fall")
    return f"{said}; {more}" if said else more


def _write_one(firm_id: str, filing: Mapping[str, Any], row: Mapping[str, Any], used: int) -> dict:
    row = dict(row)       # what was READ: the in-memory store hands back its live row, and a later write must be compared to this
    loss_id = str(row["id"])
    label = {"loss_id": loss_id, "name": _name(row), "requested_paise": used}
    try:
        columns = after_filing(row, str(filing["id"]), str(filing["financial_year"]).strip(), used,
                               str(filing.get("return_type") or "original"))
    except Superseded as held:
        holder = entries_of(row).get(str(getattr(held, "by", "")), {}).get("return_type", "revised")
        return {**label, "state": NOT_WRITTEN, "used_paise": 0,
                "message": f"{'an updated' if holder == 'updated' else 'a revised'} return for FY {str(filing['financial_year']).strip()} "
                           "already holds this year's use of the loss, so this return's use was not recorded over it."}
    recorded = columns["utilisations"].get(str(filing["id"]), {}).get("amount_paise", 0)
    label["used_paise"] = recorded
    capped = (f"this return set off {rupee_text(used)} but the record could still take only {rupee_text(recorded)} (other years' returns "
              f"and recorded uses had taken the rest), so {rupee_text(recorded)} is recorded. The returns together have used more of "
              "this loss than there was.") if recorded < used else ""
    # A use a person recorded by hand for this year stands in for the return until the return writes its own: say that it was replaced, and by
    # how much, so a figure typed by a person never changes without a word.
    fy = str(filing["financial_year"]).strip()
    by_hand = sum(e["amount_paise"] for e in entries_of(row).values() if e["return_type"] == MANUAL and e["financial_year"] == fy)
    if by_hand:
        label["replaced_by_hand_paise"] = by_hand
        capped = (f"the {rupee_text(by_hand)} recorded by hand for FY {fy} was replaced by what this return used"
                  + (f"; {capped}" if capped else ""))
    capped = _more_than_the_return_it_updates(row, filing, fy, recorded, capped)
    if _already_what_it_should_be(row, columns):
        return {**label, "state": UNCHANGED, **({"message": capped} if capped else {})}
    if workspace.store_bf_loss_use(firm_id, loss_id, row, columns):
        return {**label, "state": WRITTEN, **({"message": capped} if capped else {})}
    state, sentence = _after_a_refused_write(firm_id, loss_id, row, filing, used)
    return {**label, "state": state, **({"message": sentence} if sentence else {})}


def _write_one_on_its_own(firm_id: str, filing: Mapping[str, Any], row: Mapping[str, Any], used: int) -> dict:
    """One loss is written, or refused, without the others: a failure on the second must not discard the first's answer, because the first
    is already stored and an answer that said nothing was written would send the CA to record it again."""
    from core.observability import capture_soft_failure
    try:
        return _write_one(firm_id, filing, row, used)
    except Exception as exc:                                          # noqa: BLE001
        capture_soft_failure(exc, operation="bf_loss_service.write_one", firm_id=firm_id, client_id=filing.get("client_id"))
        return {"loss_id": str(row.get("id")), "name": _name(row), "requested_paise": used, "used_paise": 0, "state": NOT_WRITTEN,
                "message": "this loss record could not be updated just now, and may or may not have been; check it on the Tax "
                           "Computation screen before relying on it."}


def _targets(records: Mapping[str, Mapping[str, Any]], used_by_loss: Mapping[str, int], filing: Mapping[str, Any]) -> dict[str, int]:
    """The client's records this write touches and what each is to hold: those the computation names, and any other that an earlier return
    of the SAME year had recorded a use on (this return stands in its place and used none of it).

    A use recorded BY HAND is not cleared that way: it is replaced only where the return's own computation names the loss and says what it used
    of it. A computation that set off a loss it does not name by record (a typed-in figure) cannot say that this loss was untouched, so what a
    person recorded by hand for the year stays (found in review: the write-back used to erase it and report a success)."""
    financial_year = str(filing["financial_year"]).strip()
    targets = {loss_id: used for loss_id, used in used_by_loss.items() if loss_id in records}
    for loss_id, row in records.items():
        if loss_id not in targets and any(e["financial_year"] == financial_year and other != str(filing["id"]) and e["return_type"] != MANUAL
                                         for other, e in entries_of(row).items()):
            targets[loss_id] = 0
    return targets


def _summary(results: list[dict], unknown: int, typed_in: int, typed_in_used: int) -> str:
    wrote = sum(1 for r in results if r["state"] == WRITTEN)
    parts = []
    if wrote:
        parts.append(f"{wrote} brought-forward loss record(s) now show what this return used.")
    elif not any(r.get("message") for r in results) and not unknown and not typed_in_used:
        parts.append("The loss records already showed what this return used.")
    parts.extend(f"The {r['name']}: {r['message']}" for r in results if r.get("message"))
    if unknown:
        parts.append(f"{unknown} loss(es) named in the computation are not records of this client and were left alone.")
    if typed_in_used:
        parts.append(f"{typed_in} loss(es) in the computation were typed in rather than taken from a record, so what they set off was not "
                     "written.")
    return " ".join(parts)


def _loss_year_note(answer: dict, filing: Mapping[str, Any], records: Mapping[str, Mapping[str, Any]]) -> dict:
    """An UPDATED return for a year a loss on record arose in: said on the answer whatever its state, with `attention` so a screen shows it.

    The updated return may reduce that loss (the sixth proviso to s.139(8A) allows one that reduces a loss returned in time), and if part of
    a loss carried forward goes, an updated return "shall be furnished for each such subsequent previous year" (the seventh proviso;
    s.263(6)(e) of the 2025 Act). The loss record's own amount is the CA's figure and is not changed here."""
    if str(filing.get("return_type") or "").strip().lower() != "updated":
        return answer
    ay = assessment_year_for(str(filing.get("financial_year") or "").strip())
    arose = [r for r in records.values() if ay and str(r.get("assessment_year") or "").strip() == ay]
    if not arose:
        return answer
    note = (f"This updated return is for the year {len(arose)} loss record(s) on file arose in ({return_year(ay)}). If it reduces the "
            "loss, correct the loss record on the Tax Computation screen, and an updated return is due for each later year whose return set "
            "off the part that goes (the seventh proviso to section 139(8A); section 263(6)(e) of the Income-tax Act 2025).")
    return {**answer, "message": f"{answer['message']} {note}".strip(), "attention": True}


def _write_back(current_user: Mapping[str, Any], filing: Mapping[str, Any]) -> dict:
    firm_id = current_user["firm_id"]
    client_id = str(filing.get("client_id") or "")
    # THE CLIENT'S OWN RECORDS, read once: a client with none has nothing to say, and every id in the saved computation is looked up here,
    # so an id that is not this client's (forged, stale or malformed) is one cheap miss and not a read of its own.
    records = {str(r["id"]): r for r in workspace.list_bf_losses(firm_id, client_id)} if client_id else {}
    if not records:
        return _answer(NO_LOSSES, "This client has no brought-forward loss on record.")
    return _loss_year_note(_write_back_to(current_user, filing, records), filing, records)


def _write_back_to(current_user: Mapping[str, Any], filing: Mapping[str, Any], records: Mapping[str, Mapping[str, Any]]) -> dict:
    firm_id = current_user["firm_id"]
    refusal = _refusal_before_reading(filing)
    if refusal:
        return refusal
    lines, refusal = _snapshot_lines(firm_id, filing)
    if refusal:
        return refusal
    used_by_loss, typed_in, typed_in_used = _uses_in(lines or [])
    unknown = sum(1 for loss_id, used in used_by_loss.items() if loss_id not in records and used > 0)
    targets = _targets(records, used_by_loss, filing)
    if not targets and not unknown:
        if typed_in_used:
            return _answer(NOT_WRITTEN, "The saved computation set off a loss that names no loss record (it was made before losses were "
                                        f"tied to their records, or the loss was typed in), so no loss record was changed. {_WHERE_TO_CORRECT}")
        return _answer(NO_LOSSES, "The saved computation set off no brought-forward loss, so no loss record was changed.")
    if targets and not can_user(dict(current_user), "income_tax", "compute"):
        return _answer(NOT_WRITTEN, "You can approve a return but not change loss records, so no loss record was changed.")
    results = [_write_one_on_its_own(firm_id, filing, records[loss_id], used) for loss_id, used in targets.items()]
    problems = unknown or typed_in_used or any(r["state"] == NOT_WRITTEN for r in results)
    wrote = any(r["state"] == WRITTEN for r in results)
    return _answer(WRITTEN if wrote else (NOT_WRITTEN if problems else UNCHANGED), _summary(results, unknown, typed_in, typed_in_used),
                   results)


# ── A person corrects a loss record by hand (POST-A-368, items 2 and 3) ─────────────────────────────────────────────────────────────────

MAX_REASON_CHARS = 500


class UseRefused(Exception):
    """A hand correction that must not go ahead, with the sentence to show. `status` is the HTTP status the route answers."""

    def __init__(self, sentence: str, status: int = 422):
        super().__init__(sentence)
        self.sentence = sentence
        self.status = status


def clean_reason(reason: Optional[str]) -> str:
    """The reason as it will be kept, or a refusal in words. Every hand correction carries one: it is the only account of why a record that a
    filed return wrote, or one a person typed, was changed."""
    why = (reason or "").strip()
    if not why:
        raise UseRefused("Say why the loss record is being changed. The reason is kept with the change in the audit log.")
    if len(why) > MAX_REASON_CHARS:
        raise UseRefused(f"The reason is too long: keep it to {MAX_REASON_CHARS} characters.")
    return why


def _write_audit_or_refuse(*, firm_id: str, row: Mapping[str, Any], change: str, requested: Mapping[str, Any], reason: str,
                           actor: Mapping[str, Any]) -> None:
    """Keep what the record held, what was asked and the reason in the audit log, or refuse. Not `audit_service.log_event`, which swallows its
    failures: this entry is the only account of why the record changed, and a change with no account behind it is the thing the audit log is
    for. The entry says what was ASKED; a write that then finds the record changed under it is refused afterwards and the entry stays, a true
    account of the request."""
    from core.supabase_client import get_service_supabase
    try:
        get_service_supabase().table("audit_log").insert({
            "firm_id": firm_id,
            "actor_id": actor.get("auth_user_id"),          # the AUTH id: that is the audit log's flavour of actor
            "actor_email": actor.get("email"),
            "entity_type": "brought_forward_loss",
            "entity_id": row.get("id"),
            "action": "update",
            "old_data": {"utilisations": entries_of(row), "utilized_amount_paise": int(row.get("utilized_amount_paise") or 0),
                         "remaining_amount_paise": int(row.get("remaining_amount_paise") or 0)},
            "new_data": {"requested": dict(requested), "reason": reason},
            "metadata": {"client_id": row.get("client_id"), "change": change},
        }).execute()
    except Exception as exc:                                # noqa: BLE001
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="bf_loss_service.hand_correction_audit", firm_id=firm_id, client_id=row.get("client_id"))
        raise UseRefused("The loss record was not changed, because the audit log could not be written just now and the audit log is the only "
                         "account of why it would have. Nothing changed; try again in a moment.", status=503) from exc


def _store_or_refuse(firm_id: str, row: Mapping[str, Any], columns: Mapping[str, Any]) -> None:
    """Write the three columns only while the record still reads as it did, or refuse in words (told apart by reading it again, as the
    acknowledgement's write-back does: its totals moved, or it is not writable by this caller)."""
    row = dict(row)
    if workspace.store_bf_loss_use(firm_id, str(row["id"]), row, dict(columns)):
        return
    now = workspace.get_bf_loss(firm_id, str(row["id"])) or {}
    if not workspace.bf_loss_reads_as(row, now):
        raise UseRefused("The loss record changed while this was being saved, so it was left as it was. Reload the loss and try again.", 409)
    raise UseRefused("This loss record could not be written with your access, so it was left as it was.", 403)


def _loss(firm_id: str, loss_id: str) -> dict:
    row = workspace.get_bf_loss(firm_id, loss_id)
    if not row:
        raise UseRefused("Loss record not found", 404)
    return row


def record_year_use(current_user: Mapping[str, Any], loss_id: str, financial_year: str, amount_paise: int, reason: str) -> dict:
    """Record that `financial_year` used `amount_paise` of this loss, by hand. The year's entry is SET (a second call replaces it, never adds),
    an amount of nothing takes it away, a year a return's entry holds is refused, and an amount past what the record could take is refused
    with the figure it could (`loss_utilisation.record_by_hand`). The reason and what the record held go into the audit log first."""
    firm_id = current_user["firm_id"]
    why = clean_reason(reason)
    row = _loss(firm_id, loss_id)
    fy = (financial_year or "").strip()
    try:
        columns = record_by_hand(row, fy, amount_paise)
    except HeldByReturn:
        raise UseRefused(f"A return on file already holds FY {fy}'s use of this loss, so it is corrected on that return (the Tax Filing screen "
                         "writes its loss records again) and not by hand. If that return's use is wrong, take it off the list first and "
                         "then record the year.", 409) from None
    except OutsideTheRecordsYears as exc:
        raise UseRefused(_outside_sentence(fy, exc)) from None
    except MoreThanTheRecordCanTake as exc:
        raise UseRefused(f"FY {fy} cannot be recorded as using more than {rupee_text(exc.room_paise)} of this loss: the loss is "
                         f"{rupee_text(int(row.get('original_amount_paise') or 0))}, and other years' uses and the part recorded by hand "
                         "have used the rest.") from None
    except ValueError as exc:
        raise UseRefused(f"{str(exc)[:1].upper()}{str(exc)[1:]}.") from None
    if _already_what_it_should_be(row, columns):
        return {"state": UNCHANGED, "loss_id": str(row["id"]), "financial_year": fy,
                "message": f"The record already shows {rupee_text(columns['utilisations'].get(f'{MANUAL}:{fy}', {}).get('amount_paise', 0))} "
                           f"for FY {fy}."}
    _write_audit_or_refuse(firm_id=firm_id, row=row, change="year_use_recorded_by_hand", reason=why, actor=current_user,
                           requested={"financial_year": fy, "amount_paise": int(amount_paise)})
    _store_or_refuse(firm_id, row, columns)
    recorded = columns["utilisations"].get(f"{MANUAL}:{fy}", {}).get("amount_paise", 0)
    return {"state": WRITTEN, "loss_id": str(row["id"]), "financial_year": fy, "recorded_paise": recorded,
            "message": (f"FY {fy} is recorded as having used {rupee_text(recorded)} of this loss." if recorded
                        else f"The hand entry for FY {fy} was taken off this loss.")}


#: The longest order reference kept (migration 856's check): a section, a number and a date, with room to spare.
MAX_ORDER_REFERENCE_CHARS = 200


def record_assessment(current_user: Mapping[str, Any], loss_id: str, assessed_amount_paise: Optional[int],
                      order_reference: Optional[str], reason: str) -> dict:
    """Record the loss as assessed and the order that assessed it, or clear both (POST-A-367; Form 3CD clause 32(a) column (7), "Amounts
    as assessed (give reference to relevant order)").

    An amount is kept only with the order it comes from, and an order only with its amount: column (7) quotes them together. An assessed
    amount above the amount returned is kept (an appellate order can allow more than was returned), and the answer says so, because it is
    worth a second look. This changes nothing the computation offers: what a year may set off is still the loss as returned less its uses,
    and the answer says that too, so nobody reads an assessment as having moved the figure. The reason and what the record held go into
    the audit log first."""
    firm_id = current_user["firm_id"]
    why = clean_reason(reason)
    row = dict(_loss(firm_id, loss_id))     # what was READ: the in-memory store hands back its live row, and the write compares to this
    ref = " ".join(str(order_reference or "").split())
    if assessed_amount_paise is None and not ref:
        amount, ref_or_none = None, None
    elif assessed_amount_paise is None or not ref:
        raise UseRefused("Record the amount as assessed together with the order that assessed it (Form 3CD clause 32(a), column 7: "
                         "\"give reference to relevant order\"), or leave both empty to clear the assessment.")
    elif assessed_amount_paise < 0:
        raise UseRefused("An amount as assessed cannot be below nothing.")
    elif len(ref) > MAX_ORDER_REFERENCE_CHARS:
        raise UseRefused(f"The order reference is too long: keep it to {MAX_ORDER_REFERENCE_CHARS} characters.")
    else:
        amount, ref_or_none = int(assessed_amount_paise), ref
    held = (row.get("assessed_amount_paise"), row.get("assessment_order_reference"))
    if held == (amount, ref_or_none):
        return {"state": UNCHANGED, "loss_id": str(row["id"]), "message": "The record already shows this assessment."}
    _write_audit_or_refuse(firm_id=firm_id, row=row, change="assessment_recorded" if amount is not None else "assessment_cleared",
                           reason=why, actor=current_user,
                           requested={"assessed_amount_paise": amount, "assessment_order_reference": ref_or_none,
                                      "held_assessed_amount_paise": held[0], "held_assessment_order_reference": held[1]})
    if not workspace.store_bf_loss_assessment(firm_id, str(row["id"]), row, amount, ref_or_none):
        now = workspace.get_bf_loss(firm_id, str(row["id"])) or {}
        if (now.get("assessed_amount_paise"), now.get("assessment_order_reference")) != held:
            raise UseRefused("The loss record's assessment changed while this was being saved, so it was left as it was. Reload the loss "
                             "and try again.", 409)
        raise UseRefused("This loss record could not be written with your access, so it was left as it was.", 403)
    if amount is None:
        return {"state": WRITTEN, "loss_id": str(row["id"]), "message": "The assessment was taken off this loss."}
    returned = int(row.get("original_amount_paise") or 0)
    more = (f" The amount as assessed is more than the {rupee_text(returned)} returned; check the order." if amount > returned else "")
    return {"state": WRITTEN, "loss_id": str(row["id"]), "assessed_amount_paise": amount, "assessment_order_reference": ref_or_none,
            "message": (f"The loss is recorded as assessed at {rupee_text(amount)} by {ref_or_none}.{more} What a year may set off is "
                        "still the loss as returned less what earlier years used; change the loss itself if the assessment reduced it.")}


def _outside_sentence(fy: str, exc: OutsideTheRecordsYears) -> str:
    """The refusal of a year the record itself puts outside the loss, in the record's own years. It advises nothing: a loss record's years
    cannot be edited (there is no screen or route for it), so the only honest thing to say is which years the record allows."""
    year = return_year(assessment_year_for(fy)) if assessment_year_for(fy) else f"the year FY {fy} is returned for"
    if exc.too_early and exc.own_year:
        return (f"FY {fy} ({year}) is the year this loss arose in. A loss is carried forward to the following year (Income-tax "
                "Act 1961 sections 71B, 72, 73 and 74; sections 110 to 113 of the 2025 Act), so the record shows it used from the next year; "
                "what was set off in its own year is a set-off under section 71, not a use of the loss carried forward.")
    if exc.too_early:
        return (f"FY {fy} ({year}) is before this loss arose, in {return_year(exc.first_ay)}, so the record cannot show it as using the loss.")
    return (f"FY {fy} ({year}) is after {return_year(exc.last_ay)}, the last year this record allows the loss to be set off in, so the record cannot "
            "show it as using the loss.")


def take_back_use(current_user: Mapping[str, Any], loss_id: str, entry_id: str, reason: str) -> dict:
    """Take one entry off the record: a hand entry, the use a filed return had written, or (`HAND_RECORDED`) the part recorded by hand with no
    year, which the old route typed in. A return's entry comes back the next time that return's loss records are written, and the answer says
    so."""
    firm_id = current_user["firm_id"]
    why = clean_reason(reason)
    row = _loss(firm_id, loss_id)
    hand_part = str(entry_id) == HAND_RECORDED
    held: dict[str, Any] = ({"financial_year": None, "amount_paise": baseline_paise(row), "return_type": "hand_recorded"} if hand_part
            else dict(entries_of(row).get(str(entry_id)) or {}))
    try:
        columns = take_back(row, entry_id)
    except NoSuchEntry:
        raise UseRefused("That use is not on this loss record (it may already have been taken back).", 404) from None
    _write_audit_or_refuse(firm_id=firm_id, row=row, change="use_taken_back", reason=why, actor=current_user,
                           requested={"entry_id": str(entry_id), "financial_year": (held or {}).get("financial_year"),
                                      "amount_paise": (held or {}).get("amount_paise"), "kind": (held or {}).get("return_type")})
    _store_or_refuse(firm_id, row, columns)
    if hand_part:
        return {"state": WRITTEN, "loss_id": str(row["id"]), "entry_id": str(entry_id),
                "message": f"The {rupee_text((held or {}).get('amount_paise') or 0)} recorded by hand with no year was taken off this loss."}
    by_a_return = (held or {}).get("return_type") != MANUAL
    note = (" It was written by a filed return, and it comes back the next time that return's loss records are written; to keep it off, "
            "do not write them again.") if by_a_return else ""
    return {"state": WRITTEN, "loss_id": str(row["id"]), "entry_id": str(entry_id),
            "message": f"The use of {rupee_text((held or {}).get('amount_paise') or 0)} for FY {(held or {}).get('financial_year')} was taken "
                       f"off this loss.{note}"}
