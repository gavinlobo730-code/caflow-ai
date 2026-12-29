"""Every table whose key names a customer or a supplier is asked before a Tally import is undone, or is on a list that says why not (POST-A-942).

The catalogue of a migration-built database is the authority, so a table added later is either asked for or named here with a reason."""
from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from services.party_dependencies import (
    ALSO_NAMES_A_CUSTOMER, ALSO_NAMES_A_SUPPLIER, CUSTOMER_SOFT_DELETED, CUSTOMER_TABLES, NAMES_NO_FIRM, SUPPLIER_SOFT_DELETED, SUPPLIER_TABLES,
)
from tests.test_the_party_delete_guard_names_every_table_that_cascades_from_a_party_pg import CUSTOMER_NOT_YET_GUARDED

pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None,
                                reason="real-Postgres harness requires HARNESS_PG + psql")

#: Not asked: each is working data or a figure worked out again, for the reason beside it in the permanent delete's own list.
NOT_ASKED = {"client_firm_customer_links", "customer_statement_deliveries", "late_interest_charges"}


def _ask(pg_template, sql: str) -> set[str]:
    done = subprocess.run(["psql", f"{os.environ['HARNESS_PG'].strip()} dbname={pg_template.name}", "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return {line.removeprefix("public.") for line in done.stdout.split() if line}


def _naming(pg_template, party: str) -> set[str]:
    return _ask(pg_template, f"SELECT DISTINCT conrelid::regclass::text FROM pg_constraint WHERE contype='f' AND confrelid='public.{party}'::regclass")


@pytest.mark.parametrize("column,asked,soft_deleted", [
    ("customer_id", CUSTOMER_TABLES + ALSO_NAMES_A_CUSTOMER, CUSTOMER_SOFT_DELETED),
    ("vendor_id", SUPPLIER_TABLES + ALSO_NAMES_A_SUPPLIER, SUPPLIER_SOFT_DELETED)])
def test_every_column_the_question_names_is_in_the_schema(pg_template, column, asked, soft_deleted):
    """The query is built from the list, so no reader of the source can check it: the schema is asked for each table's columns here."""
    held = _ask(pg_template, "SELECT table_name || '.' || column_name FROM information_schema.columns WHERE table_schema='public'")
    wanted = {f"{t}.{c}" for _label, t, _date in asked for c in ("id", *(() if t in NAMES_NO_FIRM else ("firm_id",)), column)} | {f"{t}.deleted_at" for t in soft_deleted}
    assert not wanted - held


@pytest.mark.parametrize("party,asked", [
    ("customers", CUSTOMER_TABLES + ALSO_NAMES_A_CUSTOMER), ("vendors", SUPPLIER_TABLES + ALSO_NAMES_A_SUPPLIER)])
def test_every_table_that_names_a_party_is_asked(pg_template, party, asked):
    naming = _naming(pg_template, party)
    assert len(naming) > 8, "the catalogue read found too little to mean anything"
    assert not naming - {table for _label, table, _date in asked} - NOT_ASKED
    assert NOT_ASKED <= set(CUSTOMER_NOT_YET_GUARDED), "a reason is written there for each"
