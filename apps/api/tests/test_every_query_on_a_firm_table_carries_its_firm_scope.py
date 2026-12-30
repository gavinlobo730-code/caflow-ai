"""
Every query on a table that carries a `firm_id` carries its firm's scope, or says on a
frozen list why it does not (engineering-28).

THE RULE

    The service-role key bypasses row-level security, so the `.eq("firm_id", ...)` in
    application code is the PRIMARY tenant control in this product (CLAUDE.md,
    "Tenancy and access"), with RLS as defence in depth. Nothing checked that a query
    HAS one. The only thing that has ever found a missing filter is an audit reading
    the code, and an audit is a snapshot: the next route written is unreviewed.

    So this reads every PostgREST chain in `apps/api` (`tests/_firm_scope_scan.py`) and
    asks of each one that touches a table with a `firm_id` column: is it scoped?

      * by a firm FILTER (`.eq("firm_id", ...)`, `.in_`, `.match`, `.or_`, an embedded
        parent's), or a PAYLOAD carrying `firm_id` for an insert or upsert;
      * or CHILD-BY-PARENT: it is keyed on an id that a verified gate looked at, that
        was already used as the primary key of a scoped read, that came out of a scoped
        read or a call handed the firm, that is the caller's own identity, or that a
        helper's callers are ALL judged to have checked;
      * or the table has no firm column (its tenant is its parent's, and that is the
        assignment-scope rule's business, not this one's: the census counts them).

    A repository method, a function whose firm filter is conditional on an optional
    `firm_id`, a helper keyed on its parameters and a helper that inserts a payload it
    is handed are not judged alone: their CALLERS are, as the query the call stands for.

    What remains is `tests/fixtures/firm_scope_allowlist.txt`: every chain the reader
    cannot clear, with a category and a note naming what that category's check reads.

WHERE THE TABLE SET COMES FROM

    The production snapshot (`tests/fixtures/production_schema_*.json`), plus the
    tables a migration NEWER than the snapshot gives a `firm_id` (its meta file says
    which migration it was taken after). Never a list written here: a list is how the
    next table is the one nobody added.

THE ALLOWLIST IS AN EXACT EQUALITY, IN BOTH DIRECTIONS

    Like `scripts/ci/ruff_baseline.txt`. A new unscoped chain fails until somebody
    writes down why it is fine. A line whose chain no longer exists (somebody fixed
    it) ALSO fails, so a fix deletes its own line in the same commit and the list can
    only shrink on its own. The chain count per key is part of the equality.

    A category is not a pass. Each one has a check that reads the code and fails when
    the claim stops being true: a gate that is deleted, a lookup that stops raising,
    a function that gains a caller. The checks prove that the named evidence EXISTS and
    is where the note says; they do not prove it is sufficient, which is a reviewer's
    job and the reason the categories are few and named.

WHAT THIS DOES NOT SEE (and says so rather than implying it does)

    * The VALUE of a firm filter. `.eq("firm_id", x)` is read as scoped; whether `x` is
      the caller's firm is not. Two structural tests bound that from the outside: no
      route handler other than the platform console takes a `firm_id`, and no request
      model has a `firm_id` field.
    * `.rpc()` calls: a function takes the firm as an argument and there is no filter to
      read (the census does not count them; migration 475's catalogue check does).
    * A chain whose table is named by a variable (counted, budgeted, judged as though it
      had a firm column) or whose filters sit somewhere else (counted).
    * A call inside a `_USE_MOCK` branch is read as no query, which in production it is not: it goes with those branches (POST-A-043).
    * A call the reader cannot tie to its helper by name: a same-name call it cannot
      resolve BLOCKS clearing that helper rather than being guessed at (counted).

WHAT IT USED TO BE FOOLED BY, AND IS NOT SINCE 31-12-2026 (POST-A-019)

    An independent review found that the clearing evidence was name-based. Closed in slices, each with controls below that fail on the reader as it was:
    * a filter that only MENTIONS the firm column, and `.from_("t")` read as no query (22-11-2026);
    * an allowlist line bound to a count and not to the chain's text (28-11-2026: `chain=`);
    * a gate on a path the read can run without, a yes-or-no gate nobody acts on, a check that refuses nothing it did not find under the firm, and a reference
      read off another row that the database does not tie to the tenant (29-11-2026);
    * the 18 tables with no firm column that hold one client's rows (`CHILD_TABLES`: document lines, payslips, allocations, workflow steps). They were not judged
      at all: a read of a journal's lines by an entry id from the request was invisible here. They are judged like any other table, and every other table with no
      firm column is named with what it is (`NOT_ONE_FIRMS_ROWS`), so a relation the snapshot does not know is red and not silent;
    * a gate known by its name: a function that PROVABLY looks its own argument up under the firm, on every path, and refuses, vouches for exactly that argument
      (`named_row_ownership.*`), whatever it is called;
    * a call handed the firm whose callee asks the database nothing vouched for what it returned;
    * a helper passed by reference (`HANDED_ON_BY_REFERENCE` names each);
    * sixteen repository methods keyed on an id alone, whose firm was their caller's business: each names the firm in its own statement now.

RUNTIME: one scan of the tree (8 to 18 s on a shared four-CPU machine), one read of the schema
fixture, shared by every test in the module.
"""
from __future__ import annotations

import ast
import functools
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
API = TESTS.parent
sys.path.insert(0, str(TESTS))

import _firm_scope_scan as S  # noqa: E402

ALLOWLIST = TESTS / "fixtures" / "firm_scope_allowlist.txt"
SNAPSHOT = TESTS / "fixtures" / "production_schema_2026-09-03.json"
SNAPSHOT_META = TESTS / "fixtures" / "production_schema_2026-09-03.meta.json"


# ── The category vocabulary ──────────────────────────────────────────────────

#: category -> what it says. The CHECK for each is `_CHECKS[category]` below.
CATEGORIES = {
    "repository-contract":
        "A repository method keyed on an id, or inserting a payload, whose firm check is "
        "its CALLER's. Every call site is judged by this guard as the query it stands for "
        "(table `repo:<singleton>.<method>`), so a caller that does not carry the firm is a "
        "finding of its own. A NEW bare repository method fails here until it is named.",
    "principal-lookup":
        "Resolves who the caller is from the verified login (the auth id), or reads the "
        "principal's own memberships. There is no firm yet to filter on: finding it is the "
        "point.",
    "bearer-token":
        "Found by a secret, single-use token (a signing link, an invitation) that IS the "
        "credential. The row's own id is then used for the follow-up write.",
    "provider-callback":
        "A payment or email provider's SIGNED callback, correlated by the provider's own "
        "ids. An unsigned request is refused before any of this runs, and the firm is read "
        "off the row that matched.",
    "system-job":
        "The scheduler or the outbox worker acting across every firm by design. No request, "
        "so no tenant to filter on; never reached from a route handler.",
    "platform-admin":
        "The platform owner's cross-tenant console, every route behind "
        "`require_platform_admin`.",
    "numbering-series":
        "The one generic document-numbering read. Its scope is exactly the columns of the "
        "UNIQUE constraint (NUMBER_SERIES), and every series includes `firm_id`.",
    "gated-by-route":
        "A service or domain function reached from a route handler that asserts the client "
        "or the row with a verified gate before calling it (the note names the route and "
        "what it calls). The id arrives checked.",
    "gated-in-function":
        "The same function asserted the client with a gate, or was refused by a callee that "
        "was handed the firm, through a spelling of the value the reader does not connect "
        "to the chain (a batch gate, a dict handed on).",
    "looked-up-first":
        "An earlier call in the same function looked the id up under the firm and raises "
        "when it is not the firm's; the write that follows is keyed on the same id.",
    "from-scoped-row":
        "The id is a field of a row the caller fetched or created under the firm (the note "
        "names where).",
    "child-by-parent":
        "The row is keyed on a parent that was fetched under the firm; its own isolation is "
        "its parent's (migration 016's RLS reads it through the parent).",
    "own-insert-id":
        "The id belongs to a row the engine has just created from an id the route gated.",
    "payload-with-firm":
        "An insert whose payload carries `firm_id` in a dict the function builds, handed "
        "through a call the reader does not follow.",
    "helper-of-allowlisted-call":
        "A helper keyed on its parameters. The guard clears it when every call to it is "
        "judged scoped; here a call to it sits on this list under its own category, so the "
        "helper's chain is the same finding seen from the other side.",
    "unreachable-code":
        "No production caller: nothing in routers, services, domain or jobs calls it. "
        "WIRING IT UP would need its firm scope written first.",
    "reported-exposure":
        "A real cross-tenant exposure that was found and NOT fixed because the right fix is "
        "not obvious or changes behaviour. One sentence in the note says what it is.",
}

#: The tokens a category's note must carry (what its check reads).
REQUIRES = {
    "gated-by-route": ("route",),
    "gated-in-function": ("gate",),
    "own-insert-id": ("gate",),
    "looked-up-first": ("lookup",),
    "from-scoped-row": ("source",),
    "child-by-parent": ("source",),
    "bearer-token": ("token",),
    "provider-callback": ("signature",),
    "unreachable-code": ("symbol",),
}

#: Real exposures found and not fixed. None was left unfixed by this change; a key is
#: added here, with the sentence in its note, only by the person who finds the next one.
REPORTED_EXPOSURES: tuple = ()

#: What the reader cannot read, pinned EXACTLY. A new `.table(variable)` or a chain
#: handed on without a visible filter is a decision somebody makes on purpose.
#: 41 -> 40 on 18-10-2026 (POST-A-156/POST-C-204): the AS 18 note's transfer-pricing query, which named the loans table by a
#: variable, was removed with the claim it served. The budget only ever moves on purpose.
#: 40 -> 37 on 24-10-2026 (POST-A-331, fourth slice): the bank settlement of an invoice or bill, its undo and the application of a
#: party's credit named their table in a variable; they write through `services/document_header_writer`, whose six statements are
#: literal chains the reader can read.
#: 37 -> 38 and 8 -> 9 on 26-10-2026 (POST-A-339): `core/acting_client.ActingClient.table(name)` hands the name its caller gave to the
#: wrapped client and only labels the request with the person it acts for; it is a pass-through, and the calls that reach it name
#: their table (and carry their firm) as literal chains the reader reads at their own call site.
#: 38 -> 39 and 9 -> 10 on 22-11-2026 (POST-A-019, first slice): the reader now sees `.from_("t")`, the alias supabase-py offers for
#: `.table("t")`, which it used to read as no query at all. The one use in the server is the same pass-through's twin,
#: `ActingClient.from_(name)`; nothing else in the server names a table by the alias, and a query that does is now judged like any other.
#: 39 -> 41 on 27-12-2026 (POST-A-942): `services/party_dependencies.recorded_against` asks a LIST of tables whether anything names an imported
#: party, one query for the list and one for the party's own table; each carries `.eq("firm_id", firm_id)` in the same chain, where it can be read.
#: 41 -> 40 the same day: the rollback's own delete names its two tables outright.
#: 10 -> 11 on 27-12-2026 (POST-C-157): `services/catalogue_usage.what_uses_items` reads a document's LINES through the pager. Seven of those tables
#: have no firm of their own, so the read is by the item's id (read under the firm by both callers) and a line counts only where its document is
#: found with `.eq("firm_id", firm_id)`; every other read in the function carries that filter. It was a read of one item in the router, unpaged.
#: 40 -> 36 on 28-12-2026 (POST-A-008): the related-party loans are named outright in the four places that used a constant.
#: 35 -> 34 on 31-12-2026 (POST-A-972): the old store of party credit left, and its one read of a document by a variable table with it.
#: 5 -> 15 on 31-12-2026 (POST-A-019), and no call changed: the helpers that read a CHILD table by its parent's id are judged at their callers now, and ten calls
#: share a name with one of them without being provably to it: five to another module's `build` (a PDF page, a statement, a posting), an object's own
#: `capital_goods`, `services` and `journal_for_payroll` (each made with the firm just above), the stock transfer, and the Tally rollback's two (which hand the firm).
UNREADABLE_BUDGET = {
    "table_named_by_a_variable": 34,
    "handed_on_without_a_visible_firm_filter": 11,
    "same_name_calls_not_provably_the_helper": 15,
}


#: The tables with no firm column that hold ONE CLIENT'S rows all the same: each hangs from a parent that carries the firm, by the column named here. They
#: were not judged until 31-12-2026 (POST-A-019): a read of `journal_lines` by an entry id taken from the request was invisible to this guard. They are
#: judged now like any table with a firm column, so a chain on one is cleared when its parent's id was read, refused or created under the firm, and is on the
#: frozen list with where that happened when the reader cannot see it.
CHILD_TABLES = {
    "client_sales_invoice_lines": "sales_invoice_id", "credit_note_lines": "credit_note_id", "debit_note_lines": "debit_note_id",
    "journal_lines": "journal_entry_id", "party_refund_lines": "refund_id", "payroll_slips": "run_id", "purchase_bill_lines": "bill_id",
    "purchase_credit_note_lines": "credit_note_id", "purchase_payment_allocations": "purchase_payment_id", "receipt_allocations": "receipt_id",
    "recurring_invoice_template_lines": "template_id", "recurring_journal_template_lines": "template_id",
    "recurring_purchase_bill_template_lines": "template_id", "sales_debit_note_lines": "debit_note_id", "task_dependencies": "task_id",
    "task_escalations": "task_id", "workflow_action_logs": "instance_id", "workflow_steps": "template_id",
}

#: The rest of what the server reads that has no firm column, and why no firm's scope belongs on it.
NOT_ONE_FIRMS_ROWS = {
    "firms": "the firm itself: its own id IS the firm, and a chain on it is keyed on that id",
    "platform_admins": "the platform owner's own pages", "platform_audit": "the platform owner's own pages",
    "platform_purge_requests": "the platform owner's own pages", "closed_account_markers": "a sign-in whose firm is gone, by its auth id",
    "signup_links": "a firm that does not exist yet", "email_suppressions": "an address the mail provider refuses, for every firm",
    "currencies": "reference data", "fx_rates": "reference data (global on purpose, migration 503)", "gst_rate_list": "reference data",
    "due_date_extensions": "reference data: a statutory date moved for everybody",
}


# ── Read once ────────────────────────────────────────────────────────────────

@functools.lru_cache(maxsize=1)
def schema() -> dict:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def firm_tables() -> frozenset[str]:
    """Every table the guard judges: the ones with a firm column, and the ones whose firm is their parent's."""
    return firm_column_tables() | frozenset(CHILD_TABLES)


@functools.lru_cache(maxsize=1)
def firm_column_tables() -> frozenset[str]:
    meta = json.loads(SNAPSHOT_META.read_text(encoding="utf-8"))
    return frozenset(S.firm_tables_from_snapshot(schema())
                     | S.firm_tables_from_newer_migrations(
                         API / "migrations", meta["applied_through_migration"]))


@functools.lru_cache(maxsize=1)
def scan():
    chains, gates, unparsed, targets = S.scan_tree(API, set(firm_tables()), return_targets=True)
    return chains, gates, unparsed, targets


@functools.lru_cache(maxsize=1)
def current() -> dict[tuple, int]:
    return S.unscoped(scan()[0], set(firm_tables()))


@functools.lru_cache(maxsize=1)
def current_shapes() -> dict[tuple, str]:
    return S.unscoped_shapes(scan()[0], set(firm_tables()))


@dataclass
class Entry:
    key: tuple
    count: int
    category: str
    note: str
    line: int
    tokens: dict = field(default_factory=dict)

    @property
    def file(self) -> str: return self.key[0]
    @property
    def function(self) -> str: return self.key[1]
    @property
    def table(self) -> str: return self.key[2]
    @property
    def op(self) -> str: return self.key[3]


def load_allowlist(text: str) -> dict[tuple, Entry]:
    out: dict[tuple, Entry] = {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(" | ")]
        if len(parts) < 6:
            raise ValueError(f"allowlist line {n}: expected file | function | table | op | count | "
                             f"category [| note], got {raw!r}")
        file, function, table, op, count, category = parts[:6]
        note = parts[6] if len(parts) > 6 else ""
        key = (file, function, table, op)
        if key in out:
            raise ValueError(f"allowlist line {n}: {key} is listed twice (line {out[key].line})")
        tokens = dict(t.split("=", 1) for t in note.split() if "=" in t)
        out[key] = Entry(key, int(count), category, note, n, tokens)
    return out


def allowlist() -> dict[tuple, Entry]:
    return load_allowlist(ALLOWLIST.read_text(encoding="utf-8"))


def diff(found: dict[tuple, int], allowed: dict[tuple, Entry]):
    """(new, stale): what the tree has that the list does not account for, and what
    the list records that the tree no longer has. Counts are part of the equality."""
    new, stale = [], []
    for key in sorted(set(found) | set(allowed)):
        have = found.get(key, 0)
        want = allowed[key].count if key in allowed else 0
        if have > want:
            new.append((key, have - want))
        elif have < want:
            stale.append((key, want - have))
    return new, stale


def _describe(key: tuple, n: int, chains) -> str:
    detail = next((c.detail for c in chains if c.key == key), "")
    return f"  {n} x {' | '.join(key)}\n      {detail[:140]}"


# ── The rule ─────────────────────────────────────────────────────────────────

def test_every_query_on_a_firm_table_is_scoped_or_named_on_the_frozen_list():
    chains = scan()[0]
    new, stale = diff(current(), allowlist())
    problems = []
    if new:
        problems.append(
            "UNSCOPED, and not on tests/fixtures/firm_scope_allowlist.txt.\n"
            "A query on a table that carries a firm_id must filter on it (.eq('firm_id', ...)),\n"
            "insert a payload that carries it, or be keyed on an id somebody checked. If it\n"
            "is genuinely fine, add a line with a category and a note (and read what the\n"
            "category's check asks); if it is not, that is a cross-tenant read or write:\n"
            + "\n".join(_describe(k, n, chains) for k, n in new))
    if stale:
        problems.append(
            "ON THE LIST, BUT THE CHAIN IS GONE (or there are fewer of it). Delete the line,\n"
            "or lower its count, in the same commit as the fix:\n"
            + "\n".join(f"  {n} x {' | '.join(k)}" for k, n in stale))
    assert not problems, "\n\n".join(problems)


def test_every_line_is_bound_to_the_exact_chains_it_lets_through():
    """A line used to be bound to (file, function, table, operation, count) and not to what the chain SAYS, so `.eq("sign_token", token)`
    could become `.neq("sign_token", "")` and the guard stayed green on a query that now reads every firm's letters (POST-A-019, (3)).
    Every line carries `chain=`, the fingerprint of the text of every operation of every chain under its key."""
    allowed, shapes = allowlist(), current_shapes()
    unbound = sorted(" | ".join(k) for k, e in allowed.items() if "chain" not in e.tokens)
    assert not unbound, "these lines carry no `chain=` fingerprint:\n  " + "\n  ".join(unbound)
    changed = []
    for key, entry in sorted(allowed.items()):
        now = shapes.get(key)
        if now is not None and now != entry.tokens["chain"]:
            detail = next((c.shape for c in scan()[0] if c.key == key and not c.scoped_by), "")
            changed.append(f"  {' | '.join(key)}: listed chain={entry.tokens['chain']}, the code is now chain={now}\n      {detail[:220]}")
    assert not changed, (
        "THE CODE UNDER THESE LINES CHANGED. A line lets through the chain it was written for, not whatever is at that key now. Read the chain "
        "again: if it is still fine for the line's reason, write the new fingerprint into the line; if it is not, it needs its firm scope.\n"
        + "\n".join(changed))


def test_a_predicate_loosened_under_a_standing_key_turns_the_guard_red():
    """The negative control, on a real line: the signing link's lookup by its token. Loosening the token's equality keeps the file, the
    function, the table, the operation and the count, which is all a line used to be bound to."""
    rel = "routers/engagement_sign_public.py"
    before = (API / rel).read_text(encoding="utf-8")
    assert before.count('.eq("sign_token", stored)') >= 1
    after = before.replace('.eq("sign_token", stored)', '.neq("sign_token", "")', 1)
    tables = set(firm_tables())
    fp_before = S.unscoped_shapes(S.scan_source(before, rel, tables)[0], tables)
    fp_after = S.unscoped_shapes(S.scan_source(after, rel, tables)[0], tables)
    moved = sorted(k for k in fp_before if fp_after.get(k) != fp_before[k])
    assert moved, "loosening the token's equality left every fingerprint as it was"
    key = moved[0]
    assert S.unscoped(S.scan_source(after, rel, tables)[0], tables).get(key) == S.unscoped(S.scan_source(before, rel, tables)[0], tables).get(key), \
        "the count moved, so this control would be caught without the fingerprint and proves nothing about it"
    assert allowlist()[key].tokens["chain"] == fp_before[key], "the listed fingerprint is not the one the unchanged code makes"


def test_the_fingerprint_reads_every_operation_and_not_the_first_two_hundred_characters():
    """`detail` is cut at 200 characters for a failure message. A fingerprint over that would miss a change past the cut, which is where a
    long chain keeps its filters."""
    tables = {"customers"}
    pad = ", ".join(f"c{i}" for i in range(60))
    one = f'def f(db, k):\n    return db.table("customers").select("{pad}").eq("token", k).execute()\n'
    two = one.replace('.eq("token", k)', '.neq("token", "")')
    a = S.unscoped_shapes(S.scan_source(one, "services/x.py", tables)[0], tables)
    b = S.unscoped_shapes(S.scan_source(two, "services/x.py", tables)[0], tables)
    assert a and a != b
    assert S.fingerprint(["x", "y"]) == S.fingerprint(["y", "x"]), "the order chains are found in must not move the fingerprint"


def test_the_list_is_well_formed_and_every_category_is_one_the_guard_knows():
    entries = allowlist()
    problems = []
    for e in entries.values():
        if e.category not in CATEGORIES:
            problems.append(f"line {e.line}: unknown category {e.category!r}")
            continue
        if e.count < 1:
            problems.append(f"line {e.line}: a count below 1 is a line to delete")
        for token in REQUIRES.get(e.category, ()):
            if not e.tokens.get(token):
                problems.append(f"line {e.line}: category {e.category} needs a `{token}=` in its note")
    ordered = sorted(entries)
    if list(entries) != ordered:
        problems.append("the list is not sorted by (file, function, table, operation)")
    assert not problems, "\n".join(problems)


def test_nothing_on_the_list_is_a_reported_exposure_nobody_listed_here():
    in_file = {k for k, e in allowlist().items() if e.category == "reported-exposure"}
    assert in_file == set(REPORTED_EXPOSURES), (
        "A `reported-exposure` line is a cross-tenant defect that is known and unfixed. It is "
        "pinned in REPORTED_EXPOSURES so that one cannot be added quietly, and the note must say "
        "in one sentence what it is.")
    for k in REPORTED_EXPOSURES:
        assert len(allowlist()[k].note) >= 40


# ── Each category's claim is checked against the code ────────────────────────

class Ctx:
    """What a category's check reads: the tree's chains, its gates, its call targets."""

    def __init__(self):
        self.chains, _g, _u, self.targets = scan()
        self.gates = S.verified_gates(API)
        self.entries = allowlist()
        self._fn: dict[str, dict] = {}
        self._calls: dict[str, list] = {}

    def chains_of(self, entry: Entry):
        return [c for c in self.chains if c.key == entry.key and not c.scoped_by]

    def source(self, rel: str) -> str:
        return (API / rel).read_text(encoding="utf-8")

    def functions(self, rel: str) -> dict:
        got = self._fn.get(rel)
        if got is None:
            idx = S._index(self.source(rel), rel)
            got = {}
            for n in idx.parent:
                if isinstance(n, S.FN):
                    enc = S._qualname(n, idx.parent)
                    got[(enc + "." if enc != "<module>" else "") + n.name] = n
            self._fn[rel] = got
        return got

    def function(self, rel: str, name: str):
        fns = self.functions(rel)
        if name in fns:
            return fns[name]
        simple = [n for q, n in fns.items() if q.split(".")[-1] == name.split(".")[-1]]
        return simple[0] if len(simple) == 1 else None

    def text_of(self, rel: str, node: ast.AST) -> str:
        lines = self.source(rel).splitlines()
        return "\n".join(lines[node.lineno - 1:node.end_lineno])


def _simple(function: str) -> str:
    return S._simple_name(function)


def _calls_gate(ctx: Ctx, node: ast.AST, extra: tuple = ()) -> str | None:
    """The name of a verified gate (or of one of `extra`) the function calls."""
    for name in S._called_names(node):
        if name in extra:
            return name
        if S.GATE_RE.match(name) and name in ctx.gates:
            return name
    return None


def check_repository_contract(e: Entry, ctx: Ctx) -> list[str]:
    if not e.file.startswith("repositories/"):
        return [f"{e.key}: only a repository method is a repository contract"]
    cls, _, method = e.function.partition(".")
    method = method.split(".")[0]
    tree = ast.parse(ctx.source(e.file))
    singleton = None
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) \
                and isinstance(n.value.func, ast.Name) and n.value.func.id == cls \
                and isinstance(n.targets[0], ast.Name):
            singleton = n.targets[0].id
    if singleton is None:
        return [f"{e.key}: {cls} has no module-level singleton, so no call site resolves to it and "
                f"nothing judges its callers"]
    if method not in ctx.targets.repos.get(singleton, {}):
        return [f"{e.key}: {singleton}.{method} is not a target the guard judges at call sites"]
    return []


def check_principal(e: Entry, ctx: Ctx) -> list[str]:
    if e.table.startswith(("call:", "repo:")):
        return []
    return [f"{c.file}:{c.line} is keyed on neither an auth id nor the principal's own user id: "
            f"{c.detail[:90]}" for c in ctx.chains_of(e)
            if not re.search(r"auth_user_id|portal_user_id|user_id", c.detail)]


def check_bearer(e: Entry, ctx: Ctx) -> list[str]:
    node = ctx.function(e.file, e.function)
    if node is None:
        return [f"{e.key}: the function is not in {e.file}"]
    problems = []
    if "token" not in ctx.text_of(e.file, node).lower():
        problems.append(f"{e.key}: the function never handles a token")
    if e.tokens["token"] not in ctx.source(e.file):
        problems.append(f"{e.key}: `{e.tokens['token']}` is not in {e.file}")
    return problems


def check_provider(e: Entry, ctx: Ctx) -> list[str]:
    node = ctx.function(e.file, e.tokens["signature"])
    if node is None:
        return [f"{e.key}: signature={e.tokens['signature']} is not a function in {e.file}"]
    text = ctx.text_of(e.file, node).lower()
    return [] if ("verif" in text or "signature" in text) else [
        f"{e.key}: {e.tokens['signature']} no longer verifies a signature"]


def check_system_job(e: Entry, ctx: Ctx) -> list[str]:
    problems = []
    if not (e.file.startswith("jobs/") or e.file == "services/email_outbox_service.py"):
        problems.append(f"{e.key}: a system job lives under jobs/ or is the outbox worker")
    problems += [f"{c.file}:{c.line} sits in an HTTP handler" for c in ctx.chains_of(e) if c.is_route]
    return problems


def check_platform(e: Entry, ctx: Ctx) -> list[str]:
    problems = []
    for q, node in ctx.functions("routers/platform.py").items():
        if S._is_route(node) and "platform_admin" not in ast.unparse(node.args):
            problems.append(f"routers/platform.py::{q} is a route without a platform-admin dependency")
    return problems


def check_numbering(e: Entry, ctx: Ctx) -> list[str]:
    from services import numbering
    return [f"NUMBER_SERIES[{t!r}] is not scoped by firm_id: {scope}"
            for t, (_f, scope) in numbering.NUMBER_SERIES.items() if "firm_id" not in scope]


def check_unreachable(e: Entry, ctx: Ctx) -> list[str]:
    symbol = e.tokens["symbol"]
    cls, _, methods = symbol.partition(".")
    problems = []
    defining = e.file
    if not methods:
        for rel, line in _call_sites(ctx, cls):
            problems.append(f"{rel}:{line} calls {cls}, which this list says nobody does")
        return problems
    methods = set(methods.split(","))
    singleton = None
    for n in ast.parse(ctx.source(defining)).body:
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) \
                and isinstance(n.value.func, ast.Name) and n.value.func.id == cls \
                and isinstance(n.targets[0], ast.Name):
            singleton = n.targets[0].id
    for path in S.source_files(API):
        rel = str(path.relative_to(API))
        src = path.read_text(encoding="utf-8")
        if cls not in src and not (singleton and singleton in src):
            continue
        tree = ast.parse(src)
        aliases = {singleton} if singleton else set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) \
                    and isinstance(n.value.func, ast.Name) and n.value.func.id == cls:
                aliases |= {t.id for t in n.targets if isinstance(t, ast.Name)}
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in methods:
                recv = n.func.value
                direct = isinstance(recv, ast.Call) and isinstance(recv.func, ast.Name) and recv.func.id == cls
                if direct or (isinstance(recv, ast.Name) and recv.id in aliases):
                    problems.append(f"{rel}:{n.lineno} calls {cls}.{n.func.attr}, which this list "
                                    f"says nobody does")
    return problems


def _call_sites(ctx: Ctx, name: str) -> list[tuple[str, int]]:
    got = ctx._calls.get(name)
    if got is None:
        got = []
        for path in S.source_files(API):
            rel = str(path.relative_to(API))
            src = path.read_text(encoding="utf-8")
            if name not in src:
                continue
            idx = S._index(src, rel)
            for n in idx.attr_calls + idx.name_calls:
                called = n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
                if called == name and S._qualname(n, idx.parent).split(".")[-1] != name:
                    got.append((rel, n.lineno))
        ctx._calls[name] = got
    return got


def check_route(e: Entry, ctx: Ctx) -> list[str]:
    rel, _, fn = e.tokens["route"].partition("::")
    node = ctx.function(rel, fn)
    if node is None:
        return [f"{e.key}: route={e.tokens['route']} does not exist"]
    problems = []
    if not S._is_route(node):
        problems.append(f"{e.tokens['route']} is not an HTTP handler")
    gate = _calls_gate(ctx, node, ("assert_client_access", "can_access_client"))
    if gate is None:
        problems.append(f"{e.tokens['route']} no longer calls a verified gate before it reaches "
                        f"{e.function}")
    via = e.tokens.get("via") or (e.table[5:] if e.table.startswith("call:") else _simple(e.function))
    if via not in S._called_names(node):
        problems.append(f"{e.tokens['route']} no longer calls `{via}`")
    return problems


def check_gate_in_function(e: Entry, ctx: Ctx) -> list[str]:
    node = ctx.function(e.file, e.function)
    if node is None:
        return [f"{e.key}: the function is not in {e.file}"]
    gate = e.tokens["gate"]
    if gate not in S._called_names(node):
        return [f"{e.key}: {e.function} no longer calls `{gate}`"]
    if S.GATE_RE.match(gate) and gate not in ctx.gates:
        return [f"{e.key}: `{gate}` is not a verified gate (its definition does not name the firm "
                f"or call one that does)"]
    return []


def check_looked_up_first(e: Entry, ctx: Ctx) -> list[str]:
    node = ctx.function(e.file, e.function)
    if node is None:
        return [f"{e.key}: the function is not in {e.file}"]
    name = e.tokens["lookup"]
    handed = [c for c in ast.walk(node) if isinstance(c, ast.Call)
              and (getattr(c.func, "attr", None) == name or getattr(c.func, "id", None) == name)
              and S._handed_the_firm(c)]
    if not handed:
        return [f"{e.key}: {e.function} no longer calls `{name}` with the firm"]
    definition = ctx.function(e.file, name) or ctx.function(e.file, f"{e.function.split('.')[0]}.{name}")
    if definition is None or not S._code_mentions_firm(definition):
        return [f"{e.key}: `{name}` is not defined in {e.file} or does not name the firm"]
    if not any(isinstance(n, ast.Raise) for n in ast.walk(definition)):
        return [f"{e.key}: `{name}` no longer raises when the row is not the firm's"]
    return []


def check_source(e: Entry, ctx: Ctx) -> list[str]:
    rel, _, fn = e.tokens["source"].partition("::")
    if fn != "<module>" and ctx.function(rel, fn) is None:          # `<module>`: a table of reads written as lambdas at the top of the file
        return [f"{e.key}: source={e.tokens['source']} does not exist"]
    simple = fn.split(".")[-1]
    scoped = [c for c in ctx.chains if c.file == rel and c.function.split(".")[-1] == simple
              and (c.scoped_by or "").split(":")[0] in ("filter", "payload", "post-fetch")]          # read under it, created for it, or compared with it
    return [] if scoped else [f"{e.key}: {e.tokens['source']} no longer reads or creates anything under the firm"]


def check_payload_with_firm(e: Entry, ctx: Ctx) -> list[str]:
    node = ctx.function(e.file, e.function)
    if node is None:
        return [f"{e.key}: the function is not in {e.file}"]
    for n in ast.walk(node):
        if isinstance(n, ast.Dict) and S._dict_has_firm(n):
            return []
    return [f"{e.key}: {e.function} builds no payload with a firm_id any more"]


def check_helper_of_call(e: Entry, ctx: Ctx) -> list[str]:
    """Some call to this helper is on the list under a category that is not this one
    (or is itself such a helper whose own support is, down to a real reason)."""
    name = _simple(e.function)

    def supported(entry: Entry, seen: frozenset) -> bool:
        target = _simple(entry.function)
        for other in ctx.entries.values():
            if other.table != f"call:{target}" or other.key in seen:
                continue
            if other.category != "helper-of-allowlisted-call" \
                    or supported(other, seen | {entry.key}):
                return True
        return False

    return [] if supported(e, frozenset()) else [
        f"{e.key}: no allowlisted call to `{name}` stands behind this helper, so the guard cleared "
        f"nothing and the helper should be judged on its own"]


def check_reported(e: Entry, ctx: Ctx) -> list[str]:
    return [] if len(e.note) >= 40 else [f"{e.key}: a reported exposure says in a sentence what it is"]


_CHECKS = {
    "repository-contract": check_repository_contract,
    "principal-lookup": check_principal,
    "bearer-token": check_bearer,
    "provider-callback": check_provider,
    "system-job": check_system_job,
    "platform-admin": check_platform,
    "numbering-series": check_numbering,
    "gated-by-route": check_route,
    "gated-in-function": check_gate_in_function,
    "own-insert-id": check_gate_in_function,
    "looked-up-first": check_looked_up_first,
    "from-scoped-row": check_source,
    "child-by-parent": check_source,
    "payload-with-firm": check_payload_with_firm,
    "helper-of-allowlisted-call": check_helper_of_call,
    "unreachable-code": check_unreachable,
    "reported-exposure": check_reported,
}


def test_every_category_has_a_check_and_the_checks_are_the_vocabulary():
    assert set(_CHECKS) == set(CATEGORIES)


def test_what_each_allowlisted_line_claims_is_still_true_of_the_code():
    ctx = Ctx()
    problems: list[str] = []
    for e in ctx.entries.values():
        problems += _CHECKS[e.category](e, ctx)
    assert not problems, (
        "An allowlisted line says something about the code (a gate is called, a lookup raises,\n"
        "a function has no caller) and the code no longer agrees. Re-read the function; either\n"
        "the claim is false and the chain is a finding, or the note is stale:\n  "
        + "\n  ".join(problems))


# ── What the reader could not read is counted, not ignored ───────────────────

def test_the_chains_the_reader_cannot_read_are_budgeted_exactly():
    census = S.census(scan()[0], set(firm_tables()))
    # A child table has no firm column, so "no firm filter you can see" says nothing of it: its lines are on the frozen list one by one.
    census["handed_on_without_a_visible_firm_filter"] = S.census(scan()[0], set(firm_column_tables()))["handed_on_without_a_visible_firm_filter"]
    got = {k: census[k] for k in UNREADABLE_BUDGET}
    assert got == UNREADABLE_BUDGET, (
        f"The reader's blind spots moved: {got} against the budget {UNREADABLE_BUDGET}. A table named "
        "by a variable, a chain handed on without a firm filter you can see, or a same-name call "
        "that cannot be tied to its helper is a place a missing filter would not be found. Add the "
        "scope where the reader can see it, or move the budget on purpose.")
    assert scan()[2] == 0, "a file under apps/api no longer parses, so none of its queries was read"


def test_the_scan_covers_what_it_claims_to_and_no_evidence_kind_went_vacuous():
    census = S.census(scan()[0], set(firm_tables()))
    assert census["judged"] >= 2200, census
    # 450 -> 440 on 26-10-2026 (POST-A-339): the four unscoped DocumentRepository methods took the firm in their own filter and left
    # the frozen list, so the fourteen call sites that had to be judged as queries on their account no longer are (462 -> 448).
    # 440 -> 430 on 29-10-2026 (POST-A-322): the retired compliance "System B" repository and its three routes took their
    # queries with them, so the calls judged as queries fall by four (440+ -> 436); the floor stays a few under the count.
    # 430 -> 425 on 3-12-2026 (POST-B-193): the earlier fee engine's writers, its invoice generator, its receipt service and its
    # overdue sweep were deleted with the routes that called them, and their calls judged as queries went with them (436 -> 427).
    assert census["calls_judged_as_queries"] >= 425, census
    for kind in ("filter", "payload", "gate", "flow", "parent-read", "callers", "pass-through",
                 "principal", "post-fetch"):
        assert census["by_evidence"].get(kind, 0) > 0, (
            f"no chain is cleared by `{kind}` any more: either the reader stopped recognising it "
            f"or the pattern is gone; {census['by_evidence']}")
    assert census["by_evidence"]["unscoped"] == sum(current().values())


def test_the_firm_table_set_comes_from_the_snapshot_and_newer_migrations():
    meta = json.loads(SNAPSHOT_META.read_text(encoding="utf-8"))
    tables = firm_tables()
    from_snapshot = {t for t, cols in schema().items() if "firm_id" in cols}
    assert from_snapshot <= tables
    assert len(from_snapshot) >= 290
    for sentinel in ("customers", "vendors", "clients", "journal_entries", "purchase_bills",
                     "payroll_runs", "client_sales_invoices", "receipts", "gstr1_returns"):
        assert sentinel in tables, sentinel
    # Tables created after the snapshot, so a table-set read from the snapshot alone would
    # let every one of them through unscoped.
    for newer in ("ai_firm_budgets", "email_outbox", "scheduler_claims", "gst_credit_ledger_openings"):
        assert newer in tables, newer
    assert isinstance(meta["applied_through_migration"], int)


def test_a_table_a_newer_migration_gives_a_firm_id_is_a_firm_table(tmp_path):
    (tmp_path / "470_old.sql").write_text(
        "CREATE TABLE public.zz_old (id uuid, firm_id uuid);", encoding="utf-8")
    (tmp_path / "477_new.sql").write_text(
        "CREATE TABLE IF NOT EXISTS public.zz_new (\n  id uuid primary key,\n  firm_id uuid not null,\n"
        "  note text\n);\n-- CREATE TABLE public.zz_commented (firm_id uuid);\n"
        "ALTER TABLE public.zz_existing ADD COLUMN IF NOT EXISTS firm_id uuid;\n"
        "CREATE TABLE public.zz_plain (id uuid, name text);", encoding="utf-8")
    (tmp_path / "477_new_rollback.sql").write_text(
        "CREATE TABLE public.zz_rollback (firm_id uuid);", encoding="utf-8")
    found = S.firm_tables_from_newer_migrations(tmp_path, 470)
    assert found == {"zz_new", "zz_existing"}


# ── The value of a firm filter, bounded from the outside ─────────────────────

def test_no_route_outside_the_platform_console_takes_a_firm_id_from_the_request():
    offenders = []
    for path in S.source_files(API):
        rel = str(path.relative_to(API))
        if not rel.startswith("routers/") or rel == "routers/platform.py":
            continue
        src = path.read_text(encoding="utf-8")
        if "firm_id" not in src:
            continue
        for n in S._index(src, rel).parent:
            if isinstance(n, S.FN) and S._is_route(n) and "firm_id" in S._fn_params(n):
                offenders.append(f"{rel}::{n.name}")
    assert not offenders, (
        "A route that takes a firm_id from the request lets the caller choose the tenant the "
        f"service-role key then filters on: {offenders}")


def test_no_request_model_has_a_firm_id_field():
    offenders = []
    for path in sorted((API / "models").rglob("*.py")):
        for c in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(c, ast.ClassDef) and re.search(r"(In|Create|Update|Request|Body|Payload)$", c.name):
                for b in c.body:
                    if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name) \
                            and b.target.id == "firm_id":
                        offenders.append(f"{path.relative_to(API)}::{c.name}")
    assert not offenders, f"a request model that names the firm lets the body choose it: {offenders}"


# ── The controls: the guard goes red when it should ──────────────────────────

def _unscoped_in(rel: str, source: str) -> dict[tuple, int]:
    """The unscoped chains the reader finds in ONE file, read on its own."""
    chains = S.scan_source(source, rel, set(firm_tables()), S.verified_gates(API))[0]
    return S.unscoped(chains, set(firm_tables()))


def _newly_unscoped(rel: str, before: str, after: str) -> list[tuple]:
    """What editing a file adds to the unscoped chains found in it (read on its own,
    so a chain the tree-wide pass clears through its callers is in BOTH and cancels)."""
    base = _unscoped_in(rel, before)
    return sorted(k for k, n in _unscoped_in(rel, after).items() if n > base.get(k, 0))


def _guard_verdict(extra: tuple) -> list[tuple]:
    """What the guard reports if the tree gained one more unscoped chain at `extra`."""
    found = dict(current())
    found[extra] = found.get(extra, 0) + 1
    return [k for k, _n in diff(found, allowlist())[0]]


def test_deleting_a_firm_filter_from_a_scoped_query_turns_the_guard_red():
    rel = "routers/firm_hsn_library.py"
    src = (API / rel).read_text(encoding="utf-8")
    needle = 'query = db.table("firm_hsn_library").select("*").eq("firm_id", firm_id)'
    assert src.count(needle) == 1, "the control's premise moved: pick another scoped query"
    mutated = src.replace(needle, 'query = db.table("firm_hsn_library").select("*")')
    added = _newly_unscoped(rel, src, mutated)
    assert added == [(rel, "list_library", "firm_hsn_library", "read")], added
    # The reader sees it, and the guard (which compares against the frozen list) reports it.
    assert _guard_verdict(added[0]) == [added[0]]
    # Nothing is added by leaving the file alone.
    assert _newly_unscoped(rel, src, src) == []


def test_a_query_that_is_gated_not_filtered_survives_losing_its_filter_by_design():
    """The rule is `scoped`, not `filtered`: a read keyed on a client the same function
    asserted with a verified gate is child-by-parent and stays clear. This pins that the
    control above is a CONTROL (it removes the only evidence) and not an accident."""
    rel = "routers/customers.py"
    src = (API / rel).read_text(encoding="utf-8")
    needle = '.eq("firm_id", current_user.get("firm_id")).eq("client_id", client_id))'
    assert src.count(needle) == 1
    assert _newly_unscoped(rel, src, src.replace(needle, '.eq("client_id", client_id))')) == []


_HEAD = "from core.authz import assert_client_access, can_access_client\n\n"
_READ = 'db.table("customers").select("*").eq("client_id", client_id).execute().data'
_GATE = "assert_client_access(current_user, client_id)"

#: (a shape, whether the read is cleared). A gate counts only when the read cannot run without it having run (POST-A-019, (2)).
_GATE_SHAPES = {
    "the gate runs first, on every path":
        (f"def show(db, current_user, client_id, flag):\n    {_GATE}\n    return {_READ}\n", True),
    "the gate sits in an if the read is not in":
        (f"def show(db, current_user, client_id, flag):\n    if flag:\n        {_GATE}\n    return {_READ}\n", False),
    "the gate is an if's own test":
        ("def show(db, current_user, client_id, flag):\n    if not can_access_client(current_user, client_id):\n"
         f"        raise PermissionError(\"no\")\n    return {_READ}\n", True),
    "the gate is in a loop the read comes after":
        (f"def show(db, current_user, client_id, items):\n    for _i in items:\n        {_GATE}\n    return {_READ}\n", False),
    "a broad handler swallows the gate's refusal and the read is after it":
        (f"def show(db, current_user, client_id, flag):\n    try:\n        {_GATE}\n    except Exception:\n        pass\n"
         f"    return {_READ}\n", False),
    "the handler raises again":
        (f"def show(db, current_user, client_id, flag):\n    try:\n        {_GATE}\n    except Exception:\n        raise\n"
         f"    return {_READ}\n", True),
    "the read is in the same try as the gate":
        (f"def show(db, current_user, client_id, flag):\n    try:\n        {_GATE}\n        return {_READ}\n"
         "    except Exception:\n        return None\n", True),
    "a yes-or-no gate whose answer is thrown away":
        (f"def show(db, current_user, client_id, flag):\n    can_access_client(current_user, client_id)\n    return {_READ}\n", False),
    "a yes-or-no gate whose answer is kept and never read":
        (f"def show(db, current_user, client_id, flag):\n    ok = can_access_client(current_user, client_id)\n    return {_READ}\n",
         False),
    "a yes-or-no gate whose kept answer is acted on":
        ("def show(db, current_user, client_id, flag):\n    ok = can_access_client(current_user, client_id)\n    if not ok:\n"
         f"        raise PermissionError(\"no\")\n    return {_READ}\n", True),
    "the gate is in a function that is only defined":
        (f"def show(db, current_user, client_id, flag):\n    def later():\n        {_GATE}\n    return {_READ}\n", False),
}


@pytest.mark.parametrize("shape", sorted(_GATE_SHAPES))
def test_a_gate_counts_only_when_the_read_cannot_run_without_it(shape):
    """The reader used to clear a read keyed on an id a gate had been handed anywhere earlier in the function, so a gate in
    a branch the read is not in, a swallowed refusal, a function that is never called, and a yes-or-no gate whose answer
    nothing acts on, all counted. Measured on 29-11-2026:
    six chains in the tree rested on such a gate; five are cleared by other evidence now and the sixth reads `firms`, which
    is not judged."""
    source, cleared = _GATE_SHAPES[shape]
    found = _unscoped_in("routers/_a_control.py", _HEAD + source)
    key = ("routers/_a_control.py", "show", "customers", "read")
    assert (key not in found) is cleared, f"{shape}: {found}"


_SCOPED_READ = 'db.table("customers").select("*").eq("id", customer_id).eq("firm_id", firm_id).execute().data[0]'
_KEYED_ON_IT = 'db.table("customers").select("*").eq("id", parent["id"]).execute().data'

#: (a shape, whether the second read is cleared). A value that came out of a scoped read vouches for a later read only when
#: the statement that bound it runs on every path to that read; a failure a handler swallows does not break it (POST-A-019, (2)).
_FLOW_SHAPES = {
    "the value is read on every path":
        (f"def show(db, firm_id, customer_id, flag):\n    parent = {_SCOPED_READ}\n    return {_KEYED_ON_IT}\n", True),
    "the value is read only in a branch the later read is not in":
        (f"def show(db, firm_id, customer_id, flag):\n    parent = {{}}\n    if flag:\n        parent = {_SCOPED_READ}\n"
         f"    return {_KEYED_ON_IT}\n", False),
    "the value is read in a try whose handler carries on":
        (f"def show(db, firm_id, customer_id, flag):\n    parent = None\n    try:\n        parent = {_SCOPED_READ}\n"
         f"    except Exception:\n        parent = None\n    if not parent:\n        return None\n    return {_KEYED_ON_IT}\n", True),
}


@pytest.mark.parametrize("shape", sorted(_FLOW_SHAPES))
def test_a_value_from_a_scoped_read_vouches_only_on_the_paths_it_was_read_on(shape):
    source, cleared = _FLOW_SHAPES[shape]
    found = _unscoped_in("routers/_a_control.py", source)
    key = ("routers/_a_control.py", "show", "customers", "read")
    assert (key not in found) is cleared, f"{shape}: {found}"


_A_LINE = 'db.table("credit_note_lines").select("*").eq("id", line_id).eq("firm_id", firm_id).execute().data[0]'

#: (a shape, whether the second read is cleared). A reference read off a row the firm owns vouches only when the DATABASE ties it
#: to the same tenant (migrations 565 and 566): a client, a customer, a supplier, a member, the row's firm or its own id. An item
#: reference (the inventory lookups' `service_catalogue_id`, the class of that fix) does not (POST-A-019, (1)).
_REFERENCE_SHAPES = {
    "the row's client":
        (f"def show(db, firm_id, line_id):\n    line = {_A_LINE}\n"
         '    return db.table("customers").select("*").eq("client_id", line["client_id"]).execute().data\n', True),
    "the row's item":
        (f"def show(db, firm_id, line_id):\n    line = {_A_LINE}\n"
         '    return db.table("service_catalogue").select("*").eq("id", line["service_catalogue_id"]).execute().data\n', False),
    "a list of the rows' items":
        ("def show(db, firm_id, note_id):\n"
         '    lines = db.table("credit_note_lines").select("*").eq("note_id", note_id).eq("firm_id", firm_id).execute().data\n'
         '    ids = [l["service_catalogue_id"] for l in lines]\n'
         '    return db.table("service_catalogue").select("*").in_("id", ids).execute().data\n', False),
    "a list of the rows' own ids, chosen by another column":
        ("def show(db, firm_id, note_id, month):\n"
         '    lines = db.table("credit_note_lines").select("*").eq("note_id", note_id).eq("firm_id", firm_id).execute().data\n'
         '    ids = [l["id"] for l in lines if l["month"] < month]\n'
         '    return db.table("customers").select("*").in_("id", ids).execute().data\n', True),
    "two names bound in one line take their own element":
        (f"def show(db, firm_id, line_id):\n    line = {_A_LINE}\n"
         '    client_id, item_id = line["client_id"], line["service_catalogue_id"]\n'
         '    return db.table("customers").select("*").eq("client_id", client_id).execute().data\n', True),
}


@pytest.mark.parametrize("shape", sorted(_REFERENCE_SHAPES))
def test_a_reference_off_a_firms_row_vouches_only_when_the_database_ties_it_to_the_tenant(shape):
    source, cleared = _REFERENCE_SHAPES[shape]
    found = _unscoped_in("routers/_a_control.py", source)
    table = "service_catalogue" if "service_catalogue\")" in source.split("return")[-1] else "customers"
    key = ("routers/_a_control.py", "show", table, "read")
    assert (key not in found) is cleared, f"{shape}: {found}"


def test_a_period_lock_or_a_role_check_is_not_an_ownership_check_in_the_tree():
    """Measured on 29-11-2026: of the 88 gate names that counted, 18 named the firm without refusing what they did not find
    under it (period locks, currency and numbering checks, the partner-only checks, the item-ownership check of a line), and
    one chain rested on one of them (the receipt's no-database branch, now listed with its true reason). Pinned both ways on
    names that matter, so a change to the rule that lets a lock vouch again, or stops a real ownership check, is seen here."""
    verified = S.verified_gates(API)
    for name in ("assert_open", "assert_partner_for_internal_id", "_assert_open_where_a_receipt_feeds_a_return",
                 "assert_not_closed", "assert_payroll_enabled"):
        assert name not in verified, f"{name} does not refuse what it did not find under the firm, and must not vouch"
    for name in ("assert_client_access", "can_access_client", "_assert_owns_template", "_assert_owns_run",
                 "_assert_tasks_in_firm", "_load_article_or_404", "_assert_via_parent", "_load_return_or_none"):
        assert name in verified, f"{name} is an ownership check and stopped counting"


def test_the_chains_that_rested_on_a_gate_in_a_branch_are_cleared_by_something_else():
    """The tightening reddened nothing in the tree: each of the six measured chains is cleared by evidence that does not
    rest on a gate it could run without. Pinned so a change that takes that evidence away is seen here, with its name.

    One of the receipt's two journal calls, the one in the branch with no database, was cleared until 29-11-2026 by the
    portal-lock check, which is not an ownership check (POST-A-019, the last part). It is on the list now with the reason
    that holds: the route asks `assert_client_access` of the client before it hands the payload on, as the supplier
    payment's twin does.

    The bulk customer create left the list on 27-12-2026 (POST-C-153): the one read behind its opening-balance posting that named no firm
    now does, so the reader no longer treats that call as a query to be judged at all."""
    listed = {(k[0], k[1], k[2]) for k in allowlist()}
    by_key = {}
    for ch in scan()[0]:
        by_key.setdefault((ch.file, ch.function, ch.table), []).append(
            ch.scoped_by or ("listed" if (ch.file, ch.function, ch.table) in listed else ""))
    expected = {
        ("routers/purchase_bills.py", "receive_purchase_bill", "call:journal_for_purchase_bill"),
        ("services/receipt_service.py", "create_receipt_core", "call:journal_for_receipt"),
        ("services/stock_count_service.py", "post_session", "call:resolve_costing_policy"),
    }
    for key in expected:
        assert key in by_key, f"{key} is no longer a chain the reader finds: re-measure"
        assert all(by_key[key]), f"{key} lost its evidence: {by_key[key]}"
        assert not any(v.startswith("gate:") and v in ("gate:assert_open", "gate:can_access_client",
                                                        "gate:_assert_the_customer_and_the_account_are_the_clients")
                       for v in by_key[key]), f"{key} still rests on the branch gate: {by_key[key]}"


def test_a_new_query_on_customers_with_no_firm_scope_fails():
    rel = "routers/customers.py"
    src = (API / rel).read_text(encoding="utf-8")
    leaky = src + (
        "\n\ndef _a_helper_somebody_adds(db, customer_id):\n"
        "    return db.table(\"customers\").select(\"*\").eq(\"id\", customer_id).execute().data\n")
    added = _newly_unscoped(rel, src, leaky)
    assert added == [(rel, "_a_helper_somebody_adds", "customers", "read")], added
    assert _guard_verdict(added[0]) == [added[0]]
    scoped = src + (
        "\n\ndef _a_helper_somebody_adds(db, firm_id, customer_id):\n"
        "    return (db.table(\"customers\").select(\"*\").eq(\"id\", customer_id)\n"
        "            .eq(\"firm_id\", firm_id).execute().data)\n")
    assert _newly_unscoped(rel, src, scoped) == []


def _helper_on_customers(body: str) -> list[tuple]:
    """What the reader says of one new helper on `customers` whose query is `body`, appended to a real router."""
    rel = "routers/customers.py"
    src = (API / rel).read_text(encoding="utf-8")
    added = src + ("\n\ndef _a_helper_somebody_adds(db, firm_id, client_id, customer_id):\n"
                   f"    return (db.table(\"customers\").select(\"*\"){body}.execute().data)\n")
    return _newly_unscoped(rel, src, added)


_NOT_A_SCOPE = [
    # (what somebody might write, why it confines nothing)
    ('.filter("firm_id", "neq", firm_id)', "every OTHER firm's rows"),
    ('.filter("firm_id", "gt", firm_id)', "an operator that is not eq or in"),
    ('.filter("firm_id", op, firm_id)', "an operator the reader cannot see"),
    ('.eq("firm_id", None)', "no firm named"),
    ('.eq("firm_id", "")', "no firm named"),
    ('.in_("firm_id", [])', "no firm named"),
    ('.match({"firm_id": None})', "no firm named"),
    ('.or_(f"firm_id.eq.{firm_id},client_id.eq.{client_id}")', "a second way into the answer"),
    ('.or_(f"firm_id.eq.{firm_id},id.eq.{customer_id}")', "a second way into the answer"),
    ('.or_(f"firm_id.neq.{firm_id}")', "every other firm's rows"),
    ('.or_("firm_id.is.null")', "no alternative is the caller's firm"),
    ('.or_(f"and(firm_id.eq.{firm_id},client_id.eq.{client_id}),id.eq.{customer_id}")', "a nested group is not read"),
    ('.or_(some_filter_built_elsewhere)', "a string the reader cannot see"),
]
_A_SCOPE = [
    '.eq("firm_id", firm_id)',
    '.in_("firm_id", [firm_id])',
    '.filter("firm_id", "eq", firm_id)',
    '.match({"firm_id": firm_id})',
    '.or_(f"firm_id.eq.{firm_id},firm_id.is.null")',        # the caller's rows and the stock ones (task templates)
    '.or_(f"firm_id.eq.{firm_id},is_system.eq.true")',      # the caller's rows and the system ones (workflow templates)
]


@pytest.mark.parametrize("body,why", _NOT_A_SCOPE, ids=[b for b, _ in _NOT_A_SCOPE])
def test_a_filter_that_only_mentions_the_firm_column_is_not_a_scope(body, why):
    """POST-A-019, the smaller shapes. Each of these used to count as the firm filter because the column's name is in it."""
    added = _helper_on_customers(body)
    assert added == [("routers/customers.py", "_a_helper_somebody_adds", "customers", "read")], f"{body} was read as a firm scope ({why})"
    assert _guard_verdict(added[0]) == [added[0]]


@pytest.mark.parametrize("body", _A_SCOPE)
def test_a_filter_that_confines_the_read_to_a_firm_still_is_one(body):
    assert _helper_on_customers(body) == [], f"{body} is no longer read as a firm scope"


def test_a_query_written_with_the_alias_for_a_table_is_read_like_any_other():
    """`.from_("t")` is supabase-py's other name for `.table("t")`. The reader used to see no query in it, so an unscoped read
    written that way was invisible; and a storage bucket, reached by `.storage.from_(bucket)`, is not a table and is still not one."""
    rel = "routers/customers.py"
    src = (API / rel).read_text(encoding="utf-8")
    leaky = src + ("\n\ndef _a_helper_somebody_adds(db, customer_id):\n"
                   "    return db.from_(\"customers\").select(\"*\").eq(\"id\", customer_id).execute().data\n")
    added = _newly_unscoped(rel, src, leaky)
    assert added == [(rel, "_a_helper_somebody_adds", "customers", "read")], added
    assert _guard_verdict(added[0]) == [added[0]]
    scoped = src + ("\n\ndef _a_helper_somebody_adds(db, firm_id, customer_id):\n"
                    "    return db.from_(\"customers\").select(\"*\").eq(\"firm_id\", firm_id).eq(\"id\", customer_id).execute().data\n")
    assert _newly_unscoped(rel, src, scoped) == []
    a_bucket = src + ("\n\ndef _a_helper_somebody_adds(client, path):\n"
                      "    return client.storage.from_(\"customers\").download(path)\n")
    assert _newly_unscoped(rel, src, a_bucket) == [], "a storage bucket was read as a table"


def test_an_or_that_gains_a_second_way_in_turns_the_guard_red_in_the_real_tree():
    """The five `.or_()` chains the tree holds are each the caller's firm or a row every firm reads. Adding one alternative to a
    real one is the mutation this change exists to catch: it kept the column's name in the string and the old reader stayed green."""
    rel = "repositories/task_template_repository.py"
    src = (API / rel).read_text(encoding="utf-8")
    needle = 'query = query.or_(f"firm_id.eq.{firm_id},firm_id.is.null")'
    assert src.count(needle) == 1, "the control's premise moved: pick another chain that is scoped by an or_"
    widened = src.replace(needle, 'query = query.or_(f"firm_id.eq.{firm_id},firm_id.is.null,name.eq.{name}")')
    assert _newly_unscoped(rel, src, widened), "an or_ with a third way in is still read as a firm scope"
    assert _newly_unscoped(rel, src, src) == []


def test_every_or_the_tree_holds_on_the_firm_column_is_one_the_reader_accepts():
    """Counted, so the rule above is known to be exercised by real code and not only by the controls: eight today, each the
    caller's own rows with the stock task templates (a NULL firm) or with the system workflow templates (`is_system`). A new one
    that is not the caller's firm or a shared row fails the guard itself; this count moves only when one is added or removed."""
    found = []
    for path in sorted(API.rglob("*.py")):
        rel = path.relative_to(API).as_posix()
        if rel.startswith(("tests/", "venv", ".venv", "scripts/")):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "or_" and node.args:
                text = S._or_text(node.args[0])
                if text is not None and "firm_id" in text:
                    found.append((rel, text, S._or_confines_to_a_firm(node.args[0])))
    assert len(found) == 8, found
    assert {text for _rel, text, _ok in found} == {"firm_id.eq.{},firm_id.is.null", "firm_id.eq.{},is_system.eq.true"}, found
    assert all(ok for _rel, _text, ok in found), [f for f in found if not f[2]]


def test_an_allowlist_line_whose_chain_was_fixed_is_stale_and_fails():
    entries = allowlist()
    key = ("routers/zz_fixed.py", "handler", "customers", "read")
    padded = dict(entries)
    padded[key] = Entry(key, 1, "gated-by-route", "route=x::y", 999)
    _new, stale = diff(current(), padded)
    assert stale == [(key, 1)]
    # a count recorded too high is stale too: a fix that removes ONE of two chains
    some = next(k for k, e in entries.items() if e.count == 1)
    bumped = dict(entries)
    bumped[some] = Entry(some, 2, entries[some].category, entries[some].note, entries[some].line)
    assert diff(current(), bumped)[1] == [(some, 1)]
    # and a new chain under an existing key is new
    fewer = dict(entries)
    fewer[some] = Entry(some, 0, entries[some].category, entries[some].note, entries[some].line)
    assert diff(current(), fewer)[0] == [(some, 1)]


def test_a_doctored_note_fails_its_category_check():
    ctx = Ctx()
    route = next(e for e in ctx.entries.values() if e.category == "gated-by-route")
    assert check_route(route, ctx) == []
    gone = Entry(route.key, route.count, route.category, "route=routers/invoices.py::no_such_route",
                 route.line, {"route": "routers/invoices.py::no_such_route"})
    assert check_route(gone, ctx), "a route that does not exist must fail its check"
    not_a_route = Entry(route.key, route.count, route.category,
                        "route=routers/invoices.py::_assert_invoice_scope",
                        route.line, {"route": "routers/invoices.py::_assert_invoice_scope"})
    assert any("not an HTTP handler" in p for p in check_route(not_a_route, ctx))

    lookup = next((e for e in ctx.entries.values() if e.category == "looked-up-first"), Entry(
        ("services/employee_portal_service.py", "revoke_employee_portal", "call:_update", "update"), 1, "looked-up-first", "lookup=_employee", 0, {"lookup": "_employee"}))
    assert check_looked_up_first(lookup, ctx) == []
    wrong = Entry(lookup.key, lookup.count, lookup.category, "lookup=_audit", lookup.line,
                  {"lookup": "_audit"})
    assert check_looked_up_first(wrong, ctx), "a helper that does not look the row up must fail"

    unreachable = next(e for e in ctx.entries.values() if e.category == "unreachable-code"
                       and e.tokens["symbol"] == "insert_with_number")
    assert check_unreachable(unreachable, ctx) == []
    reached = Entry(unreachable.key, unreachable.count, unreachable.category, "symbol=get_invoice_pdf",
                    unreachable.line, {"symbol": "get_invoice_pdf"})
    assert check_unreachable(reached, ctx), "a function with a production caller is not unreachable"


def test_a_helper_is_cleared_only_when_every_call_to_it_is_and_somebody_calls_it(tmp_path):
    (tmp_path / "services").mkdir()
    (tmp_path / "routers").mkdir()
    (tmp_path / "services" / "h.py").write_text(
        "def put(db, customer_id):\n"
        "    return db.table('customers').update({'x': 1}).eq('id', customer_id).execute()\n",
        encoding="utf-8")
    (tmp_path / "routers" / "r.py").write_text(
        "from services import h\n"
        "from core.authz import assert_client_access\n"
        "def _assert_customer_scope(current_user, customer_id):\n"
        "    return current_user['firm_id'] == customer_id\n"
        "@router.post('/a')\n"
        "def good(customer_id, current_user):\n"
        "    _assert_customer_scope(current_user, customer_id)\n"
        "    return h.put(db, customer_id)\n", encoding="utf-8")
    chains, _g, _u = S.scan_tree(tmp_path, {"customers"})
    assert S.unscoped(chains, {"customers"}) == {}
    (tmp_path / "routers" / "r2.py").write_text(
        "from services import h\n"
        "@router.post('/b')\n"
        "def bad(customer_id):\n"
        "    return h.put(db, customer_id)\n", encoding="utf-8")
    chains, _g, _u = S.scan_tree(tmp_path, {"customers"})
    keys = set(S.unscoped(chains, {"customers"}))
    assert ("routers/r2.py", "bad", "call:put", "update") in keys
    assert ("services/h.py", "put", "customers", "update") in keys, (
        "one unchecked caller leaves the helper's own chain unscoped")


# ── The last limits closed on 31-12-2026 (POST-A-019) ───────────────────────

def _unscoped_tree(tmp_path: Path, files: dict[str, str], tables: set[str]) -> set[tuple]:
    for rel, source in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    try:
        return set(S.unscoped(S.scan_tree(tmp_path, tables)[0], tables))
    finally:
        S._FACTS.clear()


def test_every_table_the_server_reads_with_no_firm_column_is_a_child_or_says_what_it_is():
    """A relation this guard does not know carries a firm (a view, a CREATE TABLE AS, a column added in an ALTER with several actions) used to be left unjudged
    in silence. Every table named in the server that has no firm column is on one of two lists now, and neither list names a table nothing reads."""
    named = {c.table for c in scan()[0] if not c.table.startswith(("call:", "repo:", "unresolved:", "<"))}
    firmless = {t for t in named if t not in firm_column_tables()}
    said = set(CHILD_TABLES) | set(NOT_ONE_FIRMS_ROWS)
    assert firmless - said == set(), "say what each is: one client's rows by their parent (CHILD_TABLES), or nobody's (NOT_ONE_FIRMS_ROWS)"
    assert said - firmless == set(), "listed, and either nothing reads it or it has a firm column of its own now"
    assert not set(CHILD_TABLES) & set(NOT_ONE_FIRMS_ROWS)


def test_a_child_table_hangs_from_its_parent_by_the_column_named_here():
    tables = schema()
    missing = {t: fk for t, fk in CHILD_TABLES.items() if t in tables and fk not in tables[t]}
    assert not missing, f"no such column: {missing}"


def test_a_view_that_shows_a_firm_is_judged_like_a_table(tmp_path):
    (tmp_path / "1_x.sql").write_text(
        "CREATE OR REPLACE VIEW public.with_firm WITH (security_invoker = true) AS\n  SELECT a.firm_id, a.user_id FROM public.t a;\n"
        "CREATE VIEW public.without AS SELECT a.user_id FROM public.t a WHERE a.firm_id IS NOT NULL;\n", encoding="utf-8")
    assert S.firm_tables_from_newer_migrations(tmp_path, 0) == {"with_firm"}
    assert "who_has_a_client" in firm_column_tables()


_LINES_OF = "    return db.table('invoice_lines').select('*').eq('invoice_id', {}).execute().data\n"
_GATES_BY_WHAT_THEY_DO = {
    "a function that looks the row up under the firm and refuses":
        ("def belongs(db, firm_id, invoice_id):\n"
         "    rows = db.table('invoices').select('id').eq('id', invoice_id).eq('firm_id', firm_id).execute().data\n"
         "    if not rows:\n        raise HTTPException(status_code=404)\n", True),
    "the same, through a helper that hands the value back and skips only an absent id":
        ("def belongs(db, firm_id, invoice_id):\n"
         "    named = str(invoice_id)\n    if named is None:\n        return\n"
         "    rows = db.table('invoices').select('id').eq('id', named).eq('firm_id', firm_id).execute().data\n"
         "    if not rows:\n        raise HTTPException(status_code=404)\n", True),
    "it finds nothing and says nothing":
        ("def belongs(db, firm_id, invoice_id):\n"
         "    return db.table('invoices').select('id').eq('id', invoice_id).eq('firm_id', firm_id).execute().data\n", False),
    "it looks only when it is told to":
        ("def belongs(db, firm_id, invoice_id, strict=False):\n"
         "    if strict:\n"
         "        rows = db.table('invoices').select('id').eq('id', invoice_id).eq('firm_id', firm_id).execute().data\n"
         "        if not rows:\n            raise HTTPException(status_code=404)\n", False),
    "it answers before it looks":
        ("def belongs(db, firm_id, invoice_id, quick=False):\n"
         "    if quick:\n        return\n"
         "    rows = db.table('invoices').select('id').eq('id', invoice_id).eq('firm_id', firm_id).execute().data\n"
         "    if not rows:\n        raise HTTPException(status_code=404)\n", False),
    "it looks another id up":
        ("def belongs(db, firm_id, invoice_id, customer_id=None):\n"
         "    rows = db.table('invoices').select('id').eq('id', customer_id).eq('firm_id', firm_id).execute().data\n"
         "    if not rows:\n        raise HTTPException(status_code=404)\n", False),
}


@pytest.mark.parametrize("shape", sorted(_GATES_BY_WHAT_THEY_DO))
def test_a_check_is_known_by_what_it_does_and_not_by_its_name(tmp_path, shape):
    """`named_row_ownership.purchase_bill_is_the_clients` is an ownership check no name pattern matched. A function that PROVABLY looks its own argument up
    under the firm, on every path, and refuses, vouches for that argument in its callers."""
    body, vouches = _GATES_BY_WHAT_THEY_DO[shape]
    found = _unscoped_tree(tmp_path, {
        "services/own.py": body,
        "routers/r.py": ("from services.own import belongs\n\n@router.get('/x')\ndef lines(invoice_id, current_user):\n"
                         "    belongs(db, current_user['firm_id'], invoice_id)\n" + _LINES_OF.format("invoice_id"))}, {"invoices", "invoice_lines"})
    assert (("routers/r.py", "lines", "invoice_lines", "read") not in found) is vouches, found


def test_a_check_vouches_for_the_field_it_read_and_for_no_other(tmp_path):
    check = ("def note_is_its_customers(db, firm_id, data):\n"
             "    named = data.get('invoice_id')\n"
             "    rows = db.table('invoices').select('id').eq('id', named).eq('firm_id', firm_id).execute().data\n"
             "    if not rows:\n        raise HTTPException(status_code=404)\n")
    route = ("from services.own import note_is_its_customers\n\n@router.post('/x')\ndef lines(data, current_user):\n"
             "    note_is_its_customers(db, current_user['firm_id'], data)\n")
    tables = {"invoices", "invoice_lines"}
    key = ("routers/r.py", "lines", "invoice_lines", "read")
    assert key not in _unscoped_tree(tmp_path / "a", {"services/own.py": check, "routers/r.py": route + _LINES_OF.format("data.get('invoice_id')")}, tables)
    assert key in _unscoped_tree(tmp_path / "b", {"services/own.py": check, "routers/r.py": route + _LINES_OF.format("data.get('other_id')")}, tables)


def test_a_call_handed_the_firm_vouches_only_when_it_asks_the_database_something(tmp_path):
    """`tidy(firm_id, bill_id)` that hands the id back has checked nothing. It used to vouch, because it had been handed the firm."""
    route = ("from services.own import find\n\n@router.get('/x')\ndef lines(invoice_id, current_user):\n"
             "    firm_id = current_user['firm_id']\n    known = find(firm_id, invoice_id)\n" + _LINES_OF.format("known"))
    asks = ("def find(firm_id, invoice_id):\n"
            "    return db.table('invoices').select('id').eq('id', invoice_id).eq('firm_id', firm_id).execute().data[0]\n")
    relays = "from services.deep import read\n\ndef find(firm_id, invoice_id):\n    return read(firm_id, invoice_id)\n"
    echoes = "def find(firm_id, invoice_id):\n    return (invoice_id or '').strip()\n"
    tables, key = {"invoices", "invoice_lines"}, ("routers/r.py", "lines", "invoice_lines", "read")
    assert key not in _unscoped_tree(tmp_path / "a", {"services/own.py": asks, "routers/r.py": route}, tables)
    assert key not in _unscoped_tree(tmp_path / "b", {"services/own.py": relays, "services/deep.py": asks.replace("def find", "def read"), "routers/r.py": route}, tables)
    assert key in _unscoped_tree(tmp_path / "c", {"services/own.py": echoes, "routers/r.py": route}, tables)


def test_the_filter_the_pager_adds_is_read(tmp_path):
    """`fetch_all_in(lambda: <the read>, "invoice_id", ids)` filters the read by its second and third arguments, which the reader used to call no filter at all."""
    source = ("def lines(db, firm_id, client_id):\n"
              "    invoices = db.table('invoices').select('id').eq('firm_id', firm_id).execute().data\n"
              "    ids = [i['id'] for i in invoices]\n"
              "    return fetch_all_in(lambda: db.table('invoice_lines').select('*'), 'invoice_id', {}, label='x')\n")
    tables, key = {"invoices", "invoice_lines"}, ("services/s.py", "lines", "invoice_lines", "read")
    assert key not in _unscoped_tree(tmp_path / "a", {"services/s.py": source.format("ids")}, tables)
    assert key in _unscoped_tree(tmp_path / "b", {"services/s.py": source.format("asked").replace("client_id)", "asked)")}, tables)


#: A helper whose callers must have checked its key, handed to something else that calls it. Each is read by hand here because no call of it is judged.
HANDED_ON_BY_REFERENCE = {
    ("routers/email_webhooks.py", "process"): "the mail provider's signed callback, run on a worker thread: no firm exists until the signature is checked",
    ("routers/payments.py", "process_webhook"): "the payment provider's signed callback, run on a worker thread: the same",
}


def test_a_helper_handed_to_something_else_to_call_is_named_here():
    found = {(where.split(":")[0], where.split(" ")[1]) for where in S.handed_on_by_reference(API, scan()[3])}
    assert found == set(HANDED_ON_BY_REFERENCE), (
        "a helper whose callers are asked to have checked its key is handed on by reference, so its call is judged by nobody: hand it the firm in the same "
        "call, or read it and say here why it is fine")


def test_a_repository_method_that_takes_an_id_takes_the_firm():
    """The list held 21 of them on 30-12-2026: a method keyed on an id alone, its firm check the caller's. Every one with a caller names the firm in its own
    statement now, and the five nothing called are gone. What is left inserts a payload that carries the firm, or reads what no firm is known for yet."""
    left = sorted(f"{e.function} ({e.op})" for e in allowlist().values() if e.category == "repository-contract" and e.op != "insert" and e.table not in CHILD_TABLES)
    assert left == ["UserRepository.find_by_invite_token (read)", "WorkflowRepository.list_schedules_due (read)", "WorkflowRepository.list_waiting_delays (read)"], left
