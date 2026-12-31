"""
R2.8/F19 — AI extraction must stop fabricating data and stop persisting
mock-derived notices/tasks; the AI Copilot's firm-context builder must be
firm-scoped.

Covers:
  1. document-intelligence-v1 (invoice extraction): success path works;
     a missing GROQ_API_KEY or a failed Groq call must surface an honest
     failure — never the old hardcoded "Sample Vendor Pvt Ltd" mock payload.
  2. document-intelligence-v2 (notice extraction): success path still
     persists a government_notices row + linked task; a missing key or a
     failed Groq call must persist NOTHING (no notice, no task, no
     partner notification) — previously a full mock record was always
     created regardless of extraction outcome.
  3. Cross-firm tenancy: domain/task_service.py's overdue-task count, and
     routers/ai_copilot.py's `_build_firm_context`, must be scoped to the
     caller's own firm rather than defaulting to a platform-wide query.
"""
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from tests._route_answer import from_response
from tests import stores
from tests import seams
from services import invoice_reading

FIRM_A = "firm-aaa"
ITS_CLIENTS = {FIRM_A: ["c-001"]}
PARTNER_A = {"id": "u-a", "auth_user_id": "u-a", "firm_id": FIRM_A, "role": "Partner", "email": "a@f"}
def _text_pdf() -> bytes:
    """A real PDF WITH a text layer — what a digitally generated invoice is.

    These tests used `_TEXT_PDF` as "a PDF", which has no text layer
    at all. That string used to reach the text model as base64 noise dressed up
    as the document (ai-03), and the tests passed because the fake bytes took the
    text path; now a PDF with no text is read as a scan, so a test that means
    "an invoice with text" has to be one."""
    import io
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "TAX INVOICE  INV-777  Real Vendor Ltd  Total 5900.00")
    c.showPage()
    c.save()
    return buf.getvalue()


_TEXT_PDF = _text_pdf()


def _client_for(router, user):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app, raise_server_exceptions=False)


# ─── 1. document-intelligence-v1: invoice extraction ────────────────────────

class TestInvoiceExtractionV1:
    def test_successful_extraction_returns_real_data(self, monkeypatch):
        import routers.document_intelligence_v1 as mod
        seams.put(monkeypatch, [mod], "_GROQ_KEY", "fake-key")
        real = {
            "vendor_name": "Real Vendor Ltd",
            "vendor_gstin": "27AAAAA0000A1Z2",
            "invoice_no": "INV-777",
            "invoice_date": "2026-01-01",
            "taxable_amount_paise": 500000,
            "cgst_paise": 45000,
            "sgst_paise": 45000,
            "igst_paise": 0,
            "total_paise": 590000,
            "line_items": [],
        }
        seams.put(monkeypatch, [mod], "_groq_extract_text", MagicMock(return_value=real))
        c = _client_for(mod.router, PARTNER_A)
        files = {"file": ("invoice.pdf", _TEXT_PDF, "application/pdf")}
        data = {"client_id": "c-001"}
        r = c.post("/api/document-intelligence-v1/extract-invoice", files=files, data=data)
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        assert body["error"] is None
        assert body["data"]["extracted"]["vendor_name"] == "Real Vendor Ltd"
        assert body["data"]["extracted"]["invoice_no"] == "INV-777"
        assert body["data"]["requires_review"] is True

    def test_missing_groq_key_returns_honest_failure_not_mock(self, monkeypatch):
        import routers.document_intelligence_v1 as mod
        seams.put(monkeypatch, [mod], "_GROQ_KEY", "")
        c = _client_for(mod.router, PARTNER_A)
        files = {"file": ("invoice.pdf", _TEXT_PDF, "application/pdf")}
        data = {"client_id": "c-001"}
        r = c.post("/api/document-intelligence-v1/extract-invoice", files=files, data=data)
        assert r.status_code == 503
        body = from_response(r)
        assert body["success"] is False
        assert list(body["data"] or {}) in ([], ["document_url"]), "the file may be kept; nothing was read off it"
        assert "not configured" in body["error"]
        # Never leak which AI provider/env var backs this feature — an
        # internal implementation detail, and not actionable for the CA
        # (they can't set env vars on the server themselves).
        assert "GROQ" not in body["error"]
        # The old mock fallback must be completely gone.
        assert "Sample Vendor" not in str(body)
        assert "INV-2025-001" not in str(body)

    def test_groq_failure_returns_honest_failure_not_mock(self, monkeypatch):
        import routers.document_intelligence_v1 as mod
        seams.put(monkeypatch, [mod], "_GROQ_KEY", "fake-key")
        seams.put(monkeypatch, [mod], "_groq_extract_text", MagicMock(side_effect=RuntimeError("groq is down")))
        c = _client_for(mod.router, PARTNER_A)
        files = {"file": ("invoice.pdf", _TEXT_PDF, "application/pdf")}
        data = {"client_id": "c-001"}
        r = c.post("/api/document-intelligence-v1/extract-invoice", files=files, data=data)
        assert r.status_code == 502
        body = from_response(r)
        assert body["success"] is False
        assert list(body["data"] or {}) in ([], ["document_url"]), "the file may be kept; nothing was read off it"
        assert "Sample Vendor" not in str(body)
        assert "_is_mock" not in str(body)

    def test_mock_extraction_helper_removed(self):
        """The fabrication helper itself must no longer exist on the module."""
        import routers.document_intelligence_v1 as mod
        assert not hasattr(mod, "_mock_extraction")

    def test_image_upload_routes_through_the_vision_extractor_not_text(self, monkeypatch):
        """BUG FIX: a JPEG/PNG upload must call _gemini_extract_image (which
        sends the actual image bytes to a vision-capable model), never
        _groq_extract_text (which previously received nothing but a
        meaningless base64 snippet of the raw bytes dressed up as a text
        "note" — the model had no way to read the image, so every photo
        upload silently returned near-empty fields). Images route through
        Gemini specifically because Groq's own vision model returned a live
        404 model_not_found on this account — see _run_extraction."""
        import routers.document_intelligence_v1 as mod
        seams.put(monkeypatch, [mod], "_GEMINI_KEY", "fake-key")
        text_mock = MagicMock(side_effect=AssertionError("must not call the text extractor for an image"))
        image_mock = MagicMock(return_value={
            "vendor_name": "Photo Vendor", "vendor_gstin": None, "invoice_no": "PH-1",
            "invoice_date": None, "taxable_amount_paise": 0, "cgst_paise": 0,
            "sgst_paise": 0, "igst_paise": 0, "total_paise": 0, "line_items": [],
        })
        seams.put(monkeypatch, [mod], "_groq_extract_text", text_mock)
        seams.put(monkeypatch, [mod], "_gemini_extract_image", image_mock)
        c = _client_for(mod.router, PARTNER_A)
        files = {"file": ("bill.jpg", b"\xff\xd8\xff fake jpeg bytes", "image/jpeg")}
        data = {"client_id": "c-001"}
        r = c.post("/api/document-intelligence-v1/extract-invoice", files=files, data=data)
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        assert body["data"]["extracted"]["vendor_name"] == "Photo Vendor"
        image_mock.assert_called_once()
        text_mock.assert_not_called()

    def test_pdf_upload_still_routes_through_the_text_extractor(self, monkeypatch):
        import routers.document_intelligence_v1 as mod
        seams.put(monkeypatch, [mod], "_GROQ_KEY", "fake-key")
        text_mock = MagicMock(return_value={
            "vendor_name": "PDF Vendor", "vendor_gstin": None, "invoice_no": "PD-1",
            "invoice_date": None, "taxable_amount_paise": 0, "cgst_paise": 0,
            "sgst_paise": 0, "igst_paise": 0, "total_paise": 0, "line_items": [],
        })
        image_mock = MagicMock(side_effect=AssertionError("must not call the vision extractor for a PDF"))
        seams.put(monkeypatch, [mod], "_groq_extract_text", text_mock)
        seams.put(monkeypatch, [mod], "_gemini_extract_image", image_mock)
        c = _client_for(mod.router, PARTNER_A)
        files = {"file": ("invoice.pdf", _TEXT_PDF, "application/pdf")}
        data = {"client_id": "c-001"}
        r = c.post("/api/document-intelligence-v1/extract-invoice", files=files, data=data)
        assert r.status_code == 200
        assert r.json()["data"]["extracted"]["vendor_name"] == "PDF Vendor"
        text_mock.assert_called_once()
        image_mock.assert_not_called()

    def test_image_upload_without_gemini_key_returns_honest_failure(self, monkeypatch):
        """PDFs and images now need different provider keys — an image
        upload must not silently fall through to the PDF/Groq path or
        fabricate data just because GROQ_API_KEY happens to be set."""
        import routers.document_intelligence_v1 as mod
        seams.put(monkeypatch, [mod], "_GROQ_KEY", "fake-key")
        seams.put(monkeypatch, [mod], "_GEMINI_KEY", "")
        c = _client_for(mod.router, PARTNER_A)
        files = {"file": ("bill.jpg", b"\xff\xd8\xff fake jpeg bytes", "image/jpeg")}
        data = {"client_id": "c-001"}
        r = c.post("/api/document-intelligence-v1/extract-invoice", files=files, data=data)
        assert r.status_code == 503
        body = from_response(r)
        assert body["success"] is False
        assert "not configured" in body["error"]
        assert "GEMINI" not in body["error"]

    def test_parse_extraction_json_strips_markdown_fences_and_coerces_paise_fields(self):
        raw = (
            "```json\n"
            '{"vendor_name": "V", "vendor_gstin": null, "invoice_no": "I-1", '
            '"invoice_date": null, "taxable_amount_paise": "500000", "cgst_paise": null, '
            '"sgst_paise": null, "igst_paise": 90000, "total_paise": "590000", '
            '"line_items": [{"description": "x", "hsn_sac": null, "quantity": "2", '
            '"rate_paise": "1000", "gst_rate_bps": null}]}'
            "\n```"
        )
        data = invoice_reading._parse_extraction_json(raw)
        assert data["taxable_amount_paise"] == 500000
        assert data["cgst_paise"] == 0  # null coerced to 0, not left as None
        assert data["igst_paise"] == 90000
        assert data["total_paise"] == 590000
        li = data["line_items"][0]
        assert li["rate_paise"] == 1000
        assert li["quantity"] == 2.0
        # AI-01: a null rate is UNKNOWN, not 18%. This line used to pin the
        # default — the very behaviour that turned a read 0% into 18% — and the
        # new contract is in tests/test_an_unread_invoice_line_is_not_a_guess.py.
        assert li["gst_rate_bps"] is None
        assert "gst_rate" in li["not_read"]

    def test_gemini_extract_image_sends_the_actual_image_bytes(self, monkeypatch):
        """Regression guard for the fix itself: the vision call must include
        a Part built from the real uploaded bytes (not a text-only prompt),
        and must go to the configured Gemini model."""
        import routers.document_intelligence_v1 as mod
        from domain.ai import gemini_vision
        from google.genai import types

        captured = {}

        class _FakeResponse:
            text = '{"vendor_name": "V", "vendor_gstin": null, "invoice_no": null, "invoice_date": null, "taxable_amount_paise": 0, "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0, "total_paise": 0, "line_items": []}'

        class _FakeModels:
            def generate_content(self, **kwargs):
                captured.update(kwargs)
                return _FakeResponse()

        class _FakeGeminiClient:
            def __init__(self, api_key=None, **kwargs):
                captured["api_key"] = api_key
                captured["client_kwargs"] = kwargs
            models = _FakeModels()

        seams.put(monkeypatch, [mod], "_GEMINI_KEY", "fake-key")
        monkeypatch.setattr("google.genai.Client", _FakeGeminiClient)

        content = b"\xff\xd8\xff fake jpeg bytes"
        invoice_reading._gemini_extract_image(content, "image/jpeg")

        assert captured["api_key"] == "fake-key"
        assert captured["model"] == gemini_vision.vision_model()
        # ai-04: the call has a timeout of its own — the SDK default is none.
        assert captured["client_kwargs"]["http_options"].timeout
        image_part = next(p for p in captured["contents"] if isinstance(p, types.Part))
        assert image_part.inline_data.data == content
        assert image_part.inline_data.mime_type == "image/jpeg"
        assert any(isinstance(p, str) and "expert Indian accountant" in p for p in captured["contents"])


# ─── 2. document-intelligence-v2: notice extraction ─────────────────────────

class TestNoticeExtractionV2:
    def _reset(self, mod):
        stores.GOVERNMENT_NOTICES.clear()

    def test_successful_extraction_persists_the_notice_for_review_and_no_task(self, monkeypatch):
        """The notice is STAGED (ai-16): the row exists, awaiting a CA, and no task
        does. The task is created by the approve call — see
        tests/test_a_notice_reading_stages_and_a_ca_approves.py."""
        import routers.document_intelligence_v2 as mod
        self._reset(mod)
        seams.put(monkeypatch, [mod], "_GROQ_KEY", "fake-key")
        real = {
            "authority": "GSTN",
            "notice_type": "gst_scrutiny",
            "reference_no": "REAL-REF-42",
            "issue_date": "2026-01-01",
            "response_due_date": "2026-01-15",
            "description": "Respond to scrutiny notice.",
        }
        seams.put(monkeypatch, [mod], "_extract_with_groq", MagicMock(return_value=real))
        c = _client_for(mod.router, PARTNER_A)
        r = c.post("/api/document-intelligence-v2/notices/extract", json={
            "client_id": "c-001",
            "document_text": "Please respond to this GST scrutiny notice.",
        })
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        assert body["data"]["reference_no"] == "REAL-REF-42"
        assert body["data"]["ca_approved"] is False
        assert len(stores.GOVERNMENT_NOTICES) == 1
        stored = list(stores.GOVERNMENT_NOTICES.values())[0]
        assert stored["reference_no"] == "REAL-REF-42"
        assert stored["task_id"] is None
        assert stored["firm_id"] == FIRM_A

    def test_missing_groq_key_persists_nothing(self, monkeypatch):
        import routers.document_intelligence_v2 as mod
        self._reset(mod)
        seams.put(monkeypatch, [mod], "_GROQ_KEY", "")
        c = _client_for(mod.router, PARTNER_A)
        r = c.post("/api/document-intelligence-v2/notices/extract", json={
            "client_id": "c-001",
            "document_text": "This is a GST scrutiny notice, reference ABC123.",
        })
        assert r.status_code == 503
        body = from_response(r)
        assert body["success"] is False
        assert list(body["data"] or {}) in ([], ["document_url"]), "the file may be kept; nothing was read off it"
        assert "not configured" in body["error"]
        assert "GROQ" not in body["error"]
        # Nothing must be persisted for a failed/unavailable extraction.
        assert stores.GOVERNMENT_NOTICES == {}
        assert "REF-MOCK-001" not in str(body)

    def test_groq_failure_persists_nothing(self, monkeypatch):
        import routers.document_intelligence_v2 as mod
        self._reset(mod)
        seams.put(monkeypatch, [mod], "_GROQ_KEY", "fake-key")
        seams.put(monkeypatch, [mod], "_extract_with_groq", MagicMock(side_effect=RuntimeError("groq is down")))
        c = _client_for(mod.router, PARTNER_A)
        r = c.post("/api/document-intelligence-v2/notices/extract", json={
            "client_id": "c-001",
            "document_text": "This is a GST scrutiny notice.",
        })
        assert r.status_code == 502
        body = from_response(r)
        assert body["success"] is False
        assert list(body["data"] or {}) in ([], ["document_url"]), "the file may be kept; nothing was read off it"
        assert stores.GOVERNMENT_NOTICES == {}
        assert "REF-MOCK-001" not in str(body)

    def test_mock_extract_helper_removed(self):
        """The fabrication helper itself must no longer exist on the module."""
        import routers.document_intelligence_v2 as mod
        assert not hasattr(mod, "_mock_extract")


class TestCreateTaskForNoticeSchema:
    """task #225 finding #2: _create_task_for_notice built an invalid tasks
    row — status='pending' (not in the tasks.status CHECK constraint: 'todo',
    'in_progress', 'waiting_client', 'review_required', 'completed') and a
    'category' column that does not exist on the tasks table — so every real
    (non-mock) DB insert silently failed inside the try/except and the
    notice was left permanently missing its linked compliance task, with the
    caller never told. Exercises the real (_USE_MOCK=False) insert path
    directly against a fake db.table("tasks").insert(...) capture."""

    def test_inserted_task_uses_valid_status_and_drops_nonexistent_column(self, monkeypatch):
        import routers.document_intelligence_v2 as mod

        captured = {}

        class _FakeTable:
            def insert(self, data):
                captured.update(data)
                return self

            def execute(self):
                return None

        class _FakeDB:
            def table(self, name):
                assert name == "tasks"
                return _FakeTable()

        notice = {
            "notice_type": "gst_scrutiny", "authority": "GSTN",
            "reference_no": "REF-1", "response_due_date": "2026-08-01",
            "description": "Respond to notice.",
        }
        task_id = mod._create_task_for_notice(FIRM_A, "c-001", notice, _FakeDB())

        assert task_id is not None
        assert captured["status"] == "todo"
        assert "category" not in captured
        assert captured["source"] == "AI"


# ─── 3b. Cross-firm tenancy ──────────────────────────────────────────────────

# ─── 4. GET /api/ai-copilot/firm-context: sibling handler, same tenancy fix ──

# ─── 5. Legacy unversioned document-intelligence generation retired ─────────

class TestLegacyDocumentIntelligenceRouterRetired:
    """routers/document_intelligence.py (unversioned /api/document-intelligence)
    was a 4th, undisclosed extraction generation serving hardcoded fabricated
    data (fake confidence scores, fake GSTINs/TDS figures) verbatim via
    GET /{doc_id}/extraction — the exact class of fabrication R2.8 eliminated
    in document-intelligence-v1/v2. It has zero real callers (frontend or
    otherwise) and is retired in the R2.8 fix phase; assert it stays unmounted."""

    def test_unversioned_document_intelligence_router_not_mounted(self):
        import main
        paths = {r.path for r in main.app.routes}
        assert "/api/document-intelligence/documents" not in paths
        assert "/api/document-intelligence/{doc_id}/extraction" not in paths
        # v1/v2 (the real, audited generations) remain mounted.
        assert any(p.startswith("/api/document-intelligence-v1") for p in paths)
        assert any(p.startswith("/api/document-intelligence-v2") for p in paths)


# ─── 6. risk_engine.get_risk_dashboard_stats: "resolved" count firm-scoped ──
