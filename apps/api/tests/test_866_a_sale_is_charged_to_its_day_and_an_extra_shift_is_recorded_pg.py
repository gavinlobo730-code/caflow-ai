"""Migration 866 on real PostgreSQL (POST-A-113, POST-A-597).

WHAT IS PROVEN HERE
    * `record_fixed_asset_shift_days` writes, replaces and takes away one month's days, and refuses in words, with the code the API answers by,
      what cannot be recorded, leaving nothing behind;
    * the asset's register version moves with every change of the days or of the class, so a posting that read the days before misses, and not
      with a change of a name;
    * no signed-in session reads or writes the days or calls the function, and the policies behind that closed grant are all there;
    * the choice about the day of a sale is held only beside a sale;
    * the migration runs twice, its rollback takes everything away and leaves 635's version trigger as it was, and it then applies again.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import subprocess

import pytest

from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, ASSET_A, ASSET_B, ASSET_FOREIGN, ASSET_INT, CLIENT_A, CLIENT_B, FIRM, FOREIGN, INTERNAL, OTHER_FIRM, PEOPLE, _as, _ok, _psql, _refused_as,
    _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/866_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/866_*_rollback.sql"))
T = "public.fixed_asset_shift_days"
FN = "public.record_fixed_asset_shift_days(uuid, uuid, uuid, date, integer, integer, uuid)"


@pytest.fixture()
def held(dsn):  # noqa: F811
    _ok(dsn, f"UPDATE fixed_assets SET extra_shift_class = 'general', depreciation_posted_through = '2025-05-31' WHERE id IN ('{ASSET_A}', '{ASSET_B}');")
    return dsn


def _record(dsn, month, double=0, triple=0, *, asset=ASSET_A, client=CLIENT_A, firm=FIRM, by="partner"):  # noqa: F811
    return _psql(dsn, f"SELECT public.record_fixed_asset_shift_days('{firm}', '{client}', '{asset}', '{month}', {double}, {triple}, '{PEOPLE[by][0]}');")


def _state(dsn, *call) -> str:  # noqa: F811
    r = _psql(dsn, f"DO $$ BEGIN PERFORM public.record_fixed_asset_shift_days('{FIRM}', {', '.join(call)}, '{PEOPLE['partner'][0]}'); "
                   f"RAISE NOTICE 'state=none'; EXCEPTION WHEN OTHERS THEN RAISE NOTICE 'state=%', SQLSTATE; END $$;")
    return r.stderr.split("state=")[-1].strip()


def _days(dsn) -> str:  # noqa: F811
    return _val(dsn, f"SELECT coalesce(string_agg(to_char(month_start, 'YYYY-MM') || ':' || double_days || '/' || triple_days, ' ' ORDER BY month_start), '') FROM {T}")


def _version(dsn, asset=ASSET_A) -> int:  # noqa: F811
    return int(_val(dsn, f"SELECT register_version FROM fixed_assets WHERE id = '{asset}'"))


def test_days_are_written_replaced_and_taken_away_and_each_moves_the_registers_version(held):
    seen = [_version(held)]
    for month, double, triple, holds in (("2025-06-01", 10, 0, "2025-06:10/0"), ("2025-07-01", 0, 31, "2025-06:10/0 2025-07:0/31"),
                                         ("2025-06-01", 4, 2, "2025-06:4/2 2025-07:0/31"), ("2025-07-01", 0, 0, "2025-06:4/2")):
        r = _record(held, month, double, triple)
        assert r.returncode == 0, r.stderr
        assert _days(held) == holds
        seen.append(_version(held))
    assert seen == sorted(set(seen)), "every change of the days moves the version"
    _ok(held, f"UPDATE fixed_assets SET asset_name = 'Lathe 2' WHERE id = '{ASSET_A}';")
    assert _version(held) == seen[-1], "a name does not"
    _ok(held, f"UPDATE fixed_assets SET extra_shift_class = NULL WHERE id = '{ASSET_A}';")
    assert _version(held) == seen[-1] + 1, "the class does"


@pytest.mark.parametrize("why, prepare, call, says", [
    ("another client's asset", "", dict(month="2025-06-01", double=1, asset=ASSET_B), "Asset not found"),
    ("a month already charged", "", dict(month="2025-05-01", double=1), "Depreciation for May 2025 is already posted"),
    ("not the first of a month", "", dict(month="2025-06-02", double=1), "Choose the month"),
    ("a month not begun", "", dict(month="2099-01-01", double=1), "has not begun"),
    ("more days than the month", "", dict(month="2025-06-01", double=20, triple=11), "That is 31 days, and the asset was held for 30 in June 2025"),
    ("a negative", "", dict(month="2025-06-01", double=-1), "cannot be negative"),
    ("no class", "extra_shift_class = NULL", dict(month="2025-06-01", double=1), "Say which class of Schedule II"),
    ("sold", "is_disposed = true", dict(month="2025-06-01", double=1), "has been disposed of"),
    ("deleted", "deleted_at = now()", dict(month="2025-06-01", double=1), "Asset not found"),
    ("before the purchase", "purchase_date = '2025-08-10', depreciation_posted_through = NULL", dict(month="2025-07-01", double=1), "was bought on 10 Aug 2025"),
    ("more days than were held", "purchase_date = '2025-08-10', depreciation_posted_through = NULL", dict(month="2025-08-01", double=23), "held for 22 in August 2025"),
])
def test_what_cannot_be_recorded_is_refused_and_nothing_is_left(held, why, prepare, call, says):
    if prepare:
        _ok(held, f"UPDATE fixed_assets SET {prepare} WHERE id = '{ASSET_A}';")
    before = _version(held)
    r = _record(held, **call)
    assert r.returncode != 0 and says in r.stderr, (why, r.stderr)
    assert _days(held) == "" and _version(held) == before


def test_each_refusal_carries_the_code_the_api_answers_by(held):
    assert _state(held, f"'{CLIENT_A}'", f"'{ASSET_B}'", "'2025-06-01'", "1", "0") == "P0002"
    assert _state(held, f"'{CLIENT_A}'", f"'{ASSET_A}'", "'2025-05-01'", "1", "0") == "55000"
    assert _state(held, f"'{CLIENT_A}'", f"'{ASSET_A}'", "'2025-06-01'", "40", "0") == "23514"


def test_no_signed_in_session_reads_or_writes_the_days_or_calls_the_function(held):
    _ok(held, f"UPDATE fixed_assets SET extra_shift_class = 'general' WHERE id IN ('{ASSET_INT}', '{ASSET_FOREIGN}');")
    for asset, client, firm, by, days in ((ASSET_A, CLIENT_A, FIRM, "partner", 1), (ASSET_B, CLIENT_B, FIRM, "partner", 2),
                                          (ASSET_INT, INTERNAL, FIRM, "partner", 3), (ASSET_FOREIGN, FOREIGN, OTHER_FIRM, "other_firm", 4)):
        r = _record(held, "2025-06-01", days, asset=asset, client=client, firm=firm, by=by)
        assert r.returncode == 0, r.stderr
    for who in ("partner", "manager_a", "manager_internal", "manager_none", "other_firm", "stranger"):
        assert _refused_as(held, who, f"SELECT double_days FROM {T};"), who
    for who in ("partner", "manager_a"):
        assert _refused_as(held, who, f"UPDATE {T} SET double_days = 9;") and _refused_as(held, who, f"DELETE FROM {T};")
        assert _refused_as(held, who, f"INSERT INTO {T} (firm_id, client_id, asset_id, month_start, double_days) "
                                      f"VALUES ('{FIRM}', '{CLIENT_A}', '{ASSET_A}', '2025-07-01', 1);")
        assert _refused_as(held, who, f"SELECT public.record_fixed_asset_shift_days('{FIRM}', '{CLIENT_A}', '{ASSET_A}', '2025-07-01', 1, 0, NULL);")
    assert _val(held, f"SELECT has_function_privilege('service_role', '{FN}', 'EXECUTE')") == "t"
    assert _val(held, f"SELECT prosecdef FROM pg_proc WHERE oid = '{FN}'::regprocedure") == "f"


def test_a_row_naming_another_firms_client_or_author_is_refused(held):
    for client, author in ((FOREIGN, PEOPLE["partner"][0]), (CLIENT_A, PEOPLE["other_firm"][0])):
        r = _psql(held, f"INSERT INTO {T} (firm_id, client_id, asset_id, month_start, double_days, created_by) "
                        f"VALUES ('{FIRM}', '{client}', '{ASSET_A}', '2025-06-01', 1, '{author}');")
        assert r.returncode != 0 and "another firm" in r.stderr, r.stderr


def test_the_choice_about_the_day_of_a_sale_is_held_only_beside_a_sale(held):
    assert _psql(held, f"UPDATE fixed_assets SET disposal_day_counted = true WHERE id = '{ASSET_A}';").returncode != 0
    _ok(held, f"UPDATE fixed_assets SET disposal_day_counted = false, is_disposed = true, disposal_date = '2025-06-12' WHERE id = '{ASSET_A}';")
    assert _psql(held, f"UPDATE fixed_assets SET is_disposed = false WHERE id = '{ASSET_A}';").returncode != 0
    _ok(held, f"UPDATE fixed_assets SET is_disposed = false, disposal_day_counted = NULL WHERE id = '{ASSET_A}';")
    assert _psql(held, f"UPDATE fixed_assets SET extra_shift_class = 'Not a key' WHERE id = '{ASSET_A}';").returncode != 0


def test_the_migration_runs_twice_and_its_rollback_leaves_the_trigger_635_made(held):
    body = "SELECT prosrc FROM pg_proc WHERE proname = 'fixed_assets_bump_register_version'"
    assert _record(held, "2025-06-01", 3).returncode == 0
    _ok(held, f"GRANT EXECUTE ON FUNCTION {FN} TO authenticated; GRANT INSERT ON {T} TO authenticated;")
    _run(held, MIGRATION)
    assert _val(held, f"SELECT has_function_privilege('authenticated', '{FN}', 'EXECUTE')") == "f"
    assert _days(held) == "2025-06:3/0"
    _run(held, ROLLBACK)
    _run(held, ROLLBACK)
    first = (API_ROOT / "migrations/635_a_register_write_names_the_version_it_read.sql").read_text(encoding="utf-8")
    assert _val(held, body) == first.split("AS $fn$")[1].split("$fn$;")[0].strip()
    assert _val(held, f"SELECT to_regclass('{T}') IS NULL") == "t"
    assert _val(held, "SELECT count(*) FROM information_schema.columns WHERE table_name = 'fixed_assets' AND column_name IN "
                      "('disposal_day_counted', 'extra_shift_class', 'shift_days_changed_at')") == "0"
    before = _version(held)
    _ok(held, f"UPDATE fixed_assets SET depreciation_posted_through = '2025-06-30' WHERE id = '{ASSET_A}';")
    assert _version(held) == before + 1
    _run(held, MIGRATION)
    _ok(held, f"UPDATE fixed_assets SET extra_shift_class = 'general' WHERE id = '{ASSET_A}';")
    assert _record(held, "2025-07-01", 1).returncode == 0


def test_the_table_and_the_function_are_the_only_two_doors(held):
    out = subprocess.run(["psql", held, "-X", "-tA", "-c", f"SELECT relrowsecurity FROM pg_class WHERE oid = '{T}'::regclass"], capture_output=True, text=True)
    assert out.stdout.strip() == "t"
    # The assignment scope, the practice's own records and the three of a read-only member (797): the second lock behind the closed grant.
    assert _val(held, f"SELECT string_agg(polname, ' ' ORDER BY polname) FROM pg_policy WHERE polrelid = '{T}'::regclass AND NOT polpermissive") == (
        "fixed_asset_shift_days_assignment_scope fixed_asset_shift_days_internal_partner_only fixed_asset_shift_days_ro_delete "
        "fixed_asset_shift_days_ro_insert fixed_asset_shift_days_ro_update")
    for right in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _val(held, f"SELECT has_table_privilege('authenticated', '{T}', '{right}')") == "f", right
