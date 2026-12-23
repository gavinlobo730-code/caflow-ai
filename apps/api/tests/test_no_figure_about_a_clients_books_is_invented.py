"""IT-18, first half — a demo number must never read as a client's own.

WHAT THE FINDING SAID, AND WHAT WAS TRUE
    IT-18 said the invented AIS figures in ai_insight_service, risk_engine and
    document_intelligence_service could be read as a client's own. None reached
    a real CA: each list was read only where no database is configured. What did
    need fixing was `detect_document_risks`, which multiplied the AIS income by
    0.85, called the product the books, and reported the gap as a finding.

    The document module went altogether on 24-12-2026 with the second document
    store it belonged to (POST-B-303). What is left to hold is that the two
    remaining demo lists stay demo lists, and that the retired router does not
    come back.
"""
from __future__ import annotations

import ast
import os
import pathlib
import re

import pytest

import domain.ai_insight_service as insights
import domain.risk_engine as risks


API = pathlib.Path(__file__).resolve().parents[1]


# ─────────── the mock lists, and the guard that keeps them mock ───────────

MOCK_LISTS = [
    (insights, "MOCK_AI_INSIGHTS_V2", list(insights.MOCK_AI_INSIGHTS_V2)),
    (risks, "MOCK_RISKS", list(risks.MOCK_RISKS)),
]


@pytest.mark.parametrize("module,name,rows", MOCK_LISTS,
                         ids=lambda v: getattr(v, "__name__", str(v))[:40])
def test_the_demo_rows_belong_to_demo_clients(module, name, rows):
    """Every fabricated row is attached to a seeded demo client id — c-001 and
    friends. Real client ids are UUIDs, so a demo row cannot be selected for a
    real client even where a reader forgets to branch on SUPABASE_URL. That is
    the belt; the SUPABASE_URL branch is the braces."""
    assert rows, f"{name} is empty — this test would be vacuous"
    for row in rows:
        client_id = str(row.get("client_id") or "")
        assert re.fullmatch(r"c-\d+", client_id), (
            f"{name} carries client_id {client_id!r}, which is not a demo id. A "
            f"fabricated row with a real-looking client id is a demo number "
            f"that reads as a client's own.")


def test_every_reader_of_a_mock_risk_list_branches_on_the_database():
    """The RULE: a function that reads one of these lists must first check
    whether a real database is configured. Stated over the source rather than
    per function, so a new reader is caught the day it is written."""
    offenders = []
    for path in (API / "domain" / "risk_engine.py",
                 API / "repositories" / "ai_insights_repository.py"):
        tree = ast.parse(path.read_text())
        text = path.read_text()
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            src = ast.get_source_segment(text, node) or ""
            if "MOCK_" not in src:
                continue
            if "SUPABASE_URL" not in src and "_USE_MOCK" not in src:
                offenders.append(f"{path.name}::{node.name}")
    assert not offenders, (
        "these read a demo list without checking for a real database: "
        + ", ".join(offenders))


def test_the_unversioned_document_intelligence_router_stays_unmounted():
    """It served demo documents belonging to demo clients with no firm scope,
    as a CA's own. It was unmounted in the R2.8 fix phase and deleted under
    POST-B-303; v1 and v2 are the audited replacements."""
    os.environ.setdefault("APP_ENV", "development")
    from main import app
    mounted = {r.path for r in app.routes}
    assert not any(p.startswith("/api/document-intelligence/") for p in mounted), (
        "the unversioned document-intelligence routes are back: use "
        "document-intelligence-v1 / -v2 instead")
    # …and the versioned ones ARE there, so this is not passing by the whole
    # feature having disappeared.
    assert any(p.startswith("/api/document-intelligence-v1/") for p in mounted)
    assert any(p.startswith("/api/document-intelligence-v2/") for p in mounted)
