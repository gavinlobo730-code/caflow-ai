"""The filing calendar was written by the API's privileged client, each write naming the firm and the client (POST-A-208, part 5), and since
POST-B-326 nothing in the API or the browser reads or writes it at all.

THE PREMISE
    `compliance_calendar` still granted the signed-in role INSERT, UPDATE and DELETE behind migration 261's tier policies, though no screen writes
    it any more (the two trackers read and add through `GET /api/compliance/calendar/tracker` and `POST /api/compliance/calendar` since part 4).
    The API's Mark Filed wrote it with the caller's own client, so the grant could not be taken away. Now both writers use the privileged client
    and migration 707 takes the grant away after them. A hand-made PostgREST request could otherwise tick a return filed without the filing row
    that locks its period.

THE RULE, SINCE POST-B-326
    The owner decided on 1-12-2026 that there is one deadline list, `compliance_records`. The trackers read, add to and mark filed the
    obligations, and the capacity forecast, the risk register and the workload screen read them, so `.table("compliance_calendar")`
    appears nowhere in the API, as a read or as a write, and the browser names the table only in comments and tests. The census below
    counts every call on the table, so a new reader of the retired list fails here and not on a partner's screen.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

API = Path(__file__).resolve().parents[1]
WEB = API.parent / "web"


def _calls():
    """Every call made on `.table("compliance_calendar")` in the API outside the tests and scripts: (file, line, method)."""
    out = []
    for path in API.rglob("*.py"):
        rel = path.relative_to(API).as_posix()
        if rel.startswith(("tests/", "scripts/")) or "site-packages" in rel:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "compliance_calendar" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "table" and node.args
                    and isinstance(node.args[0], ast.Constant) and node.args[0].value == "compliance_calendar"):
                out.append((rel, node.lineno))
    return out


def test_nothing_in_the_api_reads_or_writes_the_retired_calendar():
    assert _calls() == [], _calls()


def test_the_census_sees_a_call_on_the_table():
    """The negative control: the scan finds the shape it looks for, so an empty census is not a blind one."""
    tree = ast.parse('db.table("compliance_calendar").select("id").execute()')
    found = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "table"
             and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value == "compliance_calendar"]
    assert len(found) == 1


def test_the_browser_does_not_query_the_table():
    hits = []
    for folder in ("app", "components", "lib"):
        for path in (WEB / folder).rglob("*.ts*"):
            code = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8", errors="ignore"), flags=re.S))
            if re.search(r"\.from\(\s*[\"'`]compliance_calendar", code):
                hits.append(str(path.relative_to(WEB)))
    assert not hits, hits
