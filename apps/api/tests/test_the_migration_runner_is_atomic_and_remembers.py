"""A migration applies whole or not at all, and a failure the runner remembers keeps the pipeline red (ops-16).

THE TWO DEFECTS
    1. `apply_migrations` ran psql with ON_ERROR_STOP but not --single-transaction,
       so a file that failed on its third statement had already COMMITTED the first
       two. The runner's own docstring records this for migration 055. On the live
       database that is a half-applied change that stays, because a failure is
       remembered and not retried.
    2. `RunReport.ok` was `not failed`. A failure remembered from an earlier run is
       reported in `skipped_failed_before`, which `ok` ignored, so after one red run
       the NEXT push skipped the broken file, applied the rest and exited 0 -- the
       change still unapplied in production and the pipeline green.

WHAT THIS PINS, WITHOUT A DATABASE
    The runner is driven against tests/_fake_psql.py, which records how psql was
    CALLED and models what a real one does about a transaction. The real-Postgres
    half -- that the server really rolls the file back -- is
    tests/test_a_migration_is_atomic_pg.py and runs where HARNESS_PG is set.

    And the scanner that decides whether a file may be wrapped is checked against
    every real migration, with an independent line-start regular expression as the
    cross-check, because a lexer that is wrong in the lenient direction wraps a
    file that carries its own COMMIT and ends the transaction early.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

from tests import _fake_psql
from core.migration_files import in_order

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
MIGRATIONS = API_ROOT / "migrations"


def _load():
    spec = importlib.util.spec_from_file_location("apply_migrations_under_test", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["apply_migrations_under_test"] = mod        # @dataclass resolves its module by name
    spec.loader.exec_module(mod)
    return mod


am = _load()


# ── the scanner ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("sql", [
    "CREATE TABLE a (id int);\nINSERT INTO a VALUES (1);\n",
    # A plpgsql body is full of BEGIN ... END; and none of it is transaction control.
    "CREATE FUNCTION f() RETURNS void LANGUAGE plpgsql AS $$\nBEGIN\n  PERFORM 1;\nEND;\n$$;\n",
    "CREATE FUNCTION f() RETURNS void LANGUAGE plpgsql AS $body$ BEGIN COMMIT; END; $body$;",
    "DO $$ BEGIN PERFORM 1; END $$;",
    # The words inside a string, an identifier or a comment are not statements.
    "INSERT INTO log(msg) VALUES ('BEGIN; COMMIT;');",
    "INSERT INTO log(msg) VALUES (E'it''s \\'; COMMIT; --');",
    'CREATE TABLE "begin;commit;" (id int);',
    "-- BEGIN;\n-- COMMIT;\nCREATE TABLE a (id int);",
    "/* BEGIN; /* nested COMMIT; */ still a comment COMMIT; */\nCREATE TABLE a (id int);",
    # The word is a prefix of something else.
    "CREATE TABLE ended (id int);\nSELECT 1 AS beginning;",
    "COMMENT ON TABLE a IS 'COMMIT;';",
])
def test_a_plain_file_is_wrapped(sql):
    plan = am.transaction_plan(sql)
    assert plan.wrap, plan.reason


@pytest.mark.parametrize("sql, why", [
    ("BEGIN;\nCREATE TABLE a (id int);\nCOMMIT;\n", "own transaction"),
    ("begin;\nCREATE TABLE a (id int);\ncommit;\n", "own transaction"),
    ("BEGIN TRANSACTION;\nCREATE TABLE a (id int);\nEND;\n", "own transaction"),
    ("START TRANSACTION;\nCREATE TABLE a (id int);\nCOMMIT;\n", "own transaction"),
    ("CREATE TABLE a (id int);\nCOMMIT;\n", "own transaction"),
    ("CREATE TABLE a (id int);\nROLLBACK;\n", "own transaction"),
    ("CREATE TABLE a (id int);\nCREATE INDEX CONCURRENTLY a_i ON a (id);\n", "CONCURRENTLY"),
    ("DROP INDEX CONCURRENTLY IF EXISTS a_i;\n", "CONCURRENTLY"),
    ("VACUUM a;\n", "refuses inside a transaction"),
    ("ALTER TYPE mood ADD VALUE 'ok';\n", "ADD VALUE"),
    ("CREATE FUNCTION f() RETURNS int LANGUAGE sql BEGIN ATOMIC SELECT 1; END;\n", "BEGIN ATOMIC"),
    ("-- migration: no-transaction - a DO block commits in batches\nDO $$ BEGIN PERFORM 1; END $$;\n",
     "no-transaction"),
])
def test_a_file_that_cannot_or_should_not_be_wrapped_says_why(sql, why):
    plan = am.transaction_plan(sql)
    assert not plan.wrap
    assert why in plan.reason, plan.reason


def test_a_marker_in_a_comment_is_the_opt_out_and_nothing_else_is():
    sql = "-- migration: no-transaction\nCREATE TABLE a (id int);\n"
    assert not am.transaction_plan(sql).wrap
    # a mention that is not the marker line
    assert am.transaction_plan("-- we do not use a no-transaction marker here\nSELECT 1;").wrap


def test_the_words_inside_a_dollar_quote_do_not_hide_a_real_statement_after_it():
    sql = "CREATE FUNCTION f() RETURNS void LANGUAGE plpgsql AS $$ BEGIN NULL; END; $$;\nCOMMIT;\n"
    assert not am.transaction_plan(sql).wrap


def test_a_positional_parameter_is_not_a_dollar_quote():
    sql = "PREPARE p AS SELECT $1, $2;\nCOMMIT;\n"
    assert not am.transaction_plan(sql).wrap


# ── the scanner against every real migration ───────────────────────────────────

_FORWARD = [p for p in in_order(MIGRATIONS, rollbacks=True) if "rollback" not in p.name and not p.name.startswith("_")]
_OWN_TX_LINE = re.compile(r"^[ \t]*(BEGIN|COMMIT|ROLLBACK|START[ \t]+TRANSACTION)([ \t]+(TRANSACTION|WORK))?[ \t]*;", re.I | re.M)


def test_the_scan_found_the_migrations():
    assert len(_FORWARD) > 400, "the glob found almost nothing - this test would pass over an empty set"


def test_the_scanner_and_an_independent_line_search_agree_on_which_files_run_their_own_transaction():
    """The lexer strips strings, comments and function bodies; a line-start regex does not. They must give the
    same answer on every file."""
    disagree = []
    for path in _FORWARD:
        text = path.read_text(encoding="utf-8")
        plan = am.transaction_plan(text)
        scanner_says_own = (not plan.wrap) and "own transaction" in plan.reason
        # A line-start BEGIN; / COMMIT; inside a $$ body would make this fire without a real statement, so the
        # cross-check only has to hold in one direction strictly and in the other for files that are not bodies.
        line_says_own = bool(_OWN_TX_LINE.search(text))
        if scanner_says_own and not line_says_own:
            disagree.append((path.name, "scanner sees transaction control the lines do not"))
        if line_says_own and not scanner_says_own and plan.wrap:
            disagree.append((path.name, "a line-start BEGIN/COMMIT the scanner wrapped around"))
    assert not disagree, disagree


def test_no_existing_migration_needs_the_marker_or_trips_a_hazard():
    """Every forward file is wrapped or carries its own transaction. If a third reason appears for an EXISTING file,
    wrapping would have changed a migration that production already applied - which must not happen."""
    reasons = {}
    for path in _FORWARD:
        plan = am.transaction_plan(path.read_text(encoding="utf-8"))
        if not plan.wrap:
            reasons.setdefault(plan.reason, []).append(path.name)
    assert set(reasons) == {"it carries its own transaction control (BEGIN/COMMIT)"}, {r: names[:3] for r, names in reasons.items()}


def test_the_count_of_files_that_run_their_own_transaction_is_what_the_grep_said():
    own = [p.name for p in _FORWARD
           if "own transaction" in am.transaction_plan(p.read_text(encoding="utf-8")).reason]
    # Counted 1-10-2026: 109 files carried a line-start BEGIN;/COMMIT;.
    assert len(own) >= 109


# ── the ten early files that cannot run whole on an empty database ─────────────

# Frozen, and it may only SHRINK. Written out here rather than imported so that adding a name to the runner's
# table cannot also move this ceiling.
_THE_TEN = {
    "008_linter_fixes.sql", "045_assignment_rules.sql", "053_hardening.sql",
    "054_v13_payroll_assets_banking.sql", "055_v131_hardening.sql", "068_workflow_engine.sql",
    "070_ai_memory.sql", "071_rls_policies.sql", "095_grant_reconciliation.sql",
    "144_security_search_path_and_rls.sql",
}


def test_the_ten_may_only_shrink():
    assert set(am.STOPS_FROM_ZERO) <= _THE_TEN, (
        f"a name was ADDED to STOPS_FROM_ZERO: {sorted(set(am.STOPS_FROM_ZERO) - _THE_TEN)}. A new file that cannot "
        "run on an empty database is a file to correct before it is merged, not one to cut short.")


@pytest.mark.parametrize("name", sorted(am.STOPS_FROM_ZERO))
def test_a_stop_is_found_once_in_its_file_and_cuts_between_two_statements(name):
    sql = (MIGRATIONS / name).read_text(encoding="utf-8")
    before = am.sql_from_zero(name, sql)
    after = sql[len(before):]
    assert sql.startswith(before) and after.startswith(am.STOPS_FROM_ZERO[name].before)
    assert am.strip_sql(before).rstrip()[-1:] in {"", ";"}, "it cuts a statement in two"
    assert am.strip_sql(after).strip(), "nothing is left out, so there is nothing to stop for"
    assert am.STOPS_FROM_ZERO[name].why


def test_a_stop_that_is_not_in_the_file_exactly_once_is_refused():
    stop = am.STOPS_FROM_ZERO["008_linter_fixes.sql"].before
    for sql in ("SELECT 1;\n", f"{stop} x;\n{stop} y;\n"):
        with pytest.raises(RuntimeError, match="was to stop before"):
            am.sql_from_zero("008_linter_fixes.sql", sql)


# ── the runner, against a psql that records how it was called ──────────────────

@pytest.fixture()
def env(tmp_path, monkeypatch):
    e = _fake_psql.install(tmp_path / "bin")
    monkeypatch.setenv("PATH", e["PATH"])
    monkeypatch.setenv("FAKE_PSQL_STATE", e["FAKE_PSQL_STATE"])
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    return e


def _dir(tmp_path, files: dict) -> Path:
    d = tmp_path / "migrations"
    d.mkdir(exist_ok=True)
    for name, text in files.items():
        (d / name).write_text(text)
    return d


def _migration_calls(env):
    return [c for c in _fake_psql.read(env)["calls"] if "-f" in c["argv"]]


def test_a_plain_migration_is_applied_in_one_transaction(env, tmp_path):
    d = _dir(tmp_path, {"900_a.sql": "CREATE TABLE a (id int);\n"})
    report = am.run(None, migrations_dir=d)
    assert report.ok and report.applied == ["900_a.sql"]
    (call,) = _migration_calls(env)
    assert "--single-transaction" in call["argv"]
    assert report.not_atomic == {}


def test_a_file_with_its_own_begin_is_not_wrapped_a_second_time(env, tmp_path):
    d = _dir(tmp_path, {"900_own.sql": "BEGIN;\nCREATE TABLE a (id int);\nCOMMIT;\n"})
    report = am.run(None, migrations_dir=d)
    assert report.ok
    (call,) = _migration_calls(env)
    assert "--single-transaction" not in call["argv"]
    assert "own transaction" in report.not_atomic["900_own.sql"]


def test_a_file_that_fails_on_its_third_statement_leaves_nothing_behind(env, tmp_path):
    """The headline. Without the wrapper the first two statements are committed."""
    d = _dir(tmp_path, {"900_bad.sql": "CREATE TABLE one (id int);\nINSERT INTO one VALUES (1);\nFAIL_HERE;\n"})
    report = am.run(None, migrations_dir=d)
    assert not report.ok and [f["file"] for f in report.failed] == ["900_bad.sql"]
    state = _fake_psql.read(env)
    assert state["committed"] == [], f"a failed migration left {state['committed']} behind"
    assert "900_bad.sql" not in state["applied"]
    assert "900_bad.sql" in state["failed"], "the failure must be remembered"


# The first line of 055's stop, whole, for a file of a test's own that has the name.
_055 = "055_v131_hardening.sql"
_055_CUT = f"CREATE TABLE one (id int);\n{am.STOPS_FROM_ZERO[_055].before}\nFAIL_HERE;\n"


def test_one_of_the_ten_is_applied_up_to_its_stop_and_recorded_whole(env, tmp_path):
    d = _dir(tmp_path, {_055: _055_CUT})
    report = am.run(None, migrations_dir=d)
    assert report.ok and report.applied == [_055] and report.failed == []
    assert report.stopped_short == {_055: am.STOPS_FROM_ZERO[_055].why}
    state = _fake_psql.read(env)
    assert state["committed"] == ["CREATE TABLE one (id int)"]
    assert state["applied"][_055] == am.discover_migrations(d)[0].checksum(), "it is recorded at the checksum of the whole file, as production has it"
    (call,) = _migration_calls(env)
    assert "--single-transaction" in call["argv"]
    again = am.run(None, migrations_dir=d)
    assert again.skipped_already == [_055] and again.stopped_short == {}


def test_the_second_run_over_the_same_broken_file_fails_and_does_not_retry_it(env, tmp_path, capsys):
    d = _dir(tmp_path, {"900_bad.sql": "CREATE TABLE one (id int);\nFAIL_HERE;\n"})
    first = am.run(None, migrations_dir=d, continue_on_error=True)
    assert not first.ok
    second = am.run(None, migrations_dir=d, continue_on_error=True)
    assert second.skipped_failed_before == ["900_bad.sql"]
    assert second.failed == [], "a remembered failure is not retried"
    assert second.unresolved_failures == ["900_bad.sql"]
    assert not second.ok, "a second run that skips a broken file and exits 0 is the defect"
    assert _fake_psql.read(env)["failed"]["900_bad.sql"]["attempts"] == 1
    assert "FAILS" in capsys.readouterr().err


def test_the_cli_exit_code_is_non_zero_for_a_remembered_failure(env, tmp_path):
    d = _dir(tmp_path, {"900_bad.sql": "FAIL_HERE;\n"})
    assert am.main(["--migrations-dir", str(d)]) == 1                 # the run that fails
    assert am.main(["--migrations-dir", str(d)]) == 1                 # the NEXT push: skipped, still red


def test_a_remembered_failure_does_not_stop_a_later_migration_applying(env, tmp_path):
    """Red, not blocked: stopping would hold every later migration hostage to one broken file."""
    d = _dir(tmp_path, {"900_bad.sql": "FAIL_HERE;\n"})
    am.run(None, migrations_dir=d, continue_on_error=True)
    (d / "901_good.sql").write_text("CREATE TABLE good (id int);\n")
    report = am.run(None, migrations_dir=d)
    assert report.applied == ["901_good.sql"] and report.skipped_failed_before == ["900_bad.sql"]
    assert not report.ok


@pytest.mark.parametrize("retry_failed", [False, True])
def test_the_ten_as_the_older_runner_left_them_are_recorded_as_applied_and_not_run_again(env, tmp_path, retry_failed):
    d = _dir(tmp_path, {_055: _055_CUT})
    state = _fake_psql.read(env)
    state["failed"] = {_055: {"checksum": am.discover_migrations(d)[0].checksum(), "attempts": 1}}
    Path(env["FAKE_PSQL_STATE"]).write_text(json.dumps(state))
    report = am.run(None, migrations_dir=d, retry_failed=retry_failed)
    assert report.ok and report.skipped_already == [_055] and report.skipped_failed_before == []
    assert _migration_calls(env) == [], "what it left behind is there; a second run would undo what later files did to the same objects"
    after = _fake_psql.read(env)
    assert after["failed"] == {} and _055 in after["applied"]


def test_no_remembered_failure_is_tolerated(env, tmp_path):
    d = _dir(tmp_path, {"900_bad.sql": "FAIL_HERE;\n"})
    am.run(None, migrations_dir=d, continue_on_error=True)
    again = am.run(None, migrations_dir=d)
    assert again.unresolved_failures == again.skipped_failed_before == ["900_bad.sql"] and not again.ok


def test_the_default_privileges_are_set_before_the_first_file_of_an_empty_database_and_never_again(env, tmp_path):
    """A new Supabase project gives the API roles whatever it gave that year; the files are written against one set. A database with a record is left as it is."""
    d = _dir(tmp_path, {"900_a.sql": "CREATE TABLE a (id int);\n"})

    def set_in_run() -> list[int]:
        calls = _fake_psql.read(env)["calls"]
        return [i for i, c in enumerate(calls) if am.DEFAULTS_FROM_ZERO in c["argv"]]

    am.run(None, migrations_dir=d)
    (at,) = set_in_run()
    first = next(i for i, c in enumerate(_fake_psql.read(env)["calls"]) if "-f" in c["argv"])
    assert at < first
    (d / "901_b.sql").write_text("CREATE TABLE b (id int);\n")
    assert am.run(None, migrations_dir=d).applied == ["901_b.sql"]
    assert set_in_run() == [at]


def test_editing_the_broken_file_runs_it_again_and_clears_the_memory(env, tmp_path):
    d = _dir(tmp_path, {"900_bad.sql": "FAIL_HERE;\n"})
    am.run(None, migrations_dir=d, continue_on_error=True)
    (d / "900_bad.sql").write_text("CREATE TABLE fixed (id int);\n")
    report = am.run(None, migrations_dir=d)
    assert report.ok and report.applied == ["900_bad.sql"]
    assert _fake_psql.read(env)["failed"] == {}


def test_retry_failed_attempts_a_remembered_failure_once_more(env, tmp_path):
    d = _dir(tmp_path, {"900_bad.sql": "FAIL_HERE;\n"})
    am.run(None, migrations_dir=d, continue_on_error=True)
    report = am.run(None, migrations_dir=d, retry_failed=True, continue_on_error=True)
    assert [f["file"] for f in report.failed] == ["900_bad.sql"]
    assert _fake_psql.read(env)["failed"]["900_bad.sql"]["attempts"] == 2


def test_an_error_annotation_names_the_file_under_actions_and_goes_to_stderr(env, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    d = _dir(tmp_path, {"900_bad.sql": "FAIL_HERE;\n"})
    am.main(["--migrations-dir", str(d), "--json"])
    am.main(["--migrations-dir", str(d), "--json"])                    # the remembered one
    out = capsys.readouterr()
    assert out.err.count("::error title=Migration failed::") == 1
    assert "::error title=Migration failed earlier and is still unapplied::" in out.err
    assert "900_bad.sql" in out.err
    # stdout is the JSON document and nothing else, or the harness cannot parse it.
    assert "::error" not in out.out
    docs = out.out.replace("}\n{", "}\x00{").split("\x00")
    assert [json.loads(d)["ok"] for d in docs] == [False, False]
    assert json.loads(docs[1])["unresolved_failures"] == ["900_bad.sql"]


def test_no_annotation_outside_actions(env, tmp_path, capsys):
    d = _dir(tmp_path, {"900_bad.sql": "FAIL_HERE;\n"})
    am.main(["--migrations-dir", str(d)])
    assert "::error" not in capsys.readouterr().err


def test_a_dry_run_says_how_each_file_would_run(env, tmp_path):
    d = _dir(tmp_path, {
        "900_plain.sql": "CREATE TABLE a (id int);\n",
        "901_own.sql": "BEGIN;\nCREATE TABLE b (id int);\nCOMMIT;\n",
        "902_marked.sql": "-- migration: no-transaction - a DO block\nSELECT 1;\n",
    })
    report = am.run(None, migrations_dir=d, dry_run=True)
    assert sorted(report.not_atomic) == ["901_own.sql", "902_marked.sql"]


# ── what a migration can say about itself (migration 530's count of the rows it leaves alone) ──────────────────────
# psql runs with client_min_messages=warning and a clean run's stderr is discarded, so migration 530's `RAISE NOTICE`
# never reached the production apply log although its header, its design-record entry and a ledger line said it did.

SAYS = "CREATE TABLE a (id int);\nRAISE_WARNING 'migration 900: 3 rows name another firm and are left alone';\n"


def test_a_migration_that_warns_with_its_number_is_heard(env, tmp_path):
    d = _dir(tmp_path, {"900_says.sql": SAYS})
    report = am.run(None, migrations_dir=d)
    assert report.ok and report.messages == {"900_says.sql": ["migration 900: 3 rows name another firm and are left alone"]}


def test_a_warning_postgres_raises_on_its_own_is_not_a_message(env, tmp_path):
    d = _dir(tmp_path, {"900_noise.sql": "CREATE TABLE a (id int);\nRAISE_WARNING 'there is already a transaction in progress';\n"})
    report = am.run(None, migrations_dir=d)
    assert report.ok and report.messages == {}, "only a line that opens with 'migration <number>:' is the migration speaking"


def test_a_migration_with_nothing_to_say_adds_nothing(env, tmp_path):
    d = _dir(tmp_path, {"900_quiet.sql": "CREATE TABLE a (id int);\n"})
    assert am.run(None, migrations_dir=d).messages == {}


def test_a_failed_migration_reports_no_message(env, tmp_path):
    d = _dir(tmp_path, {"900_bad.sql": "RAISE_WARNING 'migration 900: 1 row';\nFAIL_HERE;\n"})
    report = am.run(None, migrations_dir=d, continue_on_error=True)
    assert not report.ok and report.messages == {}


def test_the_message_is_in_the_json_the_text_report_and_the_actions_annotation(env, tmp_path, monkeypatch, capsys):
    d = _dir(tmp_path, {"900_says.sql": SAYS})
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert am.main(["--migrations-dir", str(d), "--json"]) == 0
    out = capsys.readouterr()
    assert json.loads(out.out)["messages"] == {"900_says.sql": ["migration 900: 3 rows name another firm and are left alone"]}
    assert "::notice title=Migration message::900_says.sql: migration 900: 3 rows name another firm and are left alone" in out.err
    assert "::notice" not in out.out, "stdout is the JSON document and nothing else"

    (d / "901_says.sql").write_text(SAYS.replace("900", "901"))
    monkeypatch.delenv("GITHUB_ACTIONS")
    assert am.main(["--migrations-dir", str(d)]) == 0
    assert "NOTE 901_says.sql: migration 901: 3 rows" in capsys.readouterr().out


def test_the_annotation_text_cannot_end_the_command_early():
    assert "\n" not in am._annotation_text("a\nb\r%")
    assert am._annotation_text("100%") == "100%25"
