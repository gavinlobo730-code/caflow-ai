"""
Load what was filed, rebuild what the books say now, and diff them.

The comparison itself lives in domain/gst/exception_report.py and knows nothing
about a database. This module is the two reads that feed it.

WHAT COUNTS AS "WHAT WAS FILED"
    gstr1_returns.payload_json, on a return whose status is 'submitted'. Not the
    draft, and not a recomputation — the frozen GSTN JSON as at submission is the
    only record of what actually went to the portal, and it is what the CA will
    be asked about.

    A return still in draft has nothing to drift from: it is edited freely and
    re-derived from the books every time it is opened. Reporting exceptions
    against a draft would report the CA's own unsaved work back at them.

WHY A MISSING PAYLOAD IS NOT AN EMPTY ONE
    Returns submitted before task #148 wrote payload_json have status
    'submitted' and payload_json NULL. Comparing books against NULL would report
    every invoice in the period as "missing from the return" — a page of alarming
    findings describing nothing but our own past gap. That case is reported as
    what it is: unknown, not clean and not drifted.
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import HTTPException

from domain.gst import return_period
from domain.gst.exception_report import compare_payloads
from services import client_gst_registration_service as registrations
from services import gst_filing_record_service as filing_record

_logger = logging.getLogger("caflow.gst_exceptions")

# Only a submitted return is frozen. Anything else is still being worked on.
_SUBMITTED = "submitted"
#: The same value, public — for the GSTR-3B tie-out, which asks the same
#: question of the same row and must not restate the word.
SUBMITTED = _SUBMITTED


def gstr1_as_filed(db, firm_id: str, client_id: str, period: str,
                   gstin: str) -> Optional[dict]:
    """The submitted GSTR-1 for this client, period AND REGISTRATION.

    The GSTIN is REQUIRED, with no default. Migration 390 keyed
    `gstr1_returns` on (client, period, gstin), so a client with two
    registrations has two rows for one period, and this read used to take
    `.limit(1)` of whichever the database returned first — comparing the books
    against the WRONG registration's frozen payload and reporting its drift as
    the other's (GST-04). The same trap `gst_workspace._existing_return`
    records for the save path: a read matching on (client, period) alone is one
    registration away from answering about somebody else's return.
    """
    rows = (db.table("gstr1_returns")
            .select("id, period, gstin, status, payload_json, submitted_at, arn")
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .eq("period", period)
            .eq("gstin", gstin)
            .limit(1).execute().data) or []
    return rows[0] if rows else None


def filed_gstr1as(db, firm_id: str, client_id: str, gstin: str) -> dict[str, dict]:
    """{period: its filed GSTR-1A} of one registration (migration 974).

    The whole registration's in one read, remembered for a build that compares
    several months (`gst_read_memo`): there is at most one a period.
    """
    from core.db_paging import fetch_all
    from core.db_provider import privileged_for
    from services import gst_read_memo
    rows = gst_read_memo.remember(("gstr1a.filed", firm_id, client_id, gstin), lambda: fetch_all(
        lambda: privileged_for(db).table("gstr1a_statements").select("id, period, arn, filed_on, as_amended").eq("firm_id", firm_id)
        .eq("client_id", client_id).eq("gstin", gstin).eq("status", "filed"), label="gstr1a.filed"))
    return {str(r["period"]): r for r in rows}


def _filed_return(db, firm_id: str, client_id: str, period: str,
                  gstin: str) -> Optional[dict]:
    """`gstr1_as_filed`, with the period's filed GSTR-1A applied to it (POST-B-097, migration 974).

    Once a GSTR-1A is filed the portal holds the two together, and that is what
    the books are compared with: against the GSTR-1 alone, a correction already
    made would be proposed again for the next month's Table 9A. `gstr1a` says so
    on the row, with its own ARN and day.
    """
    row = gstr1_as_filed(db, firm_id, client_id, period, gstin)
    if not row or row.get("status") != _SUBMITTED or not row.get("payload_json"):
        return row
    made = filed_gstr1as(db, firm_id, client_id, gstin).get(str(period))
    if not made:
        return row
    return {**row, "payload_json": made["as_amended"], "gstr1a": {"arn": made.get("arn"), "filed_on": made.get("filed_on")}}


def filed_gstr1(db, firm_id: str, client_id: str, period: str,
                gstin: str) -> Optional[dict]:
    """The stored GSTR-1 row for this client, period AND registration, whatever
    its status — or None. Public so the GSTR-3B tie-out reads the same row, by
    the same key, that the exception report does (GST-07); the caller decides
    what a draft or a payload-less row means."""
    return _filed_return(db, firm_id, client_id, period, gstin)


def filed_on(db, firm_id: str, client_id: str, period: str,
             arn: Optional[str] = None) -> Optional[str]:
    """The date the CA stated this period's GSTR-1 was filed (ISO), or None.

    `submitted_at` on the return row is when it was RECORDED here and is kept
    beside this under its own name (`filed_at`); a screen that prints a filing
    date prints this one, and says "recorded" when there is none. The period is
    the return's stored key, so a QRMP quarter is asked for by its first month and
    the quarter's one filing answers. `arn` is the RETURN's own, which is how a
    client with several registrations keeps another registration's date off this
    one (`gst_filing_record_service.stated_filed_date` says why).

    Asked by the GSTR-3B tie-out, the one screen that prints it, and not by
    `gstr1_exceptions`, which the amendment build calls once per earlier period
    and which would pay a read per call for a value nothing there shows.
    """
    try:
        first_day = return_period.month_bounds(period)[0]
    except ValueError:
        # Not a return period: there is no filing to look up, and the caller prints 'recorded' rather than a date.
        return None
    return filing_record.stated_filed_date(
        db, firm_id, client_id, filing_record.FILING_TYPE_GSTR1, first_day, arn=arn,
        client_holds_several=lambda: len(registrations.held(db, firm_id, client_id)) > 1)


def drift_since_filing(db, firm_id: str, client_id: str, period: str,
                       gstin: str, filed_payload: dict,
                       *, frequency: Optional[str] = None) -> tuple[dict, dict]:
    """(the GSTR-1 the books would build now, its comparison with the filed one).

    ONE implementation of "rebuild and diff", shared by the Amendments tab's
    report and the GSTR-3B tie-out, so the two cannot disagree about what has
    moved. The whole `gstr1_from_books` result comes back and not only its
    payload, because the tie-out also needs the documents that build could not
    carry (`payload_gaps`).

    `frequency` is the registration's own and is OMITTED by the exception
    report, exactly as before — which means a QRMP quarter's filed return is
    compared there against ONE month of books. That is recorded rather than
    changed here; the tie-out passes it.
    """
    from services.gst_return_service import gstr1_from_books
    # The rebuild is for the RETURN (its payload and its gaps), never for the ledger reconciliation that `gstr1_from_books` also makes:
    # no caller of this reads it, and it is the heaviest read of the build (every entry in the window, then every line of each),
    # paid once per earlier filed period by an amendment build (POST-A-265). Nor does it read the challans and vouchers Table 13
    # declares (POST-A-415): `compare_payloads` never looks at Table 13, so those reads are not paid once per earlier period either.
    books_return = gstr1_from_books(
        db, firm_id, client_id, period, gstin, frequency=frequency, reconcile_to_ledger=False,
        with_table_13_coverage=False) or {}
    return books_return, compare_payloads(filed_payload,
                                          books_return.get("payload") or {})


def gstr1_exceptions(db, firm_id: str, client_id: str, period: str,
                     gstin: Optional[str] = None) -> dict:
    """What has moved in `period` since its GSTR-1 was filed.

    `gstin` names the REGISTRATION, and omitting it means the client's primary —
    what every caller predating migration 390 meant. One the client does not
    hold is a 422 from `client_gst_registration_service.resolve`, never a silent
    fall back to the primary: comparing one registration's books against
    another's return is the failure this parameter exists to prevent.

    Returns a `status` the caller can branch on rather than raising, because
    "this period was never filed" is a perfectly ordinary answer to this
    question and not an error:

        not_filed        — no submitted return for the period
        payload_missing  — submitted, but no frozen payload to compare against
        ok               — compared; see `report`
    """
    try:
        registration = registrations.resolve(db, firm_id, client_id, gstin)
    except HTTPException as e:
        # A client with NO registration at all and none asked for has filed no
        # GSTR-1, which is the ordinary "not filed" answer and not an error. An
        # unknown GSTIN is still refused, and so is a missing client.
        if gstin or e.status_code != 422:
            raise
        return {
            "status": "not_filed",
            "period": period,
            "message": "This client has no GST registration recorded, so no GSTR-1 "
                       "can have been filed for it.",
        }
    filed = _filed_return(db, firm_id, client_id, period, registration.gstin)

    if not filed or filed.get("status") != _SUBMITTED:
        return {
            "status": "not_filed",
            "period": period,
            "message": "This period's GSTR-1 has not been filed, so there is nothing "
                       "to compare the books against.",
        }

    payload = filed.get("payload_json")
    if not payload:
        return {
            "status": "payload_missing",
            "period": period,
            "filed_at": filed.get("submitted_at"),
            "arn": filed.get("arn"),
            "message": "This return was marked filed before the submitted payload was "
                       "recorded, so there is nothing to compare against. Anything that "
                       "changed since then cannot be detected automatically for this "
                       "period.",
        }

    # The books as they stand now, through the same builder that produced the
    # frozen payload — so a difference is a real difference and not two
    # different renderings of the same facts.
    gstin = filed.get("gstin") or registration.gstin
    _books_return, report = drift_since_filing(
        db, firm_id, client_id, period, gstin, payload)
    return {
        "status": "ok",
        "period": period,
        "gstin": gstin,
        # WHAT THE COMPARISON CANNOT SEPARATE (GST-05). The books side is built
        # from the client-wide documents, so for a client with several
        # registrations a "missing from the return" finding may belong to a
        # DIFFERENT registration's return. Always present, null where the
        # client holds one.
        "registration_caveat": registrations.documents_not_split_caveat(
            db, firm_id, client_id, gstin),
        "filed_at": filed.get("submitted_at"),
        "arn": filed.get("arn"),
        # The GSTR-1A already filed for the period, whose entries are in what the books are compared with (POST-B-097); None where none is recorded.
        "gstr1a": filed.get("gstr1a"),
        **report,
    }
