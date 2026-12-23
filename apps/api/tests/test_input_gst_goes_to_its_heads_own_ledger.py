"""Input GST is posted to its own head's ledger where the chart keeps the heads apart, and to the one ledger where it does not (POST-B-176).

Every purchase-side posting put CGST, SGST and IGST credit on one ledger, "GST Input Tax Credit", so the books could not show the three
balances the set-off uses (CGST Act s.49(5)). A chart seeded from now on has Input CGST, Input SGST and Input IGST; one seeded before keeps
its single ledger (the owner, 29-11-2026: no backfill). Three charts are walked here: today's, yesterday's, and migration 011's older one,
whose three ledgers all carry the ONE key, so a finder that asked only the key returned whichever came first.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from domain.gst import tax_control_accounts as T
from domain.reporting.year_end_lines import statutory_schedule_bucket
from services.coa_seed_service import STANDARD_COA, standard_key
from services.phase2_journal_service import phase2_journal_service as K
from tests.e2e_harness import FakeDB

API = Path(__file__).resolve().parents[1]
FIRM, CLIENT = "f1", "c1"
BY_HEAD = {"Input CGST", "Input SGST", "Input IGST"}


def _chart(kind: str) -> FakeDB:
    db = FakeDB()
    rows = [(name, standard_key(code, name), atype) for code, name, atype, _ in STANDARD_COA]
    if kind != "today":
        rows = [r for r in rows if r[0] not in BY_HEAD]
    if kind == "011":
        rows = [r for r in rows if r[0] != "GST Input Tax Credit"]
        rows += [(f"GST Input Credit - {h}", "gst_input", "Asset") for h in ("SGST", "IGST", "CGST")]
    if kind == "unkeyed":
        rows = [(name, None, atype) for name, _key, atype in rows]
    for name, key, atype in rows:
        db.seed("chart_of_accounts", {"id": name, "firm_id": FIRM, "client_id": None, "account_name": name, "account_type": atype,
                                      "system_account_key": key, "is_active": True})
    # Another client's own ledger, which is never the answer.
    db.seed("chart_of_accounts", {"id": "theirs", "firm_id": FIRM, "client_id": "c2", "account_name": "Input CGST", "account_type": "Asset",
                                  "system_account_key": "gst_input_cgst", "is_active": True})
    return db


#: (chart, the ledger each head goes to)
CHARTS = {
    "today": {"CGST": "Input CGST", "SGST": "Input SGST", "IGST": "Input IGST", None: "GST Input Tax Credit"},
    "before": dict.fromkeys(("CGST", "SGST", "IGST", None), "GST Input Tax Credit"),
    "unkeyed": dict.fromkeys(("CGST", "SGST", "IGST", None), "GST Input Tax Credit"),
    "011": {h: f"GST Input Credit - {h}" for h in ("CGST", "SGST", "IGST")},
}


@pytest.fixture()
def posted(monkeypatch):
    """The lines of whatever entry is posted, on a chart of the kind asked for."""
    import services.phase2_journal_service as mod

    def run(kind: str, post) -> dict[str, int]:
        db, lines = _chart(kind), []
        monkeypatch.setattr(mod, "_USE_MOCK", False)
        monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
        monkeypatch.setattr(K, "_create_journal", lambda *a, **kw: lines.extend(kw["lines"]) or "J1")
        monkeypatch.setattr(K, "_currency_kwargs", lambda *a, **kw: {})
        monkeypatch.setattr("domain.accounting.payment_account.resolve_payment_account",
                            lambda *a, **kw: type("P", (), {"account_id": "Bank Account", "source": "x", "is_fallback": False, "reason": ""})())
        post(db)
        assert sum(ln["debit_paise"] for ln in lines) == sum(ln["credit_paise"] for ln in lines), lines
        # Whatever is on an input ledger, the GST tie-out counts it.
        coa = [c for c in db.rows("chart_of_accounts") if c["client_id"] in (None, CLIENT)]
        counted = T.output_and_input_ids(coa)[1]
        out: dict[str, int] = {}
        for ln in lines:
            if "nput" in ln["account_id"] and "Cess" not in ln["account_id"]:
                assert ln["account_id"] in counted, ln
                out[ln["account_id"]] = out.get(ln["account_id"], 0) + ln["debit_paise"] - ln["credit_paise"]
        return out
    return run


def _expected(kind: str, amounts: dict, sign: int = 1) -> dict[str, int]:
    out: dict[str, int] = {}
    for head, paise in amounts.items():
        out[CHARTS[kind][head]] = out.get(CHARTS[kind][head], 0) + sign * paise
    return out


INTRA, INTER = {"CGST": 900, "SGST": 900}, {"IGST": 1800}


def _tax(amounts: dict) -> dict:
    return {f"{h.lower()}_paise": amounts.get(h, 0) for h in ("CGST", "SGST", "IGST")}


def _bill(amounts, **kw):
    tax = sum(amounts.values())
    return {"id": "b1", "bill_no": "B-1", "bill_date": "2026-05-10", "taxable_amount_paise": 10_000, "total_paise": 10_000 + tax,
            "net_payable_paise": 10_000 + tax, **_tax(amounts), **kw}


@pytest.mark.parametrize("kind", CHARTS)
@pytest.mark.parametrize("amounts", (INTRA, INTER))
def test_a_purchase_and_what_corrects_it_move_the_same_ledgers(posted, kind, amounts):
    want = _expected(kind, amounts)
    assert posted(kind, lambda db: K.journal_for_purchase_bill(_bill(amounts), FIRM, CLIENT)) == want
    note = {"id": "n1", "taxable_amount_paise": 10_000, "total_paise": 10_000 + sum(amounts.values()), **_tax(amounts)}
    assert posted(kind, lambda db: K.journal_for_debit_note({**note, "debit_note_no": "D1"}, FIRM, CLIENT)) == _expected(kind, amounts, -1)
    assert posted(kind, lambda db: K.journal_for_purchase_credit_note({**note, "credit_note_no": "C1"}, FIRM, CLIENT)) == want


@pytest.mark.parametrize("kind", CHARTS)
def test_a_reverse_charge_purchase_takes_its_credit_by_head(posted, kind):
    bill = _bill(INTRA, is_reverse_charge=True, total_paise=10_000, net_payable_paise=10_000)
    assert posted(kind, lambda db: K.journal_for_purchase_bill(bill, FIRM, CLIENT)) == _expected(kind, INTRA)


@pytest.mark.parametrize("kind", CHARTS)
def test_only_the_creditable_part_of_each_head_reaches_its_ledger(posted, kind):
    # Half the State tax is blocked (s.17(5)): it is cost.
    bill = _bill(INTRA, ineligible_itc_sgst_paise=450)
    assert posted(kind, lambda db: K.journal_for_purchase_bill(bill, FIRM, CLIENT)) == _expected(kind, {"CGST": 900, "SGST": 450})


@pytest.mark.parametrize("kind", CHARTS)
@pytest.mark.parametrize("amounts", (INTRA, INTER))
def test_an_asset_and_its_construction_cost_do_too(posted, kind, amounts):
    asset = {"id": "a1", "asset_name": "Lathe", "asset_code": "FA-1", "asset_category": "Plant & Machinery", "purchase_date": "2026-05-10",
             "purchase_cost_paise": 10_000, "itc_eligible": True, **_tax(amounts)}
    assert posted(kind, lambda db: K.journal_for_asset_acquisition(asset, FIRM, CLIENT)) == _expected(kind, amounts)
    tranche = {"id": "t1", "description": "Civil", "incurred_on": "2026-05-10", "amount_paise": 10_000, "itc_eligible": True, **_tax(amounts)}
    assert posted(kind, lambda db: K.journal_for_cwip_addition(tranche, FIRM, CLIENT)) == _expected(kind, amounts)


@pytest.mark.parametrize("kind", CHARTS)
@pytest.mark.parametrize("head", ("CGST", "SGST", "IGST"))
def test_a_bank_charge_goes_where_a_purchase_goes(kind, head):
    from services.bank_posting_service import bank_posting_service
    assert bank_posting_service._gst_input_account(_chart(kind), FIRM, CLIENT, head) == CHARTS[kind][head]


def test_a_posting_that_records_no_head_takes_the_ledger_for_all_and_never_guesses_one():
    assert K.gst_input_ledger(_chart("today"), FIRM, CLIENT, None) == "GST Input Tax Credit"
    with pytest.raises(ValueError, match="records no head"):
        K.gst_input_ledger(_chart("011"), FIRM, CLIENT, None)


def test_a_missing_head_falls_to_the_ledger_for_all_and_never_to_another_heads():
    db = _chart("today")
    next(r for r in db.rows("chart_of_accounts") if r["id"] == "Input SGST")["is_active"] = False
    assert K.gst_input_ledger(db, FIRM, CLIENT, "SGST") == "GST Input Tax Credit"
    db = _chart("011")
    next(r for r in db.rows("chart_of_accounts") if r["id"] == "GST Input Credit - SGST")["is_active"] = False
    with pytest.raises(ValueError, match="SGST"):
        K.gst_input_ledger(db, FIRM, CLIENT, "SGST")


def test_the_clients_own_ledger_wins_over_the_firms():
    db = _chart("today")
    db.seed("chart_of_accounts", {"id": "own", "firm_id": FIRM, "client_id": CLIENT, "account_name": "Input CGST", "account_type": "Asset",
                                  "system_account_key": "gst_input_cgst", "is_active": True})
    assert K.gst_input_ledger(db, FIRM, CLIENT, "CGST") == "own"
    assert K.gst_input_ledger(db, FIRM, CLIENT, "SGST") == "Input SGST"


def test_the_reversal_register_and_the_schedules_read_every_input_ledger():
    from services.itc_register_service import _gst_input_credit_on
    db = _chart("today")
    db.seed("journal_entries", {"id": "j1", "firm_id": FIRM, "client_id": CLIENT})
    for account, credit in (("Input CGST", 300), ("Input SGST", 300), ("GST Input Tax Credit", 50), ("Purchases", 0)):
        db.seed("journal_lines", {"journal_entry_id": "j1", "account_id": account, "debit_paise": 0, "credit_paise": credit})
    assert _gst_input_credit_on(db, FIRM, CLIENT, "j1") == 650
    assert {statutory_schedule_bucket(k, "Renamed") for k in T.INPUT_KEYS} == {"gst"}


def test_no_posting_asks_for_the_input_ledger_except_through_the_one_finder():
    """A second lookup is how a bank charge and a purchase came to disagree about where the same credit goes."""
    asked = []
    for sub in ("services", "routers", "domain"):
        for f in sorted((API / sub).rglob("*.py")):
            for n in ast.walk(ast.parse(f.read_text())):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("_find_account", "find_account"):
                    if any(isinstance(a, ast.Constant) and "GST Input" in str(a.value) for a in n.args):
                        asked.append(f"{f.name}:{n.lineno}")
    assert not asked, asked
