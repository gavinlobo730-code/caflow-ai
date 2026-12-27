"""Every table whose key names a customer or a supplier is asked before a Tally import is undone, or is on a list that says why not (POST-A-942).

The catalogue of a migration-built database is the authority, so a table added later is either asked for or named here with a reason."""
from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from services.party_dependencies import ALSO_NAMES_A_CUSTOMER, ALSO_NAMES_A_SUPPLIER, CUSTOMER_TABLES, SUPPLIER_TABLES
from tests.test_the_party_delete_guard_names_every_table_that_cascades_from_a_party_pg import CUSTOMER_NOT_YET_GUARDED

pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None,
                                reason="real-Postgres harness requires HARNESS_PG + psql")

#: Not asked: each is working data or a figure worked out again, for the reason beside it in the permanent delete's own list.
NOT_ASKED = {"client_firm_customer_links", "customer_statement_deliveries", "late_interest_charges"}


def _naming(pg_template, party: str) -> set[str]:
    done = subprocess.run(["psql", f"{os.environ['HARNESS_PG'].strip()} dbname={pg_template.name}", "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c",
                           f"SELECT DISTINCT conrelid::regclass::text FROM pg_constraint WHERE contype='f' AND confrelid='public.{party}'::regclass"],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return {line.removeprefix("public.") for line in done.stdout.split() if line}


@pytest.mark.parametrize("party,asked", [
    ("customers", CUSTOMER_TABLES + ALSO_NAMES_A_CUSTOMER), ("vendors", SUPPLIER_TABLES + ALSO_NAMES_A_SUPPLIER)])
def test_every_table_that_names_a_party_is_asked(pg_template, party, asked):
    naming = _naming(pg_template, party)
    assert len(naming) > 8, "the catalogue read found too little to mean anything"
    assert not naming - {table for _label, table, _date in asked} - NOT_ASKED
    assert NOT_ASKED <= set(CUSTOMER_NOT_YET_GUARDED), "a reason is written there for each"
