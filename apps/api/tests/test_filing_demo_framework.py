"""The filing-demo framework: every flow, one set of rules.

WHY THIS EXISTS
    The owner's direction (2026-08-29): every statutory filing the product
    prepares — GST returns, TDS, ITR, PF, ESI, MCA — gets a portal-faithful
    demo walk-through, since real transmission is gated on registrations
    (GSP, ERI) that do not exist yet. That is many flows written by many
    hands, so the rules live in one framework (services/filing_demo/) and
    this file holds every flow to them:

      1. WRITES NOTHING — no flow module and no endpoint performs any write.
      2. THE ENVELOPE IS HONEST — simulated=True, filed=False, a
         SIM-NOT-FILED reference, and a disclaimer, in every response.
      3. REALISM IS LABELLED — a result stage's realistic reference never
         appears without its SPECIMEN note.

    Two more are held here because they are refusals rather than shapes, and
    a refusal is exactly what erodes when a walk-through is made to look more
    like the real thing:

      4. A CREDENTIAL IS SHOWN AND NEVER TAKEN. The OTP step is in the
         sequence; a field that accepts one is not, in the demo or ever.
      5. EVERY FLOW SAYS WHAT CHANGES WHEN IT IS REAL — envelope() will not
         build without it, so no walk-through can show a CA a capability and
         stay silent about the registration gating it.

    GSTR-1 is the exemplar flow and is tested end-to-end here; the other
    flows get their own files, but the framework rules apply to them
    automatically because the scans below walk the whole package.
"""
from __future__ import annotations

import inspect
import pathlib

import pytest

import routers.filing_demo as fd_router
import services.filing_demo as fd
from services.filing_demo import common, gstr1
from tests.e2e_harness import FakeDB
from tests._route_answer import answer, from_response

FIRM = "FIRM-A"
CLIENT = "CLI"
ITS_CLIENTS = {FIRM: [CLIENT]}
ITS_MEMBERS = {FIRM: ["m-1"]}


# ── Rule 1: writes nothing ──────────────────────────────────────────────────

_WRITE_MARKERS = (".update(", ".insert(", ".upsert(", ".delete(",
                  "record_filing", "return_status_patch", "log_event(",
                  "log_timeline_event(")


def _package_sources():
    pkg = pathlib.Path(fd.__file__).parent
    return {p.name: p.read_text() for p in sorted(pkg.glob("*.py"))}


def test_no_flow_module_performs_any_write():
    """The whole safety argument, held for every flow at once — including the
    ones agents write later. A demo that gains a write starts changing real
    return statuses from a walk-through."""
    for name, src in _package_sources().items():
        for marker in _WRITE_MARKERS:
            assert marker not in src, (
                f"services/filing_demo/{name} contains {marker!r} — demo flows "
                "are read-only, without exception. The real status paths live "
                "in each module's own router."
            )


def test_the_router_writes_nothing_itself_and_records_only_through_the_genuine_door():
    """The preview writes nothing. The record step (POST-A-649, the owner's decision of the night of 6 to 7 December 2026)
    DOES write, and its whole safety argument is that it writes nothing of its own: it calls the module's genuine status door,
    the one behind the route a CA uses to record a filing made on the portal, with the honest SIM-NOT-FILED reference as the acknowledgement.
    So the router may hold no write marker, and its one write is that call."""
    src = inspect.getsource(fd_router)
    for marker in _WRITE_MARKERS:
        assert marker not in src, f"routers/filing_demo.py contains {marker!r}"
    doors = inspect.getsource(fd_router._through_the_door)
    for door in ("gstr1_desk.update_gstr1_status", "gstr3b_desk.update_gstr3b_status",
                 "itr_workspace.record_acknowledgement"):
        assert door in doors, f"the record step no longer writes through {door}"
    for field in ("arn=reference", "acknowledgement_number=reference"):
        assert field in doors, f"a record step no longer carries the SIM-NOT-FILED reference as {field.split('=')[0]}"
    # The retired walk-throughs' doors (POST-A-476, 17-12-2026) are not reached from here at all.
    for gone in ("tds_workspace", "record_remittance", "record_ecr_filed", "mca_workspace", "mark_filed_obligation"):
        assert gone not in src, f"routers/filing_demo.py still reaches {gone}, the door of a retired walk-through"
    assert "honest_reference(flow, record_id)" in inspect.getsource(fd_router.record)
    preview = inspect.getsource(fd_router.preview)
    assert "gst_workspace" not in preview and "_desk" not in preview and "status=" not in preview, "the preview reached a status door"


def test_that_write_detector_would_catch_a_real_write():
    """A guard on absence proves nothing until it is shown catching presence.
    The GSTR-3B status endpoint certainly writes; the detector must see it."""
    from services.gst_workspace import gstr3b_desk
    real = inspect.getsource(gstr3b_desk.update_gstr3b_status)
    assert any(m in real for m in _WRITE_MARKERS)


# ── Rule 2 and 3, end to end on the exemplar ────────────────────────────────

def _db_with_return(**overrides):
    db = FakeDB()
    row = {
        "id": "R1", "firm_id": FIRM, "client_id": CLIENT,
        "period": "042026", "gstin": "27ABCDE1234F1Z5",
        "status": "ca_approved",
        "total_taxable_paise": 1_00_000_00, "total_igst_paise": 9_000_00,
        "total_cgst_paise": 4_500_00, "total_sgst_paise": 4_500_00,
        "total_cess_paise": 0,
        "summary_json": {"counts": {"b2b": 12, "b2cl": 3, "hsn": 7}},
    }
    row.update(overrides)
    db.seed("gstr1_returns", row)
    return db


def test_gstr1_envelope_is_honest():
    out = gstr1.build(_db_with_return(), FIRM, CLIENT, {"return_id": "R1"})
    assert out["simulated"] is True
    assert out["filed"] is False
    assert out["acknowledgement"].startswith("SIM-NOT-FILED-")
    assert "nothing has been filed" in out["disclaimer"]
    assert out["real_channel"]["software_permitted"] is False, (
        "GSTN filing needs a GSP; claiming software may file GST today would "
        "teach a CA something false"
    )


def test_gstr1_follows_the_portal_sequence():
    """summary → documents table → freeze warning → declaration → signature →
    otp → transmit → result. No payment stage: GSTR-1 declares supplies, the
    tax is paid with GSTR-3B — an asymmetry the demo exists to show."""
    out = gstr1.build(_db_with_return(), FIRM, CLIENT, {"return_id": "R1"})
    kinds = [s["kind"] for s in out["stages"]]
    assert kinds == ["summary", "table", "warning", "declaration",
                     "signature", "otp", "transmit", "result"]
    assert "table_61" not in str(out), "GSTR-1 has no payment step"


def test_gstr1_without_counts_still_builds():
    """An older record without summary_json must not lose the demo — the table
    stage is simply absent."""
    out = gstr1.build(_db_with_return(summary_json=None), FIRM, CLIENT,
                      {"return_id": "R1"})
    kinds = [s["kind"] for s in out["stages"]]
    assert "table" not in kinds
    assert kinds[0] == "summary" and kinds[-1] == "result"


def test_the_declaration_is_the_forms_own_wording():
    out = gstr1.build(_db_with_return(), FIRM, CLIENT, {"return_id": "R1"})
    decl = next(s for s in out["stages"] if s["kind"] == "declaration")
    assert "solemnly affirm and declare" in decl["text"]
    assert "nothing has been concealed therefrom" in decl["text"]
    assert "taxpayer's signatory" in decl["note"], (
        "whose signature this is — the one thing every demo must teach"
    )


def test_the_result_specimen_never_travels_without_its_note():
    out = gstr1.build(_db_with_return(), FIRM, CLIENT, {"return_id": "R1"})
    result = next(s for s in out["stages"] if s["kind"] == "result")
    assert len(result["specimen"]) == 15
    assert result["specimen"].startswith("AA27")
    assert "SPECIMEN" in result["specimen_note"]
    assert "not issued" in result["specimen_note"]
    assert any("Nothing was filed" in t for t in result["truth"])


def test_gstr1_teaches_the_sequence_lock_both_ways():
    """CGST Rule 59(6): GSTR-1 cannot be filed while the PRECEDING period's
    GSTR-3B is unfiled. CGST Act §39(10): that period's GSTR-3B cannot be
    filed until this statement is. The two returns interlock, one missed
    month stops the next, and a monthly filer meets this constantly — a
    walk-through that opens on a saved statement with no mention of it is
    describing a portal the CA does not recognise."""
    out = gstr1.build(_db_with_return(), FIRM, CLIENT, {"return_id": "R1"})
    note = out["stages"][0]["note"]
    assert "Rule 59(6)" in note
    assert "§39(10)" in note


def test_gstr1s_freeze_warning_names_gstr1a_before_the_amendment_tables():
    """The correction answer CHANGED, and the old one is still the obvious
    guess. GSTR-3B's outward tables became auto-populated and non-editable
    (GSTN advisory 606, from the July 2025 tax period), so FORM GSTR-1A — the
    current-period amendment, open from the filing of GSTR-1 until the filing
    of GSTR-3B — is now the only route that reaches this period's liability.
    A demo that offers only "amend it in a later period" sends a CA to the
    route that no longer fixes this month."""
    out = gstr1.build(_db_with_return(), FIRM, CLIENT, {"return_id": "R1"})
    warning = next(s for s in out["stages"] if s["kind"] == "warning")
    assert "GSTR-1A" in warning["text"]
    assert "non-editable" in warning["text"]
    assert "§37(3)" in warning["text"], "the later-period route is still real"
    assert warning["text"].index("GSTR-1A") < warning["text"].index("§37(3)"), (
        "the route that still works comes first")
    # CGST §37(5)/§39(11)/§44(2) — a different failure from a shut window.
    assert "THREE YEARS" in warning["text"]


def test_gstr1_says_what_changes_when_filing_is_real():
    out = gstr1.build(_db_with_return(), FIRM, CLIENT, {"return_id": "R1"})
    note = out["when_this_is_real"]
    assert "GST Suvidha Provider" in note or "GSP" in note
    assert "never hold it" in note, (
        "the signature stays the taxpayer's, on the portal, whatever else "
        "a GSP changes")


def test_the_envelope_cannot_be_built_without_saying_what_changes():
    """The "what changes when this is real" note is a REQUIRED argument, not
    an optional one — the same discipline as result_stage deriving its own
    SPECIMEN note. A flow author cannot ship a walk-through that shows a CA a
    capability and stays silent about the registration gating it.

    This is the negative control for the six per-flow assertions elsewhere:
    without it, they only prove that six authors remembered."""
    with pytest.raises(TypeError):
        common.envelope("x", "t", "s", "seed",
                        {"how": "", "software_permitted": False, "note": ""},
                        [])


def test_every_flow_that_shows_an_otp_says_it_is_not_entered_here():
    """A credential is SHOWN and never TAKEN. CLAUDE.md: an EVC OTP field in
    this app is a credential-capture surface whatever it is labelled — so the
    stage describes the step and names where the code is really typed. The
    wizard renders no input for it (held by
    apps/web/scripts/one-filing-demo-and-the-kill-switch-reaches-it.test.ts);
    this holds the server half, for every flow at once."""
    for name, src in _package_sources().items():
        if "otp_stage(" not in src or name == "common.py":
            continue
        assert "never here" in src, (
            f"services/filing_demo/{name} shows an OTP stage without saying "
            "the code is entered on the portal and not in PracticeSync")


def test_result_stage_constructor_cannot_omit_the_note():
    """The constructor derives the note itself — a flow author cannot forget
    it, which is stronger than reminding them."""
    stage = common.result_stage("GSTN", "ARN", "AA270426123456Z", "line", [])
    assert "SPECIMEN" in stage["specimen_note"]
    assert "GSTN" in stage["specimen_note"]


def test_a_missing_return_is_an_answer_not_an_incident():
    with pytest.raises(ValueError, match="not found"):
        gstr1.build(_db_with_return(), FIRM, CLIENT, {"return_id": "NOPE"})
    with pytest.raises(ValueError, match="return_id"):
        gstr1.build(_db_with_return(), FIRM, CLIENT, {})


def test_the_figures_are_the_records_own():
    out = gstr1.build(_db_with_return(), FIRM, CLIENT, {"return_id": "R1"})
    summary = out["stages"][0]
    by_label = {f["label"]: f.get("paise") for f in summary["figures"]}
    assert by_label["Taxable value"] == 1_00_000_00
    assert by_label["IGST"] == 9_000_00


# ── Specimen builders ───────────────────────────────────────────────────────

def test_every_specimen_matches_its_authoritys_format():
    assert len(common.specimen_gstn_arn("27X", "042026", "seed-1")) == 15
    assert len(common.specimen_itr_ack("seed-1")) == 15


def test_specimens_are_deterministic_and_seed_sensitive():
    assert common.specimen_itr_ack("a") == common.specimen_itr_ack("a")
    assert common.specimen_itr_ack("a") != common.specimen_itr_ack("b"), (
        "two different records demoing the same reference would look like a "
        "bug to anyone comparing screenshots"
    )


def test_no_reference_of_a_retired_walk_through_is_left():
    """The TDS, PF, ESI and MCA walk-throughs were retired on 17-12-2026 (POST-A-476), and the specimen numbers only they
    showed went with them: a reference shaped like an authority's has no place where no filing is walked through."""
    for gone in ("specimen_tds_prn", "specimen_epfo_trrn", "specimen_esic_challan", "specimen_mca_srn"):
        assert not hasattr(common, gone), gone


# ── The registry and the endpoints ──────────────────────────────────────────

def test_every_flow_is_registered_with_a_real_permission_resource():
    from core.permissions import PERMISSIONS
    # Only what software could file or complete has a walk-through (docs/compliance/09): the GST returns, the ITR, and the
    # e-invoice and the e-way bill (POST-A-739, 17-12-2026); the TDS statement, the PF return, the ESI payment and the MCA
    # forms were retired the same day (POST-A-476).
    assert set(fd.FLOWS) == {"gstr1", "gstr3b", "gstr9", "itr", "einvoice", "eway"}
    for flow, (builder, resource) in fd.FLOWS.items():
        assert callable(builder), flow
        assert resource in PERMISSIONS, (
            f"flow {flow} gates on unknown resource {resource!r} — the demo "
            "shows the module's real figures, so it must gate like the module"
        )
        assert "read" in PERMISSIONS[resource], resource


def test_capabilities_answers_off_when_the_kill_switch_is_thrown(monkeypatch):
    monkeypatch.setenv("ENABLE_FILING_SIMULATION", "false")
    out = fd_router.capabilities({"role": "Partner", "firm_id": FIRM})
    assert out["data"]["enabled"] is False
    assert out["data"]["flows"] == [], (
        "a disabled build must offer no flows, or a screen renders a button "
        "the preview endpoint will refuse — the dead-control fault"
    )


def test_capabilities_filters_flows_by_role(monkeypatch):
    monkeypatch.delenv("ENABLE_FILING_SIMULATION", raising=False)
    partner = fd_router.capabilities({"role": "Partner", "firm_id": FIRM})
    assert set(partner["data"]["flows"]) == set(fd.FLOWS)
    assert partner["data"]["real_filing"] is False


def test_the_per_person_grid_decides_who_is_offered_and_built_a_walk_through(monkeypatch):
    """`can_user`, not the role alone: a Manager a Partner has blocked from GST is neither offered nor built a GST
    walk-through, and one blocked from income tax is not offered the ITR one (held here since the PF and ESI
    walk-throughs that first carried the rule were retired on 17-12-2026, POST-A-476)."""
    from fastapi.testclient import TestClient
    from core.auth import get_current_user
    from main import app
    built: list[str] = []
    for name, resource in (("gstr1", "gst"), ("itr", "income_tax")):
        monkeypatch.setitem(fd.FLOWS, name,
                            (lambda *a, _n=name, **k: built.append(_n) or {"stages": [], "flow": _n}, resource))
    monkeypatch.setattr(fd_router, "assert_client_access", lambda *a, **k: None)
    monkeypatch.delenv("ENABLE_FILING_SIMULATION", raising=False)
    client = TestClient(app)

    def _as(overrides):
        app.dependency_overrides[get_current_user] = lambda: {
            "id": "m-1", "role": "Manager", "firm_id": FIRM, "permission_overrides": overrides}

    def _preview(flow):
        return from_response(client.post(f"/api/filing-demo/{flow}/preview", json={"client_id": CLIENT, "ref": {}}))
    try:
        _as({})
        flows = from_response(client.get("/api/filing-demo/capabilities"))["data"]["flows"]
        assert {"gstr1", "itr"} <= set(flows) and _preview("gstr1")["success"] is True and built == ["gstr1"]
        _as({"gst:read": False})
        flows = from_response(client.get("/api/filing-demo/capabilities"))["data"]["flows"]
        assert "gstr1" not in flows and "itr" in flows
        body = answer(_preview, "gstr1")
        assert body["success"] is False and body["status_code"] == 403 and "do not have access" in body["error"] and built == ["gstr1"]
        _as({"income_tax:read": False})
        assert "itr" not in from_response(client.get("/api/filing-demo/capabilities"))["data"]["flows"]
        assert _preview("itr")["success"] is False and built == ["gstr1"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_a_stub_flow_refuses_with_its_own_words():
    """A not-yet-built flow answers honestly instead of 500ing, so the
    endpoint can ship ahead of it. Stubs are DISCOVERED rather than named:
    the flow modules are being replaced one by one, and naming a particular
    module here made this test wrong the moment that flow was built (it
    originally pinned tds_return). When no stub remains, nothing is held to
    this rule and the loop is simply empty."""
    import importlib
    for name, src in _package_sources().items():
        if name in ("common.py", "__init__.py") or "not built yet" not in src:
            continue
        mod = importlib.import_module(f"services.filing_demo.{name[:-3]}")
        with pytest.raises(ValueError, match="not built yet"):
            mod.build(FakeDB(), FIRM, CLIENT, {})


def test_the_preview_endpoint_names_its_client_scope_check():
    """tests/test_router_client_scope.py's rule, honoured from birth: the
    scope check is visible in the endpoint's own source, not a call deep."""
    src = inspect.getsource(fd_router.preview)
    assert "assert_client_access(current_user, body.client_id)" in src


def test_the_three_year_bar_says_what_the_stored_advisories_and_faqs_say():
    """POST-A-732 (24-12-2026). GSTN's advisory of 07-06-2025 (news 607) and its advisory of 29-10-2025 (news 633, stored that day)
    use one sentence with two months, "will be implemented on the GST portal from July 2025 Tax period" and "from November 2025 Tax
    period", and neither says the other was put off. The walk-throughs named July until 30-11-2026 and November after it; they now
    name the year both fall in, and `filing_bar.SOURCE` gives both. They also said "at all" and "cannot be made", which GSTN's FAQs
    on barring and unbarring do not bear out."""
    from pathlib import Path
    from domain.gst import filing_bar
    from services.filing_demo import common
    src = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
    def text(*parts):
        return " ".join(src.joinpath(*parts).read_text(encoding="utf-8").split())
    a607 = text("gstn-advisories", "advisory-607-barring-of-returns-after-three-years-2025-06-07.txt")
    a633 = text("gstn-advisories", "advisory-633-file-pending-returns-before-expiry-of-three-years-2025-10-29.txt")
    faq = text("gstn-faqs", "unbarring-of-returns-faqs.txt")
    assert "will be implemented on the GST portal from July 2025 Tax period" in a607
    assert "will be implemented on the GST portal from November 2025 Tax period" in a633 and "Dated 29/10/2025" in a633
    assert "taxpayer can raise an application for unbarring such returns" in faq
    assert "a time period of 30 days will be given to the taxpayer to file the barred returns" in faq
    said = common.THREE_YEAR_BAR
    assert "since 2025" in said and "July 2025" not in said and "November 2025" not in said
    assert "unbar" in said and "30 days" in said and "at all" not in said and "cannot be made" not in said
    assert "July 2025 tax period" in filing_bar.SOURCE and "November 2025 tax period" in filing_bar.SOURCE
    assert "unbar" in filing_bar.SOURCE and "30 days" in filing_bar.SOURCE
