"""
FXRevaluationService — period-end UNREALIZED FX revaluation (Multi-Currency Phase 4).

Ind AS 21 / AS 11: monetary items in a foreign currency are retranslated at the
closing rate at period end; the difference is an unrealized exchange gain/loss.
Here it is booked as a GL overlay on the AR/AP control accounts against
Unrealized FX Gain/Loss, then AUTO-REVERSED on day 1 of the next period — so the
sub-ledger and individual documents keep their frozen booking rates (historical
data is never modified) and realized FX is recognised only on actual settlement.

Design guarantees (Task 5/6):
  • Idempotent / re-runnable / self-healing — a run posts only the DELTA needed to
    reach the new target (target − cumulative already posted for that key). Same
    rate ⇒ delta 0 ⇒ nothing posted. Rate changed before close ⇒ the delta corrects
    it. Everything is append-only through the posting kernel; nothing is edited.
  • Validations — missing closing rate, unsupported currency, and closed/locked
    period are rejected with clear messages.

NOT here (Phase 5): foreign TB/BS/P&L, presentation currency, translation reserve.
A foreign bank account's balance is its own ledger's foreign amounts: receipts and payments in its currency,
and since POST-A-617 the entries of `services/foreign_bank_entry_service` (its statement is not imported).
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException

from domain.accounting import journal_source as JS
from domain.currency.conversion import to_base_minor
from domain.currency import currency_service
from domain.currency.fx_writer import fx_writer
from domain.currency.open_in_currency import what_is_open
from domain.day_text import day_text
from services import open_on_a_day
from services.period_validation_service import period_validation_service
from services.phase2_journal_service import phase2_journal_service as K
from core.db_paging import fetch_all
from core.db_provider import privileged_for

_BASE = "INR"


def _next_day(period_end: str) -> str:
    return (date.fromisoformat(str(period_end)[:10]) + timedelta(days=1)).isoformat()


class FXRevaluationService:
    def _open_receivables(self, db, firm_id, client_id, period_end):
        # What was open at the end of the period, whatever has been paid since: a year-end is restated months after it (AS 11 paragraph 11(a), POST-A-983).
        then = open_on_a_day.then(db, firm_id, client_id, open_on_a_day.CUSTOMER, period_end)

        def read():
            return (db.table("client_sales_invoices")
                             .select("id, txn_currency, exchange_rate, total_paise, paid_paise, credited_paise, debit_note_paise, outstanding_paise, txn_total, paid_txn, credited_txn, "
                                     "debit_note_txn, txn_outstanding, status, invoice_date")
                             .eq("firm_id", firm_id).eq("client_id", client_id))
        rows = then.rows(read, label="fx_revaluation.invoices_then") if then else fetch_all(read)
        out = []
        for r in rows:
            if (r.get("txn_currency") or "INR").upper() == _BASE:
                continue
            if then is None and (r.get("status") or "") in ("draft", "cancelled", "paid"):
                continue
            if str(r.get("invoice_date") or "")[:10] > str(period_end)[:10]:
                continue
            left = what_is_open(r, is_bill=False)          # both figures count the notes (CGST Act s.34), as every other reader's do
            if left.minor > 0:
                out.append(((r.get("txn_currency") or "").upper(), left.minor, left.paise))
        return out + self._credit_on_notes(db, firm_id, client_id, period_end, is_bill=False, then=then)

    def _credit_on_notes(self, db, firm_id, client_id, period_end, *, is_bill: bool, then):
        """What is left of the notes in a foreign currency, taken OFF what the account is owed: it stands in the same account and is a sum payable in a determinable amount of
        money, which is a monetary item (AS 11 paragraph 7.11), so it moves with the closing rate like the documents beside it (POST-A-585)."""
        from domain.accounting.note_credit import credit_left_on_notes
        return [(n["currency"], -n["left_minor"], -n["left_paise"])
                for n in credit_left_on_notes(db, firm_id, client_id, is_bill=is_bill, as_of=period_end, abroad_only=True,
                                              held=then.held("debit_note" if is_bill else "credit_note") if then else None)]

    def _open_payables(self, db, firm_id, client_id, period_end):
        then = open_on_a_day.then(db, firm_id, client_id, open_on_a_day.VENDOR, period_end)

        def read():
            return (db.table("purchase_bills")
                             .select("id, txn_currency, exchange_rate, net_payable_paise, paid_paise, debited_paise, credit_note_paise, outstanding_paise, txn_net_payable, paid_txn, "
                                     "debited_txn, credit_note_txn, txn_outstanding, status, bill_date")
                             .eq("firm_id", firm_id).eq("client_id", client_id))
        rows = then.rows(read, label="fx_revaluation.bills_then") if then else fetch_all(read)
        out = []
        for r in rows:
            if (r.get("txn_currency") or "INR").upper() == _BASE:
                continue
            if then is None and (r.get("status") or "") in ("draft", "cancelled", "paid"):
                continue
            if str(r.get("bill_date") or "")[:10] > str(period_end)[:10]:
                continue
            left = what_is_open(r, is_bill=True)
            if left.minor > 0:
                out.append(((r.get("txn_currency") or "").upper(), left.minor, left.paise))
        return out + self._credit_on_notes(db, firm_id, client_id, period_end, is_bill=True, then=then)

    def _open_bank_balances(self, db, firm_id, client_id, period_end):
        """Open FOREIGN bank balances (Phase 5). Each foreign-currency bank account is
        revalued against ITS OWN GL account, so it is keyed by that account id
        (item_ref). foreign balance = Σ(txn_debit − txn_credit) over the account's
        posted journal lines; carrying base = Σ(debit − credit) in paise — both
        derived purely from posted data (no historical recompute).

        A READ THAT FAILS RAISES (POST-A-342). This used to answer "no foreign bank data" on any error, on the reasoning that
        `bank_accounts.currency` might not exist yet; it has existed since the multi-currency migrations, so the only thing the
        swallow could still hide was an outage, and the revaluation then ran WITHOUT the foreign bank accounts and said nothing:
        a year-end that looked complete and was not."""
        banks = (privileged_for(db).table("bank_accounts")
                 .select("id, currency, coa_account_id")
                 .eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
        out = []
        for b in banks:
            ccy = (b.get("currency") or _BASE).upper()
            acct = b.get("coa_account_id")
            if ccy == _BASE or not acct:
                continue
            foreign, base = self._account_foreign_and_base(db, firm_id, client_id, acct, period_end, ccy)
            if foreign != 0 or base != 0:
                out.append((ccy, acct, foreign, base))
        return out

    def _account_foreign_and_base(self, db, firm_id, client_id, account_id, as_of, currency):
        """Σ(txn_debit − txn_credit) [foreign] and Σ(debit − credit) [base paise] over an
        account's posted journal lines dated on/before `as_of`, counting ONLY lines in
        the account's own `currency`.

        Filtering by currency is essential: the base-INR revaluation overlay this service
        posts back onto the same bank account is stamped txn_currency='INR', so excluding
        it keeps BOTH the foreign holding and its carrying base at the original booked
        values across re-runs — that is what makes the delta idempotent/self-healing
        (exactly as AR/AP read the document, not the overlay)."""
        entries = fetch_all(lambda: db.table("journal_entries").select("id, entry_date, is_posted, deleted_at")
                                .eq("firm_id", firm_id).eq("client_id", client_id)
                                .eq("is_posted", True).is_("deleted_at", "null"))
        keep = {e["id"] for e in entries if str(e.get("entry_date") or "")[:10] <= str(as_of)[:10]}
        if not keep:
            return 0, 0
        lines = fetch_all(lambda: db.table("journal_lines")
                              .select("id, journal_entry_id, account_id, debit_paise, credit_paise, txn_debit, txn_credit, txn_currency")
                              .eq("account_id", account_id))
        cur = (currency or _BASE).upper()
        foreign = base = 0
        for l in lines:
            if l.get("journal_entry_id") not in keep:
                continue
            if (l.get("txn_currency") or _BASE).upper() != cur:
                continue
            base += int(l.get("debit_paise") or 0) - int(l.get("credit_paise") or 0)
            foreign += int(l.get("txn_debit") or 0) - int(l.get("txn_credit") or 0)
        return foreign, base

    def _prior_runs(self, db, firm_id, client_id, period_end, currency, item_type, item_ref=None):
        """Prior revaluation runs for this key → (cumulative_delta, run_count). The
        cumulative is what has already been posted; the next run posts target − it.
        item_ref is NULL for the aggregate AR/AP keys and the bank's GL account id for
        a per-account bank revaluation."""
        q = (db.table("fx_revaluations").select("delta_paise, item_ref")
             .eq("firm_id", firm_id).eq("client_id", client_id).eq("period_end", period_end)
             .eq("currency", currency).eq("item_type", item_type))
        if item_ref is None:
            rows = [r for r in (q.execute().data or []) if r.get("item_ref") in (None, "")]
        else:
            rows = q.eq("item_ref", item_ref).execute().data or []
        return sum(int(r.get("delta_paise") or 0) for r in rows), len(rows)

    def _exposure(self, db, firm_id, client_id, period_end) -> dict:
        """Open foreign exposure per (currency, item_type, item_ref).

        AR/AP are aggregated (item_ref=None); each foreign BANK account is its
        own item, keyed by its GL account so multiple same-currency accounts
        never collide.
        """
        exposure: dict = {}   # (currency, item_type, item_ref) -> [foreign_out, carrying_base]
        for ccy, f, b in self._open_receivables(db, firm_id, client_id, period_end):
            k = (ccy, "receivable", None); e = exposure.setdefault(k, [0, 0]); e[0] += f; e[1] += b
        for ccy, f, b in self._open_payables(db, firm_id, client_id, period_end):
            k = (ccy, "payable", None); e = exposure.setdefault(k, [0, 0]); e[0] += f; e[1] += b
        for ccy, acct_id, f, b in self._open_bank_balances(db, firm_id, client_id, period_end):
            k = (ccy, "bank", acct_id); e = exposure.setdefault(k, [0, 0]); e[0] += f; e[1] += b
        return exposure

    def plan(self, db, firm_id: str, client_id: str, period_end: str,
             closing_rates: dict | None = None) -> dict:
        """WHAT A REVALUATION WOULD POST, WRITING NOTHING.

        The same walk `revalue` posts from, so what a CA is shown before
        confirming is what gets posted — `GET /api/fixed-assets/{id}/disposal-preview`
        applies the same discipline for the same reason. Two compositions of
        `_exposure` + `_prior_runs` would be two definitions of the answer, and
        they would drift.

        UNLIKE `revalue` THIS DOES NOT RAISE ON A MISSING RATE. A preview is
        most useful BEFORE the CA has typed any rate at all: the whole point of
        opening it is to find out which currencies need one. So a row whose
        rate is absent or unusable is returned with `rate_gap` set and no
        target, and `currencies` names every currency the period is exposed in.
        `revalue` keeps its own strict validation and refuses — a rate nobody
        supplied cannot be guessed, and an exchange difference is a real
        posting to the P&L.

        The PERIOD LOCK is deliberately not asked here. A preview of a locked
        period is still worth reading (it says what the year-end adjustment
        would have been), and the caller that POSTS asks
        `period_validation_service` exactly as it always has.
        """
        period_end = str(period_end)[:10]
        rates = closing_rates or {}
        exposure = self._exposure(db, firm_id, client_id, period_end)

        rows = []
        for (ccy, item_type, item_ref), (foreign_out, carrying_base) in sorted(
                exposure.items(), key=lambda kv: (kv[0][0], kv[0][1], str(kv[0][2] or ""))):
            row = {"currency": ccy, "item_type": item_type, "item_ref": item_ref,
                   "foreign_outstanding": foreign_out, "carrying_base_paise": carrying_base,
                   "closing_rate": None, "target_paise": None, "prior_paise": None,
                   "delta_paise": None, "run_count": 0, "rate_gap": None}
            cur = currency_service.get_currency(db, ccy)
            if not cur:
                row["rate_gap"] = f"{ccy} is not in the currency master."
                rows.append(row); continue
            if ccy not in rates:
                row["rate_gap"] = (
                    f"No closing rate recorded for {ccy} at {day_text(period_end)}. AS 11 "
                    f"retranslates a monetary item at the CLOSING rate, which is "
                    f"a fact about that date — record it and run again.")
                rows.append(row); continue
            rc = Decimal(str(rates[ccy]))
            if rc <= 0:
                row["rate_gap"] = f"The closing rate for {ccy} must be positive."
                rows.append(row); continue

            minor = int(cur.get("minor_unit", 2))
            revalued = to_base_minor(foreign_out, rc, minor)
            # AR and BANK are assets, AP is a liability; the target adjustment to the
            # carrying base is the same signed quantity (revalued − carrying) for all —
            # only the journal direction differs (handled in _post_reval).
            target = revalued - carrying_base
            prior, run_count = self._prior_runs(db, firm_id, client_id, period_end,
                                                ccy, item_type, item_ref)
            row.update({"closing_rate": str(rc), "target_paise": target,
                        "prior_paise": prior, "delta_paise": target - prior,
                        "run_count": run_count})
            rows.append(row)

        return {
            "period_end": period_end,
            "reversal_date": _next_day(period_end),
            "rows": rows,
            "currencies": sorted({r["currency"] for r in rows}),
            "rate_gaps": [r["rate_gap"] for r in rows if r["rate_gap"]],
            "would_post": sum(1 for r in rows if (r["delta_paise"] or 0) != 0),
        }

    def revalue(self, db, firm_id: str, client_id: str, period_end: str,
                closing_rates: dict, actor: dict | None = None) -> dict:
        """Revalue open foreign AR/AP at `period_end` using `closing_rates`
        ({currency: rate}). Idempotent/self-healing. Returns a summary."""
        actor = actor or {}
        period_end = str(period_end)[:10]
        reversal_date = _next_day(period_end)
        # Validation: the period and its reversal day must not be in a locked FY.
        period_validation_service.validate_posting_date(firm_id or "", period_end)
        period_validation_service.validate_posting_date(firm_id or "", reversal_date)

        exposure = self._exposure(db, firm_id, client_id, period_end)

        # Validate closing rates + currencies up front (Task 6). UNCHANGED: the
        # posting path refuses rather than reporting, which is why `plan` above
        # is a separate answer and not this one with the raises removed.
        for (ccy, _item, _ref) in exposure:
            cur = currency_service.get_currency(db, ccy)
            if not cur:
                raise HTTPException(status_code=422, detail=f"Unsupported currency in revaluation: {ccy}.")
            if ccy not in closing_rates and str(ccy) not in {str(x) for x in closing_rates}:
                raise HTTPException(status_code=422, detail=f"Missing closing rate for {ccy} at {day_text(period_end)}.")
            rate = Decimal(str(closing_rates[ccy]))
            if rate <= 0:
                raise HTTPException(status_code=422, detail=f"Closing rate for {ccy} must be positive.")

        results = []
        for planned in self.plan(db, firm_id, client_id, period_end, closing_rates)["rows"]:
            ccy = planned["currency"]; item_type = planned["item_type"]
            item_ref = planned["item_ref"]
            target = planned["target_paise"]; delta = planned["delta_paise"]
            run_count = planned["run_count"]
            rc = Decimal(str(planned["closing_rate"]))
            if delta == 0:
                results.append({"currency": ccy, "item_type": item_type, "item_ref": item_ref,
                                "target_paise": target, "delta_paise": 0, "journal_entry_id": None})
                continue

            entry_id = self._post_reval(db, firm_id, client_id, period_end, ccy, item_type,
                                        delta, actor, run_count + 1, item_ref)
            reversal_id = K.reverse_entry(
                db, firm_id=firm_id, entry_id=entry_id, reversal_date=reversal_date,
                narration=f"Auto-reversal of {ccy} {item_type} revaluation {day_text(period_end)}",
                created_by=actor.get("id"))

            wdb = fx_writer(db)
            wdb.table("fx_revaluations").insert({
                "firm_id": firm_id, "client_id": client_id, "period_end": period_end,
                "currency": ccy, "item_type": item_type, "item_ref": item_ref, "closing_rate": str(rc),
                "target_adjustment_paise": target, "delta_paise": delta,
                "journal_entry_id": entry_id, "reversal_entry_id": reversal_id,
                "run_by": actor.get("id"),
            }).execute()
            wdb.table("fx_adjustments").insert({
                "firm_id": firm_id, "client_id": client_id, "kind": "unrealized",
                "document_type": "revaluation", "document_id": entry_id, "currency": ccy,
                "closing_rate": str(rc), "base_delta_paise": delta,
                "journal_entry_id": entry_id, "rate_source": "closing",
                "created_by": actor.get("id"),
            }).execute()
            results.append({"currency": ccy, "item_type": item_type, "item_ref": item_ref,
                            "target_paise": target, "delta_paise": delta, "journal_entry_id": entry_id,
                            "reversal_entry_id": reversal_id})
        return {"period_end": period_end, "reversal_date": reversal_date, "adjustments": results}

    def _post_reval(self, db, firm_id, client_id, period_end, ccy, item_type, delta, actor, run_seq, item_ref=None) -> str:
        """Post the delta revaluation journal (base INR) through the kernel.

        Receivable / Bank (assets): a positive delta means the asset is worth more →
        Dr asset / Cr Unrealized FX (gain). Payable (liability): a positive delta means
        we owe more → Cr AP / Dr Unrealized FX (loss). Negative deltas swap the sides."""
        fx_id = K._find_account(db, firm_id, client_id, "%Foreign Exchange%", system_key="fx_unrealized")
        ref_suffix = f"-{str(item_ref)[:8]}" if item_ref else ""
        if item_type in ("receivable", "bank"):
            if item_type == "bank":
                ctrl = item_ref            # the specific foreign bank account's GL account
                asset_label = "Bank revaluation"
            else:
                ctrl = K._find_account(db, firm_id, client_id, "%Trade Receivable%", system_key="ar")
                asset_label = "AR revaluation"
            if delta > 0:      # asset up (Dr), unrealized gain (Cr)
                lines = [{"account_id": ctrl, "debit_paise": delta, "credit_paise": 0, "narration": asset_label},
                         {"account_id": fx_id, "debit_paise": 0, "credit_paise": delta, "narration": "Unrealized FX gain"}]
            else:              # asset down (Cr), unrealized loss (Dr)
                d = -delta
                lines = [{"account_id": fx_id, "debit_paise": d, "credit_paise": 0, "narration": "Unrealized FX loss"},
                         {"account_id": ctrl, "debit_paise": 0, "credit_paise": d, "narration": asset_label}]
        else:  # payable
            ctrl = K._find_account(db, firm_id, client_id, "%Trade Payable%", system_key="ap")
            if delta > 0:      # AP up (Cr), unrealized loss (Dr)
                lines = [{"account_id": fx_id, "debit_paise": delta, "credit_paise": 0, "narration": "Unrealized FX loss"},
                         {"account_id": ctrl, "debit_paise": 0, "credit_paise": delta, "narration": "AP revaluation"}]
            else:              # AP down (Dr), unrealized gain (Cr)
                d = -delta
                lines = [{"account_id": ctrl, "debit_paise": d, "credit_paise": 0, "narration": "AP revaluation"},
                         {"account_id": fx_id, "debit_paise": 0, "credit_paise": d, "narration": "Unrealized FX gain"}]
        # run_seq makes each self-healing delta a distinct reference so the kernel's
        # idempotency dedup never collapses a genuine delta onto a prior run; the item_ref
        # suffix keeps two same-currency bank accounts distinct.
        ref = f"FXREVAL-{period_end}-{ccy}-{item_type[:3].upper()}{ref_suffix}-{run_seq}"
        return K._create_journal(
            db=db, firm_id=firm_id, client_id=client_id, entry_date=period_end,
            reference_no=ref, narration=f"Unrealized FX revaluation — {ccy} {item_type} @ {day_text(period_end)}",
            entry_type="Journal", source_type=JS.FX_REVALUATION, lines=lines, created_by=actor.get("id"))


fx_revaluation_service = FXRevaluationService()
