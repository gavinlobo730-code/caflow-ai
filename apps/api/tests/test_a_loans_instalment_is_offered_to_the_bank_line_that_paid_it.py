"""A loan's instalment reaches the bank line that paid it already split, and the schedule gives the year end its figures (POST-B-240, migration 984).

WHAT WAS WRONG
    A loan was a principal, a rate and an instalment, and nothing knew what an instalment repays. Each one arrives on the statement as a single debit, so the CA worked
    out the interest by hand or put the whole of it on one ledger. Then the year's interest and the loan's balance are wrong by the same amount, and the balance sheet
    still balances.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from core.permissions import Role
from domain.banking import entry as E
from domain.loans import schedule as S
from routers import loan_schedules as R
from services import loan_schedule_service as svc
from services.bank_entry_service import bank_entry_service as queue
from services.bank_posting_service import bank_posting_service as posting
from tests.e2e_harness import FakeDB

FIRM, CLIENT, LOAN = "firm-1", "11111111-1111-4111-8111-111111111111", "loan-1"
BANK, OWED, INTEREST = "acc-bank", "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"
PARTNER = {"id": "u1", "auth_user_id": "auth-1", "email": "p@example.in", "firm_id": FIRM, "role": Role.PARTNER.value}


# ── the arithmetic ──────────────────────────────────────────────────────────

def test_an_instalment_is_a_months_interest_and_the_rest_repays_the_loan():
    rows = S.work_out(principal_paise=10_00_000_00, annual_rate_bps=1200, first_due_on=date(2026, 5, 5), months=12)
    assert rows[0].interest_paise == 10_000_00                               # 1% of Rs 10,00,000
    assert rows[1].interest_paise == round(Decimal(rows[0].balance_paise) / 100)
    assert len(rows) == 12 and rows[-1].balance_paise == 0 and sum(r.principal_paise for r in rows) == 10_00_000_00
    assert S.problems(rows) == []


def test_the_last_instalment_clears_whatever_is_left():
    rows = S.work_out(principal_paise=1_00_000_00, annual_rate_bps=1200, first_due_on=date(2026, 5, 5), instalment_paise=40_000_00)
    assert [(r.instalment_paise, r.interest_paise, r.balance_paise) for r in rows] == [
        (40_000_00, 1_000_00, 61_000_00), (40_000_00, 610_00, 21_610_00), (21_826_10, 216_10, 0)]


def test_the_month_end_is_kept_and_not_carried_forward_from_february():
    rows = S.work_out(principal_paise=5_00_000_00, annual_rate_bps=900, first_due_on=date(2027, 1, 31), months=4)
    assert [r.due_on for r in rows] == [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)]


@pytest.mark.parametrize("fields,words", [
    ({"principal_paise": 0, "months": 12}, "still to be repaid"),
    ({"principal_paise": 1_00_000_00}, "how many instalments are left"),
    ({"principal_paise": 1_00_000_00, "instalment_paise": 900_00}, "would never be repaid"),
    ({"principal_paise": 1_00_000_00, "instalment_paise": 40_000_00, "months": 12}, "repaid in 3 instalments, not 12"),
])
def test_a_schedule_that_cannot_be_is_said_in_words(fields, words):
    with pytest.raises(S.ScheduleRefused, match=words):
        S.work_out(annual_rate_bps=1200, first_due_on=date(2026, 5, 5), **fields)


def _row(no, due, principal, interest, balance, instalment=None):
    return S.Instalment(no, date.fromisoformat(due), instalment or principal + interest, principal, interest, balance)


@pytest.mark.parametrize("rows,words", [
    ([], "no instalments"),
    ([_row(1, "2026-05-05", 900, 100, 9100, instalment=1001)], "its principal and interest come to"),
    ([_row(1, "2026-05-05", 900, 100, 9100), _row(2, "2026-05-05", 910, 90, 8190)], "not after the one before it"),
    ([_row(1, "2026-05-05", 900, 100, 9100), _row(2, "2026-06-05", 910, 90, 8200)], "less its principal is"),
    ([_row(1, "2026-05-05", 900, 100, 9100), _row(2, "2026-06-05", 910, 90, 8190)], "down to the last instalment"),
])
def test_a_lenders_file_that_does_not_add_up_is_refused_with_its_row_named(rows, words):
    assert words in S.problems(rows)[0]


def test_only_a_few_wrong_rows_are_named_and_the_rest_are_counted():
    said = S.problems([_row(i, f"2026-{i:02d}-05", 900, 100, 9100, instalment=1001) for i in range(1, 9)])
    assert len(said) == S.NAMED_ROWS + 1 and said[-1] == "And 3 more."


def test_what_a_year_end_reads_off_a_schedule():
    rows = [_row(1, "2027-02-10", 100, 30, 1100), _row(2, "2027-03-10", 100, 29, 1000), _row(3, "2027-04-10", 100, 31, 900), _row(4, "2028-03-10", 100, 25, 800),
            _row(5, "2028-04-10", 800, 24, 0)]
    y = S.at_year_end(rows, date(2026, 4, 1), date(2027, 3, 31))
    assert (y.balance_paise, y.due_within_twelve_months_paise, y.due_later_paise) == (1000, 200, 800)
    assert (y.interest_in_the_year_paise, y.principal_in_the_year_paise) == (59, 200)
    assert (y.interest_not_yet_due_days, y.interest_not_yet_due_paise) == (21, 21)          # 21 of the 31 days to the next instalment, whose interest is 31
    before_it_began = S.at_year_end(rows, date(2025, 4, 1), date(2026, 3, 31))
    assert before_it_began.balance_paise == 1200 and before_it_began.interest_in_the_year_paise == 0
    assert S.at_year_end(rows, date(2029, 4, 1), date(2030, 3, 31)) is None


def test_a_schedule_that_ends_a_few_rupees_over_keeps_them():
    rows = [_row(1, "2026-05-05", 900, 100, 400), _row(2, "2026-06-05", 398, 4, 2)]
    assert S.problems(rows) == [] and S.at_year_end(rows, date(2026, 4, 1), date(2027, 3, 31)).balance_paise == 2


# ── the proposal ────────────────────────────────────────────────────────────

def _i(**kw):
    return {"id": "i1", "loan_id": LOAN, "instalment_no": 5, "due_on": date(2026, 8, 5), "instalment_paise": 32_000_00, "principal_paise": 24_000_00, "interest_paise": 8_000_00,
            "lender_name": "Sahyadri Bank", "lender_is_a_bank": True, "principal_account_id": OWED, "principal_account_name": "Term Loan", "interest_account_id": INTEREST,
            "interest_account_name": "Interest on Loans", **kw}


def _t(**kw):
    return {"debit_paise": 32_000_00, "credit_paise": 0, "transaction_date": "2026-08-06", **kw}


def test_exactly_one_open_instalment_is_offered_with_its_two_parts_named_and_is_never_ready():
    d = E.from_loan_instalment(_t(), [_i()])
    assert (d.source, d.grade, d.entity_type, d.entity_id, d.account_id) == ("loan_instalment", "proposed", "loan_instalment", "i1", OWED)
    assert d.label == "Loan instalment 5, Sahyadri Bank" and "₹24,000.00 to Term Loan and ₹8,000.00 to Interest on Loans" in d.reason
    assert d.flags_tds_decision is False


@pytest.mark.parametrize("txn,rows", [
    (_t(debit_paise=0, credit_paise=32_000_00), [_i()]), (_t(debit_paise=32_000_01), [_i()]), (_t(transaction_date="2026-08-13"), [_i()]),
    (_t(transaction_date="soon"), [_i()]), (_t(), [_i(), _i(id="i2", loan_id="another")]), (_t(), [])])
def test_anything_else_is_offered_nothing(txn, rows):
    assert E.from_loan_instalment(txn, rows) is None


def test_a_lender_that_is_not_a_bank_raises_the_question_of_tax_and_nothing_said_raises_none():
    assert E.from_loan_instalment(_t(), [_i(lender_is_a_bank=False)]).flags_tds_decision is True
    assert E.from_loan_instalment(_t(), [_i(lender_is_a_bank=None)]).flags_tds_decision is False
    assert E.from_loan_instalment(_t(debit_paise=24_000_00), [_i(lender_is_a_bank=False, interest_paise=0, instalment_paise=24_000_00)]).flags_tds_decision is False


def _d(source, grade, account=None):
    return E.Draft(source=source, grade=grade, label="x", reason="r", account_id=account)


def test_a_habit_that_puts_the_whole_instalment_on_the_loan_gives_way_to_the_split():
    loan, its = _d("loan_instalment", "proposed", OWED), {OWED, INTEREST}
    assert E.choose(None, None, None, _d("history", "ready", OWED), None, loan, its) is loan
    assert E.choose(_d("rule", "ready", INTEREST), None, None, None, None, loan, its) is loan
    assert E.choose(_d("rule", "ready", "rent"), None, None, None, None, loan, its).source == "rule"
    assert E.choose(None, _d("document", "ready"), None, None, None, loan, its).source == "document"
    assert E.choose(None, None, _d("transfer", "proposed"), None, None, loan, its) is loan
    assert E.choose(None, None, None, _d("history", "ready", OWED)).source == "history"


# ── kept, offered, passed, undone ───────────────────────────────────────────

@pytest.fixture
def db(monkeypatch):
    out = FakeDB()
    import services.bank_matching_service as bms
    import services.bank_posting_service as bps
    from services import phase2_journal_service as pjs
    from services.period_validation_service import period_validation_service
    monkeypatch.setattr("services.audit_service.log_event", lambda *a, **k: None, raising=False)
    monkeypatch.setattr("services.audit_service.log_event_or_raise", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(bps.timeline_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(bms.timeline_service, "log", lambda *a, **k: None)
    monkeypatch.setattr(pjs, "_USE_MOCK", False)
    monkeypatch.setattr("core.supabase_client.get_service_supabase", lambda: out)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: out)
    monkeypatch.setattr(period_validation_service, "validate_posting_date", lambda *a, **k: None)
    monkeypatch.setattr(R, "_db", lambda: out)
    monkeypatch.setattr(R, "assert_partner_for_internal_id", lambda *a, **k: None)
    out.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Sahyadri Traders", "is_internal": False})
    out.seed("loans", {"id": LOAN, "firm_id": FIRM, "client_id": CLIENT, "lender_name": "Sahyadri Bank", "status": "active", "disbursement_date": "2026-03-20",
                       "outstanding_paise": 3_00_000_00})
    out.seed("bank_accounts", {"id": "ba-1", "firm_id": FIRM, "client_id": CLIENT, "coa_account_id": BANK, "currency": "INR"})
    out.seed("bank_statements", {"id": "st-1", "firm_id": FIRM, "client_id": CLIENT, "bank_account_id": "ba-1"})
    for aid, name, kind in ((BANK, "Demo Bank", "Asset"), (OWED, "Term Loan", "Liability"), (INTEREST, "Interest on Loans", "Expense"), ("acc-rent", "Rent", "Expense")):
        out.seed("chart_of_accounts", {"id": aid, "firm_id": FIRM, "client_id": CLIENT, "account_name": name, "account_type": kind, "system_account_key": None, "is_active": True})
    return out


def _body(**kw):
    return R.ScheduleIn(**{"source": "worked_out", "principal_account_id": OWED, "interest_account_id": INTEREST, "balance_paise": 3_00_000_00, "annual_rate_bps": 1200,
                           "first_due_on": "2026-04-05", "months": 10, **kw})


def _line(db, tid, amount, day):
    db.seed("bank_transactions", {
        "id": tid, "firm_id": FIRM, "client_id": CLIENT, "statement_id": "st-1", "transaction_date": day, "description": "ACH DR SAHYADRI", "debit_paise": amount, "credit_paise": 0,
        "match_status": "unmatched", "entry_state": "needs_you", "posted_journal_id": None, "matched_entity_type": None, "matched_entity_id": None, "category": None,
        "account_id": None, "has_splits": False, "drafted_at": None, "tds_decision_needed": False})


def _keep(db, **kw):
    return R.keep_schedule(LOAN, _body(**kw), current_user=PARTNER)["data"]


def _of(db, tid):
    return next(r for r in db.rows("bank_transactions") if r["id"] == tid)


def _posted(db):
    lines = [r for r in db.rows("journal_lines")]
    return {a: sum(int(r["debit_paise"] or 0) - int(r["credit_paise"] or 0) for r in lines if r["account_id"] == a) for a in {r["account_id"] for r in lines}}


def test_the_line_is_offered_split_passed_split_and_the_instalment_is_paid(db):
    got = _keep(db)
    first, second = got["instalments"][0], got["instalments"][1]
    _line(db, "t1", first["instalment_paise"], "2026-04-07")
    queue.redraft(db, FIRM, CLIENT)
    row = _of(db, "t1")
    assert (row["draft_source"], row["draft_grade"], row["draft_entity_id"]) == ("loan_instalment", "proposed", first["id"])
    out = queue.pass_entry(db, FIRM, "t1", actor_id="u1", actor_auth_id="auth-1")
    assert out["status"] == "passed", out
    assert _posted(db) == {OWED: first["principal_paise"], INTEREST: 3_000_00, BANK: -first["instalment_paise"]}
    now = R.read_schedule(LOAN, current_user=PARTNER)["data"]["instalments"]
    assert now[0]["paid_on"] == "2026-04-07" and now[1]["paid_on"] is None and second["paid_on"] is None


def test_a_line_taken_back_out_leaves_its_instalment_open(db):
    first = _keep(db)["instalments"][0]
    _line(db, "t1", first["instalment_paise"], "2026-04-07")
    queue.redraft(db, FIRM, CLIENT)
    queue.pass_entry(db, FIRM, "t1", actor_id="u1", actor_auth_id="auth-1")
    posting.undo(db, FIRM, "t1", actor_id="u1", actor_auth_id="auth-1")
    assert R.read_schedule(LOAN, current_user=PARTNER)["data"]["instalments"][0]["paid_on"] is None
    assert all(r["bank_transaction_id"] is None for r in db.rows("loan_instalments"))


def test_a_line_somebody_split_the_same_way_by_hand_pays_the_instalment_and_another_split_does_not(db):
    rows = _keep(db)["instalments"]
    from services.bank_split_service import bank_split_service as splits
    for tid, i, moved in (("t1", rows[0], 0), ("t2", rows[1], 5_00)):
        _line(db, tid, i["instalment_paise"], i["due_on"])
        splits.replace(db, FIRM, tid, [{"account_id": OWED, "amount_paise": i["principal_paise"] - moved}, {"account_id": INTEREST, "amount_paise": i["interest_paise"] + moved}])
        assert queue.pass_entry(db, FIRM, tid, actor_id="u1", actor_auth_id="auth-1")["status"] == "passed"
    now = R.read_schedule(LOAN, current_user=PARTNER)["data"]["instalments"]
    assert [now[0]["paid_on"], now[1]["paid_on"]] == [rows[0]["due_on"], None]


def test_an_instalment_already_paid_is_offered_to_no_later_line(db):
    first = _keep(db)["instalments"][0]
    _line(db, "t1", first["instalment_paise"], "2026-04-05")
    queue.redraft(db, FIRM, CLIENT)
    assert queue.pass_entry(db, FIRM, "t1", actor_id="u1", actor_auth_id="auth-1")["status"] == "passed"
    _line(db, "t2", first["instalment_paise"], "2026-04-08")                        # the same sum leaves the bank again in the same week
    queue.redraft(db, FIRM, CLIENT)
    assert _of(db, "t2").get("draft_source") != "loan_instalment"


def test_two_lines_of_one_amount_do_not_both_claim_one_instalment(db):
    first = _keep(db)["instalments"][0]
    for tid in ("t1", "t2"):
        _line(db, tid, first["instalment_paise"], "2026-04-06")
    queue.redraft(db, FIRM, CLIENT)
    assert sorted(str(_of(db, t).get("draft_source")) for t in ("t1", "t2")) == ["None", "loan_instalment"]


def test_a_pass_the_books_refuse_leaves_no_split_behind(db, monkeypatch):
    first = _keep(db)["instalments"][0]
    _line(db, "t1", first["instalment_paise"], "2026-04-07")
    queue.redraft(db, FIRM, CLIENT)

    def refused(*a, **k):
        raise HTTPException(status_code=422, detail="FY 2026-27 is locked.")
    monkeypatch.setattr(posting, "post", refused)
    assert queue.pass_entry(db, FIRM, "t1", actor_id="u1", actor_auth_id="auth-1")["status"] == "failed"
    assert db.rows("bank_transaction_splits") == [] and _of(db, "t1")["has_splits"] is False


def test_a_schedule_removed_after_it_was_offered_is_said_and_nothing_is_posted(db):
    first = _keep(db)["instalments"][0]
    _line(db, "t1", first["instalment_paise"], "2026-04-07")
    queue.redraft(db, FIRM, CLIENT)
    R.remove_schedule(LOAN, current_user=PARTNER)
    db._tables["loan_instalments"] = []                                       # the database does this by the key between the two tables
    out = queue.pass_entry(db, FIRM, "t1", actor_id="u1", actor_auth_id="auth-1")
    assert out["status"] == "failed" and "schedule has changed" in out["reason"] and db.rows("journal_entries") == []


def test_a_lender_that_is_not_a_bank_marks_the_passed_line_for_the_question_of_tax(db):
    first = _keep(db, lender_is_a_bank=False)["instalments"][0]
    _line(db, "t1", first["instalment_paise"], "2026-04-07")
    queue.redraft(db, FIRM, CLIENT)
    assert _of(db, "t1")["draft_flags_tds_decision"] is True
    queue.pass_entry(db, FIRM, "t1", actor_id="u1", actor_auth_id="auth-1")
    assert _of(db, "t1")["tds_decision_needed"] is True


def test_every_column_a_proposal_carries_is_written_on_the_line():
    """Found with this: a rule's party and its question about tax were worked out on every redraft and never stored, so passing the line dropped both."""
    import inspect
    text = inspect.getsource(type(queue).redraft)
    assert [c for c in E.EMPTY_DRAFT_COLUMNS if f'"{c}": c["{c}"]' not in text] == []


# ── one schedule, and who wins ──────────────────────────────────────────────

THEIRS = [{"instalment_no": 1, "due_on": "2026-04-05", "instalment_paise": 32_000_00, "principal_paise": 29_000_00, "interest_paise": 3_000_00, "balance_paise": 30_000_00},
          {"instalment_no": 2, "due_on": "2026-05-05", "instalment_paise": 30_300_00, "principal_paise": 30_000_00, "interest_paise": 300_00, "balance_paise": 0}]


def test_the_lenders_own_wins_and_a_worked_out_one_does_not_replace_it(db):
    _keep(db)
    got = _keep(db, source="lenders_own", rows=THEIRS, file_name="sahyadri.xlsx")
    assert got["schedule"]["source_words"] == "The lender's own schedule" and got["schedule"]["note"] is None and len(got["instalments"]) == 2
    with pytest.raises(HTTPException) as e:
        _keep(db)
    assert e.value.status_code == 409 and "lender's own schedule" in e.value.detail


def test_a_newer_upload_keeps_what_was_paid_and_says_where_it_differs(db):
    _keep(db, source="lenders_own", rows=THEIRS)
    _line(db, "t1", 32_000_00, "2026-04-06")
    queue.redraft(db, FIRM, CLIENT)
    queue.pass_entry(db, FIRM, "t1", actor_id="u1", actor_auth_id="auth-1")
    newer = [{**THEIRS[0], "principal_paise": 28_000_00, "interest_paise": 4_000_00, "balance_paise": 31_000_00},
             {**THEIRS[1], "instalment_no": 2, "due_on": "2026-05-10", "instalment_paise": 34_000_00, "principal_paise": 31_000_00, "interest_paise": 3_000_00, "balance_paise": 0}]
    got = _keep(db, source="lenders_own", rows=newer)
    assert [(i["instalment_no"], i["due_on"], i["interest_paise"], bool(i["paid_on"])) for i in got["instalments"]] == [
        (1, "2026-04-05", 3_000_00, True), (2, "2026-05-10", 3_000_00, False)]
    assert len(got["said"]) == 1 and "The books were not changed." in got["said"][0]
    with pytest.raises(HTTPException) as e:
        R.remove_schedule(LOAN, current_user=PARTNER)
    assert "1 instalment is in the books" in e.value.detail


def test_a_new_schedule_that_starts_its_numbers_again_is_numbered_on():
    paid = [_row(1, "2026-04-05", 100, 10, 900), _row(2, "2026-05-05", 100, 9, 800)]
    left, differs = svc._after_what_is_paid([_row(1, "2026-06-05", 400, 8, 400), _row(2, "2026-07-05", 400, 4, 0)], paid)
    assert [r.no for r in left] == [3, 4] and differs == []


@pytest.mark.parametrize("kw,words", [
    ({"principal_account_id": INTEREST}, "not a liability ledger"), ({"interest_account_id": OWED, "principal_account_id": OWED}, "not an expense ledger"),
    ({"principal_account_id": "99999999-9999-4999-8999-999999999999"}, "ledger of this client's"),
    ({"source": "lenders_own", "rows": [{**THEIRS[0], "interest_paise": 1}]}, "does not add up"),
])
def test_a_schedule_that_cannot_be_kept_is_refused_in_words(db, kw, words):
    with pytest.raises(HTTPException) as e:
        _keep(db, **kw)
    assert e.value.status_code == 422 and words in e.value.detail and db.rows("loan_schedules") == []


def test_another_clients_loan_is_a_loan_that_does_not_exist(db, monkeypatch):
    def refused(_user, _client, detail="Client not found."):
        raise HTTPException(status_code=404, detail=detail)
    monkeypatch.setattr(R, "assert_client_access", refused)
    for call in (lambda: R.read_schedule(LOAN, current_user=PARTNER), lambda: R.keep_schedule(LOAN, _body(), current_user=PARTNER), lambda: R.remove_schedule(LOAN, current_user=PARTNER)):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 404 and e.value.detail == "Loan not found."


# ── the year end ────────────────────────────────────────────────────────────

def test_the_year_end_sets_the_ledger_beside_the_schedule_and_names_a_loan_with_none(db):
    _keep(db, months=24)
    db.seed("loans", {"id": "loan-2", "firm_id": FIRM, "client_id": CLIENT, "lender_name": "Deccan Finance", "status": "active", "disbursement_date": "2026-07-01"})
    db.seed("loans", {"id": "loan-3", "firm_id": FIRM, "client_id": CLIENT, "lender_name": "Next Year's", "status": "active", "disbursement_date": "2027-07-01"})
    db.seed("account_period_balances", {"id": "b1", "firm_id": FIRM, "client_id": CLIENT, "account_id": OWED, "period_month": "2026-03-01", "debit_paise": 0, "credit_paise": 3_00_000_00})
    got = R.loans_at_the_year_end(CLIENT, "2026-27", current_user=PARTNER)["data"]
    row, ledger = got["loans"][0], got["ledgers"][0]
    assert got["as_at"] == "2027-03-31" and got["without_a_schedule"] == ["Deccan Finance"]
    assert row["balance_paise"] == row["due_within_twelve_months_paise"] + row["due_later_paise"] and row["due_later_paise"] == 0
    assert (ledger["books_paise"], ledger["difference_paise"]) == (3_00_000_00, 3_00_000_00 - row["balance_paise"])
    assert row["interest_not_yet_due_days"] == 26 and svc.NOT_YET_DUE in got["notes"] and svc.CURRENT_MATURITIES not in got["notes"]


def test_the_part_due_within_twelve_months_is_said_with_schedule_iii_only_where_there_are_two_parts(db):
    _keep(db, months=48)
    assert svc.CURRENT_MATURITIES in svc.at_the_year_end(db, FIRM, CLIENT, "2026-27")["notes"]


def test_what_is_owed_today_is_the_last_instalment_that_has_fallen_due(db):
    rows = _keep(db)["instalments"]
    assert svc.owed_today(db, FIRM, [LOAN], date(2026, 4, 1)) == {LOAN: 3_00_000_00}
    assert svc.owed_today(db, FIRM, [LOAN], date(2026, 6, 20)) == {LOAN: rows[2]["balance_paise"]}
    assert svc.owed_today(db, FIRM, [LOAN], date(2028, 6, 20)) == {} and svc.owed_today(db, FIRM, []) == {}
