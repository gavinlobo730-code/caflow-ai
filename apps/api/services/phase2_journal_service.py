"""
Phase 2 Auto-Journal Service.
Every transaction creates a balanced double-entry journal automatically.
No manual posting allowed for Phase 2 transactions.

IGST Act Sections 7 and 8: Intra-state supply → CGST + SGST; Inter-state → IGST.
IT Act Section 194C/194I/194J: TDS deducted at source on applicable payments.
"""
import os
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Mapping, Optional

from fastapi import HTTPException

# Multi-Currency Phase 2 — currency metadata + the authoritative in-kernel gate.
# Light imports only (policy + rate-type vocabulary); the ExchangeRateService and
# providers are imported lazily in exchange_rate_service() to keep the hot path light.
from core.ist_clock import _as_ist_date, month_end_date, ist_today
from domain.day_text import day_text
from services import control_ledger_service, income_ledger
from services.ledger_door import carry_over_rpc, ledger_rpc
from core.db_paging import fetch_all
from core.observability import capture_posting_failure
from domain.currency.lines_in_rupees import in_rupees
from domain.currency.policy import BASE_CURRENCY, CurrencyPolicy
from domain.accounting import centre_legs, control_accounts, journal_figures, journal_source as JS
from domain.accounting.journal_parties import NAMES as LINE_NAMES
from domain.accounting.ledger_choice import LedgerError
from domain.accounting.voucher_numbers import cited_as
from domain.gst import note_blocked_credit, tax_control_accounts
from domain.sales import issue_readiness
from domain.tds.provisions import salary_words, section_words
from domain.currency.rate_types import DEFAULT_RATE_TYPE, is_valid_rate_type
from core.db_provider import privileged_for

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.phase2_journal")


def _is_unique_violation(err: Exception) -> bool:
    """True when a Postgres/PostgREST error is a unique-constraint violation (23505).
    Used so the kernel can treat a concurrent duplicate insert as idempotent."""
    s = str(err).lower()
    return "23505" in s or "duplicate key" in s or "already exists" in s


def purchase_bill_journal_ref(bill_id: str) -> str:
    """System-unique journal reference for a purchase bill's postings.

    _create_journal's idempotency key is (firm, client, reference_no,
    entry_date) — and purchase-bill journals used the VENDOR-assigned
    bill_no as reference_no, which has no uniqueness constraint anywhere:
    two different vendors can both send "INV-101" dated the same day for the
    same client, and the second bill's journal silently deduped onto the
    first bill's (its expense/ITC/AP never posted, and cancelling the second
    bill reversed the FIRST bill's journal). A blank bill_no ("") collided
    the same way, and a bill_no matching one of the client's own sales
    invoice numbers deduped cross-document. The bill's own id IS unique, so
    the journal reference derives from it; the vendor's bill number stays in
    the narration for the human reading the journal."""
    return f"PB-{str(bill_id)[:8].upper()}"


from domain.accounting.payment_account import resolve_payment_account
from domain.fixed_assets import value as fixed_asset_value
from domain.fixed_assets.asset_ledger import (
    SHARED_ACCUMULATED_PATTERN, AccumulatedLedgerUnavailable, accumulated_account_pointer, ledger_pattern,
)


def _sqlstate_of(error: Exception) -> str | None:
    """The five-character SQLSTATE the driver kept on `error` (its `code`, or the `code` of the dict PostgREST puts in `args`), or None.
    Read from the error and not searched for in its text, where a paise figure or a number could contain the digits."""
    code = getattr(error, "code", None)
    if not code and error.args and isinstance(error.args[0], dict):
        code = error.args[0].get("code")
    return str(code) if code else None


class Phase2JournalService:
    """Auto-journal service for Phase 2 transaction types."""

    # ------------------------------------------------------------------ #
    #  Public Methods                                                       #
    # ------------------------------------------------------------------ #

    def journal_for_sales_invoice(
        self, invoice: dict, firm_id: str, client_id: str, *, issue_at: Optional[str] = None, created_by: Optional[str] = None
    ) -> Optional[str]:
        """
        Create journal entry for a posted sales invoice.
        Dr Trade Receivables = total_paise
        Cr Sales Revenue     = taxable_amount_paise
        Cr GST Output (CGST/SGST/IGST) as applicable — per-head accounts.
        Cr Compensation Cess Payable = cess_paise (its own ledger — GST
           (Compensation to States) Act 2017 s.8 with s.11(2), proviso).
        CGST Act §9: GST on taxable outward supplies.
        IGST Act §§7-8: Intra-state → CGST+SGST; Inter-state → IGST.

        `issue_at` (POST-A-092) is the instant a DRAFT invoice is being issued: the entry is then posted and the invoice marked issued,
        linked to the entry, in one transaction (migration 577), and raises `journal_figures.InvoiceNoLongerADraft` when the invoice
        was no longer a draft by the time the database locked it. Left unset, the entry is posted alone, as for a repost.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_sales_invoice: %s", invoice.get("invoice_no"))
            return None

        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            lines = self.sales_invoice_lines(db, invoice, firm_id, client_id)

            _ccy = self._currency_kwargs(db, invoice, firm_id, client_id, lines)
            customer_name = self._party_name(
                db, firm_id, client_id, "customers", invoice.get("customer_id"), "customer"
            )
            return self._create_journal(
                created_by=created_by,
                db=db,
                firm_id=firm_id,
                client_id=client_id,
                entry_date=invoice.get("invoice_date", str(ist_today())),
                reference_no=invoice["invoice_no"],
                narration=f"Sales invoice {invoice['invoice_no']} to {customer_name} — CGST Act §9",
                entry_type="Sales",
                lines=lines,
                source_type=JS.SALES_INVOICE, source_id=invoice.get("id"),
                # An issue that failed after posting leaves this entry behind with the invoice still a draft; the draft may have been
                # changed since, so the entry is reused only if it carries these very figures (POST-A-092).
                must_match=f"invoice {invoice['invoice_no']}",
                issues_invoice=({"invoice_id": invoice["id"], "issued_at": issue_at} if issue_at else None),
                **_ccy,
            )
        except (journal_figures.InvoiceNoLongerADraft, journal_figures.AtomicIssueNotInstalled,
                journal_figures.InvoiceBillsMoreThanItsOrder):
            raise
        except ValueError:
            # Re-raise account resolution and balance errors so the router returns 422
            raise
        except Exception as e:
            # Align with journal_for_receipt / journal_for_purchase_payment (F7/R2.9):
            # do NOT swallow unexpected errors into a None "silent failure" — re-raise
            # so the caller surfaces a real error (and logs the traceback) instead of a
            # misleading generic "journal posting failed". Validation errors keep their
            # existing actionable behaviour via the ValueError branch above.
            _logger.error("journal_for_sales_invoice error: %s", e, exc_info=True)
            raise

    def sales_invoice_lines(self, db, invoice: dict, firm_id: str, client_id: str) -> list[dict]:
        """The double-entry lines `journal_for_sales_invoice` posts for this invoice, built and not posted. Raises ValueError, as the
        posting does, when an account it needs cannot be found. The one place the lines are made, so the pre-flight that asks whether
        an entry left by an earlier issue still matches compares what the issue would post and not a copy of it (POST-A-092)."""
        receivables_id = self._find_account(
            db, firm_id, client_id, "%Trade Receivable%", system_key="ar"
        )
        sales_id = self._find_account(
            db, firm_id, client_id, "%Sales%", system_key="revenue"
        )

        lines = [
            {
                "account_id": receivables_id,
                "debit_paise": invoice["total_paise"],
                "credit_paise": 0,
                "narration": "Trade receivable on sale",
            },
            # Each ledger its lines name, its share (POST-B-177); a line that names none is the Sales ledger's. And each cost centre its own (POST-A-965).
            *({"account_id": leg.account, "cost_centre_id": leg.centre, "debit_paise": 0, "credit_paise": value, "narration": "Sales revenue"}
              for leg, value in income_ledger.legs_of(invoice, sales_id, lambda: db.table("client_sales_invoice_lines").select("id, income_account_id, cost_centre_id, taxable_amount_paise").eq("sales_invoice_id", invoice["id"])).items()),
        ]

        # IGST Act §§7-8: separate posting per GST head so each head hits its own ledger.
        # Falls back to combined %GST Output% for standard single-account charts.
        if invoice.get("cgst_paise", 0) > 0:
            cgst_id = self._find_account(
                db, firm_id, client_id, "%GST Output%", system_key="gst_cgst"
            )
            lines.append({
                "account_id": cgst_id,
                "debit_paise": 0,
                "credit_paise": invoice["cgst_paise"],
                "narration": "CGST output tax payable",
            })
        if invoice.get("sgst_paise", 0) > 0:
            sgst_id = self._find_account(
                db, firm_id, client_id, "%GST Output%", system_key="gst_sgst"
            )
            lines.append({
                "account_id": sgst_id,
                "debit_paise": 0,
                "credit_paise": invoice["sgst_paise"],
                "narration": "SGST output tax payable",
            })
        if invoice.get("igst_paise", 0) > 0:
            igst_id = self._find_account(
                db, firm_id, client_id, "%GST Output%", system_key="gst_igst"
            )
            lines.append({
                "account_id": igst_id,
                "debit_paise": 0,
                "credit_paise": invoice["igst_paise"],
                "narration": "IGST output tax payable",
            })

        # GST compensation cess — its OWN liability ledger, never the GST
        # Output account. GST (Compensation to States) Act 2017 s.11(2),
        # proviso: credit of this cess "shall be utilised only towards
        # payment of cess". Booking it into GST Output would put it where
        # the s.49(5) set-off can reach it in the books, asserting an
        # offset the electronic credit ledger will not perform.
        if invoice.get("cess_paise", 0) > 0:
            cess_id = self._find_account(
                db, firm_id, client_id, "%Compensation Cess Payable%",
                system_key="gst_cess_output",
            )
            lines.append({
                "account_id": cess_id,
                "debit_paise": 0,
                "credit_paise": invoice["cess_paise"],
                "narration": "Compensation cess payable — Compensation Act s.8",
            })

        # Invoice-level round-off — post the nearest-₹1 adjustment to the
        # 'Round Off' ledger so Dr Trade Receivables (the rounded total) balances
        # Cr Revenue + Cr GST. CGST Act §15: taxable value & GST are unchanged;
        # this line only carries the rounding of the invoice total.
        round_off_paise = int(invoice.get("round_off_paise", 0) or 0)
        if round_off_paise != 0:
            round_off_id = self._find_account(
                db, firm_id, client_id, "%Round Off%", system_key="round_off"
            )
            if round_off_paise > 0:
                # Rounded up: extra credit (rounding gain) balances the higher AR.
                lines.append({
                    "account_id": round_off_id,
                    "debit_paise": 0,
                    "credit_paise": round_off_paise,
                    "narration": "Invoice round-off",
                })
            else:
                # Rounded down: debit (rounding expense) balances the lower AR.
                lines.append({
                    "account_id": round_off_id,
                    "debit_paise": -round_off_paise,
                    "credit_paise": 0,
                    "narration": "Invoice round-off",
                })

        return lines

    def entry_left_behind_problem(self, db, firm_id: str, client_id: str, invoice: dict) -> Optional[str]:
        """The sentence for an entry already in the ledger under this invoice's number and date, or belonging to this invoice by its
        source, that the draft no longer matches (usually one an earlier issue left, POST-A-092), or None. Asked by the pre-flight, so
        the CA reads it BEFORE the click; the posting asks the same question itself and refuses, so a change between the two requests
        is still caught.

        None when nothing is there (which costs two reads of the ledger and no chart-of-accounts lookup: the lines the issue would post
        are built only when an entry is found to compare them with), when what is there carries the very lines the issue would post (the
        retry then links it), when an account the posting needs cannot be found (the chart-of-accounts blocker says that), and when the
        ledger could not be read: a pre-flight is a reading and not a gate, so on a failed read it says nothing, where the posting
        refuses. Reads only; writes nothing. An unexpected failure is reported and answered with None, because the issue itself refuses on
        the same question."""
        number = invoice.get("invoice_no")
        if _USE_MOCK or not number:
            return None
        try:
            self._live_entry_for(
                db, firm_id=firm_id, client_id=client_id, entry_date=invoice.get("invoice_date") or str(ist_today()),
                reference_no=number, lines=lambda: self.sales_invoice_lines(db, invoice, firm_id, client_id),
                must_match=f"invoice {number}", source_type=JS.SALES_INVOICE, source_id=invoice.get("id"), entry_type="Sales")
        except journal_figures.EntryCannotBeReused as refusal:
            return None if refusal.unreadable else str(refusal)
        except ValueError:
            # An account the posting needs is not in the chart: the chart-of-accounts blocker says that (docstring), and this pre-flight adds nothing.
            return None
        except Exception as e:
            capture_posting_failure(e, operation="entry_left_behind_problem", firm_id=firm_id, client_id=client_id)
            return None
        return None

    def missing_accounts_for_sales_invoice(self, db, firm_id: str, client_id: str, invoice: dict) -> list[str]:
        """Labels of the ledger accounts `journal_for_sales_invoice` would fail to find for this invoice, in its order; empty when it
        would find them all (POST-A-125).

        Asked through the SAME `_find_account` the posting uses and for the accounts `issue_readiness.required_accounts` names, which
        `tests/test_the_issue_preflight_asks_for_the_accounts_the_posting_looks_up.py` holds identical to the posting's own lookups, so
        a pre-flight that says "ready" cannot be refused by an account the posting then goes looking for. Writes nothing."""
        if _USE_MOCK:
            return []
        missing: list[str] = []
        for account in issue_readiness.required_accounts(invoice):
            try:
                self._find_account(db, firm_id, client_id, account.pattern, system_key=account.system_key)
            except ValueError:
                missing.append(account.label)
        return missing

    def receipt_journal_lines(self, db, receipt: dict, firm_id: str, client_id: str) -> list[dict]:
        """Build (but do not post) the double-entry lines for a receipt:
        Dr Bank Account      = amount_paise (cash received)
        Dr TDS Receivable    = tds_paise    (the tax the customer deducted, IT Act §199)
        Cr Trade Receivables = amount_paise + tds_paise (total settlement)
        The invoice can be fully settled even when cash < invoice value because the
        TDS portion is recorded as a receivable (claimable against the firm's IT,
        reconcilable to 26AS/AIS).

        R2.12: extracted out of journal_for_receipt so services/receipt_service.py's
        settle_receipt_atomic path (which posts the journal, the receipt row, and
        every allocation in ONE database transaction) can resolve the same GL
        accounts and build the same lines without going through the separate
        post_journal_atomic RPC journal_for_receipt itself still uses.

        Adversarial-review correction: create_foreign_receipt (the multi-currency
        receipt path) does NOT call this — it builds its own FX-aware lines
        inline (services/receipt_service.py) and, since migration 781
        (POST-A-095), hands them to the same settle_receipt_atomic function a
        rupee receipt uses; it no longer posts through _create_journal.
        journal_for_receipt (and this helper, transitively) is only
        reached via create_receipt_core's mock branch and its no-.rpc
        test-double fallback — never in production, where .rpc is always
        available and the atomic path above is always taken.
        """
        cash_paise = int(receipt["amount_paise"])
        tds_paise  = int(receipt.get("tds_paise", 0) or 0)
        # What the receipt writes off, books-only (POST-B-172): a debit to Bad Debts or Discount Allowed, and part of what it settles.
        writeoff_paise = int(receipt.get("writeoff_paise", 0) or 0)
        settlement = cash_paise + tds_paise + writeoff_paise

        # THE LEDGER THE MONEY ACTUALLY WENT INTO, not a firm-wide guess.
        # This was `_find_account(..., "%Bank%", system_key="bank")`, which
        # ignored both the bank account the CA chose and payment_mode='cash' —
        # so a cash receipt debited Bank and a client with three banks had every
        # receipt land in one ledger. See domain/accounting/payment_account.py.
        paid_into = resolve_payment_account(
            db, firm_id=firm_id, client_id=client_id,
            bank_account_id=receipt.get("bank_account_id"),
            payment_mode=receipt.get("payment_mode"),
            find_account=self._find_account)
        bank_id        = paid_into.account_id
        receivables_id = self._find_account(
            db, firm_id, client_id, "%Trade Receivable%", system_key="ar"
        )

        lines = [
            {
                "account_id": bank_id,
                "debit_paise": cash_paise,
                "credit_paise": 0,
                "narration": ("Cash received from customer"
                              if paid_into.source == "cash"
                              else "Bank receipt from customer"),
            },
        ]
        if tds_paise > 0:
            tds_recv_id = self._find_account(
                db, firm_id, client_id, "%TDS Receivable%", system_key="tds_receivable"
            )
            lines.append({
                "account_id": tds_recv_id,
                "debit_paise": tds_paise,
                "credit_paise": 0,
                "narration": "TDS deducted by the customer — receivable",
            })
        if writeoff_paise > 0:
            # No GST line: a write-off at settlement does not change the supply or the tax declared on it (a CGST s.34 credit note
            # does, and is a separate document). The ledger is found as the others are, by name on the client's chart.
            bad_debt = receipt.get("writeoff_kind") == "bad_debt"
            writeoff_id = self._find_account(
                db, firm_id, client_id, "%Bad Debts%" if bad_debt else "%Discount Allowed%",
                system_key="bad_debts" if bad_debt else "discount_allowed",
            )
            lines.append({
                "account_id": writeoff_id,
                "debit_paise": writeoff_paise,
                "credit_paise": 0,
                "narration": "Written off as a bad debt" if bad_debt else "Discount allowed at settlement",
            })
        lines.append({
            "account_id": receivables_id,
            "debit_paise": 0,
            "credit_paise": settlement,
            "narration": ("Trade receivable cleared (cash + TDS + written off)" if writeoff_paise > 0
                          else "Trade receivable cleared (cash + TDS)"),
        })
        return lines

    def journal_for_receipt(
        self, receipt: dict, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """Build the receipt's journal lines and post them via post_journal_atomic
        (the single-document atomic path — see receipt_journal_lines' docstring for
        why the line-building is factored out, and for which callers actually
        reach this function in production — create_foreign_receipt is NOT one of
        them). The plain-INR path posts through settle_receipt_atomic instead
        (services/receipt_service.py), which folds this same journal into the
        receipt+allocations transaction."""
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_receipt: %s", receipt.get("receipt_no"))
            return None

        try:
            from core.supabase_client import get_supabase
            db = get_supabase()
            lines = self.receipt_journal_lines(db, receipt, firm_id, client_id)
            _ccy = self._currency_kwargs(db, receipt, firm_id, client_id, lines)
            return self._create_journal(
                created_by=created_by,
                db=db,
                firm_id=firm_id,
                client_id=client_id,
                entry_date=receipt.get("receipt_date", str(ist_today())),
                reference_no=receipt["receipt_no"],
                narration=f"Receipt {receipt['receipt_no']} from customer",
                entry_type="Receipt",
                lines=lines,
                source_type="receipt", source_id=receipt.get("id"),
                **_ccy,
            )
        except ValueError:
            raise
        except Exception as e:
            # F7: do NOT swallow. A receipt settles AR, so a silently-dropped
            # journal would leave settled AR with no GL entry. Re-raise so the
            # caller aborts before (or rolls back) the AR mutation.
            _logger.error("journal_for_receipt error: %s", e)
            raise

    def journal_for_credit_note(
        self, cn: dict, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """
        Dr Sales Returns (Sales Revenue account) = taxable_amount_paise
        Dr GST Output Tax Payable (CGST/SGST/IGST) — per-head accounts
        Dr Compensation Cess Payable = cess_paise (its own ledger, migration 615)
        Cr Trade Receivables = total_paise
        CGST Act §34: Credit notes for reduction in taxable value.
        IGST Act §§7-8: Intra-state → CGST+SGST; Inter-state → IGST.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_credit_note: %s", cn.get("credit_note_no"))
            return None

        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            sales_id = self._find_account(
                db, firm_id, client_id, "%Sales%", system_key="revenue"
            )
            receivables_id = self._find_account(
                db, firm_id, client_id, "%Trade Receivable%", system_key="ar"
            )

            # Taken back from the ledgers the lines name, which are the invoice's own unless a line says otherwise (POST-B-177).
            lines = [
                {"account_id": leg.account, "cost_centre_id": leg.centre, "debit_paise": value, "credit_paise": 0, "narration": "Sales returns — credit note"}
                for leg, value in income_ledger.legs_of(cn, sales_id, lambda: db.table("credit_note_lines").select("id, income_account_id, cost_centre_id, taxable_amount_paise").eq("credit_note_id", cn["id"])).items()
            ]

            # CGST Act §34: per-head GST reversal matches the original posting heads.
            if cn.get("cgst_paise", 0) > 0:
                cgst_id = self._find_account(
                    db, firm_id, client_id, "%GST Output%", system_key="gst_cgst"
                )
                lines.append({
                    "account_id": cgst_id,
                    "debit_paise": cn["cgst_paise"],
                    "credit_paise": 0,
                    "narration": "CGST output tax reversed",
                })
            if cn.get("sgst_paise", 0) > 0:
                sgst_id = self._find_account(
                    db, firm_id, client_id, "%GST Output%", system_key="gst_sgst"
                )
                lines.append({
                    "account_id": sgst_id,
                    "debit_paise": cn["sgst_paise"],
                    "credit_paise": 0,
                    "narration": "SGST output tax reversed",
                })
            if cn.get("igst_paise", 0) > 0:
                igst_id = self._find_account(
                    db, firm_id, client_id, "%GST Output%", system_key="gst_igst"
                )
                lines.append({
                    "account_id": igst_id,
                    "debit_paise": cn["igst_paise"],
                    "credit_paise": 0,
                    "narration": "IGST output tax reversed",
                })

            # Compensation cess reversed to its OWN liability, the ledger the invoice
            # credited (Compensation Act s.11(2) proviso: this cess is never set off
            # against GST). `total_paise` includes it (migration 615), so a note that
            # carries cess and no leg for it would not balance.
            if int(cn.get("cess_paise") or 0) > 0:
                lines.append({
                    "account_id": self._find_account(
                        db, firm_id, client_id, "%Compensation Cess Payable%",
                        system_key="gst_cess_output"),
                    "debit_paise": int(cn["cess_paise"]),
                    "credit_paise": 0,
                    "narration": "Compensation cess reversed — Compensation Act s.8",
                })

            lines.append({
                "account_id": receivables_id,
                "debit_paise": 0,
                "credit_paise": cn["total_paise"],
                "narration": "Trade receivable reduced by credit note",
            })

            return self._create_journal(
                created_by=created_by,
                db=db,
                firm_id=firm_id,
                client_id=client_id,
                entry_date=cn.get("credit_note_date", str(ist_today())),
                reference_no=cn["credit_note_no"],
                narration=f"Credit note {cn['credit_note_no']} — CGST Act §34",
                entry_type="Journal",
                lines=lines,
                source_type=JS.CREDIT_NOTE, source_id=cn.get("id"),
            )
        except ValueError:
            raise
        except Exception as e:
            # task #103: align with journal_for_sales_invoice (F7/R2.9) — do not
            # swallow unexpected errors into a None "silent failure"; re-raise so
            # the caller surfaces a real error instead of a misleading generic one.
            _logger.error("journal_for_credit_note error: %s", e, exc_info=True)
            raise

    def journal_for_debit_note(
        self, dn: dict, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """
        Vendor-side purchase return (mirror of the credit note on the AP side):
        Dr Trade Payables      = total_paise         (we owe the vendor less)
        Cr Purchases/Expense   = taxable_amount_paise (reverse the expense)
        Cr GST Input Tax Credit (CGST/SGST/IGST)     (reverse the ITC claimed)
        Cr Compensation Cess Input Credit = cess_paise (its own ledger, migration 615)
        CGST Act §34: debit notes for reduction in value/tax.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_debit_note: %s", dn.get("debit_note_no"))
            return None

        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            payables_id = self._find_account(
                db, firm_id, client_id, "%Trade Payable%", system_key="ap"
            )
            purchases_id = self._find_account(db, firm_id, client_id, "%Purchase%")

            # CGST Act s.17(5) (POST-A-459, migration 685): the tax on a line marked blocked was never credit, so the bill put it on
            # the cost; the note takes it back off the cost, and the credit ledgers move by the creditable tax only, as the bill's did.
            blocked = note_blocked_credit.blocked_of(dn)
            lines = [{
                "account_id": payables_id,
                "debit_paise": dn["total_paise"],
                "credit_paise": 0,
                "narration": "Trade payable reduced by debit note",
            }, *({"account_id": leg.account, "cost_centre_id": leg.centre, "debit_paise": 0, "credit_paise": value, "narration": "Purchase returns — debit note"}
                 for leg, value in centre_legs.in_one_ledger(self._purchase_note_lines(dn, lambda note: db.table("debit_note_lines").select("id, cost_centre_id, taxable_amount_paise, itc_eligible, cgst_paise, sgst_paise, igst_paise, cess_paise").eq("debit_note_id", note)), purchases_id,
                                                             int(dn["taxable_amount_paise"]) + sum(blocked.values())).items())]
            lines += self.input_tax_lines(
                db, firm_id, client_id, {h: int(dn.get(f"{h.lower()}_paise") or 0) - blocked[h.lower()] for h in tax_control_accounts.INPUT_HEAD_KEYS},
                side="credit_paise", narration="GST input tax credit reversed")
            # The cess credit the bill took goes back to its OWN asset (Compensation
            # Act s.11(2) proviso), the ledger the bill debited; a blocked line's cess was cost.
            cess_reversed = int(dn.get("cess_paise") or 0) - blocked["cess"]
            if cess_reversed > 0:
                lines.append({
                    "account_id": self._find_account(
                        db, firm_id, client_id, "%Compensation Cess Input%",
                        system_key="gst_cess_input"),
                    "debit_paise": 0,
                    "credit_paise": cess_reversed,
                    "narration": "Compensation cess input credit reversed — Compensation Act s.8",
                })

            return self._create_journal(
                created_by=created_by,
                db=db,
                firm_id=firm_id,
                client_id=client_id,
                entry_date=dn.get("debit_note_date", str(ist_today())),
                reference_no=dn["debit_note_no"],
                narration=f"Debit note {dn['debit_note_no']} — CGST Act §34",
                entry_type="Journal",
                lines=lines,
                source_type=JS.DEBIT_NOTE, source_id=dn.get("id"),
            )
        except ValueError:
            raise
        except Exception as e:
            # task #103: align with journal_for_sales_invoice (F7/R2.9) — see
            # journal_for_credit_note's comment above.
            _logger.error("journal_for_debit_note error: %s", e, exc_info=True)
            raise

    def journal_for_sales_debit_note(
        self, dn: dict, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """
        Sales-side value/tax INCREASE — the mirror image of journal_for_credit_note:
        Dr Trade Receivables    = total_paise         (customer owes us MORE)
        Cr Sales Revenue        = taxable_amount_paise (additional revenue)
        Cr GST Output Tax Payable (CGST/SGST/IGST) — per-head accounts
        Cr Compensation Cess Payable = cess_paise (its own ledger, migration 615)
        CGST Act §34(3): debit notes for an increase in taxable value or tax charged.
        IGST Act §§7-8: Intra-state → CGST+SGST; Inter-state → IGST.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_sales_debit_note: %s", dn.get("debit_note_no"))
            return None

        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            receivables_id = self._find_account(
                db, firm_id, client_id, "%Trade Receivable%", system_key="ar"
            )
            sales_id = self._find_account(
                db, firm_id, client_id, "%Sales%", system_key="revenue"
            )

            lines = [{
                "account_id": receivables_id,
                "debit_paise": dn["total_paise"],
                "credit_paise": 0,
                "narration": "Trade receivable increased by debit note",
            }, *({"account_id": leg.account, "cost_centre_id": leg.centre, "debit_paise": 0, "credit_paise": value, "narration": "Additional sales — debit note"}
                 for leg, value in income_ledger.legs_of(dn, sales_id, lambda: db.table("sales_debit_note_lines").select("id, income_account_id, cost_centre_id, taxable_amount_paise").eq("debit_note_id", dn["id"])).items())]

            if dn.get("cgst_paise", 0) > 0:
                cgst_id = self._find_account(
                    db, firm_id, client_id, "%GST Output%", system_key="gst_cgst"
                )
                lines.append({
                    "account_id": cgst_id,
                    "debit_paise": 0,
                    "credit_paise": dn["cgst_paise"],
                    "narration": "CGST output tax — additional",
                })
            if dn.get("sgst_paise", 0) > 0:
                sgst_id = self._find_account(
                    db, firm_id, client_id, "%GST Output%", system_key="gst_sgst"
                )
                lines.append({
                    "account_id": sgst_id,
                    "debit_paise": 0,
                    "credit_paise": dn["sgst_paise"],
                    "narration": "SGST output tax — additional",
                })
            if dn.get("igst_paise", 0) > 0:
                igst_id = self._find_account(
                    db, firm_id, client_id, "%GST Output%", system_key="gst_igst"
                )
                lines.append({
                    "account_id": igst_id,
                    "debit_paise": 0,
                    "credit_paise": dn["igst_paise"],
                    "narration": "IGST output tax — additional",
                })
            # Additional compensation cess, to its OWN liability (Compensation Act
            # s.11(2) proviso), as the invoice's own cess was.
            if int(dn.get("cess_paise") or 0) > 0:
                lines.append({
                    "account_id": self._find_account(
                        db, firm_id, client_id, "%Compensation Cess Payable%",
                        system_key="gst_cess_output"),
                    "debit_paise": 0,
                    "credit_paise": int(dn["cess_paise"]),
                    "narration": "Compensation cess payable — additional, Compensation Act s.8",
                })

            return self._create_journal(
                created_by=created_by,
                db=db,
                firm_id=firm_id,
                client_id=client_id,
                entry_date=dn.get("debit_note_date", str(ist_today())),
                reference_no=dn["debit_note_no"],
                narration=f"Sales debit note {dn['debit_note_no']} — CGST Act §34(3)",
                entry_type="Journal",
                lines=lines,
                source_type=JS.SALES_DEBIT_NOTE, source_id=dn.get("id"),
            )
        except ValueError:
            raise
        except Exception as e:
            # task #103: align with journal_for_sales_invoice (F7/R2.9) — see
            # journal_for_credit_note's comment above.
            _logger.error("journal_for_sales_debit_note error: %s", e, exc_info=True)
            raise

    def journal_for_purchase_credit_note(
        self, cn: dict, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """
        Purchase-side value/tax INCREASE — the mirror image of journal_for_debit_note
        (a vendor undercharged us; we owe them more):
        Dr Purchases/Expense   = taxable_amount_paise (additional expense)
        Dr GST Input Tax Credit (CGST/SGST/IGST)      (additional ITC claimed)
        Dr Compensation Cess Input Credit = cess_paise (its own ledger, migration 615)
        Cr Trade Payables      = total_paise           (we owe the vendor more)
        CGST Act §34(3): debit notes for an increase in value/tax — issued by the
        vendor; this is our own AP-side record of it, mirroring how the existing
        Purchase Debit Note already records the vendor's §34(1) reduction.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_purchase_credit_note: %s", cn.get("credit_note_no"))
            return None

        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            payables_id = self._find_account(
                db, firm_id, client_id, "%Trade Payable%", system_key="ap"
            )
            purchases_id = self._find_account(db, firm_id, client_id, "%Purchase%")

            # CGST Act s.17(5) (POST-A-459, migration 685): the tax on a line marked blocked is cost, as on the bill, and only the
            # creditable tax reaches the credit ledgers.
            blocked = note_blocked_credit.blocked_of(cn)
            lines = [{"account_id": leg.account, "cost_centre_id": leg.centre, "debit_paise": value, "credit_paise": 0, "narration": "Additional purchases — credit note"}
                     for leg, value in centre_legs.in_one_ledger(self._purchase_note_lines(cn, lambda note: db.table("purchase_credit_note_lines").select("id, cost_centre_id, taxable_amount_paise, itc_eligible, cgst_paise, sgst_paise, igst_paise, cess_paise").eq("credit_note_id", note)), purchases_id,
                                                                 int(cn["taxable_amount_paise"]) + sum(blocked.values())).items()]
            lines += self.input_tax_lines(
                db, firm_id, client_id, {h: int(cn.get(f"{h.lower()}_paise") or 0) - blocked[h.lower()] for h in tax_control_accounts.INPUT_HEAD_KEYS},
                side="debit_paise", narration="GST input tax credit — additional")
            # Additional cess credit, to its OWN asset (Compensation Act s.11(2)
            # proviso), as the bill's own cess credit was; a blocked line's cess is cost.
            cess_claimed = int(cn.get("cess_paise") or 0) - blocked["cess"]
            if cess_claimed > 0:
                lines.append({
                    "account_id": self._find_account(
                        db, firm_id, client_id, "%Compensation Cess Input%",
                        system_key="gst_cess_input"),
                    "debit_paise": cess_claimed,
                    "credit_paise": 0,
                    "narration": "Compensation cess input credit — additional, Compensation Act s.8",
                })
            lines.append({
                "account_id": payables_id,
                "debit_paise": 0,
                "credit_paise": cn["total_paise"],
                "narration": "Trade payable increased by credit note",
            })

            return self._create_journal(
                created_by=created_by,
                db=db,
                firm_id=firm_id,
                client_id=client_id,
                entry_date=cn.get("credit_note_date", str(ist_today())),
                reference_no=cn["credit_note_no"],
                narration=f"Purchase credit note {cn['credit_note_no']} — CGST Act §34(3)",
                entry_type="Journal",
                lines=lines,
                source_type=JS.PURCHASE_CREDIT_NOTE, source_id=cn.get("id"),
            )
        except ValueError:
            raise
        except Exception as e:
            # task #103: align with journal_for_sales_invoice (F7/R2.9) — see
            # journal_for_credit_note's comment above.
            _logger.error("journal_for_purchase_credit_note error: %s", e, exc_info=True)
            raise

    @staticmethod
    def _purchase_note_lines(note: dict, lines_of: Callable[[str], Any]) -> list[dict]:
        """What a purchase note's lines cost and the centre each names; none for a note with no id."""
        return fetch_all(lambda: lines_of(note["id"]), label="phase2_journal.purchase_note_lines") if note.get("id") else []

    def _bill_round_off(self, db, firm_id: str, client_id: str, round_off_paise: int) -> list[dict]:
        if not round_off_paise:
            return []
        return [{"account_id": self._find_account(db, firm_id, client_id, "%Round Off%", system_key="round_off"),
                 "debit_paise": max(round_off_paise, 0), "credit_paise": max(-round_off_paise, 0), "narration": "Round-off on the supplier's bill"}]

    def journal_for_purchase_bill(
        self, bill: dict, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """
        Dr Purchases/Expense account = taxable_amount_paise
        Dr GST Input Tax Credit (CGST/SGST/IGST) as applicable
        Dr Compensation Cess Input Credit = creditable cess (its own ledger —
           GST (Compensation to States) Act 2017 s.11(2), proviso)
        Cr Trade Payables = net_payable_paise  (total - tds)
        Cr TDS Payable    = tds_paise (if >0)
        IT Act §194C/194I/194J: TDS deducted at source.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_purchase_bill: %s", bill.get("bill_no"))
            return None

        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            # Expense / purchases account — prefer explicit account, else resolve by name
            if bill.get("expense_account_id"):
                purchases_id = bill["expense_account_id"]
            else:
                purchases_id = self._find_account(db, firm_id, client_id, "%Purchase%")

            payables_id = self._find_account(
                db, firm_id, client_id, "%Trade Payable%", system_key="ap"
            )
            tds_pay_id = self._find_account(
                db, firm_id, client_id, "%TDS Payable%", system_key="tds_payable"
            )

            # H10: classify the expense per LINE — group each line's taxable by its own
            # expense_account_id so purchases hit the right ledger (schedule-wise P&L,
            # §40(a)(ia) mapping). Lines with no account fall back to the resolved
            # Purchases/Expense account. Grouping keeps one debit per distinct account.
            line_rows = in_rupees(bill, (db.table("purchase_bill_lines")
                         .select("expense_account_id, cost_centre_id, taxable_amount_paise, "
                                 "itc_eligible, cgst_paise, sgst_paise, igst_paise, "
                                 "cess_paise")
                         .eq("bill_id", bill.get("id")).execute().data) or [])
            by_account = centre_legs.by_ledger_and_centre(line_rows, lambda lr: lr.get("expense_account_id") or purchases_id,
                                                          lambda lr: int(lr.get("taxable_amount_paise") or 0))
            # Fallback: no line rows available (e.g. header-only) → single purchases debit.
            if not by_account or sum(by_account.values()) != int(bill.get("taxable_amount_paise") or 0):
                by_account = {centre_legs.Leg(purchases_id, None): int(bill.get("taxable_amount_paise") or 0)}

            # BLOCKED TAX IS A COST, NOT AN ASSET (PUR-04).
            #
            # CGST Act §17(5) bars the credit outright, so the tax on a blocked
            # line will never be set off and is never recoverable — it is part
            # of what the supply cost. ICAI's Guidance Note on Accounting for
            # GST says so in terms: tax not eligible for input credit is added
            # to the cost of the related goods or services.
            #
            # Until now the full bill tax was debited to GST Input whatever the
            # lines said, so a bill with a blocked line left a PHANTOM ASSET on
            # the balance sheet and a permanent, unexplainable difference
            # between the GL and the return — `gstr3b_computer` nets §17(5) out
            # of book ITC (it must: 4(B)(1) carries the reversal) while the
            # ledger carried it as recoverable for ever.
            #
            # Allocated PER LINE to that line's own expense account, not
            # pro-rata over the bill: eligibility is a per-line judgement, the
            # line knows both its tax and its account, and a club membership's
            # blocked tax belongs on the club membership rather than spread
            # across the office supplies on the same bill.
            #
            # Only when the line rows are actually usable. Where the fallback
            # above fired — header-only, or lines that do not foot to the bill —
            # the per-line split cannot be trusted, so the blocked tax goes to
            # the one resolved expense account; the total is right either way,
            # and the alternative (leaving it on GST Input) is the defect.
            # Compensation cess is in this sum for the same reason the three GST
            # heads are: s.11(2) of the Compensation Act applies the CGST Act
            # to this levy mutatis mutandis, s.17(5) included, so a blocked
            # line's cess is equally unrecoverable and equally part of what the
            # supply cost. `ineligible_itc_cess_paise` has existed since
            # migration 240 and had no figure to hold until now.
            blocked_total = (int(bill.get("ineligible_itc_cgst_paise") or 0)
                             + int(bill.get("ineligible_itc_sgst_paise") or 0)
                             + int(bill.get("ineligible_itc_igst_paise") or 0)
                             + int(bill.get("ineligible_itc_cess_paise") or 0))
            if blocked_total:
                per_line_blocked = centre_legs.by_ledger_and_centre(line_rows, lambda lr: lr.get("expense_account_id") or purchases_id, centre_legs.blocked_tax_of)
                if sum(per_line_blocked.values()) != blocked_total:
                    # The header is the authority — it is what the return reads
                    # (migration 240 keeps it as the lines' sum precisely so
                    # gstr3b_from_books needs no join), so a disagreement means
                    # the lines cannot carry the split, not that the header is
                    # wrong.
                    per_line_blocked = {centre_legs.Leg(purchases_id, None): blocked_total}
                for leg, amt in per_line_blocked.items():
                    by_account[leg] = by_account.get(leg, 0) + amt
            lines = [
                {"account_id": leg.account, "cost_centre_id": leg.centre, "debit_paise": amt, "credit_paise": 0,
                 "narration": "Purchase / expense"}
                for leg, amt in by_account.items() if amt
            ]

            # Only the CREDITABLE tax reaches GST Input. The §17(5) portion is
            # already on the expense accounts above — see the comment there.
            # Each head to its own ledger where the chart keeps them apart (POST-B-176), one leg per head either way.
            creditable = {head: int(bill.get(f"{head.lower()}_paise") or 0) - int(bill.get(f"ineligible_itc_{head.lower()}_paise") or 0)
                          for head in tax_control_accounts.INPUT_HEAD_KEYS}
            input_ledgers = self.gst_input_ledgers(db, firm_id, client_id) if any(v > 0 for v in creditable.values()) else None
            for head, amount in creditable.items():
                if amount > 0:
                    lines.append({
                        "account_id": self.gst_input_ledger(db, firm_id, client_id, head, input_ledgers),
                        "debit_paise": amount,
                        "credit_paise": 0,
                        "narration": f"{head} input tax credit",
                    })

            # Compensation cess credit is its OWN asset, never GST Input.
            # s.11(2) of the Compensation Act, proviso: it "shall be utilised
            # only towards payment of cess". One ledger for both would let the
            # books show a set-off the electronic credit ledger refuses, and
            # GSTR-3B keeps the head separate for exactly that reason. The
            # s.17(5) portion is already on the expense accounts above.
            creditable_cess = (int(bill.get("cess_paise") or 0)
                               - int(bill.get("ineligible_itc_cess_paise") or 0))
            if creditable_cess > 0:
                cess_input_id = self._find_account(
                    db, firm_id, client_id, "%Compensation Cess Input%",
                    system_key="gst_cess_input",
                )
                lines.append({
                    "account_id": cess_input_id,
                    "debit_paise": creditable_cess,
                    "credit_paise": 0,
                    "narration": "Compensation cess input credit — Compensation Act s.8",
                })

            # What the supplier rounded the bill up or down by is part of what is owed and no part of the value of supply (POST-A-948).
            lines.extend(self._bill_round_off(db, firm_id, client_id, int(bill.get("round_off_paise") or 0)))
            net_payable = bill.get("net_payable_paise", bill["total_paise"])
            lines.append({
                "account_id": payables_id,
                "debit_paise": 0,
                "credit_paise": net_payable,
                "narration": "Trade payable to vendor",
            })

            tds_paise = bill.get("tds_paise", 0)
            if tds_paise > 0:
                section = bill.get("tds_section", "194C")
                lines.append({
                    "account_id": tds_pay_id,
                    "debit_paise": 0,
                    "credit_paise": tds_paise,
                    "narration": f"TDS payable — {section_words(section, event_date=_as_ist_date(bill.get('bill_date')))}",
                })

            # Reverse charge (CGST Act §9(3)/(4)): the vendor invoiced WITHOUT
            # tax, so the recipient self-accounts the output liability — one
            # Cr per GST head, mirroring journal_for_sales_invoice's per-head
            # output posting. The Dr GST Input lines above stay (ITC claimable
            # per §16 once the liability is discharged via GSTR-3B 3.1(d));
            # net_payable/total already exclude GST for RCM bills
            # (_compute_bill_lines_and_totals), so the entry balances:
            # Dr expense(taxable) + Dr input(gst) =
            # Cr AP(taxable−tds) + Cr TDS(tds) + Cr output(gst).
            if bill.get("is_reverse_charge"):
                for amt, head, key in (
                    (bill.get("cgst_paise", 0), "CGST", "gst_cgst"),
                    (bill.get("sgst_paise", 0), "SGST", "gst_sgst"),
                    (bill.get("igst_paise", 0), "IGST", "gst_igst"),
                ):
                    if amt > 0:
                        out_id = self._find_account(db, firm_id, client_id, "%GST Output%", system_key=key)
                        lines.append({
                            "account_id": out_id,
                            "debit_paise": 0,
                            "credit_paise": amt,
                            "narration": (f"{head} payable under reverse charge — "
                                          f"{'IGST Act §5(3)/(4)' if head == 'IGST' else 'CGST Act §9(3)/(4)'}"),
                        })
                # The cess on a reverse-charge inward supply is self-assessed
                # the same way, and to its own ledger — see the creditable-cess
                # comment above for why it is never the GST Output account.
                # total_paise excludes it on an RCM bill (the vendor charged
                # nothing), so this credit is what balances the Dr above.
                _rcm_cess = int(bill.get("cess_paise") or 0)
                if _rcm_cess > 0:
                    cess_out_id = self._find_account(
                        db, firm_id, client_id, "%Compensation Cess Payable%",
                        system_key="gst_cess_output",
                    )
                    lines.append({
                        "account_id": cess_out_id,
                        "debit_paise": 0,
                        "credit_paise": _rcm_cess,
                        "narration": ("Compensation cess payable under reverse charge "
                                      "— Compensation Act s.8 with s.11(2)"),
                    })

            # The section tax was withheld under, and nothing where none was: every other bill used to end "IT Act §NA" (POST-A-800).
            section_note = f" — {section_words(bill.get('tds_section', '194C'), event_date=_as_ist_date(bill.get('bill_date')))}" if tds_paise > 0 else ""
            rcm_note = " (reverse charge, CGST Act §9)" if bill.get("is_reverse_charge") else ""
            vendor_name = self._party_name(
                db, firm_id, client_id, "vendors", bill.get("vendor_id"), "vendor"
            )
            narration = (
                f"Purchase bill {bill.get('bill_no', 'N/A')} from {vendor_name}{rcm_note}{section_note}"
            )

            _ccy = self._currency_kwargs(db, bill, firm_id, client_id, lines)
            return self._create_journal(
                created_by=created_by,
                db=db,
                firm_id=firm_id,
                client_id=client_id,
                entry_date=bill.get("bill_date", str(ist_today())),
                # System-unique — NOT the vendor's bill_no (see
                # purchase_bill_journal_ref's docstring for the collision bug).
                reference_no=purchase_bill_journal_ref(bill.get("id", "")) if bill.get("id") else bill.get("bill_no", ""),
                narration=narration,
                entry_type="Purchase",
                lines=lines,
                **_ccy,
                source_type=JS.PURCHASE_BILL, source_id=bill.get("id"),
            )
        except ValueError:
            raise
        except Exception as e:
            # task #103: align with journal_for_sales_invoice (F7/R2.9) — see
            # journal_for_credit_note's comment above.
            _logger.error("journal_for_purchase_bill error: %s", e, exc_info=True)
            raise

    def purchase_payment_journal_lines(self, db, payment: dict, firm_id: str, client_id: str) -> list[dict]:
        """Build (but do not post) the double-entry lines of a rupee payment to a supplier:
        Dr Trade Payables = amount_paise
        Cr Bank Account   = amount_paise - tds_paise
        Cr TDS Payable    = tds_paise (if >0)

        Taken out of `journal_for_purchase_payment` (POST-A-575) so that services/purchase_payment_service.py can hand the same lines,
        from the same accounts, to `settle_payment_atomic` (migration 784), which posts the entry in the transaction that also writes
        the payment and settles its bills. The reading of `amount_paise` and of the withholding is that method's, below."""
        payables_id = self._find_account(
            db, firm_id, client_id, "%Trade Payable%", system_key="ap"
        )
        # As for receipts — the account the money left, not a firm-wide
        # generic Bank ledger. See domain/accounting/payment_account.py.
        paid_from = resolve_payment_account(
            db, firm_id=firm_id, client_id=client_id,
            bank_account_id=payment.get("bank_account_id"),
            payment_mode=payment.get("payment_mode"),
            find_account=self._find_account)
        bank_id = paid_from.account_id

        tds_paise = int(payment.get("tds_paise") or 0)
        # A discount the supplier allowed at settlement (POST-B-172): the payable it clears is the payment plus the discount, and the
        # discount is credited to Discount Received. No GST line: the supply and the tax on it are unchanged.
        discount_paise = int(payment.get("discount_paise") or 0)
        lines = [
            {
                "account_id": payables_id,
                "debit_paise": payment["amount_paise"] + discount_paise,
                "credit_paise": 0,
                "narration": "Trade payable cleared" if not discount_paise else "Trade payable cleared (paid + discount received)",
            },
            {
                "account_id": bank_id,
                "debit_paise": 0,
                "credit_paise": payment["amount_paise"] - tds_paise,
                "narration": "Bank payment to vendor",
            },
        ]
        if tds_paise > 0:
            # Same control account the bill's own withholding credits, so a
            # deduction made at the payment and one made at the credit land
            # in one place for the challan (Rule 30) and one 26Q/27Q.
            tds_pay_id = self._find_account(
                db, firm_id, client_id, "%TDS Payable%", system_key="tds_payable"
            )
            section = payment.get("tds_section") or "194C"
            lines.append({
                "account_id": tds_pay_id,
                "debit_paise": 0,
                "credit_paise": tds_paise,
                "narration": f"TDS payable on advance — {section_words(section, event_date=_as_ist_date(payment.get('payment_date')))}",
            })
        if discount_paise > 0:
            discount_id = self._find_account(db, firm_id, client_id, "%Discount Received%", system_key="discount_received")
            lines.append({
                "account_id": discount_id,
                "debit_paise": 0,
                "credit_paise": discount_paise,
                "narration": "Discount received at settlement",
            })
        return lines

    def journal_for_purchase_payment(
        self, payment: dict, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """
        Dr Trade Payables = amount_paise
        Cr Bank Account   = amount_paise - tds_paise
        Cr TDS Payable    = tds_paise (if >0)

        amount_paise IS THE SUM CREDITED OR PAID TO THE VENDOR, not the cash.
        That is what the allocations are drawn against and what settles the
        bills, so it stays the payables debit; what the withholding changes is
        the split of the credit side. IT Act §194C/§194J/§195 charge "at the
        time of credit ... or at the time of payment thereof, whichever is
        EARLIER", so an advance is a charging event in its own right — see
        services/vendor_tds.py. Every row written before migration 358 carries
        tds_paise 0, so every journal already posted is exactly what it was.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_purchase_payment: %s", payment.get("payment_no"))
            return None

        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            lines = self.purchase_payment_journal_lines(db, payment, firm_id, client_id)
            _ccy = self._currency_kwargs(db, payment, firm_id, client_id, lines)
            return self._create_journal(
                created_by=created_by,
                db=db,
                firm_id=firm_id,
                client_id=client_id,
                entry_date=payment.get("payment_date", str(ist_today())),
                reference_no=payment["payment_no"],
                narration=f"Vendor payment {payment['payment_no']}",
                entry_type="Payment",
                lines=lines,
                source_type="purchase_payment", source_id=payment.get("id"),
                **_ccy,
            )
        except ValueError:
            raise
        except Exception as e:
            # R2.9 adversarial review finding (CONFIRMED): unlike journal_for_receipt
            # (hardened under F7/R1.6 to re-raise), this used to swallow the error and
            # return None. A vendor payment relieves the AP sub-ledger the same way a
            # receipt relieves AR, so a silently-dropped journal here leaves a payment
            # marked paid with NO corresponding GL entry — the exact phantom-subledger
            # bug F7 closed for receipts. Re-raise so the caller aborts before the
            # payment row (and the bill's paid_paise/status) is ever written.
            _logger.error("journal_for_purchase_payment error: %s", e)
            raise

    @staticmethod
    def _payroll_employer_contribution(db, run: dict) -> int:
        """The employer's own contribution for a run, summed off its SLIPS.

        Schedule III Part II (b). `payroll_runs` carries only the combined
        `total_pf_paise` and `total_esi_paise`, so the employer half cannot be
        recovered from the header at all — it is on `payroll_slips` per member
        (migrations 054/093), plus the two run-level figures that are employer
        cost by definition: EDLI and the EPF administrative charge (migration
        329, and the admin charge carries a per-ESTABLISHMENT floor settled on
        the run rather than per slip, which is why it is not summed here).

        Paged, because a large client's run legitimately exceeds PostgREST's
        1000-row cap and a truncated read here would silently understate the
        contribution — and the identity check in `_build_payroll_lines` would
        then refuse the whole finalisation, which is the right failure but a
        baffling one to meet.
        """
        run_id = run.get("id")
        if not run_id:
            return 0
        rows = fetch_all(
            lambda: privileged_for(db).table("payroll_slips")
                      .select("id, pf_employer_paise, esi_employer_paise, lwf_employer_paise, nps_employer_paise")
                      .eq("run_id", run_id),
            label="payroll_slips.employer_contribution",
        )
        per_member = sum(int(r.get("pf_employer_paise") or 0)
                         + int(r.get("esi_employer_paise") or 0)
                         + int(r.get("lwf_employer_paise") or 0)
                         + int(r.get("nps_employer_paise") or 0) for r in rows)
        return (per_member
                + int(run.get("total_edli_paise") or 0)
                + int(run.get("total_pf_admin_paise") or 0))

    @staticmethod
    def _payroll_by_centre(db, run: dict) -> tuple[dict, dict]:
        """({centre: gross}, {centre: the employer's contributions}) off the payslips, each of which keeps the centre its person worked in (POST-A-965)."""
        rows = fetch_all(
            lambda: privileged_for(db).table("payroll_slips")
                      .select("id, cost_centre_id, gross_paise, pf_employer_paise, esi_employer_paise, lwf_employer_paise, nps_employer_paise, edli_paise")
                      .eq("run_id", run["id"]).not_.is_("cost_centre_id", "null"),
            label="payroll_slips.by_centre",
        ) if run.get("id") else []
        gross: dict = {}
        contribution: dict = {}
        for r in rows:
            centre = centre_legs.centre_of(r)
            gross[centre] = gross.get(centre, 0) + int(r.get("gross_paise") or 0)
            contribution[centre] = contribution.get(centre, 0) + sum(
                int(r.get(key) or 0) for key in ("pf_employer_paise", "esi_employer_paise", "lwf_employer_paise", "nps_employer_paise", "edli_paise"))
        return gross, contribution

    @staticmethod
    def _build_payroll_lines(account_ids: dict, run: dict,
                             employer_contribution_paise: int, by_centre: tuple[Mapping, Mapping] = ({}, {})) -> list[dict]:
        """Build a payroll-accrual journal with the employee-benefit heads SPLIT.

        Dr Salaries and Wages                    = gross (IT Act s.17(1))
        Dr Contribution to Provident and Other Funds = employer PF + EDLI +
                                                   admin charge + employer ESI
          Cr the payables

        WHY TWO DEBITS (PAY-25)

        Schedule III to the Companies Act 2013, Division I, Part II requires
        "Employee Benefits Expense" to be presented as (a) salaries and wages,
        (b) contribution to provident and other funds, (c) share based payments
        and (d) staff welfare expenses. One combined debit makes (b) NIL on
        every payroll client's note and overstates (a) by exactly the employer's
        contribution — a wrong disclosure, monthly, in books this product
        produces.

        WHAT THE SECOND DEBIT HOLDS, AND ONE THING IT ARGUABLY SHOULD NOT.
        Employer PF (12%), EDLI (0.5%) and employer ESI (3.25%) are
        contributions. The EPF ADMINISTRATIVE CHARGE is strictly a fee to the
        EPFO rather than a contribution to a fund — it is grouped here because
        it is remitted on the same monthly challan, is universally presented
        with PF in Indian statements, and splitting it would need a fourth
        account for a figure that is 0.5% of PF wages.

        THE INVARIANT CHANGED SHAPE, AND THAT IS THE POINT. The debit used to be
        DEFINED as sum(credits), so the entry balanced whatever the run held and
        the kernel's balance check could not catch a mis-computed run — the old
        comment said so, and a range guard stood in for it. Now the salaries
        debit is `gross` and the contribution debit comes from the SLIPS, so the
        two sides are computed independently and `_create_journal`'s assertion
        does its job again. The explicit identity below fires first so a CA gets
        a sentence naming the discrepancy rather than a kernel assertion.

        `employer_contribution_paise` is passed in rather than read off `run`
        because `payroll_runs` stores only the COMBINED `total_pf_paise` and
        `total_esi_paise`; the employer share lives on `payroll_slips`
        (`pf_employer_paise`, `esi_employer_paise` — migrations 054/093).
        `journal_for_payroll` sums them. Keeping this function pure keeps it
        unit-testable, which is how F13 and migration 329's omission were both
        caught.

        HISTORIC ENTRIES KEEP THE ONE-LINE SHAPE. A posted journal cannot be
        rewritten (migration 251), so every run finalised before this change
        stays as a single Salaries Expense debit. Anything reading the ledger
        for the Schedule III note therefore meets both shapes, and the caption
        is the same for both accounts (`domain/reporting/schedule_iii.py`
        buckets any subtype containing "employee", "salary", "wages" or "staff"
        into Employee Benefits Expense) — so the CAPTION total is right on both
        sides of the change and only the note's sub-split differs.
        """
        net = run["total_net_paise"]
        pf = run["total_pf_paise"]
        esi = run["total_esi_paise"]
        pt = run["total_pt_paise"]
        tds = run["total_tds_paise"]
        # Migration 300/301. Recovering an advance does not reduce the salary
        # COST — it settles part of it by extinguishing a receivable instead of
        # paying cash — so it is a credit leg like any other deduction, and the
        # debit still equals the sum of the credits.
        loans = int(run.get("total_loan_recovery_paise") or 0)
        # Migration 329. EDLI (0.5%) and the EPF administrative
        # charge (0.5%, floored at ₹500 per ESTABLISHMENT) are EMPLOYER costs
        # outside the 12%, deducted from nobody and remitted on the same monthly
        # challan as the rest. They were computed, stored on every slip and
        # totalled on the statutory card, and they never reached here — so every
        # accrual this system posted understated the employer's cost of
        # employment, and PF Payable, by about 1% of PF wages.
        #
        # 0 on every run finalised before 329, so nothing about an existing
        # entry changes.
        edli = int(run.get("total_edli_paise") or 0)
        pf_admin = int(run.get("total_pf_admin_paise") or 0)
        month = run.get("month", "")

        # Payable credits — only include a line when the amount is non-zero.
        credits: list[tuple[str, int, str]] = [
            (account_ids["net"], net, "Net salary payable to employees"),
        ]
        # ONE credit to PF Payable, not three. All of it is remitted on the same
        # challan to the same authority, and splitting it would put three lines
        # against one account in one entry — which reads as three liabilities
        # and reconciles as one. The narration carries what is in it, because a
        # line that says "employee + employer" while holding EDLI and admin as
        # well is a line that lies.
        pf_total = pf + edli + pf_admin
        if pf_total > 0:
            credits.append((account_ids["pf"], pf_total,
                            "PF payable — employee + employer 12%"
                            + (", EDLI 0.5%" if edli else "")
                            + (", admin charge" if pf_admin else "")
                            + " — Code on Social Security, 2020"))
        if esi > 0:
            credits.append((account_ids["esi"], esi, "ESI payable (employee + employer) — Code on Social Security, 2020"))
        if pt > 0:
            credits.append((account_ids["pt"], pt, "Professional Tax payable — IT Act §16(iii)"))
        # Migration 947. Both shares go to the State's Board together, as ESI's do.
        lwf = int(run.get("total_lwf_paise") or 0)
        if lwf > 0:
            credits.append((account_ids["lwf"], lwf, "Labour Welfare Fund payable (employee + employer) — the State's own Labour Welfare Fund Act"))
        # Migration 978. The employer's alone, so nothing of it is in the net pay above.
        nps = int(run.get("total_nps_paise") or 0)
        if nps > 0:
            credits.append((account_ids["nps"], nps, "NPS payable — the employer's contributions to the employees' National Pension System accounts"))
        if tds > 0:
            credits.append((account_ids["tds"], tds, f"TDS on salary payable — {salary_words(month)}"))
        # Migration 967: taken under the client's own pay heads, owed to the canteen, the society, the union. One line, because the payslips keep who is owed what.
        own = int(run.get("total_own_deductions_paise") or 0)
        if own > 0:
            credits.append((account_ids["own"], own, "Deductions under the client's own pay heads, to be paid over"))
        if loans > 0:
            credits.append((account_ids["loans"], loans,
                            "Advances recovered from net pay — reduces the receivable"))

        total_cost = sum(amount for _, amount, _ in credits)  # = gross + employer PF/ESI
        gross = int(run.get("total_gross_paise") or 0)
        contribution = int(employer_contribution_paise or 0)

        # THE EXACT IDENTITY, replacing the range guard this used to need.
        #
        # By the payroll identity — net = gross - employee PF - employee ESI -
        # PT - TDS - recoveries, with total_pf/total_esi carrying employee AND
        # employer — the sum of the payable credits is exactly
        # gross + employer PF + EDLI + admin + employer ESI. So the two debits
        # below must foot to it, and a run where they do not is mis-computed:
        # a deduction with no credit leg here, or an employer share the slips
        # and the run header disagree about.
        #
        # The old form could only be a RANGE, because the debit was defined as
        # sum(credits) and there was nothing independent to compare it with.
        if gross and gross + contribution != total_cost:
            raise ValueError(
                f"Payroll journal identity violated: gross {gross} + employer "
                f"contribution {contribution} = {gross + contribution}, but the "
                f"payable credits total {total_cost}. A deduction is missing a "
                f"credit leg, or the slips and the run header disagree about the "
                f"employer share."
            )
        # A run with no stored gross (older fixtures, and mock-mode doubles)
        # keeps the old behaviour rather than being refused: put everything on
        # salaries, which is exactly what this entry did before PAY-25.
        salaries = (gross if gross else total_cost - contribution)

        gross_by_centre, contribution_by_centre = by_centre
        lines: list[dict] = [{
            "account_id": leg.account, "cost_centre_id": leg.centre, "debit_paise": value, "credit_paise": 0,
            "narration": f"Salaries and wages for {month} — {salary_words(month)}",
        } for leg, value in centre_legs.one_figure_by_centre(account_ids["salary_exp"], salaries, gross_by_centre).items()]
        # Schedule III Part II (b). Omitted entirely when nil, so a client with
        # no PF or ESI keeps the two-line entry it has always had and is never
        # asked to hold an account it will never post to.
        if contribution > 0:
            lines += [{
                "account_id": leg.account, "cost_centre_id": leg.centre,
                "debit_paise": value,
                "credit_paise": 0,
                "narration": (f"Employer PF, EDLI, administrative charge and ESI "
                              f"for {month} — Code on Social Security, 2020"
                              + (", with the employer's Labour Welfare Fund contribution" if lwf else "")
                              + (", with the employer's National Pension System contribution" if nps else "")),
            } for leg, value in centre_legs.one_figure_by_centre(account_ids["employer_contribution"], contribution, contribution_by_centre).items()]
        for account_id, amount, narration in credits:
            lines.append({"account_id": account_id, "debit_paise": 0, "credit_paise": amount,
                          "narration": narration})
        return lines

    @staticmethod
    def _build_payroll_disbursement_lines(net_sal_account_id: str, bank_account_id: str,
                                          net_paise: int) -> list[dict]:
        """Salary disbursement (mark-paid): clears the Net Salary Payable liability
        raised at finalization against the bank the salaries were paid from.

        Dr  Net Salary Payable   (total net pay)
          Cr  Bank               (total net pay)

        Balanced by construction (single debit == single credit == net pay)."""
        net = int(net_paise or 0)
        if net <= 0:
            raise ValueError("Payroll run has no net pay to disburse.")
        return [
            {"account_id": net_sal_account_id, "debit_paise": net, "credit_paise": 0,
             "narration": "Net salary paid (clears Net Salary Payable)"},
            {"account_id": bank_account_id, "debit_paise": 0, "credit_paise": net,
             "narration": "Bank payment for salary disbursement"},
        ]

    def journal_for_payroll(
        self, run: dict, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """
        Create payroll accrual journal on finalization.
        IT Act §192: TDS on salary — credited to TDS Payable (24Q).
        Code on Social Security, 2020 (which replaced the EPF Act and the ESI Act on 21-11-2025): PF Payable (employer +
        employee combined); ESI Payable. PT: state-wise Professional Tax Payable.

        Dr  Salaries Expense        (gross wages — IT Act s.17(1))
        Dr  Contribution to PF and Other Funds  (employer PF + EDLI + admin + ESI)
          Cr  Net Salary Payable    (net pay)
          Cr  PF Payable            (employee + employer PF, EDLI, admin charge)
          Cr  ESI Payable           (employee + employer ESI)
          Cr  PT Payable
          Cr  Labour Welfare Fund Payable (both shares, in the months a State's Act counts)
          Cr  TDS Payable - Salary

        TWO DEBITS, because Schedule III Part II presents "Employee Benefits
        Expense" split into salaries and wages, contribution to provident and
        other funds, share based payments and staff welfare — see
        _build_payroll_lines for why one combined debit made (b) nil on every
        payroll client's note. The employer share is summed off the SLIPS,
        which are the only place it is stored per member.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_payroll: %s", run.get("month"))
            return None

        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            # Every payroll account through the one payroll resolver (POST-A-083): key first, so a renamed account is still
            # found, and the same answer the 24Q tie-out and the challan and remittance registers read the account back by.
            from domain.payroll import ledger_accounts as PL
            from services.payroll_ledger_accounts import resolve_id as payroll_ledger

            def acct(ledger):
                return payroll_ledger(db, firm_id=firm_id, client_id=client_id, ledger=ledger)

            salary_exp_id  = acct(PL.SALARIES_EXPENSE)
            net_sal_id     = acct(PL.NET_SALARY_PAYABLE)
            # THE EMPLOYER SHARE COMES OFF THE SLIPS, not the run header.
            # `payroll_runs` stores `total_pf_paise` and `total_esi_paise`
            # COMBINED (employee + employer), and there is no column for either
            # employer half — the split lives on `payroll_slips`
            # (`pf_employer_paise`, `esi_employer_paise`, migrations 054/093).
            # Reading the slips rather than adding two cached columns to the
            # header means an OLD run finalised after this change splits
            # correctly too, and there is no second figure to drift.
            employer_contribution = self._payroll_employer_contribution(db, run)
            # Resolved only when there IS one. _find_account RAISES on a missing
            # account, and a client with no PF or ESI must not be required to
            # hold a contribution ledger it will never post to — the same
            # reasoning as the loans account below, and the reason migration 375
            # backfills the account rather than this failing closed.
            employer_contribution_id = None
            if employer_contribution > 0:
                employer_contribution_id = acct(PL.EMPLOYER_CONTRIBUTION)
            # Looked up only when there IS a recovery. _find_account raises when
            # an account is missing, and a run that recovers nothing must not
            # require a receivable account it never touches — every firm whose
            # chart predates migration 301 would otherwise fail to finalise.
            loans_id = None
            if int(run.get("total_loan_recovery_paise") or 0) > 0:
                loans_id = acct(PL.EMPLOYEE_LOANS)
            pf_id          = acct(PL.PF_PAYABLE)
            esi_id         = acct(PL.ESI_PAYABLE)
            pt_id          = acct(PL.PT_PAYABLE)
            tds_sal_id     = acct(PL.TDS_PAYABLE_SALARY)
            # Only in a month that carries the fund, for the loans account's reason above.
            lwf_id = acct(PL.LWF_PAYABLE) if int(run.get("total_lwf_paise") or 0) > 0 else None
            nps_id = acct(PL.NPS_PAYABLE) if int(run.get("total_nps_paise") or 0) > 0 else None
            own_id = acct(PL.OWN_DEDUCTIONS_PAYABLE) if int(run.get("total_own_deductions_paise") or 0) > 0 else None

            lines = self._build_payroll_lines(
                {
                    "salary_exp": salary_exp_id, "net": net_sal_id, "pf": pf_id,
                    "esi": esi_id, "pt": pt_id, "tds": tds_sal_id,
                    "loans": loans_id, "lwf": lwf_id, "nps": nps_id, "own": own_id,
                    "employer_contribution": employer_contribution_id,
                },
                run,
                employer_contribution,
                self._payroll_by_centre(db, run),
            )

            return self._create_journal(
                created_by=created_by,
                db=db,
                firm_id=firm_id,
                client_id=client_id,
                # The payroll MONTH, not the button press. This was
                # datetime.now(timezone.utc).date(): finalising August on
                # 3 September put August's whole salary cost in September, in
                # books this firm produces, and a March run finalised at
                # 00:20 IST on 1 April landed in the wrong FINANCIAL YEAR
                # because the UTC date was still 31 March... no: it was
                # already 1 April in UTC while IST was still March. Either
                # way the clock decided an accounting date that the period
                # owns.
                #
                # It also fixes the dedup: _create_journal keys on
                # (client, reference_no, entry_date), and with `today` in it a
                # re-finalisation on a LATER DAY produced a second accrual for
                # the same month. Both parts are now the period's.
                entry_date=month_end_date(run["month"]),
                reference_no=f"PAY-{run['month']}",
                narration=f"Payroll accrual for {run['month']}",
                entry_type="Journal",
                lines=lines,
                source_type=JS.PAYROLL_RUN, source_id=run.get("id"),
            )
        except ValueError:
            raise
        except Exception as e:
            # task #103: align with journal_for_sales_invoice (F7/R2.9) — see
            # journal_for_credit_note's comment above.
            _logger.error("journal_for_payroll error: %s", e, exc_info=True)
            raise

    @staticmethod
    def _build_settlement_lines(account_ids: dict, settlement: dict) -> list[dict]:
        """A leaver's settlement, as a balanced journal.

            Dr  Salaries Expense              gross, less what was recovered
              Cr  TDS Payable - Salary        withheld under §192
              Cr  Employee Loans & Advances   advance recovered
              Cr  Net Salary Payable          what actually leaves the bank

        WHY RECOVERIES REDUCE THE DEBIT RATHER THAN ADDING A CREDIT
            Notice pay recovered and similar recoveries reduce the employer's
            cost of the departure — they are not income and not a liability, and
            crediting them somewhere else would need an account no chart is
            guaranteed to have.

            A LOAN recovery is different and gets its own credit: the employee
            owed the employer money, and collecting it out of the settlement
            extinguishes a receivable rather than reducing a cost.

            Note this deliberately differs from the TAX treatment, where a
            recovery never reduces §17(1) — taking notice pay back does not
            un-earn the salary. Both are right: the ledger records what the
            employer bore, the salary head records what the employee earned.
        """
        gross = int(settlement.get("gross_paise") or 0)
        tds = int(settlement.get("tds_paise") or 0)
        loans = int(settlement.get("loan_recovery_paise") or 0)
        reductions = int(settlement.get("cost_reductions_paise") or 0)
        net = int(settlement.get("net_paid_paise") or 0)
        who = settlement.get("employee_name") or "employee"

        cost = gross - reductions
        credits: list[tuple[str, int, str]] = []
        if tds > 0:
            credits.append((account_ids["tds"], tds,
                            f"TDS on the settlement — {salary_words(settlement.get('payment_date') or settlement.get('leaving_date'))}"))
        if loans > 0:
            credits.append((account_ids["loans"], loans,
                            "Advance recovered from the settlement"))
        credits.append((account_ids["net"], net,
                        f"Settlement payable to {who}"))

        total_credits = sum(amount for _, amount, _ in credits)
        if cost != total_credits:
            # The debit is the employer's cost and the credits are where it
            # went; if they disagree a component was mis-composed. Fail loudly
            # rather than post a balanced-but-wrong entry by defining one from
            # the other, which is how the payroll accrual's own bug hid for so
            # long (see _build_payroll_lines).
            raise ValueError(
                f"Settlement journal does not balance: cost {cost} against "
                f"credits {total_credits}. gross={gross} recoveries={reductions} "
                f"tds={tds} loans={loans} net={net}."
            )

        lines: list[dict] = [{
            "account_id": account_ids["salary_exp"], "cost_centre_id": settlement.get("cost_centre_id"),
            "debit_paise": cost, "credit_paise": 0,
            "narration": f"Full and final settlement — {who}",
        }]
        lines += [{"account_id": acc, "debit_paise": 0, "credit_paise": amount,
                   "narration": narration} for acc, amount, narration in credits]
        return lines

    def journal_for_settlement(
        self, settlement: dict, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """Post a leaver's settlement to the general ledger.

        Through the one posting kernel, like everything else. The reference is
        distinct per settlement so the kernel's dedup on reference_no makes a
        retry safe after a partial failure.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_settlement: %s", settlement.get("id"))
            return None
        try:
            from core.supabase_client import get_supabase
            db = get_supabase()
            # The accrual's own accounts, through the same resolver (POST-A-083). The salaries debit was "%Salaries%" here
            # and "%Salaries Expense%" on the accrual, so a chart holding both a "Salaries Payable" and a "Salaries Expense"
            # could settle a leaver against a liability; one vocabulary makes it the account the accrual debits.
            from domain.payroll import ledger_accounts as PL
            from services.payroll_ledger_accounts import resolve_id as payroll_ledger

            def acct(ledger):
                return payroll_ledger(db, firm_id=firm_id, client_id=client_id, ledger=ledger)

            ids = {
                "salary_exp": acct(PL.SALARIES_EXPENSE),
                "net": acct(PL.NET_SALARY_PAYABLE),
                "tds": acct(PL.TDS_PAYABLE_SALARY),
                # Looked up only when there IS a recovery — a firm whose chart
                # predates migration 301 has no such account and must still be
                # able to settle a leaver who owes nothing.
                "loans": (acct(PL.EMPLOYEE_LOANS)
                          if int(settlement.get("loan_recovery_paise") or 0) > 0 else None),
            }
            lines = self._build_settlement_lines(ids, settlement)
            return self._create_journal(
                created_by=created_by,
                db=db, firm_id=firm_id, client_id=client_id,
                entry_date=str(settlement.get("payment_date")
                               or settlement.get("leaving_date")),
                reference_no=f"SETTLE-{settlement.get('id')}",
                narration=f"{settlement.get('what') or 'Full and final settlement'} — {settlement.get('employee_name') or ''}".strip(" —"),
                entry_type="Journal",
                lines=lines,
                source_type=JS.SETTLEMENT, source_id=settlement.get("id"),
            )
        except ValueError:
            raise
        except Exception as e:
            _logger.error("journal_for_settlement error: %s", e, exc_info=True)
            raise

    def journal_for_payroll_disbursement(
        self, run: dict, bank_gl_account_id: str, firm_id: str, client_id: str,
        payment_date: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """Salary disbursement journal — posted when a finalized run is marked paid.
        Clears the Net Salary Payable liability raised at finalization against the
        bank the salaries were actually paid from (Dr Net Salary Payable / Cr Bank).

        reference_no is distinct from the accrual's (PAY-{month}) so both post; the
        posting kernel dedupes on reference_no, so a retry after a partial failure
        is safe (idempotent).
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_payroll_disbursement: %s", run.get("month"))
            return None
        try:
            from core.supabase_client import get_supabase
            db = get_supabase()
            from domain.payroll import ledger_accounts as PL
            from services.payroll_ledger_accounts import resolve_id as payroll_ledger
            net_sal_id = payroll_ledger(db, firm_id=firm_id, client_id=client_id, ledger=PL.NET_SALARY_PAYABLE)
            lines = self._build_payroll_disbursement_lines(
                net_sal_id, bank_gl_account_id, int(run.get("total_net_paise") or 0))
            return self._create_journal(
                created_by=created_by,
                db=db, firm_id=firm_id, client_id=client_id,
                entry_date=payment_date,
                reference_no=f"PAY-DISB-{run['month']}",
                narration=f"Salary disbursement for {run['month']}",
                entry_type="Payment",
                lines=lines,
                source_type=JS.PAYROLL_DISBURSEMENT, source_id=run.get("id"),
            )
        except ValueError:
            raise
        except Exception as e:
            # Mirror journal_for_payroll: never swallow a posting failure into a
            # None "success" — re-raise so the run is NOT marked paid without a GL entry.
            _logger.error("journal_for_payroll_disbursement error: %s", e, exc_info=True)
            raise

    def journal_for_asset_acquisition(
        self, asset: dict, firm_id: str, client_id: str, reference_suffix: str = "",
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """
        Asset acquisition journal.
        Dr  Fixed Asset Account (cost_paise)
          Cr  Bank / Creditor (cost_paise)

        `reference_suffix` is appended to the reference (FA-ACQ-{code}{suffix}).
        A correction reverses the original and re-posts, and the re-post MUST
        carry a different reference: migration 213 excludes is_reversed rows
        from the unique index and _create_journal's fast path filters the same
        way, so a same-reference re-post can land — but post_journal_atomic's
        own unique-violation handler (migration 274) picks the winner WITHOUT
        that filter, ORDER BY created_at LIMIT 1. One concurrent click and the
        asset would be pointed at the dead entry.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_asset_acquisition: %s", asset.get("asset_name"))
            return None
        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            category = asset.get("asset_category", "Plant & Machinery")
            asset_acct = self._find_account(db, firm_id, client_id, ledger_pattern(category))

            cost = int(asset["purchase_cost_paise"])
            tax = (int(asset.get("igst_paise") or 0)
                   + int(asset.get("cgst_paise") or 0)
                   + int(asset.get("sgst_paise") or 0))
            mode = asset.get("acquisition_mode") or "paid"

            # ── the DEBIT side ──────────────────────────────────────────────
            # `purchase_cost_paise` is the capitalised cost and ALREADY includes
            # any tax that s.17(5) blocks — routers/fixed_assets.py adds it there
            # so depreciation is computed on it, which is the whole reason the
            # eligibility is a stored fact. So the asset leg is the cost as
            # given, and only ELIGIBLE tax gets its own input-credit line.
            lines = [
                {"account_id": asset_acct, "debit_paise": cost, "credit_paise": 0,
                 "narration": f"Fixed asset: {asset['asset_name']}"},
            ]
            claimable = tax if asset.get("itc_eligible") is True else 0
            if claimable:
                lines += self.input_tax_lines(
                    db, firm_id, client_id, {h: int(asset.get(f"{h.lower()}_paise") or 0) for h in tax_control_accounts.INPUT_HEAD_KEYS},
                    side="debit_paise", narration="Input tax credit on asset acquisition")

            # ── the CREDIT side, which is what FA-07 is about ───────────────
            if mode == "from_bill":
                # The bill ALREADY POSTED Dr Purchases/Expense, Dr GST Input,
                # Cr Trade Payables. Posting an acquisition entry here would
                # double the cost and credit Bank for something bought on
                # credit. What is needed is a RECLASSIFICATION: move the cost
                # out of the expense the bill charged and into the asset,
                # touching neither the payable nor any cash account.
                expense_id = self._find_account(db, firm_id, client_id, "%Purchase%")
                return self._create_journal(
                    created_by=created_by,
                    db=db, firm_id=firm_id, client_id=client_id,
                    entry_date=asset["purchase_date"],
                    # `or`, NOT `dict.get`'s default. A default substitutes only
                    # when the KEY IS ABSENT, and `asset_code` is a nullable
                    # column — so a row carrying NULL produced the literal
                    # reference "FA-CAP-None". Two consequences, and the second
                    # is the serious one: the reversal paths in
                    # routers/fixed_assets.py build the lookup with `or` and so
                    # never found it; and "FA-DEPN-None-{period}" is the SAME
                    # reference for every code-less asset of a client in that
                    # month, which this kernel dedupes on
                    # (client_id, reference_no, entry_date) — so the second
                    # asset's charge silently never reached the GL while its
                    # register row moved. Reachable only for rows predating
                    # migration 351's code generator; fixed in all four places
                    # because one spelling of a rule is how the other three drift.
                    reference_no=f"FA-CAP-{(asset.get('asset_code') or asset['id'][:8])}{reference_suffix}",
                    narration=(f"Capitalised from purchase bill: {asset['asset_name']}"),
                    entry_type="Journal",
                    lines=[
                        {"account_id": asset_acct, "debit_paise": cost, "credit_paise": 0,
                         "narration": f"Fixed asset: {asset['asset_name']}"},
                        {"account_id": expense_id, "debit_paise": 0, "credit_paise": cost,
                         "narration": "Reversed out of purchases — capitalised"},
                    ],
                    source_type=JS.FIXED_ASSET, source_id=asset.get("id"),
                )

            if mode == "credit":
                # Bought on credit from a named vendor with no bill in the
                # system. The vendor IS owed, so Trade Payables is the honest
                # credit; a later payment relieves it through the ordinary path.
                credit_id = self._find_account(
                    db, firm_id, client_id, "%Trade Payable%", system_key="ap")
                credit_narration = "Payable to vendor for asset acquisition"
            else:
                # Paid now — and to the account the money actually left, not a
                # firm-wide guess. Same resolver as receipts and vendor
                # payments (Phase 1a); this is the call that takes the asset
                # journals off that guard's debt list.
                paid_from = resolve_payment_account(
                    db, firm_id=firm_id, client_id=client_id,
                    bank_account_id=asset.get("bank_account_id"),
                    payment_mode=asset.get("payment_mode"),
                    find_account=self._find_account)
                credit_id = paid_from.account_id
                credit_narration = ("Cash paid for asset acquisition"
                                    if paid_from.source == "cash"
                                    else "Bank payment for asset acquisition")

            lines.append({"account_id": credit_id, "debit_paise": 0,
                          "credit_paise": cost + claimable,
                          "narration": credit_narration})

            return self._create_journal(
                created_by=created_by,
                db=db, firm_id=firm_id, client_id=client_id,
                entry_date=asset["purchase_date"],
                reference_no=f"FA-ACQ-{(asset.get('asset_code') or asset['id'][:8])}{reference_suffix}",
                narration=f"Asset acquisition: {asset['asset_name']}",
                entry_type="Journal",
                lines=lines,
                source_type=JS.FIXED_ASSET, source_id=asset.get("id"),
            )
        except ValueError:
            # Re-raise account resolution errors (unmapped asset-category CoA
            # account) so the router returns 422 instead of a bare 500.
            raise
        except Exception as e:
            # task #103: align with journal_for_sales_invoice (F7/R2.9) — do not
            # swallow unexpected errors into a None "silent failure"; re-raise so
            # the caller surfaces a real error instead of a misleading generic one.
            _logger.error("journal_for_asset_acquisition error: %s", e, exc_info=True)
            raise

    def _accumulated_account_id(self, db, asset: dict, firm_id: str, client_id: str) -> str:
        """The ledger this asset's accumulated depreciation is credited to and its disposal debits (POST-A-345).

        ONE FUNCTION, BOTH JOURNALS. The depreciation journal and the disposal journal must name the SAME ledger for one asset, or its
        history is cleared from a ledger it was never in (the totals still agree and each ledger is wrong by the asset's whole
        accumulated figure). Neither journal names a ledger pattern itself any more; `tests/test_an_assets_accumulated_ledger_is_
        chosen_in_one_place.py` holds that.

        An asset that points at no ledger (NULL, or no such key) uses the shared Accumulated Depreciation ledger found by pattern, as
        every asset always has. An asset that points at a ledger uses THAT ledger or none: a pointed ledger that is missing, another
        practice's, inactive or not an asset ledger FAILS IN WORDS and is never replaced by the shared one, because the asset's
        history is in the pointed ledger and posting its next month to the shared one is the defect this change removes.
        """
        pointer = accumulated_account_pointer(asset)
        if pointer is None:
            return self._find_account(db, firm_id, client_id, SHARED_ACCUMULATED_PATTERN)
        resp = (
            db.table("chart_of_accounts")
            .select("id, account_name, account_type, is_active, client_id")
            .eq("id", pointer)
            .eq("firm_id", firm_id)
            .limit(1)
            .execute()
        )
        row = (resp.data or [None])[0]
        usable = (row is not None and row.get("is_active") is True and row.get("account_type") == "Asset"
                  and row.get("client_id") in (None, client_id))
        if not usable:
            raise AccumulatedLedgerUnavailable(
                f"{asset.get('asset_name') or 'This asset'}'s accumulated depreciation is kept in a ledger that cannot be used"
                + (f" ({row['account_name']})" if row and row.get("account_name") else "")
                + ": it is missing, inactive, not an asset ledger or not this practice's. Make it usable again on the chart of "
                  "accounts before posting. The asset is NOT moved to the shared Accumulated Depreciation ledger, because its history "
                  "is in the ledger it names."
            )
        return row["id"]

    def journal_for_depreciation(
        self, asset: dict, depreciation_paise: int, period: str, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None, including: Optional[str] = None,
    ) -> Optional[str]:
        """
        Monthly/annual depreciation journal.
        Dr  Depreciation Expense        (depreciation_paise)
          Cr  Accumulated Depreciation  (depreciation_paise)

        `including` says in the narration what the month holds beyond its ordinary share (extra shift days, POST-A-597).
        """
        if _USE_MOCK:
            return None
        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            depn_exp_id  = self._find_account(db, firm_id, client_id, "%Depreciation Expense%")
            accum_dep_id = self._accumulated_account_id(db, asset, firm_id, client_id)

            # task #232 audit finding: this entry used to be dated "today"
            # (whenever the CA happened to click Post) instead of the PERIOD
            # it actually depreciates — misdating the expense into whatever
            # month posting happened to occur in, not the month it belongs
            # to. period is always "YYYY-MM" (routers/fixed_assets.py
            # validates the shape before calling this); dated to that
            # period's last calendar day, through the one helper.
            entry_date = month_end_date(period)

            return self._create_journal(
                created_by=created_by,
                db=db, firm_id=firm_id, client_id=client_id,
                entry_date=entry_date,
                reference_no=f"FA-DEPN-{(asset.get('asset_code') or asset['id'][:8])}-{period}",
                narration=f"Depreciation on {asset['asset_name']} for {period}" + (f", including {including}" if including else ""),
                entry_type="Journal",
                lines=[
                    {"account_id": depn_exp_id,  "debit_paise": depreciation_paise, "credit_paise": 0,
                     "narration": f"Depreciation: {asset['asset_name']} ({asset['depreciation_method']})"},
                    {"account_id": accum_dep_id, "debit_paise": 0, "credit_paise": depreciation_paise,
                     "narration": f"Accumulated depreciation: {asset['asset_name']}"},
                ],
                source_type=JS.DEPRECIATION, source_id=asset.get("id"),
            )
        except ValueError:
            # Re-raise account resolution errors so the router returns 422
            # instead of a bare 500.
            raise
        except Exception as e:
            # task #103: align with journal_for_sales_invoice (F7/R2.9) — see
            # journal_for_asset_acquisition's comment above.
            _logger.error("journal_for_depreciation error: %s", e, exc_info=True)
            raise

    def journal_for_depreciation_to_a_sale(
        self, asset: dict, adjustment_paise: int, sold_on: str, days_words: str, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """Depreciation up to the day an asset was sold (Schedule II Part C Note 2, POST-A-113), dated that day.

        Dr  Depreciation Expense / Cr  Accumulated Depreciation, or the other way round where the months already posted charged days after the
        sale and `adjustment_paise` is negative. Posted before the disposal's own entry, which clears what has accumulated.
        """
        if _USE_MOCK:
            return None
        if not adjustment_paise:
            raise ValueError("Depreciation to a sale needs an amount to charge or take back.")
        from core.supabase_client import get_supabase
        db = get_supabase()
        expense = self._find_account(db, firm_id, client_id, "%Depreciation Expense%")
        accumulated = self._accumulated_account_id(db, asset, firm_id, client_id)
        charged, amount = adjustment_paise > 0, abs(adjustment_paise)
        said = (f"Depreciation on {asset['asset_name']} for {days_words} to its sale on {day_text(sold_on)}" if charged
                else f"Depreciation charged on {asset['asset_name']} after its sale on {day_text(sold_on)}, taken back")
        return self._create_journal(
            created_by=created_by, db=db, firm_id=firm_id, client_id=client_id, entry_date=sold_on,
            reference_no=f"FA-DEPN-{(asset.get('asset_code') or asset['id'][:8])}-SALE", narration=said, entry_type="Journal",
            lines=[
                {"account_id": expense, "debit_paise": amount if charged else 0, "credit_paise": 0 if charged else amount, "narration": said},
                {"account_id": accumulated, "debit_paise": 0 if charged else amount, "credit_paise": amount if charged else 0,
                 "narration": f"Accumulated depreciation: {asset['asset_name']}"},
            ],
            source_type=JS.DEPRECIATION, source_id=asset.get("id"),
        )

    def journal_for_amortisation_reclass(
        self, asset: dict, *, entry_date: str, tranche: int, from_accounts: list[tuple[str, int]],
        to_account_id: str, firm_id: str, client_id: str, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """Move part of an intangible asset's accumulated amortisation out of the ledger it sits in, into the ledger of its own
        (POST-A-345). A Partner's posting: the product prepares it (`services/amortisation_reclass_service`), it never posts one itself.

            Dr  <the ledger(s) it sits in>   (one line per ledger)
              Cr  Accumulated Amortisation   (the sum)

        ONE ENTRY PER ASSET AND DATE, never one for the client: an entry that names the asset can be drilled into, reversed
        with that asset alone, and re-posted for an asset that arrives later, where one constant reference per client would make every
        later batch "already posted". Tranche 1 is dated as at the date the Partner stated; each further tranche carries the months
        posted after that date and is dated at the end of the financial year they fall in, or today (the reference gains `-T2`, `-T3`). A reversed entry frees its reference (the kernel's dedupe and the
        unique index look at live entries only).

        The closure lock is the kernel's: a year the CA has closed refuses, and the caller has already said so in words.
        """
        if _USE_MOCK:
            return None
        if not from_accounts or any(amount <= 0 for _, amount in from_accounts):
            raise ValueError("A reclassification entry needs at least one ledger to move out of, with a positive amount each.")
        if any(acct == to_account_id for acct, _ in from_accounts):
            raise ValueError("A reclassification cannot move amortisation out of the ledger it moves it into: that debits and credits "
                             "one account and moves nothing.")
        from core.supabase_client import get_supabase
        db = get_supabase()
        total = sum(amount for _, amount in from_accounts)
        suffix = "" if tranche == 1 else f"-T{tranche}"
        lines = [{"account_id": acct, "debit_paise": amount, "credit_paise": 0,
                  "narration": f"Accumulated amortisation moved out: {asset['asset_name']}"} for acct, amount in from_accounts]
        lines.append({"account_id": to_account_id, "debit_paise": 0, "credit_paise": total,
                      "narration": f"Accumulated amortisation: {asset['asset_name']}"})
        return self._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=entry_date,
            reference_no=f"FA-AMORT-RECLASS-{(asset.get('asset_code') or asset['id'][:8])}{suffix}",
            narration=f"Accumulated amortisation of {asset['asset_name']} moved to its own ledger (as at {day_text(entry_date)})",
            entry_type="Journal", lines=lines, created_by=created_by,
            source_type=JS.AMORTISATION_RECLASS, source_id=asset.get("id"),
        )

    # ── Fixed assets revalued, impaired, and the surplus they realise (POST-B-222) ───────────────────

    def asset_valuation_lines(self, db, moves: list[tuple[dict, fixed_asset_value.Change]], firm_id: str, client_id: str) -> list[dict]:
        """The legs of one entry, the same ones a preview shows and `journal_for_asset_valuation` posts.

        FOR EACH ASSET, its own ledger moves by what the revaluation moved it, and the ledger its depreciation is kept in by the depreciation taken off or restated
        AND by the impairment: AS 10 paragraph 81(d) discloses the accumulated depreciation "aggregated with accumulated impairment losses", so the two are one ledger.
        FOR THE ENTRY, one leg each: the surplus, what is charged to profit and loss, what is reversed through it, and the surplus moved to retained earnings.
        Raises ValueError, in words, where the chart keeps no such ledger.
        """
        cost_ledgers: dict[str, str] = {}
        legs: list[dict] = []

        def leg(account_id: str, credit_paise: int, narration: str) -> None:
            if credit_paise:
                legs.append({"account_id": account_id, "debit_paise": max(0, -credit_paise), "credit_paise": max(0, credit_paise), "narration": narration})

        for asset, change in moves:
            pattern = ledger_pattern(asset.get("asset_category", "Plant & Machinery"))
            if change.gross_paise and pattern not in cost_ledgers:
                cost_ledgers[pattern] = self._find_account(db, firm_id, client_id, pattern)
            if change.gross_paise:
                leg(cost_ledgers[pattern], -change.gross_paise, f"Carried at its new amount: {asset['asset_name']}")
            written_off = change.accumulated_paise + change.impairment_paise
            if written_off:
                leg(self._accumulated_account_id(db, asset, firm_id, client_id), written_off, f"Depreciation and impairment to date: {asset['asset_name']}")
        totals = fixed_asset_value.joined(change for _, change in moves)
        for ledger, credit, said in (
            (control_accounts.REVALUATION_RESERVE, totals.surplus_paise, "Revaluation surplus"),
            (control_accounts.ASSET_VALUE_LOSS, -totals.loss_paise, "Loss on fixed assets written down"),
            (control_accounts.ASSET_VALUE_LOSS_REVERSED, totals.gain_paise, "Earlier loss on fixed assets reversed"),
            (control_accounts.RETAINED_EARNINGS, totals.earnings_paise, "Revaluation surplus realised"),
        ):
            if credit:
                leg(self._find_account(db, firm_id, client_id, ledger.pattern, ledger.key), credit, said)
        return legs

    def journal_for_asset_valuation(self, valuation: dict, lines: list[dict], narration: str, firm_id: str, client_id: str, *, created_by: Optional[str] = None) -> Optional[str]:
        """One journal for one entry of `fixed_asset_valuations`, dated its day. It moves no cash and is in no GST return."""
        if _USE_MOCK:
            return None
        from core.supabase_client import get_supabase
        return self._create_journal(
            db=get_supabase(), firm_id=firm_id, client_id=client_id, entry_date=str(valuation["valued_on"])[:10], reference_no=valuation["valuation_no"], narration=narration,
            entry_type="Journal", lines=lines, created_by=created_by, source_type=JS.ASSET_VALUATION, source_id=valuation["id"])

    def journal_for_isd_credit_moved(self, run_id: str, reference_no: str, dated: str, lines: list[dict], narration: str, firm_id: str, client_id: str,
                                     *, created_by: Optional[str] = None) -> Optional[str]:
        """The entry for one distribution of an Input Service Distributor: credit that left as integrated tax leaves the central and State ledgers (Rule 39(1)(j)). It moves no cash."""
        if _USE_MOCK:
            return None
        from core.supabase_client import get_supabase
        return self._create_journal(db=get_supabase(), firm_id=firm_id, client_id=client_id, entry_date=dated, reference_no=reference_no, narration=narration, entry_type="Journal",
                                    lines=lines, created_by=created_by, source_type=JS.ISD_DISTRIBUTION, source_id=run_id)

    def journal_for_gst_tds(self, source_id: str, reference_no: str, dated: str, lines: list[dict], narration: str, firm_id: str, client_id: str,
                            *, created_by: Optional[str] = None) -> Optional[str]:
        """The entry for tax deducted at source under GST (CGST Act section 51): what a supplier is owed falls by it and the government is owed it, or, on a customer's side, what the
        customer owes falls and the client's cash ledger has it. The party's line names the party and the document it settles."""
        if _USE_MOCK:
            return None
        from core.supabase_client import get_supabase
        return self._create_journal(db=get_supabase(), firm_id=firm_id, client_id=client_id, entry_date=dated, reference_no=reference_no, narration=narration, entry_type="Journal",
                                    lines=lines, created_by=created_by, source_type=JS.GST_TDS, source_id=source_id)

    # ── Capital work-in-progress (FA-11a, migration 397) ────────────────────
    #
    # TWO ENTRIES, AND NEITHER IS AN ACQUISITION. Schedule III Division I puts
    # capital work-in-progress on its own line under Non-current assets and
    # AS-10 paragraph 20 does not depreciate it, so the cost sits in its own
    # account until the asset is ready. `journal_for_asset_acquisition` above
    # would debit a Plant & Machinery account and start the register
    # depreciating something that is still being built.

    def journal_for_cwip_addition(
        self, addition: dict, firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """One tranche of construction cost.

        Dr  Capital Work-in-Progress   (amount + any s.17(5)-blocked tax)
        Dr  GST Input                  (eligible tax only)
          Cr Bank / Trade Payables / Purchases

        THE CREDIT SIDE IS THE ACQUISITION PATH'S, unchanged: `from_bill`
        reclassifies out of the expense the bill already charged (touching
        neither the payable nor cash), `credit` owes the vendor, and anything
        else is paid from the account the money actually left, resolved by the
        one `resolve_payment_account`. Repeating that logic with different
        words is how two paths come to disagree about where money came from.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_cwip_addition: %s", addition.get("description"))
            return None
        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            cwip_acct = self._find_account(
                db, firm_id, client_id, "%Capital Work-in-Progress%",
                system_key="cwip")
            amount = int(addition.get("amount_paise") or 0)
            tax = (int(addition.get("igst_paise") or 0)
                   + int(addition.get("cgst_paise") or 0)
                   + int(addition.get("sgst_paise") or 0))
            eligible = addition.get("itc_eligible") is True
            # Blocked tax is part of what the asset cost (AS-10 paragraph 9);
            # eligible tax is a credit and is not. Same split the receipt and
            # the acquisition both make.
            capitalised = amount + (0 if eligible else tax)
            claimable = tax if eligible else 0
            mode = addition.get("acquisition_mode") or "paid"

            lines = [{"account_id": cwip_acct, "debit_paise": capitalised,
                      "credit_paise": 0,
                      "narration": f"CWIP: {addition.get('description') or ''}".strip()}]
            if claimable:
                lines += self.input_tax_lines(
                    db, firm_id, client_id, {h: int(addition.get(f"{h.lower()}_paise") or 0) for h in tax_control_accounts.INPUT_HEAD_KEYS},
                    side="debit_paise", narration="Input tax credit on construction cost")

            if mode == "from_bill":
                expense_id = self._find_account(db, firm_id, client_id, "%Purchase%")
                return self._create_journal(
                    created_by=created_by,
                    db=db, firm_id=firm_id, client_id=client_id,
                    entry_date=addition["incurred_on"],
                    reference_no=f"CWIP-{str(addition['id'])[:8]}",
                    narration=(f"Capital work-in-progress: "
                               f"{addition.get('project_name') or ''}").strip(),
                    entry_type="Journal",
                    lines=[
                        {"account_id": cwip_acct, "debit_paise": capitalised,
                         "credit_paise": 0,
                         "narration": f"CWIP: {addition.get('description') or ''}".strip()},
                        {"account_id": expense_id, "debit_paise": 0,
                         "credit_paise": capitalised,
                         "narration": "Reversed out of purchases — under construction"},
                    ],
                    source_type=JS.CWIP_ADDITION, source_id=addition.get("cwip_id"),
                )

            if mode == "credit":
                credit_id = self._find_account(
                    db, firm_id, client_id, "%Trade Payable%", system_key="ap")
                credit_narration = "Payable to contractor"
            else:
                paid_from = resolve_payment_account(
                    db, firm_id=firm_id, client_id=client_id,
                    bank_account_id=addition.get("bank_account_id"),
                    payment_mode=addition.get("payment_mode"),
                    find_account=self._find_account)
                credit_id = paid_from.account_id
                credit_narration = ("Cash paid on construction"
                                    if paid_from.source == "cash"
                                    else "Bank payment on construction")

            lines.append({"account_id": credit_id, "debit_paise": 0,
                          "credit_paise": capitalised + claimable,
                          "narration": credit_narration})

            return self._create_journal(
                created_by=created_by,
                db=db, firm_id=firm_id, client_id=client_id,
                entry_date=addition["incurred_on"],
                reference_no=f"CWIP-{str(addition['id'])[:8]}",
                narration=(f"Capital work-in-progress: "
                           f"{addition.get('project_name') or ''}").strip(),
                entry_type="Journal", lines=lines,
                # BOTH POINT AT THE PROJECT, never at a fixed_assets row: there
                # is not one yet, and a drill-through offering a link that
                # cannot resolve is worse than none.
                source_type=JS.CWIP_ADDITION, source_id=addition.get("cwip_id"),
            )
        except Exception as e:  # noqa: BLE001
            capture_posting_failure(e, operation="journal_for_cwip_addition",
                                    cwip_id=addition.get("cwip_id"))
            return None

    def journal_for_cwip_capitalisation(
        self, project: dict, asset: dict, cost_paise: int, entry_date: str,
        firm_id: str, client_id: str,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """The project becomes the asset.

        Dr  Fixed Asset account for its category
          Cr Capital Work-in-Progress

        NO CASH AND NO PAYABLE MOVES. Every rupee was already paid for or owed
        when the tranche was recorded; this entry only moves the accumulated
        cost off the work-in-progress line and onto the asset, which is exactly
        what Schedule III's two lines describe.
        """
        if _USE_MOCK:
            _logger.info("[MOCK] journal_for_cwip_capitalisation: %s",
                         project.get("project_name"))
            return None
        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            category = asset.get("asset_category") or "Plant & Machinery"
            asset_acct = self._find_account(
                db, firm_id, client_id, ledger_pattern(category))
            cwip_acct = self._find_account(
                db, firm_id, client_id, "%Capital Work-in-Progress%",
                system_key="cwip")

            return self._create_journal(
                created_by=created_by,
                db=db, firm_id=firm_id, client_id=client_id,
                entry_date=entry_date,
                reference_no=f"CWIP-CAP-{str(project['id'])[:8]}",
                narration=(f"Capitalised: {project.get('project_name') or ''}").strip(),
                entry_type="Journal",
                lines=[
                    {"account_id": asset_acct, "debit_paise": int(cost_paise),
                     "credit_paise": 0,
                     "narration": f"Asset ready for use: {asset.get('asset_name') or ''}".strip()},
                    {"account_id": cwip_acct, "debit_paise": 0,
                     "credit_paise": int(cost_paise),
                     "narration": "Transferred out of capital work-in-progress"},
                ],
                source_type=JS.CWIP_CAPITALISATION, source_id=project.get("id"),
            )
        except Exception as e:  # noqa: BLE001
            capture_posting_failure(e, operation="journal_for_cwip_capitalisation",
                                    cwip_id=project.get("id"))
            return None

    def journal_for_asset_disposal(
        self, asset: dict, sale_proceeds_paise: int, firm_id: str, client_id: str,
        output_tax: Optional[dict] = None,
        *, created_by: Optional[str] = None,
    ) -> Optional[str]:
        """
        Asset disposal journal.
        Dr  Accumulated Depreciation  (with any impairment, which is kept in it)
        Dr  Bank                      (sale_proceeds_paise, tax-INCLUSIVE)
          Cr  GST Output CGST/SGST/IGST  (the tax inside the proceeds)
        Dr/Cr  P&L on Disposal        (balancing — loss or gain)
          Cr  Fixed Asset Account     (the cost, and what revaluations moved it by)

        `output_tax` is {"cgst_paise", "sgst_paise", "igst_paise"} — the tax on
        the TRANSACTION VALUE under CGST Act s.15, backed out of the proceeds
        by domain/gst/section_18_6 (FA-08b). A sale of a capital asset is a
        supply and this journal carried no tax line at all, so the tax was
        never declared and the CA had to remember to raise a separate invoice.

        WHAT IS NOT POSTED HERE. s.18(6) charges the HIGHER of this and the
        credit taken on the asset reduced for the time it was held. Where the
        reduced credit is the higher limb, the EXCESS is left for the CA to
        raise: two Rules prescribe the reduction and give different figures
        (see section_18_6), and there is no invoice behind the difference. The
        same judgement itc_register_service records about a Rule 37 reversal.

        The gain or loss is then computed on the consideration NET of tax —
        the buyer's tax is not the seller's proceeds.
        """
        if _USE_MOCK:
            return None
        try:
            from core.supabase_client import get_supabase
            db = get_supabase()

            category = asset.get("asset_category", "Plant & Machinery")
            asset_acct    = self._find_account(db, firm_id, client_id, ledger_pattern(category))
            accum_dep_id  = self._accumulated_account_id(db, asset, firm_id, client_id)
            # Disposal proceeds land in the account that RECEIVED them, not a
            # firm-wide guess — the sale of an asset for cash is as ordinary as
            # a cash receipt, and the old line put it in Bank either way.
            received_into = resolve_payment_account(
                db, firm_id=firm_id, client_id=client_id,
                bank_account_id=asset.get("disposal_bank_account_id"),
                payment_mode=asset.get("disposal_payment_mode"),
                find_account=self._find_account)
            bank_id       = received_into.account_id

            # What its own ledger carries, and what stands against it: the two are the cost and the depreciation, until it is revalued or impaired (POST-B-222).
            cost        = fixed_asset_value.gross_paise(asset)
            wdv         = fixed_asset_value.stands_at(asset)
            accum_depn  = cost - wdv
            tax         = output_tax or {}
            tax_total   = (int(tax.get("cgst_paise") or 0)
                           + int(tax.get("sgst_paise") or 0)
                           + int(tax.get("igst_paise") or 0))
            # The proceeds are what the buyer paid, tax included, so the
            # consideration the gain is measured against is net of it.
            gain_loss   = (sale_proceeds_paise - tax_total) - wdv

            lines = [
                {"account_id": accum_dep_id, "debit_paise": accum_depn, "credit_paise": 0,
                 "narration": "Accumulated depreciation cleared on disposal"},
                {"account_id": bank_id,       "debit_paise": sale_proceeds_paise, "credit_paise": 0,
                 "narration": ("Cash proceeds from asset disposal"
                                if received_into.source == "cash"
                                else "Sale proceeds from asset disposal")},
                {"account_id": asset_acct,    "debit_paise": 0, "credit_paise": cost,
                 "narration": f"Fixed asset removed: {asset['asset_name']}"},
            ]

            # CGST Act s.9 levies on the outward supply; the head comes from
            # what the CA stated about the sale, not from what the acquisition
            # was. Resolved through the SAME _find_account the sales side uses,
            # so a disposal and an invoice land on one liability — the reason
            # bank_posting_service resolves it that way too.
            for head, key in (("CGST", "cgst_paise"), ("SGST", "sgst_paise"),
                              ("IGST", "igst_paise")):
                amount = int(tax.get(key) or 0)
                if amount <= 0:
                    continue
                lines.append({
                    "account_id": self._find_account(
                        db, firm_id, client_id, "%GST Output%",
                        system_key=f"gst_{head.lower()}"),
                    "debit_paise": 0, "credit_paise": amount,
                    "narration": (f"Output {head} on asset disposal "
                                  f"({'IGST Act s.5' if head == 'IGST' else 'CGST Act s.9'})"),
                })

            if gain_loss > 0:
                gain_id = self._find_account(db, firm_id, client_id, "%Profit on Asset Disposal%")
                lines.append({"account_id": gain_id, "debit_paise": 0, "credit_paise": gain_loss,
                               "narration": "Gain on disposal of fixed asset"})
            elif gain_loss < 0:
                loss_id = self._find_account(db, firm_id, client_id, "%Loss on Asset Disposal%")
                lines.append({"account_id": loss_id, "debit_paise": abs(gain_loss), "credit_paise": 0,
                               "narration": "Loss on disposal of fixed asset"})

            return self._create_journal(
                created_by=created_by,
                db=db, firm_id=firm_id, client_id=client_id,
                entry_date=asset.get("disposal_date", str(ist_today())),
                reference_no=f"FA-DISP-{(asset.get('asset_code') or asset['id'][:8])}",
                narration=f"Asset disposal: {asset['asset_name']}",
                entry_type="Journal",
                lines=lines,
                source_type=JS.ASSET_DISPOSAL, source_id=asset.get("id"),
            )
        except ValueError:
            # Re-raise account resolution errors so the router returns 422
            # instead of a bare 500.
            raise
        except Exception as e:
            # task #103: align with journal_for_sales_invoice (F7/R2.9) — see
            # journal_for_asset_acquisition's comment above.
            _logger.error("journal_for_asset_disposal error: %s", e, exc_info=True)
            raise

    # ------------------------------------------------------------------ #
    #  Private Helpers                                                      #
    # ------------------------------------------------------------------ #

    @staticmethod
    def bank_txn_lines(
        debit_paise: int,
        credit_paise: int,
        account_id: str,
        bank_coa_account_id: str,
    ) -> tuple[int, str, list[dict]]:
        """
        Pure, side-effect-free construction of the double-entry for a single bank
        statement line. Returned as (amount_paise, entry_type, lines).

        Double-entry rules (IT Act §145 — mercantile/double-entry):
          money OUT of bank  (debit_paise > 0)  → Dr counter-account / Cr bank   ("Payment")
          money INTO  bank   (credit_paise > 0)  → Dr bank / Cr counter-account   ("Receipt")
        Exactly one of debit/credit is non-zero on a bank line. Integer paise only.
        """
        debit_paise = int(debit_paise or 0)
        credit_paise = int(credit_paise or 0)
        amount = max(debit_paise, credit_paise)
        if amount <= 0:
            raise ValueError("Bank transaction has zero amount")
        if debit_paise > 0:
            return amount, "Payment", [
                {"account_id": account_id, "debit_paise": amount, "credit_paise": 0},
                {"account_id": bank_coa_account_id, "debit_paise": 0, "credit_paise": amount},
            ]
        return amount, "Receipt", [
            {"account_id": bank_coa_account_id, "debit_paise": amount, "credit_paise": 0},
            {"account_id": account_id, "debit_paise": 0, "credit_paise": amount},
        ]

    def journal_for_bank_transaction(
        self,
        db,
        firm_id: str,
        client_id: str,
        txn: dict,
        account_id: str,
        bank_coa_account_id: str,
        *, created_by: Optional[str] = None,
    ) -> str:
        """
        Create a balanced journal entry for a posted bank transaction, reusing the
        shared engine (_create_journal — integer paise, balance-validated, dedup).
        Account classification is the caller's responsibility (it supplies the
        mapped GL account); this only forms and posts the entry. Returns the
        journal_entry_id.
        """
        amount, entry_type, lines = self.bank_txn_lines(
            txn.get("debit_paise", 0), txn.get("credit_paise", 0),
            account_id, bank_coa_account_id,
        )
        lines = centre_legs.on_the_ledger(lines, account_id, txn.get("cost_centre_id"))
        # Reference embeds the bank txn id so re-posting the same line is
        # idempotent (dedup) while distinct lines never collide.
        ref = f"{(txn.get('reference_no') or 'BANK')}-{str(txn.get('id', ''))[:8]}"
        narration = f"Bank import: {txn.get('description', '')}".strip()
        return self._create_journal(
            db, firm_id=firm_id, client_id=client_id, created_by=created_by,
            entry_date=str(txn["transaction_date"])[:10],
            reference_no=ref, narration=narration, entry_type=entry_type, lines=lines,
            source_type=JS.BANK_TRANSACTION, source_id=txn.get("id"),
        )

    def _find_account(
        self,
        db,
        firm_id: str,
        client_id: str,
        name_pattern: str,
        system_key: Optional[str] = None,
    ) -> str:
        """The ledger a posting means by this pattern and key, for this client: the account carrying the key, whatever a CA has renamed it to,
        else the one whose name fits (POST-B-174). The vocabulary is `domain/accounting/control_accounts.py`, where a posting that names a
        pattern alone is given its key too; the choice is `domain/accounting/ledger_choice.py`'s, which refuses to pick between two.

        The client's own keyed ledger wins over the firm's, and another client's is never seen. By name the firm's chart comes first and
        then the client's own accounts (POST-C-155): a client brought over from Tally has ledgers of its own that fit the words.

        Raises ValueError (`LedgerMissing` or `LedgerAmbiguous`) with a sentence for the CA."""
        ledger = control_accounts.asked_for(name_pattern, system_key)
        try:
            return control_ledger_service.resolve(db, firm_id=firm_id, client_id=client_id, ledger=ledger, required=True).id
        except LedgerError:
            raise
        except Exception as e:
            from core.observability import capture_posting_failure
            capture_posting_failure(e, operation="_find_account", firm_id=firm_id, client_id=client_id, name_pattern=name_pattern, system_key=system_key)
            raise

    def gst_input_ledgers(self, db, firm_id: str, client_id: str) -> tax_control_accounts.InputLedgers:
        """The input-credit ledgers of this client's chart (POST-B-176): the keyed ones, or by name on a chart with none keyed. The
        same accounts, chosen the same way, as `tax_control_accounts.output_and_input_ids` counts for the GST tie-out. Read once for
        an entry and asked per head."""
        def read():
            return (db.table("chart_of_accounts").select("id, client_id, account_name, system_account_key")
                    .eq("firm_id", firm_id).or_(f"client_id.eq.{client_id},client_id.is.null").eq("is_active", True))
        rows = (read().in_("system_account_key", sorted(tax_control_accounts.INPUT_KEYS)).execute().data
                or read().ilike("account_name", tax_control_accounts.INPUT_NAME).execute().data or [])
        return tax_control_accounts.InputLedgers(rows, client_id)

    def gst_input_ledger(self, db, firm_id: str, client_id: str, head: Optional[str],
                         ledgers: Optional[tax_control_accounts.InputLedgers] = None) -> str:
        """The ledger one head's input credit goes to, or the one that takes all three; `head` None is a posting that records no
        head. Raises ValueError where the chart has none, in the words every missing ledger is refused in."""
        chosen = (ledgers if ledgers is not None else self.gst_input_ledgers(db, firm_id, client_id)).account_for(head)
        if chosen:
            return chosen
        raise ValueError(
            (f"Required account not found: an input GST ledger for {head}, or one that takes every head. " if head else
             "Required account not found: a GST Input Tax Credit ledger that takes every head, which this entry needs because it "
             "records no head. ") + "Please set up Chart of Accounts before posting.")

    def input_tax_lines(self, db, firm_id: str, client_id: str, by_head: Mapping[str, int], *, side: str, narration: str) -> list[dict]:
        """The input-credit legs of one entry, debited or credited: one per ledger, so a chart with one ledger keeps the single leg it
        always had and one with a ledger per head gets a leg for each, with the head named."""
        amounts = {head: int(paise) for head, paise in by_head.items() if int(paise) > 0}
        if not amounts:
            return []
        ledgers = self.gst_input_ledgers(db, firm_id, client_id)
        legs: dict[str, list[str]] = {}
        for head in amounts:
            legs.setdefault(self.gst_input_ledger(db, firm_id, client_id, head, ledgers), []).append(head)
        other = "credit_paise" if side == "debit_paise" else "debit_paise"
        return [{"account_id": account_id, side: sum(amounts[h] for h in heads), other: 0,
                 "narration": narration if len(legs) == 1 else f"{narration} ({', '.join(heads)})"}
                for account_id, heads in legs.items()]

    def _party_name(
        self, db, firm_id: str, client_id: str, table: str,
        party_id: Optional[str], fallback: str,
    ) -> str:
        """The customer's or vendor's own name, for an entry-level narration.

        apex-accounting-reports-09: journal_for_sales_invoice hard-coded
        "to customer" and journal_for_purchase_bill "from vendor" — every
        sales and purchase journal's own narration named no party at all,
        which is what the Day Book and Recent Entries actually show a CA.

        A single-row lookup by id, not a report over the ledger — CLAUDE.md's
        reporting-performance rule is about reads proportional to transaction
        volume, and this is the same shape as _find_account's own per-posting
        lookup above. Falls back to a neutral word rather than raising or
        propagating an exception: a customer or vendor row that is missing,
        deleted, or unreadable must never block posting the journal itself,
        the same posture SALES-13 takes for a document's own party fallback.
        """
        if not party_id:
            return fallback
        try:
            resp = (db.table(table).select("name")
                    .eq("id", party_id).eq("firm_id", firm_id).eq("client_id", client_id)
                    .limit(1).execute())
            if resp.data and resp.data[0].get("name"):
                return resp.data[0]["name"]
        except Exception as e:
            from core.observability import capture_posting_failure
            capture_posting_failure(
                e, operation="_party_name", firm_id=firm_id, client_id=client_id,
                table=table, party_id=party_id,
            )
        return fallback

    def exchange_rate_service(self, db):
        """The ExchangeRateService available to the posting pipeline (Phase 2, Task 3).

        Manual provider by default (no automatic fetching); another provider is used
        only if explicitly configured. NOT invoked for INR postings — same-currency
        is the identity (rate 1) handled inline — so the INR path stays zero-overhead.
        The seam exists so foreign-document phases obtain an immutable RateQuote and
        freeze it on the posting, with zero change to the kernel or reports."""
        from domain.currency import ExchangeRateService, ManualRateProvider
        return ExchangeRateService([ManualRateProvider(db)], default_source="manual")

    def _currency_kwargs(self, db, doc_row: dict, firm_id: str, client_id: str, lines: list[dict]) -> dict:
        """For a foreign document (Multi-Currency Phase 3): reconstruct the frozen
        rate from the stored row, stamp each journal line's foreign (memo) amount at
        that rate (G4 dual storage), and return the currency kwargs for
        _create_journal — including the re-resolved CurrencyPolicy so the kernel's
        authoritative gate is satisfied. INR / feature-off ⇒ returns {} and stamps
        nothing, so INR postings are byte-for-byte unchanged."""
        from domain.currency.document_currency import document_currency_from_row
        from domain.currency.policy import resolve_currency_policy

        dc = document_currency_from_row(db, doc_row or {})
        if not dc.is_foreign:
            return {}
        for l in lines:
            l["txn_currency"] = dc.currency
            l["exchange_rate"] = dc.rate
            l["txn_debit"] = dc.to_txn(int(l.get("debit_paise") or 0))
            l["txn_credit"] = dc.to_txn(int(l.get("credit_paise") or 0))
        firm = (db.table("firms").select("multi_currency_entitled").eq("id", firm_id).limit(1).execute().data or [None])[0]
        client = (db.table("clients").select("functional_currency, multi_currency_enabled").eq("id", client_id).limit(1).execute().data or [None])[0]
        return {
            "txn_currency": dc.currency, "exchange_rate": dc.rate, "rate_source": dc.rate_source,
            "rate_type": dc.rate_type, "rate_date": dc.rate_date, "rate_selected_by": dc.rate_selected_by,
            "rate_overridden": dc.rate_overridden, "currency_policy": resolve_currency_policy(firm, client),
        }

    def _live_entry_for(self, db, *, firm_id: str, client_id: str, entry_date: str, reference_no: str, lines: list[dict],
                        must_match: Optional[str], source_type: Optional[str] = None,
                        source_id: Optional[str] = None, entry_type: Optional[str] = None) -> Optional[str]:
        """The id of the entry already live under this number and date, or None. The kernel's idempotency fast path.

        Idempotency fast path (firm-scoped): same firm+client+reference_no+entry_date
        is already posted → return it. The UNIQUE index (migration 143) is the
        authoritative backstop for the concurrent race this SELECT can't close (H2).

        THIS ASKS THE SAME QUESTION THE INDEX DOES, AND THE INDEX IS PARTIAL: it
        holds only `deleted_at IS NULL AND is_reversed = false` rows (migrations 143
        and 213), and `post_journal_atomic` filters `deleted_at IS NULL` when it
        resolves a unique violation to the winner (418). This pre-check carried the
        second predicate and not the first, so an entry the CA had DISCARDED
        (migrations 275/276 — its number is free) answered for the number: the
        kernel logged "Duplicate journal detected", returned the dead entry's id and
        wrote nothing, and a caller told its user the document was posted — the
        voucher import's summary, and the journal editor's success response.
        `tests/test_a_discarded_entrys_number_is_free_to_the_kernel.py` drives it.

        `must_match` (POST-A-092) names a document whose retry is allowed to reuse the entry only if it carries these very lines: a
        retry of the same document finds the same figures, a different set means the draft changed after an issue that did not
        finish, and linking it to the old entry would leave the ledger saying one thing and the document another. Left unset the
        entry is returned as it always was. A refusal is an `EntryCannotBeReused`, which a caller that stops on a ValueError stops on.
        With `must_match` the lookups fail closed (a read that fails refuses: falling through would reach the database's own duplicate
        handling, which returns the winner without comparing), and when nothing is held under the number and date an entry that belongs to
        this document by its source but sits under another number or date is a refusal too, since posting would count the document twice.
        """
        if _USE_MOCK or not reference_no:
            return None
        try:
            existing = (db.table("journal_entries").select("id")
                        .eq("firm_id", firm_id).eq("client_id", client_id)
                        .eq("reference_no", reference_no).eq("entry_date", entry_date)
                        .eq("is_reversed", False)
                        .is_("deleted_at", "null")
                        .limit(1).execute())
        except Exception as e:
            # Low severity — the (firm, client, reference_no, entry_date) UNIQUE
            # index (migration 143) is the authoritative backstop for a real
            # duplicate, so this pre-check failing just means a possible
            # duplicate-post attempt below (caught there instead). Still worth
            # visibility: this was previously a fully silent `except: pass`.
            capture_posting_failure(
                e, operation="_create_journal.idempotency_precheck",
                firm_id=firm_id, client_id=client_id, reference_no=reference_no, entry_date=entry_date,
            )
            if must_match:
                # The lookup itself failed, so no entry is known to exist: the sentence must not say one does.
                raise journal_figures.EntryCannotBeReused(
                    journal_figures.unreadable(what=must_match, known_entry=False), unreadable=True) from e
            return None
        if not existing.data:
            if must_match and source_id:
                self._assert_not_held_elsewhere(db, firm_id=firm_id, client_id=client_id, source_type=source_type,
                                                source_id=source_id, what=must_match, entry_type=entry_type)
            return None
        _logger.warning(
            "Duplicate journal detected for firm=%s ref=%s date=%s client=%s — skipping",
            firm_id, reference_no, entry_date, client_id,
        )
        entry_id = existing.data[0]["id"]
        if must_match:
            self._assert_entry_carries(db, entry_id, lines, what=must_match, firm_id=firm_id, client_id=client_id,
                                       reference_no=reference_no, entry_date=entry_date)
        return entry_id

    def live_entry_of_source(self, db, *, firm_id: str, client_id: str, source_type: Optional[str], source_id: str,
                             entry_type: Optional[str] = None) -> Optional[dict]:
        """The live, unreversed entry (id, number, date) whose SOURCE is this document, or None; a read that fails raises
        `EntryCannotBeReused` with `unreadable` set, because a question that cannot be asked is not answered 'no'.

        `entry_type` narrows it to the entry the document's own posting makes ('Sales' for an invoice). It matters: the cost-of-goods
        journal of an invoice carries the same source type and id (it is how a ledger row finds its document) and is not the document's
        posting, so without it a sales invoice with stock lines read its own COGS entry as 'the invoice, held under another number'
        (found by the independent review of 8364b95f). A REVERSAL copies the document's source onto itself (`reverse_entry`) and is not
        itself marked reversed, so it is left out, or the entry that undid a stranded one would be read as another posting of the
        document and the remedy the refusal advises would block the draft for ever."""
        try:
            query = (db.table("journal_entries").select("id,reference_no,entry_date")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("source_id", source_id)
                     .eq("is_reversed", False).is_("deleted_at", "null")
                     .is_("reversal_of", "null"))
            if source_type:
                query = query.eq("source_type", source_type)
            if entry_type:
                query = query.eq("entry_type", entry_type)
            held = query.limit(1).execute().data or []
        except Exception as read_error:
            capture_posting_failure(
                read_error, operation="_create_journal.held_elsewhere_read",
                firm_id=firm_id, client_id=client_id, source_id=source_id)
            raise journal_figures.EntryCannotBeReused(
                journal_figures.unreadable(what="this document", known_entry=False), unreadable=True) from read_error
        return held[0] if held else None

    def _assert_not_held_elsewhere(self, db, *, firm_id: str, client_id: str, source_type: Optional[str], source_id: str,
                                   what: str, entry_type: Optional[str] = None) -> None:
        """Raise `EntryCannotBeReused` if a live, unreversed entry whose SOURCE is this document is held under some other number or
        date. The draft's number or date can be corrected after an issue that did not finish, and the retry then builds a different
        key from the entry the first attempt left, finds nothing, and posts a second live entry: the document counted twice in the
        ledger, the output tax and the customer's balance. A read that fails refuses, as the others here do."""
        try:
            held = self.live_entry_of_source(db, firm_id=firm_id, client_id=client_id, source_type=source_type,
                                             source_id=source_id, entry_type=entry_type)
        except journal_figures.EntryCannotBeReused as refusal:
            # The reading says which document it was about; this one names it.
            raise journal_figures.EntryCannotBeReused(
                journal_figures.unreadable(what=what, known_entry=False), unreadable=True) from refusal
        if held:
            raise journal_figures.EntryCannotBeReused(journal_figures.elsewhere(
                what=what, number=str(held.get("reference_no") or ""), date=str(held.get("entry_date") or "")))

    def _assert_entry_carries(self, db, entry_id: str, lines: list[dict], *, what: str, firm_id: str, client_id: str,
                              reference_no: str, entry_date: str) -> None:
        """Raise `EntryCannotBeReused` unless the live entry `entry_id` carries exactly `lines`. A read that fails refuses too: falling
        through would reach the database's own duplicate handling, which returns the winner without comparing, so a check that cannot
        look would have become no check."""
        # `lines` may be a function that builds them (the pre-flight passes one, so the accounts are looked up only when an entry
        # is actually there to compare with). The kernel passes the list it is about to post.
        if callable(lines):
            lines = lines()
        try:
            held = (db.table("journal_lines").select("account_id,cost_centre_id,debit_paise,credit_paise")
                    .eq("journal_entry_id", entry_id).execute().data) or []
        except Exception as read_error:
            capture_posting_failure(
                read_error, operation="_create_journal.same_figures_read",
                firm_id=firm_id, client_id=client_id, reference_no=reference_no, entry_date=entry_date)
            raise journal_figures.EntryCannotBeReused(journal_figures.unreadable(what=what), unreadable=True) from read_error
        problem = journal_figures.difference(held, lines, what=what)
        if problem:
            raise journal_figures.EntryCannotBeReused(problem)

    def _create_journal(
        self,
        db,
        firm_id: str,
        client_id: str,
        entry_date: str,
        reference_no: str,
        narration: str,
        entry_type: str,
        lines: list[dict],
        is_posted: bool = True,
        source_type: Optional[str] = None,
        source_id: Optional[str] = None,
        created_by: Optional[str] = None,
        reversal_of: Optional[str] = None,
        attachments: Optional[list] = None,
        # ── Multi-Currency Phase 2 (all optional; default → INR/rate 1, dormant) ──
        txn_currency: Optional[str] = None,
        exchange_rate: Optional[Decimal] = None,
        rate_source: Optional[str] = None,
        rate_type: Optional[str] = None,
        rate_date: Optional[str] = None,
        rate_selected_by: Optional[str] = None,
        rate_overridden: bool = False,
        currency_policy: Optional[CurrencyPolicy] = None,
        # POST-A-092: when set, an entry already live under this number and date is reused only if it carries these very lines; the
        # value names the document in the refusal. Left unset, the kernel behaves exactly as it always has (a retry of anything
        # returns the entry that is there).
        must_match: Optional[str] = None,
        # POST-A-092: a sales invoice's issue. `{"invoice_id", "issued_at"}` posts this entry and marks that draft invoice issued, linked
        # to the entry, in ONE database transaction (`issue_sales_invoice_atomic`, migration 577), so a failure between the two cannot
        # leave an entry in the ledger behind a draft. Left unset, nothing about the kernel changes.
        issues_invoice: Optional[dict] = None,
    ) -> str:
        """
        Insert a balanced double-entry journal entry and its lines.
        Validates that total debits == total credits before insert.
        All monetary values are integer paise (BIGINT) — never float.
        Returns the journal_entry_id.

        Phase 3.5: pass is_posted=False to create a DRAFT (off-books until a human
        approves it via journal_posting_service.post_draft). Default True keeps
        every existing caller's behaviour unchanged. source_type/source_id record
        the origin so posting the draft can fire its deferred downstream action.
        """
        total_debit  = sum(l["debit_paise"]  for l in lines)
        total_credit = sum(l["credit_paise"] for l in lines)
        if total_debit != total_credit:
            raise ValueError(
                f"Journal imbalance: debit={total_debit} credit={total_credit} "
                f"for ref={reference_no}"
            )
        # M8: a balanced-but-zero journal is meaningless — never post it.
        if total_debit == 0:
            raise ValueError(f"Refusing to post a zero-value journal entry for ref={reference_no}")

        # ── The period must not be CLOSED ────────────────────────────────────
        # Enforced HERE, in the kernel, rather than at the call sites: CLAUDE.md
        # guarantees every accounting event that touches the GL is written by
        # this method, so one check covers every path — sales, purchases,
        # banking, payroll, fixed assets, opening balances, manual journals and
        # reversals alike. Threading a client_id through
        # validate_posting_date's 67 call sites would have been a far larger
        # change for weaker coverage.
        #
        # Closed means one of TWO things here, both deliberate acts by the CA:
        # the FIRM locked the financial year (migration 020), or this CLIENT's
        # year-end was finalised (migration 289). Migration 361 put both behind
        # `period_closure_reason`, so this is one round trip for both where it
        # used to be one for the second and none for the first. The firm lock is
        # still checked at those 67 call sites too; this is the backstop for the
        # paths that are not one of them.
        # AN UNREADABLE DATE IS A REFUSAL, NOT A REASON TO SKIP THE LOCK (ACC-27).
        # The guard below used to read `if firm_id and client_id and entry_date`
        # and, inside it, set `_d = None` on a parse failure and fall through —
        # so a date the lock could not read was a date the lock did not apply
        # to, in TWO spellings: unparseable, and empty. That is the one value
        # that must never buy its way past a control.
        #
        # It is reachable. The firm-level check upstream parses with
        # `strptime("%Y-%m-%d")`, which accepts "2025-4-1"; this parses with
        # `date.fromisoformat`, which does not. So a single-digit month passed
        # the first, failed the second, and posted into a client year that
        # year-end finalisation had closed — and Postgres stored it happily,
        # because it is a valid DATE.
        #
        # Checked unconditionally rather than inside the firm/client guard:
        # `journal_entries.entry_date` is DATE NOT NULL (migration 003), so a
        # caller reaching here without a readable one is not a caller with
        # nothing to check — it is a caller whose INSERT was going to fail
        # anyway, later and less legibly. models/accounting.py refuses it at the
        # request boundary too; neither is redundant, because the kernel is
        # reached by paths that never construct a Pydantic model.
        from datetime import date as _date
        try:
            _d = _date.fromisoformat(str(entry_date)[:10])
        except (TypeError, ValueError) as _cause:
            raise ValueError(
                f"'{entry_date}' is not a posting date. Use YYYY-MM-DD — a "
                f"date this cannot read is a date the year-end lock cannot "
                f"be checked against."
            ) from _cause

        if firm_id and client_id:
            from services import period_lock_service
            # ONE CALL, BOTH CLOSURES (ACC-12). This asked only
            # `is_client_year_locked` — the client's own finalised year — so the
            # FIRM's locked financial year reached the ledger unopposed on any
            # path that did not go through a router: a scheduled accrual, a
            # service-layer posting, a job. Both are DELIBERATE closures set by
            # the CA, both mean "these books are finished", and migration 361
            # folded them into one function so this is the SAME single round trip
            # it was before and covers both — on the hottest path in the product,
            # with Singapore-to-Mumbai latency on it.
            #
            # NOT `lock_reason`, which adds the filed-return branch, and the
            # calendar is the reason. GSTR-1 for June is filed on 11 July and
            # GSTR-3B on the 20th, while June's bank reconciliation happens after
            # both — every month, for every client. Refusing here would stop June
            # receipts, June payments, June bank entries, June depreciation and
            # June payroll accruals from 11 July onwards, and would overturn from
            # underneath the argued decision in receipt_service that a receipt is
            # NOT locked by a filed return. A filed return freezes what it
            # REPORTED, so it is asked where a document that feeds a return is
            # written — invoices, bills, credit and debit notes, and the manual
            # journal, which can move any account including the tax ledgers.
            # Migration 361's header carries the whole argument.
            reason = period_lock_service.closure_reason(
                db, firm_id, client_id, _d.isoformat())
            if reason:
                raise ValueError(reason)

        # ── Multi-Currency Phase 2 (foundation): resolve the currency metadata ────
        # Base currency is authoritative and always INR (Capability A). Everything
        # defaults to the INR / rate=1 identity, so INR postings are byte-for-byte
        # unchanged. A non-INR txn currency or rate≠1 is REFUSED unless an ACTIVE
        # CurrencyPolicy is supplied — the kernel is the authoritative gate (G2),
        # fail-safe to INR. No current caller passes foreign values, so the foreign
        # branch is dormant; base balancing (above) is unaffected either way.
        base_ccy = BASE_CURRENCY
        entry_ccy = (txn_currency or base_ccy).strip().upper()
        rate = exchange_rate if exchange_rate is not None else Decimal(1)
        eff_rate_type = rate_type or DEFAULT_RATE_TYPE
        eff_rate_date = rate_date or entry_date
        eff_rate_source = rate_source or (
            "identity" if entry_ccy == base_ccy and rate == Decimal(1) else None
        )
        is_foreign = entry_ccy != base_ccy or rate != Decimal(1)
        if is_foreign:
            if currency_policy is None or not getattr(currency_policy, "active", False):
                raise ValueError(
                    "Multi-currency posting requires an active currency policy; only "
                    "INR postings are permitted while the feature is dormant."
                )
            if not is_valid_rate_type(eff_rate_type):
                raise ValueError(f"unknown rate_type {eff_rate_type!r}")
            if rate <= 0:
                raise ValueError("exchange_rate must be positive")

        # Idempotency fast path: an entry already live under this number and date answers for it (see `_live_entry_for`).
        already = self._live_entry_for(
            db, firm_id=firm_id, client_id=client_id, entry_date=entry_date, reference_no=reference_no,
            lines=lines, must_match=must_match, source_type=source_type, source_id=source_id, entry_type=entry_type)
        if already and not issues_invoice:
            return already
        # An issue that finds its entry already live (the draft was stranded by an earlier issue, and `must_match` has just proved the
        # entry carries these very figures) still has to mark the invoice issued: it goes on to the database function, whose
        # duplicate handling returns the live entry and which then marks the invoice, in one transaction.

        now_iso = datetime.now(timezone.utc).isoformat()
        entry_payload = {
            "firm_id":      firm_id,
            "client_id":    client_id,
            "entry_date":   entry_date,
            "reference_no": reference_no,
            "narration":    narration,
            "entry_type":   entry_type,
            "is_posted":    is_posted,
            "status":       "posted" if is_posted else "draft",
            "posted_at":    now_iso if is_posted else None,
            "posted_by":    created_by if is_posted else None,
            "created_by":   created_by,
            "source_type":  source_type,
            "source_id":    source_id,
            "is_reversed":  False,
        }
        # Additive, optional fields — only written when a caller supplies them, so
        # every existing posting path (invoices, receipts, opening balances, …) is
        # byte-for-byte unchanged. reversal_of links a reversal to its original;
        # attachments carries manual-journal supporting documents.
        if reversal_of is not None:
            entry_payload["reversal_of"] = reversal_of
        if attachments is not None:
            entry_payload["attachments"] = attachments
        # Rate-selection provenance (G6) — additive; only stamped when a rate was
        # actually chosen, so INR auto-postings keep a byte-for-byte-unchanged entry
        # payload (rate_overridden defaults FALSE, rate_selected_at NULL at the DB).
        if rate_overridden:
            entry_payload["rate_overridden"] = True
        if rate_selected_by is not None:
            entry_payload["rate_selected_by"] = rate_selected_by
            entry_payload["rate_selected_at"] = now_iso

        # Atomic posting (F2): the header and ALL its lines are inserted in ONE
        # server-side transaction via post_journal_atomic (migration 152). A line
        # failure now rolls the header back with it, so it can never strand an
        # immutable orphan header (which the immutability trigger made unrepairable).
        # The RPC also closes the (firm, client, reference_no, entry_date) idempotency
        # race — on a concurrent duplicate (23505) it returns the winning entry's id.
        line_payloads = [
            {
                "account_id":       l["account_id"],
                "debit_paise":      l["debit_paise"],
                "credit_paise":     l["credit_paise"],
                "narration":        l.get("narration", ""),
                # Multi-Currency Phase 2 dual storage (G4): the base (INR) amount stays
                # authoritative in debit_paise/credit_paise; for INR postings the txn
                # amount equals the base and the rate is 1. Per-line overrides support
                # future foreign documents; no current caller supplies them.
                "txn_currency":  (l.get("txn_currency") or entry_ccy),
                "base_currency": base_ccy,
                "exchange_rate": str(l["exchange_rate"] if l.get("exchange_rate") is not None else rate),
                "txn_debit":     l["txn_debit"] if l.get("txn_debit") is not None else l["debit_paise"],
                "txn_credit":    l["txn_credit"] if l.get("txn_credit") is not None else l["credit_paise"],
                "rate_source":   l.get("rate_source", eff_rate_source),
                "rate_type":     l.get("rate_type", eff_rate_type),
                "rate_date":     l.get("rate_date", eff_rate_date),
                # ACC-13, migration 418. A LABEL, carried through untouched:
                # the kernel does not resolve it, refuse it or default it — the
                # door that built the line did that, and the database refuses a
                # centre belonging to another client whatever reaches here.
                # Named by a manual journal's line and by the income and cost
                # legs of a document whose lines name one (POST-A-965). A bank
                # leg, a party's and a tax leg belong to no department.
                "cost_centre_id": l.get("cost_centre_id"),
                # Migration 983: whom a manual journal's line is for and what it settles. Sent only where a line names somebody, because
                # every other posting's own document does.
                **{name: l[name] for name in LINE_NAMES if l.get(name)},
            }
            for l in lines
        ]
        if hasattr(db, "rpc"):
            # Real Supabase client (prod) and the e2e FakeDB both expose rpc — this
            # is the atomic path that makes F2 impossible. DEPLOYMENT REQUIREMENT:
            # migration 152 (which creates post_journal_atomic) MUST be applied to
            # the target database before this code is deployed — there is no
            # fallback, deliberately: falling back to the old two-insert path would
            # silently reintroduce the F2 orphan-header bug this milestone fixes.
            # A missing function surfaces as a clear, diagnosable error below
            # instead of an opaque 500, so a migrate-before-deploy mistake is
            # immediately obvious rather than presenting as "every posting is down."
            entry_id = self._post_through_the_ledger_door(
                db, firm_id=firm_id, client_id=client_id, entry_payload=entry_payload, line_payloads=line_payloads,
                issues_invoice=issues_invoice, reference_no=reference_no)
        else:
            if issues_invoice:
                # The invoice's status is written by one door, and a two-statement issue is exactly what this parameter ends: a client
                # without `rpc` cannot do it, and a double that wants to issue implements the function (tests/e2e_harness.py does).
                raise RuntimeError("Issuing an invoice needs the database function issue_sales_invoice_atomic: this client has no rpc.")
            # In-memory test double without rpc — two inserts (trivially atomic in
            # a synchronous fake). Never reached in production (the Supabase client
            # always exposes rpc).
            entry_resp = db.table("journal_entries").insert(entry_payload).execute()
            if not entry_resp.data:
                raise RuntimeError(f"Failed to insert journal_entry for ref={reference_no}")
            entry_id = entry_resp.data[0]["id"]
            # `line_order` is the position in the array, which is what
            # post_journal_atomic's WITH ORDINALITY records on the RPC path
            # (migration 384). Stamped here too so a database double without
            # `rpc` produces the same rows the real one does — otherwise every
            # mock-mode voucher falls back to the derived order and the tests
            # cannot see the column working.
            db.table("journal_lines").insert(
                [{**lp, "journal_entry_id": entry_id, "line_order": i}
                 for i, lp in enumerate(line_payloads)]
            ).execute()

        _logger.info(
            "%s journal %s | ref=%s | dr=%d cr=%d",
            "Posted" if is_posted else "Drafted", entry_id, reference_no, total_debit, total_credit,
        )
        return entry_id

    def _post_through_the_ledger_door(self, db, *, firm_id: str, client_id: str, entry_payload: dict, line_payloads: list,
                                      issues_invoice: Optional[dict], reference_no: str) -> str:
        """The one call to the database's ledger writer, on the privileged client through `services/ledger_door` (POST-A-317), and the
        words for what can go wrong with it. `issues_invoice` makes it the invoice's own function (`issue_sales_invoice_atomic`, migration
        577), which posts the entry AND marks the invoice issued in one transaction; otherwise it is `post_journal_atomic`.

        There is deliberately NO fallback from `post_journal_atomic` to the old two-insert path: it would silently reintroduce the F2
        orphan-header bug migration 152 fixed. A missing function surfaces as a clear, diagnosable error instead of an opaque 500, so a
        migrate-before-deploy mistake is obvious rather than presenting as 'every posting is down'."""
        try:
            if issues_invoice:
                result = ledger_rpc(
                    db, "issue_sales_invoice_atomic",
                    {"p_invoice_id": issues_invoice["invoice_id"], "p_entry": entry_payload, "p_lines": line_payloads,
                     "p_issued_at": issues_invoice["issued_at"]},
                    firm_id=firm_id, client_id=client_id,
                ).execute()
            else:
                result = ledger_rpc(
                    db, "post_journal_atomic",
                    {"p_entry": entry_payload, "p_lines": line_payloads},
                    firm_id=firm_id, client_id=client_id,
                ).execute()
        except Exception as rpc_err:
            if issues_invoice:
                # The issue's own function says two things the caller must tell apart from a posting failure: that the invoice is
                # no longer a draft (nothing was posted), and, for the minutes between the API's deploy and migration 577, that
                # the function is not there yet (the caller carries on with the two-statement issue and says so in the log).
                issue_msg = str(rpc_err).lower()
                if (_sqlstate_of(rpc_err) == "55000" or "and not a draft" in issue_msg or "has changed since" in issue_msg
                        or "is not an invoice of this client" in issue_msg):
                    raise journal_figures.InvoiceNoLongerADraft(str(rpc_err)) from rpc_err
                if _sqlstate_of(rpc_err) == "23514" and ("order_line_over_billed" in issue_msg or "has unbilled" in issue_msg):
                    # Migration 650: another invoice billing the same order line was issued a moment ago (POST-A-440).
                    raise journal_figures.InvoiceBillsMoreThanItsOrder(str(rpc_err)) from rpc_err
                if "pgrst202" in issue_msg or ("issue_sales_invoice_atomic" in issue_msg and (
                        "does not exist" in issue_msg or "could not find the function" in issue_msg)):
                    raise journal_figures.AtomicIssueNotInstalled(
                        "issue_sales_invoice_atomic is not on this database (migration 577)") from rpc_err
            # R2.12 adversarial-review fix: a bare substring check on the function's own name misclassifies its OWN RAISE EXCEPTION
            # ('post_journal_atomic: empty entry payload') as "RPC not found" — the same bug class found (and fixed) in
            # services/receipt_service.py's identical check for settle_receipt_atomic. Require the actual missing-function
            # signature (PGRST202, or a raw "function ... does not exist") instead of the function's own name.
            msg = str(rpc_err).lower()
            if "pgrst202" in msg or ("function" in msg and ("does not exist" in msg or "could not find the function" in msg)):
                raise RuntimeError(
                    "post_journal_atomic RPC not found — migration 152 "
                    "(apps/api/migrations/152_atomic_journal_posting.sql) must be "
                    "applied to this database before the API is deployed."
                ) from rpc_err
            raise
        entry_id = result.data
        if not entry_id:
            raise RuntimeError(f"Failed to post journal for ref={reference_no}")
        return entry_id

    def carry_over_vouchers(self, db, firm_id: str, client_id: str, job_id: Optional[str], vouchers: list[dict], *, created_by: Optional[str]) -> list[dict]:
        """Post a batch of vouchers of the books a client came from, each whole or not at all, and answer what became of each (POST-C-154).

        A voucher is `{item_id, voucher, reference_no, narration, entry_type, lines, parties}`: `voucher` is what is kept of it as it stood there, and
        `parties` say which line moved which customer or supplier. The entries are the kernel's own shape, in rupees, and `carry_over_vouchers`
        (migration 944) posts each through `post_journal_atomic`, which asks the balance and the closure of every one."""
        now = datetime.now(timezone.utc).isoformat()
        batch = []
        for v in vouchers:
            debit, credit = (sum(ln[side] for ln in v["lines"]) for side in ("debit_paise", "credit_paise"))
            if debit != credit or debit <= 0:
                raise ValueError(f"Voucher {v['reference_no']} does not balance: debit={debit} credit={credit}")
            on = v["voucher"]["voucher_date"]
            batch.append({
                "item_id": v.get("item_id"), "voucher": {**v["voucher"], "total_paise": debit}, "parties": v["parties"],
                "entry": {"firm_id": firm_id, "client_id": client_id, "entry_date": on, "reference_no": v["reference_no"], "narration": v["narration"],
                          "entry_type": v["entry_type"], "is_posted": True, "status": "posted", "posted_at": now, "posted_by": created_by,
                          "created_by": created_by, "is_reversed": False},
                "lines": [{"account_id": ln["account_id"], "debit_paise": ln["debit_paise"], "credit_paise": ln["credit_paise"], "narration": "",
                           "line_order": at, "txn_currency": BASE_CURRENCY, "base_currency": BASE_CURRENCY, "exchange_rate": "1",
                           "txn_debit": ln["debit_paise"], "txn_credit": ln["credit_paise"], "rate_source": "identity", "rate_type": DEFAULT_RATE_TYPE,
                           "rate_date": on} for at, ln in enumerate(v["lines"])],
            })
        return carry_over_rpc(db, batch, firm_id=firm_id, client_id=client_id, job_id=job_id).execute().data or []

    def reverse_entry(
        self,
        db,
        firm_id: str,
        entry_id: str,
        reversal_date: str,
        narration: Optional[str] = None,
        created_by: Optional[str] = None,
    ) -> str:
        """Post an equal-and-opposite reversal of a posted journal entry THROUGH the
        kernel — the single reversal path used by manual journal reversal AND by
        document cancellation (sales invoice / purchase bill).

        Append-only: the original entry is never modified or deleted (immutability
        preserved); a new balanced entry with swapped debit/credit is posted and
        linked via reversal_of. Firm-scoped. `created_by` MUST be the internal
        users.id. Returns the reversal entry id.

        Raises HTTPException: 404 (not found in firm), 422 (not posted / no lines),
        409 (already a reversal / already reversed).
        """
        res = (db.table("journal_entries").select("*")
               .eq("id", entry_id).eq("firm_id", firm_id).limit(1).execute())
        orig = (res.data or [None])[0]
        if not orig:
            raise HTTPException(status_code=404, detail="Journal entry not found")
        if not orig.get("is_posted"):
            raise HTTPException(status_code=422, detail="Only posted journal entries can be reversed")
        if orig.get("reversal_of"):
            raise HTTPException(status_code=409, detail="This entry is itself a reversal — cannot reverse a reversal")
        already = (db.table("journal_entries").select("id")
                   .eq("firm_id", firm_id).eq("reversal_of", entry_id).limit(1).execute().data)
        if already:
            raise HTTPException(status_code=409, detail=f"Journal {entry_id} has already been reversed")

        lines = (db.table("journal_lines").select("*")
                 .eq("journal_entry_id", entry_id).execute().data) or []
        if not lines:
            raise HTTPException(status_code=422, detail="Cannot reverse a journal entry with no lines")

        narration = narration or f"Reversal of journal {cited_as(orig.get('voucher_no'), orig.get('reference_no')) or entry_id}"
        rev_lines = [{
            "account_id":   l["account_id"],
            "debit_paise":  int(l.get("credit_paise") or 0),
            "credit_paise": int(l.get("debit_paise") or 0),
            "narration":    narration,
            # The same department, party and document as the line it undoes. Without the first the cost stayed with the department and its reversal went
            # to none; without the others the party's account and the invoice kept what the entry had settled (migration 983).
            "cost_centre_id": l.get("cost_centre_id"),
            **{name: l.get(name) for name in LINE_NAMES},
        } for l in lines]
        # IN THE CURRENCY IT WAS WRITTEN IN (POST-A-617). An entry with a foreign line is undone in that currency, at the same rate. Reversed
        # in rupees alone it left the foreign amount standing: the account's balance in dollars, which counts only dollar lines, still held
        # money that was no longer there, and the period-end revaluation retranslated it. The rate is the original's and nobody chooses one
        # here, so this asks no currency policy: switching multi-currency off must not make an entry impossible to undo.
        if any((l.get("txn_currency") or BASE_CURRENCY).upper() != BASE_CURRENCY for l in lines):
            for mirror, l in zip(rev_lines, lines, strict=True):
                mirror.update(txn_currency=l.get("txn_currency"), exchange_rate=l.get("exchange_rate"),
                              txn_debit=int(l.get("txn_credit") or 0), txn_credit=int(l.get("txn_debit") or 0),
                              rate_source=l.get("rate_source"), rate_type=l.get("rate_type"), rate_date=l.get("rate_date"))
        # Keyed on the ORIGINAL ENTRY's id, not its reference_no: the entry id
        # is globally unique, while references can repeat across documents
        # (e.g. a vendor bill_no equal to a sales invoice_no) — REV-{ref} let
        # a second same-day cancellation dedup onto the FIRST document's
        # reversal via _create_journal's (firm, client, reference_no,
        # entry_date) idempotency key, leaving the second document flipped to
        # cancelled with its journal still live on the books. Retrying the
        # SAME entry's reversal stays idempotent (same id → same reference).
        ref = f"REV-{str(entry_id)[:8].upper()}"
        reversal_id = self._create_journal(
            db=db, firm_id=firm_id, client_id=orig["client_id"], entry_date=reversal_date,
            reference_no=ref, narration=narration, entry_type=orig.get("entry_type") or "Journal",
            lines=rev_lines, is_posted=True, created_by=created_by, reversal_of=entry_id,
            # task #102: propagate the ORIGINAL entry's source_type/source_id onto
            # the reversal — a source_id lookup (idx_je_source) for the document
            # that triggered the original posting should surface BOTH it and its
            # reversal, not just the original. No-op for existing callers whose
            # journals never populated these (e.g. receipts/payments before this
            # task started stamping them — see journal_for_receipt/
            # journal_for_purchase_payment).
            source_type=orig.get("source_type"), source_id=orig.get("source_id"),
        )
        # The ORIGINAL's is_reversed stamp is no longer issued here. It is done
        # inside post_journal_atomic, in the SAME transaction as the reversal
        # insert (migration 274).
        #
        # It used to be this line, a separate PostgREST UPDATE — which fails
        # with 42501 whenever the API runs as `authenticated`, because
        # journal_entries grants that role SELECT and nothing else. The reversal
        # committed, the stamp did not, and the CA was shown a 500 over a
        # reversal that had posted. Doing it in the RPC also makes the two facts
        # — a reversal exists, its original is flagged — unable to diverge.
        return reversal_id


# Module-level singleton
phase2_journal_service = Phase2JournalService()
