"""Tie a bank line to the ledger entry that already moved the bank for it, list the entries it could be, and untie it (POST-A-660).

The rule is `domain/banking/tie.py`. This module reads what the rule needs, under the firm and the line's own client, and writes
the line, and nothing else: a tie posts no journal and changes no entry. The line becomes `posted` against the entry, with
`matched_entity_type = 'journal_entry'`, so the bank register shows it as in the books and the reconciliation accepts it (it
reconciles posted lines, by `posted_journal_id`). The audit log is written FIRST and a refusal to write it refuses the tie,
because the log is the only account of who said that this line and that entry were the same money.

UNTYING is the undo of a tied line (`bank_posting_service.undo` hands a tied line here): it puts the line back to unmatched and
reverses nothing, because the entry was never the line's to reverse. A line that is part of a completed reconciliation is
refused before it reaches here, as any posted line is.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core.db_provider import privileged_for
from domain.accounting.voucher_numbers import cited_as
from domain.banking import tie as rule
from domain.payroll import remittance_match


def _day(value) -> date:
    return date.fromisoformat(str(value)[:10])


def _bank_ledger(db, firm_id: str, txn: dict) -> str:
    from services.bank_posting_service import bank_posting_service
    return bank_posting_service._resolve_bank(db, firm_id, txn, None)


def _entry(db, firm_id: str, client_id: str, journal_entry_id: str) -> Optional[dict]:
    # Spelled out so the column check can read it; the last three are remittance_match.ENTRY_STATE_COLUMNS, which a test holds.
    rows = (db.table("journal_entries")
            .select("id, entry_date, reference_no, narration, source_type, source_id, deleted_at, is_posted, is_reversed, reversal_of")
            .eq("id", journal_entry_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    return rows[0] if rows else None


def _movement(db, journal_entry_id: str, ledger_id: str) -> int:
    lines = (db.table("journal_lines").select("debit_paise, credit_paise")
             .eq("journal_entry_id", journal_entry_id).eq("account_id", ledger_id).execute().data) or []
    return rule.entry_movement_paise(lines)


def _tied_elsewhere(db, firm_id: str, client_id: str, journal_entry_id: str, txn_id: str) -> bool:
    rows = (privileged_for(db).table("bank_transactions").select("id")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("posted_journal_id", journal_entry_id)
            .neq("id", txn_id).limit(1).execute().data) or []
    return bool(rows)


def of_a_returned_cheque(db, firm_id: str, client_id: str, entries: list[dict]) -> set[str]:
    """The ids, among these entries, that are a returned cheque's: its document's own entry, or the one that undid it (POST-B-234). Asked
    of the receipt, the payment or the bank line that says so (`cheque_returned_on`), and only for entries that are reversed or reversals,
    so an ordinary list costs nothing."""
    original = {str(e["id"]): str(e.get("reversal_of") or e["id"]) for e in entries
                if remittance_match.entry_state(e) in (rule.ENTRY_REVERSED, rule.ENTRY_REVERSAL)}
    if not original:
        return set()
    ids = sorted(set(original.values()))
    returned = {str(r["journal_entry_id"]) for r in (privileged_for(db).table("receipts").select("journal_entry_id, cheque_returned_on")
                .eq("firm_id", firm_id).eq("client_id", client_id).in_("journal_entry_id", ids).execute().data) or []
                if r.get("cheque_returned_on")}
    returned |= {str(r["journal_entry_id"]) for r in (privileged_for(db).table("purchase_payments")
                 .select("journal_entry_id, cheque_returned_on")
                 .eq("firm_id", firm_id).eq("client_id", client_id).in_("journal_entry_id", ids).execute().data) or []
                 if r.get("cheque_returned_on")}
    returned |= {str(r["posted_journal_id"]) for r in (privileged_for(db).table("bank_transactions")
                 .select("posted_journal_id, cheque_returned_on")
                 .eq("firm_id", firm_id).eq("client_id", client_id).in_("posted_journal_id", ids).execute().data) or []
                 if r.get("cheque_returned_on")}
    return {e for e, o in original.items() if o in returned}


def _get_txn(db, firm_id: str, txn_id: str) -> dict:
    from services.bank_posting_service import bank_posting_service
    return bank_posting_service._get_txn(db, firm_id, txn_id)


#: At most this many entries of the window are read for candidates; past it the answer says it stopped (`has_more`).
CANDIDATE_READ_MAX = 500


def candidates(db, firm_id: str, txn_id: str) -> dict:
    """The entries this line could be tied to: in the books, within the window, moving this bank by exactly the line's amount
    and direction, and not already another line's. An empty list is an answer: nothing in the books is this money.

    Three reads whatever the window holds (the entries, their lines on this bank's ledger, and the lines already tied to any of
    them), never one per entry: the API is in Singapore and the database in Mumbai."""
    txn = _get_txn(db, firm_id, txn_id)
    client_id, line_day, line_paise = txn["client_id"], _day(txn["transaction_date"]), rule.line_movement_paise(txn)
    ledger = _bank_ledger(db, firm_id, txn)
    lo, hi = line_day - timedelta(days=rule.WINDOW_DAYS), line_day + timedelta(days=rule.WINDOW_DAYS)
    entries = (db.table("journal_entries")
               .select("id, entry_date, reference_no, voucher_no, narration, source_type, deleted_at, is_posted, is_reversed, reversal_of")
               .eq("firm_id", firm_id).eq("client_id", client_id)
               .gte("entry_date", lo.isoformat()).lte("entry_date", hi.isoformat())
               .order("entry_date").order("id").limit(CANDIDATE_READ_MAX + 1).execute().data) or []
    has_more = len(entries) > CANDIDATE_READ_MAX
    window = entries[:CANDIDATE_READ_MAX]
    returned = of_a_returned_cheque(db, firm_id, client_id, window)
    live = [e for e in window if str(e["id"]) in returned
            or (e.get("source_type") != "bank_transaction" and remittance_match.entry_state(e) == rule.ENTRY_LIVE)]
    ids = [str(e["id"]) for e in live]
    moved: dict[str, int] = {}
    taken: set[str] = set()
    if ids:
        for r in (db.table("journal_lines").select("journal_entry_id, debit_paise, credit_paise")
                  .in_("journal_entry_id", ids).eq("account_id", ledger).execute().data) or []:
            key = str(r["journal_entry_id"])
            moved[key] = moved.get(key, 0) + rule.entry_movement_paise([r])
        taken = {str(r["posted_journal_id"]) for r in (privileged_for(db).table("bank_transactions").select("posted_journal_id")
                 .eq("firm_id", firm_id).eq("client_id", client_id).in_("posted_journal_id", ids)
                 .neq("id", txn_id).execute().data) or []}
    out = [{"journal_entry_id": e["id"], "entry_date": str(e["entry_date"])[:10], "reference_no": cited_as(e.get("voucher_no"), e.get("reference_no")) or None,
            "narration": e.get("narration"), "source_type": e.get("source_type"), "cheque_returned": str(e["id"]) in returned}
           for e in live if moved.get(str(e["id"])) == line_paise and str(e["id"]) not in taken]
    return {"transaction_id": txn_id, "amount_paise": abs(line_paise), "direction": "in" if line_paise > 0 else "out",
            "window_days": rule.WINDOW_DAYS, "entries": out, "has_more": has_more}


def tie(db, firm_id: str, txn_id: str, journal_entry_id: str, actor: Mapping[str, Any]) -> dict:
    txn = _get_txn(db, firm_id, txn_id)
    client_id = txn["client_id"]
    entry = _entry(db, firm_id, client_id, journal_entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="That journal entry is not an entry of this client.")
    ledger = _bank_ledger(db, firm_id, txn)
    why = rule.refusal(
        line_status=txn.get("match_status"), entry_state=remittance_match.entry_state(entry),
        line_paise=rule.line_movement_paise(txn), entry_paise=_movement(db, journal_entry_id, ledger),
        line_day=_day(txn["transaction_date"]), entry_day=_day(entry["entry_date"]),
        tied_elsewhere=_tied_elsewhere(db, firm_id, client_id, journal_entry_id, txn_id),
        cheque_returned=str(entry["id"]) in of_a_returned_cheque(db, firm_id, client_id, [entry]))
    if why:
        raise HTTPException(status_code=409 if "already" in why else 422, detail=why)
    from services.audit_service import log_event
    try:
        log_event(firm_id, "bank_transaction", txn_id, "tie_to_entry", actor_id=actor.get("auth_user_id"),
                  old_data={"match_status": txn.get("match_status")},
                  new_data={"match_status": "posted", "posted_journal_id": journal_entry_id},
                  metadata={"client_id": client_id, "source": "bank_tie"})
    except Exception as exc:                                  # noqa: BLE001
        raise HTTPException(status_code=503, detail=(
            "The bank line was not tied, because the audit log could not be written just now and it is the only account of "
            "who tied it. Nothing changed; try again in a moment.")) from exc
    done = (privileged_for(db).table("bank_transactions").update({
        "match_status": "posted", "posted_journal_id": journal_entry_id, "matched_entity_type": "journal_entry",
        "matched_entity_id": journal_entry_id, "posted_at": _now(), "posted_by": actor.get("id"), "updated_at": _now(),
    }).eq("id", txn_id).eq("firm_id", firm_id).eq("match_status", txn.get("match_status")).execute().data) or []
    if not done:
        raise HTTPException(status_code=409, detail="The bank line changed while it was being tied. Reload it and try again.")
    return {"id": txn_id, "match_status": "posted", "posted_journal_id": journal_entry_id, "tied": True}


def is_a_tie(txn: dict, entry: Optional[dict]) -> bool:
    """A posted line whose entry it did not write: matched to a journal entry that is not the line's own bank posting."""
    if txn.get("matched_entity_type") != "journal_entry" or not entry:
        return False
    return not (entry.get("source_type") == "bank_transaction" and str(entry.get("source_id")) == str(txn.get("id")))


def untie(db, firm_id: str, txn: dict, actor: Mapping[str, Any]) -> dict:
    """Put a tied line back to unmatched, reversing nothing."""
    txn_id, journal_id = txn["id"], txn.get("posted_journal_id")
    from services.audit_service import log_event
    try:
        log_event(firm_id, "bank_transaction", txn_id, "untie_from_entry", actor_id=actor.get("auth_user_id"),
                  old_data={"match_status": "posted", "posted_journal_id": journal_id},
                  new_data={"match_status": "unmatched"}, metadata={"client_id": txn.get("client_id"), "source": "bank_tie"})
    except Exception as exc:                                  # noqa: BLE001
        raise HTTPException(status_code=503, detail=(
            "The bank line was not untied, because the audit log could not be written just now. Nothing changed; try again in "
            "a moment.")) from exc
    privileged_for(db).table("bank_transactions").update({
        "match_status": "unmatched", "posted_journal_id": None, "matched_entity_type": None, "matched_entity_id": None,
        "posted_at": None, "posted_by": None, "updated_at": _now(),
    }).eq("id", txn_id).eq("firm_id", firm_id).eq("match_status", "posted").execute()
    return {"id": txn_id, "match_status": "unmatched", "untied_from": journal_id, "reversal_journal_id": None}


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
