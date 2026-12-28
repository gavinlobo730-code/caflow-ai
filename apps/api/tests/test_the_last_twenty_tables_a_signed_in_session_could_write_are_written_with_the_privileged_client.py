"""The last twenty tables a signed-in session could write, and no reviewed file observed, are WRITTEN with the privileged client, and the
source says so at the write (POST-A-008, part 1 of 2 of its last tranche).

THE PREMISE
    `tests/fixtures/tables_a_signed_in_session_reaches_outside_the_matrix.txt` still held twenty tables marked `write`: a member's own token
    and the public key are all a hand-made request needs, and no route's permission is asked of it. Their policies ask the firm and the
    assignment, and mostly no tier, so a Reviewer could switch off a health override, delete the row that says who a client's directors
    are, or change what a Tally import did. The browser writes none of the twenty.

    The migration that follows takes the signed-in write away. THIS is the half that ships first: every write is made with the privileged
    client now, which carries no row security, so what each policy asked is asked by the route:
      * the firm, and the client the caller was asked about, are named in every update and delete of a table that has a client. One that
        holds a lead's rows beside a client's says so through `core.authz.of_client`, so a row that moved to another client since the
        caller was asked is not written;
      * a table with no client of its own (`CHILDREN`) is its parent's, which the route has asked about, and names the firm;
      * a notification names the firm and the person it is for: only that person marks it read or puts it away, a Partner included;
      * a Tally job is asked about before anything is done to it, and its client is set once, when it is made (the third test).

TWO THINGS THE DATABASE USED TO REFUSE, AND THE ANSWER NOW
    * `notifications`: the policy let a member who is not a Partner write a notification only to THEMSELVES, so a Manager who gave a
      colleague a task, or recorded a tax notice, told nobody: the insert was refused and the refusal logged. It is written now.
    * `engagements`: converting a lead links its signed letter to the client just made, and a letter that already names a client the
      caller does not reach must be left alone. The database hid the row; `_link_signed_letter` asks it itself now
      (`tests/test_a_leads_stage_is_worked_out_over_every_letter_of_the_lead.py`).

The census and the writer rule are `tests/_privileged_write_sites.py`'s, shared with the other tranches.
"""
from __future__ import annotations

import ast

from tests import _privileged_write_sites as pw

#: Tables with a client of their own.
CLIENTS = frozenset({
    "client_lifecycle_events", "client_period_metrics", "engagements", "entity_roles", "health_overrides", "onboarding_checklists",
    "portal_messages", "properties", "proposals", "related_party_loans", "task_recurring_configs"})
#: Tables with none: the row is its parent's (the workflow, the letter, the article, the engagement, the job), or the whole firm's.
CHILDREN = frozenset({
    "dtaa_treaty_rates", "engagement_events", "knowledge_article_versions", "onboarding_checklist_steps", "onboarding_tasks",
    "tally_migration_items", "year_end_checklist_items"})
TABLES = CLIENTS | CHILDREN | {"notifications", "tally_migration_jobs"}

#: How many write sites each table has today. A change that adds or removes one updates this.
WRITE_SITES = {
    "client_lifecycle_events": 6, "client_period_metrics": 1, "dtaa_treaty_rates": 2, "engagement_events": 1, "engagements": 5, "entity_roles": 2,
    "health_overrides": 2, "knowledge_article_versions": 2, "notifications": 7, "onboarding_checklist_steps": 2, "onboarding_checklists": 3,
    "onboarding_tasks": 3, "portal_messages": 3, "properties": 1, "proposals": 8, "related_party_loans": 1, "tally_migration_items": 8,
    "tally_migration_jobs": 11, "task_recurring_configs": 5, "year_end_checklist_items": 2,
}


#: Writers handed the server's own client by every caller, where another guard already holds that nothing else may be reached for.
HANDED_THE_SERVERS_CLIENT = {
    "services/year_lock_service.py": "the router hands it `service_db_or_none` (tests/test_the_year_lock_pin_is_hashed_limited_and_unreadable.py)",
}


def test_the_group_is_the_twenty():
    assert len(TABLES) == 20 and not CLIENTS & CHILDREN


def test_every_write_starts_at_the_privileged_client():
    bad = [b for b in pw.unprivileged_writes(TABLES) if b.split(":")[0] not in HANDED_THE_SERVERS_CLIENT]
    assert not bad, ("A write to one of the twenty is made with the caller's own client: the migration that follows takes that client's write "
                     "grant away. Make it with `privileged_for(db)`:\n  " + "\n  ".join(bad))


def test_every_update_and_delete_names_the_firm_and_whose_the_row_is():
    bad = (pw.unscoped(CLIENTS) + pw.unscoped(CHILDREN, needs=("firm_id",)) + pw.unscoped(frozenset({"notifications"}), needs=("firm_id", "user_id"))
           + pw.unscoped(frozenset({"tally_migration_jobs"}), needs=("firm_id", "id")))
    assert not bad, "\n  ".join(bad)


def test_a_tally_job_keeps_the_client_it_was_made_for():
    """The premise of naming a job by its id and firm alone: no statement changes its client."""
    changed = []
    for rel, text in pw.runtime_sources():
        if "tally_migration_jobs" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Call) and pw._table_call_of(node, frozenset({"tally_migration_jobs"})) is not None and node.func.attr == "update":
                assert isinstance(node.args[0], ast.Dict), f"{rel}:{node.lineno}: the change is not a dict the rule can read"
                changed += [f"{rel}:{node.lineno}" for k in node.args[0].keys if isinstance(k, ast.Constant) and k.value == "client_id"]
    assert not changed, changed


def test_the_census_finds_the_writes_there_are():
    found = pw.census(TABLES)
    assert found == WRITE_SITES, f"the writers changed: {found} (expected {WRITE_SITES}); update WRITE_SITES and read the new writer against the rule"


def test_no_table_of_the_group_is_named_through_a_constant():
    hidden = pw.reached_through_a_constant(TABLES)
    assert hidden == [], f"a table of the group is reached through a constant the census cannot read: {hidden}"


def test_the_rules_can_fail():
    of = frozenset({"proposals"})
    src = ('def f(db, firm, client):\n'
           '    db.table("proposals").delete().eq("id", 1).eq("firm_id", firm).execute()\n'
           'def g(db, firm, client):\n'
           '    of_client(privileged_for(db).table("proposals").update({"a": 1}).eq("id", 1).eq("firm_id", firm), client).execute()\n'
           'def h(db, firm, client):\n'
           '    other(privileged_for(db).table("proposals").update({"a": 1}).eq("id", 1).eq("firm_id", firm), client).execute()\n')
    assert [ok for *_x, ok, _r in pw.write_sites(src, of)] == [False, True, True]
    assert pw.unscoped_updates_and_deletes(src, of) == ["proposals at line 2", "proposals at line 6"]
    assert pw.unscoped_updates_and_deletes(src, of, needs=("firm_id",)) == []
