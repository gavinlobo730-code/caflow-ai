"""
Everything a period's GSTR-1 has to carry from earlier periods already filed.

A return being prepared for July may need to declare corrections to April, May
and June — CGST Act §37 puts them in the current return's amendment tables, and
there is no other route because a filed return cannot be revised.

So this walks BACK: every submitted return before the target period, run through
the exception report (#151), each finding turned into an amendment entry (#152).

WHY IT LOOKS AT EVERY EARLIER PERIOD AND NOT JUST THE PREVIOUS ONE
    Drift is not discovered in the month it happens. An invoice edited in
    September may belong to a return filed in April, and nothing forces anyone
    to look at April again. If this only checked the immediately preceding
    period, a correction missed once would be missed for ever.

THE DEADLINE, REPORTED AND NEVER ENFORCED
    Amendments close on 30 November following the end of the financial year, or
    on the annual return, whichever is earlier (§37(3), Finance Act 2022). After
    that the correction cannot be declared at all.

    Every proposal carries its window, and an out-of-time one is still listed —
    dropping it would hide the single most important thing a CA can be told
    about a period, which is that it can no longer be fixed. What closes is the
    option, not the reporting.
"""
from __future__ import annotations

import contextvars
import logging
import threading
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from datetime import date
from typing import Optional

from core.ist_clock import ist_date_of, ist_today
from domain.gst.amendment_proposal import propose
from domain.gst import operator_amendments
from domain.gst.amendments import SECTION_TABLE, group_amendments, merge_into_payload
from domain.gst.correction_window import fy_label, is_actionable, window_for
from services import gst_read_memo
from services.gst_exception_service import gstr1_exceptions
from services import gst_registration_scope

_logger = logging.getLogger("caflow.gst_amendments")

_SUBMITTED = "submitted"
PAGE = 1000

#: How many earlier periods are rebuilt from the books at once, IN THIS PROCESS (POST-A-265). Each rebuild is a few dozen reads from a host a
#: continent from its database, about a second apiece, and they are independent of one another; the number is a ceiling on the connections
#: the process may hold for this, shared by every request, not a tuning knob, so it is small.
_MAX_PARALLEL_REBUILDS = 4


def _sort_key(period: str) -> tuple:
    """MMYYYY as (year, month) so periods order chronologically.

    Sorting the raw string puts '012026' before '062025', which would walk the
    periods in the wrong order and name the wrong month in an `omon`.
    """
    s = str(period or "")
    if len(s) != 6 or not s.isdigit():
        return (0, 0)
    return (int(s[2:]), int(s[:2]))


def annual_returns_filed(db, firm_id: str, client_id: str) -> dict:
    """FY label -> the date this client's GSTR-9 for that year was furnished.

    THE HALF OF §37(3) NOTHING SUPPLIED (GST-09). `window_for` has always
    accepted the annual-return date and `correction_window_closes` has always
    honoured it — and no production caller ever passed one, so every window came
    back as the 30 November outer limit and `shortened_by_annual_return` was
    permanently False. A client who filed GSTR-9 for FY 2025-26 in August 2026
    lost the right to amend that year in August; the CA was being told they had
    until November, and §16(4) makes the same date the end of the ITC claim.

    ONE DATE PER FINANCIAL YEAR, not one for the call. `outstanding_amendments`
    walks every earlier filed period, and those periods can straddle two
    financial years — a July return carrying corrections back to the previous
    March. A single date applied to all of them would shorten the wrong year.

    THE DATE IS AN IST DATE. `submitted_at` is `timestamptz`, UTC on disk, and
    the statute counts days in India: a return furnished at 20:00 UTC on 30
    November is 01:30 IST on 1 December, and the two readings fall on opposite
    sides of the cutoff. Converted here rather than truncated.

    GSTR-9 rows live in `gstr1_returns` with `return_type='gstr9'` — migration
    053 put them in the same table — so this reads the store the workspace
    writes rather than `public.filings`, which records only GSTR-1 and GSTR-3B.
    """
    rows = (db.table("gstr1_returns")
            .select("financial_year, status, return_type, submitted_at")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("return_type", "gstr9").eq("status", _SUBMITTED)
            .limit(PAGE).execute().data) or []

    out: dict = {}
    for r in rows:
        fy = (r.get("financial_year") or "").strip()
        filed = ist_date_of(r.get("submitted_at"))
        if not fy or filed is None:
            # A submitted row with no date cannot shorten anything, and guessing
            # one would shorten it wrongly. The 30 November limit still applies.
            continue
        # The EARLIEST submission wins if a year somehow carries two: the window
        # closed when the annual return was first furnished.
        if fy not in out or filed < out[fy]:
            out[fy] = filed
    return out


def annual_returns_filed_safely(db, firm_id: str, client_id: str) -> dict:
    """`annual_returns_filed`, but a read failure is an empty map, not a 500.

    Deliberately NOT fail-closed, and the direction is argued: this shortens a
    window. Failing "closed" here would mean reporting a correction as expired
    because a lookup failed, which sends the CA to §16(4) relief they do not
    need; failing open leaves the 30 November statutory limit, which is exactly
    what the code did before this existed. The other direction is the one that
    costs a client their credit, and it is guarded by the window being REPORTED
    on every proposal rather than silently applied.
    """
    try:
        return annual_returns_filed(db, firm_id, client_id)
    except Exception as e:                                        # noqa: BLE001
        _logger.warning(
            "annual return dates unavailable (%s) — correction windows fall back "
            "to the 30 November statutory limit", e)
        return {}


_REBUILD_POOL: Optional[ThreadPoolExecutor] = None
_REBUILD_POOL_LOCK = threading.Lock()


def _rebuild_pool() -> ThreadPoolExecutor:
    """The ONE pool the earlier-period rebuilds of every request in this process share, so `_MAX_PARALLEL_REBUILDS` bounds the reads the
    process has in flight and not the reads of each request (ten partners pressing Build at once would otherwise hold forty)."""
    global _REBUILD_POOL
    with _REBUILD_POOL_LOCK:
        if _REBUILD_POOL is None:
            _REBUILD_POOL = ThreadPoolExecutor(max_workers=_MAX_PARALLEL_REBUILDS, thread_name_prefix="gstr1-rebuild")
        return _REBUILD_POOL


def _prime_reads(db, firm_id: str, client_id: str, periods: list[str]) -> None:
    """Read ONCE what every earlier period's rebuild would otherwise read again (POST-A-265): the documents of the whole span the periods
    cover (invoices, cancelled invoices, credit notes, debit notes, their lines and customers), into the memo the rebuilds answer from.

    The span is the first day of the earliest period to the last day of the latest, the monthly window each rebuild uses, so a gap between
    two filed periods is read too (a few rows that nobody asks for, against a round trip per period). The classification it makes is the
    rebuild's own (`_classified_sales_documents`) and is discarded: what is kept is what was read. A failure here is reported and costs
    only the saving: each period then reads for itself, exactly as it did before the memo."""
    try:
        from domain.gst import return_period
        from services import gst_return_service as grs
        spans = [return_period.resolve(p, None) for p in periods]
        lo, hi = min(w.start for w in spans), max(w.end for w in spans)
    except Exception as exc:                                    # noqa: BLE001
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="gst_amendments.prime_reads.window", firm_id=firm_id, client_id=client_id)
        return None
    memo = gst_read_memo.active()
    if memo is not None:
        memo.window = (lo, hi)
    try:
        grs._classified_sales_documents(db, firm_id, client_id, lo, hi)
        grs._cancelled_sales(db, firm_id, client_id, lo, hi)
    except Exception as exc:                                    # noqa: BLE001
        from core.observability import capture_soft_failure
        capture_soft_failure(exc, operation="gst_amendments.prime_reads", firm_id=firm_id, client_id=client_id)
    return None


def _exception_reports(db, firm_id: str, client_id: str, periods: list[str], gstin: Optional[str] = None) -> list[dict]:
    """`gstr1_exceptions` for each of `periods`, IN THE ORDER GIVEN, several at a time, sharing what they would each read again.

    With more than one period the rebuilds run inside a read memo (`services/gst_read_memo`, POST-A-265): the client-wide reads (the client,
    its registrations, the year's turnover, whether its advances bear tax) are made once, and the documents of the whole span are read once
    (`_prime_reads`) and sliced per period. The answer is the same as without it, which `tests/test_an_amendment_build_reads_what_it_shares_once.py`
    holds against the per-period reads. One period reads for itself."""
    if len(periods) <= 1:
        return _run_exception_reports(db, firm_id, client_id, periods, gstin)
    with gst_read_memo.scope():
        _prime_reads(db, firm_id, client_id, periods)
        return _run_exception_reports(db, firm_id, client_id, periods, gstin)


def _run_exception_reports(db, firm_id: str, client_id: str, periods: list[str], gstin: Optional[str] = None) -> list[dict]:
    """`gstr1_exceptions` for each of `periods`, IN THE ORDER GIVEN, several at a time.

    THE ANSWER IS THE SEQUENTIAL ONE. The caller reads the reports oldest first and builds its lists in that order, so the reports are
    returned in the order asked for whichever finishes first. Every report is the one `gstr1_exceptions` gives, and the rebuild behind it
    is `drift_since_filing`, the single comparison the tie-out shares, so nothing about WHAT is compared changes; only how long it waits.

    A FAILURE STOPS THE REST, AS IT DID WHEN THE PERIODS RAN ONE AFTER ANOTHER. Tasks are taken from the pool's queue in the order they were
    submitted, so when one raises, every period before it has already started: the ones not yet started are cancelled, the ones in flight
    are waited for (they only read), and the exception raised is the lowest-numbered period's, the one a sequential walk would have hit.

    The reads are independent (a different period each, no shared state) and the client is the one `httpx` documents as safe to share
    across threads, the pattern `domain/reporting/sources.py` and `hub_service` already use. Each task runs in a copy of the caller's
    context so the request id and the error-tracking scope follow the work into the thread. The pool is the process's, not the request's.

    This shortens the wall clock of a build with many earlier filed periods from the sum of their rebuilds to roughly a quarter of it;
    the reads they share are made once by `_exception_reports`' memo.
    """
    if len(periods) <= 1 or _MAX_PARALLEL_REBUILDS <= 1:
        return [gstr1_exceptions(db, firm_id, client_id, p, gstin) for p in periods]
    pool = _rebuild_pool()
    futures = [pool.submit(contextvars.copy_context().run, gstr1_exceptions, db, firm_id, client_id, p, gstin) for p in periods]
    wait(futures, return_when=FIRST_EXCEPTION)
    if any(f.done() and not f.cancelled() and f.exception() is not None for f in futures):
        for f in futures:
            f.cancel()
        wait([f for f in futures if not f.cancelled()])
        for f in futures:
            failed = None if f.cancelled() else f.exception()
            if failed is not None:
                raise failed
    return [f.result() for f in futures]


def _earlier_filed_periods(db, firm_id: str, client_id: str, period: str) -> list[str]:
    """Every submitted GSTR-1 period before `period`, oldest first."""
    # The open scope's registration's own filed returns (POST-B-091): each registration files its own GSTR-1.
    rows = gst_registration_scope.keep_by((db.table("gstr1_returns").select("period, status, gstin")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("status", _SUBMITTED)
            .limit(PAGE).execute().data) or [], "gstin")
    target = _sort_key(period)
    periods = [r["period"] for r in rows
               if r.get("period") and _sort_key(r["period"]) < target]
    return sorted(set(periods), key=_sort_key)


# ── What an earlier return has ALREADY declared (gst-33) ─────────────────────
#
# `outstanding_amendments` diffs each earlier filed return's FROZEN payload
# against the books as they stand now. The frozen payload never changes — that
# is what "a filed GSTR-1 can never be revised" means — so a correction declared
# in July's return leaves June's frozen payload exactly as different from the
# books as it was before. Nothing noticed that July had already declared it, so
# August proposed the same amendment again, and so would September, for as long
# as June's §37(3) window stayed open.
#
# That was tolerable while the merged file was something a CA asked for by name.
# Once the main build carries the amendments by default it would have re-declared
# the same correction in every month's upload, so the question "has a later
# filed return already said this?" is asked here, where the proposals are made.
#
# THE TEST IS THE ENTRY ITSELF. An amendment re-declares the WHOLE entry with its
# corrected figures, so an identical (section, group, node) in a later SUBMITTED
# return is the same statement made twice — and a correction the books have
# since moved on from is a DIFFERENT node, which is still proposed.

#: Amendment section -> (the key its buckets group on, the key holding the nodes).
#: The inverse of `domain.gst.amendments.group_amendments`; a test pins the two.
_NESTED_SECTIONS = {
    "b2ba": ("ctin", "inv"),
    "cdnra": ("ctin", "nt"),
    "b2cla": ("pos", "inv"),
    "expa": ("exp_typ", "inv"),
}
_FLAT_SECTIONS = ("cdnura", "b2csa")


def declared_entries(payload: Optional[dict]) -> list[dict]:
    """Every amendment entry a stored GSTR-1 payload declares, as the same
    {section, group, node} triples `group_amendments` was built from."""
    out: list[dict] = list(operator_amendments.entries_of(payload))
    for section, rows in (payload or {}).items():
        if section in _FLAT_SECTIONS:
            for node in rows or []:
                out.append({"section": section, "group": "", "node": node})
        elif section in _NESTED_SECTIONS:
            group_key, list_key = _NESTED_SECTIONS[section]
            for bucket in rows or []:
                for node in (bucket or {}).get(list_key) or []:
                    out.append({"section": section,
                                "group": (bucket or {}).get(group_key) or "",
                                "node": node})
    return out


def _submitted_amendment_declarations(db, firm_id: str, client_id: str) -> list[tuple[str, list[dict]]]:
    """[(period, entries it declared)] for every SUBMITTED return that declares
    any. A saved-but-unfiled return declares nothing: until it is filed the
    correction has not been made, and suppressing it would hide it."""
    rows = gst_registration_scope.keep_by((db.table("gstr1_returns").select("period, status, payload_json, gstin")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("status", _SUBMITTED)
            .limit(PAGE).execute().data) or [], "gstin")
    declared = []
    for r in rows:
        payload = r.get("payload_json")
        if not r.get("period") or not isinstance(payload, dict):
            continue
        entries = declared_entries(payload)
        if entries:
            declared.append((r["period"], entries))
    return declared


def split_already_declared(entries: list[dict], source: str, target: str,
                           declared: list[tuple[str, list[dict]]]) -> tuple[list[dict], list[dict]]:
    """(entries still to declare, entries an earlier return already declared).

    Only a return filed AFTER the source period and BEFORE the target counts:
    a return before the source cannot be amending a correction that did not yet
    exist, and the target itself is the return being prepared.
    """
    lo, hi = _sort_key(source), _sort_key(target)
    between = [(p, es) for p, es in declared if lo < _sort_key(p) < hi]
    fresh: list[dict] = []
    already: list[dict] = []
    for entry in entries:
        node = entry.get("node")
        group = entry.get("group") or ""
        hit = next((p for p, es in between
                    if any(d["section"] == entry.get("section") and d["group"] == group
                           and d["node"] == node for d in es)), None)
        if hit is None:
            fresh.append(entry)
        else:
            already.append({
                "section": entry.get("section"),
                "table": SECTION_TABLE.get(entry.get("section"), ""),
                "from_period": source,
                "declared_in": hit,
                "original_ref": (node.get("oinum") or node.get("ont_num")
                                 or node.get("omon") or ""),
            })
    return fresh, already


def outstanding_amendments(
    db, firm_id: str, client_id: str, period: str, *,
    as_of: Optional[date] = None,
    annual_returns_filed: Optional[dict] = None,
    gstin: Optional[str] = None,
) -> dict:
    """`_outstanding_amendments` for the registration `gstin` names (None: the main one), POST-B-091: its own earlier filed returns,
    rebuilt from its own documents, and what its own filed returns already declared. The scope follows the rebuilds into the pool's
    threads, which run in a copy of this context."""
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin) as registration:
        return _outstanding_amendments(db, firm_id, client_id, period, as_of=as_of, annual_returns_filed=annual_returns_filed,
                                       gstin=registration.gstin if registration else gstin)


def _outstanding_amendments(
    db, firm_id: str, client_id: str, period: str, *,
    as_of: Optional[date] = None,
    annual_returns_filed: Optional[dict] = None,
    gstin: Optional[str] = None,
) -> dict:
    """Amendments a GSTR-1 for `period` should carry from earlier filed periods.

    Returns the proposals per source period, the grouped GSTN sections ready to
    merge, and the two things that are NOT amendments: documents to carry
    forward into this period's ordinary tables, and cancellations that need the
    CA to decide.

    Each proposal carries the §37(3) / §16(4) correction window for its source
    period. `as_of` so the question can be asked as at a period end rather than
    only today, and so the answer is not a function of when it is asked.

    `annual_returns_filed` maps FY label -> the date this client's GSTR-9 for
    that year was furnished, and is RESOLVED FROM THE BOOKS when not supplied —
    which is the whole of GST-09: the parameter that preceded it was a single
    date, nothing ever passed one, and a single date is the wrong shape anyway
    because the source periods can straddle two financial years. Pass `{}` to
    ask the question as if no annual return had been filed.
    """
    today = as_of or ist_today()
    if annual_returns_filed is None:
        annual_returns_filed = annual_returns_filed_safely(db, firm_id, client_id)
    proposals: list[dict] = []
    entries: list[dict] = []
    carry_forward: list[dict] = []
    needs_decision: list[dict] = []
    expired: list[dict] = []
    closing_soon: list[dict] = []
    already_declared: list[dict] = []
    # Read once, and only if some period actually has a correction to propose —
    # a client with no drift pays nothing for this.
    declared: Optional[list] = None

    sources = _earlier_filed_periods(db, firm_id, client_id, period)
    for source, report in zip(sources, _exception_reports(db, firm_id, client_id, sources, gstin), strict=True):
        if report.get("status") != "ok" or report.get("clean"):
            continue
        proposal = propose(report, original_period=source)
        if not any(proposal["counts"].values()):
            continue

        window = window_for(
            source, as_of=today,
            annual_return_filed_on=annual_returns_filed.get(fy_label(source)))
        proposal["window"] = window
        proposals.append(proposal)

        # An out-of-time correction is REPORTED, never dropped. It is separated
        # so the CA is not offered a fix that no longer exists, and so the fact
        # that a period has passed beyond repair cannot be missed among the
        # ones that are still actionable.
        if not is_actionable(window):
            expired.append({"period": source, "window": window,
                            "counts": proposal["counts"]})
            continue
        if window and window.get("status") == "closing_soon":
            closing_soon.append({"period": source, "window": window,
                                 "counts": proposal["counts"]})

        # What a LATER filed return has already said is not said again. Only
        # the ENTRIES are filtered: a carry-forward or a decision is not an
        # amendment and is reported as before.
        if declared is None:
            declared = _submitted_amendment_declarations(db, firm_id, client_id)
        fresh, already = split_already_declared(
            proposal["entries"], source, period, declared)
        entries.extend(fresh)
        already_declared.extend(already)
        for item in proposal["carry_forward"]:
            carry_forward.append({**item, "from_period": source, "window": window})
        for item in proposal["needs_decision"]:
            needs_decision.append({**item, "from_period": source, "window": window})

    sections = group_amendments(entries)

    return {
        "period": period,
        "source_periods": [p["original_period"] for p in proposals],
        "proposals": proposals,
        # Ready to fold into the target period's payload via
        # apply_amendments(); kept separate so the CA sees the un-amended
        # return alongside what would be added to it.
        "sections": sections,
        "carry_forward": carry_forward,
        "needs_decision": needs_decision,
        # Corrections a LATER filed return has already declared, left out of
        # `sections` and named here so nothing is hidden: "why is this not in
        # the file" has an answer on the screen.
        "already_declared": already_declared,
        # Periods whose §37(3) / §16(4) window has already closed. They carry
        # real drift that can no longer be declared — the output tax stays
        # understated or the credit is simply lost. Nothing here can fix them;
        # they are surfaced because a CA needs to know what is beyond repair.
        "expired": expired,
        # Still fixable, but not for much longer.
        "closing_soon": closing_soon,
        "as_of": today.isoformat(),
        "counts": {
            "amendments": len(entries),
            "carry_forward": len(carry_forward),
            "needs_decision": len(needs_decision),
            "already_declared": len(already_declared),
            "source_periods": len(proposals),
            "expired_periods": len(expired),
            "closing_soon_periods": len(closing_soon),
        },
        "rule": "CGST Act §37 — corrections to a filed GSTR-1 are declared in a "
                "later period's amendment tables. The window closes on 30 November "
                "following the financial year end, or on the day the annual return "
                "is furnished if that is earlier.",
        # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here is added to a
        # return until the CA confirms it.
        "ca_review_required": True,
    }


def apply_amendments(payload: dict, outstanding: Optional[dict]) -> dict:
    """Fold the proposed amendment sections into a period's payload.

    Deliberately a separate call rather than something outstanding_amendments
    does on its way past: adding an amendment to a return is the CA's decision,
    and a function that reported and filed in one step would make the review
    step easy to skip.
    """
    return merge_into_payload(payload, (outstanding or {}).get("sections") or {})
