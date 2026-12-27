"""The database takes an item of every kind the Tally importer reads (migration 938; POST-C-153, POST-C-157).

The list of kinds is a CHECK on the items table and the importer's own list is in Python: a kind added to one and not the other is refused at the
moment the CA uploads, so the two are compared here on a migration-built database, and one row of each is really inserted."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid

import pytest

from domain.tally import migration_service as svc

pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None,
                                reason="real-Postgres harness requires HARNESS_PG + psql")
KINDS = svc.WRITTEN_ITEM_TYPES | {"ledger", "journal", "opening_balance"}


def _psql(pg_template, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", f"{os.environ['HARNESS_PG'].strip()} dbname={pg_template.name}", "-v", "ON_ERROR_STOP=1", "-X", "-qtA", "-c", sql],
                          capture_output=True, text=True)


def _insert(kind: str) -> str:
    firm, job, user = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    return (f"BEGIN; INSERT INTO firms (id, name, email) VALUES ('{firm}', 'F', '{firm}@t.in');"
            f"INSERT INTO users (id, firm_id, email, full_name, role) VALUES ('{user}', '{firm}', '{user}@t.in', 'U', 'Partner');"
            f"INSERT INTO tally_migration_jobs (id, firm_id, name, source_file_name, target_financial_year, created_by) VALUES ('{job}', '{firm}', 'n', 'f.xml', '2025-26', '{user}');"
            f"INSERT INTO tally_migration_items (job_id, firm_id, item_type, tally_id, tally_data, status) VALUES ('{job}', '{firm}', '{kind}', 't', '{{}}', 'validated');"
            "ROLLBACK;")


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_an_item_of_this_kind_is_taken(pg_template, kind):
    done = _psql(pg_template, _insert(kind))
    assert done.returncode == 0, done.stderr


def test_a_kind_nobody_named_is_refused(pg_template):
    done = _psql(pg_template, _insert("cost_centre"))
    assert done.returncode != 0 and "tally_migration_items_item_type_check" in done.stderr


def test_the_databases_list_holds_nothing_the_importer_does_not_know(pg_template):
    held = _psql(pg_template, "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname='tally_migration_items_item_type_check'").stdout
    assert set(re.findall(r"'(\w+)'::text", held)) == KINDS | {"master"}, "'master' was in the first list and no reader makes one"
