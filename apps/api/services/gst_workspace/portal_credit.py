"""GSTR-2B: what a supplier told the portal, reconciled with the client's own bills, one file or many (CGST Act s.16(2)(aa))."""

from __future__ import annotations


import logging
from typing import Optional
from fastapi import HTTPException
from models.gst_period import PeriodMMYYYY
from core.authz import assert_client_access, can_access_client, can_reach_client, change_refusal, effective_client_ids
from services.timeline_service import timeline_service
from services import gst_2b_bulk_service, gst_2b_drop_record, gst_2b_reconciliation_service
from domain.gst import gstr2b_intake
from domain.gst.gstr2b import parse_gstr2b, paise as gstr2b_paise
from domain.spreadsheet_file import safe_writer
from models.gst_workspace_requests import GSTR2BBulkRequest, GSTR2BUploadRequest

_logger = logging.getLogger("caflow.gst_workspace")


def _txval_to_paise(txval) -> int:
    """GSTR-2B JSON txval is portal-supplied rupees (a JSON number, often with
    a fractional part) -- Decimal(str(...)) never float(...) * 100, per
    project rule (a raw float multiply is not guaranteed to round-trip
    exactly through IEEE-754 binary imprecision).

    DELEGATES to domain.gst.gstr2b.paise, which is the one that runs on every
    document the parser reads. Kept as a name here because it is what this
    module's callers and tests know it as, and two implementations of one
    conversion is how the two drift."""
    return gstr2b_paise(txval)


def _2b_intake(current_user: dict, body: "GSTR2BUploadRequest"):
    """(parsed file, what it may be reconciled as) — the ONE place a 2B is judged.

    Asked by `POST /gstr2b/inspect` (so the screen can say it before anything is
    uploaded) and again by `POST /gstr2b/upload` (which acts on it): the preview
    is the upload's own walk, not a second composition of the same rule.

    The registrations are fetched here because this is where the firm and the
    database are. Where they cannot be read
    it passes None and the rule says the GSTIN was not checked rather than
    saying it matched — the same carve-out every `regs.resolve` call in this
    file takes.
    """
    parsed = parse_gstr2b(body.raw_data)
    registrations = None
    from core.supabase_client import get_supabase
    from services import client_gst_registration_service as regs
    registrations = regs.held(get_supabase(), current_user["firm_id"],
                              body.client_id)
    return parsed, gstr2b_intake.assess(
        parsed, typed_period=body.period, registrations=registrations)


def upload_gstr2b(*, body: GSTR2BUploadRequest, current_user: dict):
    """
    Reconcile a GSTR-2B download against the client's own purchase bills.
    CGST Act §38 with §16(2)(aa).

    WHAT THIS USED TO DO, AND WHY IT ANSWERED NOTHING
        It looked for `data.docDetails[]` keyed on `sgstin` — neither key
        exists in a GSTR-2B — and it took the BOOKS side out of the same pasted
        JSON, `raw["book_invoices"]`. So a CA who pasted a genuine portal
        download got "Matched 0, Mismatched 0, Missing 0": a clean result from
        comparing nothing against nothing. Nothing was written to
        `gstr2a_records` either, so every GSTR-3B printed
        `gstr2a_record_count: 0` in its Rule 36(4) working.

    THE BOOKS ARE READ HERE. The caller sends the portal file and nothing else.
    Asking a screen to supply the purchase register it is reconciling is asking
    it to supply the answer.

    THE FILE SAYS WHICH MONTH AND WHOSE (gst-09). The period is read off
    `data.rtnprd` and the file's GSTIN must be one this client holds; a typed
    period is only a check, and a file that disagrees with it, names a
    registration the client does not hold, or names none at all is REFUSED (422)
    before anything is read or written. A refused file is not kept either: it is
    another taxpayer's list of suppliers, and storing it under this client would
    be filing it under the wrong person. `POST /gstr2b/inspect` asks the same
    question without acting, so the screen can say it before the upload.
    """
    try:
        firm_id = current_user["firm_id"]
        assert_client_access(current_user, body.client_id)

        parsed, intake = _2b_intake(current_user, body)
        if intake.refusals:
            raise HTTPException(status_code=422, detail=" ".join(intake.refusals))
        # A file that is not a 2B at all resolves no month (there is nothing to
        # read one from); the service reports it and persists nothing.
        period = intake.period or (body.period or "")
        extra_problems = list(intake.notes) + (
            [intake.registration_caveat] if intake.registration_caveat else [])

        from core.supabase_client import get_supabase
        db = get_supabase()
        result = gst_2b_reconciliation_service.reconcile_2b(
            db, firm_id=firm_id, client_id=body.client_id,
            period=period, raw=body.raw_data)
        result["problems"] = list(result.get("problems") or []) + extra_problems
        result["period_source"] = intake.period_source
        result["registration_caveat"] = intake.registration_caveat

        # The upload itself is kept whether or not it reconciled — a file that
        # would not parse is exactly the one a CA needs to be able to point at.
        # One writer, shared with the bulk door (gst-10).
        gst_2b_reconciliation_service.keep_upload(
            db, firm_id=firm_id, client_id=body.client_id, period=period,
            raw=body.raw_data, file_url=body.file_url,
            created_by=current_user.get("id"), result=result)

        gst_2b_reconciliation_service.log_discrepancies(
            timeline_service, firm_id=firm_id, client_id=body.client_id,
            period=period, summary=result.get("summary"))
        return result
    except HTTPException:
        raise
    except ValueError as e:
        # A bad period is the caller's mistake and its message is useful.
        raise HTTPException(status_code=422, detail=str(e)) from e
    except Exception as exc:
        _logger.exception("gstr2b reconciliation failed for %s %s",
                          body.client_id, body.period)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def inspect_gstr2b(*, body: GSTR2BUploadRequest, current_user: dict):
    """What this GSTR-2B file is, before anything is reconciled (gst-09).

    Reads the month and the recipient GSTIN off the FILE and says whether the
    client holds that registration — the two facts the screen used to ask a CA
    to type and to trust. WRITES NOTHING, and is a POST only because the request
    carries a multi-megabyte file: `test_a_2b_file_says_which_month_and_whose`
    counts the writes the database saw either side of the call.

    `ok` is the upload's own answer: true means `POST /gstr2b/upload` with this
    file will not be refused on the file's account. A refusal comes back as DATA
    (`ok: false` with `refusals`), not as an error, because a screen choosing a
    file needs to say what is wrong with it beside the file's name.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing is sent to a portal; the
    # file the CA downloaded from gst.gov.in is read here and nowhere else.
    """
    try:
        assert_client_access(current_user, body.client_id)
        parsed, intake = _2b_intake(current_user, body)
        reg = intake.registration
        return {
            "ok": intake.can_reconcile,
            "is_gstr2b": intake.is_gstr2b,
            "period": intake.period,
            "period_source": intake.period_source,
            "gstin": intake.gstin,
            "registration": ({"gstin": reg.gstin, "label": reg.label,
                              "is_primary": reg.is_primary} if reg else None),
            # A file that is not a 2B has no rule to fail: the parser's own
            # sentences are what is wrong with it.
            "refusals": (list(intake.refusals) if intake.is_gstr2b
                         else list(parsed.problems)),
            "problems": ((list(parsed.problems) + list(intake.notes))
                         if intake.is_gstr2b else []),
            "registration_caveat": intake.registration_caveat,
            "document_count": len(parsed.documents),
            "sections_seen": parsed.sections_seen,
            "generated_on": parsed.generated_on,
        }
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("gstr2b inspect failed for %s", body.client_id)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def bulk_gstr2b(*, body: GSTR2BBulkRequest, current_user: dict):
    """Reconcile several clients' GSTR-2B files in one action, each routed by the
    GSTIN inside it (gst-10).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing is sent to a portal; the
    # files the CA downloaded from gst.gov.in are read here and nowhere else.

    The request names no client: a file's recipient GSTIN (`data.gstin`) is
    matched against the registrations clients of THIS firm hold, narrowed to the
    clients the CALLER may see (`effective_client_ids` — a Partner sees every
    client of the firm, anyone else only their assigned book). A file whose
    GSTIN matches no such client is REPORTED and not stored, never defaulted to
    some client, and a file for a client outside the caller's book reads exactly
    like one nobody holds. See `services/gst_2b_bulk_service`.

    The answer is one row per file with its own status — reconciled,
    unmatched_gstin, ambiguous_gstin, refused, unreadable or failed — and never
    the per-document matches, which stay one click away on the client's own
    GSTR-2B tab. One file's failure is one row's, never the batch's.

    A request takes at most `MAX_FILES_PER_REQUEST` files: the browser aborts at
    45 seconds and never retries, so the screen sends them in turn.
    """
    try:
        firm_id = current_user["firm_id"]
        files = [{"name": f.name, "raw": f.raw_data} for f in body.files]

        from core.supabase_client import get_service_supabase, get_supabase
        # WHAT THE DROP DID IS KEPT (POST-A-057, migration 715), on the
        # privileged client naming the firm: nothing signed in reaches the two
        # tables. A drop named that is not this member's is refused before any
        # file is touched; one that cannot be recorded is reconciled as before
        # and the answer says it was not recorded.
        record_db = get_service_supabase()
        try:
            drop_id = gst_2b_drop_record.open_drop(
                record_db, firm_id=firm_id, member_id=current_user.get("id"),
                drop_id=str(body.drop_id) if body.drop_id else None)
        except gst_2b_drop_record.DropRefused as refused:
            raise HTTPException(status_code=409, detail=str(refused)) from refused
        try:
            out = gst_2b_bulk_service.process(
                get_supabase(), firm_id=firm_id, files=files,
                visible=effective_client_ids(current_user),
                can_access=lambda cid: can_reach_client(current_user, cid),
                change_refused=lambda cid: change_refusal(current_user, cid),
                created_by=current_user.get("id"), timeline=timeline_service)
        except Exception:
            # The request failed after its drop was opened: these files reached
            # the server and nothing says what became of them, so the drop
            # counts them rather than reading as complete.
            gst_2b_drop_record.count_unrecorded(record_db, firm_id=firm_id, drop_id=drop_id, n=len(files))
            raise
        recorded = gst_2b_drop_record.record(
            record_db, firm_id=firm_id, drop_id=drop_id, results=out["results"])
        out = {**out, "drop_id": drop_id, "recorded": recorded,
               "not_recorded": None if recorded else gst_2b_drop_record.NOT_RECORDED}
        return out
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("gstr2b bulk reconciliation failed")
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def read_gstr2b_bulk_drops(*, current_user: dict):
    """What the caller's latest bulk GSTR-2B drops did to each file (POST-A-057).

    Only the caller's own drops, newest first, each file in the order the
    server answered it. A file routed to a client the caller cannot see NOW is
    listed with its status and nothing about the client or what was found. A
    file the browser could not read never reached the server and is not here;
    the answer says so. Reads only; reconciles nothing again.
    """
    try:
        from core.supabase_client import get_service_supabase
        return gst_2b_drop_record.read_back(
            get_service_supabase(), firm_id=current_user["firm_id"],
            member_id=current_user.get("id"),
            may_see=lambda cid: can_access_client(current_user, cid))
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("gstr2b bulk drops read failed")
        raise HTTPException(status_code=503, detail="The record of your GSTR-2B drops could not be read. Please try again.") from exc


def read_gstr2b_reconciliation(*, client_id: str, period: PeriodMMYYYY, gstin: Optional[str] = None, current_user: dict):
    """What the last reconciliation for this period found, for one registration: each keeps its own (migration 794).

    The reason this exists at all: the reconciliation it replaces ran in the
    browser and threw its answer away on refresh, so reopening the screen next
    month started from zero and nothing on the Purchases tab could say whether
    a bill had been filed by its supplier.
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    return gst_2b_reconciliation_service.read_reconciliation(
        get_supabase(), firm_id=current_user["firm_id"],
        client_id=client_id, period=period, gstin=gstin)


def _ims_sheet(current_user: dict, client_id: str, period: str, gstin: Optional[str]) -> dict:
    """The stored reconciliation for the period and registration, turned into the IMS worksheet (POST-B-092)."""
    from domain.gst import ims_worksheet
    from core.supabase_client import get_supabase
    saved = gst_2b_reconciliation_service.read_reconciliation(
        get_supabase(), firm_id=current_user["firm_id"], client_id=client_id, period=period, gstin=gstin)
    return {**ims_worksheet.worksheet(saved.get("records") or []), "period": period,
            "reconciled": bool(saved.get("reconciled")), "gstin": saved.get("gstin") or gstin,
            "reconciled_at": saved.get("reconciled_at")}


def read_ims_worksheet(*, client_id: str, period: PeriodMMYYYY, gstin: Optional[str] = None, current_user: dict):
    """For each supplier document in this month's reconciled GSTR-2B, a suggestion for the Invoice Management System on the
    portal (accept, or keep pending) with the reason, read from the reconciliation (POST-B-092). Prepare-only: it writes nothing,
    acts on nothing and never suggests a rejection by itself. `reconciled` false means there is no reconciliation to read yet,
    which is not the same as a month with no supplier documents.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    assert_client_access(current_user, client_id)
    return _ims_sheet(current_user, client_id, period, gstin)


def download_ims_worksheet(*, client_id: str, period: PeriodMMYYYY, gstin: Optional[str] = None, current_user: dict):
    """The IMS worksheet as a CSV, headed by what it is (POST-B-092). Refused in words when the month has not been reconciled.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
    """
    import io

    from fastapi.responses import Response

    from domain.gst import ims_worksheet
    assert_client_access(current_user, client_id)
    sheet = _ims_sheet(current_user, client_id, period, gstin)
    if not sheet["reconciled"]:
        raise HTTPException(status_code=409, detail="This month's GSTR-2B has not been reconciled yet: upload it first, then "
                                                    "download the IMS worksheet.")
    buf = io.StringIO()
    writer = safe_writer(buf)
    writer.writerow([ims_worksheet.WHAT_THIS_IS])
    for row in ims_worksheet.csv_rows(sheet):
        writer.writerow(row)
    return Response(content=buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="ims-worksheet-{period}.csv"'})
