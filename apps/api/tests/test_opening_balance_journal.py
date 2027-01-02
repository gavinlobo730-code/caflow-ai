"""
Opening-balance journalisation (multi-year hardening #1).

Master-record opening balances (customers/vendors/bank_accounts.opening_balance_paise)
are posted as ONE balanced opening journal contra'd to Opening Balance Equity, so the
Trial Balance / Balance Sheet reconcile with customer & vendor balances. Verifies:
  * a balanced opening journal is posted with AR (Dr), AP (Cr), Bank (Dr) + OBE contra
  * the trial balance stays balanced (debit == credit)
  * GL control accounts reconcile to the master opening figures
  * re-posting is idempotent (no duplicate journal, no doubled balances)
  * re-posting reflects a changed opening figure (single source of truth)
  * a bank account's mapped CoA account is used when set
  * nothing is posted when there are no opening balances
"""

from services import opening_balance_service as obs
from tests.e2e_harness import (
    FakeDB, wire_e2e, seed_standard_coa, trial_balance, coa_id, account_balance,
)

FIRM = "FIRM-A"


def _setup(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [obs])
    db.seed("clients", {"id": "CLI", "firm_id": FIRM, "financial_year_start": "2025-04-01"})
    seed_standard_coa(db, FIRM, "CLI")
    # Opening Balance Equity is not in the harness standard COA — add it (firm CoA).
    db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": "CLI",
                                  "account_name": "Opening Balance Equity", "is_active": True})
    return db


def _cust(db, paise):
    db.seed("customers", {"firm_id": FIRM, "client_id": "CLI", "is_active": True,
                          "opening_balance_paise": paise, "opening_balance_date": "2025-04-01"})


def _vendor(db, paise):
    db.seed("vendors", {"firm_id": FIRM, "client_id": "CLI", "is_active": True,
                        "opening_balance_paise": paise, "opening_balance_date": "2025-04-01"})


def test_posts_balanced_opening_journal(monkeypatch):
    db = _setup(monkeypatch)
    _cust(db, 500_000)
    _cust(db, 300_000)
    _vendor(db, 200_000)

    res = obs.post_opening_balances(FIRM, "CLI")
    assert res["posted"] is True
    assert res["ar_paise"] == 800_000
    assert res["ap_paise"] == 200_000
    assert res["opening_date"] == "2025-04-01"          # the day the records give

    # Trial balance must be balanced (double-entry intact).
    tb = trial_balance(db, FIRM, "CLI")
    assert tb["total_debit_paise"] == tb["total_credit_paise"]

    # GL controls reconcile to the master opening figures (no invoices yet).
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 800_000      # debit asset
    assert account_balance(db, coa_id(db, FIRM, "ap")) == -200_000     # credit liability
    # Net brought in = 800k − 200k = 600k credited to Opening Balance Equity.
    assert res["opening_equity_paise"] == 600_000


def test_idempotent_repost_does_not_duplicate(monkeypatch):
    db = _setup(monkeypatch)
    _cust(db, 500_000)

    obs.post_opening_balances(FIRM, "CLI")
    obs.post_opening_balances(FIRM, "CLI")        # run again

    opening = [e for e in db.rows("journal_entries") if e.get("entry_type") == obs.OPENING_ENTRY_TYPE]
    assert len(opening) == 1                       # not duplicated
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 500_000   # not doubled


def test_repost_reflects_changed_opening_balance(monkeypatch):
    db = _setup(monkeypatch)
    db.seed("customers", {"id": "C1", "firm_id": FIRM, "client_id": "CLI",
                          "is_active": True, "opening_balance_paise": 500_000, "opening_balance_date": "2025-04-01"})
    obs.post_opening_balances(FIRM, "CLI")
    first = [e for e in db.rows("journal_entries") if e.get("source_type") == obs.OPENING_SOURCE]
    first_id = first[0]["id"]
    first_lines_before = [dict(l) for l in db.rows("journal_lines")
                          if l["journal_entry_id"] == first_id]

    # CA corrects the opening balance; regeneration must reflect it exactly — and,
    # because the model is append-only, WITHOUT deleting or mutating the original.
    for c in db.rows("customers"):
        if c["id"] == "C1":
            c["opening_balance_paise"] = 700_000
    obs.post_opening_balances(FIRM, "CLI")

    # GL now carries the corrected opening position (500k + 200k delta).
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 700_000
    # Append-only: the original entry still exists and its lines are untouched.
    still = [e for e in db.rows("journal_entries") if e["id"] == first_id]
    assert len(still) == 1
    first_lines_after = [l for l in db.rows("journal_lines") if l["journal_entry_id"] == first_id]
    assert first_lines_after == first_lines_before        # immutable original
    # A second (delta) opening entry was appended; the family reconciles.
    opening = [e for e in db.rows("journal_entries") if e.get("source_type") == obs.OPENING_SOURCE]
    assert len(opening) == 2
    assert obs.opening_balance_status(FIRM, "CLI")["needs_posting"] is False


def test_regeneration_never_deletes_a_posted_entry(monkeypatch):
    # The whole point of the append-only model: regeneration must not attempt to
    # delete/replace the posted opening journal (which the immutability trigger
    # forbids). Deleting is proven absent by counting entries only grows.
    db = _setup(monkeypatch)
    db.seed("customers", {"id": "C1", "firm_id": FIRM, "client_id": "CLI",
                          "is_active": True, "opening_balance_paise": 500_000, "opening_balance_date": "2025-04-01"})
    obs.post_opening_balances(FIRM, "CLI")
    for c in db.rows("customers"):
        if c["id"] == "C1":
            c["opening_balance_paise"] = 800_000
    obs.post_opening_balances(FIRM, "CLI")
    for c in db.rows("customers"):
        if c["id"] == "C1":
            c["opening_balance_paise"] = 300_000
    obs.post_opening_balances(FIRM, "CLI")

    opening = [e for e in db.rows("journal_entries") if e.get("source_type") == obs.OPENING_SOURCE]
    assert len(opening) == 3                                  # append-only: 3 posts, 3 entries
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 300_000   # net reconciles to master
    tb = trial_balance(db, FIRM, "CLI")
    assert tb["total_debit_paise"] == tb["total_credit_paise"]


def test_zeroing_openings_nets_to_zero_append_only(monkeypatch):
    db = _setup(monkeypatch)
    db.seed("customers", {"id": "C1", "firm_id": FIRM, "client_id": "CLI",
                          "is_active": True, "opening_balance_paise": 500_000, "opening_balance_date": "2025-04-01"})
    obs.post_opening_balances(FIRM, "CLI")
    # Opening balance cleared to zero — a delta offsets it; nothing is deleted.
    for c in db.rows("customers"):
        if c["id"] == "C1":
            c["opening_balance_paise"] = 0
    obs.post_opening_balances(FIRM, "CLI")
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 0
    assert obs.opening_balance_status(FIRM, "CLI")["needs_posting"] is False
    tb = trial_balance(db, FIRM, "CLI")
    assert tb["total_debit_paise"] == tb["total_credit_paise"]


def test_bank_opening_uses_mapped_coa_account(monkeypatch):
    db = _setup(monkeypatch)
    bank_coa = db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": "CLI",
                                             "account_name": "HDFC Current A/c", "is_active": True})
    db.seed("bank_accounts", {"firm_id": FIRM, "client_id": "CLI", "is_active": True,
                              "opening_balance_paise": 1_000_000, "opening_balance_date": "2025-04-01", "coa_account_id": bank_coa["id"]})

    res = obs.post_opening_balances(FIRM, "CLI")
    assert res["posted"] is True and res["bank_paise"] == 1_000_000
    assert account_balance(db, bank_coa["id"]) == 1_000_000
    tb = trial_balance(db, FIRM, "CLI")
    assert tb["total_debit_paise"] == tb["total_credit_paise"]


def test_no_openings_posts_nothing(monkeypatch):
    db = _setup(monkeypatch)
    _cust(db, 0)
    res = obs.post_opening_balances(FIRM, "CLI")
    assert res["posted"] is False
    assert not any(e.get("entry_type") == obs.OPENING_ENTRY_TYPE for e in db.rows("journal_entries"))


def test_reconciles_with_customer_balances(monkeypatch):
    # Trial-balance AR control == sum of customer opening balances.
    db = _setup(monkeypatch)
    _cust(db, 125_000)
    _cust(db, 375_000)
    obs.post_opening_balances(FIRM, "CLI")
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 500_000


# ── status (drives the UI "post to ledger" prompt) ───────────────────────────

def test_status_no_openings_does_not_need_posting(monkeypatch):
    _setup(monkeypatch)
    st = obs.opening_balance_status(FIRM, "CLI")
    assert st["needs_posting"] is False


def test_status_flags_unposted_openings(monkeypatch):
    db = _setup(monkeypatch)
    _cust(db, 500_000)
    st = obs.opening_balance_status(FIRM, "CLI")
    assert st["needs_posting"] is True
    assert st["ar_paise"] == 500_000
    assert st["posted_total_paise"] == 0


def test_status_clears_after_posting(monkeypatch):
    db = _setup(monkeypatch)
    _cust(db, 500_000)
    _vendor(db, 200_000)
    obs.post_opening_balances(FIRM, "CLI")
    st = obs.opening_balance_status(FIRM, "CLI")
    assert st["needs_posting"] is False
    assert st["has_opening_journal"] is True


def test_deactivating_customer_does_not_erase_opening_balance(monkeypatch):
    # task #102: _fetch_masters used to filter is_active=True, so deactivating
    # a customer dropped their opening balance from the TARGET while the
    # posted GL (unfiltered) still carried it — the next sync (triggered by
    # ANY unrelated master change) posted a real delta erasing it from Trade
    # Receivables, contradicting "deactivation keeps history intact."
    db = _setup(monkeypatch)
    db.seed("customers", {"id": "C1", "firm_id": FIRM, "client_id": "CLI",
                          "is_active": True, "opening_balance_paise": 500_000, "opening_balance_date": "2025-04-01"})
    db.seed("customers", {"id": "C2", "firm_id": FIRM, "client_id": "CLI",
                          "is_active": True, "opening_balance_paise": 100_000, "opening_balance_date": "2025-04-01"})
    obs.post_opening_balances(FIRM, "CLI")
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 600_000

    # C1 is deactivated (opening_balance_paise is untouched by deactivation).
    for c in db.rows("customers"):
        if c["id"] == "C1":
            c["is_active"] = False

    # An unrelated change to C2 triggers the next sync.
    for c in db.rows("customers"):
        if c["id"] == "C2":
            c["opening_balance_paise"] = 150_000
    obs.post_opening_balances(FIRM, "CLI")

    # C1's opening balance must still be in Trade Receivables — deactivation
    # alone must never move money out of the GL.
    assert account_balance(db, coa_id(db, FIRM, "ar")) == 650_000
    assert obs.opening_balance_status(FIRM, "CLI")["needs_posting"] is False
    tb = trial_balance(db, FIRM, "CLI")
    assert tb["total_debit_paise"] == tb["total_credit_paise"]


def test_status_flags_changed_openings_after_posting(monkeypatch):
    db = _setup(monkeypatch)
    db.seed("customers", {"id": "C1", "firm_id": FIRM, "client_id": "CLI",
                          "is_active": True, "opening_balance_paise": 500_000, "opening_balance_date": "2025-04-01"})
    obs.post_opening_balances(FIRM, "CLI")
    assert obs.opening_balance_status(FIRM, "CLI")["needs_posting"] is False
    # CA raises the opening balance — GL is now stale until re-posted.
    for c in db.rows("customers"):
        if c["id"] == "C1":
            c["opening_balance_paise"] = 800_000
    assert obs.opening_balance_status(FIRM, "CLI")["needs_posting"] is True
