"""What GST is inside money paid out to an expense ledger is always stated (POST-A-496, the owner's answer (a) of 29-11-2026).

WHAT WAS WRONG
    A saved rule that books money out to an expense ledger and says nothing about GST, or the payee's history (which never carries a
    rate), drafted a line that posted the whole amount to the expense with no input credit (CGST Act s.16), on a person's bulk pass, a
    row's Pass and the trusted sweep alike, without asking. Only a person's bulk pass of lines they had coded themselves asked
    (POST-A-489).

THE RULES
    * A rule that books money out (debit or either) to an Expense ledger is saved only with its GST answer: a rate, or 0 for "carries
      none". A credit-only rule, a rule to another kind of ledger and an old rule edited only in its name are untouched.
    * A trusted rule that does not say its GST passes nothing by itself and says why; its lines stay READY for a person.
    * A person's bulk pass with no answer HOLDS such a drafted line on its row and names it with the kind of line; the answer passes it
      with that rate and clears the hold.
    * A row's Pass with no rate is refused in words and writes nothing; with 0 it posts.
    * The queue offers the GST control on such a line and says it needs the answer.
    * 0 posts the ordinary two lines: through the split builder it narrated a rent line "Bank charges".
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests import seams
import services.bank_entry_service as bes
from domain.banking import rules as bank_rules
from main import app
from services.bank_entry_service import bank_entry_service as svc
from tests.test_bank_entry_service import CHARGES, RENT, _db, _line, _Poster, _row, _rule
from tests.test_bank_matching import CLIENT, FIRM

ITS_CLIENTS = {"firm-1": ["client-1"]}
ITS_MEMBERS = {"firm-1": ["manager-1", "executive-1", "mgr-1"]}



client = TestClient(app)
LOAN = "acc-loan"
ANSWER_NEEDED = {"rate": None, "interstate": False}     # a person's bulk pass that carries no answer


def _h(role: str) -> dict:
    return {"X-User-Role": role, "X-Firm-Id": FIRM, "X-User-Id": f"{role}-1"}


@pytest.fixture
def db(monkeypatch):
    fake = _db()
    fake.store["chart_of_accounts"].append(
        {"id": LOAN, "firm_id": FIRM, "client_id": CLIENT, "account_name": "Term Loan", "account_type": "Liability",
         "account_code": "2101", "is_active": True})
    seams.put(monkeypatch, "banking", "_db", lambda: fake)
    return fake


@pytest.fixture
def poster(monkeypatch):
    p = _Poster()
    monkeypatch.setattr(bes.bank_posting_service, "post", p)
    return p


def _create(**body):
    return client.post("/api/banking/rules", headers=_h("manager"),
                       json={"client_id": CLIENT, "rule_name": "Rent", "description_pattern": "RENT", **body})


# ── the rule's own doors ─────────────────────────────────────────────────────

def test_a_rule_booking_money_out_to_an_expense_is_saved_only_with_its_gst_answer(db):
    refused = _create(suggested_account_id=RENT)
    assert refused.status_code == 422 and refused.json()["detail"] == bank_rules.GST_UNSTATED_ON_THE_RULE
    refused = _create(suggested_account_id=RENT, txn_type="debit")
    assert refused.status_code == 422
    assert db.store["bank_matching_rules"] == []
    assert _create(suggested_account_id=RENT, suggested_gst_rate_bps=0).status_code == 200       # "carries none" is an answer
    assert _create(suggested_account_id=RENT, suggested_gst_rate_bps=1800, suggested_is_interstate=False).status_code == 200
    unsaid = _create(suggested_account_id=RENT, suggested_gst_rate_bps=1800)                    # a rate and no word of which GST it is (POST-A-998)
    assert unsaid.status_code == 422 and "Say which GST this is" in unsaid.text


def test_a_credit_only_rule_and_a_rule_to_another_kind_of_ledger_are_not_asked(db):
    assert _create(suggested_account_id=RENT, txn_type="credit").status_code == 200              # a refund raises no credit
    assert _create(suggested_account_id=LOAN, txn_type="debit").status_code == 200               # an instalment is not a supply
    assert _create(suggested_category="Expense").status_code == 200                              # no ledger, nothing books


def test_an_old_rule_stays_editable_and_is_asked_when_its_ledger_gst_or_trust_changes(db):
    _rule(db, rid="old", account=RENT, suggested_gst_rate_bps=None)                             # saved before the question existed
    assert client.patch("/api/banking/rules/old", headers=_h("manager"), json={"rule_name": "Office rent"}).status_code == 200
    assert client.patch("/api/banking/rules/old", headers=_h("manager"), json={"is_active": False}).status_code == 200
    for change in ({"is_trusted": True}, {"suggested_account_id": CHARGES}, {"txn_type": "debit"}):
        r = client.patch("/api/banking/rules/old", headers=_h("manager"), json=change)
        assert r.status_code == 422 and r.json()["detail"] == bank_rules.GST_UNSTATED_ON_THE_RULE, change
    assert client.patch("/api/banking/rules/old", headers=_h("manager"),
                        json={"suggested_gst_rate_bps": 0, "is_trusted": True}).status_code == 200
    _rule(db, rid="stated", account=RENT, suggested_gst_rate_bps=1800)
    cleared = client.patch("/api/banking/rules/stated", headers=_h("manager"), json={"suggested_gst_rate_bps": None})
    assert cleared.status_code == 422                                                           # taking the answer away is refused


def test_the_rules_list_says_which_rules_have_not_stated_their_gst(db):
    _rule(db, rid="silent", account=RENT, suggested_gst_rate_bps=None, is_trusted=True, trusted_by="mgr-1")
    _rule(db, rid="answered", account=RENT, suggested_gst_rate_bps=0)
    rules = {r["id"]: r for r in client.get(f"/api/banking/rules?client_id={CLIENT}", headers=_h("manager")).json()["data"]}
    assert rules["silent"]["gst_answer_needed"] is True
    assert rules["silent"]["gst_answer_reason"] == bank_rules.GST_UNSTATED_ON_THE_RULE
    assert rules["silent"]["trusted_waiting"] is True and rules["silent"]["trusted_waiting_reason"] == bank_rules.GST_UNSTATED_SWEEP
    assert "gst_answer_needed" not in rules["answered"]


# ── the trusted sweep ────────────────────────────────────────────────────────

def test_a_trusted_rule_that_does_not_say_its_gst_passes_nothing_and_says_why(db, poster):
    _rule(db, rid="silent", pattern="RENT", account=RENT, suggested_gst_rate_bps=None, is_trusted=True, trusted_by="mgr-1")
    _line(db, "t1", "RENT APRIL")
    svc.redraft(db, FIRM, CLIENT)
    out = svc.pass_ready(db, FIRM, CLIENT, only_trusted=True)
    assert out["passed"] == 0 and poster.calls == []
    assert out["rules_not_posting"] == [{"rule_id": "silent", "code": bank_rules.GST_UNSTATED_CODE,
                                         "reason": bank_rules.GST_UNSTATED_SWEEP}]
    assert _row(db, "t1")["entry_state"] == "ready" and not _row(db, "t1")["draft_error"]          # waiting for a person, untouched
    routed = client.post("/api/banking/entries/pass-ready", headers=_h("manager"), json={"client_id": CLIENT, "only_trusted": True})
    assert routed.json()["data"]["rules_not_posting"] == [{"rule_id": "silent", "reason": bank_rules.GST_UNSTATED_SWEEP}]


def test_the_same_rule_with_its_answer_passes_by_itself(db, poster):
    _rule(db, rid="answered", pattern="RENT", account=RENT, suggested_gst_rate_bps=0, is_trusted=True, trusted_by="mgr-1")
    _line(db, "t1", "RENT APRIL")
    svc.redraft(db, FIRM, CLIENT)
    out = svc.pass_ready(db, FIRM, CLIENT, only_trusted=True)
    assert out["passed"] == 1 and poster.calls[0]["gst_rate_bps"] == 0


# ── a person's bulk pass and a row's Pass ────────────────────────────────────

def test_a_bulk_pass_holds_a_drafted_line_with_no_gst_answer_and_the_answer_passes_it(db, poster):
    _rule(db, rid="silent", pattern="RENT", account=RENT, suggested_gst_rate_bps=None)
    _line(db, "t1", "RENT APRIL")
    _line(db, "t2", "RENT MAY")
    svc.redraft(db, FIRM, CLIENT)
    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", batch_gst=ANSWER_NEEDED)
    assert out["passed"] == 0 and poster.calls == []
    assert sorted(x["id"] for x in out["gst_unanswered"]) == ["t1", "t2"]
    assert {x["category"] for x in out["gst_unanswered"]} == {"Expense"}
    assert _row(db, "t1")["draft_error"] == bes.GST_ANSWER_NEEDED and _row(db, "t1")["entry_state"] == "needs_you"
    answered = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", txn_ids=["t1", "t2"], batch_gst={"rate": 1800, "interstate": False})
    assert answered["passed"] == 2 and answered["with_gst"] == 2 and "gst_unanswered" not in answered
    assert [c["gst_rate_bps"] for c in poster.calls] == [1800, 1800]
    assert not _row(db, "t1")["draft_error"]


def test_a_history_draft_of_an_expense_is_asked_the_same_way(db, poster):
    for i in range(3):
        _line(db, f"teacher-{i}", f"UPI/DR/{i}/RAMESH KUMAR/HDFC", payee_name="RAMESH KUMAR", account_id=RENT,
              category="Expense", match_status="posted", posted_journal_id=f"je-t{i}", posted_at=f"2026-03-0{i + 1}T00:00:00Z")
    _line(db, "t1", "UPI/DR/9/RAMESH KUMAR/HDFC", payee_name="RAMESH KUMAR")
    svc.redraft(db, FIRM, CLIENT)
    assert _row(db, "t1")["draft_source"] == "history" and _row(db, "t1")["draft_gst_rate_bps"] is None
    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", txn_ids=["t1"], batch_gst=ANSWER_NEEDED)
    assert out["passed"] == 0 and [x["id"] for x in out["gst_unanswered"]] == ["t1"] and poster.calls == []


def test_a_rows_pass_with_no_rate_is_refused_in_words_and_writes_nothing_and_zero_posts(db, poster):
    _rule(db, rid="silent", pattern="RENT", account=RENT, suggested_gst_rate_bps=None)
    _line(db, "t1", "RENT APRIL")
    svc.redraft(db, FIRM, CLIENT)
    before = dict(_row(db, "t1"))
    refused = client.post("/api/banking/transactions/t1/pass", headers=_h("executive"), json={})
    assert refused.status_code == 422 and refused.json()["detail"] == bank_rules.GST_UNSTATED_ON_THE_LINE
    assert poster.calls == [] and _row(db, "t1") == before
    passed = client.post("/api/banking/transactions/t1/pass", headers=_h("executive"), json={"gst_rate_bps": 0})
    assert passed.status_code == 200 and poster.calls[0]["gst_rate_bps"] == 0


def test_a_draft_that_states_its_gst_or_books_money_in_is_passed_as_before(db, poster):
    _rule(db, rid="answered", pattern="RENT", account=RENT, suggested_gst_rate_bps=0)
    _rule(db, rid="refund", pattern="REFUND", account=RENT, suggested_gst_rate_bps=None, txn_type="credit")
    _line(db, "t1", "RENT APRIL")
    _line(db, "t2", "RENT REFUND", debit=0, credit=59000)
    svc.redraft(db, FIRM, CLIENT)
    out = svc.pass_ready(db, FIRM, CLIENT, actor_id="u-1", batch_gst=ANSWER_NEEDED)
    assert out["passed"] == 2 and "gst_unanswered" not in out


def test_the_queue_offers_the_gst_control_on_a_line_that_needs_the_answer(db):
    _rule(db, rid="silent", pattern="RENT", account=RENT, suggested_gst_rate_bps=None)
    _rule(db, rid="answered", pattern="CHARGES", account=CHARGES, suggested_gst_rate_bps=1800)
    _line(db, "t1", "RENT APRIL")
    _line(db, "t2", "NEFT CHARGES")
    svc.redraft(db, FIRM, CLIENT)
    rows = {r["id"]: r for r in svc.list_entries(db, FIRM, CLIENT, state="all")[0]}
    assert rows["t1"]["gst_answer_needed"] is True and rows["t1"]["gst_allowed"] is True
    assert "gst_answer_needed" not in rows["t2"]


# ── 0 posts the ordinary two lines ───────────────────────────────────────────

def test_no_gst_posts_the_ordinary_two_lines_and_never_narrates_a_rent_line_as_bank_charges():
    from tests.test_bank_charge_gst_posting import _db as posting_db, _lines, _post, _seed
    db = posting_db()
    _seed(db, debit=85_000_00, description="RENT - office premises")
    lines = _lines(db, _post(db, gst_rate_bps=0)["posted_journal_id"])
    assert len(lines) == 2
    assert not any("Bank charge" in (line.get("narration") or "") for line in lines)
    assert db.store["bank_transactions"][0]["gst_rate_bps"] == 0                                     # the answer is recorded
