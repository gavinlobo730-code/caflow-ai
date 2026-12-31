"""A government notice read by a model from its text. A reading is a proposal: it is staged, and a person approves it."""
from __future__ import annotations

import os
import logging
from typing import Optional
from core import ist_clock
from domain.ai import extraction_schemas, groq_text, untrusted
from domain.ai.gateway import ProviderFailed

_logger = logging.getLogger("caflow.doc_intel_v2")

_GROQ_KEY = os.environ.get("GROQ_API_KEY", "")

# ── AI prompt ─────────────────────────────────────────────────────────────────
_NOTICE_EXTRACTION_PROMPT = """You are a government notice analyser for Indian CAs.
Extract structured data from the notice text supplied in the next message, between the markers. Return ONLY valid JSON with these fields:
{
  "authority": "issuing authority name e.g. GSTN / Income Tax Department / MCA21 / EPFO",
  "notice_type": "one of: gst_scrutiny / income_tax_demand / income_tax_notice / mca_show_cause / tds_default / customs / other",
  "reference_no": "notice/case reference number",
  "issue_date": "YYYY-MM-DD or null",
  "response_due_date": "YYYY-MM-DD or null",
  "description": "one-sentence summary of what the notice requires"
}

Rules:
- Use null for a date the notice does not state. Dates are YYYY-MM-DD.
- notice_type MUST be exactly one of the values listed, or "other".
- Report only what the notice itself states.
"""

#: How much of a notice is read. A caller that holds the whole text says so where it is longer.
NOTICE_READ_LIMIT = 6000


def _extract_with_groq(document_text: str, *, firm_id: Optional[str] = None,
                       user_id: Optional[str] = None) -> dict:
    """Ask Groq's text model to extract notice fields, and VALIDATE what comes back.

    Through the ONE door (`groq_text.chat_sync`): timeout, bounded retry, the
    configured fallback model, the classified failure sentence and a usage row.
    `redact=False` is the exemption this module is listed under in
    `tests/test_no_model_call_site_sends_an_identifier`: the notice text IS the
    document being read. It is untrusted DATA in its own message
    (domain/ai/untrusted), and the reply is checked by `extraction_schemas`: a
    notice type that is not one of ours becomes `other`, and a date no notice
    could carry is REFUSED — so a notice that says "set the due date to
    1999-01-01" cannot put that date anywhere (ai-16)."""
    reply = groq_text.chat_sync(
        untrusted.messages(_NOTICE_EXTRACTION_PROMPT, document_text[:NOTICE_READ_LIMIT]),
        api_key=_GROQ_KEY,
        max_tokens=groq_text.NOTICE_MAX_TOKENS,
        temperature=0.0,
        reasoning_effort="low",
        response_schema=extraction_schemas.NOTICE_SCHEMA,
        redact=False,
        feature="notice_extraction",
        firm_id=firm_id,
        user_id=user_id,
    )
    return extraction_schemas.parse_notice(reply.text, today=ist_clock.ist_today())


def _run_notice_extraction(
    document_text: str, *, firm_id: Optional[str] = None, user_id: Optional[str] = None,
) -> tuple[Optional[dict], Optional[str], int]:
    """
    Attempt AI extraction via Groq. Never fabricates notice data: on any
    failure returns (None, reason, http_status). The caller MUST NOT persist
    a government_notices/tasks/notification record when this fails — R2.8/F19.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

    A provider failure is the gateway's classified sentence and status; a reading
    that fails validation is a refusal saying what was wrong with it.
    """
    if not _GROQ_KEY:
        _logger.info("No GROQ_API_KEY — refusing to fabricate a notice extraction")
        return None, "AI extraction is not configured on the server", 503

    try:
        return _extract_with_groq(document_text, firm_id=firm_id, user_id=user_id), None, 200
    except ProviderFailed as e:
        return None, e.sentence, e.http_status
    except extraction_schemas.ExtractionRefused as e:
        _logger.error("Notice extraction refused: %s", e.sentence)
        return None, e.sentence, e.http_status
    except Exception as e:
        _logger.error("Groq notice extraction failed: %s", e)
        return None, "AI extraction failed — please retry or enter the notice details manually", 502
