"""The document store with no firm on its rows was retired, and its routes do not come back (IT-18, POST-B-303).

It served demo documents belonging to demo clients, with no firm scope, as a CA's own. It was unmounted, then deleted; v1 and v2 are the
audited replacements. The other half of the finding, that a made-up figure is never read as a client's, is held by there being none in
the server (`tests/test_the_server_has_one_version_of_itself.py`, POST-A-043).
"""
from __future__ import annotations


def test_the_unversioned_document_intelligence_router_stays_unmounted(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    from main import app
    mounted = {r.path for r in app.routes}
    assert not any(p.startswith("/api/document-intelligence/") for p in mounted), "use document-intelligence-v1 / -v2 instead"
    # and the versioned ones ARE there, so this is not passing by the whole feature having disappeared
    assert any(p.startswith("/api/document-intelligence-v1/") for p in mounted)
    assert any(p.startswith("/api/document-intelligence-v2/") for p in mounted)
