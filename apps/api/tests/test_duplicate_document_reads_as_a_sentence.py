"""
A repeated document number reaches the CA as a sentence, not an index name.

These indexes already existed — two tabs recording the same invoice twice was
already impossible. What did not work was the SENTENCE. Postgres answers a
unique violation by naming the index, so the CA whose second tab lost the race
was told

    This record already exists. duplicate key value violates unique constraint
    "ux_sales_invoice_no_per_client"

which is complete, correct, and reads as a crash. The guard is only useful if
the refusal says what to do about it.
"""
from __future__ import annotations

import pytest

from core.exceptions import duplicate_document, unhandled_failure


class _PgError(Exception):
    """The shape supabase-py raises: one dict arg carrying code and message."""
    def __init__(self, code: str, message: str):
        super().__init__({"code": code, "message": message})


def _dup(index: str) -> _PgError:
    return _PgError("23505", f'duplicate key value violates unique constraint "{index}"')


@pytest.mark.parametrize("index, must_say", [
    ("client_sales_invoices_firm_client_invoice_no_live_key", "invoice"),
    ("uq_purchase_bills_vendor_invoice", "vendor"),
    ("receipts_firm_client_receipt_no_key", "receipt"),
    ("credit_notes_firm_client_credit_note_no_key", "credit note"),
    ("sales_debit_notes_firm_id_debit_note_no_key", "debit note"),
    ("purchase_payments_firm_payment_no_key", "payment"),
    ("debit_notes_firm_client_debit_note_no_key", "debit note"),
    ("uq_client_sales_invoices_recurring", "recurring"),
    ("bank_accounts_client_id_account_no_key", "bank account"),
    ("chart_of_accounts_firm_id_client_id_account_code_key", "code"),
    ("chart_of_accounts_client_name_unique", "name"),
    ("chart_of_accounts_shared_code_unique", "code"),
    ("chart_of_accounts_shared_name_unique", "name"),
    ("chart_of_accounts_own_and_shared_code_unique", "code"),
    ("chart_of_accounts_own_and_shared_name_unique", "name"),
])
def test_each_index_has_its_own_sentence(index, must_say):
    said = duplicate_document(_dup(index))
    assert said and must_say in said.lower()
    assert index not in said and "constraint" not in said, \
        "the index name must not reach the CA"


def test_the_invoice_message_says_what_to_do_about_it():
    """"Already exists" alone leaves a CA staring at the form. The index is partial on
    deleted_at, so delete-and-re-enter is the way out and the sentence says so."""
    said = duplicate_document(_dup("client_sales_invoices_firm_client_invoice_no_live_key"))
    assert "different number" in said and "delete" in said.lower()


def test_it_is_a_409_and_not_a_500():
    """A duplicate is the caller asking for something the database refuses, not
    a server fault, and 500 would invite a retry that cannot succeed."""
    status, text = unhandled_failure(_dup("receipts_firm_client_receipt_no_key"))
    assert status == 409
    assert "receipt" in text.lower()


def test_an_unrelated_unique_violation_keeps_the_generic_sentence():
    """Only the listed indexes have one unambiguous meaning. Anything else gets
    the generic wording rather than a guess."""
    assert duplicate_document(_dup("ux_something_else")) is None
    status, text = unhandled_failure(_dup("ux_something_else"))
    assert status == 409 and "already exists" in text.lower()


def test_a_failure_that_is_not_a_duplicate_says_nothing_here():
    assert duplicate_document(_PgError("23503", "violates foreign key")) is None
    assert duplicate_document(ValueError("nothing to do with the database")) is None


# ── a ledger refused by the chart of accounts (PRE-A-001, POST-B-337) ────────
#
# Creating a ledger from inside a voucher with a code another ledger held showed
# the CA "Could not create the account: duplicate key value violates unique
# constraint chart_of_accounts_firm_id_client_id_account_code_key", because no
# chart_of_accounts index was in the table. Since migration 819 a code and a name
# are unique within what one client sees: its own accounts, the firm-level
# accounts every client shares, and never one of each with the same code or name.
# Each of the six rules has its own sentence, and none blames another client.

import json
import re
from pathlib import Path

from fastapi import HTTPException

from core.exceptions import document_failure_detail

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
OWN = ("chart_of_accounts_firm_id_client_id_account_code_key", "chart_of_accounts_client_name_unique")
SHARED = ("chart_of_accounts_shared_code_unique", "chart_of_accounts_shared_name_unique")
CROSS = ("chart_of_accounts_own_and_shared_code_unique", "chart_of_accounts_own_and_shared_name_unique")
CHART_INDEXES = OWN + SHARED + CROSS
DROPPED_BY_819 = {"chart_of_accounts_firm_code_unique", "chart_of_accounts_firm_name_unique"}


def test_every_name_here_is_one_a_migration_gives_the_database():
    """A sentence keyed on a name nothing creates is a sentence that is never said."""
    m819 = next(MIGRATIONS.glob("819_*[!k].sql")).read_text()
    for name in OWN[1:] + SHARED:
        assert re.search(rf"CREATE UNIQUE INDEX IF NOT EXISTS {name}\b", m819), name
    for name in CROSS:
        assert f"CONSTRAINT = '{name}'" in m819 and f'"{name}"' in m819, name
    # migration 003's key: UNIQUE (firm_id, client_id, account_code), named by Postgres
    assert "UNIQUE (firm_id, client_id, account_code)" in (MIGRATIONS / "003_phase3a_foundation.sql").read_text()
    for name in DROPPED_BY_819:
        assert f"DROP CONSTRAINT IF EXISTS {name}" in m819, name


def test_the_snapshot_shows_819_applied_in_production():
    """Read off the production snapshot. Until 17-12-2026 it predated 819 and held the firm-wide keys 819 drops beside the
    per-client key it keeps; refreshed to 842 that day (POST-A-379), it shows production after 819: the firm-wide keys are gone and
    the per-client key is the one unique key left on the chart."""
    guards = json.loads(
        (Path(__file__).parent / "fixtures" / "production_guards_2026-09-03.json").read_text())
    unique = {k.split(".", 1)[1] for k, v in guards["constraint"].items()
              if k.startswith("chart_of_accounts.") and v.get("detail") == "u"}
    assert not unique & DROPPED_BY_819, unique
    assert OWN[0] in unique, unique


def test_every_rule_on_the_chart_has_a_sentence_and_they_are_told_apart():
    said = {name: duplicate_document(_dup(name)) for name in CHART_INDEXES}
    assert all(said.values()), said
    assert len(set(said.values())) == 6, "each rule says which accounts hold the value"
    for name in OWN:
        assert said[name].startswith("This client already has an account"), said[name]
    for name in SHARED:
        assert said[name].startswith("A firm-level account, which every client shares"), said[name]
    for name in CROSS:
        assert "cannot share" in said[name] and "a client sees both" in said[name], said[name]


def test_no_sentence_blames_another_client_or_the_whole_firm():
    """Another client's own ledger no longer stands in the way (POST-B-337), so a sentence
    sending the CA to look there would send them to the wrong chart."""
    for name in CHART_INDEXES:
        said = duplicate_document(_dup(name))
        assert "whole firm" not in said and "another client" not in said, said


def test_the_account_door_shows_the_sentence_and_not_the_index():
    for index in CHART_INDEXES:
        said = document_failure_detail(_dup(index), action="create the account")
        assert said == duplicate_document(_dup(index))
        assert "Could not create the account" not in said
        assert index not in said and "duplicate key" not in said


def test_creating_an_account_over_a_taken_code_answers_422_with_the_sentence(monkeypatch):
    """The route, not just the table: POST /api/accounting/accounts."""
    from models.accounting import AccountIn
    from routers import accounting

    class _Query:
        def insert(self, *_a, **_k):
            return self

        def execute(self):
            raise _dup("chart_of_accounts_firm_id_client_id_account_code_key")

    class _Db:
        def table(self, name):
            assert name == "chart_of_accounts"
            return _Query()

    monkeypatch.setattr(accounting, "_prod_db", lambda: _Db())
    monkeypatch.setattr(accounting, "assert_client_access", lambda *_a, **_k: None)
    with pytest.raises(HTTPException) as caught:
        accounting.create_account(
            AccountIn(name="Office Rent", code="5100", account_type="Expense"),
            client_id="c-1", current_user={"firm_id": "f-1", "role": "Partner"})
    assert caught.value.status_code == 422
    assert caught.value.detail == duplicate_document(_dup("chart_of_accounts_firm_id_client_id_account_code_key"))
    assert "duplicate key" not in caught.value.detail


def test_the_ledger_dialog_promises_the_scope_the_database_holds():
    """The hint under the Code box is held from THIS side because the scope is the database's fact, and a guard written in
    apps/web would assert the dialog against a copy of itself. Since migration 819 the scope is this client's own accounts and
    the firm-level ones; it once said the whole firm, and before that "within this client's chart" alone."""
    source = (Path(__file__).resolve().parents[2] / "web" / "components" / "journal"
              / "QuickAddLedger.tsx").read_text()
    hint = re.search(r'label="Code"[^>]*\bhint="([^"]+)"', source)
    assert hint, "the Code field no longer carries a hint"
    text = hint.group(1).lower()
    assert "this client" in text and "firm-level" in text and "whole chart" not in text, hint.group(1)
