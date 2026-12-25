"""
Banking domain service — the single entry point for every bank-transaction
mutation (Phase B.0 foundation).

Before B.0 the browser wrote bank statements, transaction mappings and even the
double-entry journal directly to Supabase. That violated CLAUDE.md ("zero
business logic in the frontend") and made the frontend a second source of
accounting truth. All of that logic now lives here, behind the API:

  • import_statement      — store an already-parsed statement + its lines
                            (file PARSING stays out of scope — that is Phase B.1)
  • set_account / ignore  — map a transaction to a GL account / mark ignored
  • post_transaction      — post to the ledger via the shared double-entry engine
                            (phase2_journal_service), respecting FY locks

Canonical bank_transactions model (verified against the live schema, migration
094): transaction_date, match_status (unmatched|matched|posted|ignored),
account_id, reconciled_journal_id. match_status is the single source of truth;
the legacy `reconciled` boolean is kept in sync for backward compatibility.

Integer paise throughout — never float. Every method is firm-scoped.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from services.phase2_journal_service import phase2_journal_service
from services.period_validation_service import period_validation_service
from services.timeline_service import timeline_service
from domain.banking.dedup import hash_rows
from domain.banking.account_category import category_for_account
from domain.banking.entry import kind_for
from domain.banking.posting_map import AUTO_COUNTER
from domain.banking import posting_map as pmap
from core.observability import capture_soft_failure
from core.authz import scope_query_to_clients
from core.db_paging import fetch_all_ordered
from core.db_provider import privileged_for

_logger = logging.getLogger("caflow.banking")

VALID_MATCH_STATUSES = frozenset({"unmatched", "matched", "posted", "ignored"})

# Batch size for chunked transaction inserts (large-statement safe).
_IMPORT_BATCH = 500


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _balance_before_own_movement(row: dict) -> int:
    """The balance a row's `balance_paise` implies BEFORE that row's own
    credit/debit was applied to it.

    `balance_paise` is the bank's own RUNNING balance — the figure printed on
    that line is already AFTER that line's own transaction. Confirmed against
    production (second-client walkthrough, Apex Trading Solutions, 2026-09):
    a statement's earliest row was a credit of exactly 14,254,324 paise with
    `balance_paise` also 14,254,324 (the two happened to be equal, because
    nothing preceded it), and the OPENING balance was stored as that same
    14,254,324 — the row's own credit, counted as if it had already been
    sitting in the account before the statement began. The true opening was
    ₹0, which is the only figure that makes the statement foot: opening +
    credits − debits − closing = 0. A second statement (Cosmos) showed the
    mirror case, a leading DEBIT, and backing it out foots to zero the same
    way.

    So the opening balance is never a row's raw `balance_paise` — it is that
    figure with the row's OWN movement undone. A row with no movement at all
    (BANK-29's balance marker — "Opening Balance", "B/F": zero on both legs by
    construction) is unaffected: subtracting and adding zero leaves it exactly
    as printed, which is what keeps that invariant intact.

    The CLOSING balance needs no equivalent treatment and none is applied here
    — the last row's `balance_paise` already reflects that row's own movement
    fully applied, which is what "closing" means.
    """
    credit = int(row.get("credit_paise") or 0)
    debit = int(row.get("debit_paise") or 0)
    return row["balance_paise"] - credit + debit


def _opening_closing_balance(rows: list[dict]) -> tuple[int, int]:
    """Return (opening_balance_paise, closing_balance_paise) derived from the
    rows' transaction_date order, not raw file position.

    R2.11: some bank exports list the most recent transaction FIRST
    (newest-first/descending), which previously inverted opening/closing —
    row[0]'s balance (actually the closing balance) was stored as "opening"
    and vice versa.

    Adversarial-review fix (R2.11 fix phase): the original version compared
    only rows[0] vs rows[-1], which a single out-of-place row (or a file whose
    first/last row coincidentally share one date while OTHER rows in between
    span different dates) could fool into either the wrong direction or a
    false "single-day" classification — silently discarding the true min/max
    date's balance. This version finds the TRUE earliest/latest date across
    every row (matching how _import_core derives statement_from/statement_to
    via a full sort), decides the file's overall direction by a majority vote
    across every adjacent pair (robust to a handful of out-of-order rows,
    unlike a bare two-endpoint compare), and picks the correct occurrence of
    the extreme date accordingly — the FIRST file-order occurrence of the
    earliest date and the LAST file-order occurrence of the latest date if
    the file is ascending overall, or the reverse if descending. A genuinely
    single-day statement (every row shares one date) has no cross-date signal
    at all and falls back to file order — a residual limitation of date-only
    (no timestamp) granularity. An exact ascending/descending tie (e.g. only
    two rows total) defaults to ascending, the more common convention.

    Every "opening" value returned below is the EARLIEST row's own
    `_balance_before_own_movement` — see that function's docstring for why the
    raw `balance_paise` is the wrong figure whenever the earliest row is a real
    transaction rather than a printed balance marker. "Closing" is always the
    latest row's raw `balance_paise`, unchanged.
    """
    if not rows:
        return 0, 0
    if len(rows) == 1:
        return _balance_before_own_movement(rows[0]), rows[0]["balance_paise"]

    dates = [r["transaction_date"] for r in rows]
    min_date, max_date = min(dates), max(dates)
    if min_date == max_date:
        return _balance_before_own_movement(rows[0]), rows[-1]["balance_paise"]

    ascending_votes = sum(1 for a, b in zip(dates, dates[1:], strict=False) if a <= b)
    descending_votes = sum(1 for a, b in zip(dates, dates[1:], strict=False) if a >= b)
    is_descending = descending_votes > ascending_votes

    first_at_min = next(r for r in rows if r["transaction_date"] == min_date)
    last_at_min = next(r for r in reversed(rows) if r["transaction_date"] == min_date)
    first_at_max = next(r for r in rows if r["transaction_date"] == max_date)
    last_at_max = next(r for r in reversed(rows) if r["transaction_date"] == max_date)

    if is_descending:
        return _balance_before_own_movement(last_at_min), first_at_max["balance_paise"]
    return _balance_before_own_movement(first_at_min), last_at_max["balance_paise"]


# ── The one unit the bank path can post in ───────────────────────────────────

def assert_bank_account_is_inr(db, firm_id: str, bank_account_id: Optional[str],
                               *, client_id: Optional[str] = None) -> None:
    """Refuse a statement on a bank account whose currency is not INR.

    WHY THIS IS A REFUSAL AND NOT A CONVERSION
        bank_posting_service.post() calls _create_journal with no txn_currency
        and no exchange_rate, so the kernel takes its defaults — INR at rate 1.
        A USD statement line reading 1,000.00 is normalised to 100000 paise and
        booked as one thousand RUPEES against the bank ledger. Nothing warns:
        the entry balances, the register foots, and the only symptom is a bank
        balance that is wrong by the exchange rate.

        Creating the account was already gated (routers/banking.py::
        _guard_foreign_bank_currency asks the multi-currency policy), which is
        what made this reachable: a firm with multi-currency active can hold a
        USD account legitimately, and nothing then stopped a statement from
        being loaded onto it and posted in the wrong unit.

    WHAT IS NOT FIXED HERE
        Teaching the ordinary post path FX. `match_and_settle_multi` already
        carries currency and exchange_rate through to create_receipt_core /
        create_payment_core, so the multi-allocation route is FX-capable and
        `post()`/`_plan()` are the ones behind — but catching them up needs a
        rate per statement line, a decision on where the FX gain or loss leg
        lands, and the balance assertion in _create_journal is exactly what an
        unbalanced FX leg breaks. That is the larger BANK-03; this closes the
        door in the meantime rather than leaving a wrong number behind it.

    A statement with no linked bank account has no currency to read, and INR is
    the column default, so there is nothing to refuse.
    """
    if not bank_account_id:
        return
    q = (privileged_for(db).table("bank_accounts").select("id, currency, bank_name")
         .eq("id", bank_account_id).eq("firm_id", firm_id))
    if client_id:
        q = q.eq("client_id", client_id)
    row = (q.limit(1).execute().data or [None])[0]
    if not row:
        return          # ownership is the caller's check, not this one
    currency = (row.get("currency") or "INR").upper()
    if currency == "INR":
        return
    raise HTTPException(
        status_code=422,
        detail=(f"{row.get('bank_name') or 'This bank account'} is held in {currency}, and "
                "bank statements can only be posted in INR today — every line would be "
                "booked to the ledger as rupees at the figure printed on the statement. "
                "Record its transactions one at a time under Accounts, on this account's "
                "\"Record a transaction\", which takes the currency amount and the day's rate."))


class BankingService:
    """All bank-transaction mutations. db is the Supabase client (caller-supplied)."""

    # ── Statement import (B.1: dedup + chunked insert + file metadata) ────────
    def import_statement(
        self, db, firm_id: str, client_id: str, bank_name: str,
        account_number: Optional[str], rows: list[dict],
        bank_account_id: Optional[str] = None, actor_id: Optional[str] = None,
    ) -> dict:
        """Backward-compatible entry: store already-normalised dict rows
        (transaction_date / description / reference_no / *_paise). Deduplicates and
        chunk-inserts via the shared core."""
        norm = [{
            "transaction_date": str(r["transaction_date"])[:10],
            "description": r.get("description", ""),
            "reference_no": r.get("reference_no"),
            "debit_paise": int(r.get("debit_paise", 0) or 0),
            "credit_paise": int(r.get("credit_paise", 0) or 0),
            "balance_paise": int(r.get("balance_paise", 0) or 0),
        } for r in rows]
        return self._import_core(db, firm_id, client_id, bank_name, account_number,
                                 norm, bank_account_id, actor_id, file_meta=None)

    def import_normalized(
        self, db, firm_id: str, client_id: str, bank_name: str,
        account_number: Optional[str], txns: list, bank_account_id: Optional[str] = None,
        actor_id: Optional[str] = None, file_meta: Optional[dict] = None,
        totals_acknowledgement: Optional[dict] = None,
    ) -> dict:
        """Store NormalizedTxn rows produced by the server-side normalizer (B.1).

        `totals_acknowledgement`, when given, is why this statement was imported
        although its own printed totals disagreed with the lines read from it —
        `{reason, debit_difference_paise, credit_difference_paise, by}`, where
        `by` is the INTERNAL public.users.id. It is stored on the statement row
        (migration 354), never inferred: the router only builds it when the
        check actually failed and the CA actually wrote something.
        """
        norm = [{
            "transaction_date": t.transaction_date, "description": t.description,
            "reference_no": t.reference_no, "debit_paise": t.debit_paise,
            "credit_paise": t.credit_paise, "balance_paise": t.balance_paise,
            # Carried through so _import_core can drop it AFTER the header
            # arithmetic has used its balance — see NormalizedTxn.is_balance_marker.
            "is_balance_marker": bool(getattr(t, "is_balance_marker", False)),
        } for t in txns]
        return self._import_core(db, firm_id, client_id, bank_name, account_number,
                                 norm, bank_account_id, actor_id, file_meta=file_meta,
                                 totals_acknowledgement=totals_acknowledgement)

    def _existing_hashes(self, db, firm_id: str, client_id: str, hashes: list[str]) -> set:
        """Hashes already stored for this client (chunked IN lookup)."""
        found: set = set()
        for i in range(0, len(hashes), 200):
            res = (privileged_for(db).table("bank_transactions").select("import_hash")
                   .eq("firm_id", firm_id).eq("client_id", client_id)
                   .in_("import_hash", hashes[i:i + 200]).execute())
            for row in (res.data or []):
                if row.get("import_hash"):
                    found.add(row["import_hash"])
        return found

    def _import_core(self, db, firm_id, client_id, bank_name, account_number,
                     norm: list[dict], bank_account_id, actor_id, file_meta,
                     totals_acknowledgement: Optional[dict] = None) -> dict:
        if not norm:
            raise HTTPException(status_code=400, detail="No transactions provided.")

        # task #228 audit finding: bank_account_id is caller-supplied and was
        # written onto the new bank_statements row with no check that it
        # belongs to THIS firm+client — a foreign bank_account_id silently
        # linked another tenant's bank account (and, downstream, its GL
        # account via bank_posting_service._resolve_bank) to this import.
        # Mirrors bank_reconciliation_service._validate_bank_account, the
        # established pattern for this exact lookup elsewhere in this subsystem.
        if bank_account_id:
            _owned = (privileged_for(db).table("bank_accounts").select("id")
                      .eq("id", bank_account_id).eq("firm_id", firm_id).eq("client_id", client_id)
                      .limit(1).execute().data or [])
            if not _owned:
                raise HTTPException(status_code=422, detail="Bank account is not part of this client's books.")
            # And in a unit this path can actually post. Asked here, before a
            # single row is written, because the alternative is a queue of
            # lines that will each be refused at Pass.
            assert_bank_account_is_inr(db, firm_id, bank_account_id, client_id=client_id)

        # 1) fingerprint every row. EVERY row is kept — see domain/banking/dedup.
        #
        #    This used to drop within-file repeats and keep the first, which
        #    silently merged two genuinely identical transactions: with no
        #    balance column every row's balance is 0, so two ₹5,000 ATM
        #    withdrawals on one day hashed the same and one of them vanished.
        #    Nothing said so — the CA saw it in `duplicates_skipped`, which
        #    means "already imported", a different statement about a different
        #    row.
        #
        #    It also made the import DISAGREE WITH ITS OWN VERIFICATION: the
        #    router runs statement_check over the parsed rows before anything is
        #    written (routers/banking.py), so the arithmetic that decides
        #    whether the file adds up ran on twenty rows and nineteen were
        #    stored. Keeping them both is what makes the checked set and the
        #    stored set the same rows.
        hashes, repeated_in_file = hash_rows(client_id, bank_account_id, norm)
        deduped = [{**r, "import_hash": h} for r, h in zip(norm, hashes, strict=False)]

        total_rows = len(norm)
        # 2) drop rows already stored for this client (idempotent re-import).
        #    THIS is what the hash is for, and it is unaffected: the same file
        #    uploaded twice produces the same fields in the same order, so the
        #    same occurrence counts and the same hashes.
        existing = self._existing_hashes(db, firm_id, client_id, [r["import_hash"] for r in deduped])
        new_rows = [r for r in deduped if r["import_hash"] not in existing]
        duplicates = total_rows - len(new_rows)

        if not new_rows:
            return {"statement_id": None, "imported": 0,
                    "duplicates_skipped": duplicates, "total_rows": total_rows,
                    "repeated_in_file": repeated_in_file}

        # 3) statement header (summary over the rows actually stored).
        #
        # THE HEADER IS COMPUTED BEFORE THE BALANCE MARKERS ARE DROPPED, and the
        # order is the whole point (BANK-29). A row that carries a balance and
        # no movement — "Opening Balance", "B/F" — is not a transaction and must
        # not be stored as one; but on a statement that prints such a row, that
        # row IS the opening balance, and `_opening_closing_balance` reads it
        # from the earliest row's `balance_paise`. Dropping it first would move
        # the stored opening forward by the first real transaction's movement.
        # It contributes zero to both totals, so the sums below are unaffected
        # either way.
        dates = sorted(r["transaction_date"] for r in new_rows)
        opening_paise, closing_paise = _opening_closing_balance(new_rows)
        stmt_payload = {
            "firm_id": firm_id, "client_id": client_id, "bank_name": bank_name,
            "account_number": account_number,
            "statement_from": dates[0], "statement_to": dates[-1],
            "opening_balance_paise": opening_paise,
            "closing_balance_paise": closing_paise,
            "total_debits_paise": sum(r["debit_paise"] for r in new_rows),
            "total_credits_paise": sum(r["credit_paise"] for r in new_rows),
        }
        # NOW drop them. Everything above has had what it needed from them; from
        # here on `new_rows` is the set of real transactions, so row_count,
        # imported_count, the insert and the timeline entry all agree with each
        # other and with what the CA will see in the entries list.
        markers = sum(1 for r in new_rows if r.get("is_balance_marker"))
        new_rows = [r for r in new_rows if not r.get("is_balance_marker")]

        # A marker is never stored as a bank_transaction (see above), so its
        # hash can never appear in `existing` and it reads as "new" on every
        # re-import — including one where every REAL row in the file already
        # exists. Without this check that left `new_rows` non-empty at the
        # first guard (it still held the marker) and fell all the way through
        # to the insert below with nothing left to store: a bank_statements
        # header got created anyway, one day wide (the marker's own date),
        # 0 debits, 0 credits, row_count 0 — a stray entry in the statements
        # list for an import that added nothing.
        if not new_rows:
            return {"statement_id": None, "imported": 0,
                    "duplicates_skipped": duplicates, "total_rows": total_rows,
                    "repeated_in_file": repeated_in_file,
                    "balance_rows_skipped": markers}

        stmt_payload.update({
            "row_count": len(new_rows), "import_status": "pending",
            "imported_count": len(new_rows), "duplicate_count": duplicates,
        })
        if bank_account_id:
            stmt_payload["bank_account_id"] = bank_account_id
        if file_meta:
            for k in ("file_name", "file_size_bytes", "source_format", "file_hash"):
                if file_meta.get(k) is not None:
                    stmt_payload[k] = file_meta[k]
        if totals_acknowledgement:
            # Migration 354. The reason and the two differences it excused go in
            # together — a DB CHECK enforces that pairing, so a partial write
            # fails the import rather than storing a reason nobody can judge.
            stmt_payload["totals_mismatch_reason"] = totals_acknowledgement["reason"]
            stmt_payload["totals_mismatch_debit_difference_paise"] = \
                totals_acknowledgement["debit_difference_paise"]
            stmt_payload["totals_mismatch_credit_difference_paise"] = \
                totals_acknowledgement["credit_difference_paise"]
            stmt_payload["totals_mismatch_acknowledged_by"] = totals_acknowledgement.get("by")
            stmt_payload["totals_mismatch_acknowledged_at"] = _now()

        stmt = privileged_for(db).table("bank_statements").insert(stmt_payload).execute().data
        if not stmt:
            raise HTTPException(status_code=500, detail="Failed to create bank statement.")
        statement_id = stmt[0]["id"]

        # 4) chunked transaction insert (large-statement safe). upsert +
        # ignore_duplicates makes the (client_id, import_hash) unique index
        # (migration 224) a graceful backstop: a concurrent re-import that slips
        # a duplicate past _existing_hashes above is silently ignored here rather
        # than raising. Rows are already deduped, so in the normal path this is a
        # plain insert (no conflicts).
        for i in range(0, len(new_rows), _IMPORT_BATCH):
            privileged_for(db).table("bank_transactions").upsert([{
                "statement_id": statement_id, "firm_id": firm_id, "client_id": client_id,
                "transaction_date": r["transaction_date"], "description": r["description"],
                "debit_paise": r["debit_paise"], "credit_paise": r["credit_paise"],
                "balance_paise": r["balance_paise"], "reference_no": r["reference_no"],
                "import_hash": r["import_hash"], "match_status": "unmatched",
            } for r in new_rows[i:i + _IMPORT_BATCH]],
                on_conflict="client_id,import_hash", ignore_duplicates=True).execute()

        timeline_service.log(
            client_id, "accounting", "Bank Statement Imported",
            f"{len(new_rows)} transactions imported from {bank_name}"
            + (f" ({duplicates} duplicate(s) skipped)" if duplicates else ""),
            "info", firm_id=firm_id, entity_type="bank_statement",
            entity_id=statement_id, actor_id=actor_id,
        )
        if totals_acknowledgement:
            # Its own timeline entry, at "warning", because it is a different
            # event from an import: somebody overrode the check that decides
            # whether the file was read completely. A partner scanning the
            # client's timeline should not have to open the statement row to
            # find that out.
            timeline_service.log(
                client_id, "accounting", "Statement totals overridden",
                f"The statement's own totals did not agree with the lines read "
                f"from it, and it was imported anyway: "
                f"{totals_acknowledgement['reason']}",
                "warning", firm_id=firm_id, entity_type="bank_statement",
                entity_id=statement_id, actor_id=actor_id,
            )
        try:
            from services.audit_service import log_event
            log_event(firm_id, "bank_statement", statement_id, "create", actor_id=actor_id,
                      new_data={"imported": len(new_rows), "duplicates_skipped": duplicates,
                                "repeated_in_file": repeated_in_file,
                                "balance_rows_skipped": markers,
                                "totals_mismatch_acknowledged": bool(totals_acknowledgement)},
                      metadata={"source": "bank_feed_import",
                                "file_name": (file_meta or {}).get("file_name"),
                                "totals_acknowledgement": totals_acknowledgement})
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_import.audit_log", firm_id=firm_id, client_id=client_id)
        return {"statement_id": statement_id, "imported": len(new_rows),
                "duplicates_skipped": duplicates, "total_rows": total_rows,
                # How many rows in THIS file repeated an earlier row of the same
                # file exactly. All of them are stored — two identical
                # transactions are ordinary — but a CA is entitled to know the
                # statement said the same thing twice, because the other
                # explanation is that the file itself is doubled.
                "repeated_in_file": repeated_in_file,
                # And how many carried a balance and no movement. Reported for
                # the same reason: `imported` is now smaller than `total_rows`
                # by an amount nothing else explains, and a number a CA can
                # judge beats a silence they have to investigate.
                "balance_rows_skipped": markers}

    # ── Account mapping ───────────────────────────────────────────────────────
    def _scoped_account(self, db, firm_id: str, client_id: str, account_id: str) -> dict:
        """The chart_of_accounts row, proved to belong here before anything uses it.

        The id arrives from the browser. Reading it back by id alone is the
        unscoped-read-by-id pattern task #227/#228 fixed in the AR/AP and
        bank-posting paths, and bank_split_service._validate_accounts guards for
        the split path — this is the same check for the single-account path,
        which had none: set_account wrote whatever id it was handed.
        """
        rows = (db.table("chart_of_accounts")
                .select("id, account_code, account_name, account_type, "
                        "account_subtype, system_account_key, is_active, client_id")
                .eq("id", account_id).eq("firm_id", firm_id).limit(1).execute().data) or []
        if not rows:
            raise HTTPException(status_code=422,
                                detail="Selected account does not belong to this firm.")
        account = rows[0]
        if account.get("is_active") is False:
            raise HTTPException(status_code=422,
                                detail="That account is archived and cannot be posted to.")
        if account.get("client_id") not in (None, client_id):
            raise HTTPException(status_code=422,
                                detail="That account belongs to a different client.")
        return account

    @staticmethod
    def _is_bank_ledger(db, firm_id: str, client_id: str, coa_account_id: str) -> Optional[bool]:
        """Whether this chart row IS one of the client's bank accounts' ledgers.

        None, not False, when the question could not be asked — the derivation
        then falls back to the name test it has always used, rather than
        asserting the account is not a bank ledger on the strength of a failed
        read.
        """
        try:
            rows = (privileged_for(db).table("bank_accounts").select("id, coa_account_id")
                    .eq("firm_id", firm_id).eq("client_id", client_id)
                    .eq("coa_account_id", coa_account_id).limit(1).execute().data) or []
        except Exception:  # noqa: BLE001
            _logger.warning("could not check whether %s is a bank ledger", coa_account_id)
            return None
        return bool(rows)

    def _confirmed_category(self, db, firm_id: str, txn: dict, account: dict) -> str:
        """The category implied by the account the CA picked (account-first coding).

        The derivation itself is pure — domain/banking/account_category. What
        needs the database is its ONE guarantee: an AUTO_COUNTER category
        (Customer/Vendor/GST Payment) makes the posting engine re-resolve the
        counter account from a control key and ignore account_id, so it may only
        be stored when that key resolves back to this very account. On a chart
        where it does not — a live client carries an unused "Accounts Receivable"
        keyed 'ar' beside the "Trade Receivables" everything posts to — storing it
        would send the money to an account the CA did not choose. There the
        fallback is used instead, which is an EXPLICIT_COUNTER category and posts
        to exactly what was picked.
        """
        derived = category_for_account(
            account, is_credit=int(txn.get("credit_paise") or 0) > 0,
            # BANK-21. The FACT, not the name test: is this chart row the
            # linked ledger of one of the client's own bank accounts? A credit
            # card's and an overdraft's ledgers are LIABILITIES, which the name
            # test refuses by construction, so paying the company card out of
            # the current account was coded "Other" and posted as an expense
            # against a liability ledger instead of a Contra.
            is_bank_ledger=self._is_bank_ledger(db, firm_id, txn["client_id"],
                                                account["id"]))
        if not derived.needs_confirmation:
            return derived.category
        try:
            resolved = phase2_journal_service._find_account(
                db, firm_id, txn["client_id"],
                AUTO_COUNTER[derived.category][1], system_key=derived.auto_counter_key)
        except Exception:
            # _find_account raises when the control account is missing entirely.
            # That is not a reason to refuse the coding — the fallback posts to
            # the chosen account and needs no control account at all.
            return derived.fallback
        return derived.category if resolved == account["id"] else derived.fallback

    def set_account(self, db, firm_id: str, txn_id: str, account_id: str,
                    derive_category: bool = False) -> dict:
        """Map a transaction to a GL account, optionally deriving its category.

        `derive_category` is what makes the screen's ledger-first picker one
        field instead of two: the caller is saying "this account IS the answer",
        so the category follows from it rather than being asked for first. It is
        opt-in because the older callers (a rule proposing both, a bulk category
        followed by an account) mean the opposite — there the category is the
        deliberate one and must not be overwritten.
        """
        txn = self._get_txn(db, firm_id, txn_id)
        if txn["match_status"] == "posted":
            raise HTTPException(status_code=409, detail="Transaction already posted to the ledger.")
        account = self._scoped_account(db, firm_id, txn["client_id"], account_id)
        update = {"account_id": account_id, "match_status": "matched", "updated_at": _now()}
        if derive_category:
            # The same guard categorize()/match()/unmatch() carry: a DRAFT
            # journal was built from the category as it stood, and changing it
            # underneath silently changes what settle_on_post will act on.
            if txn.get("posted_journal_id"):
                raise HTTPException(
                    status_code=409,
                    detail=("A journal has already been created for this transaction — its "
                            "category cannot be changed until that draft is approved."))
            update["category"] = self._confirmed_category(db, firm_id, txn, account)
        privileged_for(db).table("bank_transactions").update(update).eq("id", txn_id).eq("firm_id", firm_id).execute()
        category = update.get("category", txn.get("category"))
        # gst_allowed comes back WITH the row so the screen can patch that one
        # line instead of refetching the page. Picking a ledger is exactly what
        # flips the GST cell from "pick a ledger" to a usable rate, so a caller
        # that updated in place without it would leave the cell contradicting
        # the row beside it — and the reason the queue reloaded after every
        # pick was that there was nothing else to keep the two in step.
        row_after = {**txn, "category": category}
        return {"id": txn_id, "match_status": "matched", "account_id": account_id,
                "category": category,
                # Receipt / Payment / Contra is DERIVED from the category this
                # write may just have changed — picking a bank or cash ledger
                # derives Transfer, which makes the line a Contra. A caller
                # patching the row in place from this response cannot compute
                # that for itself (the rule is entry.kind_for, and the frontend
                # holds no business logic), so a response that omitted it left
                # the screen showing the PREVIOUS pick's kind beside the new
                # account: "Contra · Prepaid Expenses". Everything this write
                # changes comes back with it.
                "kind": kind_for(row_after),
                "gst_allowed": pmap.gst_split_allowed(
                    category,
                    settles_document=pmap.settles_document(
                        category, txn.get("matched_entity_type"), txn.get("matched_entity_id")),
                    is_split=bool(txn.get("is_split")))}

    def ignore(self, db, firm_id: str, txn_id: str) -> dict:
        txn = self._get_txn(db, firm_id, txn_id)
        if txn["match_status"] == "posted":
            raise HTTPException(status_code=409, detail="Cannot ignore a posted transaction.")
        # task #228 audit finding: bank_posting_service.post() creates a DRAFT
        # journal and deliberately leaves match_status alone until a human
        # approves it (settle_on_post checks ONLY match_status == "posted"
        # before settling). Without this guard, ignoring a transaction that
        # already has a pending draft doesn't stop that draft from later being
        # approved and fully settled — "ignored" would be silently overridden,
        # the opposite of what the CA asked for. Mirrors bank_matching_service's
        # identical categorize/match/unmatch guards.
        if txn.get("posted_journal_id"):
            raise HTTPException(status_code=409,
                detail="A journal has already been created for this transaction — it cannot be ignored until that draft is approved.")
        privileged_for(db).table("bank_transactions").update({
            "match_status": "ignored", "updated_at": _now(),
        }).eq("id", txn_id).eq("firm_id", firm_id).execute()
        return {"id": txn_id, "match_status": "ignored"}

    def unignore(self, db, firm_id: str, txn_id: str) -> dict:
        """Bring an ignored transaction back into the work queue.

        Ignoring was previously one-way: there was no endpoint to undo it and no
        view that listed ignored rows, so a mis-click permanently hid a real
        statement line from the queue — and from reconciliation, which only ever
        sees what got posted.

        Restores the status the row would have had: 'matched' if a link survived
        the ignore, otherwise 'unmatched'. Never touches a posted row.
        """
        txn = self._get_txn(db, firm_id, txn_id)
        if txn["match_status"] != "ignored":
            raise HTTPException(status_code=409, detail="Transaction is not ignored.")
        restored = "matched" if txn.get("matched_entity_id") else "unmatched"
        privileged_for(db).table("bank_transactions").update({
            "match_status": restored, "updated_at": _now(),
        }).eq("id", txn_id).eq("firm_id", firm_id).execute()
        return {"id": txn_id, "match_status": restored}

    # ── Posting to the ledger ─────────────────────────────────────────────────
    def post_transaction(
        self, db, firm_id: str, txn_id: str, account_id: str,
        bank_coa_account_id: str, actor_id: Optional[str] = None,
    ) -> dict:
        """Post a bank transaction to the ledger via the shared double-entry engine.
        Refuses to post into a locked financial year. Records the journal link on
        the transaction and advances match_status to 'posted'."""
        txn = self._get_txn(db, firm_id, txn_id)
        if txn["match_status"] == "posted":
            raise HTTPException(status_code=409, detail="Transaction already posted.")
        client_id = txn["client_id"]

        # FY lock (Companies Act §128 / firm policy) — never post into a closed period.
        period_validation_service.validate_posting_date(firm_id, str(txn["transaction_date"])[:10])

        journal_entry_id = phase2_journal_service.journal_for_bank_transaction(
            db, firm_id, client_id, txn, account_id, bank_coa_account_id,
            # Deliberately nobody: nothing calls this method, it hands `actor_id` only to the timeline log, and nothing says which id a
            # caller would give it, so it does not guess at a foreign-keyed poster column (POST-A-376;
            # tests/test_every_caller_of_a_posting_helper_names_the_person.py).
            created_by=None,
        )

        # Posting records the journal link only; reconciliation (B.4) is a separate
        # human step that owns the `reconciled` / `reconciled_at` columns.
        privileged_for(db).table("bank_transactions").update({
            "account_id": account_id,
            "match_status": "posted",
            "posted_journal_id": journal_entry_id,
            "updated_at": _now(),
        }).eq("id", txn_id).eq("firm_id", firm_id).execute()

        timeline_service.log(
            client_id, "accounting", "Bank Transaction Posted",
            f"Posted to ledger: {txn.get('description', '')}", "success",
            firm_id=firm_id, entity_type="bank_transaction", entity_id=txn_id,
            # Nobody, for the reason the journal names nobody above: nothing calls this method, so nothing says which of a member's two ids
            # `actor_id` would be, and the timeline's actor is the sign-in id (POST-A-377).
            actor_id=None,
        )
        return {"id": txn_id, "match_status": "posted", "journal_entry_id": journal_entry_id}

    # ── Reads ─────────────────────────────────────────────────────────────────
    def list_statements(self, db, firm_id: str, client_id: Optional[str] = None,
                        allowed_client_ids: Optional[set] = None) -> list:
        """`allowed_client_ids` is the caller's own clients when no single client is named (`core.authz.effective_client_ids`;
        None is every client): it narrows the statement itself, so only the caller's book is read. Every page of it (POST-A-889): the
        database answers at most a thousand rows to one request and does not say it stopped."""
        def query():
            q = privileged_for(db).table("bank_statements").select("*").eq("firm_id", firm_id)
            return q.eq("client_id", client_id) if client_id else scope_query_to_clients(q, allowed_client_ids)
        return fetch_all_ordered(query, [("created_at", True)], label="banking.statements")

    def list_transactions(
        self, db, firm_id: str, statement_id: Optional[str] = None,
        client_id: Optional[str] = None, match_status: Optional[str] = None,
        date_from: Optional[str] = None, date_to: Optional[str] = None,
        min_amount_paise: Optional[int] = None, max_amount_paise: Optional[int] = None,
        allowed_client_ids: Optional[set] = None,
    ) -> list:
        """The lines asked for, by date, every one of them (POST-A-889). Read once, the list stopped at the database's thousand rows with
        nothing said: a year's statement of an active account showed its first thousand lines, and the robot CA's check that the bank
        holds every line found the later ones missing every night."""
        def query():
            q = privileged_for(db).table("bank_transactions").select("*").eq("firm_id", firm_id)
            if statement_id:
                q = q.eq("statement_id", statement_id)
            if client_id:
                q = q.eq("client_id", client_id)
            else:
                q = scope_query_to_clients(q, allowed_client_ids)
            if match_status:
                q = q.eq("match_status", match_status)
            if date_from:
                q = q.gte("transaction_date", date_from[:10])
            if date_to:
                q = q.lte("transaction_date", date_to[:10])
            return q
        rows = fetch_all_ordered(query, ["transaction_date"], label="banking.transactions")
        # Amount filter on the transaction magnitude (max of debit/credit).
        if min_amount_paise is not None or max_amount_paise is not None:
            lo = min_amount_paise if min_amount_paise is not None else 0
            hi = max_amount_paise if max_amount_paise is not None else None
            def amt(r):
                return max(int(r.get("debit_paise") or 0), int(r.get("credit_paise") or 0))
            rows = [r for r in rows if amt(r) >= lo and (hi is None or amt(r) <= hi)]
        return rows

    # ── internal ──────────────────────────────────────────────────────────────
    def _get_txn(self, db, firm_id: str, txn_id: str) -> dict:
        res = (privileged_for(db).table("bank_transactions").select("*")
               .eq("id", txn_id).eq("firm_id", firm_id).maybe_single().execute())
        if not res.data:
            raise HTTPException(status_code=404, detail="Bank transaction not found.")
        return res.data


# Module-level singleton (mirrors phase2_journal_service)
banking_service = BankingService()
