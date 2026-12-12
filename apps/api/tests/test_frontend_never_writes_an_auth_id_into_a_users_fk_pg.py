"""
The frontend must not write a Supabase AUTH id into a column that FKs users(id).

WHY THE FRONTEND NEEDS ITS OWN CHECK

`apps/web` is a static export that talks to PostgREST DIRECTLY — roughly 320
`.from(…)` calls over ~83 tables — so a write there never passes through
`apps/api` and no backend test, fixture or type can see it.

`tests/test_users_fk_columns_take_the_internal_id_pg.py` asserts this rule for the
backend and could not have caught the instance that prompted this file:
`apps/web/app/client-portal/page.tsx` set

    uploaded_by: userSession?.session?.user?.id ?? null

on every `client_documents` insert. `client_documents.uploaded_by` is a foreign
key to `public.users(id)` — the INTERNAL id of a firm user — while the value to
hand is the Supabase auth id. The two are never equal (production: 0 of 2 users
have `id = auth_user_id`), so every client-portal document upload was rejected
by the foreign key.

There was no correct value to write, which is the deeper point: a portal
uploader is the CLIENT, and a client has no `public.users` row at all — the
link is `clients.portal_user_id`, which holds an AUTH id. The fix was to stop
writing the column; `client_id` already carries the attribution.

This is the third instance of one pattern. The first two were backend and are
recorded in task #89 (the year-end review trail) and in migration 315.

WHAT IT MATCHES

A `.from("table").insert({…})` / `.update({…})` payload that sets one of the
FK columns from anything that looks like an auth identity — `auth.getUser`,
`session.user.id`, `auth.uid`, a variable named like `authUserId`. The FK list
comes from the migration-built schema, so a new FK to users is covered without
editing this file.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_WEB = Path(__file__).resolve().parents[3] / "apps" / "web"
_HARNESS_PG = os.environ.get("HARNESS_PG")
_NEEDS_PG = pytest.mark.skipif(
    not _HARNESS_PG or shutil.which("psql") is None or not _WEB.is_dir(),
    reason="real-Postgres harness requires HARNESS_PG + psql + apps/web")

# Anything that reads as "the id of the signed-in auth principal".
_AUTH_SHAPE = re.compile(
    r"auth\.getUser|auth\.getSession|session\??\.user\??\.id|auth\.uid\(\)"
    r"|\bauthUserId\b|\bauth_user_id\b|\buserSession\b", re.I)


def _users_fk_columns(template: str) -> dict[str, set[str]]:
    out = subprocess.run(
        ["psql", f"{_HARNESS_PG.strip()} dbname={template}", "-X", "-tA", "-c",
         "SELECT c.conrelid::regclass::text||'|'||a.attname "
         "FROM pg_constraint c JOIN pg_attribute a "
         "  ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
         "WHERE c.contype='f' AND c.confrelid='public.users'::regclass"],
        capture_output=True, text=True, check=True).stdout
    pairs: dict[str, set[str]] = {}
    for line in out.splitlines():
        if "|" in line:
            t, col = line.split("|", 1)
            pairs.setdefault(t.replace("public.", ""), set()).add(col)
    return pairs


def _payloads(src: str):
    """(table, start, end) for each `.from("t") … .insert({…})/.update({…})`,
    the object literal delimited by balanced braces."""
    for m in re.finditer(r'\.from\(\s*["\'`](?P<t>[a-z_0-9]+)["\'`]\s*\)', src):
        tail = src[m.end(): m.end() + 200]
        nxt = re.search(r'\.from\(', tail)
        if nxt:
            tail = tail[:nxt.start()]
        op = re.search(r'\.(insert|update|upsert)\(\s*[\[{]', tail)
        if not op:
            continue
        i = m.end() + op.end() - 1
        opener, closer = src[i], "}" if src[i] == "{" else "]"
        depth, j = 0, i
        while j < len(src):
            if src[j] == opener:
                depth += 1
            elif src[j] == closer:
                depth -= 1
                if depth == 0:
                    break
            j += 1
        yield m.group("t"), i, j


def auth_id_writes(pairs: dict[str, set[str]]) -> list[str]:
    """Every frontend write payload that sets one of these (table, column) keys to users from an auth-shaped value.

    The scan, apart from where the pairs come from: this module reads them from a migration-built database, and
    `test_frontend_schema_guards_read_the_committed_files.py` from the committed migrations, so the browser-contract job
    asks the same question with no Postgres."""
    offenders = []
    for path in sorted(_WEB.rglob("*.ts")) + sorted(_WEB.rglob("*.tsx")):
        if "node_modules" in path.parts or ".next" in path.parts:
            continue
        src = path.read_text(encoding="utf-8")
        for tbl, i, j in _payloads(src):
            cols = pairs.get(tbl)
            if not cols:
                continue
            body = src[i:j]
            for col in cols:
                for w in re.finditer(rf'\b{col}\s*:\s*([^,\n}}]*)', body):
                    if _AUTH_SHAPE.search(w.group(1)):
                        line = src[:i + w.start()].count("\n") + 1
                        offenders.append(
                            f"{path.relative_to(_WEB.parent.parent)}:{line}  "
                            f"{tbl}.{col} = {w.group(1).strip()[:60]}")
    return offenders


@_NEEDS_PG
def test_no_frontend_write_puts_an_auth_id_in_a_users_fk_column(pg_template):
    pairs = _users_fk_columns(pg_template.name)
    assert pairs, "the FK list came back empty — the query or the schema is wrong"

    offenders = auth_id_writes(pairs)
    assert not offenders, (
        "These frontend writes put a Supabase AUTH id into a column that is a "
        "foreign key to public.users(id) — the INTERNAL user id. The two are "
        "never equal, so every such write is rejected by the foreign key, and "
        "because the frontend talks to PostgREST directly no backend test can "
        "see it. That is how every client-portal document upload failed.\n"
        "Resolve the auth id to users.id first, or — if the writer is a portal "
        "CLIENT, who has no users row at all — do not set the column.\n  "
        + "\n  ".join(offenders))


@_NEEDS_PG
def test_the_scan_reads_real_frontend_writes():
    """A selector that matched nothing would pass vacuously for ever."""
    seen = [t for p in list(_WEB.rglob("*.tsx"))
            if "node_modules" not in p.parts
            for t, _, _ in _payloads(p.read_text(encoding="utf-8"))]
    # 24 -> 20 payloads on 14-10-2026, and the per-file tally moved on exactly two pages: app/income-tax/page.tsx
    # 3 -> 1 and app/mca/page.tsx 3 -> 1. The ITR filed tick and the MCA filing record (each single and bulk) went
    # to the API, where rbac, the state machine and the period lock run (POST-A-224, POST-A-225).
    # 20 -> 19 on 18-10-2026: app/payroll/attendance/page.tsx 1 -> 0, the only page that moved. The leave allotment went to
    # PUT /api/payroll/leave-balance (POST-A-235). The timeline writes were never in this tally: they are in `.ts` files.
    # 19 -> 14 on 25-10-2026 (POST-A-010), and the per-file tally moved on exactly five pages: app/documents/page.tsx,
    # app/clients/documents/page.tsx, app/clients/[id]/documents/page.tsx and app/client-portal/page.tsx 1 -> 0 each (the
    # document and client-document inserts went to the API, where the server stores the file and writes the record with the
    # signed-in person as the uploader), and components/tax/ItNoticesTracker.tsx 3 -> 2 (the path written onto a notice after
    # an upload). 19 - 5 = 14 exactly.
    # 14 -> 13 on 29-10-2026 (POST-A-293): components/tds/TdsWorkspace.tsx 1 -> 0, the §197 certificate insert went to
    # `POST /api/tds-workspace/lower-deduction-certificates`. 14 - 1 = 13 exactly.
    # 13 -> 10 (POST-A-208, POST-A-442): app/gst/page.tsx and app/income-tax/page.tsx 1 -> 0 each (the compliance_calendar insert
    # went to POST /api/compliance/calendar) and app/mca/page.tsx 1 -> 0 (the mca_filings insert went to
    # POST /api/mca-workspace/filings). 13 - 3 = 10 exactly, and the per-file tally moved on those three pages only.
    # 10 -> 8 on 3-12-2026 (PRE-B-002): app/settings/scheduled-reports/page.tsx 2 -> 0, the schedule's insert and its switch went to
    # POST and PATCH /api/scheduled-reports/schedules. 10 - 2 = 8 exactly.
    # 8 -> 6 on 4-12-2026 (POST-B-014): app/accounting/loans/page.tsx 2 -> 0, the loan and fixed-deposit inserts went to
    # POST /api/accounting/loans and /api/accounting/fixed-deposits. 8 - 2 = 6 exactly, and no other page moved.
    # 6 -> 3 on 12-12-2026 (POST-A-619): app/clients/page.tsx 1 -> 0 (the client import's insert went to POST /api/clients) and
    # components/sales/SalesCustomers.tsx 2 -> 0 (the customer switch went to PATCH /api/customers/{id}). 6 - 3 = 3 exactly, and no
    # other page moved. The floor follows the count down; the two assertions below are what keep the scan from passing on nothing.
    # 3 -> 2 the same day (POST-A-619, third part): components/ClientTimeline.tsx 1 -> 0, the pin went to
    # PATCH /api/timeline/events/{id}/pin. 3 - 1 = 2 exactly: the two left are the notice tracker's (POST-B-123).
    assert len(seen) >= 2, (
        f"only {len(seen)} frontend write payloads found — the scan is not "
        "reading the code it claims to")
    assert "it_notices" in seen, (
        "the notice create this test now stands on is no longer matched by the scan")
    assert "client_documents" not in seen, (
        "a screen writes client_documents from the browser again: the server does that (POST-A-010), and sets "
        "uploaded_by to the internal user itself")
