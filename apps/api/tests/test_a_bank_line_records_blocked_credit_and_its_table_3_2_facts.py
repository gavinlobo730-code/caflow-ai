"""A bank line that carries GST records whether its credit is blocked under s.17(5), and a receipt records its Table 3.2 facts
(POST-A-615, migration 857).

Read 18-12-2026 (IST): CGST Act s.17(5) in the stored Act makes credit "not available" on the supplies its clauses name; Notification
14/2022-Central Tax puts s.17(5) reversals in Table 4(B)(1) with 4(A) gross, as the GSTR-3B builder already does for a purchase bill's
blocked lines; Form GSTR-3B Table 3.2 breaks 3.1(a)'s inter-State supplies to unregistered persons, composition taxable persons and
UIN holders out by place of supply. Every case posts through `bank_posting_service.post` and reads `gstr3b_from_books`, so the ledger
and the return are each read from their own source.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import services.bank_posting_service as bps
import services.bank_split_service as bss
import services.gst_return_service as grs
import services.phase2_journal_service as pjs
from domain.gst import bank_charge_gst
from tests.e2e_harness import FakeDB, wire_e2e, seed_standard_coa

FIRM, CLIENT = "FIRM-A", "CLI"
GSTIN = "27AAAAA0000A1Z2"
JUNE = "062025"
ACTOR = "u-int"


@pytest.fixture
def db(monkeypatch):
    d = FakeDB()
    wire_e2e(monkeypatch, d, [bps, bss, grs, pjs])
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    d.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": GSTIN, "financial_year_start": "2025-04-01"})
    d.coa = seed_standard_coa(d, FIRM, CLIENT)
    d.seed("chart_of_accounts", {"id": "ACC-MEALS", "firm_id": FIRM, "client_id": CLIENT, "system_account_key": None,
                                 "account_name": "Staff Welfare", "account_type": "Expense", "is_active": True})
    d.seed("chart_of_accounts", {"id": "ACC-FEES", "firm_id": FIRM, "client_id": CLIENT, "system_account_key": None,
                                 "account_name": "Consulting Income", "account_type": "Income", "is_active": True})
    return d


def _txn(db, *, out=0, into=0, category="Expense", on="2025-06-14"):
    return db.seed("bank_transactions", {"firm_id": FIRM, "client_id": CLIENT, "transaction_date": on,
                                         "description": "LINE", "debit_paise": out, "credit_paise": into, "category": category,
                                         "match_status": "unmatched"})


def _post(db, txn, *, rate, interstate=False, counter="ACC-MEALS", **facts):
    return bps.bank_posting_service.post(db, FIRM, txn["id"], bank_account_id=db.coa["bank"], account_id=counter,
                                         gst_rate_bps=rate, is_interstate=interstate, actor_id=ACTOR,
                                         gst_facts={"blocked_clause": None, "place_of_supply": None, "recipient_class": None,
                                                    **facts})


def _return(db):
    return grs.gstr3b_from_books(db, FIRM, CLIENT, JUNE, GSTIN)


def _gst_input_balance(db) -> int:
    acc = db.coa["gst_input"]
    return sum(int(l.get("debit_paise") or 0) - int(l.get("credit_paise") or 0) for l in db.rows("journal_lines")
               if l.get("account_id") == acc)


def test_a_blocked_payment_posts_its_whole_amount_and_the_return_shows_the_tax_in_4a_and_takes_it_out_in_4b1(db):
    """Rs 1,180 for staff lunch at 18%, blocked under s.17(5)(b)(i): the whole Rs 1,180 is the expense, nothing goes to GST Input,
    and the Rs 180 is in 4(A) gross and in 4(B)(1), so 4(C) claims nothing and the books agree with the ledger."""
    txn = _txn(db, out=1_18_000)
    _post(db, txn, rate=1800, blocked_clause="b_i")
    assert _gst_input_balance(db) == 0, "a blocked credit was debited to GST Input"
    meals = sum(int(l.get("debit_paise") or 0) for l in db.rows("journal_lines") if l.get("account_id") == "ACC-MEALS")
    assert meals == 1_18_000
    assert db.rows("bank_transactions")[0]["gst_credit_blocked_clause"] == "b_i"
    r = _return(db)
    itc = r["working"]["itc"]
    assert (itc["avail_cgst_paise"], itc["avail_sgst_paise"]) == (9_000, 9_000), "4(A) is gross: the blocked tax belongs in it"
    perm = r["working"]["itc_reversal"]["permanent_paise"]
    assert (perm["cgst_paise"], perm["sgst_paise"]) == (9_000, 9_000), "4(B)(1) takes s.17(5) out"
    assert (itc["net_cgst_paise"], itc["net_sgst_paise"]) == (0, 0)
    assert r["reconciliation"]["itc"]["matched"] is True
    lines = r["reconciliation"]["bank_lines"]
    assert lines["itc_paise"] == 0 and lines["blocked_paise"] == 18_000
    assert any("blocked under section 17(5)" in c for c in r["reconciliation"].get("bank_line_caveats", r.get("bank_line_caveats", [])))


def test_an_unblocked_payment_is_claimed_as_before(db):
    _post(db, _txn(db, out=1_18_000), rate=1800)
    r = _return(db)
    assert _gst_input_balance(db) == 18_000
    assert r["working"]["itc"]["net_cgst_paise"] == 9_000
    assert r["reconciliation"]["bank_lines"]["blocked_paise"] == 0


def test_an_interstate_receipt_with_its_place_and_recipient_reaches_table_3_2(db):
    """Rs 1,18,000 received from an unregistered customer in Karnataka at 18% IGST: 3.1(a) and Table 3.2's Karnataka row."""
    _post(db, _txn(db, into=1_18_000_00, category="Other"), rate=1800, interstate=True, counter="ACC-FEES",
          place_of_supply="29", recipient_class="unregistered")
    r = _return(db)
    rows = r["working"]["inter_state_3_2"]
    assert rows["unregistered"] == {"29": {"txval": 1_00_000_00, "iamt": 18_000_00}}, rows
    assert not rows["composition"] and not rows["uin"]
    assert r["working"]["outward"]["taxable_igst_paise"] == 18_000_00


def test_a_receipt_without_its_place_and_recipient_stays_in_3_1a_and_is_counted(db):
    _post(db, _txn(db, into=1_18_000_00, category="Other"), rate=1800, interstate=True, counter="ACC-FEES")
    r = _return(db)
    assert not any(r["working"]["inter_state_3_2"].values())
    declared = bank_charge_gst.declared_gst(grs._bank_lines_declaring_gst(db, FIRM, CLIENT, "2025-06-01", "2025-06-30"))
    assert any("1 inter-State bank receipt(s)" in c for c in declared.caveats), declared.caveats


@pytest.mark.parametrize("kwargs, fragment", [
    ({"out": 1_18_000, "rate": 1800, "blocked_clause": "j"}, "not a clause of section 17(5)"),
    ({"into": 1_18_000, "rate": 1800, "blocked_clause": "b_i", "counter": "ACC-FEES", "category": "Other"},
     "Only money paid out with a GST rate"),
    ({"out": 1_18_000, "rate": None, "blocked_clause": "b_i"}, "Only money paid out with a GST rate"),
    ({"into": 1_18_000, "rate": 1800, "interstate": True, "place_of_supply": "29", "counter": "ACC-FEES", "category": "Other"},
     "needs both the place of supply and whom"),
    ({"into": 1_18_000, "rate": 1800, "interstate": False, "place_of_supply": "29", "recipient_class": "unregistered",
      "counter": "ACC-FEES", "category": "Other"}, "inter-State supplies received with a GST rate"),
    ({"into": 1_18_000, "rate": 1800, "interstate": True, "place_of_supply": "96", "recipient_class": "unregistered",
      "counter": "ACC-FEES", "category": "Other"}, "two-digit code"),
    ({"into": 1_18_000, "rate": 1800, "interstate": True, "place_of_supply": "29", "recipient_class": "registered",
      "counter": "ACC-FEES", "category": "Other"}, "an unregistered person, a composition taxable person or a UIN holder"),
])
def test_facts_that_do_not_fit_the_line_are_refused_in_words_and_nothing_is_posted(db, kwargs, fragment):
    kwargs = dict(kwargs)
    txn = _txn(db, out=kwargs.pop("out", 0), into=kwargs.pop("into", 0), category=kwargs.pop("category", "Expense"))
    with pytest.raises(HTTPException) as seen:
        _post(db, txn, **kwargs)
    assert seen.value.status_code == 422 and fragment in str(seen.value.detail), seen.value.detail
    assert not db.rows("journal_entries")


def test_csr_spending_is_a_blocked_clause_from_1_october_2023(db):
    """Clause (fa), Finance Act 2023 s.139, in force from 1-10-2023 (Notification 28/2023-Central Tax): POST-A-886."""
    with pytest.raises(HTTPException) as seen:
        _post(db, _txn(db, out=1_18_000, on="2023-09-30"), rate=1800, blocked_clause="fa")
    assert seen.value.status_code == 422 and "blocked from 1 October 2023" in str(seen.value.detail)
    assert not db.rows("journal_entries")
    _post(db, _txn(db, out=1_18_000), rate=1800, blocked_clause="fa")
    assert _gst_input_balance(db) == 0
    r = _return(db)
    assert r["working"]["itc_reversal"]["permanent_paise"]["cgst_paise"] == 9_000, "4(B)(1) takes it out"
    assert (r["working"]["itc"]["net_cgst_paise"], r["working"]["itc"]["net_sgst_paise"]) == (0, 0)


def test_a_part_of_a_split_payment_is_asked_the_same_date(db):
    part = [bss.Split(account_id="ACC-MEALS", amount_paise=1_18_000, gst_rate_bps=1800, gst_credit_blocked_clause="fa")]
    accounts = {"ACC-MEALS": {"id": "ACC-MEALS", "account_type": "Expense"}}
    with pytest.raises(HTTPException) as seen:
        bss.BankSplitService._refuse_gst_that_does_not_fit(part, accounts, is_credit=False, on_day="2023-09-30")
    assert "Part 1: Credit on corporate social responsibility" in str(seen.value.detail)
    bss.BankSplitService._refuse_gst_that_does_not_fit(part, accounts, is_credit=False, on_day="2023-10-01")


def test_the_drawer_is_served_the_clauses_and_the_recipients():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core.auth import get_current_user
    from routers import banking
    app = FastAPI()
    app.include_router(banking.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "F1", "role": "Partner", "email": "p@f.in",
                                                          "auth_user_id": "a1"}
    data = TestClient(app).get("/api/banking/gst-facts").json()["data"]
    assert [c["key"] for c in data["blocked_clauses"]] == list(bank_charge_gst.BLOCKED_CLAUSES)
    assert data["blocked_clauses"][3]["label"].startswith("s.17(5)(b)(i): food and beverages")
    assert [c["key"] for c in data["recipient_classes"]] == ["unregistered", "composition", "uin"]


def test_the_clause_words_are_the_stored_acts():
    import pathlib
    import re
    act = re.sub(r"\s+", " ", (pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-acts"
                               / "cgst-act-2017-consolidated-to-2022-09-28.txt").read_text(encoding="utf-8"))
    for words in ("food and beverages, outdoor catering, beauty treatment, health services, cosmetic and plastic surgery",
                  "membership of a club, health and fitness centre", "goods or services or both used for personal consumption",
                  "goods lost, stolen, destroyed, written off or disposed of by way of gift or free samples"):
        assert words in act, words


def test_the_clauses_changed_since_the_consolidated_act_are_the_amending_texts_own():
    """POST-A-886: clause (fa) and the shorter clause (i) are later than the consolidated Act that is stored."""
    import pathlib
    import re
    src = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
    read = lambda p: re.sub(r"\s+", " ", (src / p).read_text(encoding="utf-8", errors="replace"))
    assert "used or intended to be used for activities relating to his obligations under corporate social responsibility" in \
        read("income-tax/finance-act-2023.txt")
    assert "sections 74, 129 and 130" in read("income-tax/finance-no-2-act-2024.txt")
    assert "section 74 in respect of any period up to Financial Year 2023-24" in read("income-tax/finance-no-2-act-2024.txt")
    assert "28/2023" in read("gst-notifications/28-2023-central-tax.txt")
    assert re.search(r"1st day of November, 2024, as the date on which the provisions of sections 114 to 117, 119 to 141",
                     read("gst-notifications/17-2024-central-tax.txt"))
    clauses = bank_charge_gst.BLOCKED_CLAUSES
    assert "section 74 for a period up to FY 2023-24" in clauses["i"] and "not held" not in clauses["i"]
    assert all("obliges an employer" in clauses[k] for k in ("b_i", "b_ii", "b_iii"))
    assert list(clauses).index("fa") == list(clauses).index("f") + 1
