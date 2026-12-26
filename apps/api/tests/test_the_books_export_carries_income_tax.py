"""
POST-A-205, slice 4 — the books export carries, under the income-tax permission, the client's income-tax records.

WHAT THIS ASSERTS
    * every income-tax file is in the archive and the manifest with the client's rows only: another client's and another firm's rows, seeded into every table,
      are in no file, each file is counted by the database and matches, and a return's saved versions come with it as a file of their own;
    * the files belong to the `income_tax` tier, so a Partner blocked from income tax on the Team screen is not handed them and is told so, while the books come;
    * each is read on the privileged client after the door's checks, as the bank is, so the export does not depend on which tables a signed-in session can read;
    * the lists of what is not here no longer say income tax is missing, and the screen agrees (read from the Python side, which owns what is exported);
    * the manifest's version moved to /4.
"""
from __future__ import annotations

import csv
import inspect
import io
import json
import re
import zipfile
from pathlib import Path

import pytest

import routers.data_export as route
import services.client_books_export_service as svc
from core.permissions import Role
from tests.e2e_harness import FakeDB

FIRM, OTHER_FIRM = "firm-1", "firm-2"
CLIENT, OTHER_CLIENT = "client-a", "client-b"

_IT = ("itr_filings", "tax_computation_snapshots", "advance_tax_payments", "self_assessment_challans", "capital_gains", "capital_gain_reinvestments",
       "brought_forward_losses", "ais_uploads", "ais_records", "ais_reconciliations", "ais_computation_decisions", "form_26as_uploads", "form_26as_records",
       "form_26as_reconciliations", "tax_audits", "tax_audit_checklists", "manufacturing_ledgers", "regime_elections", "tax_planning_records")
_IT_FILES = {f"{t}.csv" for t in _IT} | {"itr_filing_versions.csv", "income_tax_notices.csv"}

_CARD = Path(__file__).resolve().parents[3] / "apps/web/components/reports/BooksExportCard.tsx"


def _books() -> FakeDB:
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Anand Textiles", "legal_name": "Anand Textiles Pvt Ltd"})
    for table in _IT:
        db.seed(table, {"id": f"ours-{table}", "firm_id": FIRM, "client_id": CLIENT, "notes": "ours"})
        db.seed(table, {"id": f"otherclient-{table}", "firm_id": FIRM, "client_id": OTHER_CLIENT, "notes": "StrangerClient"})
        db.seed(table, {"id": f"otherfirm-{table}", "firm_id": OTHER_FIRM, "client_id": CLIENT, "notes": "StrangerFirm"})
    for nid, kind, over in (("typed", "income_tax_notice", {}), ("read", "income_tax_demand", {}), ("gst", "gst_scrutiny", {}),
                            ("n-otherclient", "income_tax_notice", {"client_id": OTHER_CLIENT}), ("n-otherfirm", "income_tax_notice", {"firm_id": OTHER_FIRM})):
        db.seed("government_notices", {"id": nid, "firm_id": FIRM, "client_id": CLIENT, "notice_type": kind, **over})
    db.seed("itr_filing_versions", {"id": "v1", "firm_id": FIRM, "itr_filing_id": "ours-itr_filings", "version": 1,
                                    "json_payload": {"ITR": {"ITR1": {}}}})
    db.seed("itr_filing_versions", {"id": "v-stranger", "firm_id": FIRM, "itr_filing_id": "otherclient-itr_filings", "version": 1,
                                    "json_payload": {"note": "StrangerClient"}})
    return db


def _unzip(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def _rows(files: dict[str, bytes], name: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(files[name].decode("utf-8-sig"))))


@pytest.fixture
def out():
    return svc.build(_books(), FIRM, CLIENT)


@pytest.fixture
def files(out):
    return _unzip(out.content)


def test_every_income_tax_file_is_in_the_archive_and_the_manifest_with_the_clients_rows_only(out, files):
    listed = {f["name"]: f for f in out.manifest["files"]}
    for table in _IT:
        name = f"{table}.csv"
        assert name in files and name in listed, name
        ids = {r["id"] for r in _rows(files, name)}
        assert f"ours-{table}" in ids, name
        assert not any(i.startswith(("otherclient-", "otherfirm-")) for i in ids), name
        assert listed[name]["matches_database_count"] is True, name
    everything = b"".join(v for k, v in files.items() if k.endswith(".csv")).decode("utf-8-sig")
    assert "StrangerFirm" not in everything and "StrangerClient" not in everything
    assert out.manifest["schema"] == "practicesync-books-export/4"


def test_the_notices_in_the_export_are_the_clients_income_tax_ones_and_a_gst_one_is_not_handed_out_under_that_tier(files):
    """POST-B-123: the register holds every kind of notice, and this file asks the `income_tax` pair."""
    assert sorted(n["id"] for n in _rows(files, "income_tax_notices.csv")) == ["read", "typed"]


def test_a_returns_saved_versions_come_with_it_and_only_its_own(files):
    versions = _rows(files, "itr_filing_versions.csv")
    assert [v["id"] for v in versions] == ["v1"] and json.loads(versions[0]["json_payload"]) == {"ITR": {"ITR1": {}}}


def test_the_income_tax_files_are_the_income_tax_tier_and_read_on_the_privileged_client():
    assert "income_tax" in svc.TIERS and svc._TIER_WORDS["income_tax"]
    sections = [s for s in svc._SECTIONS if s.tier == "income_tax"]
    assert {s.file for s in sections} | {c.file for s in sections for c in s.children} == _IT_FILES
    for s in sections:
        for read in s.reads:
            assert "privileged_for(db)" in inspect.getsource(read), s.file


def _partner(**blocked) -> dict:
    return {"id": "u1", "auth_user_id": "auth-1", "email": "p@firm.test", "firm_id": FIRM, "role": Role.PARTNER.value,
            "permission_overrides": {f"{tier}:read": False for tier in blocked}}


@pytest.fixture
def door(monkeypatch):
    audit = FakeDB()
    import core.supabase_client as sc
    monkeypatch.setattr(sc, "get_service_supabase", lambda: audit)
    monkeypatch.setattr(route, "assert_client_access", lambda user, client_id: None)
    monkeypatch.setattr(route, "_prod_db", lambda: _books())
    logged: list[tuple] = []
    monkeypatch.setattr(route.audit_service, "log_event", lambda firm, kind, entity, action, **kw: logged.append((action, kw)))
    return logged


def test_a_partner_blocked_from_income_tax_gets_no_income_tax_file_and_is_told(door):
    files = _unzip(route.export_client_books(client_id=CLIENT, current_user=_partner(income_tax=True)).body)
    assert not (_IT_FILES & set(files)) and "journal_entries.csv" in files
    manifest = json.loads(files["manifest.json"])
    assert len(manifest["left_out_for_the_persons_access"]) == 1 and "income tax" in manifest["left_out_for_the_persons_access"][0]
    assert door[-1][0] == "export_completed" and door[-1][1]["new_data"]["left_out_tiers"] == ["income_tax"]


def test_a_partner_with_no_block_gets_the_income_tax_files(door):
    files = _unzip(route.export_client_books(client_id=CLIENT, current_user=_partner()).body)
    assert _IT_FILES <= set(files)


def test_what_is_not_here_no_longer_says_income_tax_and_the_screen_agrees(files):
    text = " ".join(json.loads(files["manifest.json"])["not_included"])
    assert "computations, ITR filings, tax audit, losses and advance tax" not in text
    assert "the documents uploaded with a notice" in text, "what of income tax is still not here is said"
    card = _CARD.read_text(encoding="utf-8")
    not_yet = " ".join(re.search(r"Not in it yet:</span>(.*?)</p>", card, re.S).group(1).split())
    assert "income tax," not in not_yet and "income-tax notice" in not_yet
    in_it = " ".join(re.search(r"In it:</span>(.*?)</p>", card, re.S).group(1).split())
    for exported in ("income tax (the returns of income", "Form 26AS", "GST or income tax"):
        assert exported in in_it, exported
