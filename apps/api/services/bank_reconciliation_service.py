"""
Bank reconciliation service (Banking B.4) — session → tie-out → report.

Reconciles a bank account's POSTED ledger against its statement for a period:
open a session, manually reconcile/unreconcile posted transactions (never
automatic — explicit human confirmation), and complete it only when the balance
ties out (Opening + Deposits − Withdrawals ± Adjustments = Closing). A completed
session is immutable. All money is integer paise; firm/client isolation is
enforced on every query.
"""
from __future__ import annotations

import io
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all, fetch_all_ordered

from domain.banking import reconciliation as recon
from domain.banking import brs as brs_domain
from domain.banking import entry as E
from domain.day_text import day_text
from services.timeline_service import timeline_service
from core.observability import capture_soft_failure
from core.authz import scope_query_to_clients
from core.db_provider import privileged_for
from domain.money_sentence import rupee_text
from domain.spreadsheet_file import safe_writer

_logger = logging.getLogger("caflow.bank_reconciliation")

_MUTABLE = ("open", "in_progress")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _d(value) -> str:
    """Normalise a date/timestamp to YYYY-MM-DD for range comparison."""
    return str(value)[:10]



def _instant(value) -> Optional[datetime]:
    """A stored timestamp as an aware instant, or None where there is none (a naive one is read as UTC, as PostgREST sends them)."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        # Not a timestamp: such a value says nothing about when a line arrived, so it is not counted as arriving late.
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)

class BankReconciliationService:

    # ── session fetch / scoping ────────────────────────────────────────────────
    def _get_session(self, db, firm_id: str, recon_id: str) -> dict:
        res = (privileged_for(db).table("bank_reconciliations").select("*")
               .eq("id", recon_id).eq("firm_id", firm_id).maybe_single().execute())
        if not res.data:
            raise HTTPException(status_code=404, detail="Reconciliation not found.")
        return res.data

    def _require_mutable(self, session: dict) -> None:
        if session.get("status") == "completed":
            raise HTTPException(status_code=409,
                                detail="Reconciliation is completed and can no longer be edited.")

    def assert_line_is_not_certified(self, db, firm_id: str, txn: dict) -> None:
        """Refuse to disturb a bank line that a COMPLETED reconciliation certified.

        WHY THIS EXISTS OUTSIDE THIS MODULE'S OWN PATHS
            _require_mutable guards every edit route this service owns, so a
            completed session cannot be re-reconciled, re-balanced or adjusted.
            It guards nothing outside them, and undoing a posted bank line is
            outside them: bank_posting_service.undo checked match_status, the
            journal's source_type and the period lock, and never read
            reconciliation_id at all (it still does not — it asks this).

            The result was a certified reconciliation that silently stopped
            tying. Undo reverses the journal, which moves the book balance the
            snapshot was signed against, while `reconciliation_id` and
            `reconciled` stay set on the row — so the completed session still
            counts the line as cleared and its frozen snapshot still shows the
            old balance. Nothing recomputes a completed session, so nobody finds
            out until someone reads a reconciliation report that no longer
            agrees with the ledger it certifies.

        WHY ONLY 'completed'
            An open or in_progress session is recomputed at completion — the
            tie-out and the every-in-period-line-reviewed guard both run then,
            from the rows as they are — so an undo inside one is self-correcting
            and refusing it would only obstruct the CA. Only a completed session
            has an answer that nothing will re-check.

        WHY REFUSE RATHER THAN CLEAR THE FLAG
            Clearing reconciliation_id would let the undo through and leave the
            completed session's frozen snapshot describing a cleared set that no
            longer exists — the same divergence, minus the evidence. Reopening
            is the path this module already provides for exactly this, and it is
            deliberately expensive: Partner-only, a substantive reason, audit
            log, timeline entry, and the signed snapshot pushed onto
            reopen_history rather than overwritten. The remedy is named in the
            refusal so the CA is not left guessing.

        `status` is read through _get_session, so "completed" has one definition
        and this cannot drift from _require_mutable's.
        """
        recon_id = txn.get("reconciliation_id")
        if not recon_id:
            return
        session = self._get_session(db, firm_id, str(recon_id))
        if session.get("status") != "completed":
            return
        raise HTTPException(
            status_code=409,
            detail=("This line is part of a completed bank reconciliation "
                    f"({day_text(session.get('period_start'))} to {day_text(session.get('period_end'))}). "
                    "Reopen that reconciliation first — undoing the line now would "
                    "move the balance its signed statement was certified against."))

    def _account_statement_ids(self, db, firm_id: str, bank_account_id: str) -> list[str]:
        res = (privileged_for(db).table("bank_statements").select("id")
               .eq("firm_id", firm_id).eq("bank_account_id", bank_account_id).execute())
        return [r["id"] for r in (res.data or [])]

    def _account_txns(self, db, firm_id: str, bank_account_id: str) -> list[dict]:
        """EVERY transaction belonging to the account's statements, passed or not.

        The filter used to live inside this fetch, and that is BANK-23: a line
        the CA has not passed yet is on the bank statement — the bank moved the
        money — but it is not in the books, so it is precisely a source of the
        difference the reconciliation exists to explain. Dropping it here meant
        it reached no bucket at all, so the tie-out failed by its amount while
        the screen said "0 unreconciled" and offered nothing to click.

        So the fetch returns everything and `_classify` splits it. One round
        trip either way — apps/api is in Singapore and Postgres in Mumbai, and
        a second query for the unpassed half would be a second crossing.
        """
        stmt_ids = self._account_statement_ids(db, firm_id, bank_account_id)
        if not stmt_ids:
            return []
        # PAGED: a reconciliation that only saw the first 1000 lines would tie
        # out against part of the statement and call the rest a difference.
        return fetch_all(
            lambda: (privileged_for(db).table("bank_transactions").select("*")
                     .eq("firm_id", firm_id).in_("statement_id", stmt_ids)),
            label="reconciliation._account_txns")

    def _session_txns(self, db, firm_id: str, session: dict) -> list[dict]:
        """The lines ONE session can reach — the period, plus its own claims.

        BANK-07's second half. `_account_txns` fetches every transaction the
        account has ever carried and `_classify` then throws most of them away
        in Python, so a client three years into an engagement ships three years
        of statement lines across the Singapore-to-Mumbai hop to answer a
        question about one month. That is the rule in CLAUDE.md under
        "Reporting performance": what crosses the wire is proportional to the
        ANSWER, not to the ledger.

        THE OBVIOUS PREDICATE IS WRONG, AND THAT IS THE WHOLE DIFFICULTY.
        A plain `transaction_date BETWEEN start AND end` is the natural reading
        of "bound it to the period", and it silently breaks the `reconciled`
        bucket — the one bucket `_classify` deliberately does NOT apply
        `in_range` to. A cheque written on 28 March and cleared on 3 April is
        claimed by the April session and belongs to it whatever its own date
        says; dropping it would take its amount out of the tie-out and out of
        the certified summary, which is the failure this screen exists to
        prevent. What the four buckets need is the UNION:

            transaction_date within the period    (any reconciliation)
            OR reconciliation_id = this session   (any date)

        TWO QUERIES RATHER THAN ONE `or_`, and the trade is the opposite of the
        one `_account_txns` records. There the rejected second crossing would
        have been the SAME SIZE as the first — half the statement either way.
        Here the second is bounded by what this one session has already
        claimed, and it is what removes an unbounded scan of the account's
        whole history; two small crossings beat one that grows for ever. It
        also keeps a PostgREST or-expression out of the code, which matters
        because the fakes that stand in for the database in this suite would
        each need to parse one.

        `_classify` is UNCHANGED and still filters in Python: it is the
        definition of the four buckets, and narrowing the fetch must not become
        a second, quieter copy of it. A test asserts the two agree on a fixture
        carrying a row in each limb.
        """
        stmt_ids = self._account_statement_ids(db, firm_id, session["bank_account_id"])
        if not stmt_ids:
            return []
        # PAGED for _account_txns' reason: a reconciliation that saw only the
        # first 1000 lines would tie out against part of the statement and call
        # the rest a difference. `select("*")` carries the cursor column.
        in_period = fetch_all(
            lambda: (privileged_for(db).table("bank_transactions").select("*")
                     .eq("firm_id", firm_id).in_("statement_id", stmt_ids)
                     .gte("transaction_date", session["period_start"])
                     .lte("transaction_date", session["period_end"])),
            label="reconciliation._session_txns.period")
        ours = fetch_all(
            lambda: (privileged_for(db).table("bank_transactions").select("*")
                     .eq("firm_id", firm_id).in_("statement_id", stmt_ids)
                     .eq("reconciliation_id", session["id"])),
            label="reconciliation._session_txns.claimed")
        # Merged on id: a line can satisfy both limbs, and counting it twice
        # would double its amount in the tie-out.
        by_id = {t["id"]: t for t in in_period}
        for t in ours:
            by_id.setdefault(t["id"], t)
        return list(by_id.values())

    def _posted_account_txns(self, db, firm_id: str, bank_account_id: str) -> list[dict]:
        """All POSTED transactions belonging to the account's statements.

        Kept, with its meaning intact, for the callers that genuinely want only
        what is in the books: the opening-balance suggestion accumulates
        reconciled closing balances, and the match lookup resolves ids to
        journals. Neither has anything to say about a line with no journal.
        """
        return [t for t in self._account_txns(db, firm_id, bank_account_id)
                if t.get("posted_journal_id")]

    def _validate_bank_account(self, db, firm_id: str, client_id: str, bank_account_id: str) -> dict:
        res = (privileged_for(db).table("bank_accounts").select("*")
               .eq("id", bank_account_id).eq("firm_id", firm_id).limit(1).execute())
        ba = (res.data or [None])[0]
        if not ba:
            raise HTTPException(status_code=422, detail="Bank account not found for this firm.")
        if ba.get("client_id") and client_id and ba["client_id"] != client_id:
            raise HTTPException(status_code=422, detail="Bank account does not belong to this client.")
        return ba

    # ── classification (reconciled / unreconciled / exceptions) ────────────────
    def _classify(self, session: dict, txns: list[dict]) -> dict:
        """Four buckets, from EVERY line on the account's statements.

        `txns` is now `_account_txns`, not `_posted_account_txns`, and the
        posted filter lives here — so the fourth bucket is computed from the
        same rows as the other three rather than from a second fetch, and no
        line can fall between them.
        """
        recon_id = session["id"]
        start, end = _d(session["period_start"]), _d(session["period_end"])

        def in_range(t) -> bool:
            return start <= _d(t["transaction_date"]) <= end

        posted = [t for t in txns if t.get("posted_journal_id")]

        reconciled = [t for t in posted if t.get("reconciliation_id") == recon_id]
        unreconciled = [t for t in posted if t.get("reconciliation_id") is None and in_range(t)]
        # Posted txns in this period already claimed by ANOTHER session — a conflict
        # that needs human attention (cannot be reconciled here).
        exceptions = [
            {**t, "exception_reason": "Reconciled in another session"}
            for t in posted
            if t.get("reconciliation_id") not in (None, recon_id) and in_range(t)
        ]
        # BANK-23. In the period, on the statement, and NOT in the books. It
        # cannot be reconciled — there is no journal to reconcile — so it is
        # not "unreconciled"; it is work that has not been done yet, and it is
        # the difference. The answer is Bank › Entries, not this screen, which
        # is why it is a bucket of its own rather than folded into one that
        # offers a tick box.
        #
        # BOTH conditions, and each rules out a different false answer.
        #
        # NO JOURNAL is what "not in the books" MEANS, and it is the half that
        # must come first: entry_state's `passed` branch keys on
        # `match_status = 'posted'`, so a row carrying a journal whose status
        # had not caught up would be called unpassed and block a completion
        # over a line that is demonstrably in the ledger.
        #
        # OPEN STATE then carves out the two lines that legitimately have no
        # journal and never will:
        #   * one the CA SET ASIDE — a decision ("not ours", "a duplicate",
        #     "no entry needed");
        #   * the RECEIVING side of a transfer pair, which bank_posting_service
        #     refuses to post by name, because the paying side already wrote the
        #     whole double entry and posting both would count the same money
        #     twice.
        # Either in this bucket would make the period uncompletable for ever.
        #
        # E.OPEN_STATES is the module's own word for "still to do", so what is
        # left is the Entries queue narrowed to the period rather than a second
        # opinion about it. The stored column is preferred and the twin is the
        # fallback, exactly as bank_entry_service reads it.
        not_passed = [t for t in txns
                      if not t.get("posted_journal_id")
                      and (t.get("entry_state") or E.entry_state(t)) in E.OPEN_STATES
                      and in_range(t)]

        return {"reconciled": reconciled, "unreconciled": unreconciled,
                "exceptions": exceptions, "not_passed": not_passed}

    def _summary(self, session: dict, reconciled: list[dict]) -> dict:
        deposits, withdrawals = recon.split_amounts(reconciled)
        return recon.tie_out(
            opening_balance_paise=int(session.get("opening_balance_paise") or 0),
            closing_balance_paise=int(session.get("closing_balance_paise") or 0),
            deposits_paise=deposits,
            withdrawals_paise=withdrawals,
            adjustments_paise=int(session.get("adjustments_paise") or 0),
        )

    @staticmethod
    def _session_view(session: dict) -> dict:
        """Expose period_start/period_end under the B.4 statement_* field names."""
        return {
            "id": session["id"],
            "firm_id": session.get("firm_id"),
            "client_id": session.get("client_id"),
            "bank_account_id": session.get("bank_account_id"),
            "account_no": session.get("account_no"),
            "statement_start_date": _d(session["period_start"]),
            "statement_end_date": _d(session["period_end"]),
            "opening_balance_paise": int(session.get("opening_balance_paise") or 0),
            "closing_balance_paise": int(session.get("closing_balance_paise") or 0),
            "adjustments_paise": int(session.get("adjustments_paise") or 0),
            # WHAT the adjustment is (migration 355). It travels with the
            # session rather than living only in the audit log, for the same
            # reason the reopen reason does: the report and the PDF are built
            # from this view, and a figure printed on a certified document
            # without its explanation is the whole of BANK-05.
            "adjustments_reason": session.get("adjustments_reason"),
            "adjustments_set_at": session.get("adjustments_set_at"),
            "status": session.get("status"),
            "completed_at": session.get("completed_at"),
            "completed_by": session.get("completed_by"),
            "created_at": session.get("created_at"),
            # Reopen provenance (migration 253). A period that has been reopened
            # is a fact about the books, so it travels with the session rather
            # than living only in the audit log.
            "reopen_count": int(session.get("reopen_count") or 0),
            "reopened_at": session.get("reopened_at"),
            "reopened_by": session.get("reopened_by"),
            "reopen_reason": session.get("reopen_reason"),
        }

    # ── opening balance: suggestion + mismatch detection ───────────────────────
    def opening_suggestion(self, db, firm_id, client_id, bank_account_id) -> dict:
        """Where a new reconciliation for this account should start, and whether
        the books still agree with it.

        The opening balance used to be typed in by hand every time, with nothing
        to check it against. A typo produced a reconciliation that tied out
        perfectly to the wrong number — the arithmetic is exact either way, so
        nothing downstream could notice. The figure is not a matter of opinion:
        it is the closing balance the last completed reconciliation tied out to,
        and it is already stored in that session's frozen snapshot.

        Returns the suggestion, its provenance, and the
        `domain.banking.reconciliation.opening_balance_check` comparison against
        the books' own record of everything reconciled so far.
        """
        ba = self._validate_bank_account(db, firm_id, client_id, bank_account_id)
        account_opening = int(ba.get("opening_balance_paise") or 0)

        sessions = (privileged_for(db).table("bank_reconciliations").select("*")
                    .eq("firm_id", firm_id).eq("bank_account_id", bank_account_id)
                    .eq("status", "completed").execute().data or [])
        # Chronological, so "the last one" is unambiguous and the accumulation
        # below runs in period order.
        sessions.sort(key=lambda s: (_d(s.get("period_end")), str(s.get("completed_at") or "")))

        txns = self._posted_account_txns(db, firm_id, bank_account_id)
        by_session: dict = {}
        for t in txns:
            rid = t.get("reconciliation_id")
            if rid:
                by_session.setdefault(rid, []).append(t)

        movements = []
        for s in sessions:
            deposits, withdrawals = recon.split_amounts(by_session.get(s["id"], []))
            movements.append({
                "deposits_paise": deposits,
                "withdrawals_paise": withdrawals,
                "adjustments_paise": int(s.get("adjustments_paise") or 0),
            })

        book_balance = recon.reconciled_book_balance(
            account_opening_paise=account_opening, completed_sessions=movements)

        previous = sessions[-1] if sessions else None
        if previous is not None:
            # Prefer the frozen snapshot — it is the figure the session actually
            # tied out to, and cannot drift if the row is later touched.
            snap = self._frozen_snapshot(previous) or {}
            snap_summary = (snap.get("summary") or {}) if isinstance(snap, dict) else {}
            suggested = int(
                snap_summary.get("statement_closing_balance_paise")
                if snap_summary.get("statement_closing_balance_paise") is not None
                else (previous.get("closing_balance_paise") or 0)
            )
            source = "previous_reconciliation"
            prev_view = {
                "reconciliation_id": previous["id"],
                "period_end": _d(previous.get("period_end")),
                "closing_balance_paise": suggested,
                "completed_at": previous.get("completed_at"),
            }
        else:
            suggested = account_opening
            source = "bank_account_opening"
            prev_view = None

        check = recon.opening_balance_check(
            suggested_opening_paise=suggested,
            reconciled_book_balance_paise=book_balance,
        )
        return {
            "bank_account_id": bank_account_id,
            "source": source,
            "previous_reconciliation": prev_view,
            "completed_count": len(sessions),
            **check,
        }

    # ── B.4.1 session lifecycle ─────────────────────────────────────────────────
    def create_session(self, db, firm_id, client_id, bank_account_id,
                        statement_start_date, statement_end_date,
                        opening_balance_paise=None, closing_balance_paise=0, actor_id=None) -> dict:
        ba = self._validate_bank_account(db, firm_id, client_id, bank_account_id)
        # Opening balance defaults to where the last completed reconciliation
        # left off rather than to zero. An omitted opening used to silently mean
        # "zero", which is right only for a brand-new account.
        suggestion = self.opening_suggestion(db, firm_id, client_id, bank_account_id)
        if opening_balance_paise is None:
            opening_balance_paise = suggestion["suggested_opening_paise"]
        row = (privileged_for(db).table("bank_reconciliations").insert({
            "firm_id": firm_id, "client_id": client_id, "bank_account_id": bank_account_id,
            "account_no": ba.get("account_no"),
            "period_start": statement_start_date, "period_end": statement_end_date,
            "opening_balance_paise": int(opening_balance_paise),
            "closing_balance_paise": int(closing_balance_paise),
            "status": "open", "created_by": actor_id, "updated_at": _now(),
        }).execute().data or [{}])[0]
        try:
            timeline_service.log(client_id, "accounting", "Reconciliation Opened",
                                 f"{ba.get('bank_name') or 'Bank'}, {day_text(statement_start_date)} to {day_text(statement_end_date)}",
                                 "info", firm_id=firm_id, entity_type="bank_reconciliation",
                                 entity_id=row.get("id"), actor_id=actor_id)
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_reconciliation.opened_timeline", firm_id=firm_id, recon_id=row.get('id'))
        view = self._session_view(row)
        # Carried on the create response so the CA is told at the moment they
        # open a period — not after they have ticked fifty lines against a
        # foundation that has moved. Warning only; opening is never blocked.
        view["opening_balance_check"] = {
            **suggestion,
            "typed_opening_paise": int(opening_balance_paise),
            "used_suggestion": int(opening_balance_paise) == suggestion["suggested_opening_paise"],
        }
        return view

    def list_sessions(self, db, firm_id, client_id: Optional[str],
                      bank_account_id: Optional[str] = None,
                      allowed_client_ids: Optional[set] = None) -> list[dict]:
        def query():
            q = privileged_for(db).table("bank_reconciliations").select("*").eq("firm_id", firm_id)
            if client_id:
                q = q.eq("client_id", client_id)
            else:
                q = scope_query_to_clients(q, allowed_client_ids)
            return q.eq("bank_account_id", bank_account_id) if bank_account_id else q
        # Every page (POST-A-889): a month of each account of each client is over a thousand in a year for a practice of a hundred clients.
        rows = fetch_all_ordered(query, [("period_end", True)], label="banking.reconciliations")
        return [self._session_view(r) for r in rows]

    def _frozen_snapshot(self, session: dict) -> Optional[dict]:
        """The frozen report stored at completion (F2). None for mutable sessions."""
        if session.get("status") != "completed":
            return None
        snap = session.get("snapshot")
        if snap is None:
            return None
        if isinstance(snap, str):  # jsonb may arrive as text from some drivers
            import json
            snap = json.loads(snap)
        return snap

    def get_session(self, db, firm_id, recon_id) -> dict:
        session = self._get_session(db, firm_id, recon_id)
        snap = self._frozen_snapshot(session)
        if snap is not None:  # completed → serve frozen summary/counts
            return {**snap["reconciliation"], "summary": snap["summary"], "counts": snap["counts"]}
        txns = self._session_txns(db, firm_id, session)
        buckets = self._classify(session, txns)
        view = self._session_view(session)
        view["summary"] = self._summary(session, buckets["reconciled"])
        view["counts"] = {
            "reconciled": len(buckets["reconciled"]),
            "unreconciled": len(buckets["unreconciled"]),
            "exceptions": len(buckets["exceptions"]),
            "not_passed": len(buckets["not_passed"]),
        }
        return view

    def update_session(self, db, firm_id, recon_id, fields: dict, actor_id=None) -> dict:
        """Change the two balances a period is reconciled between.

        `adjustments_paise` is deliberately NOT here any more. It went in on this
        path as a bare integer with no validation, no reason and no audit call,
        under rbac("banking", "write") — an Executive tier — and it satisfies the
        completion gate. `set_adjustment` is now the only way to write it, and
        the one place all of that is enforced. Two write paths to a figure that
        can force a certification is exactly the shape CLAUDE.md refuses for the
        posting kernel.
        """
        session = self._get_session(db, firm_id, recon_id)
        self._require_mutable(session)
        update: dict[str, Any] = {k: int(v) for k, v in fields.items()
                  if k in ("opening_balance_paise", "closing_balance_paise")
                  and v is not None}
        if not update:
            return self.get_session(db, firm_id, recon_id)
        update["updated_at"] = _now()
        privileged_for(db).table("bank_reconciliations").update(update).eq("id", recon_id).eq("firm_id", firm_id).execute()
        return self.get_session(db, firm_id, recon_id)

    #: The same floor a reopen reason has to clear (migration 253). "ok" in an
    #: audit trail is barely better than no audit trail.
    _MIN_ADJUSTMENT_REASON = 10

    def set_adjustment(self, db, firm_id, recon_id, paise: int, reason: Optional[str],
                       actor_id=None, actor_internal_id=None) -> dict:
        """Set — or clear — the documented adjustment on an open session.

        WHAT AN ADJUSTMENT IS FOR, AND WHY IT NEEDED FENCING

            The tie-out is `opening + deposits − withdrawals ± adjustments ==
            statement closing`, and the adjustment is the term that absorbs a
            difference the reconciled lines do not explain. That makes it the one
            figure in the module that can force a period to tie out — and
            completing a period freezes a snapshot which is rendered as a
            certified "Bank Reconciliation Statement" PDF.

            It used to be a bare integer on the generic PATCH: no reason, no
            audit row, no narration on the document, written by anyone with
            banking.write. An Executive who could not find a ₹47,300 difference
            could type it in and the tie-out went green. Nobody reading the PDF
            afterwards could tell what the ₹47,300 was.

        WHAT IS ENFORCED HERE

            A reason of at least ten characters for any non-zero figure; the
            reason cleared when the figure is; who set it and when; an
            audit_log row carrying the old and new values; and a WARNING on the
            client timeline, because forcing a tie-out is not an ordinary edit.
            The Manager+ gate is on the ROUTE (rbac("banking", "approve") — the
            tier core/permissions.py has defined for signing off a reconciliation
            and which, until this, no router referenced at all).

            Migration 355 backs the pairing with a CHECK, so no other write
            path — a script, PostgREST — can leave a plug unexplained.
        """
        session = self._get_session(db, firm_id, recon_id)
        self._require_mutable(session)

        amount = int(paise)
        clean = (reason or "").strip()
        if amount and len(clean) < self._MIN_ADJUSTMENT_REASON:
            raise HTTPException(
                status_code=422,
                detail=(f"Say what this adjustment is, in at least "
                        f"{self._MIN_ADJUSTMENT_REASON} characters. It is printed on the "
                        f"reconciliation and it is the only thing that explains the "
                        f"difference it closes."))
        if not amount and clean:
            # Not pedantry: the CHECK refuses it, and a reason kept beside a
            # zero would describe money that is no longer in the tie-out.
            raise HTTPException(
                status_code=422,
                detail="An adjustment of zero has nothing to explain. Clear the "
                       "reason with it.")

        before = int(session.get("adjustments_paise") or 0)
        before_reason = session.get("adjustments_reason")
        now = _now()
        privileged_for(db).table("bank_reconciliations").update({
            "adjustments_paise": amount,
            "adjustments_reason": clean or None,
            # public.users.id — the INTERNAL id, because the column FKs
            # users(id) (CLAUDE.md). actor_id here is the Supabase auth id, as
            # everywhere else in this service.
            "adjustments_set_by": actor_internal_id if amount else None,
            "adjustments_set_at": now if amount else None,
            "updated_at": now,
        }).eq("id", recon_id).eq("firm_id", firm_id).execute()

        if amount or before:
            self._log(
                session, actor_id,
                "Reconciliation adjustment cleared" if not amount
                else "Reconciliation adjustment recorded",
                (f"{rupee_text(amount)} — {clean}" if amount
                 else f"{rupee_text(before)} removed"),
                severity="warning")
        try:
            from services.audit_service import log_event
            log_event(firm_id, "bank_reconciliation", recon_id, "update", actor_id=actor_id,
                      old_data={"adjustments_paise": before,
                                "adjustments_reason": before_reason},
                      new_data={"adjustments_paise": amount,
                                "adjustments_reason": clean or None},
                      metadata={"source": "bank_reconciliation_adjustment"})
        except Exception as e:  # noqa: BLE001
            # Reported, not swallowed. This figure can force a certification, so
            # the one thing worse than a failed audit write is a failed audit
            # write nobody hears about. The write itself has already landed and
            # the row carries the reason, so failing the request here would cost
            # more truth than it saved.
            from core.observability import capture_soft_failure
            capture_soft_failure(e, operation="bank_reconciliation_adjustment_audit",
                                 reconciliation_id=recon_id, firm_id=firm_id)
        return self.get_session(db, firm_id, recon_id)

    # ── the Bank Reconciliation Statement itself (BANK-04) ─────────────────────
    def _brs_sql(self, db, **params) -> Optional[dict]:
        """One call for the whole statement, or None when there is nothing to ask.

        None means FALL BACK to the Python twin, and it is returned for exactly
        two reasons: the client has no `.rpc` (mock mode, local dev, a test
        double), or the call failed. A failure is LOGGED at error rather than
        swallowed — the fallback is correct but reads every book line and every
        statement line across the wire, and a fallback nobody can see is how a
        performance fix quietly stops applying.
        """
        if not hasattr(db, "rpc"):
            return None
        try:
            res = privileged_for(db).rpc("bank_reconciling_items", params).execute()
            out = getattr(res, "data", None)
            if isinstance(out, dict) and "unpresented_cheques" in out:
                return out
            raise ValueError(
                f"bank_reconciling_items returned {type(out).__name__}, "
                f"not a reconciliation statement")
        except Exception as e:                                    # noqa: BLE001
            _logger.error("bank_reconciling_items failed (%s) — falling back to "
                          "the Python twin: %s", params.get("p_bank_account"), e)
            return None

    def _brs_rows(self, db, firm_id, client_id, bank_account_id, gl_account, as_of):
        """The two row sets the twin needs, scoped exactly as the SQL is.

        Only reached in mock mode and local dev. It reads every book line on the
        account and every statement line up to the date, which is the cost the
        SQL function exists to avoid — see the module docstring in
        domain/banking/brs.py and CLAUDE.md's reporting rule.
        """
        stmt_ids = self._account_statement_ids(db, firm_id, bank_account_id)
        bank: list[dict] = []
        if stmt_ids:
            rows = fetch_all(
                lambda: (privileged_for(db).table("bank_transactions").select("*")
                         .eq("firm_id", firm_id).in_("statement_id", stmt_ids)),
                label="brs._brs_rows.bank")
            bank = [{
                "id": t["id"],
                "transaction_date": _d(t["transaction_date"]),
                "description": t.get("description") or "",
                "reference_no": t.get("reference_no"),
                "debit_paise": int(t.get("debit_paise") or 0),
                "credit_paise": int(t.get("credit_paise") or 0),
                "posted_journal_id": t.get("posted_journal_id"),
            } for t in rows if _d(t["transaction_date"]) <= as_of]

        entries = fetch_all(
            lambda: (db.table("journal_entries")
                     .select("id,entry_date,reference_no,narration,is_posted,deleted_at")
                     .eq("firm_id", firm_id).eq("client_id", client_id)),
            label="brs._brs_rows.entries")
        by_id = {e["id"]: e for e in entries
                 if e.get("is_posted") and not e.get("deleted_at")
                 and _d(e["entry_date"]) <= as_of}
        book: list[dict] = []
        if by_id:
            lines = fetch_all(
                lambda: (db.table("journal_lines")
                         .select("id,journal_entry_id,account_id,debit_paise,credit_paise,narration")
                         .eq("account_id", gl_account)),
                label="brs._brs_rows.lines")
            for ln in lines:
                e = by_id.get(ln.get("journal_entry_id"))
                if not e:
                    continue
                book.append({
                    "line_id": ln["id"],
                    "entry_id": ln["journal_entry_id"],
                    "entry_date": _d(e["entry_date"]),
                    # The line's own narration where it has one, else the
                    # entry's — the same COALESCE the SQL does. A report showing
                    # one on one path and the other on the other would pass every
                    # total test and still read differently.
                    "narration": (ln.get("narration") or "") or (e.get("narration") or ""),
                    "reference_no": e.get("reference_no"),
                    "debit_paise": int(ln.get("debit_paise") or 0),
                    "credit_paise": int(ln.get("credit_paise") or 0),
                })
        return book, bank

    def brs(self, db, firm_id, recon_id) -> dict:
        """The two-sided Bank Reconciliation Statement for one session.

        WHAT THIS IS AND WHAT `report` IS

            `report` is the tie-out: statement lines bucketed into reconciled,
            unreconciled and exceptions, and the arithmetic that says the period
            balances. Every row in it is a STATEMENT line, and that is the right
            shape for the work of reconciling.

            This is the DOCUMENT — the one an accountant means by "BRS", and the
            one an auditor asks for as a working paper. It reads the BOOK side
            too, which nothing in this module did before (BANK-04), so a cheque
            issued and entered but not yet presented finally has a row.

        It is scoped to a session rather than to any date, deliberately: the
        session is what carries a closing balance somebody has read off the
        statement, and without that the statement reconciles the books to a
        figure nothing confirms.
        """
        session = self._get_session(db, firm_id, recon_id)
        frozen = (self._frozen_snapshot(session) or {}).get("brs")
        if frozen:
            return {**frozen, "frozen": True}

        client_id = session.get("client_id")
        account = self._validate_bank_account(
            db, firm_id, client_id, session["bank_account_id"])
        gl_account = account.get("coa_account_id")
        if not gl_account:
            # Refused, not guessed. Without the GL account there is no book side,
            # and a "BRS" with only the bank side is the document this replaces.
            raise HTTPException(
                status_code=422,
                detail=("This bank account is not linked to a ledger account, so "
                        "the book side of the reconciliation cannot be read. Link "
                        "it in Bank Accounts and try again."))

        as_of = _d(session["period_end"])
        stated = session.get("closing_balance_paise")
        stated = None if stated is None else int(stated)

        out = self._brs_sql(
            db, p_firm=firm_id, p_client=client_id,
            p_bank_account=session["bank_account_id"], p_gl_account=gl_account,
            p_as_of=as_of, p_statement_balance=stated, p_list_cap=brs_domain.LIST_CAP)
        if out is None:
            book, bank = self._brs_rows(
                db, firm_id, client_id, session["bank_account_id"], gl_account, as_of)
            out = brs_domain.reconciling_items(
                book, bank, as_of=as_of, statement_balance_paise=stated)
        # `frozen` says whether this is the certified document or a live
        # computation. A period completed BEFORE migration 356 has no frozen
        # statement, so it gets a live one — which is the best available answer
        # and must not be presented as the thing that was signed.
        return {"reconciliation": self._session_view(session), **out, "frozen": False}

    # ── B.4.2 manual reconcile / unreconcile (human confirmation only) ──────────
    def _index_account_txns(self, db, firm_id, session, txn_ids) -> dict:
        """The POSTED lines among exactly the ids asked about.

        BANK-07's other half, and the worse of the two: this resolves the
        handful of ids a CA just ticked, and it used to read every transaction
        the account has ever carried to do it. The answer is `len(txn_ids)`
        rows, so that is what crosses the wire.

        The predicate is unchanged in MEANING — same firm, same account's
        statements, posted only — so a missing id still means exactly what the
        caller's 422 says it means: not a posted transaction for this account.
        The date check stays at the call site, because "outside the statement
        period" is a DIFFERENT refusal and folding it in here would collapse
        two messages a CA needs to tell apart.

        Not paged, deliberately: `txn_ids` is what a human ticked on one screen.
        `.in_()` on a list that long is the wrong shape long before 1000 rows
        is, and a caller sending that many has a different problem.
        """
        ids = [str(t) for t in (txn_ids or [])]
        if not ids:
            return {}
        stmt_ids = self._account_statement_ids(db, firm_id, session["bank_account_id"])
        if not stmt_ids:
            return {}
        res = (privileged_for(db).table("bank_transactions").select("*")
               .eq("firm_id", firm_id).in_("statement_id", stmt_ids)
               .in_("id", ids).execute())
        return {t["id"]: t for t in (res.data or []) if t.get("posted_journal_id")}

    def reconcile(self, db, firm_id, recon_id, txn_ids: list[str], actor_id=None) -> dict:
        session = self._get_session(db, firm_id, recon_id)
        self._require_mutable(session)
        by_id = self._index_account_txns(db, firm_id, session, txn_ids)
        start, end = _d(session["period_start"]), _d(session["period_end"])
        for tid in txn_ids:
            t = by_id.get(tid)
            if not t:
                raise HTTPException(status_code=422,
                                    detail=f"Transaction {tid} is not a posted transaction for this account.")
            if not (start <= _d(t["transaction_date"]) <= end):
                raise HTTPException(status_code=422,
                                    detail=f"Transaction {tid} falls outside the statement period.")
            existing = t.get("reconciliation_id")
            if existing and existing != recon_id:
                raise HTTPException(status_code=409,
                                    detail=f"Transaction {tid} is already reconciled in another session.")
        for tid in txn_ids:
            t = by_id[tid]
            existing = t.get("reconciliation_id")
            # Concurrency guard: claim exclusive reconciliation rights on this
            # transaction via a CAS-guarded update. The pre-check above (raise
            # 409 if `existing` belongs to another session) reads a snapshot
            # that can go stale before this write lands -- two overlapping
            # sessions, or two near-simultaneous reconcile calls on the same
            # session, could both pass the read-check and the transaction would
            # silently end up claimed by whichever write lands last, with no
            # error surfaced to the loser. Guarding the write on the exact
            # reconciliation_id this call read closes that gap.
            q = privileged_for(db).table("bank_transactions").update({
                "reconciliation_id": recon_id, "reconciled": True, "reconciled_at": _now(),
                "reconciled_journal_id": t.get("posted_journal_id"), "updated_at": _now(),
            }).eq("id", tid).eq("firm_id", firm_id)
            q = q.eq("reconciliation_id", existing) if existing else q.is_("reconciliation_id", "null")
            claim = q.execute()
            if not claim.data:
                raise HTTPException(status_code=409,
                                    detail=f"Transaction {tid} was claimed by another reconciliation session.")
        self._advance_to_in_progress(db, firm_id, session)
        self._log(session, actor_id, "Transactions Reconciled", f"{len(txn_ids)} item(s) reconciled")
        return self.get_session(db, firm_id, recon_id)

    def unreconcile(self, db, firm_id, recon_id, txn_ids: list[str], actor_id=None) -> dict:
        session = self._get_session(db, firm_id, recon_id)
        self._require_mutable(session)
        by_id = self._index_account_txns(db, firm_id, session, txn_ids)
        for tid in txn_ids:
            t = by_id.get(tid)
            if not t or t.get("reconciliation_id") != recon_id:
                raise HTTPException(status_code=422,
                                    detail=f"Transaction {tid} is not reconciled in this session.")
        for tid in txn_ids:
            # Same CAS-guard rationale as reconcile(): guard the write on the
            # exact reconciliation_id this call read, so a concurrent request
            # that already moved this transaction (re-reconciled it elsewhere,
            # or unreconciled it first) can't be silently overwritten.
            claim = privileged_for(db).table("bank_transactions").update({
                "reconciliation_id": None, "reconciled": False, "reconciled_at": None,
                "reconciled_journal_id": None, "updated_at": _now(),
            }).eq("id", tid).eq("firm_id", firm_id).eq("reconciliation_id", recon_id).execute()
            if not claim.data:
                raise HTTPException(status_code=409,
                                    detail=f"Transaction {tid} was already unreconciled by a concurrent request.")
        self._log(session, actor_id, "Transactions Unreconciled", f"{len(txn_ids)} item(s) unreconciled")
        return self.get_session(db, firm_id, recon_id)

    def _advance_to_in_progress(self, db, firm_id, session) -> None:
        if session.get("status") == "open":
            privileged_for(db).table("bank_reconciliations").update({"status": "in_progress", "updated_at": _now()}) \
                .eq("id", session["id"]).eq("firm_id", firm_id).execute()

    # ── B.4.3 completion (tie-out enforced; immutable thereafter) ───────────────
    def complete(self, db, firm_id, recon_id, actor_id=None) -> dict:
        session = self._get_session(db, firm_id, recon_id)
        if session.get("status") == "completed":
            raise HTTPException(status_code=409, detail="Reconciliation is already completed.")
        txns = self._session_txns(db, firm_id, session)
        buckets = self._classify(session, txns)
        summary = self._summary(session, buckets["reconciled"])
        # F1 Condition 2: every in-period statement line must be reviewed. A clean
        # arithmetic tie-out is NOT sufficient — unreconciled items (even ones that
        # net to zero) mean the statement was not fully reconciled.
        unreconciled = len(buckets["unreconciled"])
        if unreconciled:
            raise HTTPException(
                status_code=422,
                detail=(f"Cannot complete — {unreconciled} transaction(s) in this period are "
                        f"still unreconciled. Every statement line must be reconciled before "
                        f"completing, even if the balance already ties out."))
        # BANK-23. Checked here, BEFORE the tie-out, because it is the CAUSE of
        # the difference the tie-out would otherwise report with nothing to
        # attribute it to: these lines are on the statement and not in the
        # books, so the reconciled book balance is short by exactly their net.
        # The refusal names where to go, since nothing on this screen can fix
        # them — there is no journal here to reconcile.
        not_passed = len(buckets["not_passed"])
        if not_passed:
            raise HTTPException(
                status_code=422,
                detail=(f"Cannot complete — {not_passed} statement line(s) in this period have "
                        f"not been passed to the books yet, so they are on the bank statement "
                        f"and not in the ledger. Pass or set them aside under Bank › Entries, "
                        f"then come back. Until then the difference below includes them."))
        # F1 Condition 1: arithmetic tie-out.
        if not summary["reconciles"]:
            raise HTTPException(
                status_code=422,
                detail=(f"Cannot complete — statement does not tie out. Difference "
                        f"{rupee_text(summary['difference_paise'])}. Reconcile the remaining "
                        f"items. If the difference is a real, documented item, someone "
                        f"with Banking approval can record it as an adjustment and say what it is — it is "
                        f"printed on the reconciliation."))
        # F2: freeze the report at completion so the historical reconciliation can
        # never silently change if transactions are later modified / reversed / removed.
        now = _now()
        snapshot = self._compute_report(session, txns)
        # The DOCUMENT is frozen with the tie-out, for the same reason the
        # tie-out is: a certified reconciliation that recomputed live would be a
        # different document from the one that was signed off, and this half —
        # the unpresented cheques and the deposits in transit — moves the moment
        # the next month's statement is imported. Failing to build it must not
        # fail the completion, so a failure freezes nothing and `brs()` falls
        # back to computing live and says it is doing so.
        try:
            snapshot["brs"] = self.brs(db, firm_id, recon_id)
        except Exception as e:                                    # noqa: BLE001
            capture_soft_failure(e, operation="bank_reconciliation_brs_snapshot",
                                 reconciliation_id=recon_id, firm_id=firm_id)
        snapshot["reconciliation"].update({"status": "completed", "completed_at": now, "completed_by": actor_id})
        privileged_for(db).table("bank_reconciliations").update({
            "status": "completed", "completed_at": now, "completed_by": actor_id,
            "snapshot": snapshot, "updated_at": now,
        }).eq("id", recon_id).eq("firm_id", firm_id).execute()
        self._log(session, actor_id, "Reconciliation Completed",
                  f"Tied out at {rupee_text(summary['statement_closing_balance_paise'])}", severity="success")
        try:
            from services.audit_service import log_event
            log_event(firm_id, "bank_reconciliation", recon_id, "status_change", actor_id=actor_id,
                      new_data={"status": "completed", **summary},
                      metadata={"source": "bank_reconciliation"})
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_reconciliation.completed_audit", firm_id=firm_id, recon_id=recon_id)
        return self.get_session(db, firm_id, recon_id)

    # ── live tie-out preview (Tier 2.4) ─────────────────────────────────────────
    def preview(self, db, firm_id, recon_id, transaction_ids: list[str]) -> dict:
        """The tie-out AS IF `transaction_ids` were also reconciled.

        Ticking boxes and only learning the effect after pressing Reconcile makes
        the last few items of a period a guessing game — you reconcile, look at
        the difference, unreconcile, try others. This answers the question before
        the commit.

        Computed by the SAME `_summary` -> `domain.banking.reconciliation.tie_out`
        the real thing uses, so the preview can never disagree with the result.
        Deliberately NOT reimplemented in the browser: a second copy of the
        tie-out formula is exactly the drift this codebase has paid for before
        (see the frontend/backend GST parity work). Mirrors the existing
        posting-preview precedent — preview on the server, confirm explicitly.

        Read-only. Nothing is written; nothing is reconciled.
        """
        session = self._get_session(db, firm_id, recon_id)
        txns = self._session_txns(db, firm_id, session)
        buckets = self._classify(session, txns)

        candidates = set(transaction_ids or [])
        eligible = [t for t in buckets["unreconciled"] if t["id"] in candidates]
        projected = buckets["reconciled"] + eligible

        current = self._summary(session, buckets["reconciled"])
        after = self._summary(session, projected)
        return {
            "reconciliation_id": recon_id,
            "selected_count": len(eligible),
            # Ids that were asked for but cannot be reconciled here (already
            # reconciled, out of period, or claimed by another session) — better
            # to say so than to silently drop them from the projection.
            "ineligible_ids": sorted(candidates - {t["id"] for t in eligible}),
            "current": current,
            "projected": after,
            "would_tie_out": after["reconciles"],
        }

    # ── prior certifications (Tier 2.7) ─────────────────────────────────────────
    def history(self, db, firm_id, recon_id) -> dict:
        """Every certification this session has ever carried, newest first.

        A reconciliation can be completed, reopened and completed again (Tier
        2.5). Each completion froze a snapshot; `snapshot` holds only the CURRENT
        one because completing overwrites it, and every superseded one is kept in
        `reopen_history`. This exposes them, so "what did we sign off in April,
        before the correction?" is answerable rather than merely promised.
        """
        session = self._get_session(db, firm_id, recon_id)
        raw = session.get("reopen_history") or []
        if isinstance(raw, str):
            import json
            try:
                raw = json.loads(raw)
            except Exception:
                raw = []

        superseded = []
        for entry in raw:
            snap = entry.get("snapshot") or {}
            summary = snap.get("summary") if isinstance(snap, dict) else None
            superseded.append({
                "completed_at": entry.get("completed_at"),
                "completed_by": entry.get("completed_by"),
                "superseded_at": entry.get("reopened_at"),
                "superseded_by": entry.get("reopened_by"),
                "reason": entry.get("reason"),
                "summary": summary,
                "ties_out": bool((summary or {}).get("reconciles")),
            })
        superseded.reverse()   # newest first

        current_snap = self._frozen_snapshot(session)
        return {
            "reconciliation_id": recon_id,
            "status": session.get("status"),
            "current": {
                "completed_at": session.get("completed_at"),
                "completed_by": session.get("completed_by"),
                "summary": (current_snap or {}).get("summary"),
                "ties_out": bool(((current_snap or {}).get("summary") or {}).get("reconciles")),
            } if current_snap else None,
            "superseded": superseded,
            "reopen_count": int(session.get("reopen_count") or 0),
        }

    # ── reopen a completed reconciliation (Tier 2.5) ────────────────────────────
    _MIN_REOPEN_REASON = 10

    def reopen(self, db, firm_id, recon_id, reason: str, actor_id=None) -> dict:
        """Undo a completion so the period can be corrected.

        WHY THIS IS ALLOWED AT ALL
            A completed reconciliation is immutable, and that is right — it is a
            period a CA has certified. But immutability with no escape hatch is
            its own failure mode: a period completed against a mistake (a
            transaction reconciled into the wrong month, a closing balance typed
            off the wrong statement page) was previously permanent, and the only
            remedy was to leave the books wrong.

            The discipline is not in forbidding the action. It is in making it
            visible and expensive: Partner-only (the router gates on
            rbac("accounting", "approve"), the same gate as posting a journal),
            a substantive reason required, audit-logged and on the client
            timeline, and the certified snapshot preserved rather than
            overwritten.

        WHAT IS AND IS NOT TOUCHED
            The session returns to 'in_progress' — work has been done, so 'open'
            would misdescribe it. Reconciled transactions KEEP their
            reconciliation_id: reopening is not un-reconciling, it restores the
            ability to change things. The CA then unreconciles whatever was
            wrong and completes again, which re-runs both completion guards
            (ties out AND every in-period line reviewed) from scratch.

            `snapshot` is pushed onto `reopen_history` first, so the report the
            CA signed off remains retrievable even after the period is redone.
            _require_mutable is NOT relaxed — every other edit path still
            refuses a completed session.
        """
        session = self._get_session(db, firm_id, recon_id)
        if session.get("status") != "completed":
            raise HTTPException(
                status_code=409,
                detail="Only a completed reconciliation can be reopened.")

        clean = (reason or "").strip()
        if len(clean) < self._MIN_REOPEN_REASON:
            raise HTTPException(
                status_code=422,
                detail=(f"A reason of at least {self._MIN_REOPEN_REASON} characters is "
                        "required to reopen a completed reconciliation."))

        now = _now()
        history = session.get("reopen_history") or []
        if isinstance(history, str):  # jsonb may arrive as text from some drivers
            import json
            try:
                history = json.loads(history)
            except Exception:
                history = []
        history = list(history) + [{
            "reopened_at": now,
            "reopened_by": actor_id,
            "reason": clean,
            "completed_at": session.get("completed_at"),
            "completed_by": session.get("completed_by"),
            # The certification as it stood. Preserved here because completing
            # again overwrites `snapshot`.
            "snapshot": session.get("snapshot"),
        }]

        privileged_for(db).table("bank_reconciliations").update({
            "status": "in_progress",
            "completed_at": None, "completed_by": None,
            "reopened_at": now, "reopened_by": actor_id, "reopen_reason": clean,
            "reopen_count": len(history),
            "reopen_history": history,
            "updated_at": now,
        }).eq("id", recon_id).eq("firm_id", firm_id).execute()

        self._log(session, actor_id, "Reconciliation Reopened", clean, severity="warning")
        try:
            from services.audit_service import log_event
            log_event(firm_id, "bank_reconciliation", recon_id, "status_change", actor_id=actor_id,
                      old_data={"status": "completed", "completed_at": session.get("completed_at")},
                      new_data={"status": "in_progress", "reason": clean,
                                "reopen_count": len(history)},
                      metadata={"source": "bank_reconciliation_reopen"})
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_reconciliation.reopened_audit", firm_id=firm_id, recon_id=recon_id)
        return self.get_session(db, firm_id, recon_id)

    # ── B.4.4 report + CSV ──────────────────────────────────────────────────────
    def _compute_report(self, session: dict, txns: list[dict]) -> dict:
        """Build the full report payload from live transaction data."""
        buckets = self._classify(session, txns)
        summary = self._summary(session, buckets["reconciled"])

        def line(t: dict) -> dict:
            return {
                "id": t["id"], "transaction_date": _d(t["transaction_date"]),
                "description": t.get("description", ""), "reference_no": t.get("reference_no"),
                "debit_paise": int(t.get("debit_paise") or 0),
                "credit_paise": int(t.get("credit_paise") or 0),
                "posted_journal_id": t.get("posted_journal_id"),
                "exception_reason": t.get("exception_reason"),
            }
        return {
            "reconciliation": self._session_view(session),
            "summary": summary,
            "ties_out": summary["reconciles"],
            "reconciled": [line(t) for t in buckets["reconciled"]],
            "unreconciled": [line(t) for t in buckets["unreconciled"]],
            "exceptions": [line(t) for t in buckets["exceptions"]],
            "not_passed": [line(t) for t in buckets["not_passed"]],
            "reconciled_transaction_ids": [t["id"] for t in buckets["reconciled"]],
            "counts": {
                "reconciled": len(buckets["reconciled"]),
                "unreconciled": len(buckets["unreconciled"]),
                "exceptions": len(buckets["exceptions"]),
                "not_passed": len(buckets["not_passed"]),
            },
        }

    def report(self, db, firm_id, recon_id) -> dict:
        """Completed sessions serve a frozen snapshot (F2); mutable sessions compute
        live. No recomputation ever changes a completed reconciliation; what has
        happened to the period SINCE is said beside it (`added_after_completion`)."""
        session = self._get_session(db, firm_id, recon_id)
        snap = self._frozen_snapshot(session)
        if snap is not None:
            return {**snap, "added_after_completion": self.added_after_completion(db, firm_id, session)}
        txns = self._session_txns(db, firm_id, session)
        return self._compute_report(session, txns)

    def added_after_completion(self, db, firm_id, session: dict) -> Optional[dict]:
        """The bank lines dated in a COMPLETED period that it does not include and that were imported or posted after it was completed
        (POST-A-692), or None for a period that is not completed.

        The demo company's December 2025 was completed at 11:07 IST on 7-12-2026 and a December salary line was posted at 13:54 the
        same day: in the books, outside the reconciliation, and nothing said so, so December's reconciled closing balance no longer
        covered every line of the month. Neither the statement import nor the posting refuses or warns on a completed month (read on
        8-12-2026), and the frozen report is right not to change, so the screen is told here and offers the reopen it already has. A
        set-aside line is not a transaction and is not counted; a line another period's reconciliation claimed is that period's."""
        if session.get("status") != "completed" or not session.get("completed_at"):
            return None
        completed = _instant(session.get("completed_at"))
        if completed is None:
            return {"count": 0, "deposits_paise": 0, "withdrawals_paise": 0}
        stmt_ids = self._account_statement_ids(db, firm_id, session["bank_account_id"])
        rows = fetch_all(
            lambda: (privileged_for(db).table("bank_transactions")
                     .select("id, transaction_date, debit_paise, credit_paise, entry_state, reconciliation_id, created_at, posted_at")
                     .eq("firm_id", firm_id).in_("statement_id", stmt_ids)
                     .gte("transaction_date", session["period_start"])
                     .lte("transaction_date", session["period_end"])),
            label="reconciliation.added_after_completion") if stmt_ids else []
        late = [r for r in rows
                if not r.get("reconciliation_id") and r.get("entry_state") != E.SET_ASIDE
                and any((_instant(r.get(k)) or completed) > completed for k in ("created_at", "posted_at"))]
        count = len(late)
        out: dict[str, Any] = {"count": count,
               "deposits_paise": sum(int(r.get("credit_paise") or 0) for r in late),
               "withdrawals_paise": sum(int(r.get("debit_paise") or 0) for r in late)}
        if count:
            out["sentence"] = (f"{count} bank line{'s' if count != 1 else ''} dated in this period "
                               f"{'were' if count != 1 else 'was'} added or posted after it was completed, so its reconciled "
                               "closing balance does not cover them. Reopen it to include them.")
        return out

    def report_csv(self, db, firm_id, recon_id) -> str:
        rep = self.report(db, firm_id, recon_id)
        s, v = rep["summary"], rep["reconciliation"]
        buf = io.StringIO()
        w = safe_writer(buf)
        rupees = lambda p: f"{p / 100:.2f}"  # noqa: E731 - display only; storage is paise
        w.writerow(["Bank Reconciliation Report"])
        w.writerow(["Bank account", v["bank_account_id"], "Account no", v.get("account_no") or ""])
        w.writerow(["Period", v["statement_start_date"], "to", v["statement_end_date"]])
        w.writerow(["Status", v["status"]])
        w.writerow([])
        w.writerow(["Opening balance", rupees(s["opening_balance_paise"])])
        w.writerow(["Add: Deposits (reconciled)", rupees(s["deposits_paise"])])
        w.writerow(["Less: Withdrawals (reconciled)", rupees(s["withdrawals_paise"])])
        w.writerow(["Adjustments", rupees(s["adjustments_paise"]),
                    v.get("adjustments_reason") or ""])
        w.writerow(["Reconciled book balance", rupees(s["reconciled_book_balance_paise"])])
        w.writerow(["Statement closing balance", rupees(s["statement_closing_balance_paise"])])
        w.writerow(["Difference", rupees(s["difference_paise"])])
        w.writerow(["Ties out", "YES" if rep["ties_out"] else "NO"])
        w.writerow([])
        w.writerow(["Section", "Date", "Description", "Reference", "Debit", "Credit", "Journal", "Note"])
        # `rep.get(sect)` rather than `rep[sect]`: a COMPLETED session serves a
        # frozen snapshot (F2), and a snapshot written before BANK-23 has no
        # not_passed key. A certified report must keep printing.
        for sect in ("reconciled", "unreconciled", "exceptions", "not_passed"):
            for t in rep.get(sect) or []:
                w.writerow([sect, t["transaction_date"], t["description"], t.get("reference_no") or "",
                            rupees(t["debit_paise"]), rupees(t["credit_paise"]),
                            t.get("posted_journal_id") or "", t.get("exception_reason") or ""])
        return buf.getvalue()

    # ── helpers ─────────────────────────────────────────────────────────────────
    def _log(self, session, actor_id, title, desc, severity="info") -> None:
        try:
            timeline_service.log(session.get("client_id"), "accounting", title, desc, severity,
                                 firm_id=session.get("firm_id"), entity_type="bank_reconciliation",
                                 entity_id=session["id"], actor_id=actor_id)
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_reconciliation.timeline", firm_id=session.get('firm_id'), recon_id=session.get('id'))


bank_reconciliation_service = BankReconciliationService()
