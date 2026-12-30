"""
Bank posting service (Banking B.3) — Match → Journal → Settlement.

Turns a categorized/matched bank transaction into a balanced journal entry via
the shared double-entry engine (phase2_journal_service), then settles the linked
sales invoice / purchase bill. NEVER auto-posts: the caller (an explicit user
action) drives this; the FY lock is enforced; and a transaction can post exactly
once (posted_journal_id guard). All integer paise.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException


from domain.day_text import day_text
from services.phase2_journal_service import phase2_journal_service
from services.period_validation_service import period_validation_service
from services import bank_tie_service
from services import period_lock_service
from services.timeline_service import timeline_service
from domain.banking import parse_narration
from domain.banking import posting_map as pmap
from domain.banking import settle_abroad
from domain.accounting import foreign_documents as _foreign
from domain.accounting.centre_legs import on_the_ledger
from domain.banking.charge_gst import split_inclusive_charge, build_inclusive_lines
from domain.banking.memo import narrates, voucher_narration
from domain.banking.tie import is_already_in_the_books
from domain.banking.splits import build_split_lines, carries_gst, SplitError
from services.bank_split_service import bank_split_service
from services import loan_schedule_service
from services.bank_transfer_service import bank_transfer_service
from services.bank_reconciliation_service import bank_reconciliation_service
from services.banking_service import assert_bank_account_is_inr
from core.exceptions import refusal_sentence
from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from services.document_header_writer import update_header
from core.db_provider import privileged_for
from domain.money_sentence import amount_text

_logger = logging.getLogger("caflow.bank_posting")

#: What a line linked to money already in the books is linked to, in a sentence.
_BOOKED_AS = {"receipt": "a receipt", "purchase_payment": "a payment", "journal_entry": "a journal entry"}
_VALID_CATEGORIES = set(pmap.AUTO_COUNTER) | set(pmap.EXPLICIT_COUNTER) | {pmap.TRANSFER}


def _matched_words(count: int, billed_as: str, settled_as: str, number) -> str:
    """`Matched to 2 bills by payment VPMT-2526-0206`: the line on the client's timeline for a bank line that settled several documents."""
    what = "invoice" if billed_as == "sales_invoice" else "bill"
    by = "receipt" if settled_as == "receipt" else "payment"
    return f"Matched to {count} {what}{'' if count == 1 else 's'} by {by} {number or ''}".strip()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _amount(txn: dict) -> tuple[int, bool]:
    debit = int(txn.get("debit_paise") or 0)
    credit = int(txn.get("credit_paise") or 0)
    return max(debit, credit), credit > 0


class BankPostingService:

    def _get_txn(self, db, firm_id: str, txn_id: str) -> dict:
        res = (privileged_for(db).table("bank_transactions").select("*")
               .eq("id", txn_id).eq("firm_id", firm_id).maybe_single().execute())
        if not res.data:
            raise HTTPException(status_code=404, detail="Bank transaction not found.")
        return res.data

    def _account_name(self, db, firm_id: str, account_id: str) -> str:
        try:
            r = (db.table("chart_of_accounts").select("account_name")
                 .eq("id", account_id).eq("firm_id", firm_id).single().execute())
            return (r.data or {}).get("account_name", account_id)
        except Exception:
            return account_id

    def _validate_account(self, db, firm_id: str, account_id: str) -> str:
        r = (db.table("chart_of_accounts").select("id")
             .eq("id", account_id).eq("firm_id", firm_id).limit(1).execute())
        if not r.data:
            raise HTTPException(status_code=422, detail="Selected account not found for this firm.")
        return account_id

    def _assert_postable_currency(self, db, firm_id: str, txn: dict) -> None:
        """Refuse to post a line off a non-INR bank account. See
        banking_service.assert_bank_account_is_inr for the whole reasoning.

        Deliberately NOT folded into _resolve_bank, which reads the same
        bank_accounts row: that read sits inside a try/except, so a refusal
        raised there would be caught and reported as a resolution failure. Since
        BANK-22 that means the post is REFUSED either way rather than landing on
        the firm's generic ledger — but with the wrong sentence, naming a
        missing link where the truth is a foreign currency. A guard has to be
        somewhere nothing catches it.
        """
        stmt_id = txn.get("statement_id")
        if not stmt_id:
            return
        stmt = (privileged_for(db).table("bank_statements").select("bank_account_id")
                .eq("id", stmt_id).eq("firm_id", firm_id)
                .eq("client_id", txn["client_id"])
                .limit(1).execute().data or [None])[0] or {}
        assert_bank_account_is_inr(db, firm_id, stmt.get("bank_account_id"),
                                   client_id=txn["client_id"])

    def _assert_matched_document_is_in_rupees(self, db, firm_id: str, txn: dict) -> None:
        """Refuse to post a line that settles a document billed in a foreign currency (POST-A-579).

        A bank line is in rupees. Settled one-to-one against an invoice or a bill billed in a foreign currency it moves the rupees paid
        and never the foreign amount, so the document reads settled in rupees with its foreign amount outstanding and no exchange
        difference recorded. The queue's multi-document settlement (`match_and_settle_multi`) asks how much of the currency the line settles and is
        the way that works; this is the one-to-one door. Asked before the line is claimed and before anything is posted, so the refusal
        leaves nothing, and in the same place as the currency check of the bank account, for the same reason: nothing catches it here."""
        category, kind, doc_id = txn.get("category"), txn.get("matched_entity_type"), txn.get("matched_entity_id")
        if not doc_id:
            return
        # The tables are spelt out in each branch, not passed as a name, so the firm-scope scan can read that each query names its firm.
        if category in pmap.SETTLES_SALES_INVOICE and kind == "sales_invoice":
            label, is_bill = "invoice_no", False
            rows = (privileged_for(db).table("client_sales_invoices").select("id, invoice_no, txn_currency")
                    .eq("id", doc_id).eq("firm_id", firm_id).eq("client_id", txn["client_id"]).limit(1).execute().data) or []
        elif category in pmap.SETTLES_PURCHASE_BILL and kind == "purchase_bill":
            label, is_bill = "bill_no", True
            rows = (privileged_for(db).table("purchase_bills").select("id, bill_no, txn_currency")
                    .eq("id", doc_id).eq("firm_id", firm_id).eq("client_id", txn["client_id"]).limit(1).execute().data) or []
        else:
            return
        if rows and _foreign.is_foreign(rows[0]):
            raise HTTPException(status_code=422, detail=_foreign.refusal_for_a_bank_line(
                rows[0].get(label) or doc_id, _foreign.billed_in(rows[0]), is_bill=is_bill))

    # ── account resolution ───────────────────────────────────────────────────
    #: Why a bank line can refuse to post (BANK-22). This used to fall through
    #: to `resolve_payment_account`'s generic master "Bank" ledger, which posts
    #: and balances perfectly and puts the money in the WRONG bank sub-ledger —
    #: so the account it belongs to never reconciles, and nothing on the entry
    #: says why. The statement's link to a bank account is REQUIRED at import
    #: now; this is the door for the statements imported before it was.
    _NO_BANK_LEDGER = (
        "This line's statement is not linked to a bank account, so there is no "
        "bank ledger to post it to. Re-import the statement with the bank "
        "account selected.")

    def bank_account_id_for(self, db, firm_id, txn) -> Optional[str]:
        """Which `bank_accounts` row this statement line came out of, or None.

        EXTRACTED so the SETTLEMENT path can have the same answer the POSTING
        path has always had (ACC-03). `bank_transactions` carries no
        `bank_account_id` of its own — only `statement_id` — so the account is
        one hop away, and `match_and_settle_multi` was building its receipt and
        payment payloads without it. `domain/accounting/payment_account.resolve`
        then fell through to the firm's generic `%Bank%` ledger, so a statement
        line PASSED from the queue and the SAME line SETTLED against a bill
        landed in two different ledgers — which is the exact defect
        `payment_account.py`'s own docstring says that module exists to end.

        Returns None rather than raising: a transaction with no statement, or a
        statement whose account was removed, must still settle. The resolver
        falls back and SAYS it fell back.
        """
        stmt_id = txn.get("statement_id")
        if not stmt_id:
            return None
        # Scoped to THIS transaction's firm AND client — task #228's finding was
        # an unscoped read-by-id in a money path, and this read decides which
        # sub-ledger real money lands in.
        try:
            stmt = (privileged_for(db).table("bank_statements").select("bank_account_id")
                    .eq("id", stmt_id).eq("firm_id", firm_id)
                    .eq("client_id", txn["client_id"])
                    .single().execute().data) or {}
            return stmt.get("bank_account_id") or None
        except Exception as e:  # noqa: BLE001
            from core.observability import capture_posting_failure
            capture_posting_failure(
                e, operation="bank_posting.bank_account_id_for",
                firm_id=firm_id, client_id=txn.get("client_id"), statement_id=stmt_id,
            )
            return None

    def _resolve_bank(self, db, firm_id, txn, bank_account_id: Optional[str]) -> str:
        if bank_account_id:
            return self._validate_account(db, firm_id, bank_account_id)
        # From the statement's linked bank account → its GL (coa) account.
        # task #228 audit finding: neither lookup was scoped by firm/client —
        # an unscoped read-by-id in a money-posting path, the exact "query
        # returns a row but the code never verifies it belongs to the
        # caller's tenant" pattern task #227 fixed for AR/AP. Scoped here to
        # THIS transaction's firm+client, mirroring _validate_account's own
        # scoping just above; the first hop is `bank_account_id_for` so the
        # settlement path and this one cannot disagree about which account a
        # line came from.
        client_id = txn["client_id"]
        ba_id = self.bank_account_id_for(db, firm_id, txn)
        if ba_id:
            try:
                ba = (privileged_for(db).table("bank_accounts").select("coa_account_id")
                      .eq("id", ba_id).eq("firm_id", firm_id).eq("client_id", client_id)
                      .single().execute().data) or {}
                if ba.get("coa_account_id"):
                    return ba["coa_account_id"]
            except Exception as e:
                # Was a fully silent `except: pass` — the caller falls through to
                # the firm's GENERIC master Bank account below, which posts and
                # balances fine but potentially to the WRONG bank sub-ledger,
                # corrupting that specific account's balance/reconciliation with
                # no trace of why (task #244 comparative-reliability finding).
                from core.observability import capture_posting_failure
                capture_posting_failure(
                    e, operation="bank_posting._resolve_bank",
                    firm_id=firm_id, client_id=client_id,
                    statement_id=txn.get("statement_id"),
                )
        raise HTTPException(status_code=422, detail=self._NO_BANK_LEDGER)

    def _resolve_counter(self, db, firm_id, txn, account_id: Optional[str]) -> str:
        cat = txn.get("category")
        matched_type = txn.get("matched_entity_type")
        client_id = txn["client_id"]
        if cat and cat not in _VALID_CATEGORIES:
            raise HTTPException(status_code=422, detail=f"Invalid category '{cat}'.")
        # A matched sales invoice always settles against Trade Receivables.
        if cat in pmap.SETTLES_SALES_INVOICE and matched_type == "sales_invoice":
            return phase2_journal_service._find_account(db, firm_id, client_id, "%Trade Receivable%", system_key="ar")
        if cat in pmap.AUTO_COUNTER:
            sk, pattern = pmap.AUTO_COUNTER[cat]
            return phase2_journal_service._find_account(db, firm_id, client_id, pattern, system_key=sk)
        # The account the CA already chose, when the caller did not name one in
        # this request. It was written by banking_service.set_account, which
        # scope-checks it — so it is at least as trustworthy as the id in the
        # request body, and it is what the screen SHOWS on the row.
        #
        # Without this fallback, coding a line to an account and then pressing
        # Add failed with "Select a GL account", because only the post request's
        # own account_id was consulted. That was reachable today through "Use the
        # rule" and "Use last time's", both of which set the account through
        # set_account and leave the post body empty.
        chosen = account_id or txn.get("account_id")
        if cat in pmap.EXPLICIT_COUNTER:
            if not chosen:
                raise HTTPException(status_code=422,
                                    detail=f"Select a GL account for '{cat}' before posting.")
            return self._validate_account(db, firm_id, chosen)
        if not cat and chosen:               # legacy account-mapping post (no category)
            return self._validate_account(db, firm_id, chosen)
        raise HTTPException(status_code=422,
                            detail="Categorize the transaction (or map an account) before posting.")

    @staticmethod
    def _gst_input_account(db, firm_id, client_id, head: str) -> str:
        """The input-credit ledger for one tax head: its own where the chart keeps the heads apart, else the one that takes all three.

        The purchase side's own resolver (`phase2_journal_service.gst_input_ledger`, POST-B-176), not a second lookup: this method used
        to be the only per-head finder while every other posting took one ledger for all, so on a chart with three ledgers a bank charge
        and a purchase put the same credit in different places. A chart missing one head is refused, never booked to another head's."""
        try:
            return phase2_journal_service.gst_input_ledger(db, firm_id, client_id, head)
        except ValueError as cause:
            raise HTTPException(
                status_code=422,
                detail=("No active GST Input Credit account in this client's chart "
                        f"(looked for '{head}', then one that takes every head). "
                        "Add one, or post the charge without a GST split.")) from cause

    @staticmethod
    def _gst_output_account(db, firm_id, client_id, head: str) -> str:
        """The GST Output (payable) account for one tax head.

        Migration 098 keys these PER HEAD — 'gst_cgst',
        'gst_sgst', 'gst_igst', and only on Liability accounts, deliberately so
        that an output head can never resolve to a GST Input asset. So the key
        alone identifies the account and the name is only a fallback.

        Resolved through phase2_journal_service._find_account, the same call the
        sales side makes, rather than a second lookup of our own: a receipt
        recorded from the bank and the same receipt recorded from an invoice
        must land on the SAME liability, or GSTR-3B reports two different
        worlds. gst_return_service reads output tax as the net credit on exactly
        these three keys.
        """
        try:
            return phase2_journal_service._find_account(
                db, firm_id, client_id, "%GST Output%", system_key=f"gst_{head.lower()}")
        except Exception as _cause:
            raise HTTPException(
                status_code=422,
                detail=(f"No active 'GST Output - {head}' account in this client's chart. "
                        "Add one, or record this receipt without a GST split.")) from _cause

    def _charge_lines(self, db, firm_id, txn, amount, bank_id, counter_id,
                      gst_rate_bps: int, is_interstate: bool,
                      is_credit: bool = False) -> list[dict]:
        """A tax-inclusive amount that crossed the bank, with its GST separated.

        The figure on the statement is tax-INCLUSIVE either way, so the taxable
        value is backed out of it rather than computed on it — see
        domain/banking/charge_gst for why that distinction matters and why the
        split is exact.

        DIRECTION DECIDES THE TAX ACCOUNTS, not the arithmetic. Money out is an
        inward supply: the tax is input credit (CGST Act s.16) and debits the
        GST Input asset. Money in is an outward supply: the tax is output tax
        (CGST Act s.9) and credits the GST Output liability. Using one set for
        both would claim ITC on a sale, so the two lookups are separate even
        though the split above them is the same call.
        """
        client_id = txn["client_id"]
        try:
            split = split_inclusive_charge(amount, gst_rate_bps, is_interstate)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e

        find = ((lambda h: self._gst_output_account(db, firm_id, client_id, h))
                if is_credit
                else (lambda h: self._gst_input_account(db, firm_id, client_id, h)))

        cgst_id = sgst_id = igst_id = None
        if split.has_gst:
            if is_interstate:
                igst_id = find("IGST")
            else:
                cgst_id = find("CGST")
                sgst_id = find("SGST")
        try:
            return build_inclusive_lines(
                split, bank_account_id=bank_id, counter_account_id=counter_id,
                is_credit=is_credit, cgst_account_id=cgst_id,
                sgst_account_id=sgst_id, igst_account_id=igst_id)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e

    @staticmethod
    def _settles_a_document(txn: dict) -> bool:
        """True when posting this transaction will also settle an invoice/bill.

        The same condition _settle uses, kept in one place so the split guard and
        the settlement cannot drift apart. The rule itself lives in posting_map
        because the review queue has to ask it too, to decide whether to offer a
        GST rate at all.
        """
        return pmap.settles_document(txn.get("category"), txn.get("matched_entity_type"),
                                     txn.get("matched_entity_id"))

    def _plan(self, db, firm_id, txn, bank_account_id, account_id, to_bank_account_id,
              gst_rate_bps: Optional[int] = None, is_interstate: bool = False,
              blocked: bool = False, splits=None):
        """Resolve accounts and build balanced lines. Returns (entry_type, lines, bank_id).

        `gst_rate_bps` is None for the ordinary two-line post. Supplying it splits
        the tax-inclusive charge into taxable value + input GST. It is passed by
        the caller (ultimately a CA confirming the posting drawer), never inferred
        — see charge_gst's PLACE OF SUPPLY note.

        `splits` is what `splits_for_posting` answered for this line, read once by the caller, which asks the filed-return lock from it.
        """
        amount, is_credit = _amount(txn)
        if amount <= 0:
            raise HTTPException(status_code=422, detail="Transaction has zero amount.")
        cat = txn.get("category")
        bank_id = self._resolve_bank(db, firm_id, txn, bank_account_id)

        # Tier 1.2: a transaction the CA has split across several GL accounts
        # posts as an n-leg journal. Checked BEFORE anything else builds lines —
        # falling through to the two-leg builder would silently code the whole
        # amount to one account and throw the split away, which is the bug this
        # feature exists to prevent.
        if splits:
            if cat == pmap.TRANSFER:
                raise HTTPException(
                    status_code=422,
                    detail="A transfer moves money between two accounts — it cannot be split.")
            if gst_rate_bps is not None:
                # A rate for the whole line would have to be shared between parts that may differ, and one of them may carry none, so
                # each part states its own (POST-B-230, migration 875).
                raise HTTPException(
                    status_code=422,
                    detail=("This line is split across ledgers, so its GST is given on each part of the split. Open the split and "
                            "choose the rate there."))
            if self._settles_a_document(txn):
                # The journal would credit the split accounts instead of Trade
                # Receivables/Payables, but settle_on_post would still mark the
                # invoice paid — leaving the control account and the sub-ledger
                # describing different worlds, with nothing to say which is right.
                raise HTTPException(
                    status_code=422,
                    detail=("This transaction is matched to an invoice or bill, so it settles "
                            "that document in full. Unmatch it before splitting it across "
                            "accounts."))
            try:
                find = self._gst_output_account if is_credit else self._gst_input_account
                lines = build_split_lines(splits, is_credit=is_credit, bank_account_id=bank_id, amount_paise=amount,
                                          tax_account=lambda head: find(db, firm_id, txn["client_id"], head))
            except SplitError as e:
                raise HTTPException(status_code=422, detail=str(e)) from e
            return pmap.entry_type_for(cat, is_credit), lines, bank_id

        if cat == pmap.TRANSFER:
            if gst_rate_bps is not None:
                raise HTTPException(status_code=422,
                                    detail="A transfer between own accounts is not a supply — no GST split.")
            # Tier 1.5 — THE double-count guard. build_transfer_lines writes the
            # COMPLETE double entry (Dr destination, Cr source), so a paired
            # transfer must produce exactly ONE journal. The counterpart is the
            # same cash seen from the other statement; letting it post its own
            # entry is precisely the overstatement transfer detection exists to
            # prevent, just arrived at more tidily.
            if txn.get("transfer_pair_id") and txn.get("transfer_is_primary") is False:
                raise HTTPException(
                    status_code=422,
                    detail=("This is the receiving side of a transfer that is already posted "
                            "from the paying account. Posting it again would count the same "
                            "money twice."))
            if not to_bank_account_id and txn.get("transfer_pair_id"):
                # The CA already identified the destination by confirming the
                # pair; making them pick it again invites a different answer.
                to_bank_account_id = bank_transfer_service.counterpart_bank_account(
                    db, firm_id, txn)
            if not to_bank_account_id:
                # Account-first coding: picking the OTHER bank or cash ledger is
                # what made this a Transfer in the first place, so that ledger is
                # the destination. This is how a transfer with no counterpart
                # line — cash withdrawn at a branch, a sweep the other statement
                # has not arrived for — becomes postable at all. The paired case
                # above still wins, because a confirmed pair is a stronger
                # statement than a picked account.
                to_bank_account_id = txn.get("account_id")
            if not to_bank_account_id:
                raise HTTPException(status_code=422, detail="Transfer requires a destination bank/cash account.")
            to_id = self._validate_account(db, firm_id, to_bank_account_id)
            if to_id == bank_id:
                # The ledger picker offers the whole chart, including the bank
                # ledger this very statement posts to. Picking it derives
                # Transfer (account_category), which makes the line READY —
                # and then build_transfer_lines refuses it, because money
                # cannot move from an account to itself. Said here, in the
                # branch that knows what happened, rather than left to the
                # builder's terse rule.
                raise HTTPException(
                    status_code=422,
                    detail=("A contra moves money between two of the client's own accounts, "
                            "and this ledger is the account the statement itself belongs to. "
                            "Pick the OTHER bank or cash ledger the money went to."))
            try:
                lines = pmap.build_transfer_lines(amount, is_credit, bank_id, to_id)
            except ValueError as e:
                raise HTTPException(status_code=422, detail=str(e)) from e
        else:
            counter_id = self._resolve_counter(db, firm_id, txn, account_id)
            # A GST split works in BOTH directions — out is input credit, in is
            # output tax — but only against an explicitly chosen ledger.
            #
            # It is refused on the control-account categories (Customer Payment
            # → Trade Receivables, Vendor Payment → Trade Payables, GST Payment)
            # because that would put tax on a balance-sheet control account. And
            # it is refused on a row that SETTLES a document, because the
            # invoice or bill already carries its own GST: taxing the bank line
            # too counts the same tax twice, once in the document's journal and
            # once here. Both refuse rather than silently ignoring — a caller
            # that asked for a split and got a gross post would never find out.
            if gst_rate_bps is not None:
                self._refuse_a_rate_the_line_cannot_carry(txn, cat)
            # A payment whose credit the CA says s.17(5) blocks (POST-A-615) posts its WHOLE amount to the ledger chosen, as a line with
            # no rate does: the credit is not available, so nothing goes to GST Input. The rate and the clause are still recorded on the
            # line, so the return shows the tax in 4(A)(5) and takes it out in 4(B)(1).
            if gst_rate_bps and not blocked:
                lines = self._charge_lines(db, firm_id, txn, amount, bank_id, counter_id,
                                           gst_rate_bps, is_interstate, is_credit=is_credit)
            else:
                # 0 SAYS "THIS CARRIES NO GST" AND SPLITS NOTHING (POST-A-496): it posts the ordinary two lines, as no rate does,
                # and is recorded on the line as the answer. Through the split builder it posted the same amounts with every leg
                # narrated "Bank charges" / "Bank charge debited", which on a rent or a salary line is a false statement in the
                # books.
                # Same bargain as the GST builders above: the domain module
                # states its rules as ValueError, and everything that reaches a
                # CA has to be a refusal with a reason, never a 500.
                try:
                    lines = pmap.build_lines(amount, is_credit, bank_id, counter_id)
                except ValueError as e:
                    raise HTTPException(status_code=422, detail=str(e)) from e
            # What a party owes and the tax are no department's: where the line settles a document, the document's own lines have said (POST-A-965).
            theirs = pmap.belongs_to_a_department(cat, settles_document=self._settles_a_document(txn))
            lines = on_the_ledger(lines, counter_id, txn.get("cost_centre_id") if theirs else None)
        return pmap.entry_type_for(cat, is_credit), lines, bank_id

    def _refuse_a_rate_the_line_cannot_carry(self, txn: dict, cat) -> None:
        """A GST rate (0 included: it is a statement about the line) on a line that settles a document or books to a control
        account is refused, in the words the reason needs (the comment in `_plan` says why each)."""
        settles = self._settles_a_document(txn)
        if not pmap.gst_split_allowed(cat, settles_document=settles):
            raise HTTPException(
                status_code=422,
                detail=("This transaction settles an invoice or bill, which already "
                        "carries its own GST. Adding a rate here would count that tax "
                        "twice. Unmatch it first if the GST belongs on the bank line.")
                if settles else
                ("A GST split needs an explicitly chosen ledger — it cannot go on "
                 "a control account like Trade Receivables or Trade Payables."))

    @staticmethod
    def _refuse_facts_that_do_not_fit(txn: dict, gst_rate_bps, is_interstate, facts: Optional[dict]) -> None:
        """The s.17(5) clause, the place of supply and the recipient class a posting names (POST-A-615), refused in words where they
        do not fit the line (`bank_charge_gst.facts_refusal`), before anything is planned or written."""
        if not facts:
            return
        from domain.gst.bank_charge_gst import facts_refusal
        _, is_credit = _amount(txn)
        refusal = facts_refusal(rate_bps=gst_rate_bps, is_credit=is_credit, is_interstate=bool(is_interstate),
                                blocked_clause=facts.get("blocked_clause"), place_of_supply=facts.get("place_of_supply"),
                                recipient_class=facts.get("recipient_class"), on_day=txn.get("transaction_date"))
        if refusal:
            raise HTTPException(status_code=422, detail=refusal)

    # ── B.3 review preview (no writes) ───────────────────────────────────────
    def preview(self, db, firm_id, txn_id, bank_account_id=None, account_id=None,
                to_bank_account_id=None, gst_rate_bps=None, is_interstate=False, gst_facts: Optional[dict] = None) -> dict:
        txn = self._get_txn(db, firm_id, txn_id)
        if txn.get("posted_journal_id"):
            raise HTTPException(status_code=409, detail="Transaction already posted.")
        # POST-A-579: the person is told before they press Post, in the sentence the post would refuse with.
        self._assert_matched_document_is_in_rupees(db, firm_id, txn)
        self._refuse_facts_that_do_not_fit(txn, gst_rate_bps, is_interstate, gst_facts)
        blocked = bool((gst_facts or {}).get("blocked_clause"))
        amount, _ = _amount(txn)
        if is_already_in_the_books(txn.get("matched_entity_type"), txn.get("matched_entity_id")):
            self._assert_no_gst_on_booked_money(txn, gst_rate_bps)
            entry = bank_tie_service.entry_of(db, firm_id, txn["client_id"], txn["matched_entity_type"], txn["matched_entity_id"])
            bank_tie_service.assert_may_tie(db, firm_id, txn, entry)
            return {"transaction_id": txn_id, "category": txn.get("category"), "entry_type": None, "narration": voucher_narration(txn),
                    "lines": [], "total_debit_paise": 0, "total_credit_paise": 0, "settlement": None, "tied_to_entry_id": entry}
        entry_type, lines, _ = self._plan(db, firm_id, txn, bank_account_id, account_id,
                                          to_bank_account_id, gst_rate_bps, is_interstate, blocked=blocked,
                                          splits=bank_split_service.splits_for_posting(db, firm_id, txn_id, amount))
        out = {
            "transaction_id": txn_id,
            "category": txn.get("category"),
            "entry_type": entry_type,
            "narration": voucher_narration(txn),
            "lines": [{
                "account_id": l["account_id"],
                "account_name": self._account_name(db, firm_id, l["account_id"]),
                "debit_paise": l["debit_paise"], "credit_paise": l["credit_paise"],
            } for l in lines],
            "total_debit_paise": sum(l["debit_paise"] for l in lines),
            "total_credit_paise": sum(l["credit_paise"] for l in lines),
            "settlement": self._settlement_preview(db, firm_id, txn, amount),
        }
        if gst_rate_bps is not None:
            # Show the CA the arithmetic, not just the resulting lines: the whole
            # point of an inclusive split is that ₹590 becomes ₹500 + ₹90, and a
            # figure they cannot check is a figure they cannot certify.
            split = split_inclusive_charge(amount, int(gst_rate_bps), bool(is_interstate))
            out["gst"] = {
                "rate_bps": split.rate_bps, "is_interstate": split.is_interstate,
                "gross_paise": split.gross_paise, "taxable_paise": split.taxable_paise,
                "cgst_paise": split.cgst_paise, "sgst_paise": split.sgst_paise,
                "igst_paise": split.igst_paise, "tax_paise": split.tax_paise,
            }
            if (gst_facts or {}).get("blocked_clause"):
                # A blocked payment posts the whole amount to the ledger chosen; the tax goes on the return and out again.
                out["gst"]["blocked_under"] = gst_facts["blocked_clause"]
        return out

    def _settlement_preview(self, db, firm_id, txn, amount) -> Optional[dict]:
        cat, mt, mid = txn.get("category"), txn.get("matched_entity_type"), txn.get("matched_entity_id")
        client_id = txn.get("client_id")
        if cat in pmap.SETTLES_SALES_INVOICE and mt == "sales_invoice" and mid:
            # H4 fix: scope to the txn's firm + client so a foreign matched_entity_id
            # cannot disclose another firm/client's invoice details.
            inv = (db.table("client_sales_invoices")
                   .select("invoice_no, total_paise, paid_paise, credited_paise, debit_note_paise")
                   .eq("id", mid).eq("firm_id", firm_id).eq("client_id", client_id).maybe_single().execute().data) or {}
            total = int(inv.get("total_paise") or 0)
            paid = int(inv.get("paid_paise") or 0)
            outstanding = self._invoice_outstanding(inv)
            alloc = min(amount, outstanding)
            out = {"entity": "sales_invoice", "label": inv.get("invoice_no"),
                   "allocate_paise": alloc, "new_paid_paise": paid + alloc, "total_paise": total}
            if amount > alloc:
                out["credited_to_party_paise"] = amount - alloc   # task #102: excess → party credit, not lost
            return out
        if cat in pmap.SETTLES_PURCHASE_BILL and mt == "purchase_bill" and mid:
            bill = (db.table("purchase_bills")
                    .select("bill_no, total_paise, net_payable_paise, paid_paise, debited_paise, credit_note_paise")
                    .eq("id", mid).eq("firm_id", firm_id).eq("client_id", client_id).maybe_single().execute().data) or {}
            total = int(bill.get("total_paise") or 0)
            paid = int(bill.get("paid_paise") or 0)
            outstanding = self._bill_outstanding(bill)
            alloc = min(amount, outstanding)
            out = {"entity": "purchase_bill", "label": bill.get("bill_no"),
                   "allocate_paise": alloc, "new_paid_paise": paid + alloc, "total_paise": total}
            if amount > alloc:
                out["credited_to_party_paise"] = amount - alloc   # task #102: excess → party credit, not lost
            return out
        return None

    # ── True outstanding (task #102: _settle_doc used total_paise − paid_paise,
    # ignoring credit/debit notes and (for bills) the TDS-net net_payable_paise vs
    # gross total_paise — the SAME formula ar_aging/ap_aging already use elsewhere
    # (CGST Act §34), so the bank settlement sub-ledger reconciles with them. ──
    @staticmethod
    def _invoice_outstanding(inv: dict) -> int:
        total = int(inv.get("total_paise") or 0) + int(inv.get("debit_note_paise") or 0)
        paid = int(inv.get("paid_paise") or 0)
        credited = int(inv.get("credited_paise") or 0)
        return max(total - paid - credited, 0)

    @staticmethod
    def _bill_outstanding(bill: dict) -> int:
        net_payable = int(bill.get("net_payable_paise") or bill.get("total_paise") or 0)
        net_payable += int(bill.get("credit_note_paise") or 0)
        paid = int(bill.get("paid_paise") or 0)
        debited = int(bill.get("debited_paise") or 0)
        return max(net_payable - paid - debited, 0)

    @staticmethod
    def _assert_no_gst_on_booked_money(txn: dict, gst_rate_bps) -> None:
        if gst_rate_bps is not None:
            raise HTTPException(status_code=422, detail=(
                f"This line is linked to {_BOOKED_AS[txn['matched_entity_type']]} that is already in the books, with whatever GST it "
                "carries, so no rate can be stated on the line. Unlink it first if the GST belongs on the bank line."))

    def _tie_to_its_document(self, db, firm_id, txn, gst_rate_bps, actor_id, actor_auth_id) -> dict:
        """Pass a line linked to a receipt, a payment or a journal: tie it to the entry that document already posted, and post NOTHING.

        The document's own entry moved the bank when it was recorded (Dr Bank / Cr Trade Receivables for a receipt). This used to build a
        second journal from the category the link implies, so a receipt recorded on its own screen and then linked to its statement line
        went through the bank, and off the customer's balance, twice. The tie refuses in words where the entry is not this money."""
        self._assert_no_gst_on_booked_money(txn, gst_rate_bps)
        entry = bank_tie_service.entry_of(db, firm_id, txn["client_id"], txn["matched_entity_type"], txn["matched_entity_id"])
        done = bank_tie_service.tie(db, firm_id, txn["id"], entry, {"id": actor_id, "auth_user_id": actor_auth_id})
        return {**done, "status": "posted", "settled": None}

    # ── B.3.2 post — categorise and post in ONE action ────────────────────────
    def post(self, db, firm_id, txn_id, bank_account_id=None, account_id=None,
             to_bank_account_id=None, actor_id=None, gst_rate_bps=None,
             is_interstate=False, actor_auth_id=None, gst_facts: Optional[dict] = None) -> dict:
        """Post the bank transaction to the ledger and settle its document.

        actor_id MUST be the internal public.users.id — it becomes
        journal_entries.created_by, which FKs to users(id), NOT the Supabase
        auth id. actor_auth_id is the Supabase auth id and is used for the
        audit_log and timeline rows, which take the auth id everywhere; where
        a caller has none the row names nobody, and it NEVER falls back to
        actor_id, which would put an internal id into a column that holds the
        other kind (POST-A-361, POST-A-377).

        WHY THIS NO LONGER CREATES A DRAFT
            It used to write an unposted journal that a Partner had to approve
            before anything reached the books. For a firm with 50 clients at
            ~300 statement lines a month that is 15,000 approvals — which nobody
            performs, so what actually happens is rubber-stamping, and a
            rubber-stamped queue is worse than none: it manufactures a record of
            a review that did not happen.

            Bank categorisation is also the wrong work to gate. It is mechanical,
            it is reversible (a correction is an ordinary append-only reversal,
            and the transaction can be unmatched and re-posted), and the person
            hired to do it is the person doing it. Manual journals still route
            through the draft/approve path in journal_posting_service, because
            those are judgement rather than clerical — that distinction is the
            reason `banking` has its own RBAC resource.

        Idempotent: one journal per transaction, guarded on posted_journal_id."""
        txn = self._get_txn(db, firm_id, txn_id)
        if txn.get("posted_journal_id") or txn.get("match_status") == "posted":
            raise HTTPException(status_code=409,
                                detail="A journal has already been created for this transaction.")
        if is_already_in_the_books(txn.get("matched_entity_type"), txn.get("matched_entity_id")):
            return self._tie_to_its_document(db, firm_id, txn, gst_rate_bps, actor_id, actor_auth_id)
        client_id = txn["client_id"]
        entry_date = str(txn["transaction_date"])[:10]
        # M9: block creating a draft destined for a locked financial year — consistent
        # with the invoice/bill posting paths (this path previously skipped the check).
        period_validation_service.validate_posting_date(firm_id or "", entry_date)
        # A line posted WITH A GST SPLIT is a document that feeds a return: the rate posted is what gst_return_service reads
        # to declare the credit or the liability (BANK-24), so the client's filed-return lock applies to it
        # (POST-A-089). A line posted without a split declares nothing and is deliberately left open: June's bank
        # reconciliation happens after June's returns are filed, and refusing it would stop routine bookkeeping
        # (migration 361's argument for leaving the posting kernel open). A line split across ledgers states its GST on its parts.
        splits = bank_split_service.splits_for_posting(db, firm_id, txn_id, _amount(txn)[0])
        by_leg = carries_gst(splits)
        if gst_rate_bps or by_leg:
            try:
                # Money paid out claims a credit, which only the GSTR-3B carries. Money received with GST in it is an outward supply, which section 37 puts in
                # the GSTR-1 as well, so a filed GSTR-1 closes the month to it (POST-A-963).
                period_lock_service.assert_open(db, firm_id or "", client_id, entry_date, only_in_gstr3b=not _amount(txn)[1])
            except HTTPException as locked:
                # The way out depends on WHICH lock refused. Only a filed return is got round by posting the line as an
                # ordinary charge: a closed year stops that post too (the kernel asks the closures), and an unverifiable
                # check is a failure to ask, which is no reason to give up the credit on this line. Say the way out only
                # where it exists, and say what it costs.
                reason = refusal_sentence(locked)
                way_out = ""
                if (reason != period_lock_service.UNVERIFIABLE
                        and period_lock_service.closure_reason(db, firm_id or "", client_id, entry_date) is None):
                    way_out = (" The bank dates this line, so it cannot be moved: post it without the GST split to book it "
                               "as an ordinary charge, which does not claim the credit on this line.")
                raise HTTPException(status_code=locked.status_code, detail=f"{reason}{way_out}") from locked

        # And in a unit this path can post. _create_journal below is called with
        # no txn_currency and no exchange_rate, so it takes INR at rate 1 — a
        # foreign statement line would be booked as rupees at its face figure.
        # The import refuses this too (banking_service._import_core), which is
        # where a CA is told before loading three hundred rows; this is the one
        # that protects the ledger, and it also reaches statements imported
        # before that refusal existed. match_and_settle_multi is deliberately
        # NOT guarded — it carries currency and exchange_rate through to
        # receipt/payment creation and is the path that already works.
        self._assert_postable_currency(db, firm_id, txn)
        self._assert_matched_document_is_in_rupees(db, firm_id, txn)
        self._refuse_facts_that_do_not_fit(txn, gst_rate_bps, is_interstate, gst_facts)

        entry_type, lines, _bank_id = self._plan(
            db, firm_id, txn, bank_account_id, account_id, to_bank_account_id,
            gst_rate_bps, is_interstate, blocked=bool((gst_facts or {}).get("blocked_clause")), splits=splits)

        journal_entry_id = phase2_journal_service._create_journal(
            db, firm_id=firm_id, client_id=client_id, entry_date=entry_date,
            reference_no=f"BANK-{txn_id}",       # one journal per txn (dedup)
            narration=voucher_narration(txn),
            entry_type=entry_type, lines=lines,
            is_posted=True, source_type="bank_transaction", source_id=txn_id,
            created_by=actor_id,
        )

        # Mark the transaction posted and settle its invoice/bill in the same
        # action. settle_on_post carries the CAS guard that makes a double-click
        # safe, so it is reused here rather than reimplemented.
        settled = self.settle_on_post(db, firm_id, txn_id, journal_entry_id, actor_id=actor_id,
                                      gst_rate_bps=gst_rate_bps, is_interstate=is_interstate,
                                      actor_auth_id=actor_auth_id, gst_facts=gst_facts, gst_by_leg=by_leg)

        try:
            from services.audit_service import log_event
            new_data = {"posted_journal_id": journal_entry_id, "category": txn.get("category")}
            if gst_rate_bps is not None:
                # Who decided this charge carried 18% IGST, and when. An input
                # credit claimed under s.16 has to be defensible years later.
                new_data["gst_rate_bps"] = int(gst_rate_bps)
                new_data["gst_is_interstate"] = bool(is_interstate)
                for key, value in (gst_facts or {}).items():
                    if value is not None:
                        new_data[f"gst_{key}"] = value
            if by_leg:
                new_data["gst_on_parts"] = [{"account_id": s.account_id, "amount_paise": s.amount_paise, "rate_bps": s.gst_rate_bps,
                                             "interstate": s.gst_is_interstate, "blocked_clause": s.gst_credit_blocked_clause,
                                             "place_of_supply": s.gst_place_of_supply, "recipient_class": s.gst_recipient_class}
                                            for s in splits or [] if s.gst_rate_bps is not None]
            log_event(firm_id, "bank_transaction", txn_id, "status_change",
                      actor_id=actor_auth_id, new_data=new_data,
                      metadata={"source": "bank_post", "stage": "posted"})
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_posting.audit_log", firm_id=firm_id, txn_id=txn_id)
        # settle_on_post already writes the timeline entry for a posted
        # transaction, so there is no second one here.

        return {"id": txn_id, "status": "posted", "match_status": "posted",
                "posted_journal_id": journal_entry_id, "settled": settled}

    # ── Deferred settlement — runs only when the draft journal is posted ───────
    def settle_on_post(self, db, firm_id, txn_id, journal_id, actor_id=None,
                       gst_rate_bps: Optional[int] = None,
                       is_interstate: bool = False, actor_auth_id: Optional[str] = None,
                       gst_facts: Optional[dict] = None, gst_by_leg: bool = False) -> Optional[dict]:
        """Called by journal_posting_service.post_draft once the bank draft is on
        the books: mark the transaction posted and settle its invoice/bill. Idempotent.

        `gst_rate_bps` / `is_interstate` are supplied only by `post`, which is
        the one caller that knows them. `_dispatch_deferred` cannot: it reaches
        here for a LEGACY draft, and `post` has created nothing but posted
        journals since the approval queue was removed, so the only rows it can
        still find predate migration 382 and have no rate to carry.

        Concurrency guard: two near-simultaneous calls (e.g. a double-click on
        "approve draft") could both read match_status as not-yet-posted before
        either write lands, then both proceed to _settle -- double-allocating
        paid_paise and/or double-granting party credit on an overpayment. The
        claiming UPDATE below is CAS-guarded on the status this call actually
        read (same idiom as match_and_settle_multi's task #220 fix); a
        concurrent loser gets zero rows back and must not run _settle again."""
        txn = self._get_txn(db, firm_id, txn_id)
        prior_status = txn.get("match_status")
        if prior_status == "posted":
            return None                                   # already settled (idempotent)
        # WHAT WAS POSTED, not what was proposed (migration 382). The CA can
        # override draft_gst_rate_bps in the drawer, and a line posted with no
        # draft at all carries NULL there — so the draft cannot tell
        # gst_return_service what tax this line declares. Written INSIDE the
        # claiming UPDATE rather than beside it: a second write could land
        # after a concurrent undo cleared the row, leaving a rate on a
        # transaction with no journal.
        #
        # Literal payloads rather than one dict with the pair added
        # conditionally: a payload built in Python is invisible to
        # test_backend_columns_exist_pg, which checks every column name here
        # against the real schema.
        if gst_rate_bps is None:
            # `gst_by_leg` says the line's GST is on the parts of its split (POST-B-230): the return builder reads them there.
            claim = privileged_for(db).table("bank_transactions").update({
                "match_status": "posted", "posted_at": _now(), "posted_by": actor_id,
                "posted_journal_id": journal_id, "updated_at": _now(), "gst_by_leg": bool(gst_by_leg),
            }).eq("id", txn_id).eq("firm_id", firm_id).eq(
                "match_status", prior_status).execute()
        else:
            # The s.17(5) clause and the Table 3.2 place and recipient (POST-A-615, migration 857) go in the same claiming write, for the
            # same reason as the rate; each is None where the posting did not name it.
            facts = gst_facts or {}
            claim = privileged_for(db).table("bank_transactions").update({
                "match_status": "posted", "posted_at": _now(), "posted_by": actor_id,
                "posted_journal_id": journal_id, "updated_at": _now(),
                "gst_rate_bps": int(gst_rate_bps),
                "gst_is_interstate": bool(is_interstate),
                "gst_credit_blocked_clause": facts.get("blocked_clause"),
                "gst_place_of_supply": facts.get("place_of_supply"),
                "gst_recipient_class": facts.get("recipient_class"),
            }).eq("id", txn_id).eq("firm_id", firm_id).eq(
                "match_status", prior_status).execute()
        if not claim.data:
            return None                                   # lost the race to a concurrent caller

        amount, _ = _amount(txn)
        settled = self._settle(db, firm_id, txn, amount, actor_id, actor_auth_id)
        try:
            timeline_service.log(txn["client_id"], "accounting", "Bank Transaction Posted",
                                 f"Posted to ledger ({txn.get('category') or 'mapped'})", "success",
                                 firm_id=firm_id, entity_type="bank_transaction",
                                 entity_id=txn_id, actor_id=actor_auth_id)       # the timeline's actor is the sign-in id (POST-A-377)
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_posting.timeline", firm_id=firm_id, txn_id=txn_id)
        return settled

    # ── B.3.4 settlement ──────────────────────────────────────────────────────
    def _settle(self, db, firm_id, txn, amount, actor_id=None, actor_auth_id=None) -> Optional[dict]:
        cat, mt, mid = txn.get("category"), txn.get("matched_entity_type"), txn.get("matched_entity_id")
        client_id = txn.get("client_id")
        if cat in pmap.SETTLES_SALES_INVOICE and mt == "sales_invoice" and mid:
            return self._settle_doc(db, firm_id, client_id, "client_sales_invoices", mid, amount, "invoice_no",
                                    "total_paise, debit_note_paise, credited_paise, customer_id",
                                    self._invoice_outstanding, "customer_id", "customer", txn, actor_id, actor_auth_id)
        if cat in pmap.SETTLES_PURCHASE_BILL and mt == "purchase_bill" and mid:
            return self._settle_doc(db, firm_id, client_id, "purchase_bills", mid, amount, "bill_no",
                                    "total_paise, net_payable_paise, credit_note_paise, debited_paise, vendor_id",
                                    self._bill_outstanding, "vendor_id", "vendor", txn, actor_id, actor_auth_id)
        return None

    def _settle_doc(self, db, firm_id, client_id, table, doc_id, amount, label_col,
                    extra_cols, outstanding_fn, party_col, party_type, txn, actor_id=None,
                    actor_auth_id=None) -> Optional[dict]:
        # F3 fix: scope the settled doc to the txn's firm AND client so a
        # matched_entity_id belonging to another client (even within the firm)
        # cannot be settled / have its accounting state altered. Mirrors the
        # preview-path scoping (H4). maybe_single ⇒ no row → no settlement.
        _rows = (privileged_for(db).table(table).select(f"id, {label_col}, paid_paise, status, {extra_cols}")
                 .eq("id", doc_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
        doc = _rows[0] if _rows else None
        if not doc:
            return None
        total = int(doc.get("total_paise") or 0)
        paid = int(doc.get("paid_paise") or 0)
        # task #102: this used to allocate against (total_paise − paid_paise),
        # ignoring credit/debit notes entirely and — for bills — using the
        # GROSS total_paise instead of the TDS-net net_payable_paise, so a
        # bill with TDS withheld (or either document with a credit/debit
        # note applied) could be under- or over-allocated relative to what's
        # actually outstanding. outstanding_fn matches ar_aging/ap_aging's
        # formula (CGST Act §34) so the sub-ledger reconciles with them.
        outstanding = outstanding_fn(doc)
        alloc = min(int(amount), outstanding)   # never over-allocate the DOCUMENT
        excess = int(amount) - alloc            # the rest — a genuine overpayment
        if excess > 0:
            # task #102: the GL side is already correct (the transaction's FULL
            # amount was posted to Trade Receivables/Payables by the draft
            # journal) — only the sub-ledger tracking of "whose money is this"
            # was missing. Grant it as a non-GST party credit rather than
            # silently letting it vanish from tracking.
            from services.party_credit_service import party_credit_service
            party_id = doc.get(party_col)
            if party_id:
                party_credit_service.grant_credit(
                    db, firm_id, client_id, party_type, party_id, excess,
                    source_type="bank_overpayment", source_id=txn.get("id"), created_by=actor_id,
                    notes=f"Overpayment on {table} {doc.get(label_col)} via bank transaction {txn.get('id')}",
                )
        if alloc <= 0:
            return {"entity": table, "label": doc.get(label_col), "allocated_paise": 0,
                    "status": doc.get("status"), "note": "already fully settled",
                    **({"credited_to_party_paise": excess} if excess > 0 else {})}
        new_paid = paid + alloc
        status = "paid" if alloc >= outstanding else "partially_paid"
        # The settled amount is written through the header door (POST-A-331): the privileged client, the document, its firm and
        # its client named, and the audit row the database's capture trigger does not write for a write with no sign-in. The person
        # is the Supabase auth id only; the internal id this method also carries is a different kind of id.
        actor = {"auth_user_id": actor_auth_id}
        update_header(
            db, table, doc_id, {"paid_paise": new_paid, "status": status, "updated_at": _now()},
            firm_id=firm_id, client_id=client_id, actor=actor,
            before={"paid_paise": paid, "status": doc.get("status")},
            reason="a bank transaction was posted")
        result = {"entity": table, "label": doc.get(label_col), "allocated_paise": alloc,
                  "new_paid_paise": new_paid, "total_paise": total, "status": status}
        if excess > 0:
            result["credited_to_party_paise"] = excess
        return result

    # ── Undo a posted transaction ────────────────────────────────────────────

    def undo(self, db, firm_id: str, txn_id: str, actor_id: Optional[str] = None,
             actor_auth_id: Optional[str] = None) -> dict:
        """Put a POSTED bank transaction back in the queue.

        WHAT WAS WRONG
            The screen has shown an "Undo" button on every posted row since the
            queue was built, wired to bank_matching_service.unmatch — which
            begins by REFUSING a posted transaction. Every click was a 409. It
            survived because the route has a mock-mode early return that claims
            success without touching anything, so the whole suite exercised a
            no-op.

        WHY THIS IS NOT unmatch
            Posting did three things, and all three have to come back:
              1. a balanced journal on the books,
              2. paid_paise and a status on the invoice or bill it settled,
              3. possibly a party credit, when it settled MORE than was owed.

        APPEND-ONLY, ALWAYS
            The journal is REVERSED through phase2_journal_service.reverse_entry
            — the one reversal path — never deleted or edited. CLAUDE.md: a
            posted entry can never be hard-DELETEd, and a correction to a real
            transaction is an append-only reversal.

        THE REVERSAL DATE
            The ORIGINAL entry date while that period is still open, so the
            books read as if the mistake never happened — which is what "undo"
            means for a same-period correction. Today's date when the original
            period is locked, because a reversal must never reopen a filed or
            locked year. The CA chose this rule; period_validation_service is
            what decides which case applies.

        WHAT IT REFUSES
            A multi-invoice settlement. That path (match_and_settle_multi)
            creates a whole receipt document with its own allocations through
            receipt_service, and undoing it is cancelling that receipt — a
            different operation with a different audit trail. Refusing is the
            honest answer; half-undoing it would leave a receipt pointing at
            allocations that no longer exist.
        """
        txn = self._get_txn(db, firm_id, txn_id)
        journal_id = txn.get("posted_journal_id")
        if txn.get("match_status") != "posted" or not journal_id:
            raise HTTPException(status_code=409,
                                detail="This transaction is not posted, so there is nothing to undo.")

        # A line inside a COMPLETED reconciliation is certified: reversing its
        # journal moves the balance that session's signed statement ties to,
        # while reconciliation_id and `reconciled` stay set, so the frozen
        # snapshot goes on claiming a balance the ledger no longer has. The
        # definition of "completed" stays in the reconciliation service, which
        # owns it — see assert_line_is_not_certified for why refusal rather than
        # clearing the flag, and why only a completed session.
        bank_reconciliation_service.assert_line_is_not_certified(db, firm_id, txn)

        client_id = txn["client_id"]

        # A multi-invoice settlement is a receipt, not a bank journal. Told apart
        # by the journal's own source_type: match_and_settle_multi books through
        # receipt_service, so the entry it leaves behind is not ours to reverse.
        je = (db.table("journal_entries").select("id, source_type, source_id, entry_date, reversal_of")
              .eq("id", journal_id).eq("firm_id", firm_id).limit(1).execute().data or [None])[0]
        # A TIED line (POST-A-660): the entry is a salary payment, an asset paid for or a journal, posted from its own screen, and
        # was never this line's to reverse. Undo unties it and reverses nothing.
        if bank_tie_service.is_a_tie(txn, je):
            return bank_tie_service.untie(db, firm_id, txn, {"auth_user_id": actor_auth_id, "id": actor_id})
        # A line whose entry is already undone: its receipt or payment was reversed, or its cheque came back (POST-B-234).
        document = je is not None and je.get("source_type") not in (None, "bank_transaction")
        if txn.get("cheque_returned_on") or document:
            released = self._release_a_line_already_undone(db, firm_id, txn, je or {}, actor_auth_id)
            if released:
                return released
        if document:
            raise HTTPException(
                status_code=422,
                detail=("This line was settled across several documents, which created a receipt. "
                        "Cancel that receipt to undo it — undoing only the bank line would leave "
                        "the receipt's allocations pointing at nothing."))

        # The original date while its period is open; today otherwise. Asking
        # period_validation_service rather than reading a lock flag ourselves
        # keeps ONE definition of "open" — it is fail-closed, so an unverifiable
        # lock sends the reversal to today rather than into a possibly-locked year.
        original_date = str((je or {}).get("entry_date") or txn["transaction_date"])[:10]
        reversal_date = original_date
        try:
            period_validation_service.validate_posting_date(firm_id or "", original_date)
        except HTTPException:
            reversal_date = ist_today().isoformat()      # the Indian day: a UTC date is yesterday before 05:30 IST
            # Today has to be postable too, or there is nowhere to put the
            # reversal — and that is a real answer, not something to paper over.
            period_validation_service.validate_posting_date(firm_id or "", reversal_date)

        # REUSE A REVERSAL THIS JOURNAL ALREADY HAS, rather than writing a second
        # one. The undo is several writes and is not atomic: the reversal lands
        # first, and anything that fails after it leaves the reversal on the
        # books with the bank line still "posted". That happened for real — see
        # _unsettle's status note — and the retry is what makes it recoverable.
        #
        # Without this guard, pressing Undo again on such a line reverses the
        # SAME journal twice and swings the ledger the wrong way by the whole
        # amount. reference_no is REV-<random>, so the (client, ref, date)
        # dedupe in _create_journal never catches it.
        #
        # Reaching here means match_status is still "posted" (checked above), so
        # an existing reversal of THIS journal can only be a previous undo that
        # died part-way. A re-POST creates a new journal with its own id, so a
        # legitimate second undo finds nothing here and reverses normally.
        prior = (db.table("journal_entries").select("id, entry_date")
                 .eq("firm_id", firm_id).eq("reversal_of", journal_id)
                 .limit(1).execute().data or [])
        if prior:
            reversal_id = prior[0]["id"]
            reversal_date = str(prior[0].get("entry_date") or reversal_date)[:10]
        else:
            reversal_id = phase2_journal_service.reverse_entry(
                db, firm_id, journal_id, reversal_date,
                narration=f"Undo of bank transaction {txn_id}", created_by=actor_id)

        # 2 and 3, in that order: the credit was granted out of the settlement's
        # excess, so it is unwound before the settlement that produced it.
        revoked = self._revoke_overpayment_credit(db, firm_id, client_id, txn_id, actor_id)
        unsettled = self._unsettle(db, firm_id, txn, actor_auth_id)

        # Back to "matched" rather than "unmatched" when a document is still
        # linked: the CA's identification of WHICH invoice this is was not the
        # mistake, and making them find it again is a second job they did not ask
        # for. Undo takes back the posting, not the matching.
        back_to = "matched" if txn.get("matched_entity_id") else "unmatched"
        privileged_for(db).table("bank_transactions").update({
            "match_status": back_to, "posted_at": None, "posted_by": None,
            "posted_journal_id": None, "updated_at": _now(),
            # The declared split goes with the posting it described. Leaving it
            # would keep the line in the return's bank-GST document set while
            # its journal is reversed out of the ledger — the books-vs-ledger
            # difference this whole change exists to close, reintroduced from
            # the other end. The DRAFT (draft_gst_rate_bps) is untouched, so
            # re-posting still opens the drawer on the same proposal.
            # The clause and the Table 3.2 facts go with the rate: the table refuses either without one (migration 857), so leaving them
            # made the undo of such a line fail AFTER its reversal was written.
            "gst_rate_bps": None, "gst_is_interstate": False, "gst_credit_blocked_clause": None,
            "gst_place_of_supply": None, "gst_recipient_class": None, "gst_by_leg": False,
        }).eq("id", txn_id).eq("firm_id", firm_id).eq("match_status", "posted").execute()
        loan_schedule_service.untie_an_undone_line(db, firm_id, client_id, txn_id)

        try:
            from services.audit_service import log_event
            log_event(firm_id, "bank_transaction", txn_id, "status_change",
                      actor_id=actor_auth_id,
                      old_data={"match_status": "posted", "posted_journal_id": journal_id},
                      new_data={"match_status": back_to, "reversal_journal_id": reversal_id},
                      metadata={"source": "bank_undo", "reversal_date": reversal_date})
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_undo.audit_log", firm_id=firm_id, txn_id=txn_id)
        try:
            timeline_service.log(client_id, "accounting", "Bank Transaction Undone",
                                 f"Posting reversed ({day_text(reversal_date)}); back in the queue", "warning",
                                 firm_id=firm_id, entity_type="bank_transaction",
                                 entity_id=txn_id, actor_id=actor_auth_id)       # the timeline's actor is the sign-in id (POST-A-377)
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_undo.timeline", firm_id=firm_id, txn_id=txn_id)

        return {"id": txn_id, "match_status": back_to, "reversal_journal_id": reversal_id,
                "reversal_date": reversal_date, "unsettled": unsettled,
                "credit_revoked": revoked}

    @staticmethod
    def _revoke_overpayment_credit(db, firm_id, client_id, txn_id, actor_id) -> Optional[dict]:
        """Take back whatever credit THIS transaction's overpayment granted.

        Found by source rather than recomputed: the excess depended on what was
        outstanding at the moment of posting, and re-deriving it now — after
        other payments may have landed — would revoke the wrong figure.

        Netted by outstanding_for_source, because post → undo → post → undo is
        an ordinary correction loop and each posting grants against the same
        transaction id. Taking the raw grant rows made the second undo try to
        revoke the first round's credit again.
        """
        from services.party_credit_service import party_credit_service
        grants = party_credit_service.outstanding_for_source(
            db, firm_id, client_id, "bank_overpayment", txn_id)
        if not grants:
            return None
        out = []
        for g in grants:
            out.append(party_credit_service.revoke_credit(
                db, firm_id, client_id, g["party_type"], g["party_id"],
                int(g["amount_paise"]), source_type="bank_overpayment", source_id=txn_id,
                created_by=actor_id, notes=f"Undo of bank transaction {txn_id}"))
        return {"revocations": len(out), "paise": sum(int(g["amount_paise"]) for g in grants)}

    def _release_a_line_already_undone(self, db, firm_id: str, txn: dict, je: dict, actor_auth_id: Optional[str]) -> Optional[dict]:
        """Put a line back in the queue when its entry has ALREADY been reversed, reversing and un-settling nothing a second time. None when
        the entry still stands, which is the ordinary undo's to answer.

        Before this, a line settled by a receipt that was then reversed could never leave the books: the undo refused it, telling the CA to
        cancel the receipt they had already cancelled. And where the bank RETURNED the cheque, the line is right as it stands: the bank
        showed the money in and then out, and another line is tied to the entry that undid this one. That is refused, in words, until the
        other line is undone."""
        txn_id, journal_id = txn["id"], txn.get("posted_journal_id")
        reversal = (db.table("journal_entries").select("id, entry_date").eq("firm_id", firm_id).eq("reversal_of", journal_id)
                    .limit(1).execute().data or [None])[0]
        if not reversal:
            return None
        other = (privileged_for(db).table("bank_transactions").select("id, transaction_date").eq("firm_id", firm_id)
                 .eq("client_id", txn["client_id"]).eq("posted_journal_id", reversal["id"]).limit(1).execute().data or [None])[0]
        if other:
            raise HTTPException(status_code=409, detail=(
                f"The bank returned this cheque, and the line of {day_text(other['transaction_date'])} is tied to the entry that undid it, so both lines are in the books as "
                "the statement shows them. If that is a mistake, undo that line first."))
        privileged_for(db).table("bank_transactions").update({
            "match_status": "unmatched", "posted_at": None, "posted_by": None, "posted_journal_id": None,
            "matched_entity_type": None, "matched_entity_id": None, "cheque_returned_on": None, "updated_at": _now(),
            "gst_rate_bps": None, "gst_is_interstate": False, "gst_credit_blocked_clause": None,
            "gst_place_of_supply": None, "gst_recipient_class": None, "gst_by_leg": False,
        }).eq("id", txn_id).eq("firm_id", firm_id).eq("match_status", "posted").execute()
        try:
            from services.audit_service import log_event
            log_event(firm_id, "bank_transaction", txn_id, "status_change", actor_id=actor_auth_id,
                      old_data={"match_status": "posted", "posted_journal_id": journal_id}, new_data={"match_status": "unmatched"},
                      metadata={"source": "bank_undo", "already_reversed_by": reversal["id"]})
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_undo.already_reversed_audit_log", firm_id=firm_id, txn_id=txn_id)
        return {"id": txn_id, "match_status": "unmatched", "reversal_journal_id": None, "already_reversed_by": reversal["id"]}

    def _unsettle(self, db, firm_id, txn, actor_auth_id=None) -> Optional[dict]:
        """Give the invoice or bill back what this transaction paid off.

        The allocation is NOT stored per transaction, so it is recovered as
        `min(this line's amount, what the document currently shows as paid)`.
        The clamp is the point: if part of that payment has already been
        unwound, or another correction reduced paid_paise, subtracting the full
        amount would drive it negative and make the document look overdue for
        money nobody owes.
        """
        cat, mt, mid = txn.get("category"), txn.get("matched_entity_type"), txn.get("matched_entity_id")
        client_id = txn.get("client_id")
        if not pmap.settles_document(cat, mt, mid):
            return None
        if mt == "sales_invoice":
            table, label_col = "client_sales_invoices", "invoice_no"
            extra, outstanding_fn = "total_paise, debit_note_paise, credited_paise", self._invoice_outstanding
        else:
            table, label_col = "purchase_bills", "bill_no"
            extra = "total_paise, net_payable_paise, credit_note_paise, debited_paise"
            outstanding_fn = self._bill_outstanding

        rows = (db.table(table).select(f"id, {label_col}, paid_paise, status, {extra}")
                .eq("id", mid).eq("firm_id", firm_id).eq("client_id", client_id)
                .limit(1).execute().data) or []
        if not rows:
            return None
        doc = rows[0]
        paid = int(doc.get("paid_paise") or 0)
        amount, _ = _amount(txn)
        give_back = min(int(amount), paid)
        if give_back <= 0:
            return {"entity": table, "label": doc.get(label_col), "reversed_paise": 0,
                    "status": doc.get("status"), "note": "nothing was allocated to this document"}
        new_paid = paid - give_back
        # Recomputed from the document's own figures: a partly-paid invoice that
        # this line topped up must go back to partially_paid, not to a state
        # saying nobody has paid anything.
        probe = dict(doc); probe["paid_paise"] = new_paid

        # BACK TO THE DOCUMENT'S OWN UNPAID STATE — 'issued' for an invoice,
        # 'received' for a bill. This said "unpaid", which NO table accepts:
        #     client_sales_invoices  draft | issued   | partially_paid | paid | cancelled
        #     purchase_bills         draft | received | partially_paid | paid | cancelled
        # so undoing a payment that cleared a document to zero violated the
        # status CHECK and came back as a 500. It had never worked for a line
        # that settled a document — the single-row Undo button failed the same
        # way; recording five at once is only what made it visible.
        #
        # WORSE THAN A FAILED CLICK. The journal reversal is written BEFORE this
        # runs, so each failure left a balanced reversal on the books with the
        # bank line still reading "posted" and the invoice still reading "paid":
        # the GL said the customer owes again, the sub-ledger said they had
        # paid. Five documents ended up in that state on a live firm.
        #
        # The mock-mode FakeDB has no CHECK constraints and accepted "unpaid"
        # happily, which is why 7,000 tests passed over it. The guard that
        # actually holds is test_bank_undo_status_vocabulary_pg.py: it reads the
        # allowed values out of the real schema.
        back_to_unpaid = "issued" if table == "client_sales_invoices" else "received"
        if new_paid <= 0:
            # A draft or cancelled document is not resurrected by an undo —
            # whatever it is, it is not "waiting to be paid".
            status = doc.get("status") if doc.get("status") in ("draft", "cancelled") else back_to_unpaid
        else:
            status = "paid" if outstanding_fn(probe) <= 0 else "partially_paid"
        actor = {"auth_user_id": actor_auth_id}
        update_header(
            db, table, mid, {"paid_paise": new_paid, "status": status, "updated_at": _now()},
            firm_id=firm_id, client_id=client_id, actor=actor,
            before={"paid_paise": paid, "status": doc.get("status")},
            reason="a bank posting was undone")
        return {"entity": table, "label": doc.get(label_col), "reversed_paise": give_back,
                "new_paid_paise": new_paid, "status": status}

    # ── Multi-invoice bank allocation ────────────────────────────────────────
    @staticmethod
    def _what_a_rupee_line_settles(db, rupees_paise: int, foreign_minor: int, currency: str, stated_rate, tds_paise: int) -> tuple[int, Any]:
        """(the amount the line settles, its rate). Against documents in rupees that is the line itself; against others, what the allocations come to in their
        currency and the rate the bank gave. `domain/banking/settle_abroad.py` says why the line's own figure is never read as an amount in that currency."""
        if currency == "INR":
            return rupees_paise, stated_rate
        from domain.currency import currency_service
        held = currency_service.get_currency(db, currency)
        if not held:
            raise HTTPException(status_code=422, detail=f"Unsupported currency: {currency}.")
        if tds_paise:
            raise HTTPException(status_code=422, detail=(
                f"Tax the customer withheld on a {currency} invoice is stated in {currency} and in rupees. Record the receipt under Receipts, which asks for both, then tie this "
                "bank line to it."))
        minor = int(held.get("minor_unit", 2))
        wrong = settle_abroad.problem(rupees_paise, foreign_minor, minor, currency, stated_rate)
        if wrong:
            raise HTTPException(status_code=422, detail=wrong)
        return foreign_minor, settle_abroad.rate_the_bank_gave(rupees_paise, foreign_minor, minor)

    def match_and_settle_multi(
        self, db, firm_id: str, txn_id: str, entity_type: str, allocations: list[dict],
        reference_no: Optional[str] = None, notes: Optional[str] = None,
        tds_paise: int = 0, currency: Optional[str] = None, exchange_rate=None,
        actor: Optional[dict] = None,
    ) -> dict:
        """Match ONE bank transaction to MULTIPLE sales invoices / purchase bills
        in a single settlement.

        Unlike the 1:1 flow (match -> post a DRAFT 'BANK-{txn_id}' journal ->
        approve -> settle_on_post, which settles the ALREADY-linked document
        separately from posting), this creates the REAL receipt / purchase_payment
        record with its own allocations — reusing receipt_service.create_receipt_core
        / purchase_payment_service.create_payment_core VERBATIM, so what the
        manual Receipts/Payments pages do applies here too, for both INR and
        foreign currency (create_receipt_core/create_payment_core auto-dispatch
        to their FX path when `currency` isn't INR): a RECEIPT, rupee or
        foreign, is one database transaction (settle_receipt_atomic; the
        foreign one since migration 781), and so is a vendor PAYMENT
        (settle_payment_atomic, migration 784, POST-A-575): the entry, the
        payment, each bill it settles and the allocations, together or not
        at all.

        Exactly ONE journal is posted — the receipt/payment's own — so the bank
        transaction is linked to IT (matched_entity_type='receipt' /
        'purchase_payment') rather than getting a second, separate
        'BANK-{txn_id}' journal; posting both would double-count the cash
        movement (the same class of gap that would exist if a bank transaction
        were 1:1-matched to an ALREADY-existing receipt/payment and then posted
        through the normal draft-journal flow).
        """
        txn = self._get_txn(db, firm_id, txn_id)
        raw_match_status = txn.get("match_status")
        if raw_match_status in ("posted", "matched") or txn.get("posted_journal_id"):
            raise HTTPException(status_code=409, detail="Transaction already matched/posted.")
        amount, is_credit = _amount(txn)
        if amount <= 0:
            raise HTTPException(status_code=422, detail="Transaction has zero amount.")
        if entity_type == "sales_invoice" and not is_credit:
            raise HTTPException(status_code=422,
                detail="A debit transaction (money leaving the bank) cannot settle sales invoices.")
        if entity_type == "purchase_bill" and is_credit:
            raise HTTPException(status_code=422,
                detail="A credit transaction (money arriving in the bank) cannot settle purchase bills.")
        if not allocations:
            raise HTTPException(status_code=422, detail="Select at least one invoice/bill to allocate.")

        client_id = txn["client_id"]
        total_alloc = sum(int(a["allocated_paise"]) for a in allocations)
        amount, exchange_rate = self._what_a_rupee_line_settles(db, amount, total_alloc, (currency or "INR").strip().upper(), exchange_rate, tds_paise)
        settlement_cap = amount + (tds_paise if entity_type == "sales_invoice" else 0)
        if total_alloc > settlement_cap:
            raise HTTPException(status_code=422,
                detail=(f"Total allocated ({amount_text(total_alloc, currency)}) exceeds the transaction amount"
                        f"{' plus the tax withheld' if entity_type == 'sales_invoice' and tds_paise else ''} "
                        f"({amount_text(settlement_cap, currency)})."))

        if entity_type == "sales_invoice":
            party_col, doc_table, alloc_key = "customer_id", "client_sales_invoices", "sales_invoice_id"
        else:
            party_col, doc_table, alloc_key = "vendor_id", "purchase_bills", "purchase_bill_id"

        doc_ids = [a["entity_id"] for a in allocations]
        docs = (privileged_for(db).table(doc_table).select(f"id, {party_col}")
                .in_("id", doc_ids).eq("firm_id", firm_id).eq("client_id", client_id).execute().data or [])
        found = {d["id"] for d in docs}
        missing = [d for d in doc_ids if d not in found]
        if missing:
            raise HTTPException(status_code=422,
                detail=f"Not part of this client's books: {', '.join(missing)}")
        party_ids = {d[party_col] for d in docs}
        if len(party_ids) != 1:
            raise HTTPException(status_code=422,
                detail="All selected invoices/bills must belong to the SAME customer/vendor — "
                       "a single bank transaction settles one party's documents.")
        party_id = party_ids.pop()

        # Concurrency guard (task #220): claim exclusive posting rights on this
        # transaction BEFORE creating the receipt/payment. Unlike the 1:1 post()
        # flow — naturally protected by _create_journal's deterministic
        # BANK-{txn_id} reference idempotency — this flow creates a REAL
        # receipt/payment with its own freshly-sequenced reference each call, so
        # two near-simultaneous calls that both read the txn as unmatched above
        # would otherwise both create one, double-posting the cash movement.
        # "matched" is the same real status bank_matching_service.match() already
        # uses for a linked-but-not-yet-posted transaction — no schema change.
        # A concurrent loser's CAS finds match_status already changed and gets
        # zero rows back.
        claim = (privileged_for(db).table("bank_transactions").update({
            "match_status": "matched", "updated_at": _now(),
        }).eq("id", txn_id).eq("firm_id", firm_id)
          .eq("match_status", raw_match_status)
          .is_("posted_journal_id", "null")
          .execute())
        if not claim.data:
            raise HTTPException(status_code=409, detail="Transaction already matched/posted.")

        date = str(txn["transaction_date"])[:10]
        # WHICH BANK THIS MONEY ACTUALLY MOVED THROUGH (ACC-03). The statement
        # line knows, and both payloads below were built without it — so
        # `domain/accounting/payment_account.resolve` fell through to the firm's
        # generic `%Bank%` ledger and a line PASSED from the queue and the same
        # line SETTLED against a document landed in two different ledgers. None
        # means unknown (a transaction with no statement, or a statement whose
        # account was removed) and is passed as such: the resolver falls back
        # exactly as it did before and says that it fell back.
        settled_from = self.bank_account_id_for(db, firm_id, txn)
        # WHAT TO PUT IN "UTR / cheque no." WHEN NOBODY TYPED ONE (BANK-28).
        # `bank_transactions.reference_no` comes from a COLUMN in the uploaded
        # file, and plenty of Indian statements have no such column — only a
        # narration. So a cheque settled from the queue carried no reference at
        # all, while `domain/banking/narration` had parsed the leaf number out
        # of that very narration. A cheque has no UTR and a UTR line has no
        # cheque number, so the two are alternatives rather than a list.
        #
        # ORDER: what the CALLER said, then what the FILE said, then what the
        # BANK PRINTED. The parse is a reading and never displaces an answer a
        # person or the statement gave.
        _n = parse_narration(txn.get("description"))
        settle_ref = (reference_no or txn.get("reference_no")
                      or _n.utr or _n.cheque_no or None)
        # The memo ticked for the voucher (POST-B-229) is the receipt's or the payment's own note where the caller wrote none; its
        # narration names the document's number, as every receipt's does.
        notes = notes or narrates(txn)
        alloc_payloads = [{alloc_key: a["entity_id"], "allocated_paise": int(a["allocated_paise"])} for a in allocations]

        try:
            if entity_type == "sales_invoice":
                from services import receipt_service
                data = {
                    "client_id": client_id, "customer_id": party_id, "receipt_date": date,
                    "amount_paise": amount, "tds_paise": tds_paise, "payment_mode": "bank",
                    "reference_no": settle_ref, "notes": notes,
                    "allocations": alloc_payloads,
                    "bank_account_id": settled_from,
                }
                if currency:
                    data["currency"] = currency
                if exchange_rate is not None:
                    data["exchange_rate"] = exchange_rate
                result = receipt_service.create_receipt_core(firm_id, data, actor or {}, db)
                new_entity_type, category = "receipt", "Customer Payment"
            else:
                from services import purchase_payment_service
                data = {
                    "client_id": client_id, "vendor_id": party_id, "payment_date": date,
                    "amount_paise": amount, "payment_mode": "bank",
                    "reference_no": settle_ref, "notes": notes,
                    "allocations": alloc_payloads,
                    "bank_account_id": settled_from,
                }
                if currency:
                    data["currency"] = currency
                if exchange_rate is not None:
                    data["exchange_rate"] = exchange_rate
                result = purchase_payment_service.create_payment_core(firm_id, data, actor or {}, db)
                new_entity_type, category = "purchase_payment", "Vendor Payment"
        except Exception:
            # Release the claim so a failed settlement (e.g. a 422 business-rule
            # rejection) doesn't leave the transaction permanently stuck
            # "matched" with no receipt/payment behind it — the CA can retry.
            privileged_for(db).table("bank_transactions").update({
                "match_status": raw_match_status, "updated_at": _now(),
            }).eq("id", txn_id).eq("firm_id", firm_id).eq("match_status", "matched").execute()
            raise

        journal_id = result.get("journal_entry_id")
        privileged_for(db).table("bank_transactions").update({
            "matched_entity_type": new_entity_type, "matched_entity_id": result["id"],
            "matched_by": (actor or {}).get("id"), "matched_at": _now(),
            "match_status": "posted", "posted_at": _now(), "posted_by": (actor or {}).get("id"),
            "posted_journal_id": journal_id, "category": category, "needs_review": False,
            "updated_at": _now(),
        }).eq("id", txn_id).eq("firm_id", firm_id).execute()

        try:
            timeline_service.log(
                client_id, "accounting", "Bank Transaction Matched (multi)",
                _matched_words(len(allocations), entity_type, new_entity_type, result.get("receipt_no") or result.get("payment_no")),
                "success", firm_id=firm_id, entity_type="bank_transaction",
                entity_id=txn_id, actor_id=(actor or {}).get("auth_user_id"),
            )
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="bank_match_multi.timeline", firm_id=firm_id, txn_id=txn_id)

        return {
            "id": txn_id, "match_status": "posted", "matched_entity_type": new_entity_type,
            "matched_entity_id": result["id"], "journal_entry_id": journal_id,
            "allocations_count": len(allocations), new_entity_type: result,
        }

    # ── B.3.1 queues ──────────────────────────────────────────────────────────
bank_posting_service = BankPostingService()
