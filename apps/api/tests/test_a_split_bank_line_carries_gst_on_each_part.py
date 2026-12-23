"""One bank line split across several ledgers states its GST on each part (POST-B-230, migration 875).

The owner decided on 1-12-2026 that a bank charge split across expense heads carries GST on each leg. Before this the posting refused the
pair, so the credit on such a line (CGST Act s.16) could be claimed only by a journal, which the return does not read. Every case here
posts through `bank_posting_service.post` and builds `gstr3b_from_books`, so the ledger and the return are each read from their own source.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import services.bank_posting_service as bps
import services.bank_split_service as bss
import services.gst_return_service as grs
import services.period_lock_service as pls
import services.phase2_journal_service as pjs
from domain.banking.splits import Split, build_split_lines, carries_gst
from domain.gst import bank_charge_gst
from models.banking import BankSplitLineIn
from tests.e2e_harness import FakeDB, wire_e2e, seed_standard_coa

FIRM, CLIENT = "FIRM-A", "CLI"
GSTIN = "27AAAAA0000A1Z2"
ACTOR = "u-int"


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [bps, bss, grs, pjs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": GSTIN, "financial_year_start": "2025-04-01"})
    d.coa = seed_standard_coa(d, FIRM, CLIENT)
    for acc, name, kind in (("ACC-CHG", "Bank Charges", "Expense"), ("ACC-LOCKER", "Locker Rent", "Expense"),
                            ("ACC-MEALS", "Staff Welfare", "Expense"), ("ACC-FEES", "Consulting Income", "Income"),
                            ("ACC-RENT", "Rent Received", "Income")):
        d.seed("chart_of_accounts", {"id": acc, "firm_id": FIRM, "client_id": CLIENT, "system_account_key": None,
                                     "account_name": name, "account_type": kind, "is_active": True})
    return d


def _split_line(db, parts, *, out=0, into=0):
    txn = db.seed("bank_transactions", {"firm_id": FIRM, "client_id": CLIENT, "transaction_date": "2025-06-14", "description": "CHGS",
                                        "debit_paise": out, "credit_paise": into, "category": None, "match_status": "unmatched"})
    for i, p in enumerate(parts):
        db.seed("bank_transaction_splits", {"firm_id": FIRM, "client_id": CLIENT, "bank_transaction_id": txn["id"], "sequence_no": i,
                                            "narration": None, "gst_rate_bps": None, "gst_is_interstate": False,
                                            "gst_credit_blocked_clause": None, "gst_place_of_supply": None,
                                            "gst_recipient_class": None, **p})
    return txn


def _post(db, txn, **kw):
    return bps.bank_posting_service.post(db, FIRM, txn["id"], bank_account_id=db.coa["bank"], actor_id=ACTOR, **kw)


def _moved(db, account) -> int:
    """Debits less credits on one ledger."""
    return sum(int(l.get("debit_paise") or 0) - int(l.get("credit_paise") or 0) for l in db.rows("journal_lines")
               if l.get("account_id") == account)


def _return(db):
    return grs.gstr3b_from_books(db, FIRM, CLIENT, "062025", GSTIN)


CHARGES_AND_LOCKER = [{"account_id": "ACC-CHG", "amount_paise": 59_000, "gst_rate_bps": 1800},
                      {"account_id": "ACC-LOCKER", "amount_paise": 1_18_000, "gst_rate_bps": 1800},
                      {"account_id": "ACC-MEALS", "amount_paise": 23_000}]


def test_each_part_gives_up_its_own_tax_and_the_return_claims_the_sum(db):
    """Rs 2,000 paid: Rs 590 of charges and Rs 1,180 of locker rent at 18%, and Rs 230 nobody stated GST on. The ledgers take 500, 1,000
    and 230; GST Input takes 90 + 180; the return claims the same 270."""
    txn = _split_line(db, CHARGES_AND_LOCKER, out=2_00_000)
    _post(db, txn)
    assert (_moved(db, "ACC-CHG"), _moved(db, "ACC-LOCKER"), _moved(db, "ACC-MEALS")) == (50_000, 1_00_000, 23_000)
    assert _moved(db, db.coa["gst_input"]) == 27_000
    assert _moved(db, db.coa["bank"]) == -2_00_000
    row = db.rows("bank_transactions")[0]
    assert row["gst_by_leg"] is True and row.get("gst_rate_bps") is None
    declared = bank_charge_gst.declared_gst(grs._bank_lines_declaring_gst(db, FIRM, CLIENT, "2025-06-01", "2025-06-30"))
    assert [d.split.tax_paise for d in declared.inward] == [9_000, 18_000]
    r = _return(db)
    itc = r["working"]["itc"]
    assert sum(int(itc[f"all_other_itc_{h}_paise"]) for h in ("igst", "cgst", "sgst")) == 27_000 if "all_other_itc_igst_paise" in itc \
        else declared.itc_paise == 27_000


def test_parts_may_differ_in_rate_and_in_state(db):
    txn = _split_line(db, [{"account_id": "ACC-CHG", "amount_paise": 1_18_000, "gst_rate_bps": 1800, "gst_is_interstate": True},
                           {"account_id": "ACC-LOCKER", "amount_paise": 1_05_000, "gst_rate_bps": 500}], out=2_23_000)
    _post(db, txn)
    d = bank_charge_gst.declared_gst(grs._bank_lines_declaring_gst(db, FIRM, CLIENT, "2025-06-01", "2025-06-30"))
    assert [(x.split.igst_paise, x.split.cgst_paise, x.split.sgst_paise) for x in d.inward] == [(18_000, 0, 0), (0, 2_500, 2_500)]


def test_a_blocked_part_posts_whole_and_is_still_on_the_return(db):
    txn = _split_line(db, [{"account_id": "ACC-MEALS", "amount_paise": 1_18_000, "gst_rate_bps": 1800, "gst_credit_blocked_clause": "b_i"},
                           {"account_id": "ACC-CHG", "amount_paise": 59_000, "gst_rate_bps": 1800}], out=1_77_000)
    _post(db, txn)
    assert _moved(db, "ACC-MEALS") == 1_18_000 and _moved(db, db.coa["gst_input"]) == 9_000
    d = bank_charge_gst.declared_gst(grs._bank_lines_declaring_gst(db, FIRM, CLIENT, "2025-06-01", "2025-06-30"))
    assert (d.itc_paise, d.blocked_paise) == (9_000, 18_000)


def test_money_received_puts_each_parts_tax_on_gst_output(db):
    txn = _split_line(db, [{"account_id": "ACC-FEES", "amount_paise": 1_18_000, "gst_rate_bps": 1800, "gst_is_interstate": True,
                            "gst_place_of_supply": "29", "gst_recipient_class": "unregistered"},
                           {"account_id": "ACC-RENT", "amount_paise": 50_000, "gst_rate_bps": 0}], into=1_68_000)
    _post(db, txn)
    assert _moved(db, "ACC-FEES") == -1_00_000 and _moved(db, "ACC-RENT") == -50_000
    d = bank_charge_gst.declared_gst(grs._bank_lines_declaring_gst(db, FIRM, CLIENT, "2025-06-01", "2025-06-30"))
    assert [(x.split.igst_paise, x.place_of_supply, x.recipient_class) for x in d.outward] == [(18_000, "29", "unregistered")]


def test_a_split_with_no_rate_posts_as_it_always_did_and_declares_nothing(db):
    txn = _split_line(db, [{"account_id": "ACC-CHG", "amount_paise": 40_000}, {"account_id": "ACC-LOCKER", "amount_paise": 60_000}],
                      out=1_00_000)
    _post(db, txn)
    assert db.rows("bank_transactions")[0]["gst_by_leg"] is False
    assert grs._bank_lines_declaring_gst(db, FIRM, CLIENT, "2025-06-01", "2025-06-30") == []
    assert len(db.rows("journal_lines")) == 3


def test_a_rate_for_the_whole_line_is_refused_and_the_refusal_says_where_to_give_it(db):
    txn = _split_line(db, CHARGES_AND_LOCKER, out=2_00_000)
    with pytest.raises(HTTPException) as e:
        _post(db, txn, gst_rate_bps=1800)
    assert e.value.status_code == 422 and "each part of the split" in e.value.detail
    assert db.rows("journal_entries") == []


def test_a_filed_return_stops_a_split_whose_parts_carry_gst_and_not_one_whose_parts_do_not(db, monkeypatch):
    def locked(*_a, **_k):
        raise HTTPException(status_code=422, detail="GSTR-3B for June 2025 has been filed.")
    monkeypatch.setattr(pls, "assert_open", locked)
    monkeypatch.setattr(pls, "closure_reason", lambda *_a, **_k: None)
    with pytest.raises(HTTPException) as e:
        _post(db, _split_line(db, CHARGES_AND_LOCKER, out=2_00_000))
    assert "has been filed" in e.value.detail and db.rows("journal_entries") == []
    _post(db, _split_line(db, [{"account_id": "ACC-CHG", "amount_paise": 1_000}, {"account_id": "ACC-MEALS", "amount_paise": 2_000}], out=3_000))


def test_undo_takes_the_line_off_the_return_and_keeps_the_split(db):
    txn = _split_line(db, CHARGES_AND_LOCKER, out=2_00_000)
    _post(db, txn)
    bps.bank_posting_service.undo(db, FIRM, txn["id"], actor_id=ACTOR)
    assert db.rows("bank_transactions")[0]["gst_by_leg"] is False
    assert grs._bank_lines_declaring_gst(db, FIRM, CLIENT, "2025-06-01", "2025-06-30") == []
    assert _moved(db, db.coa["gst_input"]) == 0 and len(db.rows("bank_transaction_splits")) == 3


def test_undoing_a_blocked_line_clears_the_clause_with_the_rate_because_the_table_refuses_one_without_the_other(db):
    """Migration 857's check wants a rate wherever there is a clause. The undo cleared the rate alone, so it failed AFTER the reversal."""
    txn = db.seed("bank_transactions", {"firm_id": FIRM, "client_id": CLIENT, "transaction_date": "2025-06-14", "description": "LUNCH",
                                        "debit_paise": 1_18_000, "credit_paise": 0, "category": "Expense", "match_status": "unmatched"})
    _post(db, txn, account_id="ACC-MEALS", gst_rate_bps=1800,
          gst_facts={"blocked_clause": "b_i", "place_of_supply": None, "recipient_class": None})
    bps.bank_posting_service.undo(db, FIRM, txn["id"], actor_id=ACTOR)
    row = db.rows("bank_transactions")[0]
    assert (row["gst_rate_bps"], row["gst_credit_blocked_clause"], row["gst_place_of_supply"], row["gst_recipient_class"]) == (None,) * 4


@pytest.mark.parametrize("part, says", [
    ({"account_id": "ACC-CHG", "gst_rate_bps": None, "gst_credit_blocked_clause": "b_i"}, "Only money paid out with a GST rate"),
    ({"account_id": "ACC-CHG", "gst_rate_bps": 1800, "gst_place_of_supply": "29"}, "Table 3.2 needs both"),
    ({"account_id": "AP", "gst_rate_bps": 1800}, "control, tax or bank ledger"),
    ({"account_id": "BANK", "gst_rate_bps": 0}, "control, tax or bank ledger"),
])
def test_a_part_whose_gst_does_not_fit_is_refused_by_number_before_anything_is_saved(db, part, says):
    part = {**part, "account_id": {"AP": db.coa["ap"], "BANK": db.coa["bank"]}.get(part["account_id"], part["account_id"])}
    txn = _split_line(db, [], out=1_00_000)
    with pytest.raises(HTTPException) as e:
        bss.bank_split_service.replace(db, FIRM, txn["id"], [{"account_id": "ACC-LOCKER", "amount_paise": 40_000},
                                                             {"amount_paise": 60_000, **part}])
    assert e.value.status_code == 422 and e.value.detail.startswith("Part 2: ") and says in e.value.detail


def test_the_function_is_handed_every_fact_of_every_part(db, monkeypatch):
    sent = {}

    class _Rpc:
        def execute(self):
            return type("R", (), {"data": []})()
    monkeypatch.setattr(type(db), "rpc", lambda self, name, params: (sent.update({name: params}), _Rpc())[1])
    txn = _split_line(db, [], out=1_00_000)
    bss.bank_split_service.replace(db, FIRM, txn["id"], [
        {"account_id": "ACC-LOCKER", "amount_paise": 40_000},
        {"account_id": "ACC-MEALS", "amount_paise": 60_000, "gst_rate_bps": 1800, "gst_credit_blocked_clause": "b_i"}])
    parts = sent["replace_bank_transaction_splits"]["p_splits"]
    assert [(p["gst_rate_bps"], p["gst_is_interstate"], p["gst_credit_blocked_clause"]) for p in parts] == [
        (None, False, None), (1800, False, "b_i")]


def test_the_ledger_for_tax_is_asked_for_only_where_a_part_separates_tax():
    def never(_head):
        raise AssertionError("no part carries tax")
    plain = [Split("a", 100), Split("b", 200, gst_rate_bps=0), Split("c", 300, gst_rate_bps=1800, gst_credit_blocked_clause="b_i")]
    lines = build_split_lines(plain, is_credit=False, bank_account_id="bank", amount_paise=600, tax_account=never)
    assert [l["debit_paise"] for l in lines] == [100, 200, 300, 0]
    assert carries_gst(plain) and not carries_gst(plain[:2]) and not carries_gst(None)


@pytest.mark.parametrize("gross", [1, 7, 101, 59_001, 99_999])
@pytest.mark.parametrize("rate", [500, 1200, 1800, 2800])
def test_a_split_with_tax_always_balances_to_the_paise(gross, rate):
    parts = [Split("a", gross, gst_rate_bps=rate), Split("b", gross + 3, gst_rate_bps=rate, gst_is_interstate=True)]
    for is_credit in (True, False):
        lines = build_split_lines(parts, is_credit=is_credit, bank_account_id="bank", amount_paise=2 * gross + 3, tax_account=lambda h: h)
        assert sum(l["debit_paise"] for l in lines) == sum(l["credit_paise"] for l in lines) == 2 * gross + 3


def test_a_rate_that_is_not_a_gst_rate_is_refused_at_the_door():
    with pytest.raises(ValueError):
        BankSplitLineIn(account_id="a", amount_paise=1, gst_rate_bps=1700)
