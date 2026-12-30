"""What names an account, asked of many at once (migration 943; POST-C-155).

Undoing a Tally import removes the ledgers it added, and several of the keys that point at an account empty the name or delete the row when the account goes. So
the function is held to the DATABASE'S OWN CATALOGUE: a table added later that names an account fails here until the function asks it, or says here why not."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from services import tally_ledgers_service as tls

pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="real-Postgres harness requires HARNESS_PG + psql")
#: The function as the last migration that states it states it, so a column added later is judged against the body that asks about it.
FUNCTION = max((p for p in (Path(__file__).resolve().parents[1] / "migrations").glob("[0-9]*.sql")
                if not p.stem.endswith("_rollback") and "FUNCTION public.accounts_named_elsewhere" in p.read_text(encoding="utf-8")),
               key=lambda p: int(p.name.split("_")[0])).read_text(encoding="utf-8")

#: Names an account and is not asked, and why that is right.
NOT_A_USE = {
    "chart_group_accounts.account_id": "the group an account is shown under, which goes with the account (POST-B-189): a heading is no reason to keep one",
    "account_period_balances.account_id": "the monthly totals the triggers keep of the ledger's own lines, which are asked for",
}


def _psql(pg_template, sql: str) -> str:
    done = subprocess.run(["psql", f"{os.environ['HARNESS_PG'].strip()} dbname={pg_template.name}", "-v", "ON_ERROR_STOP=1", "-X", "-qtA", "-c", sql],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_everything_that_names_an_account_is_asked_or_says_why_not(pg_template):
    named = set(_psql(pg_template, """
        SELECT c.conrelid::regclass::text || '.' || a.attname FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
         WHERE c.contype = 'f' AND c.confrelid = 'public.chart_of_accounts'::regclass AND a.attname LIKE '%\\_id' AND a.attname NOT IN ('firm_id', 'client_id')
        UNION
        SELECT table_name || '.' || column_name FROM information_schema.columns c JOIN information_schema.tables t USING (table_schema, table_name)
         WHERE table_schema = 'public' AND t.table_type = 'BASE TABLE' AND data_type = 'uuid'
           AND column_name ~ '(^|_)account_id$' AND column_name !~ 'bank_account_id$|paid_from_account_id$'""").splitlines())
    assert len(named) > 20, "the catalogue was not read"
    asked = {f"{table}.{column}" for table, body in re.findall(r"public\.(\w+) x ON (.+)", FUNCTION) for column in re.findall(r"x\.(\w+)", body)}
    asked |= {"journal_lines.account_id"}
    assert named - asked - set(NOT_A_USE) == set(), "these name an account and an undone import would not see them"
    assert set(NOT_A_USE) <= named, "an exemption for something that is not there"


def test_every_answer_has_words():
    answers = set(re.findall(r"SELECT a\.id, '(\w+)'", FUNCTION))
    assert answers - {tls.OWN_ENTRIES} == set(tls.IN_WORDS)


def _run(pg_template, body: str) -> str:
    firm, client, other = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    used, opened, both, free, foreign = (uuid.uuid4() for _ in range(5))
    account = "INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES "
    seed = (f"INSERT INTO firms (id, name, email) VALUES ('{firm}', 'F', '{firm}@t.in'), ('{other}', 'G', '{other}@t.in');"
            f"INSERT INTO clients (id, firm_id, client_name, legal_name, entity_type) VALUES ('{client}', '{firm}', 'C', 'C', 'Proprietorship');"
            + "".join(f"{account}('{a}', '{firm}', '{client}', 'T{i}', 'A{i}', 'Asset');" for i, a in enumerate((used, opened, both, free)))
            + f"{account}('{foreign}', '{other}', NULL, 'X', 'X', 'Asset');")

    def entry(source: str, a: uuid.UUID, b: uuid.UUID, deleted: str = "NULL") -> str:
        e = uuid.uuid4()
        return (f"INSERT INTO journal_entries (id, firm_id, client_id, entry_date, narration, entry_type, is_posted, source_type) VALUES "
                f"('{e}', '{firm}', '{client}', '2025-04-01', 'n', 'Journal', false, {source});"
                f"INSERT INTO journal_lines (journal_entry_id, account_id, debit_paise, credit_paise) VALUES ('{e}', '{a}', 100, 0), ('{e}', '{b}', 0, 100);"
                f"UPDATE journal_entries SET deleted_at = {deleted} WHERE id = '{e}';")
    names = {"used": used, "opened": opened, "both": both, "free": free, "foreign": foreign}
    ids = "ARRAY[" + ", ".join(f"'{a}'::uuid" for a in names.values()) + "]"
    made = body.format(firm=firm, client=client, **names)
    said = _psql(pg_template, f"BEGIN; {seed} {entry(chr(39) + 'TrialBalance' + chr(39), opened, both)} {entry('NULL', used, both)} {made}"
                              f"SELECT account_id || '|' || named_by FROM public.accounts_named_elsewhere('{firm}', {ids}) ORDER BY 1; ROLLBACK;")
    by_id = {str(a): n for n, a in names.items()}
    return {(by_id[line.split("|")[0]], line.split("|")[1]) for line in said.splitlines() if "|" in line}


def test_a_line_of_the_opening_entry_is_told_from_any_other(pg_template):
    assert _run(pg_template, "") == {("used", "entries"), ("opened", "opening_entries"), ("both", "entries"), ("both", "opening_entries")}


def test_a_thing_that_names_one_is_answered_and_another_firms_account_is_not(pg_template):
    said = _run(pg_template, "INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type, parent_id) VALUES "
                             "('{firm}', '{client}', 'K', 'Kid', 'Asset', '{free}');")
    assert ("free", "account_under_it") in said and not any(n == "foreign" for n, _ in said)


def test_no_signed_in_session_runs_it(pg_template):
    assert _psql(pg_template, "SELECT bool_or(has_function_privilege(r, 'public.accounts_named_elsewhere(uuid, uuid[])', 'execute')) "
                              "FROM unnest(ARRAY['anon', 'authenticated']) r") == "f"
    assert _psql(pg_template, "SELECT has_function_privilege('service_role', 'public.accounts_named_elsewhere(uuid, uuid[])', 'execute')") == "t"
