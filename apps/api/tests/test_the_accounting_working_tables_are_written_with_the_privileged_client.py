"""The accounting working tables are WRITTEN with the privileged client, and the source says so at the write (POST-A-008, the
accounting-working-tables tranche, part 1 of 2).

THE PREMISE
    `account_budgets` (a client's budget for an account and a year), `cost_centres`, `capital_work_in_progress` and `cwip_additions` (an
    asset under construction and each tranche of its cost), `godowns` and `inventory_batches` (where stock is kept and in which lot),
    `purchase_bill_landed_costs` (freight, insurance and duty taken into the cost of the goods, AS-2 paragraph 6) and the three Schedule III
    working tables `schedule_iii_ratio_explanations`, `schedule_iii_ratio_inputs` and `schedule_iii_unbilled_reviews` (what a signed note to
    the accounts says about a ratio, about debt service, and about unbilled dues) are granted to the signed-in role with INSERT, UPDATE and
    DELETE (read from production on 25-12-2026). Their policies ask the firm, the client assignment and that the member is not a Reviewer;
    none asks the per-person permission a Partner sets, which only the API's `rbac()` asks. The browser writes none of them: every writer
    is the API's. Found by POST-A-008's list of the tables a signed-in session reaches outside the access matrix
    (`fixtures/tables_a_signed_in_session_reaches_outside_the_matrix.txt`).

    A later migration takes the signed-in write away. THIS is the half that ships first: every write to the ten is made with the privileged
    client now, which carries no row security, so what the policies did is the route's to assert, and it does: the person's `accounting`
    permission (`rbac`, write for every write), the client (`assert_client_access`; for a landed cost also that the bill is that client's),
    and the firm and the client on every update and delete. The tenant triggers on the tables (the client is the firm's, the member is the
    firm's, the ledger account and the vendor are the client's) run for every writer and are untouched.

    Three writes named only a row id and name the firm and the client now: the budget update, the journal link on a tranche of work in
    progress, and the stamp that marks a landed cost as taken into a receipt. The landed-cost delete named the firm and the bill and names
    the client too, and its route asks that the client named is the bill's own, as the route that records a charge does.

The rules are `tests/_privileged_write_sites.py`'s, shared with the other tranches; this file names the group and its census.
"""
from __future__ import annotations

from tests import _privileged_write_sites as pw

TABLES = frozenset({"account_budgets", "cost_centres", "capital_work_in_progress", "cwip_additions", "godowns", "inventory_batches",
                    "purchase_bill_landed_costs", "schedule_iii_ratio_explanations", "schedule_iii_ratio_inputs",
                    "schedule_iii_unbilled_reviews"})

#: How many write sites each table has today. A change that adds or removes one updates this.
WRITE_SITES = {"account_budgets": 3, "cost_centres": 2, "capital_work_in_progress": 3, "cwip_additions": 2, "godowns": 4,
               "inventory_batches": 1, "purchase_bill_landed_costs": 5, "schedule_iii_ratio_explanations": 2,
               "schedule_iii_ratio_inputs": 1, "schedule_iii_unbilled_reviews": 2}


def test_every_write_to_the_accounting_working_tables_starts_at_the_privileged_client():
    bad = pw.unprivileged_writes(TABLES)
    assert not bad, ("A write to an accounting working table is made with the caller's own client: the migration that follows takes that "
                     "client's write grant away. Make it with `privileged_for(db)`, naming the firm and the client:\n  " + "\n  ".join(bad))


def test_every_update_and_delete_names_the_firm_and_the_client():
    bad = pw.unscoped(TABLES)
    assert not bad, "an update or a delete of an accounting working table does not name both the firm and the client:\n  " + "\n  ".join(bad)


def test_the_census_finds_the_writes_there_are():
    found = pw.census(TABLES)
    assert found == WRITE_SITES, f"the writers changed: {found} (expected {WRITE_SITES}); update WRITE_SITES and read the new writer against the rule"


def test_no_table_of_the_group_is_named_through_a_constant():
    """The census reads a table named in the call. A write through a module constant (`db.table(BUDGETS)`) would be invisible to it, so
    no module may bind one of the ten names to a constant it then hands to `.table(`."""
    import ast
    hidden = []
    for rel, text in pw.runtime_sources():
        if not any(t in text for t in TABLES):
            continue
        tree = ast.parse(text)
        constants = {n.targets[0].id for n in ast.walk(tree)
                     if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                     and isinstance(n.value, ast.Constant) and n.value.value in TABLES}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "table" and node.args
                    and isinstance(node.args[0], ast.Name) and node.args[0].id in constants):
                hidden.append(f"{rel}:{node.lineno} .table({node.args[0].id})")
    assert hidden == [], f"a table of the group is reached through a constant the census cannot read: {hidden}"


def test_the_rules_can_fail():
    t = frozenset({"godowns"})
    src = ('def f(db):\n'
           '    db.table("godowns").update({"is_active": False}).eq("id", 1).eq("firm_id", 2).execute()\n'
           '    privileged_for(db).table("godowns").update({"is_active": False}).eq("id", 1).eq("firm_id", 2).eq("client_id", 3).execute()\n')
    sites = pw.write_sites(src, t)
    assert [ok for *_x, ok, _r in sites] == [False, True]
    assert pw.unscoped_updates_and_deletes(src, t) == ["godowns at line 2"]
