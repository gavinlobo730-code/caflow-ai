"""
bank_entry_service — redraft, counts, list, pass, pass-ready, trusted rules.

WHAT IS ASSERTED
    1. redraft writes each open line's best proposal WITH its grade and reason,
       writes only what changed, and never touches a passed or set-aside line.
    2. A rule outranks history; history alone is READY only when unanimous over
       three postings; a line nobody can propose for is left needs_you.
    3. counts are what the stored columns say, and to_do is the three open
       states summed.
    4. pass_entry applies the draft THROUGH the existing services (set_account,
       match, pair) and posts through bank_posting_service.post — the one
       posting path — with the draft's GST treatment.
    5. A refusal from the posting path is written onto the row as draft_error,
       demotes a machine draft to needs_you, and is NOT raised out of a bulk
       pass; the next chunk skips it.
    6. pass_ready passes only READY lines, in chunks, reporting `remaining`;
       a PROPOSED draft is never passed in bulk.
    7. only_trusted passes only lines a TRUSTED rule drafted, as that rule's
       trusted_by, stamping posted_by_rule_id; an untrusted rule's lines are
       left alone; un-trusting stops it.
    8. The pass of a transfer draft pairs the two lines and posts the PAYING
       side, whichever side was passed.

The posting engine is a recorder here: it has its own suite
(test_bank_posting.py), and what this file proves is that the entry service
calls it, with what, and never posts any other way. The FakeDB is
test_bank_matching's, which has no trigger — so entry_state and
coded_by_a_human (migration 369) are read through the Python twin, exactly as
the service does in mock mode.
"""
from __future__ import annotations

import re

import pytest
from fastapi import HTTPException

from domain.banking import entry as E
import services.bank_entry_service as bes
from services.bank_entry_service import bank_entry_service as svc
import services.bank_matching_service as bms
from tests.test_bank_matching import FakeDB, _Q, FIRM, CLIENT, _seed_txn

ITS_CLIENTS = {"firm-1": ["client-1"]}
ITS_MEMBERS = {"firm-1": ["mgr-1"]}
ITS_ROWS = {"users": [{"id": "mgr-1", "auth_user_id": "mgr-1", "firm_id": "firm-1", "role": "Manager"}]}







CHARGES, RENT = "acc-charges", "acc-rent"

# The trigger's twin, applied by the fake the way the database applies the
# trigger: after every insert or update of a bank line, entry_state is
# recomputed from the row, and a human's answer clears a standing error.
_ANSWER_COLS = ("account_id", "matched_entity_id", "category", "transfer_pair_id",
                "has_splits", "match_status")


class _TQ(_Q):
    def execute(self):
        payload = self._payload if self._op in ("insert", "update") else None
        res = super().execute()
        if self.table == "bank_transactions" and payload is not None:
            for r in (res.data if isinstance(res.data, list) else [res.data]):
                if not r:
                    continue
                if (self._op == "update" and r.get("draft_error")
                        and any(k in payload for k in _ANSWER_COLS)):
                    r["draft_error"] = None
                r["coded_by_a_human"] = E.coded_by_a_human(r)
                r["entry_state"] = E.entry_state(r)
        return res


class TriggeredDB(FakeDB):
    def table(self, name):
        return _TQ(self.store, name)


# ── a fake that refuses what postgrest refuses ───────────────────────────────
# supabase-py's builder has .select() on the TABLE only; once a select has been
# made, the query object has no .select at all. The lenient fake above accepts
# a second .select(), which is how a `.select("id", count="exact")` on a built
# query passed 9,000 tests and 500'd on the first production request after
# #395. This fake raises the same AttributeError postgrest does.
class _StrictQ(_TQ):
    def select(self, *a, **k):
        if getattr(self, "_selected", False):
            raise AttributeError("'SyncSelectRequestBuilder' object has no attribute 'select'")
        self._selected = True
        return super().select(*a, **k)


class StrictDB(TriggeredDB):
    def table(self, name):
        return _StrictQ(self.store, name)


# ── a fake that refuses what POSTGRES refuses ────────────────────────────────
# The one above models the client library's shape. This one models the column's
# TYPE: PostgREST hands a filter value straight to Postgres, which answers
# 22P02 `invalid input syntax for type uuid` for anything that is not a uuid.
# The shared fake compares strings, so it accepted the sentinel "-" that _base
# fell back to for an account with no statements — and production answered 500
# on every Entries read the moment a CA picked such an account.
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


class _TypedQ(_TQ):
    def in_(self, k, vals):
        vals = list(vals)
        if k == "statement_id":
            for v in vals:
                if not _UUID.match(str(v)):
                    raise RuntimeError(f'invalid input syntax for type uuid: "{v}"')
        return super().in_(k, vals)


class TypedDB(TriggeredDB):
    def table(self, name):
        return _TypedQ(self.store, name)


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(bms.timeline_service, "log", lambda *a, **k: None)
    yield


class _Poster:
    """Stands in for bank_posting_service.post. Records every call and marks
    the row posted the way the real one does; raises what it is told to."""
    def __init__(self, refuse: dict | None = None):
        self.calls: list[dict] = []
        self.refuse = refuse or {}

    def __call__(self, db, firm_id, txn_id, bank_account_id=None, account_id=None,
                 to_bank_account_id=None, actor_id=None, gst_rate_bps=None,
                 is_interstate=False, actor_auth_id=None, gst_facts=None):
        call = dict(txn_id=txn_id, actor_id=actor_id, gst_rate_bps=gst_rate_bps,
                    is_interstate=is_interstate, actor_auth_id=actor_auth_id)
        if gst_facts is not None:  # only a person passing one line names them (POST-A-615)
            call["gst_facts"] = gst_facts
        self.calls.append(call)
        if txn_id in self.refuse:
            raise HTTPException(status_code=422, detail=self.refuse[txn_id])
        je = f"je-{txn_id}"
        (db.table("bank_transactions").update(
            {"match_status": "posted", "posted_journal_id": je, "posted_by": actor_id})
         .eq("id", txn_id).eq("firm_id", firm_id).execute())
        return {"id": txn_id, "status": "posted", "match_status": "posted", "posted_journal_id": je}


@pytest.fixture
def poster(monkeypatch):
    p = _Poster()
    monkeypatch.setattr(bes.bank_posting_service, "post", p)
    return p


def _db(strict: bool = False):
    db = StrictDB() if strict else TriggeredDB()
    db.store["chart_of_accounts"] = [
        {"id": CHARGES, "firm_id": FIRM, "client_id": CLIENT, "account_name": "Bank Charges",
         "account_type": "Expense", "account_code": "5001", "is_active": True},
        {"id": RENT, "firm_id": FIRM, "client_id": CLIENT, "account_name": "Rent",
         "account_type": "Expense", "account_code": "5002", "is_active": True},
    ]
    db.store["bank_statements"] = [{"id": "s1", "firm_id": FIRM, "client_id": CLIENT,
                                    "bank_account_id": "ba-1"}]
    db.store["bank_accounts"] = [{"id": "ba-1", "firm_id": FIRM, "client_id": CLIENT,
                                  "bank_name": "HDFC", "account_no": "1234567890"}]
    db.store["bank_matching_rules"] = []
    # The member who trusts the rules in these tests. A trusted rule posts only while that person is a live member holding the
    # Banking approval and access and reaching the client (POST-A-339), so the person is on the books like a real one.
    db.store["users"] = [{"id": "mgr-1", "firm_id": FIRM, "role": "Manager", "is_active": True}]
    db.store["user_permissions"] = []
    return db


def _line(db, tid, descr, debit=59000, credit=0, **kw):
    base = dict(id=tid, description=descr, debit_paise=debit, credit_paise=credit,
                statement_id="s1", account_id=None, payee_name=None, payee_id=None,
                posted_journal_id=None, posted_at=None, transaction_date="2026-04-15",
                draft_source=None, draft_grade=None, drafted_at=None, draft_error=None)
    base.update(kw)
    row = _seed_txn(db, **base)
    # Seeding bypasses the fake's execute(), so the twin runs here as the
    # trigger would on INSERT. An explicit entry_state in the seed wins.
    row.setdefault("coded_by_a_human", E.coded_by_a_human(row))
    row.setdefault("entry_state", E.entry_state(row))
    return row


def _rule(db, rid="r1", pattern="CHARGES", account=CHARGES, category="Expense", **kw):
    # A rule that books money out to an expense ledger says its GST (POST-A-496), so the stock rule here says its payments carry
    # none (0); a test about a rule that says nothing passes `suggested_gst_rate_bps=None`.
    row = {"id": rid, "firm_id": FIRM, "client_id": CLIENT, "is_active": True,
           "rule_name": "Bank charges", "description_pattern": pattern,
           "amount_min_paise": None, "amount_max_paise": None, "txn_type": "any",
           "suggested_category": category, "suggested_account_id": account,
           "suggested_narration": None, "suggested_gst_rate_bps": 0,
           "suggested_is_interstate": False, "created_at": "2026-01-01",
           "is_trusted": False, "trusted_by": None, "trusted_at": None}
    row.update(kw)
    db.store["bank_matching_rules"].append(row)
    return row


def _teach(db, n, account=RENT, payee="RAMESH KUMAR"):
    """n POSTED lines for one payee, coded to `account` — history's evidence."""
    for i in range(n):
        _line(db, f"teacher-{account}-{i}", f"UPI/DR/{i}/{payee}/HDFC", payee_name=payee,
              account_id=account, category="Expense", match_status="posted",
              posted_journal_id=f"je-t{i}", posted_at=f"2026-03-0{i + 1}T00:00:00Z")


def _row(db, tid):
    return next(r for r in db.store["bank_transactions"] if r["id"] == tid)


def _state(db, tid):
    return E.entry_state(_row(db, tid))


# ── 1-2. redraft ─────────────────────────────────────────────────────────────

def test_redraft_writes_the_rules_proposal_as_ready_with_its_reason():
    db = _db(); _rule(db); _line(db, "t1", "NEFT CHARGES APR2026")
    out = svc.redraft(db, FIRM, CLIENT)
    r = _row(db, "t1")
    assert out["drafted"] == 1 and out["changed"] == 1 and out["remaining"] == 0
    assert r["draft_source"] == "rule" and r["draft_grade"] == "ready"
    assert r["draft_account_id"] == CHARGES and r["draft_rule_id"] == "r1"
    assert r["draft_label"] == "Bank Charges" and "Bank charges" in r["draft_reason"]
    assert r["drafted_at"] and _state(db, "t1") == E.READY


def test_a_rule_outranks_history_for_the_same_line():
    db = _db(); _rule(db, pattern="RAMESH", account=CHARGES)
    _teach(db, 3)
    _line(db, "t1", "UPI/DR/9/RAMESH KUMAR/HDFC", payee_name="RAMESH KUMAR")
    svc.redraft(db, FIRM, CLIENT)
    r = _row(db, "t1")
    assert r["draft_source"] == "rule" and r["draft_account_id"] == CHARGES


def test_history_is_ready_only_when_unanimous_over_three():
    db = _db(); _teach(db, 3)
    _line(db, "t1", "UPI/DR/9/RAMESH KUMAR/HDFC", payee_name="RAMESH KUMAR")
    svc.redraft(db, FIRM, CLIENT)
    r = _row(db, "t1")
    assert r["draft_source"] == "history" and r["draft_grade"] == "ready"
    assert r["draft_account_id"] == RENT and r["draft_label"] == "Rent"
    assert "3" in r["draft_reason"]

    db2 = _db(); _teach(db2, 2)
    _line(db2, "t1", "UPI/DR/9/RAMESH KUMAR/HDFC", payee_name="RAMESH KUMAR")
    svc.redraft(db2, FIRM, CLIENT)
    assert _row(db2, "t1")["draft_grade"] == "proposed"
    assert _state(db2, "t1") == E.PROPOSED


def test_a_line_nobody_can_propose_for_is_drafted_empty_and_stays_needs_you():
    db = _db(); _line(db, "t1", "SOMETHING NOBODY HAS SEEN")
    out = svc.redraft(db, FIRM, CLIENT)
    r = _row(db, "t1")
    assert out["drafted"] == 1 and out["changed"] == 0
    assert r["draft_source"] is None and r["drafted_at"] is not None
    assert _state(db, "t1") == E.NEEDS_YOU


def test_redraft_leaves_passed_and_set_aside_lines_alone():
    db = _db(); _rule(db)
    _line(db, "done", "NEFT CHARGES", match_status="posted", posted_journal_id="je-1")
    _line(db, "aside", "NEFT CHARGES", match_status="ignored")
    out = svc.redraft(db, FIRM, CLIENT)
    assert out["drafted"] == 0
    assert _row(db, "done")["draft_source"] is None and _row(db, "aside")["drafted_at"] is None


def test_redraft_is_chunked_and_reports_what_remains():
    db = _db(); _rule(db)
    for i in range(5):
        _line(db, f"t{i}", "NEFT CHARGES", transaction_date=f"2026-04-1{i}")
    first = svc.redraft(db, FIRM, CLIENT, limit=2)
    assert first["drafted"] == 2 and first["remaining"] == 3
    second = svc.redraft(db, FIRM, CLIENT, limit=2)
    assert second["drafted"] == 2 and second["remaining"] == 1
    third = svc.redraft(db, FIRM, CLIENT, limit=2)
    assert third["drafted"] == 1 and third["remaining"] == 0
    assert svc.redraft(db, FIRM, CLIENT, limit=2)["drafted"] == 0


def test_a_second_redraft_of_a_drafted_line_writes_nothing():
    db = _db(); _rule(db); _line(db, "t1", "NEFT CHARGES")
    svc.redraft(db, FIRM, CLIENT)
    before = dict(_row(db, "t1"))
    out = svc.redraft(db, FIRM, CLIENT, stale_before="2999-01-01T00:00:00+00:00")
    after = _row(db, "t1")
    assert out["drafted"] == 1 and out["changed"] == 0
    assert {k: v for k, v in after.items() if k.startswith("draft_")} == \
           {k: v for k, v in before.items() if k.startswith("draft_")}


def test_mark_stale_sends_open_lines_back_for_proposal_and_a_new_rule_wins():
    db = _db(); _teach(db, 3)
    _line(db, "t1", "UPI/DR/9/RAMESH KUMAR/HDFC", payee_name="RAMESH KUMAR")
    svc.redraft(db, FIRM, CLIENT)
    assert _row(db, "t1")["draft_source"] == "history"
    _rule(db, pattern="RAMESH", account=CHARGES)
    assert svc.mark_stale(db, FIRM, CLIENT) == 1
    assert svc.counts(db, FIRM, CLIENT)["undrafted"] == 1
    svc.redraft(db, FIRM, CLIENT)
    assert _row(db, "t1")["draft_source"] == "rule"


def test_redraft_clears_a_standing_error():
    db = _db(); _rule(db)
    _line(db, "t1", "NEFT CHARGES", draft_error="Period locked", draft_source="rule",
          draft_grade="ready", draft_account_id=CHARGES, draft_rule_id="r1",
          draft_label="Bank Charges", draft_reason="Rule “Bank charges”")
    svc.redraft(db, FIRM, CLIENT, txn_ids=["t1"])
    assert _row(db, "t1")["draft_error"] is None


# ── document-drafting: overallocation exclusivity & the date-inversion gate ──
# Confirmed by SQL against production (Apex Trading Solutions): 29 documents
# were each the draft target of MORE THAN ONE bank line at once — one ₹489.55
# purchase bill was drafted onto 28 unrelated lines summing to ₹11,971.74 —
# and separately, documents were drafted against payments made BEFORE the
# document existed.

def _seed_bill(db, bill_id, net_payable, bill_date="2026-04-01", vendor="Om Stationers"):
    db.store.setdefault("vendors", [])
    v = next((x for x in db.store["vendors"] if x.get("name") == vendor), None)
    if not v:
        v = {"id": f"v-{len(db.store['vendors']) + 1}", "firm_id": FIRM, "client_id": CLIENT,
             "name": vendor}
        db.store["vendors"].append(v)
    db.store.setdefault("purchase_bills", []).append({
        "id": bill_id, "firm_id": FIRM, "client_id": CLIENT, "bill_no": bill_id,
        "bill_date": bill_date, "total_paise": net_payable, "net_payable_paise": net_payable,
        "vendor_id": v["id"], "status": "unpaid", "deleted_at": None,
    })


def test_redraft_never_drafts_the_same_document_onto_more_than_one_line():
    """Four unrelated debits, none carrying the vendor's name and none a rule,
    history or transfer match, all fall within the ONE bill's near-match band
    (BANK-10's 25%) — exactly the amount-band-only shape the production
    overallocation was. Only one of them may claim the bill as its draft."""
    db = _db()
    _seed_bill(db, "bill-1", 50_000)
    for i, amt in enumerate((40_000, 41_000, 42_000, 43_000)):
        _line(db, f"d{i}", "SALARY TRANSFER", debit=amt, credit=0,
              transaction_date=f"2026-04-1{i}")
    svc.redraft(db, FIRM, CLIENT)
    claimants = [tid for tid in ("d0", "d1", "d2", "d3")
                 if _row(db, tid).get("draft_entity_id") == "bill-1"]
    assert len(claimants) == 1, f"the same bill was drafted onto more than one line: {claimants}"
    # The lines that lost the claim propose nothing else here — there is no
    # rule, history or transfer for them to fall back to — rather than a
    # second, equally wrong document standing in for the first.
    losers = [tid for tid in ("d0", "d1", "d2", "d3") if tid not in claimants]
    assert all(_row(db, tid).get("draft_entity_id") is None for tid in losers), losers


def test_the_first_row_of_a_redraft_chunk_is_unaffected_by_exclusivity():
    """The exclusivity walk must change nothing about the FIRST row of a
    chunk — it has no earlier claim to filter against, so it is exactly what
    `suggestions_for_many` itself ranked, same candidates, same ranking."""
    db = _db()
    _seed_bill(db, "bill-1", 50_000)
    _line(db, "only", "SALARY TRANSFER", debit=40_000, credit=0)
    svc.redraft(db, FIRM, CLIENT)
    assert _row(db, "only")["draft_entity_id"] == "bill-1"


def test_a_single_row_suggestions_call_is_unaffected_by_redrafts_exclusivity():
    """The per-row (non-batch) caller — get_entry's own suggestions — must
    keep seeing the full, unfiltered candidate list. Exclusivity lives only
    inside redraft's chunk loop."""
    db = _db()
    _seed_bill(db, "bill-1", 50_000)
    _line(db, "d0", "SALARY TRANSFER", debit=40_000, credit=0, transaction_date="2026-04-10")
    _line(db, "d1", "SALARY TRANSFER", debit=41_000, credit=0, transaction_date="2026-04-11")
    svc.redraft(db, FIRM, CLIENT)  # claims bill-1 for d0, leaves d1 empty
    entry = svc.get_entry(db, FIRM, "d1")
    assert entry["suggestions"] and entry["suggestions"][0]["matched_entity_id"] == "bill-1"


def test_redraft_never_proposes_a_bill_dated_after_the_payment():
    """SQL against production: a salary payment dated 2026-04-18 drafted
    against a bill dated 2026-04-21 — three days after the money moved."""
    db = _db()
    _seed_bill(db, "bill-1", 45_000, bill_date="2026-04-21")
    _line(db, "salary", "SALARY", debit=45_000, credit=0, transaction_date="2026-04-18")
    svc.redraft(db, FIRM, CLIENT)
    row = _row(db, "salary")
    assert row.get("draft_entity_id") != "bill-1"
    assert row.get("draft_entity_type") is None


def test_redraft_still_proposes_a_bill_dated_before_the_payment():
    """The ordinary case this ranker exists for: paying an old outstanding
    bill. The date gate must reject only a candidate dated AFTER the
    transaction and must not have swallowed this along with the inverted
    case above."""
    db = _db()
    _seed_bill(db, "bill-1", 45_000, bill_date="2026-01-05")
    _line(db, "payment", "OM STATIONERS", debit=45_000, credit=0,
          transaction_date="2026-04-18")
    svc.redraft(db, FIRM, CLIENT)
    row = _row(db, "payment")
    assert row.get("draft_entity_type") == "purchase_bill"
    assert row.get("draft_entity_id") == "bill-1"


# ── 3. counts and list ───────────────────────────────────────────────────────

def test_counts_read_the_stored_state_and_to_do_is_the_open_three():
    db = _db()
    _line(db, "a", "x", entry_state="needs_you")
    _line(db, "b", "x", entry_state="proposed")
    _line(db, "c", "x", entry_state="ready")
    _line(db, "d", "x", entry_state="ready", drafted_at="2026-04-15T00:00:00Z")
    _line(db, "e", "x", entry_state="passed", match_status="posted")
    _line(db, "f", "x", entry_state="set_aside", match_status="ignored")
    _line(db, "g", "x", entry_state="covered")
    c = svc.counts(db, FIRM, CLIENT)
    assert (c["needs_you"], c["proposed"], c["ready"], c["covered"], c["passed"], c["set_aside"]) \
        == (1, 1, 2, 1, 1, 1)
    assert c["to_do"] == 4 and c["undrafted"] == 3 and c["trusted_pending"] == 0


def test_list_filters_by_state_and_annotates_kind_and_narration():
    db = _db()
    _line(db, "a", "UPI/CR/1/ACME LTD/HDFC", debit=0, credit=5000, entry_state="ready")
    _line(db, "b", "NEFT CHARGES", entry_state="passed", match_status="posted")
    rows, total = svc.list_entries(db, FIRM, CLIENT, state="to_do")
    assert total == 1 and rows[0]["id"] == "a"
    assert rows[0]["kind"] == "receipt" and rows[0]["parsed"]["counterparty"]
    rows, total = svc.list_entries(db, FIRM, CLIENT, state="all")
    assert total == 2
    with pytest.raises(HTTPException):
        svc.list_entries(db, FIRM, CLIENT, state="everything")


def test_passed_lists_the_covered_side_of_a_contra_beside_its_paying_side():
    # The screen has three filters — To do · Passed · Set aside — so the
    # receiving side of a passed transfer must appear SOMEWHERE, and "done" is
    # where it is. Covered alone is still reachable by its own state.
    db = _db()
    _line(db, "a", "IMPS OWN ACCOUNT", debit=10000, credit=0, entry_state="passed", match_status="posted")
    _line(db, "b", "IMPS OWN ACCOUNT", debit=0, credit=10000, entry_state="covered")
    _line(db, "c", "NEFT CHARGES", entry_state="ready")
    rows, total = svc.list_entries(db, FIRM, CLIENT, state="passed")
    assert total == 2 and {r["id"] for r in rows} == {"a", "b"}
    rows, total = svc.list_entries(db, FIRM, CLIENT, state="covered")
    assert total == 1 and rows[0]["id"] == "b"
    rows, total = svc.list_entries(db, FIRM, CLIENT, state="to_do")
    assert total == 1 and rows[0]["id"] == "c"


# ── 4-5. pass_entry ──────────────────────────────────────────────────────────

def test_passing_a_rule_draft_codes_the_line_then_posts_with_the_rules_gst(poster):
    db = _db(); _rule(db, suggested_gst_rate_bps=1800, suggested_is_interstate=True)
    _line(db, "t1", "NEFT CHARGES")
    svc.redraft(db, FIRM, CLIENT)
    out = svc.pass_entry(db, FIRM, "t1", actor_id="u-1", actor_auth_id="auth-1")
    assert out["status"] == "passed" and out["posted_journal_id"] == "je-t1"
    r = _row(db, "t1")
    assert r["account_id"] == CHARGES and r["category"] == "Expense"   # through set_account/categorize
    assert poster.calls == [dict(txn_id="t1", actor_id="u-1", gst_rate_bps=1800,
                                 is_interstate=True, actor_auth_id="auth-1")]
    assert _state(db, "t1") == E.PASSED


def test_a_line_the_ca_coded_posts_what_they_chose_and_ignores_the_draft(poster):
    db = _db(); _rule(db)
    _line(db, "t1", "NEFT CHARGES", account_id=RENT, category="Expense",
          draft_source="rule", draft_grade="ready", draft_account_id=CHARGES,
          draft_gst_rate_bps=1800)
    out = svc.pass_entry(db, FIRM, "t1", actor_id="u-1")
    assert out["status"] == "passed"
    assert _row(db, "t1")["account_id"] == RENT
    assert poster.calls[0]["gst_rate_bps"] is None


def test_a_line_the_ca_coded_passes_with_the_gst_they_chose(poster):
    db = _db()
    _line(db, "t1", "NEFT CHARGES", account_id=CHARGES, category="Expense")
    out = svc.pass_entry(db, FIRM, "t1", actor_id="u-1", gst_rate_bps=1800, is_interstate=True)
    assert out["status"] == "passed"
    assert poster.calls[0]["gst_rate_bps"] == 1800 and poster.calls[0]["is_interstate"] is True


def test_a_refusal_lands_on_the_row_and_demotes_the_draft(monkeypatch):
    p = _Poster(refuse={"t1": "Financial year 2026-27 is locked."})
    monkeypatch.setattr(bes.bank_posting_service, "post", p)
    db = _db(); _rule(db); _line(db, "t1", "NEFT CHARGES")
    svc.redraft(db, FIRM, CLIENT)
    out = svc.pass_entry(db, FIRM, "t1", actor_id="u-1")
    assert out["status"] == "failed" and "locked" in out["reason"]
    r = _row(db, "t1")
    assert r["draft_error"] == "Financial year 2026-27 is locked."
    assert _state(db, "t1") == E.NEEDS_YOU
    # Nothing of the draft is left on the row as if a human had coded it.
    assert r["account_id"] is None and r["category"] is None and r["match_status"] == "unmatched"
    assert r["draft_source"] == "rule" and r["draft_account_id"] == CHARGES   # the proposal survives


def test_passing_a_line_with_nothing_on_it_is_refused_without_posting(poster):
    db = _db(); _line(db, "t1", "UNKNOWN", drafted_at="2026-04-15T00:00:00Z")
    out = svc.pass_entry(db, FIRM, "t1", actor_id="u-1")
    assert out["status"] == "failed" and "choose a ledger" in out["reason"]
    assert poster.calls == []


def test_a_short_document_draft_is_refused_and_sent_to_the_line(poster):
    db = _db()
    _line(db, "t1", "NEFT ACME", debit=0, credit=90000, draft_source="document",
          draft_grade="proposed", draft_entity_type="sales_invoice", draft_entity_id="inv-1",
          draft_reason="short by ₹10,000.00 — TDS at 10%?")
    out = svc.pass_entry(db, FIRM, "t1", actor_id="u-1")
    assert out["status"] == "failed" and "settle it from the line" in out["reason"]
    assert poster.calls == []


def test_passing_a_ready_document_draft_matches_then_posts(poster):
    db = _db()
    db.store["client_sales_invoices"] = [{"id": "inv-1", "firm_id": FIRM, "client_id": CLIENT}]
    _line(db, "t1", "NEFT ACME", debit=0, credit=100000, draft_source="document",
          draft_grade="ready", draft_entity_type="sales_invoice", draft_entity_id="inv-1")
    out = svc.pass_entry(db, FIRM, "t1", actor_id="u-1")
    assert out["status"] == "passed"
    r = _row(db, "t1")
    assert r["matched_entity_id"] == "inv-1" and r["category"] == "Customer Payment"
    assert poster.calls[0]["txn_id"] == "t1"


def test_passed_set_aside_and_covered_lines_are_skipped_not_failed(poster):
    db = _db()
    _line(db, "p", "x", match_status="posted", posted_journal_id="je")
    _line(db, "s", "x", match_status="ignored")
    _line(db, "c", "x", transfer_pair_id="p", transfer_is_primary=False)
    for tid in ("p", "s", "c"):
        assert svc.pass_entry(db, FIRM, tid, actor_id="u-1")["status"] == "skipped"
    assert poster.calls == []


# ── 8. transfers ─────────────────────────────────────────────────────────────

def test_passing_either_side_of_a_transfer_pairs_them_and_posts_the_paying_side(poster, monkeypatch):
    paired = []

    def fake_pair(db, firm_id, primary_id, counterpart_id, actor_id=None, actor_auth_id=None):
        paired.append((primary_id, counterpart_id))
        for tid, prim in ((primary_id, True), (counterpart_id, False)):
            other = counterpart_id if prim else primary_id
            (db.table("bank_transactions").update(
                {"transfer_pair_id": other, "transfer_is_primary": prim, "category": "Transfer"})
             .eq("id", tid).execute())
        return {}
    monkeypatch.setattr(bes.bank_transfer_service, "pair", fake_pair)

    db = _db()
    _line(db, "out", "TRF TO COSMOS", debit=10000, credit=0, draft_source="transfer",
          draft_grade="ready", draft_entity_type="bank_transaction", draft_entity_id="in")
    _line(db, "in", "TRF FROM HDFC", debit=0, credit=10000, draft_source="transfer",
          draft_grade="ready", draft_entity_type="bank_transaction", draft_entity_id="out")
    out = svc.pass_entry(db, FIRM, "in", actor_id="u-1")       # the RECEIVING side was clicked
    assert out["status"] == "passed" and out["posted_transaction_id"] == "out"
    assert paired == [("out", "in")]
    assert poster.calls[0]["txn_id"] == "out"
    assert _state(db, "in") == E.COVERED


# ── 6-7. pass_ready ──────────────────────────────────────────────────────────

def test_pass_ready_passes_only_ready_lines_in_chunks_and_never_a_proposed_one(poster):
    db = _db(); _rule(db)
    for i in range(3):
        _line(db, f"r{i}", "NEFT CHARGES", transaction_date=f"2026-04-1{i}")
    _teach(db, 2)
    _line(db, "prop", "UPI/DR/9/RAMESH KUMAR/HDFC", payee_name="RAMESH KUMAR")
    svc.redraft(db, FIRM, CLIENT)
    assert _state(db, "prop") == E.PROPOSED
    first = svc.pass_ready(db, FIRM, CLIENT, limit=2, actor_id="u-1")
    assert first["passed"] == 2 and first["remaining"] == 1
    second = svc.pass_ready(db, FIRM, CLIENT, limit=2, actor_id="u-1")
    assert second["passed"] == 1 and second["remaining"] == 0
    assert [c["txn_id"] for c in poster.calls] == ["r0", "r1", "r2"]
    assert _state(db, "prop") == E.PROPOSED


def test_a_failed_line_is_not_retried_by_the_next_chunk(monkeypatch):
    p = _Poster(refuse={"r0": "Financial year is locked."})
    monkeypatch.setattr(bes.bank_posting_service, "post", p)
    db = _db(); _rule(db)
    _line(db, "r0", "NEFT CHARGES", transaction_date="2026-04-10")
    _line(db, "r1", "NEFT CHARGES", transaction_date="2026-04-11")
    svc.redraft(db, FIRM, CLIENT)
    out = svc.pass_ready(db, FIRM, CLIENT, limit=1, actor_id="u-1")
    assert out["failed"] == 1 and out["remaining"] == 1
    out = svc.pass_ready(db, FIRM, CLIENT, limit=1, actor_id="u-1")
    assert out["passed"] == 1 and out["remaining"] == 0
    assert [c["txn_id"] for c in p.calls] == ["r0", "r1"]


def test_only_trusted_passes_a_trusted_rules_lines_as_the_person_who_trusted_it(poster):
    db = _db()
    _rule(db, rid="trusted", pattern="CHARGES", is_trusted=True, trusted_by="mgr-1",
          trusted_at="2026-09-03T00:00:00Z")
    _rule(db, rid="plain", pattern="RENT", account=RENT)
    _line(db, "chg", "NEFT CHARGES")
    _line(db, "rent", "NEFT RENT")
    svc.redraft(db, FIRM, CLIENT)
    assert svc.counts(db, FIRM, CLIENT)["trusted_pending"] == 1
    out = svc.pass_ready(db, FIRM, CLIENT, only_trusted=True, actor_id="exec-1")
    assert out["passed"] == 1 and out["remaining"] == 0
    assert poster.calls == [dict(txn_id="chg", actor_id="mgr-1", gst_rate_bps=0,   # the rule says its payments carry none
                                 is_interstate=False, actor_auth_id=None)]
    assert _row(db, "chg")["posted_by_rule_id"] == "trusted"
    assert _state(db, "rent") == E.READY and _row(db, "rent").get("posted_by_rule_id") is None


def test_untrusting_a_rule_stops_the_sweep_at_once(poster):
    db = _db()
    rule = _rule(db, is_trusted=True, trusted_by="mgr-1", trusted_at="2026-09-03T00:00:00Z")
    _line(db, "chg", "NEFT CHARGES")
    svc.redraft(db, FIRM, CLIENT)
    rule["is_trusted"] = False
    out = svc.pass_ready(db, FIRM, CLIENT, only_trusted=True)
    assert out == {"passed": 0, "failed": 0, "skipped": 0, "remaining": 0, "results": []}
    assert poster.calls == []


def test_a_click_pass_of_a_trusted_rules_line_is_the_clicker_not_the_rule(poster):
    db = _db()
    _rule(db, is_trusted=True, trusted_by="mgr-1", trusted_at="2026-09-03T00:00:00Z")
    _line(db, "chg", "NEFT CHARGES")
    svc.redraft(db, FIRM, CLIENT)
    svc.pass_ready(db, FIRM, CLIENT, actor_id="exec-1")
    assert poster.calls[0]["actor_id"] == "exec-1"
    assert _row(db, "chg").get("posted_by_rule_id") is None


# ── every read the screen makes, against the postgrest-faithful fake ─────────

def test_counts_list_redraft_and_pass_ready_never_select_twice(poster):
    """The regression behind the first production 500 after #395. Each of
    these went through _count(), which called .select() on a built query.
    Against the strict fake the old code raises AttributeError here."""
    db = _db(strict=True); _rule(db)
    _line(db, "t1", "NEFT CHARGES"); _line(db, "t2", "NOBODY KNOWS")
    out = svc.redraft(db, FIRM, CLIENT)
    assert out["drafted"] == 2 and out["remaining"] == 0
    c = svc.counts(db, FIRM, CLIENT)
    assert c["ready"] == 1 and c["needs_you"] == 1 and c["undrafted"] == 0
    rows, total = svc.list_entries(db, FIRM, CLIENT, state="to_do")
    assert total == 2 and len(rows) == 2
    rows, total = svc.list_entries(db, FIRM, CLIENT, state="ready", bank_account_id="ba-1")
    assert total == 1
    p = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1")
    assert p["passed"] == 1 and p["remaining"] == 0
    assert svc.redraft(db, FIRM, CLIENT, stale_before="2000-01-01T00:00:00+00:00")["remaining"] == 0


# ── the account filter, against a database that enforces the column's type ───

def test_an_account_with_no_statements_reads_empty_rather_than_refusing():
    """The Entries account filter, for a bank account nothing has been imported
    against yet.

    A bank line knows its statement, not its account, so an account filter is a
    statement filter — and an account with no statements yields no statement
    ids. What goes into that filter then still has to be a value a uuid column
    can hold: production answered 500 on every read (list, counts and
    pass-ready alike) for a client whose second bank account had been added but
    never imported from, because the fallback was the string "-".
    """
    firm = "11111111-1111-4111-8111-111111111111"
    client = "22222222-2222-4222-8222-222222222222"
    imported = "33333333-3333-4333-8333-333333333333"      # the account with a statement
    added_only = "44444444-4444-4444-8444-444444444444"    # the account with none
    stmt = "55555555-5555-4555-8555-555555555555"
    line = "66666666-6666-4666-8666-666666666666"

    db = TypedDB()
    db.store["chart_of_accounts"] = []
    db.store["bank_matching_rules"] = []
    db.store["bank_accounts"] = [
        {"id": imported, "firm_id": firm, "client_id": client, "bank_name": "HDFC Bank",
         "account_no": "50100234567890"},
        {"id": added_only, "firm_id": firm, "client_id": client, "bank_name": "Cosmos Bank",
         "account_no": "1234567899"},
    ]
    db.store["bank_statements"] = [
        {"id": stmt, "firm_id": firm, "client_id": client, "bank_account_id": imported},
    ]
    row = {"id": line, "firm_id": firm, "client_id": client, "statement_id": stmt,
           "description": "NEFT CHARGES", "transaction_date": "2026-04-15",
           "debit_paise": 59000, "credit_paise": 0, "match_status": "pending",
           "account_id": None, "category": None, "matched_entity_id": None,
           "matched_entity_type": None, "posted_journal_id": None, "posted_at": None,
           "draft_source": "rule", "draft_grade": "ready", "draft_account_id": CHARGES,
           "draft_label": "Bank Charges", "draft_error": None, "drafted_at": "2026-04-15T00:00:00Z"}
    row["coded_by_a_human"] = E.coded_by_a_human(row)
    row["entry_state"] = E.entry_state(row)
    db.store["bank_transactions"] = [row]

    # The account that HAS a statement reads its line, so the filter works.
    rows, total = svc.list_entries(db, firm, client, state="to_do", bank_account_id=imported)
    assert total == 1 and rows[0]["id"] == line

    # The one with none reads EMPTY — and builds no filter the database refuses.
    assert svc.list_entries(db, firm, client, state="to_do", bank_account_id=added_only) == ([], 0)
    c = svc.counts(db, firm, client, bank_account_id=added_only)
    assert (c["to_do"], c["ready"], c["undrafted"]) == (0, 0, 0)
    out = svc.pass_ready(db, firm, client, bank_account_id=added_only)
    assert (out["passed"], out["remaining"]) == (0, 0)


# ── the matched document's number ────────────────────────────────────────────

def test_a_matched_line_carries_the_document_number_a_ca_knows_it_by():
    """"against an invoice" is the same sentence for every matched line on the
    page. The document's own number is what distinguishes them, and what lets
    a CA check a match without opening it."""
    db = _db()
    db.store["client_sales_invoices"] = [
        {"id": "inv-1", "firm_id": FIRM, "client_id": CLIENT, "invoice_no": "APEX/25-26/0042"},
        {"id": "inv-2", "firm_id": FIRM, "client_id": CLIENT, "invoice_no": "APEX/25-26/0043"},
    ]
    db.store["purchase_bills"] = [
        {"id": "bill-1", "firm_id": FIRM, "client_id": CLIENT, "bill_no": "OM/2026/117"},
    ]
    _line(db, "a", "NEFT CR SILVER OAK", debit=0, credit=142543,
          match_status="matched", matched_entity_type="sales_invoice", matched_entity_id="inv-1")
    _line(db, "b", "NEFT CR URBAN EDGE", debit=0, credit=52363,
          match_status="matched", matched_entity_type="sales_invoice", matched_entity_id="inv-2")
    _line(db, "c", "NEFT DR OM STATIONERS",
          match_status="matched", matched_entity_type="purchase_bill", matched_entity_id="bill-1")
    _line(db, "d", "NEFT CHARGES")                       # nothing matched
    _line(db, "e", "ADJUSTMENT", match_status="matched",  # a match with no document
          matched_entity_type="manual", matched_entity_id="whatever")

    rows, _ = svc.list_entries(db, FIRM, CLIENT, state="all")
    got = {r["id"]: r["matched_document_no"] for r in rows}
    assert got == {"a": "APEX/25-26/0042", "b": "APEX/25-26/0043", "c": "OM/2026/117",
                   "d": None, "e": None}


def test_the_document_numbers_are_one_query_per_type_not_one_per_row():
    """Fifty matched lines on a page must not be fifty round trips to read
    fifty short strings — the same bargain _attach_splits makes."""
    db = _db()
    db.store["client_sales_invoices"] = [
        {"id": f"inv-{i}", "firm_id": FIRM, "client_id": CLIENT, "invoice_no": f"INV-{i}"}
        for i in range(8)
    ]
    for i in range(8):
        _line(db, f"t{i}", f"RECEIPT {i}", debit=0, credit=1000 + i, match_status="matched",
              matched_entity_type="sales_invoice", matched_entity_id=f"inv-{i}")

    reads: list[str] = []
    original = db.table

    def counting(name):
        reads.append(name)
        return original(name)

    db.table = counting
    rows, _ = svc.list_entries(db, FIRM, CLIENT, state="all")
    db.table = original

    assert [r["matched_document_no"] for r in rows] == [f"INV-{i}" for i in range(8)]
    assert reads.count("client_sales_invoices") == 1, \
        f"read the invoice table {reads.count('client_sales_invoices')} times for 8 rows"


# ── 9. a line that cannot pass is a FAILED line, never a dead chunk ──────────

class _ExplodingPoster(_Poster):
    """A posting path that raises something OTHER than a refusal.

    This is what a domain rule looked like before it was converted: every
    builder in domain/banking/posting_map states its rules as ValueError, and
    only the GST ones were turned into an HTTPException on the way out.
    """
    def __init__(self, blow_up_on: str):
        super().__init__()
        self.blow_up_on = blow_up_on

    def __call__(self, db, firm_id, txn_id, **kw):
        if txn_id == self.blow_up_on:
            raise ValueError("Transfer accounts must differ.")
        return super().__call__(db, firm_id, txn_id, **kw)


def test_one_line_that_cannot_pass_does_not_take_the_chunk_with_it(monkeypatch):
    """pass_ready's own promise: "forty-nine good lines must not roll back for
    the fiftieth".

    It held only for refusals stated as an HTTPException. Anything else escaped
    pass_entry, killed the loop mid-chunk, left the lines already posted posted
    with no summary naming them, and reached the CA as a bare 500 that named no
    line at all. A line that cannot be passed is a FAILED line — a state this
    already has, with the reason on the row so the next chunk skips it.
    """
    db = _db()
    for tid in ("t1", "t2", "t3"):
        _line(db, tid, f"LINE {tid}", account_id=CHARGES)
    monkeypatch.setattr(bes.bank_posting_service, "post", _ExplodingPoster("t2"))

    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u1")

    assert out["passed"] == 2 and out["failed"] == 1
    assert {r["transaction_id"] for r in out["results"] if r["status"] == "passed"} == {"t1", "t3"}
    assert _row(db, "t1")["posted_journal_id"] and _row(db, "t3")["posted_journal_id"]
    assert _row(db, "t2")["posted_journal_id"] is None
    assert _row(db, "t2")["draft_error"], "the row must carry why, or the next chunk dies on it again"

    # And the next chunk leaves it alone rather than failing on it forever.
    again = svc.pass_ready(db, FIRM, CLIENT, actor_id="u1")
    assert again["passed"] == 0 and again["failed"] == 0


# ── 9. the withholding question a trusted rule asks (D19, migration 413) ─────

def test_a_flagged_line_is_counted_and_listed_until_somebody_answers():
    """The count, the filter and the resolve, as one walk.

    THE FILTER REPLACES THE STATE RATHER THAN NARROWING IT. A flagged line is
    stamped when it is PASSED, so it is always `passed` or `covered` — ANDing
    the flag with the default `to_do` would answer zero rows for every client,
    every time, with nothing on screen to say why. A filter that is always
    empty is worse than no filter, so the service drops the state filter when
    the flag one is on, and this asserts it from the caller's side.
    """
    db = _db()
    _line(db, "a", "RENT APR", entry_state="passed", match_status="posted",
          tds_decision_needed=True, tds_decision_resolved_at=None)
    _line(db, "b", "RENT MAR", entry_state="passed", match_status="posted",
          tds_decision_needed=True, tds_decision_resolved_at="2026-04-20T00:00:00Z")
    _line(db, "c", "BANK CHARGES", entry_state="passed", match_status="posted")
    _line(db, "d", "UPI", entry_state="ready")

    assert svc.counts(db, FIRM, CLIENT)["tds_decision_pending"] == 1

    # The default state would have excluded every one of them.
    rows, total = svc.list_entries(db, FIRM, CLIENT, state="to_do", tds_pending=True)
    assert total == 1 and [r["id"] for r in rows] == ["a"]

    out = svc.resolve_tds_decision(db, FIRM, "a", "user-1")
    assert out["already_resolved"] is False and out["tds_decision_resolved_by"] == "user-1"
    assert svc.counts(db, FIRM, CLIENT)["tds_decision_pending"] == 0
    # The flag is NOT cleared: three states, not two.
    assert _row(db, "a")["tds_decision_needed"] is True


def test_resolving_records_that_somebody_looked_and_the_first_answer_stands():
    """Two refusals and one idempotence, each for its own reason.

    A line NOBODY ASKED ABOUT is refused rather than stamped — a resolution
    against a question never put is a record of a review that did not happen,
    which is worse on an audit file than no record at all.

    A SECOND CALL returns the stored stamp untouched. The question the column
    answers is WHEN somebody looked; moving it to today on a double-click
    would answer it wrongly, and a 409 would tell a CA who has done nothing
    wrong that they have.
    """
    db = _db()
    _line(db, "a", "RENT", entry_state="passed", match_status="posted",
          tds_decision_needed=True, tds_decision_resolved_at=None)
    _line(db, "b", "UPI", entry_state="passed", match_status="posted")

    with pytest.raises(HTTPException) as e:
        svc.resolve_tds_decision(db, FIRM, "b", "user-1")
    assert e.value.status_code == 422

    first = svc.resolve_tds_decision(db, FIRM, "a", "user-1")
    again = svc.resolve_tds_decision(db, FIRM, "a", "user-2")
    assert again["already_resolved"] is True
    assert again["tds_decision_resolved_at"] == first["tds_decision_resolved_at"]
    assert _row(db, "a")["tds_decision_resolved_by"] == "user-1"


# ── POST-A-489: a person's bulk pass states the GST of the lines they coded ───────────────────────────────────────────
#
# A line the CA coded themselves (an expense ledger picked in "Book under…") can carry GST, and the bulk passes sent no
# rate, so the whole debit was booked to the expense and the input credit (CGST Act s.16) was lost without a word. The
# single screen shows the control. A person's bulk pass now states one answer per KIND of line (a rate, or 0 for "carries
# none"); with no answer such a line is HELD on its row (a standing error), never posted, and named on the last chunk.

NONE = {"rate": None, "interstate": False}


def _coded(db, tid, **kw):
    return _line(db, tid, "NEFT CHARGES", account_id=CHARGES, category="Expense",
                 transaction_date=kw.pop("transaction_date", "2026-04-15"), **kw)


def test_a_bulk_pass_with_no_gst_answer_holds_a_coded_line_that_can_carry_gst_and_names_it(poster):
    db = _db(); _coded(db, "c1"); _coded(db, "c2", transaction_date="2026-04-16", credit=0)
    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", batch_gst=NONE)
    assert out["passed"] == 0 and out["skipped"] == 2 and out["remaining"] == 0
    assert sorted(x["id"] for x in out["gst_unanswered"]) == ["c1", "c2"]
    assert {x["category"] for x in out["gst_unanswered"]} == {"Expense"} and all(x["money_in"] is False for x in out["gst_unanswered"])
    assert poster.calls == []                                   # nothing was booked without its GST
    assert all(r["reason"] == bes.GST_ANSWER_NEEDED for r in out["results"])
    assert _row(db, "c1")["draft_error"] == bes.GST_ANSWER_NEEDED   # held on the row: no later chunk reads it again
    assert _state(db, "c1") == E.READY                          # still coded


def test_a_held_line_is_not_read_again_so_a_second_pass_asks_nothing_new_and_a_chunk_never_repeats(poster):
    db = _db(); _coded(db, "c1")
    first = svc.pass_ready(db, FIRM, CLIENT, limit=1, actor_id="u-1", batch_gst=NONE)
    assert first["skipped"] == 1 and first["remaining"] == 0
    again = svc.pass_ready(db, FIRM, CLIENT, limit=1, actor_id="u-1", batch_gst=NONE)
    assert again["skipped"] == 0 and again["passed"] == 0         # held lines are out of the ready query, like any standing error
    assert [x["id"] for x in again["gst_unanswered"]] == ["c1"]   # and the last chunk still names them, those of an earlier pass included


def test_the_answer_posts_the_held_and_the_fresh_lines_with_that_rate_and_clears_the_hold(poster):
    db = _db(); _coded(db, "c1"); _coded(db, "c2", transaction_date="2026-04-16")
    svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", txn_ids=["c1"], batch_gst=NONE)      # c1 is held now, c2 is untouched
    assert _row(db, "c1")["draft_error"] == bes.GST_ANSWER_NEEDED
    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", txn_ids=["c1", "c2"], batch_gst={"rate": 1800, "interstate": True})
    assert out["passed"] == 2 and out["with_gst"] == 2 and out["remaining"] == 0 and "gst_unanswered" not in out
    assert [(c["gst_rate_bps"], c["is_interstate"]) for c in poster.calls] == [(1800, True), (1800, True)]
    assert _row(db, "c1")["draft_error"] is None                  # the hold is gone with the posting


def test_no_gst_is_an_answer_and_posts_with_a_recorded_zero(poster):
    db = _db(); _coded(db, "c1")
    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", batch_gst={"rate": 0, "interstate": False})
    assert out["passed"] == 1 and out["with_gst"] == 0 and "gst_unanswered" not in out
    assert poster.calls[0]["gst_rate_bps"] == 0                 # a declared nil, not an absent answer


def test_a_line_that_cannot_carry_gst_needs_no_answer_and_is_never_given_one(poster):
    db = _db()
    _line(db, "v1", "NEFT TO VENDOR", account_id=None, category="Vendor Payment")   # a control-account category
    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", batch_gst={"rate": 1800, "interstate": False})
    assert out["passed"] == 1 and "gst_unanswered" not in out
    assert poster.calls[0]["gst_rate_bps"] is None              # tax has no business on a control account
    db2 = _db(); _line(db2, "v2", "NEFT TO VENDOR", account_id=None, category="Vendor Payment")
    out2 = svc.pass_ready(db2, FIRM, CLIENT, actor_id="u-1", batch_gst=NONE)
    assert out2["skipped"] == 0 and out2["passed"] == 1           # and with no answer it is not held up either


def test_a_split_line_is_not_asked_a_rate(poster):
    db = _db(); _coded(db, "s1", has_splits=True)
    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", batch_gst=NONE)
    assert "gst_unanswered" not in out and out["skipped"] == 0


def test_a_rule_drafted_line_keeps_the_rules_own_treatment_and_is_not_held_up(poster):
    db = _db(); _rule(db, suggested_gst_rate_bps=1800)
    _line(db, "d1", "NEFT CHARGES")
    svc.redraft(db, FIRM, CLIENT)
    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", batch_gst=NONE)
    assert out["passed"] == 1 and poster.calls[0]["gst_rate_bps"] == 1800 and "gst_unanswered" not in out


def test_the_lines_held_for_want_of_an_answer_do_not_starve_the_ones_behind_them_and_the_last_chunk_names_them(poster):
    db = _db(); _rule(db, pattern="DRAFTED")
    for i in range(2):
        _coded(db, f"c{i}", transaction_date=f"2026-04-0{i + 1}")
    for i in range(2):
        _line(db, f"d{i}", "DRAFTED CHARGES", transaction_date=f"2026-04-2{i}")
    svc.redraft(db, FIRM, CLIENT)
    first = svc.pass_ready(db, FIRM, CLIENT, limit=2, actor_id="u-1", batch_gst=NONE)
    assert first["skipped"] == 2 and first["remaining"] == 2 and "gst_unanswered" not in first     # not the last chunk yet
    second = svc.pass_ready(db, FIRM, CLIENT, limit=2, actor_id="u-1", batch_gst=NONE)
    assert second["passed"] == 2 and second["remaining"] == 0                                         # the drafted lines were reached
    assert sorted(x["id"] for x in second["gst_unanswered"]) == ["c0", "c1"]


def test_a_money_in_line_is_named_as_money_in_so_the_screen_can_ask_about_it_apart(poster):
    db = _db()
    _line(db, "r1", "NEFT RECEIPT", debit=0, credit=11800, account_id=CHARGES, category="Sales Receipt")
    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", batch_gst=NONE)
    assert out["gst_unanswered"] == [{"id": "r1", "category": "Sales Receipt", "money_in": True}]


def test_a_trusted_sweep_ignores_the_batch_answer_rule(poster):
    db = _db(); _rule(db, is_trusted=True, trusted_by="mgr-1", trusted_at="2026-01-02")
    _line(db, "d1", "NEFT CHARGES")
    svc.redraft(db, FIRM, CLIENT)
    out = svc.pass_ready(db, FIRM, CLIENT, only_trusted=True, actor_id="u-1", batch_gst=NONE)
    assert out["passed"] == 1 and "gst_unanswered" not in out
