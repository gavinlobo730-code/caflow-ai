"""
Bank entries — the draft on the row, and passing it.

The design is docs/architecture/09-bank-entries.md; the pure half is
domain/banking/entry.py. This service is the database half:

    redraft     write each open line's best proposal onto it, chunked
    counts      how many lines are in each state — a SQL count, not a scan
    list        one page of lines in a state, from stored columns
    pass_entry  apply the draft (through the existing services) and post it
                through the ONE posting path, bank_posting_service.post
    pass_ready  "Pass N ready": every ready line, chunked and resumable, or
                only the ones a TRUSTED rule drafted, on that rule's authority

WHAT THIS SERVICE NEVER DOES
    Post through anything but bank_posting_service.post. Invent a ledger.
    Pass a PROPOSED draft in bulk. Learn from a line that is not posted.
    Write entry_state — the trigger owns it (the Python twin is for
    the tests' in-memory databases).

WHY EVERYTHING IS CHUNKED
    A client can have three thousand open lines. Drafting one is a few
    dictionary lookups, but writing it is a Mumbai round trip from Singapore,
    and posting one is several. Neither fits in one request under lib/api's
    45-second abort, so both take a `limit` and return `remaining`; the screen
    keeps calling until it is zero and shows the progress. No job table, no
    background thread, and every chunk is idempotent.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from domain.accounting.voucher_numbers import cited_as
from domain.banking import entry as E
from domain.banking import match_rule, parse_narration, parsed_view
from domain.banking import posting_map as pmap
from domain.banking import rules as bank_rules
from services.bank_matching_service import bank_matching_service
from services.bank_payee_service import bank_payee_service
from services.bank_transfer_service import bank_transfer_service
from services import trusted_rule_authority
from services.bank_posting_service import bank_posting_service
from services.bank_split_service import bank_split_service
from services.banking_service import banking_service
from services import bank_draft_staleness
from services import loan_schedule_service
from services import tds_challan_ledger_service as challan_ledger
from core.db_provider import privileged_for
from core.exceptions import refusal_sentence

_logger = logging.getLogger("caflow.bank_entries")

REDRAFT_CHUNK = 100
PASS_CHUNK = 50
MAX_CHUNK = 200
# What goes on the row when a pass fails. Long enough for the posting
# engine's sentences, short enough to sit in a table cell.
_ERROR_MAX = 300

_TRANSFER_TYPE = "bank_transaction"
# The columns _apply_draft can write through set_account / categorize / match /
# set_payee. The PARTY is here for the snapshot's own stated reason: a pass that
# then fails would leave the machine's tag on the row looking like the CA's
# answer, and the next reader would trust it. It is a LABEL rather than a
# posting, which is what makes a trusted rule safe to apply it — but a label
# somebody else appears to have chosen is exactly the thing this rollback
# exists to prevent (BANK-11 step 3).
_CODING_COLS = ("account_id", "category", "match_status", "matched_entity_type",
                "matched_entity_id", "matched_by", "matched_at", "needs_review",
                "payee_name", "payee_type", "payee_id",
                # D19 — snapshot it so a pass that fails LATER does not leave a
                # line marked "a human must decide the withholding" when
                # nothing was posted. The direction is benign either way (a
                # stale flag only asks somebody to look and find nothing), but
                # a marker whose reason has been rolled out from under it is
                # the party tag's own defect, and the fix costs one column.
                "tds_decision_needed")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


#: What a bulk pass says about a line it did not post because the person has not stated its GST (POST-A-489).
GST_ANSWER_NEEDED = ("This line can carry GST and no answer has been given. State the rate, or say it carries none, "
                     "when you pass it.")


#: The most held lines one pass names back to the screen.
HELD_LIST_MAX = 1000


def can_carry_gst(txn: dict) -> bool:
    """Whether a coded line can carry a GST rate, by the one rule the queue's own flag and the posting engine's refusal both
    ask (`posting_map.gst_split_allowed`): a document settlement, a split and a control-account category cannot. Read off the
    stored row (`has_splits` is the column the queue computes `is_split` from)."""
    return pmap.gst_split_allowed(
        txn.get("category"),
        settles_document=pmap.settles_document(
            txn.get("category"), txn.get("matched_entity_type"), txn.get("matched_entity_id")),
        is_split=bool(txn.get("has_splits")))


def _outcome(txn_id: str, status: str, reason: str, **extra) -> dict:
    return {"transaction_id": txn_id, "status": status, "reason": reason, **extra}


#: Matches no statement. A uuid, because the column is one — see _base.
_NO_SUCH_STATEMENT = "00000000-0000-0000-0000-000000000000"

#: The matchable types whose document carries a number a CA knows it by.
#: Where each one lives is written out in _document_numbers, literally — see
#: the reason there. "manual" is absent on purpose: it is a match with no
#: backing document, so there is no number to show.
_NUMBERED_DOC_TYPES = frozenset({
    "sales_invoice", "purchase_bill", "receipt", "purchase_payment", "journal_entry",
})


class BankEntryService:

    # ── reads ────────────────────────────────────────────────────────────────

    def _get_txn(self, db, firm_id: str, txn_id: str) -> dict:
        rows = (privileged_for(db).table("bank_transactions").select("*")
                .eq("id", txn_id).eq("firm_id", firm_id).limit(1).execute().data or [])
        if not rows:
            raise HTTPException(status_code=404, detail="Bank transaction not found.")
        return rows[0]

    @staticmethod
    def _statement_ids(db, firm_id: str, client_id: str, bank_account_id: str) -> list[str]:
        """The statements of one account. A bank line knows its statement, not
        its account, so an account filter is a statement filter."""
        rows = (privileged_for(db).table("bank_statements").select("id")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("bank_account_id", bank_account_id).execute().data or [])
        return [r["id"] for r in rows]

    def _base(self, db, firm_id: str, client_id: str, bank_account_id: Optional[str] = None,
              *, count: bool = False):
        """The client's lines. `count=True` starts a COUNT query instead of a
        row query — decided HERE, at the table, because supabase-py's builder
        has no .select() once a select has been made: calling one on a built
        query is an AttributeError, and the first production request after
        #395 was exactly that (a 500 on every Entries read). The fake the tests
        use accepted it, which is why tests/test_bank_entry_service.py now also
        runs against a fake that refuses it the way postgrest does."""
        q = (privileged_for(db).table("bank_transactions").select("id", count="exact") if count
             else privileged_for(db).table("bank_transactions").select("*"))
        q = q.eq("firm_id", firm_id).eq("client_id", client_id)
        if bank_account_id:
            ids = self._statement_ids(db, firm_id, client_id, bank_account_id)
            # An account with no statements yet — a bank added but not imported
            # from — must read as NO LINES, and the filter that says so has to
            # be a value the column can hold. statement_id is a uuid, and
            # PostgREST hands the filter value straight to Postgres, which
            # answers 22P02 `invalid input syntax for type uuid` for anything
            # that is not one. The sentinel here was the string "-": every
            # in-memory test accepted it (the fake compares strings) and
            # production returned 500 on every read the moment a CA picked such
            # an account from the Entries account filter. The nil uuid is a
            # real uuid, is never generated, and so matches nothing without
            # being a value the column refuses.
            q = q.in_("statement_id", ids or [_NO_SUCH_STATEMENT])
        return q

    def _count(self, make_query) -> int:
        """A count with no rows behind it. `make_query(count=True)` must build
        the query from the table with the count already requested. PostgREST
        answers from the header; the FakeDB from len()."""
        res = make_query(count=True).range(0, 0).execute()
        n = getattr(res, "count", None)
        return int(n) if n is not None else len(res.data or [])

    def _trusted_sweep(self, q, trusted: dict):
        """Narrow a READY, error-free query to the lines a trusted rule may
        pass unprompted. `counts` and `pass_ready` both go through here, on
        purpose: a `trusted_pending` the sweep will not pass is a number on
        the screen that never goes down.

        DRAFTED BY ONE OF THESE RULES, and NOT answered by a person since.
        Drafting stamps draft_rule_id on the row and answering the line does
        not clear the stamp, so without the second half the sweep picks up a
        line whose ledger, entity and GST treatment came from a human.
        pass_entry declines to apply the draft over them (coded_by_a_human),
        so what posts is the CA's own coding — but it posts credited to the
        rule's trusted_by, with source = bank_trusted_rule. The design's
        whole ground for acting unprompted is that a named person answers for
        it (docs/architecture/09-bank-entries.md); naming the wrong one takes
        that ground away. And coding a line is not deciding to post it.

        Filtered HERE, in the query, rather than after the fetch: pass_ready's
        make() builds the row page AND the `remaining` count, and
        jobs/bank_trusted_rules_job loops until remaining is 0 or a chunk does
        nothing. A post-fetch filter would under-fill the chunk and, where the
        first fifty rows are all human-coded, end the loop with every passable
        line behind them unswept — a silent cap that reads as working.

        coded_by_a_human is the trigger-maintained column migration 369 added:
        the predicate entry_state's own 'ready' branch already computed, moved
        out of the CASE so there is one of it rather than two.
        """
        return q.in_("draft_rule_id", list(trusted)).eq("coded_by_a_human", False)

    def counts(self, db, firm_id: str, client_id: str,
               bank_account_id: Optional[str] = None) -> dict:
        """One number per state, plus the two the screen acts on: `undrafted`
        (open lines nobody has proposed for yet — the screen redrafts while it
        is non-zero) and `trusted_pending` (ready drafts a trusted rule wrote,
        which the screen passes with a progress bar)."""
        base = lambda count=False: self._base(db, firm_id, client_id, bank_account_id, count=count)  # noqa: E731
        out: dict = {}
        for state in E.STATES:
            out[state] = self._count(lambda count=False, s=state: base(count).eq("entry_state", s))
        out["to_do"] = sum(out[s] for s in E.OPEN_STATES)
        out["undrafted"] = self._count(
            lambda count=False: base(count).in_("entry_state", list(E.OPEN_STATES)).is_("drafted_at", "null"))
        trusted = self._trusted_rules(db, firm_id, client_id)
        out["trusted_pending"] = (
            self._count(lambda count=False: self._trusted_sweep(
                base(count).eq("entry_state", E.READY).is_("draft_error", "null"), trusted))
            if trusted else 0)
        # D19 — lines a rule flagged for a withholding decision that nobody has
        # answered. Migration 413's partial index is this predicate exactly, so
        # the count is an index scan rather than a table one. NOT filtered by
        # entry_state, for _tds_pending's reason.
        out["tds_decision_pending"] = self._count(
            lambda count=False: self._tds_pending(base(count)))
        return out

    def unmatched_count(self, db, firm_id: str, client_id: str) -> int:
        """Lines with no match yet, over every account of the client: the stored
        `match_status`, which is what the accounting dashboard's tile has always
        counted. A COUNT from the header, never a scan."""
        return self._count(lambda count=False: self._base(
            db, firm_id, client_id, None, count=count).eq("match_status", "unmatched"))

    @staticmethod
    def _tds_pending(q):
        """Lines still waiting on a human to decide the withholding (D19).

        PENDING IS TWO COLUMNS. `tds_decision_needed` is never cleared;
        answering writes `tds_decision_resolved_at`. Three states, not two —
        never flagged, flagged and waiting, flagged and answered — because the
        third is the audit answer to "did anyone look at the withholding on
        this line", which is the question a s.201 proceeding asks.

        Written once, here, and read by the count, the list filter and
        migration 413's partial index alike.
        """
        return q.eq("tds_decision_needed", True).is_("tds_decision_resolved_at", "null")

    _LIST_STATES = frozenset(E.STATES) | {"to_do", "all"}

    def list_entries(self, db, firm_id: str, client_id: str, *, state: str = "to_do",
                     limit: int = 50, offset: int = 0, q_text: Optional[str] = None,
                     bank_account_id: Optional[str] = None,
                     tds_pending: bool = False) -> tuple[list[dict], int]:
        """One page, from stored columns. No pools are read here: the draft is
        on the row, and the detail (get_entry) fetches live candidates for the
        one line that is open.

        `tds_pending` REPLACES the state filter rather than narrowing it
        (D19). The flag is stamped when a line is PASSED, so every line
        carrying one is `passed` or `covered` — ANDing it with the default
        `to_do` would answer zero rows for every client, every time, with
        nothing to say why. A filter that is always empty is worse than no
        filter, and "which lines are waiting on a withholding decision" is not
        a question about the entry state. Deciding it here rather than in the
        screen means no caller can get that confidently empty answer.
        """
        if state not in self._LIST_STATES:
            raise HTTPException(status_code=422, detail="Invalid entry state.")

        def make(count: bool = False):
            q = self._base(db, firm_id, client_id, bank_account_id, count=count)
            if tds_pending:
                return bank_matching_service._search_filter(self._tds_pending(q), q_text)
            if state == "to_do":
                q = q.in_("entry_state", list(E.OPEN_STATES))
            elif state == E.PASSED:
                # "Passed" is what is IN THE BOOKS. A covered line — the
                # receiving side of a passed contra — carries no journal of
                # its own, but it is done, and a CA opening Passed is asking
                # what is done. Listing it here is what let the screen drop
                # the Covered chip; state="covered" still lists them alone.
                q = q.in_("entry_state", [E.PASSED, E.COVERED])
            elif state != "all":
                q = q.eq("entry_state", state)
            return bank_matching_service._search_filter(q, q_text)

        total = self._count(make)
        start = max(int(offset), 0)
        rows = (make().order("transaction_date").order("id")
                .range(start, start + max(int(limit), 1) - 1).execute().data or [])
        self._annotate(db, firm_id, rows)
        return rows, total

    def get_entry(self, db, firm_id: str, txn_id: str) -> dict:
        """The one line the CA opened: the row, plus what only the detail
        needs — live document candidates, the payee's history with its
        evidence, and any transfer counterpart the matcher can see."""
        txn = self._get_txn(db, firm_id, txn_id)
        self._annotate(db, firm_id, [txn])
        client_id = txn["client_id"]
        live = not (txn.get("match_status") in ("posted", "ignored") or txn.get("matched_entity_id"))
        txn["suggestions"] = (
            bank_matching_service.suggestions_for_many(db, firm_id, client_id, [txn]).get(str(txn_id), [])
            if live else [])
        index = bank_payee_service.history_index(db, firm_id, client_id)
        txn["history"] = bank_payee_service.as_dict(bank_payee_service.suggest_for(txn, index))
        txn["suggested_payee"] = bank_payee_service.suggest_payee(
            db, firm_id, client_id, txn, parties=bank_payee_service.parties(db, firm_id, client_id))
        pairs = self._pairs_by_txn(db, firm_id, client_id, [txn])
        txn["transfer_candidate"] = pairs.get(str(txn_id))
        return txn

    def resolve_tds_decision(self, db, firm_id: str, txn_id: str,
                             actor_id: Optional[str]) -> dict:
        """Record that a person answered the withholding question on one line.

        It stamps `tds_decision_resolved_at` / `_by` and NEVER clears
        `tds_decision_needed`: three states, not two — never flagged, flagged
        and waiting, flagged and answered — because the third is the audit
        answer to "did anyone look at the withholding on this line", which is
        the question a s.201 proceeding asks. Clearing the boolean would lose
        it.

        IT RECORDS THAT SOMEBODY LOOKED AND NOTHING ELSE. No section, no rate,
        no amount and no journal: migration 404's refusal to let a rule carry a
        TDS treatment is what D19 exists to respect, and a resolve endpoint
        that took a section would be that refusal undone at the other end. Tax
        actually to be withheld is raised where TDS is raised, and lands in the
        deduction register.

        A LINE NOBODY ASKED ABOUT IS REFUSED rather than stamped. A resolution
        against a question that was never put is a record of a review that did
        not happen, which is worse on an audit file than no record at all.

        THE FIRST ANSWER STANDS. A second call returns the stored stamp
        untouched rather than moving it to today — the question is WHEN
        somebody looked — and answers 200 rather than 409, because a CA who
        pressed the button twice has done nothing wrong.
        """
        txn = self._get_txn(db, firm_id, txn_id)
        if not txn.get("tds_decision_needed"):
            raise HTTPException(
                status_code=422,
                detail="No TDS decision was asked for on this line.")
        if txn.get("tds_decision_resolved_at"):
            return {"transaction_id": str(txn_id), "already_resolved": True,
                    "tds_decision_resolved_at": txn["tds_decision_resolved_at"],
                    "tds_decision_resolved_by": txn.get("tds_decision_resolved_by")}
        # THE PAYLOAD IS A LITERAL, not a `stamp` dict handed to `.update()`.
        # A write whose column names arrive through a name is invisible to
        # `tests/test_backend_columns_exist_pg.py`, whose budget is exact —
        # and the point of that budget is that a column this service writes
        # gets checked against the real schema. It found this on the first
        # real-Postgres run, which is the guard doing its job.
        at = _now()
        (privileged_for(db).table("bank_transactions")
           .update({"tds_decision_resolved_at": at, "tds_decision_resolved_by": actor_id})
           .eq("id", txn_id).eq("firm_id", firm_id).execute())
        return {"transaction_id": str(txn_id), "already_resolved": False,
                "tds_decision_resolved_at": at, "tds_decision_resolved_by": actor_id}

    def _annotate(self, db, firm_id: str, rows: list[dict]) -> None:
        """What every reader of a line needs and no column holds: the kind,
        the parsed narration, the state where the row does not carry it, GST eligibility and the
        splits. Cheap — one query for the splits, none for the rest."""
        for t in rows:
            t["kind"] = E.kind_for(t)
            # ONE BUILDER — domain/banking/narration.parsed_view. This was a dict
            # literal here and an identical one in bank_matching_service, and
            # both omitted `cheque_no` (BANK-28): the parser found it, `describe`
            # named it in the summary, and the payload dropped it.
            t["parsed"] = parsed_view(parse_narration(t.get("description")))
            # The trigger wrote entry_state on a real database. A fake has no
            # trigger, so the twin fills it in — and on a real row the two agree,
            # which is what the parity test proves.
            if not t.get("entry_state"):
                t["entry_state"] = E.entry_state(t)
        bank_matching_service._attach_splits(db, firm_id, rows)
        bank_matching_service._mark_gst_eligibility(rows)
        self._mark_drafts_that_owe_a_gst_answer(db, firm_id, rows)
        self._attach_matched_documents(db, firm_id, rows)

    def _mark_drafts_that_owe_a_gst_answer(self, db, firm_id: str, rows: list[dict]) -> None:
        """A line whose draft books money out to an expense ledger and says nothing about GST (POST-A-496) carries
        `gst_answer_needed`, and `gst_allowed` so its own screen offers the GST control: it is passed only with an answer. One
        query for the page."""
        drafted = [t for t in rows if not E.coded_by_a_human(t) and t.get("draft_account_id")
                   and t.get("draft_gst_rate_bps") is None and int(t.get("debit_paise") or 0) > 0]
        kinds = self.account_types(db, firm_id, [t["draft_account_id"] for t in drafted])
        for t in drafted:
            if bank_rules.line_owes_a_gst_answer(t, kinds.get(t["draft_account_id"])):
                t["gst_answer_needed"] = True
                t["gst_allowed"] = True

    @staticmethod
    def _attach_matched_documents(db, firm_id: str, rows: list[dict]) -> None:
        """The NUMBER of the document a matched line settles — INV-042, not a
        uuid.

        A matched row carries `matched_entity_type` and an id, and an id is
        not something a CA can read: the Entry column could only say "against
        an invoice" for every one of them, which does not distinguish the
        thirteen lines on a page or let anyone check the match without
        opening it. The document's own number is what they know it by, and
        docs/architecture/09-bank-entries.md specified it from the start
        (`Receipt · Silver Oak Industries · INV-042`).

        ONE query per document TYPE on the page, chunked — never one per row,
        which would be fifty Mumbai round trips to read fifty short strings.

        Never fatal: a number that cannot be read costs the row its label, not
        the page. That is the same bargain _attach_splits makes.
        """
        wanted: dict[str, set[str]] = {}
        for t in rows:
            entity_type, entity_id = t.get("matched_entity_type"), t.get("matched_entity_id")
            if entity_id and entity_type in _NUMBERED_DOC_TYPES:
                wanted.setdefault(entity_type, set()).add(str(entity_id))

        numbers: dict[tuple[str, str], str] = {}
        for entity_type, ids in wanted.items():
            ordered = sorted(ids)
            for i in range(0, len(ordered), 200):
                chunk = ordered[i:i + 200]
                try:
                    found = BankEntryService._document_numbers(db, firm_id, entity_type, chunk)
                except Exception as e:  # pragma: no cover - best effort, reported
                    from core.observability import capture_soft_failure
                    capture_soft_failure(e, operation="bank_entries.matched_document_number",
                                         entity_type=entity_type)
                    found = {}
                for doc_id, number in found.items():
                    numbers[(entity_type, doc_id)] = number

        for t in rows:
            entity_id = t.get("matched_entity_id")
            t["matched_document_no"] = (
                numbers.get((t.get("matched_entity_type"), str(entity_id))) if entity_id else None)

    @staticmethod
    def _document_numbers(db, firm_id: str, entity_type: str, ids: list[str]) -> dict[str, str]:
        """{document id: the number it is known by} for ONE type.

        Every table and column is written out at its own call rather than
        looked up from a mapping, and the branches are the price of that.
        tests/test_backend_columns_exist_pg.py reads these references as TEXT
        and checks each against the real schema; a `.select(f"id, {column}")`
        is invisible to it, so a column that was renamed or dropped would be
        discovered in production rather than in CI. The same reason the
        redraft path spells its update keys out.
        """
        if entity_type == "sales_invoice":
            rows = (db.table("client_sales_invoices").select("id, invoice_no")
                    .eq("firm_id", firm_id).in_("id", ids).execute().data) or []
            return {str(r["id"]): str(r["invoice_no"]) for r in rows if r.get("invoice_no")}
        if entity_type == "purchase_bill":
            rows = (db.table("purchase_bills").select("id, bill_no")
                    .eq("firm_id", firm_id).in_("id", ids).execute().data) or []
            return {str(r["id"]): str(r["bill_no"]) for r in rows if r.get("bill_no")}
        if entity_type == "receipt":
            rows = (db.table("receipts").select("id, receipt_no")
                    .eq("firm_id", firm_id).in_("id", ids).execute().data) or []
            return {str(r["id"]): str(r["receipt_no"]) for r in rows if r.get("receipt_no")}
        if entity_type == "purchase_payment":
            rows = (db.table("purchase_payments").select("id, payment_no")
                    .eq("firm_id", firm_id).in_("id", ids).execute().data) or []
            return {str(r["id"]): str(r["payment_no"]) for r in rows if r.get("payment_no")}
        if entity_type == "journal_entry":
            rows = (db.table("journal_entries").select("id, reference_no, voucher_no")
                    .eq("firm_id", firm_id).in_("id", ids).execute().data) or []
            return {str(r["id"]): cited for r in rows if (cited := cited_as(r.get("voucher_no"), r.get("reference_no")))}
        return {}

    # ── redraft ──────────────────────────────────────────────────────────────

    def mark_stale(self, db, firm_id: str, client_id: str) -> int:
        """After a rule changes: every open line is re-proposed for on the next
        redraft. Writes drafted_at = NULL rather than recomputing here, so a
        rule edit costs one UPDATE and the redraft happens in chunks, with
        progress, when the screen next asks. The one UPDATE is `bank_draft_staleness.mark_stale`, which the TDS register also calls."""
        return bank_draft_staleness.mark_stale(db, firm_id, client_id)

    def _pick_for_redraft(self, db, firm_id, client_id, *, limit, stale_before, txn_ids):
        if txn_ids:
            return (self._base(db, firm_id, client_id).in_("id", list(txn_ids))
                    .in_("entry_state", list(E.OPEN_STATES))
                    .order("transaction_date").order("id").limit(limit).execute().data or [])
        rows = (self._base(db, firm_id, client_id).in_("entry_state", list(E.OPEN_STATES))
                .is_("drafted_at", "null")
                .order("transaction_date").order("id").limit(limit).execute().data or [])
        if stale_before and len(rows) < limit:
            # A forced refresh: lines drafted before the refresh began. Two
            # queries rather than an OR, so the fake and PostgREST read alike.
            more = (self._base(db, firm_id, client_id).in_("entry_state", list(E.OPEN_STATES))
                    .lte("drafted_at", stale_before)
                    .order("transaction_date").order("id").limit(limit - len(rows))
                    .execute().data or [])
            seen = {r["id"] for r in rows}
            rows += [r for r in more if r["id"] not in seen]
        return rows

    def _remaining_for_redraft(self, db, firm_id, client_id, stale_before) -> int:
        base = lambda count=False: (self._base(db, firm_id, client_id, count=count)  # noqa: E731
                                    .in_("entry_state", list(E.OPEN_STATES)))
        n = self._count(lambda count=False: base(count).is_("drafted_at", "null"))
        if stale_before:
            n += self._count(lambda count=False: base(count).lte("drafted_at", stale_before))
        return n

    def redraft(self, db, firm_id: str, client_id: str, *, limit: int = REDRAFT_CHUNK,
                stale_before: Optional[str] = None, txn_ids: Optional[list[str]] = None) -> dict:
        """Propose for up to `limit` open lines and write what changed.

        Which lines: those never drafted (drafted_at IS NULL) — that is what
        an import leaves, and what mark_stale produces — or, when
        `stale_before` is given, also those drafted before that instant. The
        caller passes the instant back on every chunk so the walk ends.

        The sources are built ONCE for the chunk — the client's rules, the
        payee history, the candidate pools, the transfer pairs — never per
        row. That is the whole reason this is a service and not a loop over
        the per-row endpoints.

        A document drafted as one row's own top pick is excluded from every
        LATER row's candidates in the same chunk — see the note beside
        `claimed_documents` below. Scoped to this one call's `rows`: a
        document already drafted in an earlier chunk, or already on a line
        outside this pick, is not tracked here.
        """
        limit = max(1, min(int(limit), MAX_CHUNK))
        rows = self._pick_for_redraft(db, firm_id, client_id, limit=limit,
                                      stale_before=stale_before, txn_ids=txn_ids)
        changed = 0
        if rows:
            rules = (privileged_for(db).table("bank_matching_rules").select("*")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("is_active", True)
                     .order("priority").order("created_at").execute().data or [])
            index = bank_payee_service.history_index(db, firm_id, client_id)
            candidates = bank_matching_service.suggestions_for_many(
                db, firm_id, client_id,
                [t for t in rows if not t.get("matched_entity_id")])
            pairs = self._pairs_by_txn(db, firm_id, client_id, rows)
            bank_names = self._bank_account_names(db, firm_id, client_id)
            account_names = self._account_names(db, firm_id, rules, index)
            challans = self._untied_challans(db, firm_id, client_id, rows)
            instalments = loan_schedule_service.open_instalments(db, firm_id, client_id, rows)
            now = _now()
            # A document already chosen as an EARLIER row's own draft in this
            # same chunk cannot also be top pick for a later one — confirmed
            # against production (Apex Trading Solutions): one ₹489.55
            # purchase bill was the draft target of 28 unrelated bank lines at
            # once, summing to ₹11,971.74. `suggestions_for_many` deliberately
            # ranks every row against the SAME shared pool (its own docstring:
            # "same candidates, same ranking") — right for display, and right
            # for the FIRST row of a chunk, but nothing removed a document
            # from later rows' candidates once an earlier row had already
            # claimed it. Filtering the already-ranked list here — rather than
            # re-invoking rank_suggestions — is enough: the ranker scores each
            # candidate independently of its neighbours, so dropping a claimed
            # one changes nothing else about the remaining order.
            claimed_documents: set[tuple[Optional[str], Optional[str]]] = set()
            for t in rows:
                key = str(t.get("id"))
                if claimed_documents and key in candidates:
                    candidates[key] = [
                        s for s in candidates[key]
                        if (s.get("matched_entity_type"), str(s.get("matched_entity_id")))
                        not in claimed_documents
                    ]
                # A challan drafted as an EARLIER row's own proposal in this chunk is not offered to a later row, for the document's
                # reason (above): two lines of one amount must not both claim one challan. A challan that is the proposal of two
                # lines in different chunks is possible, and the second to be passed is refused in words by the tie (one entry
                # pays one challan; the first tied it).
                draft = self._draft_for(t, rules, index, candidates, pairs, bank_names, account_names,
                                        [c for c in challans if (E.SOURCE_CHALLAN, str(c["id"])) not in claimed_documents],
                                        [i for i in instalments if (E.SOURCE_INSTALMENT, str(i["id"])) not in claimed_documents])
                if draft is not None and draft.source == E.SOURCE_DOCUMENT and draft.entity_id:
                    claimed_documents.add((draft.entity_type, str(draft.entity_id)))
                if draft is not None and draft.source in (E.SOURCE_CHALLAN, E.SOURCE_INSTALMENT) and draft.entity_id:
                    claimed_documents.add((draft.source, str(draft.entity_id)))
                # Column names written out at the call, not spread from a dict:
                # tests/test_backend_columns_exist_pg.py reads literal keys and
                # counts anything else as a blind spot.
                if E.draft_changed(t, draft):
                    c = draft.as_columns() if draft else E.EMPTY_DRAFT_COLUMNS
                    changed += 1
                    (privileged_for(db).table("bank_transactions").update({
                        "drafted_at": now, "draft_error": None,
                        "draft_source": c["draft_source"], "draft_grade": c["draft_grade"],
                        "draft_label": c["draft_label"], "draft_reason": c["draft_reason"],
                        "draft_account_id": c["draft_account_id"], "draft_category": c["draft_category"],
                        "draft_entity_type": c["draft_entity_type"], "draft_entity_id": c["draft_entity_id"],
                        "draft_rule_id": c["draft_rule_id"], "draft_gst_rate_bps": c["draft_gst_rate_bps"],
                        "draft_is_interstate": c["draft_is_interstate"],
                        "draft_payee_type": c["draft_payee_type"], "draft_payee_id": c["draft_payee_id"],
                        "draft_flags_tds_decision": c["draft_flags_tds_decision"],
                    }).eq("id", t["id"]).eq("firm_id", firm_id).execute())
                else:
                    (privileged_for(db).table("bank_transactions").update({"drafted_at": now, "draft_error": None})
                     .eq("id", t["id"]).eq("firm_id", firm_id).execute())
        remaining = self._remaining_for_redraft(db, firm_id, client_id, stale_before) if not txn_ids else 0
        return {"drafted": len(rows), "changed": changed, "remaining": remaining,
                "stale_before": stale_before}

    def _draft_for(self, t, rules, index, candidates, pairs, bank_names, account_names,
                   challans: Optional[list] = None, instalments: Optional[list] = None) -> Optional[E.Draft]:
        amount = max(int(t.get("debit_paise") or 0), int(t.get("credit_paise") or 0))
        is_debit = int(t.get("credit_paise") or 0) == 0
        hit = match_rule(t.get("description"), amount, is_debit, rules,
                         reference_no=t.get("reference_no") or "",
                         payee_name=t.get("payee_name") or "")
        rule_d = E.from_rule(hit, account_names.get(hit.account_id) if hit else None)
        doc_d = E.from_documents(candidates.get(str(t.get("id")), []))
        learned = bank_payee_service.suggest_for(t, index)
        hist_d = E.from_history(learned, account_names.get(learned.account_id) if learned else None)
        pair = pairs.get(str(t.get("id")))
        other_name = None
        if pair:
            other_acct = (pair.get("counterpart_account_id") if pair.get("primary_id") == t.get("id")
                          else pair.get("primary_account_id"))
            other_name = bank_names.get(other_acct)
        tr_d = E.from_transfer(pair, str(t.get("id")), other_name)
        ch_d = E.from_challan(t, challans or [])
        loan_d = E.from_loan_instalment(t, instalments or [])
        ledgers = {i[k] for i in instalments or [] if loan_d and i["id"] == loan_d.entity_id for k in ("principal_account_id", "interest_account_id")}
        return E.choose(rule_d, doc_d, tr_d, hist_d, ch_d, loan_d, ledgers)

    def _untied_challans(self, db, firm_id: str, client_id: str, rows: list[dict]) -> list[dict]:
        """The client's recorded TDS challans tied to no ledger entry, each with the ledger account its section clears, for the lines
        in `rows` (POST-A-272). Read ONCE per chunk, and only when the chunk has a debit to match: a client with no challan, or a chunk of
        receipts, costs nothing. A challan whose client's chart holds no such active account is left out (nothing could be proposed on it),
        and a read that fails is reported and means no challan proposals, never a failed redraft: a proposal is an offer, and the line
        still needs the CA exactly as it did before this source existed."""
        if not any(int(t.get("debit_paise") or 0) > 0 and int(t.get("credit_paise") or 0) == 0 for t in rows):
            return []
        try:
            from core.db_paging import fetch_all
            found = fetch_all(
                lambda: (db.table("tds_challans").select("id, challan_no, payment_date, total_paise, section")
                         .eq("firm_id", firm_id).eq("client_id", client_id).is_("journal_entry_id", "null")),
                "id", label="bank_entries.untied_challans")
            account_of: dict[str, Optional[str]] = {}
            out = []
            for c in found:
                name = challan_ledger.account_name_for(c.get("section"))
                if name not in account_of:
                    account_of[name] = challan_ledger.liability_account_id(
                        db, firm_id=firm_id, client_id=client_id, section=c.get("section"))
                if account_of[name]:
                    out.append({**c, "account_id": account_of[name], "account_name": name})
            return out
        except Exception as e:
            from core.observability import capture_soft_failure
            capture_soft_failure(e, operation="bank_entries.untied_challans", firm_id=firm_id, client_id=client_id)
            return []

    def _pairs_by_txn(self, db, firm_id, client_id, around: list[dict]) -> dict:
        """Each of `around`'s candidate counterparts, keyed by BOTH ids. Never
        fatal: a scan that fails costs the lines a transfer proposal, not the
        redraft.

        `around` is passed on so the scan covers the dates of THESE rows and
        not the whole client (BANK-15). It is rebuilt per chunk rather than
        hoisted above the caller's chunk loop, which is the other way to stop
        the scan being quadratic: hoisting would make one failed scan cost
        every remaining chunk its transfer proposals instead of one, and a
        windowed scan is already proportional to the chunk.
        """
        try:
            pairs = bank_transfer_service.detect_pairs(db, firm_id, client_id,
                                                       around=around)
        except Exception as e:  # pragma: no cover - best effort, as the endpoint is
            _logger.warning("transfer detection failed for client %s: %s", client_id, e)
            return {}
        out: dict = {}
        for p in pairs:
            d = bank_transfer_service.as_dict(p)
            out[str(d["primary_id"])] = d
            out[str(d["counterpart_id"])] = d
        return out

    @staticmethod
    def _bank_account_names(db, firm_id, client_id) -> dict:
        rows = (privileged_for(db).table("bank_accounts").select("id, bank_name, account_no")
                .eq("firm_id", firm_id).eq("client_id", client_id).execute().data or [])
        out = {}
        for r in rows:
            tail = str(r.get("account_no") or "")[-4:]
            out[r["id"]] = f"{r.get('bank_name') or 'Bank'}{' ·' + tail if tail else ''}"
        return out

    @staticmethod
    def account_types(db, firm_id: str, ids) -> dict:
        """{chart account id: its account_type} for exactly these ledgers, in one query (POST-A-496: whether a rule or a draft books
        money out to an EXPENSE ledger). An id the firm's chart does not hold is absent, and reads as no expense ledger."""
        wanted = sorted({i for i in ids if i})
        if not wanted:
            return {}
        rows = (db.table("chart_of_accounts").select("id, account_type")
                .eq("firm_id", firm_id).in_("id", wanted).execute().data or [])
        return {r["id"]: r.get("account_type") for r in rows}

    def _a_draft_owes_a_gst_answer(self, db, firm_id: str, txn: dict) -> bool:
        """Whether the line's draft books money out to an expense ledger and says nothing about GST (POST-A-496). A line a person
        coded is not a draft's, and `_gst_for_a_persons_pass` asks it."""
        if E.coded_by_a_human(txn) or not txn.get("draft_account_id") or txn.get("draft_gst_rate_bps") is not None:
            return False
        kind = self.account_types(db, firm_id, [txn["draft_account_id"]]).get(txn["draft_account_id"])
        return bank_rules.line_owes_a_gst_answer(txn, kind)

    @staticmethod
    def _account_names(db, firm_id, rules, index) -> dict:
        """Names for exactly the ledgers a draft could name — the rules' and
        the history's — in one query. The chart is not read whole."""
        ids = {r.get("suggested_account_id") for r in rules if r.get("suggested_account_id")}
        for rows in index.values():
            for r in rows:
                if r.get("account_id"):
                    ids.add(r["account_id"])
        if not ids:
            return {}
        rows = (db.table("chart_of_accounts").select("id, account_name")
                .eq("firm_id", firm_id).in_("id", list(ids)).execute().data or [])
        return {r["id"]: r.get("account_name") for r in rows}

    # ── passing ──────────────────────────────────────────────────────────────

    def _gst_for_a_persons_pass(self, db, firm_id: str, txn: dict, txn_id: str, gst_rate_bps: Optional[int], is_interstate: bool,
                                batch_gst: Optional[dict], *, by_rule: Optional[dict] = None
                                ) -> tuple[Optional[dict], Optional[int], bool]:
        """(an outcome that HOLDS or refuses the line | None, the rate to post with, whether it is inter-state): the GST treatment a pass
        gives a line whose GST nobody has stated (POST-A-489; see `pass_entry`).

        A line the person coded that can carry GST takes a bulk pass's answer, or is held. A line whose DRAFT books money out to an
        expense ledger and says nothing about GST (POST-A-496, the owner's (a)) is never posted without an answer either: a bulk pass
        gives it its answer or holds it, a row's Pass with no rate is refused in words and writes nothing, and a trusted rule's sweep
        passes it by (`_trusted_rules` already leaves such a rule out).

        Held on the row, so it is not read again by a later chunk and the screen can ask about it later: the line stays coded (or
        drafted) with `GST_ANSWER_NEEDED` as its standing error (passing it from its own screen clears it on posting, and changing its
        coding clears it through the same trigger as any standing error)."""
        gst_rate, interstate = gst_rate_bps, bool(is_interstate)
        if gst_rate_bps is not None:
            return None, gst_rate, interstate
        if self._a_draft_owes_a_gst_answer(db, firm_id, txn):
            if by_rule is not None:
                return _outcome(txn_id, "skipped", bank_rules.GST_UNSTATED_SWEEP), None, False
            if batch_gst is None:
                return _outcome(txn_id, "failed", bank_rules.GST_UNSTATED_ON_THE_LINE), None, False
        elif batch_gst is None or not E.coded_by_a_human(txn) or not can_carry_gst(txn):
            return None, gst_rate, interstate
        if batch_gst.get("rate") is None:
            (privileged_for(db).table("bank_transactions").update({"draft_error": GST_ANSWER_NEEDED, "updated_at": _now()})
             .eq("id", txn_id).eq("firm_id", firm_id).execute())
            return _outcome(txn_id, "skipped", GST_ANSWER_NEEDED, needs_gst_answer=True), gst_rate, interstate
        return None, int(batch_gst["rate"]), bool(batch_gst.get("interstate"))

    @staticmethod
    def _clear_gst_hold(db, firm_id: str, txn: dict, post_id: str) -> None:
        """A line that was held for want of a GST answer and has now posted no longer carries the hold."""
        if txn.get("draft_error") == GST_ANSWER_NEEDED:
            (privileged_for(db).table("bank_transactions").update({"draft_error": None, "updated_at": _now()})
             .eq("id", post_id).eq("firm_id", firm_id).execute())

    def pass_entry(self, db, firm_id: str, txn_id: str, *, actor_id: Optional[str],
                   actor_auth_id: Optional[str] = None, by_rule: Optional[dict] = None,
                   gst_rate_bps: Optional[int] = None, is_interstate: bool = False,
                   batch_gst: Optional[dict] = None, gst_facts: Optional[dict] = None) -> dict:
        """Apply the draft, then post — through the services that already own
        each step, so nothing here is a second way to code a line.

        `batch_gst` is set by a PERSON's bulk pass (`pass_ready` without `only_trusted`) and is the one answer they gave for
        the lines in it: `{"rate": int | None, "interstate": bool}` (POST-A-489). A line the person coded themselves that can
        carry GST takes the answer; with no answer (`rate` None) it is SKIPPED, never posted, because posting it with none books
        the whole debit to the expense and loses the input credit (CGST Act s.16) silently — the single screen shows the
        control, a bulk pass showed nothing. 0 is an answer ("this carries none"). A line a draft codes keeps the draft's own
        treatment, and a trusted rule's pass never sets this.

        A line the CA coded themselves posts what they chose; the draft is
        not consulted. Otherwise the draft is applied: a rule's or history's
        ledger through set_account, a document through match, a transfer
        through pair (and then the PAYING side is what posts). A short
        document match is refused — it needs the settlement modal, where
        someone says what the shortfall was.

        A refusal is written onto the row as draft_error and reported; it is
        never raised out of a bulk pass, because one locked line must not
        stop the other forty-nine.
        """
        txn = self._get_txn(db, firm_id, txn_id)
        state = txn.get("entry_state") or E.entry_state(txn)
        if state == E.PASSED:
            return _outcome(txn_id, "skipped", "Already passed.")
        if state == E.SET_ASIDE:
            return _outcome(txn_id, "skipped", "Set aside — restore it first.")
        if state == E.COVERED:
            return _outcome(txn_id, "skipped", "Passes with its paying side.")
        # A trusted rule's authority covers the rule's PROPOSAL. This line was
        # answered by a person, so it is not the rule's to pass and not the
        # rule's to be credited with. pass_ready already excludes these from
        # the trusted sweep in the query (migration 369); this holds the rule
        # for any other caller that hands over a by_rule.
        if by_rule is not None and E.coded_by_a_human(txn):
            return _outcome(txn_id, "skipped",
                            "You coded this line yourself — a trusted rule does not pass it.")

        post_id = txn_id
        # The GST treatment for a line the CA coded themselves comes from the
        # detail, the way it did from the old drawer; a draft carries its own.
        held, gst_rate, interstate = self._gst_for_a_persons_pass(db, firm_id, txn, txn_id, gst_rate_bps, is_interstate, batch_gst,
                                                                 by_rule=by_rule)
        if held:
            return held
        # What the row said before the draft touched it. A draft is applied
        # through the same services a human uses, so a pass that then fails
        # would leave the machine's coding on the row looking like the CA's
        # answer — and the next reader would trust it. Put it back.
        before = {k: txn.get(k) for k in _CODING_COLS}
        applied = False
        try:
            if not E.coded_by_a_human(txn):
                post_id, draft_gst, draft_inter = self._apply_draft(db, firm_id, txn, actor_id, actor_auth_id)
                applied = True
                # The draft's GST treatment unless the CA said otherwise from
                # the detail, or answered for it in a bulk pass (POST-A-496) — a
                # person's choice outranks a rule's proposal.
                if gst_rate is None:
                    gst_rate, interstate = draft_gst, draft_inter
            # The s.17(5) clause and the Table 3.2 facts (POST-A-615) come only from a person passing ONE line, never from a bulk
            # pass or a rule; the posting says in words where they do not fit.
            named = {"gst_facts": gst_facts} if gst_facts and any(gst_facts.values()) else {}
            result = bank_posting_service.post(
                db, firm_id, post_id, gst_rate_bps=gst_rate, is_interstate=interstate,
                actor_id=actor_id, actor_auth_id=actor_auth_id, **named)
        except HTTPException as e:
            detail = refusal_sentence(e)[:_ERROR_MAX]
            if applied:
                self._unapply(db, firm_id, txn, before)
            # A separate write, AFTER the restore: the trigger clears
            # draft_error when the coding columns change, and they just did.
            (privileged_for(db).table("bank_transactions").update({"draft_error": detail, "updated_at": _now()})
             .eq("id", txn_id).eq("firm_id", firm_id).execute())
            return _outcome(txn_id, "failed", detail)
        except Exception as e:
            # Anything the posting path did NOT state as a refusal. This used to
            # escape, and pass_ready's promise — "forty-nine good lines must not
            # roll back for the fiftieth" — went with it: the loop died mid-chunk,
            # the lines already posted stayed posted, and the CA got a bare 500
            # naming no line. A line that cannot be passed is a FAILED line, which
            # is a state this already has.
            #
            # It is not swallowed. The real error is reported, and the row keeps
            # the failure so the next chunk skips it instead of dying again.
            from core.observability import capture_soft_failure
            capture_soft_failure(e, operation="bank_entries.pass_entry",
                                 firm_id=firm_id, transaction_id=txn_id)
            detail = "Could not pass this line; the error has been recorded for investigation."
            if applied:
                self._unapply(db, firm_id, txn, before)
            (privileged_for(db).table("bank_transactions").update({"draft_error": detail, "updated_at": _now()})
             .eq("id", txn_id).eq("firm_id", firm_id).execute())
            return _outcome(txn_id, "failed", detail)

        self._clear_gst_hold(db, firm_id, txn, post_id)
        tie_note = None
        if applied and txn.get("draft_source") == E.SOURCE_CHALLAN:
            tie_note = self._tie_challan(db, firm_id, txn, result.get("posted_journal_id"),
                                         actor_id=actor_id, actor_auth_id=actor_auth_id)
        self._tie_a_loans_instalment(db, firm_id, txn, applied)
        if by_rule:
            (privileged_for(db).table("bank_transactions")
             .update({"posted_by_rule_id": by_rule.get("id"), "updated_at": _now()})
             .eq("id", post_id).eq("firm_id", firm_id).execute())
            try:
                from services.audit_service import log_event
                log_event(firm_id, "bank_transaction", post_id, "status_change",
                          actor_id=by_rule.get("trusted_by_auth_id"),     # the AUTH id: audit_log.actor_id is not users.id
                          new_data={"posted_journal_id": result.get("posted_journal_id"),
                                    "rule_id": by_rule.get("id"), "rule_name": by_rule.get("rule_name"),
                                    "trusted_by": by_rule.get("trusted_by")},
                          metadata={"source": "bank_trusted_rule", "stage": "posted"})
            except Exception as e:  # pragma: no cover - audit must never block the post
                from core.observability import capture_soft_failure
                capture_soft_failure(e, operation="bank_entries.trusted_rule_audit",
                                     transaction_id=post_id, rule_id=by_rule.get("id"))
        extra = {"challan_tie": tie_note} if tie_note else {}
        return _outcome(txn_id, "passed", f"Passed as a {E.kind_for(txn)}." + (f" {tie_note}" if tie_note else ""),
                        posted_journal_id=result.get("posted_journal_id"),
                        posted_transaction_id=post_id, gst_rate_bps=gst_rate, **extra)

    def _unapply(self, db, firm_id, txn, before: dict) -> None:
        """Undo what _apply_draft wrote, best effort. A transfer was paired
        through the RPC and is unpaired through its twin; everything else is
        the row's own coding columns, restored from the snapshot."""
        try:
            if txn.get("draft_source") == E.SOURCE_TRANSFER:
                bank_transfer_service.unpair(db, firm_id, txn["id"])
            else:
                (privileged_for(db).table("bank_transactions").update({
                    "account_id": before["account_id"], "category": before["category"],
                    "match_status": before["match_status"],
                    "matched_entity_type": before["matched_entity_type"],
                    "matched_entity_id": before["matched_entity_id"],
                    "matched_by": before["matched_by"], "matched_at": before["matched_at"],
                    "needs_review": before["needs_review"],
                    # The three move together: set_payee clears all of them when
                    # the name goes, so restoring a subset could leave a
                    # dangling id with no name — the state that method's own
                    # clearing branch exists to prevent.
                    "payee_name": before["payee_name"], "payee_type": before["payee_type"],
                    "payee_id": before["payee_id"],
                    # Restored to what it was, NOT to false: a line already
                    # flagged by an earlier pass keeps its outstanding
                    # decision, and one that was not stays unflagged.
                    "tds_decision_needed": before.get("tds_decision_needed", False),
                    "updated_at": _now(),
                }).eq("id", txn["id"]).eq("firm_id", firm_id).execute())
                if txn.get("draft_source") == E.SOURCE_INSTALMENT:
                    bank_split_service.replace(db, firm_id, txn["id"], [])
        except Exception as e:  # pragma: no cover - the refusal is still reported
            _logger.warning("could not restore bank line %s after a failed pass: %s", txn["id"], e)

    def _apply_draft(self, db, firm_id, txn, actor_id, actor_auth_id=None) -> tuple[str, Optional[int], bool]:
        """Returns (the id to post, gst_rate_bps, is_interstate)."""
        source = txn.get("draft_source")
        txn_id = txn["id"]
        if not source:
            raise HTTPException(status_code=422,
                                detail="Nothing to pass — choose a ledger or a document first.")
        if source in (E.SOURCE_RULE, E.SOURCE_HISTORY):
            account_id = txn.get("draft_account_id")
            category = txn.get("draft_category")
            if category:
                bank_matching_service.categorize(db, firm_id, txn_id, category)
            if account_id:
                banking_service.set_account(db, firm_id, txn_id, account_id,
                                            derive_category=not category)
            elif not category:
                raise HTTPException(status_code=422, detail="The proposal names no ledger.")
            # BANK-11 step 3 — the party the rule proposed, applied through
            # bank_payee_service (the human door, so the firm-and-client check
            # on a polymorphic payee_id runs). Deliberately AFTER the coding and
            # deliberately NOT fatal: a party tag is a LABEL — nothing in the
            # posting map, the settlement or the reversal reads it — so a
            # tagging that fails must not stop the line being coded and posted,
            # which is what the CA actually asked for.
            if txn.get("draft_payee_type"):
                try:
                    bank_payee_service.apply_rule_party(
                        db, firm_id, txn_id,
                        payee_type=txn.get("draft_payee_type"),
                        payee_id=txn.get("draft_payee_id"), actor_id=actor_auth_id)   # the party tag's only person is its audit row
                except Exception as e:
                    from core.observability import capture_soft_failure
                    capture_soft_failure(e, operation="bank_entries.rule_party",
                                         transaction_id=str(txn_id))
            # D19, migration 413 — the PROPOSAL becomes the RECORDED fact at
            # the moment the line is passed, which is the only moment at which
            # "an unattended rule posted this and nobody has looked at the
            # withholding" is true.
            #
            # A ONE-WAY WRITE, and that is the safety property. It is only ever
            # set to true, never cleared here, and the resolution is a separate
            # column somebody has to write: a rule may ADD a human's review and
            # can never remove one. That is the whole difference between this
            # and the TDS TREATMENT migration 404 refused — no section, no
            # rate, no base, no amount, and no figure in any journal moves.
            if txn.get("draft_flags_tds_decision"):
                try:
                    (privileged_for(db).table("bank_transactions")
                       .update({"tds_decision_needed": True})
                       .eq("id", txn_id).eq("firm_id", firm_id).execute())
                except Exception as e:
                    # NOT fatal, the party tag's reasoning: the CA asked for the
                    # line to be coded and posted, and losing the flag must not
                    # lose that. It is captured rather than swallowed, because a
                    # flag that silently failed to land is a review nobody knows
                    # is missing.
                    from core.observability import capture_soft_failure
                    capture_soft_failure(e, operation="bank_entries.tds_decision_flag",
                                         transaction_id=str(txn_id))
            return txn_id, txn.get("draft_gst_rate_bps"), bool(txn.get("draft_is_interstate"))
        if source == E.SOURCE_DOCUMENT:
            if txn.get("draft_grade") != E.GRADE_READY:
                raise HTTPException(
                    status_code=422,
                    detail=f"{txn.get('draft_reason') or 'Needs a decision'} — settle it from the line.")
            bank_matching_service.match(db, firm_id, txn_id, txn.get("draft_entity_type"),
                                        txn.get("draft_entity_id"), actor_id=actor_id, actor_auth_id=actor_auth_id)
            return txn_id, None, False
        if source == E.SOURCE_TRANSFER:
            other = txn.get("draft_entity_id")
            if not other:
                raise HTTPException(status_code=422, detail="The transfer names no counterpart.")
            is_out = int(txn.get("credit_paise") or 0) == 0
            primary, counter = (txn_id, other) if is_out else (other, txn_id)
            bank_transfer_service.pair(db, firm_id, primary, counter, actor_id=actor_id, actor_auth_id=actor_auth_id)
            return primary, None, False
        from_a_record = {E.SOURCE_CHALLAN: self._apply_challan_draft, E.SOURCE_INSTALMENT: self._apply_instalment_draft}.get(source)
        if from_a_record:
            return from_a_record(db, firm_id, txn, actor_auth_id)
        raise HTTPException(status_code=422, detail=f"Unknown proposal source '{source}'.")

    def _apply_challan_draft(self, db, firm_id, txn, _actor_auth_id=None) -> tuple[str, Optional[int], bool]:
        """The ledger is the whole of what a challan proposal applies: the same coding a person makes by choosing TDS Payable on the line.
        The challan is tied only after the line has posted (`_tie_challan`), because a tie to an entry that is not there would be a claim
        the books do not support. No GST treatment: a tax deposit is not a supply."""
        if not txn.get("draft_account_id"):
            raise HTTPException(status_code=422, detail="The proposal names no ledger.")
        banking_service.set_account(db, firm_id, txn["id"], txn["draft_account_id"], derive_category=True)
        return txn["id"], None, False

    def _apply_instalment_draft(self, db, firm_id, txn, actor_auth_id=None) -> tuple[str, Optional[int], bool]:
        """A loan's instalment goes on the line as the split a person would type (POST-B-240): what repays the loan, and the interest. The parts are read again from the
        schedule. The question about tax on the interest is recorded the way a rule's is."""
        parts = loan_schedule_service.parts_of(db, firm_id, txn["client_id"], txn.get("draft_entity_id"))
        if len(parts) == 1:
            banking_service.set_account(db, firm_id, txn["id"], parts[0]["account_id"], derive_category=True)
        else:
            bank_split_service.replace(db, firm_id, txn["id"], parts, actor_id=actor_auth_id)       # the parts and their audit row name the sign-in id
        if txn.get("draft_flags_tds_decision"):
            (privileged_for(db).table("bank_transactions").update({"tds_decision_needed": True}).eq("id", txn["id"]).eq("firm_id", firm_id).execute())
        return txn["id"], None, False

    @staticmethod
    def _tie_a_loans_instalment(db, firm_id: str, txn: dict, applied: bool) -> None:
        """A line passed as a split may be a loan's instalment, whether the schedule proposed it or a person split it the same way. Any other line is not looked at."""
        if txn.get("has_splits") or (applied and txn.get("draft_source") == E.SOURCE_INSTALMENT):
            loan_schedule_service.tie_a_passed_line(db, firm_id, txn["client_id"], {**txn, "account_id": txn.get("account_id") or txn.get("draft_account_id")})

    def _tie_challan(self, db, firm_id: str, txn: dict, journal_entry_id: Optional[str], *,
                     actor_id: Optional[str], actor_auth_id: Optional[str]) -> Optional[str]:
        """After a line proposed from a challan has POSTED, tie the challan to the entry it posted (POST-A-272), through the challan's own
        door, which asks every question a hand-made tie asks (the entry is live and the client's, debits the account the section clears,
        and pays no other challan) and records who did it.

        Returns None when the challan is tied, else the sentence to show. A tie that cannot be made NEVER undoes the pass: the line is in
        the books and the CA's click did what it said; the challan stays untied, the firm-wide list of challans with no entry still names
        it, and the sentence says what to do (tie it from the Challans tab)."""
        challan_id = txn.get("draft_entity_id")
        if not (challan_id and journal_entry_id):
            return "The challan was not tied: no ledger entry came back from the posting. Tie it from the Challans tab."
        try:
            rows = (db.table("tds_challans").select("*").eq("id", challan_id).eq("firm_id", firm_id)
                    .eq("client_id", txn["client_id"]).limit(1).execute().data) or []
            if not rows:
                return "The challan was not tied: it is no longer in the register."
            who = {"id": actor_id, "auth_user_id": actor_auth_id, "email": None}
            challan_ledger.link_payment(db, firm_id=firm_id, client_id=txn["client_id"], challan=rows[0],
                                        journal_entry_id=journal_entry_id, actor=who)
            # Another open line of the same amount may hold a proposal naming this challan, which is now spoken for.
            try:
                self.mark_stale(db, firm_id, txn["client_id"])
            except Exception as e:
                from core.observability import capture_soft_failure
                capture_soft_failure(e, operation="bank_entries.tie_challan_mark_stale", firm_id=firm_id, transaction_id=str(txn.get("id")))
            return None
        except challan_ledger.LinkRefused as refused:
            return f"The line was passed, but the challan was not tied: {refused.sentence}"
        except Exception as e:
            from core.observability import capture_soft_failure
            capture_soft_failure(e, operation="bank_entries.tie_challan", firm_id=firm_id, transaction_id=str(txn.get("id")))
            return "The line was passed, but the challan could not be tied just now. Tie it from the Challans tab."

    def _trusted_rules(self, db, firm_id, client_id, refused: Optional[list] = None) -> dict:
        """The trusted rules whose person STILL answers for them (POST-A-339).

        A rule posts credited to the person who trusted it, so it posts only while that person is a live member who holds the
        Banking approval and access under the per-person grid and reaches the client (`trusted_rule_authority`). One verdict
        per person per call. A rule that fails is left out, which is what both `counts()` and `pass_ready` read, so the screen's
        "trusted pending" and the sweep agree and the lines stay READY for a person; `refused`, when given, is appended with the
        rule's id and the reason so the caller can say so."""
        rows = (privileged_for(db).table("bank_matching_rules").select("*")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("is_active", True).eq("is_trusted", True).execute().data or [])
        verdicts: dict = {}
        out: dict = {}
        kinds = self.account_types(db, firm_id, [r.get("suggested_account_id") for r in rows])
        for rule in rows:
            # A rule that books money out to an expense ledger and says nothing about GST does not pass its lines by itself
            # (POST-A-496): they stay READY for a person, who is asked.
            if bank_rules.rule_owes_a_gst_answer(rule, kinds.get(rule.get("suggested_account_id"))):
                if refused is not None:
                    refused.append({"rule_id": rule["id"], "code": bank_rules.GST_UNSTATED_CODE,
                                    "reason": bank_rules.GST_UNSTATED_SWEEP})
                continue
            who = rule.get("trusted_by")
            if who not in verdicts:
                verdicts[who] = trusted_rule_authority.verdict(db, firm_id, client_id, who)
            found = verdicts[who]
            if found.gap is None:
                # the AUTH id of the person, for the audit row (audit_log.actor_id takes it; the rule carries the internal one)
                out[rule["id"]] = {**rule, "trusted_by_auth_id": found.auth_user_id}
            elif refused is not None:
                refused.append({"rule_id": rule["id"], "code": found.gap.code, "reason": found.gap.sentence})
        return out

    def waiting_rule_ids(self, db, firm_id: str, client_id: str) -> dict:
        """{rule id: why it is not posting} for the active trusted rules that are NOT posting: the person who trusted them no longer
        answers for them, or (`bank_rules.GST_UNSTATED_CODE`) the rule does not say its GST. For the Rules screen to say so."""
        refused: list = []
        self._trusted_rules(db, firm_id, client_id, refused)
        return {r["rule_id"]: r["code"] for r in refused}

    def pass_ready(self, db, firm_id: str, client_id: str, *, limit: int = PASS_CHUNK,
                   only_trusted: bool = False, actor_id: Optional[str] = None,
                   actor_auth_id: Optional[str] = None, bank_account_id: Optional[str] = None,
                   txn_ids: Optional[list[str]] = None, batch_gst: Optional[dict] = None) -> dict:
        """One chunk of "Pass N ready".

        A PERSON's pass (no `only_trusted`) hands over `batch_gst`, their one GST answer for the lines of one kind in it
        (see `pass_entry`). A line it cannot pass for want of an answer is HELD, not posted: the row carries
        `GST_ANSWER_NEEDED` as its standing error (so no later chunk reads it again, no list of ids is sent back and forth, and
        the rest are not starved), it stays coded, and it is named in `gst_unanswered` on the LAST chunk (`remaining` 0) as
        `{id, category, money_in}` so the screen can ask once per kind of line. A pass that CARRIES an answer also takes the
        held lines among its `transaction_ids` and clears the hold when one posts. `with_gst` counts the lines passed with a
        non-zero rate.

        Only READY lines with no standing error are picked — a line whose last
        pass failed waits for a human or a redraft rather than failing again
        on every chunk. With only_trusted, only lines a trusted rule drafted
        AND nobody has answered since, each passed as that rule's trusted_by;
        the flag is read from the rule NOW, so un-trusting stops the sweep at
        once. Deliberately not atomic across lines: forty-nine good lines must
        not roll back for the fiftieth.
        """
        limit = max(1, min(int(limit), MAX_CHUNK))
        refused: list = []
        trusted = self._trusted_rules(db, firm_id, client_id, refused) if only_trusted else {}
        if only_trusted and not trusted:
            return {"passed": 0, "failed": 0, "skipped": 0, "remaining": 0, "results": [],
                    **({"rules_not_posting": refused} if refused else {})}
        person = batch_gst is not None and not only_trusted
        answered = batch_gst is not None and person and batch_gst.get("rate") is not None

        def make(count: bool = False, held: bool = False):
            q = self._base(db, firm_id, client_id, bank_account_id, count=count)
            # A held line a DRAFT coded (POST-A-496) is in NEEDS_YOU: a standing error on a line no person has coded puts it there,
            # and that is where it waits. A held line a person coded stays READY.
            q = (q.in_("entry_state", [E.READY, E.NEEDS_YOU]).eq("draft_error", GST_ANSWER_NEEDED) if held
                 else q.eq("entry_state", E.READY).is_("draft_error", "null"))
            if txn_ids:
                q = q.in_("id", list(txn_ids))
            if only_trusted:
                q = self._trusted_sweep(q, trusted)
            return q

        rows = make().order("transaction_date").order("id").limit(limit).execute().data or []
        if answered and txn_ids and len(rows) < limit:
            # The answer is the thing the held lines were waiting for.
            rows += make(held=True).order("transaction_date").order("id").limit(limit - len(rows)).execute().data or []
        results = []
        for t in rows:
            rule = trusted.get(t.get("draft_rule_id")) if only_trusted else None
            actor = rule.get("trusted_by") if rule else actor_id
            # The rule's person posts, and the audit row names them by their AUTH id (`audit_log.actor_id` takes it; `actor` is the
            # internal one). `_trusted_rules` already carries it, read from the same `users` row that proved they still answer for the rule.
            results.append(self.pass_entry(db, firm_id, t["id"], actor_id=actor,
                                           actor_auth_id=rule.get("trusted_by_auth_id") if rule else actor_auth_id,
                                           by_rule=rule, batch_gst=batch_gst if person else None))
        remaining = self._count(make) + (self._count(lambda count=False: make(count=count, held=True))
                                         if answered and txn_ids else 0)
        summary = {s: sum(1 for r in results if r["status"] == s)
                   for s in ("passed", "failed", "skipped")}
        with_gst = sum(1 for r in results if r["status"] == "passed" and (r.get("gst_rate_bps") or 0) > 0)
        unanswered: list = []
        if person and not answered and remaining == 0:
            # The last chunk names every line now held in this pass's scope, those held by an earlier pass included.
            held_rows = make(held=True).order("transaction_date").order("id").limit(HELD_LIST_MAX).execute().data or []
            # A drafted line has no category of its own until its draft is applied; the draft's is its kind (an expense, the one
            # kind a draft is held for).
            unanswered = [{"id": r["id"], "category": r.get("category") or r.get("draft_category") or (
                               None if E.coded_by_a_human(r) else bank_rules.EXPENSE),
                           "money_in": int(r.get("credit_paise") or 0) > 0} for r in held_rows]
        return {**summary, "remaining": remaining, "results": results,
                **({"gst_unanswered": unanswered} if unanswered else {}), "with_gst": with_gst,
                **({"rules_not_posting": refused} if refused else {})}


bank_entry_service = BankEntryService()
