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

from datetime import date
from typing import Any, Mapping, Optional

from fastapi import HTTPException

from core.db_paging import IN_CHUNK, fetch_all, fetch_all_in
from core.db_provider import privileged_for
from domain.accounting.voucher_numbers import cited_as
from domain.banking import posting_map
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


def _bank_ledgers(db, firm_id: str, client_id: str, txns: list[dict]) -> dict[str, str]:
    """{line id: the ledger account of the bank the line came out of}. A line whose statement names no bank account, or an account with no
    ledger, is not in it: nothing can be said about which entries moved its bank. Two reads whatever the page holds."""
    statements = sorted({str(t["statement_id"]) for t in txns if t.get("statement_id")})
    if not statements:
        return {}
    account_of = {str(r["id"]): r.get("bank_account_id") for r in (
        privileged_for(db).table("bank_statements").select("id, bank_account_id")
        .eq("firm_id", firm_id).eq("client_id", client_id).in_("id", statements).execute().data) or []}
    accounts = sorted({str(a) for a in account_of.values() if a})
    if not accounts:
        return {}
    ledger_of = {str(r["id"]): r.get("coa_account_id") for r in (
        privileged_for(db).table("bank_accounts").select("id, coa_account_id")
        .eq("firm_id", firm_id).eq("client_id", client_id).in_("id", accounts).execute().data) or []}
    out = {}
    for t in txns:
        ledger = ledger_of.get(str(account_of.get(str(t.get("statement_id")))))
        if ledger:
            out[str(t["id"])] = str(ledger)
    return out


def _lines_that_moved(db, ledgers: list[str], amounts: list[int], *, money_in: bool) -> list[dict]:
    """The journal lines on these bank ledgers for exactly one of these amounts, on the side the bank moved: money in debits it. What
    comes back is the size of the answer (the entries of these amounts), never of the ledger."""
    side = "debit_paise" if money_in else "credit_paise"
    out: list[dict] = []
    for i in range(0, len(amounts), IN_CHUNK):
        part = amounts[i:i + IN_CHUNK]
        out += fetch_all(lambda part=part: db.table("journal_lines").select("id, journal_entry_id, account_id, debit_paise, credit_paise")
                         .in_("account_id", ledgers).in_(side, part), label="bank_tie.lines_that_moved")
    return out


def money_in_the_books(db, firm_id: str, client_id: str, txns: list[dict]) -> dict[str, list[dict]]:
    """{line id: the entries already in the books that the line could be}, for a page of lines of one client.

    An entry is one of them when a tie would accept it (`domain.banking.tie`): live, or a returned cheque's; moving the line's OWN bank by
    exactly its amount and in its direction; dated where that bank could have shown it; and not already another line's. An invoice's or a
    bill's own entry moves no bank, so it is never one, and neither is an entry a bank line posted.

    Five reads whatever the page holds (its statements, their accounts, the lines of these amounts on those ledgers, their entries, and
    the bank lines already tied to any of them), one more where the page holds both directions."""
    ledgers = _bank_ledgers(db, firm_id, client_id, txns)
    moving = [(t, rule.line_movement_paise(t)) for t in txns if str(t["id"]) in ledgers and rule.line_movement_paise(t)]
    if not moving:
        return {}
    accounts = sorted({ledgers[str(t["id"])] for t, _ in moving})
    found: list[dict] = []
    for money_in in (True, False):
        amounts = sorted({abs(m) for _, m in moving if (m > 0) is money_in})
        found += _lines_that_moved(db, accounts, amounts, money_in=money_in)
    moved: dict[tuple[str, str], int] = {}
    for line in found:
        key = (str(line["journal_entry_id"]), str(line["account_id"]))
        moved[key] = moved.get(key, 0) + rule.entry_movement_paise([line])
    ids = sorted({entry for entry, _ in moved})
    if not ids:
        return {}
    entries: list[dict] = fetch_all_in(
        lambda: db.table("journal_entries")
        .select("id, entry_date, reference_no, voucher_no, narration, source_type, source_id, deleted_at, is_posted, is_reversed, reversal_of")
        .eq("firm_id", firm_id).eq("client_id", client_id), "id", ids, label="bank_tie.entries_that_moved")
    returned = of_a_returned_cheque(db, firm_id, client_id, entries)
    live = [e for e in entries if str(e["id"]) in returned
            or (e.get("source_type") != "bank_transaction" and remittance_match.entry_state(e) == rule.ENTRY_LIVE)]
    if not live:
        return {}
    line_of: dict[str, str] = {str(r["posted_journal_id"]): str(r["id"]) for r in fetch_all_in(
        lambda: privileged_for(db).table("bank_transactions").select("id, posted_journal_id")
        .eq("firm_id", firm_id).eq("client_id", client_id), "posted_journal_id", [str(e["id"]) for e in live], label="bank_tie.taken")}
    out: dict[str, list[dict]] = {}
    for t, movement in moving:
        line_day, ledger = _day(t["transaction_date"]), ledgers[str(t["id"])]
        mine = [e for e in live if moved.get((str(e["id"]), ledger)) == movement
                and rule.could_be_the_day(line_day=line_day, entry_day=_day(e["entry_date"]))
                and line_of.get(str(e["id"]), str(t["id"])) == str(t["id"])]
        out[str(t["id"])] = [{
            "journal_entry_id": e["id"], "entry_date": str(e["entry_date"])[:10],
            "reference_no": cited_as(e.get("voucher_no"), e.get("reference_no")) or None, "narration": e.get("narration"),
            "source_type": e.get("source_type"), "source_id": e.get("source_id"), "cheque_returned": str(e["id"]) in returned,
        } for e in sorted(mine, key=lambda e: (str(e["entry_date"])[:10], str(e["id"])))]
    return out


def near_the_line(txn: dict, entries: list[dict]) -> list[dict]:
    """Of the entries a line could be, those dated within a week of it, and only where there are none the earlier ones. A rent paid on the
    fifth of every month is the same amount twelve times over: the month's own payment is what the line is offered, while the search
    behind "Find a match" still lists every one."""
    day = _day(txn["transaction_date"])
    near = [e for e in entries if abs((_day(e["entry_date"]) - day).days) <= rule.WINDOW_DAYS]
    return near or entries


def candidates(db, firm_id: str, txn_id: str) -> dict:
    """The entries this line could be tied to. An empty list is an answer: nothing in the books is this money."""
    txn = _get_txn(db, firm_id, txn_id)
    line_paise = rule.line_movement_paise(txn)
    _bank_ledger(db, firm_id, txn)                            # refuses in words a line whose statement names no bank account
    found = money_in_the_books(db, firm_id, txn["client_id"], [txn]).get(str(txn_id), [])
    return {"transaction_id": txn_id, "amount_paise": abs(line_paise), "direction": "in" if line_paise > 0 else "out",
            "window_days": rule.WINDOW_DAYS, "clears_within_days": rule.CLEARS_WITHIN_DAYS,
            "entries": [{k: e[k] for k in ("journal_entry_id", "entry_date", "reference_no", "narration", "source_type", "cheque_returned")}
                        for e in found], "has_more": False}


#: What a person is told where the document a line is linked to has no entry to tie to.
NO_ENTRY = {
    "receipt": "That receipt has no entry in the books, so the bank line cannot be tied to it. Open the receipt and check it was saved in full.",
    "purchase_payment": "That payment has no entry in the books, so the bank line cannot be tied to it. Open the payment and check it was saved in full.",
}


def entry_of(db, firm_id: str, client_id: str, matched_entity_type: str, matched_entity_id: str) -> str:
    """The ledger entry of a receipt, a payment or a journal a line is linked to. Refused in words where the document has none."""
    if matched_entity_type == "journal_entry":
        return str(matched_entity_id)
    if matched_entity_type == "receipt":
        rows = (db.table("receipts").select("id, journal_entry_id").eq("id", matched_entity_id)
                .eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    else:
        rows = (db.table("purchase_payments").select("id, journal_entry_id").eq("id", matched_entity_id)
                .eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data) or []
    entry = rows[0].get("journal_entry_id") if rows else None
    if not entry:
        raise HTTPException(status_code=422, detail=NO_ENTRY[matched_entity_type])
    return str(entry)


def assert_may_tie(db, firm_id: str, txn: dict, journal_entry_id: str) -> None:
    """Refuse, in the rule's words, an entry this line may not be tied to."""
    client_id = txn["client_id"]
    entry = _entry(db, firm_id, client_id, journal_entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="That journal entry is not an entry of this client.")
    ledger = _bank_ledger(db, firm_id, txn)
    why = rule.refusal(
        line_status=txn.get("match_status"), entry_state=remittance_match.entry_state(entry),
        line_paise=rule.line_movement_paise(txn), entry_paise=_movement(db, journal_entry_id, ledger),
        line_day=_day(txn["transaction_date"]), entry_day=_day(entry["entry_date"]),
        tied_elsewhere=_tied_elsewhere(db, firm_id, client_id, journal_entry_id, txn["id"]),
        cheque_returned=str(entry["id"]) in of_a_returned_cheque(db, firm_id, client_id, [entry]))
    if why:
        raise HTTPException(status_code=409 if "already" in why else 422, detail=why)


def tie(db, firm_id: str, txn_id: str, journal_entry_id: str, actor: Mapping[str, Any]) -> dict:
    txn = _get_txn(db, firm_id, txn_id)
    client_id = txn["client_id"]
    assert_may_tie(db, firm_id, txn, journal_entry_id)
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
        # A tied line needs no category, and one that would post the line by itself (Customer Payment, Vendor Payment, GST Payment) must
        # not outlive the tie: an untied line still carrying it reads as answered, and passing it would post the money again.
        "category": None if posting_map.counter_is_auto(txn.get("category")) else txn.get("category"),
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
