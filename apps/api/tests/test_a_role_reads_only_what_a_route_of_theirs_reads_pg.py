"""What somebody signed in can READ with their own token, on every table the role-by-table matrix does not cover, and whether the product ever
shows it to them (ledger POST-A-008, the read half; migration 958).

`test_rls_role_by_table_matrix_pg.py` observes the tables the browser reads. The API runs as the caller, so PostgREST answers a hand-made request
for every other table the signed-in role is granted: they were listed (`tables_a_signed_in_session_reaches_outside_the_matrix.txt`) and never
observed. This file uses the matrix's own instrument on them, and three questions the matrix left out:

    1. WHO READS A TABLE is a reviewed file, `tests/fixtures/who_reads_a_table_outside_the_matrix.txt`: each table and the name of its pattern.
       The patterns are written below with the five rules of the matrix true of each by construction.
    2. A ROLE THAT READS A TABLE HAS A ROUTE THAT READS IT. `tests/_read_map.py` takes from the running application the permissions that open
       a table. A role with none of them that can read it anyway is a finding, and so is a `_read_tier` policy narrower than a route: that
       route would show an empty list, which a person reads as "there is none".
    3. THREE ATTACKS NOBODY HAD TRIED: a row moved into another firm or client by an UPDATE; an assignment row that names the firm's own
       practice; and a person whose ticks differ from their role.

AGAINST PRODUCTION the comparison is of the policies and not of rows: `test_guards_match_production_pg.py` holds production's guards to these.

Runs only when HARNESS_PG is set + psql on PATH. To rewrite the file after a reviewed change: READS_REGENERATE=1, then read the diff.
"""
from __future__ import annotations

import collections
import json
import os
import re
import shutil
from pathlib import Path

import pytest

from core.permissions import PERMISSIONS, ROLE_HIERARCHY
from tests import test_rls_role_by_table_matrix_pg as matrix
from tests._tables_before_879 import put_the_nine_empty_tables_back

API_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = API_ROOT / "tests" / "fixtures"
OUTSIDE = FIXTURES / "tables_a_signed_in_session_reaches_outside_the_matrix.txt"
WHO_READS = FIXTURES / "who_reads_a_table_outside_the_matrix.txt"
MIGRATIONS = API_ROOT / "migrations"
_STEM = "958_a_member_reads_only_what_a_route_of_theirs_reads"
MIGRATION = (MIGRATIONS / f"{_STEM}.sql").read_text(encoding="utf-8")
ROLLBACK = (MIGRATIONS / f"{_STEM}_rollback.sql").read_text(encoding="utf-8")

_ADMIN = os.environ.get("HARNESS_PG")
needs_pg = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="observing row security requires HARNESS_PG + psql")
needs_web = pytest.mark.skipif(not matrix.WEB.is_dir(), reason="the table list is read from apps/web, which this image does not carry")

#: The actors a pattern lists, in order. `A` and `B` are two clients of one firm, `X` one of another firm; everybody but the Partner and the
#: unassigned Executive is assigned to A.
ACTORS = ("partner", "manager", "exec_assigned", "exec_unassigned", "reviewer", "portal_client", "employee", "other_firm_partner", "suspended_partner", "anon")
PATTERNS: dict[str, tuple[str, ...]] = {
    #                                partner manager exec    exec un. reviewer portal employee other firm suspended anon
    "client":                        ("A,B", "A",   "A",   "-",   "A",   "-",   "-",   "X",   "-",   "x"),
    "client, not a Reviewer":        ("A,B", "A",   "A",   "-",   "-",   "-",   "-",   "X",   "-",   "x"),
    "client, a Manager up":          ("A,B", "A",   "-",   "-",   "-",   "-",   "-",   "X",   "-",   "x"),
    "client, and its contact":       ("A,B", "A",   "A",   "-",   "A",   "A",   "-",   "X",   "-",   "x"),
    "client, not a Reviewer, and its contact": ("A,B", "A", "A", "-", "-", "A", "-", "X", "-", "x"),
    "firm":                          ("A,B", "A,B", "A,B", "A,B", "A,B", "-",   "-",   "X",   "-",   "x"),
    "firm, not a Reviewer":          ("A,B", "A,B", "A,B", "A,B", "-",   "-",   "-",   "X",   "-",   "x"),
    "firm, a Manager up":            ("A,B", "A,B", "-",   "-",   "-",   "-",   "-",   "X",   "-",   "x"),
    "a Partner":                     ("A,B", "-",   "-",   "-",   "-",   "-",   "-",   "X",   "-",   "x"),
    "a Partner, one row":            ("A",   "-",   "-",   "-",   "-",   "-",   "-",   "X",   "-",   "x"),
    "its own person":                ("-",   "-",   "-",   "-",   "-",   "-",   "-",   "-",   "-",   "x"),
}
#: The tables on a `firm` pattern carry no client of their own; the ones that are the firm's own settings and libraries are named here by nobody,
#: because the rule below asks the table's columns.
ROLE_OF = {"partner": "Partner", "manager": "Manager", "exec_assigned": "Executive", "exec_unassigned": "Executive", "reviewer": "Reviewer"}

#: A table the BROWSER reads on the caller's sign-in and no route of that role does: the screen's own permission.
SCREENS = {"form_26as_reconciliations": {"income_tax:read"},      # the income-tax tab lists the saved comparisons (components/tax/Form26ASRecon.tsx)
           "health_score_history": {"client:read"}}               # a client's health screens draw the scores of the last months (app/health, app/clients/[id]/health)

#: A read the server makes on its OWN client, which no row policy judges, so no policy has to name the pair. The assistant's look-ups in a client's books
#: (`services/ai_book_lookups.run`, POST-B-082) build a GSTR-3B from the books on the server's client, after asking the pair of the screen that shows it; the other
#: two pairs reach the same function only because the document readers call something of the name `run`.
#: The gratuity a year end owes (`services/gratuity_provision_service`, POST-B-163) looks its own entry up on the server's client, for the hub, the risk register and
#: the finalising of a year.
#: The order a bill is for (`services/purchase_order_billing.order_a_bill_is_for`, POST-B-210): the nightly run makes the recurring bills through the one bill door, so the
#: two routes that start that run by hand reach it. Both reads are on the server's client.
ON_THE_SERVERS_CLIENT = {
    "bills_of_entry": {"ai:read", "compliance:write", "document:write"},
    "year_end_adjustments": {"accounting:read", "accounting:write", "ai:read", "client:read", "payroll:read", "report:read", "risk:read", "task:write", "team:write",
                             "year_end:final_approve"},
    "purchase_order_lines": {"task:write", "team:write"},
    "purchase_orders": {"task:write", "team:write"},
    # The practice's own look, drawn on a document by whoever makes it (POST-B-207), and on a client's month (POST-B-181).
    **{table: {"invoice:read", "accounting:read", "accounting:write"} for table in ("email_templates", "firm_branding", "invoice_settings", "invoice_templates")},
}
#: The number an AI draft suggests follows the practice's numbering settings (POST-B-087); the premise is a test below.
ON_THE_SERVERS_CLIENT["invoice_settings"] = ON_THE_SERVERS_CLIENT["invoice_settings"] | {"ai:read"}
#: Whose centre a document, a bank line, an employee or a payroll run names is asked under the permission of that work (POST-A-965); the premise is a test below.
ON_THE_SERVERS_CLIENT["cost_centres"] = {"accounting:approve", "banking:read", "banking:write", "billing:write", "compliance:write", "document:write", "income_tax:compute",
                                         "income_tax:read", "invoice:write", "payroll:finalize", "payroll:read", "payroll:write"}
#: What was put of a note against a document is read by whatever works a balance, a statement, a return or a computation (POST-A-585), so no pair is the one that asks: every read
#: is made with the server's client, for a document the route has vouched for. The premise is a test below.
ALWAYS_ON_THE_SERVERS_CLIENT = {"credit_note_allocations", "debit_note_allocations", "sales_debit_note_allocations", "purchase_credit_note_allocations"}

#: 958 (2): no route and no screen reads these for anybody, so the signed-in role holds no SELECT on them.
CLOSED_BY_958 = ("client_health_overrides", "customer_payment_events", "health_dimension_scores", "hsn_master", "retainer_clients", "tax_notices")
#: And the one a later change left with no reader: 1012 (the routes no screen asked are deleted, POST-A-162). 1013 dropped the nine empty ones (POST-A-978).
READ_BY_NOBODY = (*CLOSED_BY_958, "itr_filing_versions")


def outside() -> list[str]:
    return [line.split("\t")[0] for line in OUTSIDE.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]


def reviewed() -> dict[str, str]:
    return dict(line.split("\t") for line in WHO_READS.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#"))


def tiers(sql: str = MIGRATION) -> dict[str, set[tuple[str, str, str]]]:
    """{table: {(resource, action, minimum role)}} as migration 958 wrote them, or as the migration whose text is given did."""
    out = {}
    for table, body in re.findall(r"CREATE POLICY (\w+)_read_tier ON public\.\w+ AS RESTRICTIVE FOR SELECT TO authenticated\n(.*?);\n", sql, re.S):
        out[table] = set(re.findall(r"my_permission\('(\w+)', '(\w+)', '(\w+)'\)", body))
    return out


def every_tier() -> dict[str, set[tuple[str, str, str]]]:
    """958's and those of every migration after it, a later one over an earlier."""
    later = {int(p.name.partition("_")[0]): p for p in MIGRATIONS.glob("[0-9]*_*.sql") if not p.name.endswith("_rollback.sql")}
    out = tiers()
    for number in sorted(n for n in later if n > 958):
        out |= tiers(later[number].read_text(encoding="utf-8"))
    return out


def roles_of(pairs) -> set[str]:
    out = set()
    for pair in pairs:
        resource, _, action = pair.partition(":")
        out |= {r.value for r in PERMISSIONS.get(resource, {}).get(action, ())}
    return out


# ── no database: the patterns, the file and the migration ───────────────────
def test_the_five_rules_hold_of_every_pattern():
    for name, cells in PATTERNS.items():
        who = dict(zip(ACTORS, cells, strict=True))
        assert who["anon"] == "x" and who["suspended_partner"] == "-" and who["employee"] == "-", name
        assert who["other_firm_partner"] in ("X", "-") and all("X" not in v for a, v in who.items() if a != "other_firm_partner"), name
        if name.startswith("client"):
            assert who["exec_unassigned"] == "-" and all(who[a] in ("A", "-") for a in ("manager", "exec_assigned", "reviewer", "portal_client")), name
        else:
            assert who["portal_client"] == "-", name


@needs_web
def test_the_reviewed_file_names_every_table_outside_the_matrix_and_a_pattern_for_each():
    rows = reviewed()
    assert set(rows) == set(outside()), f"not reviewed: {sorted(set(outside()) - set(rows))}, no longer reached: {sorted(set(rows) - set(outside()))}"
    assert set(rows.values()) <= set(PATTERNS)
    assert list(rows) == sorted(rows)


def test_every_pair_a_policy_asks_is_a_real_one_at_its_own_lowest_role():
    asked = every_tier()
    assert len(tiers()) >= 60 and len(asked) > len(tiers()), f"only {len(asked)} read policies found in the migrations"
    for table, pairs in asked.items():
        for resource, action, minimum in pairs:
            allowed = PERMISSIONS[resource][action]
            assert minimum == next(r.value for r in ROLE_HIERARCHY if r in allowed), (table, resource, action, minimum)


def test_the_rollback_undoes_each_statement():
    assert set(re.findall(r"DROP POLICY IF EXISTS (\w+)_read_tier", ROLLBACK)) == set(tiers())
    assert set(re.findall(r"GRANT SELECT ON public\.(\w+) TO authenticated;", ROLLBACK)) == set(CLOSED_BY_958)
    assert set(re.findall(r"REVOKE SELECT ON public\.(\w+) FROM PUBLIC, authenticated, anon;", MIGRATION)) == set(CLOSED_BY_958)
    assert MIGRATION.count("AND NOT c.is_internal") == 2 and "is_internal" not in ROLLBACK


# ── the world ───────────────────────────────────────────────────────────────
def everything() -> list[str]:
    return sorted(set(matrix.public_tables(matrix.matrix_tables())) | set(outside()) | set(READ_BY_NOBODY))


@pytest.fixture(scope="module")
def world(pg_template):
    w = matrix.build_world(_ADMIN, pg_template.name, everything())
    try:
        yield w
    finally:
        matrix.drop_world(_ADMIN, matrix.dbname_of(w.dsn))


@pytest.fixture(scope="module")
def reads(world) -> dict[tuple[str, str], str]:
    seen = matrix.observe(world)
    odd = [i for i in seen.inconclusive if i[2] == "select"]
    assert not odd, f"a read failed for a reason that is not an access decision: {odd[:10]}"
    return {key: ops["select"] for key, ops in seen.cells.items()}


@pytest.fixture(scope="module")
def routes_reading(pg_template):
    """Which permissions open a table: the routes of the running application, and what each function of the database they call names."""
    import main
    from tests._read_map import ReadMap, routes_of
    bodies = json.loads(matrix._ok(f"{_ADMIN.strip()} dbname={pg_template.name}", """
        SELECT json_object_agg(proname, src) FROM (
          SELECT p.proname, string_agg(p.prosrc, ' ') AS src FROM pg_proc p
           WHERE p.pronamespace = 'public'::regnamespace AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
           GROUP BY 1) x;"""))
    found = ReadMap(main.app, bodies)
    assert not found.unknown and len(routes_of(main.app)) > 1000, found.unknown[:5]
    return found


def _as(world, actor: str, sql: str):
    return matrix._psql(world.dsn, f"BEGIN; SET LOCAL request.jwt.claims = {matrix.lit(matrix.claims_for(actor))}; SET LOCAL ROLE authenticated; {sql} ROLLBACK;", tuples=True)


# ── 1. who reads what ───────────────────────────────────────────────────────
@needs_web
@needs_pg
def test_each_table_is_read_by_whom_the_reviewed_file_says(world, reads):
    names = {cells: name for name, cells in PATTERNS.items()}
    seen = {t: tuple(reads[(a, t)] for a in ACTORS) for t in outside()}
    if os.environ.get("READS_REGENERATE") == "1":
        head = [line for line in WHO_READS.read_text(encoding="utf-8").splitlines() if line.startswith("#")] if WHO_READS.exists() else []
        strange = {t: c for t, c in seen.items() if c not in names}
        assert not strange, f"no pattern is named for: {strange}"
        WHO_READS.write_text("\n".join(head + [f"{t}\t{names[seen[t]]}" for t in sorted(seen)]) + "\n", encoding="utf-8")
        pytest.skip(f"rewrote {WHO_READS.name} from observation: read `git diff` line by line before committing")
    wrong = {t: (name, names.get(seen[t], seen[t])) for t, name in reviewed().items() if PATTERNS[name] != seen[t]}
    assert not wrong, f"{{table: (the file says, the database gives)}}: {wrong}"
    of_a_client = {t for t, m in world.meta.items() if any(c["name"] == "client_id" for c in m["cols"])}
    loose = {t for t, name in reviewed().items() if name.startswith("firm") and t in of_a_client}
    assert not loose, f"a table with a client of its own is read across the firm: {sorted(loose)}"


@needs_pg
def test_nobody_signed_in_reads_the_tables_nothing_reads(world, reads):
    assert {(a, t): reads[(a, t)] for a in ACTORS for t in READ_BY_NOBODY if reads[(a, t)] != "x"} == {}


# ── 2. a role that reads a table has a route that reads it ──────────────────
@needs_web
@needs_pg
def test_no_role_reads_a_table_that_no_route_or_screen_of_theirs_reads(world, reads, routes_reading):
    findings = []
    for table in world.tables:
        pairs = {p for p in routes_reading.pairs_reading(table) if p} | SCREENS.get(table, set())
        held = roles_of(pairs)
        for actor, role in ROLE_OF.items():
            if reads[(actor, table)] not in ("-", "x") and role not in held:
                findings.append(f"{role} reads {table}; the routes that read it ask {sorted(pairs) or 'nothing: no route does'}")
    assert not findings, ("a role reads, on its own sign-in, what the product never shows it. Give the table a restrictive read policy that asks the "
                          "pairs (as migration 958 does), or take SELECT away where no route reads it:\n  " + "\n  ".join(findings))


@needs_pg
def test_no_read_policy_is_narrower_than_a_route(routes_reading):
    """The dangerous direction: a route whose permission the policy does not name reads NOTHING and says so as an empty list."""
    short = {}
    for table, asked in every_tier().items():
        if table in ALWAYS_ON_THE_SERVERS_CLIENT:
            continue
        need = {p for p in routes_reading.pairs_reading(table) if p}
        missing = need - {f"{r}:{a}" for r, a, _m in asked} - ON_THE_SERVERS_CLIENT.get(table, set())
        if missing:
            short[table] = sorted(missing)
    assert not short, f"add the pair to the table's read policy in a new migration, before the route ships: {short}"


def test_the_assistants_look_ups_run_on_the_servers_client():
    """The premise of `ON_THE_SERVERS_CLIENT`: on the caller's sign-in a Reviewer's question would be answered from a return with the import credit missing."""
    import ast
    tree = ast.parse((API_ROOT / "routers" / "assistant.py").read_text(encoding="utf-8"))
    body = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_book_facts")
    run = next(n for n in ast.walk(body) if isinstance(n, ast.Call) and ast.unparse(n.func) == "book_lookups.run")
    assert ast.unparse(run.args[3]) == "db_provider.service_db_or_none()" and any(k.arg == "may" for k in run.keywords)


def test_an_ai_draft_reads_the_books_on_the_servers_client():
    import ast
    tree = ast.parse((API_ROOT / "routers" / "assistant.py").read_text(encoding="utf-8"))
    asked = {ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call) and "ai_draft_service.prepare" in {ast.unparse(a) for a in (n.func, *n.args)}}
    assert asked and all("db=db_provider.service_db_or_none()" in a for a in asked), asked
    figures = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and "ai_draft_service.invoice_figures(" in ast.unparse(n))
    assert "db_provider.service_db_or_503(" in ast.unparse(figures), "the figures of a card are worked on the caller's own sign-in"


def test_a_clients_cost_centres_are_read_on_the_servers_client():
    """On a sign-in, somebody who may save a bill and not read the accounts would be told the centre they chose does not exist."""
    text = (API_ROOT / "services" / "cost_centre_service.py").read_text(encoding="utf-8")
    tables = re.findall(r"(\S+)\.table\(\"cost_centres\"\)", text)
    assert len(tables) == 3 and all(t.endswith("privileged_for(db)") or t.endswith("(privileged_for(db)") for t in tables), tables
    others = [f.name for d in ("services", "routers", "domain") for f in (API_ROOT / d).rglob("*.py")
              if f.name not in ("cost_centre_service.py", "export_sections.py") and '.table("cost_centres")' in f.read_text(encoding="utf-8")]
    assert not others, others


def test_the_gratuity_service_looks_its_entry_up_on_the_servers_client():
    import re
    code = (API_ROOT / "services" / "gratuity_provision_service.py").read_text(encoding="utf-8")
    named, on_the_server = re.findall(r'\.table\("year_end_adjustments"\)', code), re.findall(r'privileged_for\(db\)\.table\("year_end_adjustments"\)', code)
    assert named and len(named) == len(on_the_server)


def test_what_was_put_of_a_note_against_a_document_is_read_on_the_servers_client():
    """On a sign-in, somebody who may prepare a return and not read the accounts would be shown a bill with nothing put against it."""
    import re
    named = 0
    for path in [p for folder in ("services", "routers", "domain", "jobs", "repositories") for p in (API_ROOT / folder).rglob("*.py")]:
        code = path.read_text(encoding="utf-8")
        for table in ALWAYS_ON_THE_SERVERS_CLIENT:
            here = len(re.findall(rf'\.table\("{table}"\)', code))
            named += here
            assert here == len(re.findall(rf'privileged_for\(db\)\.table\("{table}"\)', code)), f"{path.name} reads {table} on the caller's sign-in"
    assert named >= 6


def test_the_order_a_bill_is_for_is_read_on_the_servers_client():
    import ast
    tree = ast.parse((API_ROOT / "services" / "purchase_order_billing.py").read_text(encoding="utf-8"))
    body = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "order_a_bill_is_for")
    read = [ast.unparse(n.func.value) for n in ast.walk(body) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "table"]
    assert read == ["privileged_for(db)"] * 2


def test_what_a_document_wears_is_read_on_the_servers_client():
    """The premise of the four branding rows above. Whoever makes the document need not be somebody who may open the practice's Settings."""
    import re
    code = (API_ROOT / "repositories" / "branding_repository.py").read_text(encoding="utf-8")
    for name in ("get_branding", "get_invoice_settings", "get_default_invoice_template", "get_active_email_template"):
        body = re.search(rf"    def {name}\(.*?(?=\n    def |\Z)", code, re.S).group(0)
        assert "_svc()" in body and "_get_db()" not in body and '.eq("firm_id", firm_id)' in body, name


# ── 3. a person's own ticks ─────────────────────────────────────────────────
@needs_pg
def test_a_tick_opens_a_table_to_a_reviewer_and_a_block_closes_it_to_an_executive(world):
    table = "stock_count_sessions"
    pairs = tiers()[table]
    ask = f"SELECT count(*) FROM public.{table};"
    assert _as(world, "reviewer", ask).stdout.strip() == "0" and _as(world, "exec_assigned", ask).stdout.strip() == "1"
    rows = [("reviewer", "accounting", "read", True)] + [("exec_a", r, a, False) for r, a, _m in pairs]
    matrix._ok(world.dsn, "SET session_replication_role = replica;" + "".join(
        f"INSERT INTO public.user_permissions (firm_id, user_id, resource, action, granted) VALUES ('{matrix.FIRM1}', '{matrix.USER_ID[who]}', '{r}', '{a}', {str(g).lower()});"
        for who, r, a, g in rows))
    try:
        assert _as(world, "reviewer", ask).stdout.strip() == "1", "a Partner's tick did not open the table"
        assert _as(world, "exec_assigned", ask).stdout.strip() == "0", "a Partner's block did not close the table"
    finally:
        matrix._ok(world.dsn, f"DELETE FROM public.user_permissions WHERE user_id IN ('{matrix.USER_ID['reviewer']}', '{matrix.USER_ID['exec_a']}');")


# ── 4. the firm's own practice ──────────────────────────────────────────────
PRACTICE = "c1000000-0000-0000-0000-00000000001c"


@pytest.fixture(scope="module")
def practice(world):
    """The practice as a client, one row of its own in every table that hangs from a client, and an assignment row that names it for each of
    the three members a policy might let in: what a row written before the door refused one, or by the server, would be."""
    matrix.KEYS["P"] = (matrix.FIRM1, PRACTICE)
    seed = ["SET session_replication_role = replica;",
            matrix._insert_stmt("clients", {"id": PRACTICE, "firm_id": matrix.FIRM1, "client_name": "The practice", "is_internal": True})]
    keys = {}
    try:
        for table in world.tables:
            if table in ("clients", "client_firm_customer_links") or matrix.labels_of(table) != ["A", "B", "X"]:
                continue
            values = matrix.seed_values(table, "P", world.meta)
            if values.get("client_id") != PRACTICE:
                continue                    # a table that is the firm's and not a client's
            keys[table] = values[world.meta[table]["pk"][0]] if len(world.meta[table]["pk"]) == 1 else None
            seed.append(matrix._insert_stmt(table, values))
        for who in ("manager", "exec_a", "reviewer"):
            seed.append(matrix._insert_stmt("user_client_assignments", {"firm_id": matrix.FIRM1, "user_id": matrix.USER_ID[who], "client_id": PRACTICE}))
        matrix._ok(world.dsn, "\n".join(seed + ["SET session_replication_role = DEFAULT;"]))
    finally:
        del matrix.KEYS["P"]
    keys.pop("user_client_assignments", None)       # the assignment itself: a member may see which clients they are assigned to
    return {t: k for t, k in keys.items() if k}


def _reads_the_practice(world, actor: str, keys: dict[str, str]) -> set[str]:
    out = set()
    asks = [(t, f"SELECT {matrix.lit(t)} WHERE EXISTS (SELECT 1 FROM public.{matrix.qi(t)} WHERE {matrix._pk_expr(world.meta[t]['pk'])} = {matrix.lit(k)});")
            for t, k in keys.items()]
    for table, sql in asks:
        said = _as(world, actor, sql)
        if said.returncode == 0 and said.stdout.strip() == table:
            out.add(table)
    return out


@needs_pg
def test_an_assignment_row_that_names_the_practice_opens_nothing_of_it(world, practice):
    seen = _reads_the_practice(world, "partner", practice)
    assert len(seen) >= 120, f"the Partner reads only {len(seen)} of {len(practice)}: the practice was not seeded"
    for actor in ("manager", "exec_assigned", "reviewer"):
        assert _reads_the_practice(world, actor, practice) == set(), actor


@pytest.fixture()
def the_nine_958_named(world):
    """958 and its rollback name tables migration 1013 dropped since: they stand for the length of one test."""
    put_the_nine_empty_tables_back(world.dsn)
    yield
    matrix._ok(world.dsn, next(MIGRATIONS.glob("1013_*_dropped.sql")).read_text(encoding="utf-8"))


@needs_pg
@pytest.mark.usefixtures("the_nine_958_named")
def test_before_958_it_opened_the_practices_books(world, practice):
    """The negative control, and the size of what was wrong."""
    matrix._ok(world.dsn, ROLLBACK)
    try:
        opened = _reads_the_practice(world, "reviewer", practice)
        assert len(opened) >= 120 and {"client_sales_invoices", "journal_entries"} <= opened, len(opened)
    finally:
        matrix._ok(world.dsn, MIGRATION)
    assert _reads_the_practice(world, "reviewer", practice) == set()


# ── 5. a row is not moved ───────────────────────────────────────────────────
@needs_pg
def test_no_update_moves_a_row_into_another_firm_or_a_client_the_caller_does_not_reach(world):
    """The fifth operation the matrix leaves out. An UPDATE that names its new home is asked of every table a signed-in role may still update."""
    may = set(matrix._ok(world.dsn, """
        SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p')
           AND has_any_column_privilege('authenticated', c.oid, 'UPDATE');""").splitlines()) & set(world.tables)
    assert len(may) >= 20, sorted(may)
    row_of = {t: pk for t, label, _key, pk in world.index if label == "A"}
    moved, tried = [], 0
    for table in sorted(may & set(row_of)):
        columns = {c["name"] for c in world.meta[table]["cols"]}
        for actor in ("partner", "manager", "exec_assigned", "reviewer"):
            homes = [("firm_id", matrix.FIRM2), ("client_id", matrix.CLIENT_X)] + ([("client_id", matrix.CLIENT_B)] if actor != "partner" else [])
            for column, home in homes:
                if column not in columns:
                    continue
                tried += 1
                said = _as(world, actor, f"WITH u AS (UPDATE public.{matrix.qi(table)} SET {column} = {matrix.lit(home)} "
                                         f"WHERE {matrix._pk_expr(world.meta[table]['pk'])} = {matrix.lit(row_of[table])} RETURNING 1) SELECT 'moved:' || count(*) FROM u;")
                if "moved:1" in said.stdout:
                    moved.append((actor, table, column, home))
    assert tried > 150 and not moved, f"{tried} moves tried; these went through: {moved}"


# ── the migration ───────────────────────────────────────────────────────────
@needs_pg
@pytest.mark.usefixtures("the_nine_958_named")
def test_it_is_idempotent_and_leaves_one_read_policy_for_each_table(world):
    names = ", ".join(f"'{t}_read_tier'" for t in tiers())
    count = f"SELECT count(*) || '|' || count(DISTINCT polrelid) FROM pg_policy WHERE polname IN ({names}) AND NOT polpermissive AND polcmd = 'r';"
    matrix._ok(world.dsn, MIGRATION)
    matrix._ok(world.dsn, MIGRATION)
    n = len(tiers())
    assert matrix._ok(world.dsn, count) == f"{n}|{n}"


def test_the_patterns_are_all_used_or_gone():
    used = collections.Counter(reviewed().values())
    assert set(used) == set(PATTERNS), f"a pattern nothing follows: {sorted(set(PATTERNS) - set(used))}"
