"""The schema-checked test double takes its columns from production's schema snapshot and the migrations after it (POST-A-040).

WHAT WAS WRONG
    `tests/_schema_checked_db.REAL_COLUMNS` was typed by hand for eleven tables. It lagged the real schema in both directions:
    it was missing real columns (eleven on `users` alone), so a legitimate query would have been refused, and it carried
    `users.phone`, which production does not have and no migration creates, so a query naming it would have passed here and
    failed with 42703 in production. That second direction is the one the double exists to prevent.

WHAT IS HELD
    * the phantom the hand list carried is refused;
    * every table of the snapshot is known to the double unless a newer migration drops it;
    * `real_columns` applies a newer migration's CREATE TABLE, ADD COLUMN, RENAME COLUMN, DROP COLUMN and DROP TABLE in order,
      and ignores a migration the snapshot already includes (a worked example in a scratch directory).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _schema_checked_db import REAL_COLUMNS, PhantomColumn, SchemaCheckedDB, real_columns  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_the_column_the_hand_kept_list_invented_is_refused():
    db = SchemaCheckedDB({"users": []})
    with pytest.raises(PhantomColumn):
        db.table("users").select("id, phone").execute()
    db.table("users").select("id, full_name, email").execute()


def test_every_table_of_the_snapshot_is_known_unless_a_newer_migration_drops_it():
    meta = sorted(FIXTURES.glob("production_schema_*.meta.json"))[-1]
    snapshot = json.loads(meta.with_name(meta.name.replace(".meta.json", ".json")).read_text(encoding="utf-8"))
    missing = sorted(t for t in snapshot if t.lower() not in REAL_COLUMNS)
    since = json.loads(meta.read_text(encoding="utf-8"))["applied_through_migration"]
    newer = [f for f in (FIXTURES.parents[1] / "migrations").glob("[0-9]*_*.sql") if int(f.name.split("_")[0]) > since and not f.name.endswith("_rollback.sql")]
    dropped = {t.lower() for f in newer for t in re.findall(r"^\s*DROP TABLE (?:IF EXISTS )?(?:public\.)?(\w+)", f.read_text(encoding="utf-8"), re.M | re.I)}
    assert not set(missing) - dropped, f"snapshot tables the double does not know, and no newer migration drops: {sorted(set(missing) - dropped)}"
    assert len(REAL_COLUMNS) >= 300
    assert {"id", "firm_id", "client_id", "entry_date"} <= REAL_COLUMNS["journal_entries"]


def test_a_newer_migration_creates_adds_renames_and_drops_in_order(tmp_path):
    fixtures, migrations = tmp_path / "fixtures", tmp_path / "migrations"
    fixtures.mkdir()
    migrations.mkdir()
    (fixtures / "production_schema_2026-01-01.json").write_text(json.dumps({
        "customers": {"id": {}, "firm_id": {}, "name": {}, "old_code": {}},
        "scratch": {"id": {}},
    }), encoding="utf-8")
    (fixtures / "production_schema_2026-01-01.meta.json").write_text(json.dumps({"applied_through_migration": 2}),
                                                                      encoding="utf-8")
    (migrations / "002_already_in_the_snapshot.sql").write_text(
        "ALTER TABLE customers ADD COLUMN IF NOT EXISTS never_seen text;", encoding="utf-8")
    (migrations / "003_newer.sql").write_text("""
        -- a comment naming ADD COLUMN ghost is not a column
        CREATE TABLE IF NOT EXISTS public.ledgers (
            id uuid PRIMARY KEY,
            firm_id uuid NOT NULL REFERENCES firms(id),
            amount_paise bigint CHECK (amount_paise >= 0),
            CONSTRAINT ledgers_firm_fk FOREIGN KEY (firm_id) REFERENCES firms(id),
            UNIQUE (firm_id, id)
        );
        ALTER TABLE customers ADD COLUMN gstin text, ADD COLUMN IF NOT EXISTS state_code text;
        ALTER TABLE customers RENAME COLUMN old_code TO code;
        ALTER TABLE customers DROP COLUMN IF EXISTS name;
        DROP TABLE IF EXISTS scratch CASCADE;
    """, encoding="utf-8")
    (migrations / "003_newer_rollback.sql").write_text("ALTER TABLE customers ADD COLUMN rolled_back text;",
                                                       encoding="utf-8")
    cols = real_columns(fixtures, migrations)
    assert cols["ledgers"] == {"id", "firm_id", "amount_paise"}
    assert cols["customers"] == {"id", "firm_id", "code", "gstin", "state_code"}
    assert "scratch" not in cols
