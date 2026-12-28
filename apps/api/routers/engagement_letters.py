"""
Engagement Letter Management System.

Covers the full engagement letter lifecycle for a CA firm:
  Draft → Generated → Sent → Viewed → Signed / Rejected / Expired

These engagement letters are DISTINCT from fee_engagements (the table used by
the existing engagements.py router for ongoing service engagement tracking).

All monetary values are stored in integer paise (₹1 = 100 paise) — never float.
CGST Act Section 31 requires written engagement documentation before service
commencement. These letters satisfy that requirement.

CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT any letter without explicit CA approval.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator, model_validator
from typing import Optional
from datetime import datetime, timezone, date
import re
import logging
import os
import uuid

from domain.day_text import day_text
from models.common import api_response
from models.iso_date import a_real_date
from core.permissions import rbac
from core.authz import assert_client_access, assert_lead_access, filter_by_client_or_lead
from services.audit_service import log_event
from core.ist_clock import ist_date_of, ist_today
from domain.engagement import expiry
from domain.engagement import sign_token as sign_token_form
from domain.money_sentence import rupee_text, rupee_whole_text
from domain.practice import proposal_terms
from core import db_provider
from core.db_provider import privileged_for
from core.observability import capture_soft_failure
from services import proposal_follow_on_service, workflow_events

_logger = logging.getLogger("caflow.engagement_letters")

router = APIRouter(prefix="/api/engagement-letters", tags=["engagement-letters"])


# ─── In-memory mock stores ────────────────────────────────────────────────────

_MOCK_TEMPLATES:   list[dict] = []
_MOCK_ENGAGEMENTS: list[dict] = []
_MOCK_EVENTS:      list[dict] = []


_db = db_provider.request_db_or_none


# ── Client-assignment scope (M2) ──────────────────────────────────────────────
# `core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a
# Manager, Executive or Reviewer sees only the clients in
# `user_client_assignments`. `create_engagement` already checked this; nothing
# else did, so an engagement id from another manager's client was accepted by
# every other endpoint — including `/send` (emails the letter to the client's
# own signatory), `/pdf`, `/sign`, `/reject` and `/recipient`, which changes the
# address the signing link goes to.
#
# TWO THINGS DELIBERATELY NOT GUARDED
#   * The `/templates` endpoints. `engagement_templates` has a `firm_id` and no
#     `client_id` (migration 115) — a template is firm property, reused across
#     every client. A client guard there would be theatre, and worse, it would
#     have to invent a client to check.
#   * An engagement whose `client_id` is NULL. That column is nullable because
#     an engagement can be raised against a **lead**, before they are a client
#     at all (`engagements.lead_id`). `leads` carries no client, so there is no
#     assignment to check: such a letter follows its LEAD, which a member who is
#     not a Partner sees when it is assigned to them or they added it
#     (`core.authz.can_see_lead`; migration 877 in the database). A letter that
#     names neither is the firm's.

def _engagement_owner(db, current_user: dict, engagement_id: str) -> tuple[bool, Optional[str]]:
    """`(row_exists, client_id)` for this engagement, firm-scoped.

    A pair, not just the id, because `client_id` is legitimately NULL here (a
    lead-stage engagement) and collapsing that into "not found" would 404 every
    pre-client engagement in the firm.
    """
    firm_id = current_user["firm_id"]
    if not db:
        eng = next((e for e in _MOCK_ENGAGEMENTS
                    if e.get("id") == engagement_id and e.get("firm_id") == firm_id), None)
        return (eng is not None, eng.get("client_id") if eng else None)
    rows = (db.table("engagements").select("client_id, lead_id")
            .eq("id", engagement_id).eq("firm_id", firm_id)
            .limit(1).execute().data) or []
    if rows and not rows[0].get("client_id") and rows[0].get("lead_id"):
        try:
            assert_lead_access(current_user, rows[0]["lead_id"], db)
        except HTTPException:
            return (False, None)
    return (bool(rows), rows[0].get("client_id") if rows else None)


def _assert_engagement_scope(db, current_user: dict, engagement_id: str) -> Optional[str]:
    """404 unless the caller may act on this engagement's client.

    404 rather than 403, and the same 404 as "no such engagement" — otherwise
    the status code becomes an oracle for which engagement ids are real.
    """
    found, client_id = _engagement_owner(db, current_user, engagement_id)
    if not found:
        raise HTTPException(status_code=404, detail="Engagement not found")
    assert_client_access(current_user, client_id, detail="Engagement not found")
    return client_id


def _advance_lead(lead_id, firm_id, target_stage, current_user) -> None:
    """
    Auto-advance the linked lead's pipeline stage after an engagement-letter
    transition (Objectives 1 & 2). No-op when there is no lead. The lazy import
    avoids a circular import with the lifecycle router, and any failure is
    swallowed — an engagement action must never fail because of a sync issue.
    """
    if not lead_id:
        return
    try:
        from routers.lifecycle import advance_lead_stage
        advance_lead_stage(
            lead_id, firm_id, target_stage,
            actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.lead_stage_advance", firm_id=firm_id, lead_id=lead_id)


def _revert_lead(lead_id, firm_id, current_user) -> None:
    """
    Revert the linked lead's pipeline stage after an engagement letter is rejected
    or deleted, so the lead is never orphaned mid-engagement (it recomputes from
    the lead's remaining live letters, falling back to "Lead"). No-op when there
    is no lead. Mirrors _advance_lead: lazy import to avoid a circular dependency,
    and any failure is swallowed — a reject/delete must never fail on a sync issue.
    """
    if not lead_id:
        return
    try:
        from routers.lifecycle import revert_lead_after_engagement_closed
        revert_lead_after_engagement_closed(
            lead_id, firm_id,
            actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
        )
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.lead_stage_revert", firm_id=firm_id, lead_id=lead_id)


# ─── Default templates ────────────────────────────────────────────────────────

_DEFAULT_TEMPLATES = [
    {
        "name": "GST Compliance Engagement",
        "service_type": "GST Compliance",
        "content": """<h2>Engagement Letter — GST Compliance Services</h2>
<p>Date: {{engagement_date}}</p>
<p>Dear {{client_name}},</p>
<p>We, <strong>{{firm_name}}</strong>, are pleased to confirm our engagement to provide
GST Compliance services to your organisation. This letter sets out the terms of our
engagement as agreed between us.</p>
<h3>Scope of Services</h3>
<ul>
  <li>Preparation and filing of GSTR-1 (outward supplies) by the 11th of each month
      — CGST Act Section 37 with Notification 83/2020-Central Tax</li>
  <li>Preparation and filing of GSTR-3B (summary return) by the 20th of each month
      — CGST Act Section 39 with Rule 61</li>
  <li>Reconciliation of GSTR-2B with purchase register on a monthly basis</li>
  <li>Assistance with GST notices and departmental correspondence</li>
  <li>Annual GSTR-9 filing by 31st December — CGST Act Section 44 with Rule 80</li>
</ul>
<h3>Fee</h3>
<p>Our professional fee for the above services is <strong>{{engagement_fee}} per month</strong>
(exclusive of applicable taxes), payable by the 10th of each month.</p>
<h3>Client Responsibilities</h3>
<p>You agree to provide all invoices, purchase documents, and bank statements by the
5th of each month to enable timely filing.</p>
<h3>Term</h3>
<p>This engagement commences on {{start_date}} and continues until terminated by either
party with 30 days' written notice.</p>
<p>Please sign and return a copy of this letter to confirm your acceptance.</p>
<br/>
<p>Yours sincerely,</p>
<p><strong>{{partner_name}}</strong><br/>Authorised Partner<br/>{{firm_name}}</p>
<p>Client Acceptance: _________________________ Date: _____________</p>""",
        "is_default": True,
    },
    {
        "name": "Income Tax Return Engagement",
        "service_type": "Income Tax Return",
        "content": """<h2>Engagement Letter — Income Tax Return Services</h2>
<p>Date: {{engagement_date}}</p>
<p>Dear {{client_name}},</p>
<p>We, <strong>{{firm_name}}</strong>, confirm our engagement to prepare and file your
Income Tax Return for the relevant Assessment Year (the tax year, for income of 2026-27 onwards).</p>
<h3>Scope of Services</h3>
<ul>
  <li>Computation of total income and tax liability for the return of income — IT Act Section 139
      (Section 263 of the Income-tax Act 2025 from tax year 2026-27)</li>
  <li>Preparation of ITR in the applicable form (ITR-1 / ITR-2 / ITR-3 / ITR-4 as
      applicable to your situation)</li>
  <li>Verification and e-filing on the Income Tax portal</li>
  <li>Assistance with assessment proceedings if any notices are received under
      IT Act Section 143(1) / 143(2) (Section 270 of the Income-tax Act 2025)</li>
  <li>PAN verification and Form 26AS reconciliation</li>
</ul>
<h3>Fee</h3>
<p>Our professional fee for the above services is <strong>{{engagement_fee}} per annum</strong>
(exclusive of applicable taxes).</p>
<h3>Client Responsibilities</h3>
<p>You shall provide Form 16 / Form 16A, bank statements, investment proofs, and all
relevant financial documents within 7 days of our request.</p>
<p>Please confirm your acceptance by signing below.</p>
<br/>
<p>Yours sincerely,</p>
<p><strong>{{partner_name}}</strong><br/>Authorised Partner<br/>{{firm_name}}</p>
<p>Client Acceptance: _________________________ Date: _____________</p>""",
        "is_default": True,
    },
    {
        "name": "Tax Audit Engagement",
        "service_type": "Tax Audit",
        "content": """<h2>Engagement Letter — Tax Audit Services</h2>
<p>Date: {{engagement_date}}</p>
<p>Dear {{client_name}},</p>
<p>We, <strong>{{firm_name}}</strong>, confirm our appointment as Tax Auditors for your
organisation under Section 44AB of the Income Tax Act, 1961 (Section 63 of the Income-tax Act, 2025
for a tax year from 2026-27).</p>
<h3>Scope of Services</h3>
<ul>
  <li>Audit of books of accounts under IT Act Section 44AB (Section 63 of the 2025 Act)</li>
  <li>Preparation and certification of Form 3CA/3CB and Form 3CD (Form No. 26 for a tax year from 2026-27,
      rule 47 of the Income-tax Rules 2026)</li>
  <li>Verification of tax computations, depreciation schedules, and deductions</li>
  <li>Reporting of specified domestic transactions if applicable (IT Act Section 92E; Section 172 of the 2025 Act)</li>
  <li>E-filing of Tax Audit Report on the Income Tax portal by 30th September</li>
</ul>
<h3>Fee</h3>
<p>Our professional fee for the Tax Audit is <strong>{{engagement_fee}}</strong>
(exclusive of applicable taxes), payable on completion of the audit.</p>
<h3>Independence</h3>
<p>We confirm that we are independent of your organisation as required by ICAI
Standards on Auditing and the Income Tax Act.</p>
<p>Please sign and return to confirm your acceptance.</p>
<br/>
<p>Yours sincerely,</p>
<p><strong>{{partner_name}}</strong><br/>Authorised Partner<br/>{{firm_name}}</p>
<p>Client Acceptance: _________________________ Date: _____________</p>""",
        "is_default": True,
    },
    {
        "name": "ROC Compliance Engagement",
        "service_type": "ROC Compliance",
        "content": """<h2>Engagement Letter — ROC Compliance Services</h2>
<p>Date: {{engagement_date}}</p>
<p>Dear {{client_name}},</p>
<p>We, <strong>{{firm_name}}</strong>, are pleased to confirm our engagement for
Registrar of Companies (ROC) compliance services under the Companies Act, 2013.</p>
<h3>Scope of Services</h3>
<ul>
  <li>Annual return filing — Form MGT-7 (Companies Act 2013, Section 92)</li>
  <li>Financial statements filing — Form AOC-4 (Companies Act 2013, Section 137)</li>
  <li>Director KYC (DIR-3 KYC): once every three financial years by 30 June, and within 30 days of a change in a director's contact details (Rule 12A, as amended from 31 March 2026)</li>
  <li>Event-based filings: change in directors, address, authorised capital</li>
  <li>Maintenance of statutory registers</li>
  <li>Board meeting minutes and secretarial record maintenance</li>
</ul>
<h3>Fee</h3>
<p>Our professional fee for the above services is <strong>{{engagement_fee}} per annum</strong>
(exclusive of applicable taxes).</p>
<p>Please sign below to confirm your acceptance.</p>
<br/>
<p>Yours sincerely,</p>
<p><strong>{{partner_name}}</strong><br/>Authorised Partner<br/>{{firm_name}}</p>
<p>Client Acceptance: _________________________ Date: _____________</p>""",
        "is_default": True,
    },
    {
        "name": "Bookkeeping Engagement",
        "service_type": "Bookkeeping",
        "content": """<h2>Engagement Letter — Bookkeeping Services</h2>
<p>Date: {{engagement_date}}</p>
<p>Dear {{client_name}},</p>
<p>We, <strong>{{firm_name}}</strong>, confirm our engagement to provide bookkeeping
and accounting services for your organisation.</p>
<h3>Scope of Services</h3>
<ul>
  <li>Recording of all accounting transactions on a monthly basis</li>
  <li>Bank reconciliation statements</li>
  <li>Preparation of monthly trial balance and P&amp;L statement</li>
  <li>Accounts receivable and payable management</li>
  <li>Preparation of financials per Schedule III of Companies Act 2013</li>
  <li>TDS computation and deduction tracking — IT Act Chapter XVII-B</li>
</ul>
<h3>Fee</h3>
<p>Our professional fee for the above services is <strong>{{engagement_fee}} per month</strong>
(exclusive of applicable taxes), payable by the 15th of each month.</p>
<h3>Client Responsibilities</h3>
<p>You shall provide all source documents (invoices, receipts, bank statements) by
the 5th of each month.</p>
<p>Please sign below to confirm your acceptance.</p>
<br/>
<p>Yours sincerely,</p>
<p><strong>{{partner_name}}</strong><br/>Authorised Partner<br/>{{firm_name}}</p>
<p>Client Acceptance: _________________________ Date: _____________</p>""",
        "is_default": True,
    },
    {
        "name": "Virtual CFO Engagement",
        "service_type": "Virtual CFO",
        "content": """<h2>Engagement Letter — Virtual CFO Services</h2>
<p>Date: {{engagement_date}}</p>
<p>Dear {{client_name}},</p>
<p>We, <strong>{{firm_name}}</strong>, are pleased to confirm our engagement to provide
Virtual CFO (Chief Financial Officer) services to your organisation.</p>
<h3>Scope of Services</h3>
<ul>
  <li>Monthly MIS reports: P&amp;L, Balance Sheet, Cash Flow statement</li>
  <li>Budget preparation, variance analysis, and financial forecasting</li>
  <li>Working capital management and cash flow planning</li>
  <li>Statutory compliance oversight (GST, TDS, ROC, Income Tax)</li>
  <li>Liaison with banks, investors, and statutory authorities</li>
  <li>Internal audit and risk management advisory</li>
  <li>Due diligence support for fundraising or transactions</li>
</ul>
<h3>Fee</h3>
<p>Our professional retainer fee is <strong>{{engagement_fee}} per month</strong>
(exclusive of applicable taxes), payable in advance by the 1st of each month.</p>
<h3>Exclusions</h3>
<p>Out-of-pocket expenses (travel, regulatory fees) shall be billed at actuals with
prior approval.</p>
<p>Please sign below to confirm your acceptance.</p>
<br/>
<p>Yours sincerely,</p>
<p><strong>{{partner_name}}</strong><br/>Authorised Partner<br/>{{firm_name}}</p>
<p>Client Acceptance: _________________________ Date: _____________</p>""",
        "is_default": True,
    },
]


# ─── Pydantic Models ──────────────────────────────────────────────────────────

class TemplateIn(BaseModel):
    name: str
    service_type: str
    content: str
    is_default: bool = False


class TemplateUpdate(BaseModel):
    name: Optional[str] = None
    service_type: Optional[str] = None
    content: Optional[str] = None
    is_default: Optional[bool] = None


# A letter that lapses before it starts is nonsense. One sentence for the two models and the PATCH route, which judges the dates a letter WOULD hold.
_LAPSE_SENTENCE = "The expiry date cannot be before the start date."


def _lapses_before_it_starts(start: Optional[str], expiry: Optional[str]) -> bool:
    """True when both days are known and the expiry is before the start (both are canonical YYYY-MM-DD, which compare as text). The same day is allowed."""
    return bool(start and expiry and expiry < start)


class EngagementIn(BaseModel):
    title: str
    template_id: Optional[str] = None
    lead_id: Optional[str] = None
    client_id: Optional[str] = None
    fee_amount_paise: int = 0
    start_date: Optional[str] = None    # ISO date string
    expiry_date: Optional[str] = None   # ISO date string
    recipient_name: Optional[str] = None
    recipient_email: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("start_date", "expiry_date")
    @classmethod
    def _optional_days(cls, v, info):
        """Both dates are optional and, when given, real days (`models/iso_date.a_real_date`): they went to a DATE column as typed, and a caller that is not the screen
        got the database's words in a 422 (PRE-A-015, fifteenth slice). A blank one is the same as absent."""
        return None if v is None or str(v).strip() == "" else a_real_date(v, info.field_name)

    @model_validator(mode="after")
    def _a_letter_does_not_lapse_before_it_starts(self):
        if _lapses_before_it_starts(self.start_date, self.expiry_date):
            raise ValueError(_LAPSE_SENTENCE)
        return self


class EngagementUpdate(BaseModel):
    title: Optional[str] = None
    fee_amount_paise: Optional[int] = None
    start_date: Optional[str] = None
    expiry_date: Optional[str] = None
    recipient_name: Optional[str] = None
    recipient_email: Optional[str] = None

    @field_validator("start_date", "expiry_date")
    @classmethod
    def _days_when_sent(cls, v, info):
        # A PATCH body the route reads without the fields that were not sent (`if v is not None`): a blank date read as absent would be dropped and reported as a success,
        # so it is refused in a sentence, and an omitted one stays omitted.
        return None if v is None else a_real_date(v, info.field_name)

    @model_validator(mode="after")
    def _a_letter_does_not_lapse_before_it_starts(self):
        # Only what was sent is seen here; a PATCH that sends one date is compared with the stored other by the route.
        if _lapses_before_it_starts(self.start_date, self.expiry_date):
            raise ValueError(_LAPSE_SENTENCE)
        return self


class SendIn(BaseModel):
    # Optional override for the destination address. When omitted, the letter's
    # recipient_email (falling back to the linked lead/client email) is used.
    to_email: Optional[str] = None


class ResendIn(BaseModel):
    # Optional ONE-OFF override address for this send only (does NOT persist as
    # the recipient — use PATCH /recipient for a durable change). When omitted,
    # the letter's saved recipient_email is reused.
    to_email: Optional[str] = None
    # Acknowledge the "this letter has expired" warning and resend anyway.
    force: bool = False


class RecipientIn(BaseModel):
    recipient_email: str
    resend: bool = False   # email the letter immediately after saving the address
    force: bool = False     # acknowledge an expiry warning when resend=True


class RegenerateLinkIn(BaseModel):
    resend: bool = False   # email the freshly-minted link after regenerating
    force: bool = False     # acknowledge an expiry warning when resend=True


class SignIn(BaseModel):
    signed_pdf_url: Optional[str] = None   # URL to uploaded signed copy


class RejectIn(BaseModel):
    rejection_notes: Optional[str] = None


# ─── Helpers ──────────────────────────────────────────────────────────────────

#: A rupee sign written immediately before the fee placeholder, in any of the spellings a template may carry
#: (the glyph, its two HTML entities, "Rs", "Rs." or "INR", with or without a space). `_format_fee` already
#: writes the sign, so one written beside the placeholder prints twice (PRE-A-025).
_SIGN_BEFORE_FEE = re.compile(r"(?:₹|&#8377;|&#x20b9;|\bRs\.?|\bINR)\s*(?=\{\{engagement_fee\}\})", re.IGNORECASE)


def _render_merge_fields(content: str, fields: dict) -> str:
    """Replace {{key}} placeholders with their values. Unknown keys are left blank.

    PRE-A-025: the fee field already carries its rupee sign, and a template stored before that was so (every
    firm's library made before the fix still reads '₹{{engagement_fee}}'), or one a CA writes with a sign of
    their own, printed '₹₹4,000' on the letter a client signs. A sign immediately before the placeholder is
    dropped here, so no stored or typed template can double it; nothing else in the template is touched.
    """
    content = _SIGN_BEFORE_FEE.sub("", content)
    for key, value in fields.items():
        content = content.replace("{{" + key + "}}", str(value or ""))
    return content


def _numbering_db(request_db):
    """The client the number sequence is read with: every letter of the firm in view, not the caller's.

    The number is ONE sequence for the firm, under a unique index on (firm_id, engagement_number), and it is taken from
    the newest letter. Read as a Manager assigned to some clients, that newest letter was the newest of THEIR clients'
    letters, so once the database hides another client's letters (migration 529) the next number was one already used,
    the insert failed on the index, and it failed every time: the Manager could not raise a letter again. The route has
    authorised the caller and the client already, and what comes back is a number, so the read uses the privileged
    client. Without one (mock mode, a test double) the caller's own client is the only one there is.
    """
    if not request_db:
        return None
    return db_provider.service_db_or_none() or request_db


def _next_engagement_no(db, firm_id: str) -> str:
    """Generate sequential engagement number like EL-2026-0001."""
    year = ist_today().year
    if not db:
        n = len(_MOCK_ENGAGEMENTS) + 1
        return f"EL-{year}-{n:04d}"
    res = (
        db.table("engagements")
        .select("engagement_number")
        .eq("firm_id", firm_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    rows = res.data or []
    if rows:
        try:
            parts = rows[0]["engagement_number"].split("-")
            last_no = int(parts[-1])
            return f"EL-{year}-{last_no + 1:04d}"
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="engagement.number_parse", firm_id=firm_id)
    return f"EL-{year}-0001"


def _format_fee(fee_amount_paise: int) -> str:
    """Format paise as ₹X — integer arithmetic, Indian digit grouping, never
    float. `domain/money_sentence` (over `domain/money_text.group_indian`, the one
    grouping implementation in the product, decision D6) writes it — every default template's own
    `{{engagement_fee}}` placeholder is merged with THIS string, which already
    carries the ₹ sign, so a template must never write a literal ₹ of its own
    beside the placeholder (that produced "₹₹18000" — a doubled sign and no
    comma at all, since this function used to interpolate the raw integer)."""
    # All monetary values in integer paise — CGST Act compliance. A whole-rupee fee prints without ".00", as the letters always have.
    if fee_amount_paise % 100:
        return rupee_text(fee_amount_paise)
    return rupee_whole_text(fee_amount_paise)


def _display_date(value) -> str:
    """A date a CLIENT reads in a signed document, not a raw ISO string.

    Matches the frontend's own `formatDate` convention
    (`apps/web/lib/services/formatting.ts`: day 2-digit, month short, year
    numeric — "29 Sep 2026") so an engagement letter and every other screen in
    the product describe a date the same way. `value` may be a `date` already
    (the caller's own `ist_today()`) or an ISO string read back off a stored
    row (`engagements.start_date`); an unparseable value is returned AS IS
    rather than raising — this is a merge field in a document about to be
    generated, not a validated form field, and a blank date is worse than an
    un-prettified one.
    """
    if isinstance(value, date):
        d = value
    else:
        try:
            d = date.fromisoformat(str(value)[:10])
        except (TypeError, ValueError):
            return str(value or "")
    return d.strftime("%d %b %Y")


def _seed_default_templates(db, firm_id: str, created_by: Optional[str]) -> list[dict]:
    """Seed the 6 default templates for a firm that has none."""
    now = datetime.now(timezone.utc).isoformat()
    seeded = []
    for tmpl in _DEFAULT_TEMPLATES:
        row = {
            "id":           str(uuid.uuid4()),
            "firm_id":      firm_id,
            "name":         tmpl["name"],
            "service_type": tmpl["service_type"],
            "content":      tmpl["content"],
            "version":      1,
            "is_default":   tmpl["is_default"],
            "is_deleted":   False,
            "created_by":   created_by,
            "created_at":   now,
            "updated_at":   now,
        }
        seeded.append(row)
    if not db:
        _MOCK_TEMPLATES.extend(seeded)
    else:
        try:
            privileged_for(db).table("engagement_templates").insert(seeded).execute()
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="engagement.template_seed", firm_id=firm_id)
    return seeded


def _log_engagement_event(
    db, engagement_id: str, firm_id: str, event_type: str,
    user_id: Optional[str], metadata: Optional[dict] = None
) -> None:
    """Insert an engagement_events row. Non-fatal — never raises."""
    now = datetime.now(timezone.utc).isoformat()
    event_row = {
        "id":             str(uuid.uuid4()),
        "engagement_id":  engagement_id,
        "firm_id":        firm_id,
        "event_type":     event_type,
        "user_id":        user_id,
        "metadata":       metadata,
        "created_at":     now,
    }
    if not db:
        _MOCK_EVENTS.append(event_row)
    else:
        try:
            db.table("engagement_events").insert(event_row).execute()
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="engagement.event_log", firm_id=firm_id, engagement_id=engagement_id, event_type=event_type)


# ─── Engagement letter email delivery ─────────────────────────────────────────

# Non-technical message shown to the CA when delivery fails for any infrastructure
# reason. The real cause (missing/invalid key, unverified sending domain, provider
# rejection, network error) is captured in the email transport logs — it is never
# exposed to the user (no env var names, config, provider details, or stack traces).
_GENERIC_SEND_FAILURE = (
    "We couldn't send the engagement email right now. "
    "Please try again later or contact your administrator."
)

# Statuses from which a letter may be resent / its link copied or regenerated:
# it has already been sent to the client and is awaiting their signature.
_RESENDABLE = {"Sent", "Viewed"}

def _is_expired(eng: dict) -> bool:
    """True when the letter is past its expiry_date (date-only, the Indian day). Letters with no expiry_date never expire. The rule is
    `domain/engagement/expiry`, the one the public signing page uses too."""
    return expiry.is_past_expiry(eng.get("expiry_date"))


def _presented_and_filtered(rows: list[dict], status: Optional[str]) -> list[dict]:
    """Each letter with its displayed status, and only those whose DISPLAYED status is the one asked for (all of them when none is)."""
    shown = [expiry.present(e) for e in rows]
    return [e for e in shown if e["displayed_status"] == status] if status else shown


def _build_sign_url(sign_token: Optional[str]) -> Optional[str]:
    """Build the public "Review & Sign Online" URL for a token.

    Query-param form (not a path segment): the web app is a Next.js static
    export, so /sign/ is one static page that reads the token client-side.
    token_urlsafe output (A-Z a-z 0-9 _ -) is query-safe without encoding.
    Returns None when FRONTEND_URL is not configured or no token is given.
    """
    if not sign_token:
        return None
    frontend_url = os.environ.get("FRONTEND_URL", "").strip().rstrip("/")
    return f"{frontend_url}/sign/?t={sign_token}" if frontend_url else None


def _resolve_recipient_email(db, eng: dict, override: Optional[str]) -> Optional[str]:
    """
    Pick the destination address for the engagement letter:
      explicit override → letter's recipient_email → linked lead/client email.
    Returns None when none can be found.
    """
    if override and override.strip():
        return override.strip()
    if eng.get("recipient_email"):
        return eng["recipient_email"]
    if db and eng.get("lead_id"):
        try:
            r = db.table("leads").select("email").eq("id", eng["lead_id"]).maybe_single().execute()
            if r.data and r.data.get("email"):
                return r.data["email"]
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="engagement.recipient_lead_read", engagement_id=eng.get("id"), lead_id=eng.get("lead_id"))
    if db and eng.get("client_id"):
        try:
            r = db.table("clients").select("email").eq("id", eng["client_id"]).maybe_single().execute()
            if r.data and r.data.get("email"):
                return r.data["email"]
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="engagement.recipient_client_read", engagement_id=eng.get("id"), client_id=eng.get("client_id"))
    return None


def _firm_sender(db, firm_id: str) -> tuple[Optional[str], Optional[str]]:
    """(name, contact email) of the PRACTICE, each None where not recorded.

    practice_management-04. The engagement letter is the practice writing to its
    own client, so the mail goes out under the practice's name and a client who
    answers it writes to the firm's contact address — not to the no-reply sender
    every mail used. `firms.email` is the practice's own contact address (NOT NULL
    in migration 003); a read that fails or a blank value is None, and the mail
    then goes as it always did rather than failing over a header.
    """
    if not db:
        return None, None
    try:
        r = db.table("firms").select("name, email").eq("id", firm_id).maybe_single().execute()
        row = r.data or {}
        return (row.get("name") or None), (row.get("email") or None)
    except Exception:
        return None, None


def _firm_name(db, firm_id: str) -> str:
    """Resolve the firm's display name for the letter/email; safe default on failure."""
    return _firm_sender(db, firm_id)[0] or "Your Chartered Accountant"


def _deliver_engagement_email(db, eng: dict, firm_id: str, to_email: Optional[str],
                              sign_url: Optional[str] = None) -> dict:
    """
    Email the engagement letter to the client — rendered inline in the body, with
    a PDF copy attached and (when provided) a "Review & Sign Online" link so the
    recipient can accept it electronically. Returns a delivery dict:
        {success: bool, to: str|None, provider_message_id: str|None, error: str|None}

    NEVER raises — the caller inspects `success` to decide whether to advance the
    letter to "Sent". A failed send leaves the letter in its current status so the
    CA knows it did not go out and can retry.

    This delivers to the CLIENT only — it is never a government-portal submission
    and is triggered by an explicit CA "Send to Client" action.
    """
    from services.email_service import send_engagement_letter

    dest = _resolve_recipient_email(db, eng, to_email)
    if not dest:
        return {"success": False, "to": None, "provider_message_id": None,
                "error": "No email address available — add a recipient email to the letter or enter one before sending."}

    # Validate format using the same validator as the invoice send flow.
    try:
        from email_validator import validate_email as _ve
        _ve(dest, check_deliverability=False)
    except Exception:
        return {"success": False, "to": dest, "provider_message_id": None,
                "error": f"Invalid email address: {dest}"}

    real_firm_name, firm_email = _firm_sender(db, firm_id)
    firm_name = real_firm_name or "Your Chartered Accountant"

    # Render the PDF attachment. On failure, degrade gracefully to a body-only
    # email — the full letter is already in the body, so the client still gets it.
    pdf_bytes = None
    pdf_filename = None
    try:
        from services.engagement_pdf_service import render_engagement_pdf
        pdf_bytes, pdf_filename = render_engagement_pdf(
            eng.get("content", ""), eng.get("engagement_number", "")
        )
    except Exception as exc:
        _logger.warning("engagement PDF render failed for %s (sending body-only): %s",
                        eng.get("engagement_number"), exc)

    success, provider_id = send_engagement_letter(
        to=dest,
        recipient_name=eng.get("recipient_name") or "Client",
        firm_name=firm_name,
        engagement_number=eng.get("engagement_number") or "",
        title=eng.get("title") or "Engagement Letter",
        letter_html=eng.get("content", ""),
        pdf_bytes=pdf_bytes,
        pdf_filename=pdf_filename,
        sign_url=sign_url,
        # SALES-13. The firm's own `email_templates` wording, where it has
        # written one. Passed as an id rather than resolved here: which table
        # holds the wording is the email service's business, and a second
        # reader of `email_templates` is how a second vocabulary starts.
        firm_id=firm_id,
        # practice_management-04: the practice is the sender of this mail, so
        # it goes out under the practice's name and a reply lands with the
        # practice. The fallback "Your Chartered Accountant" is body text, never
        # a display name — a mail is not sent "from" a placeholder.
        sender_name=real_firm_name,
        reply_to=firm_email,
    )
    if not success:
        # The true cause is logged in full by the email transport layer
        # (services.email_service._log_provider_error); surface only a generic,
        # non-technical message — never the env var, provider, or response body.
        _logger.error(
            "Engagement letter %s email delivery failed to %s (firm=%s) — see "
            "email transport logs for the provider error.",
            eng.get("engagement_number"), dest, firm_id,
        )
        return {"success": False, "to": dest, "provider_message_id": provider_id,
                "error": _GENERIC_SEND_FAILURE}
    return {"success": True, "to": dest, "provider_message_id": provider_id, "error": None}


def _load_engagement(db, engagement_id: str, firm_id: str) -> Optional[dict]:
    """Load a single engagement row scoped to the firm; None if absent/error."""
    try:
        res = (
            db.table("engagements")
            .select("*")
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .single()
            .execute()
        )
        return res.data
    except Exception:
        return None


def _do_resend(db, eng: dict, firm_id: str, to_email: Optional[str], actor: dict, token: Optional[str] = None) -> dict:
    """
    Re-deliver the SAME letter with a FRESH signing link (POST-B-021): only the link's hash is stored, so the link that went before
    cannot be sent again. On success the new hash replaces the old one (the earlier link stops working), last_sent_at and
    resend_count are bumped and a 'resent' audit event is logged; on a failed send nothing changes, so the earlier link still works.
    `token` is a link minted a moment ago by the caller (regenerate-link) to send instead of minting another. The new link is in the
    returned delivery dict as `sign_url`, the one time it is shown.

    This is the single shared send-again implementation behind /resend,
    /recipient (resend=true) and /regenerate-link (resend=true), so the delivery
    + history-tracking logic is never duplicated. The caller is responsible for
    all guards (status, not-deleted, expiry-confirmation) BEFORE calling this.

    Mutates `eng` in place to reflect the new last_sent_at/resend_count and the new stored hash, so the caller can return
    `eng` as the updated engagement. Returns the delivery dict
    {success, to, provider_message_id, error}; never raises on a send failure
    (only on a DB write failure, surfaced as 422).
    """
    now = datetime.now(timezone.utc).isoformat()
    engagement_id = eng["id"]
    if token:
        stored = sign_token_form.stored_form(token)
    else:
        token, stored = sign_token_form.new_token()
    sign_url = _build_sign_url(token)

    delivery = _deliver_engagement_email(db, eng, firm_id, to_email, sign_url)
    if not delivery["success"]:
        _log_engagement_event(db, engagement_id, firm_id, "resend_failed",
                              actor.get("auth_user_id"),
                              {"to": delivery.get("to"), "error": delivery.get("error")})
        return delivery

    new_count = int(eng.get("resend_count") or 0) + 1
    update = {"last_sent_at": now, "updated_at": now, "resend_count": new_count, "sign_token": stored}
    try:
        db.table("engagements").update(update).eq("id", engagement_id).eq("firm_id", firm_id).execute()
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    eng.update(update)

    _log_engagement_event(db, engagement_id, firm_id, "resent",
                          actor.get("auth_user_id"),
                          {"to": delivery.get("to"),
                           "provider_message_id": delivery.get("provider_message_id"),
                           "resend_count": new_count})
    try:
        log_event(firm_id, "engagement", engagement_id, "resend",
                  actor_id=actor.get("auth_user_id"), actor_email=actor.get("email"),
                  new_data={"emailed_to": delivery.get("to"), "resend_count": new_count})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.audit_resend", firm_id=firm_id, engagement_id=engagement_id)
    delivery["sign_url"] = sign_url
    delivery["earlier_link_replaced"] = True
    return delivery


# ─── Template Endpoints ───────────────────────────────────────────────────────

@router.get("/templates")
def list_templates(
    current_user: dict = Depends(rbac("engagement", "read")),
):
    """
    List all non-deleted engagement letter templates for the firm.
    If no templates exist, seeds 6 professional defaults.
    """
    db = _db()
    firm_id = current_user["firm_id"]

    if not db:
        templates = [
            t for t in _MOCK_TEMPLATES
            if t.get("firm_id") == firm_id and not t.get("is_deleted")
        ]
        if not templates:
            templates = _seed_default_templates(db, firm_id, current_user.get("auth_user_id"))
        return api_response(True, {"templates": templates, "total": len(templates)})

    try:
        res = (
            db.table("engagement_templates")
            .select("*")
            .eq("firm_id", firm_id)
            .eq("is_deleted", False)
            .order("created_at")
            .execute()
        )
        templates = res.data or []
        if not templates:
            templates = _seed_default_templates(db, firm_id, current_user.get("auth_user_id"))
            # Re-fetch after seeding so we return DB rows with DB timestamps
            res2 = (
                db.table("engagement_templates")
                .select("*")
                .eq("firm_id", firm_id)
                .eq("is_deleted", False)
                .order("created_at")
                .execute()
            )
            templates = res2.data or templates
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return api_response(True, {"templates": templates, "total": len(templates)})


@router.post("/templates")
def create_template(
    body: TemplateIn,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """Create a new engagement letter template. Manager+."""
    db = _db()
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()
    row = {
        "id":           str(uuid.uuid4()),
        "firm_id":      firm_id,
        "name":         body.name,
        "service_type": body.service_type,
        "content":      body.content,
        "version":      1,
        "is_default":   body.is_default,
        "is_deleted":   False,
        "created_by":   current_user.get("auth_user_id"),
        "created_at":   now,
        "updated_at":   now,
    }
    if not db:
        _MOCK_TEMPLATES.append(row)
        return api_response(True, {"template": row})

    try:
        res = privileged_for(db).table("engagement_templates").insert(row).execute()
        created = (res.data or [row])[0]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        log_event(firm_id, "engagement_template", created["id"], "create",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  new_data={"name": body.name, "service_type": body.service_type})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement_template.audit_create", firm_id=firm_id, template_id=created.get("id"))
    return api_response(True, {"template": created})


@router.get("/templates/{template_id}")
def get_template(
    template_id: str,
    current_user: dict = Depends(rbac("engagement", "read")),
):
    """Get a single engagement letter template."""
    db = _db()
    firm_id = current_user["firm_id"]

    if not db:
        tmpl = next(
            (t for t in _MOCK_TEMPLATES
             if t["id"] == template_id and t.get("firm_id") == firm_id
             and not t.get("is_deleted")),
            None,
        )
        if not tmpl:
            raise HTTPException(status_code=404, detail="Template not found")
        return api_response(True, {"template": tmpl})

    try:
        res = (
            db.table("engagement_templates")
            .select("*")
            .eq("id", template_id)
            .eq("firm_id", firm_id)
            .eq("is_deleted", False)
            .single()
            .execute()
        )
        tmpl = res.data
    except Exception:
        tmpl = None
    if not tmpl:
        raise HTTPException(status_code=404, detail="Template not found")
    return api_response(True, {"template": tmpl})


@router.patch("/templates/{template_id}")
def update_template(
    template_id: str,
    body: TemplateUpdate,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """Update an engagement letter template. Increments version. Manager+."""
    db = _db()
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=422, detail="No fields to update")
    updates["updated_at"] = now

    if not db:
        tmpl = next(
            (t for t in _MOCK_TEMPLATES
             if t["id"] == template_id and t.get("firm_id") == firm_id
             and not t.get("is_deleted")),
            None,
        )
        if not tmpl:
            raise HTTPException(status_code=404, detail="Template not found")
        old_version = tmpl.get("version", 1)
        tmpl.update(updates)
        tmpl["version"] = old_version + 1
        return api_response(True, {"template": tmpl})

    # Fetch existing for version bump
    try:
        existing_res = (
            db.table("engagement_templates")
            .select("version")
            .eq("id", template_id)
            .eq("firm_id", firm_id)
            .eq("is_deleted", False)
            .single()
            .execute()
        )
        existing = existing_res.data
    except Exception:
        existing = None
    if not existing:
        raise HTTPException(status_code=404, detail="Template not found")

    updates["version"] = existing["version"] + 1
    try:
        res = (
            privileged_for(db).table("engagement_templates")
            .update(updates)
            .eq("id", template_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        updated = (res.data or [{}])[0]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        log_event(firm_id, "engagement_template", template_id, "update",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  new_data=updates)
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement_template.audit_update", firm_id=firm_id, template_id=template_id)
    return api_response(True, {"template": updated})


@router.delete("/templates/{template_id}")
def delete_template(
    template_id: str,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """Soft-delete an engagement letter template (sets is_deleted=true). Manager+."""
    db = _db()
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    if not db:
        tmpl = next(
            (t for t in _MOCK_TEMPLATES
             if t["id"] == template_id and t.get("firm_id") == firm_id
             and not t.get("is_deleted")),
            None,
        )
        if not tmpl:
            raise HTTPException(status_code=404, detail="Template not found")
        tmpl["is_deleted"] = True
        tmpl["updated_at"] = now
        return api_response(True, {"message": "Template deleted", "template_id": template_id})

    try:
        existing_res = (
            db.table("engagement_templates")
            .select("id")
            .eq("id", template_id)
            .eq("firm_id", firm_id)
            .eq("is_deleted", False)
            .single()
            .execute()
        )
        existing = existing_res.data
    except Exception:
        existing = None
    if not existing:
        raise HTTPException(status_code=404, detail="Template not found")

    try:
        privileged_for(db).table("engagement_templates").update({
            "is_deleted": True,
            "updated_at": now,
        }).eq("id", template_id).eq("firm_id", firm_id).execute()
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        log_event(firm_id, "engagement_template", template_id, "delete",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  new_data={"is_deleted": True})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement_template.audit_delete", firm_id=firm_id, template_id=template_id)
    return api_response(True, {"message": "Template deleted", "template_id": template_id})


# ─── Engagement Letter Endpoints ──────────────────────────────────────────────

@router.get("")
def list_engagements(
    status: Optional[str] = Query(None),
    lead_id: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("engagement", "read")),
):
    """List engagement letters with optional filters by status, lead_id, or client_id."""
    # Optional client_id: check the one that was asked for, or — for the
    # firm-wide view — narrow to the caller's own book. a letter made
    # to a LEAD is kept where the lead is the caller's to see.
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    firm_id = current_user["firm_id"]

    if not db:
        result = [
            e for e in _MOCK_ENGAGEMENTS
            if e.get("firm_id") == firm_id and not e.get("is_deleted")
        ]
        if lead_id:
            result = [e for e in result if e.get("lead_id") == lead_id]
        if client_id:
            result = [e for e in result if e.get("client_id") == client_id]
        else:
            result = filter_by_client_or_lead(current_user, result, db)
        result = _presented_and_filtered(result, status)
        return api_response(True, {"engagements": result, "total": len(result)})

    try:
        q = (
            db.table("engagements")
            .select("*")
            .eq("firm_id", firm_id)
            .eq("is_deleted", False)
        )
        # A status filter is applied to the DISPLAYED status below, after the rows are read: "Expired" is not stored, and "Sent" must not
        # list a letter whose last day has passed.
        if lead_id:
            q = q.eq("lead_id", lead_id)
        if client_id:
            q = q.eq("client_id", client_id)
        res = q.order("created_at", desc=True).execute()
        engagements = res.data or []
        if not client_id:
            engagements = filter_by_client_or_lead(current_user, engagements, db)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    engagements = _presented_and_filtered(engagements, status)
    return api_response(True, {"engagements": engagements, "total": len(engagements)})


@router.post("")
def create_engagement(
    body: EngagementIn,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """
    Create a new engagement letter in Draft status. Manager+.
    Auto-generates engagement_number (EL-YYYY-NNNN).
    If template_id is provided, copies template content into engagement.content.
    All fees stored in integer paise — CGST Act Section 31.
    """
    db = _db()
    firm_id = current_user["firm_id"]

    # Tenant isolation: body.client_id/lead_id are otherwise unvalidated --
    # without this, an engagement letter (and later its /generate output, which
    # renders client_name/pan/gstin) could be created against another firm's
    # real client or lead by supplying/guessing its id.
    assert_client_access(current_user, body.client_id)
    if body.lead_id and db:
        from services import named_row_ownership
        named_row_ownership.lead_is_the_firms(db, firm_id, body.lead_id)
        assert_lead_access(current_user, body.lead_id, db, detail="That lead was not found.")

    now = datetime.now(timezone.utc).isoformat()
    engagement_id = str(uuid.uuid4())
    engagement_number = _next_engagement_no(_numbering_db(db), firm_id)

    # Resolve template content if template_id provided
    content = ""
    if body.template_id:
        if not db:
            tmpl = next(
                (t for t in _MOCK_TEMPLATES
                 if t["id"] == body.template_id and t.get("firm_id") == firm_id
                 and not t.get("is_deleted")),
                None,
            )
        else:
            try:
                tmpl_res = (
                    db.table("engagement_templates")
                    .select("content")
                    .eq("id", body.template_id)
                    .eq("firm_id", firm_id)
                    .eq("is_deleted", False)
                    .single()
                    .execute()
                )
                tmpl = tmpl_res.data
            except Exception:
                tmpl = None
        if tmpl:
            content = tmpl.get("content", "")

    # fee_amount_paise must be a non-negative integer — CGST Act compliance
    fee_paise = int(body.fee_amount_paise)
    if fee_paise < 0:
        raise HTTPException(status_code=422, detail="fee_amount_paise must be non-negative")

    row = {
        "id":                engagement_id,
        "firm_id":           firm_id,
        "lead_id":           body.lead_id,
        "client_id":         body.client_id,
        "template_id":       body.template_id,
        "engagement_number": engagement_number,
        "title":             body.title,
        "status":            "Draft",
        "content":           content,
        "fee_amount_paise":  fee_paise,
        "start_date":        body.start_date,
        "expiry_date":       body.expiry_date,
        "recipient_name":    body.recipient_name,
        "recipient_email":   body.recipient_email,
        "generated_pdf_url": None,
        "signed_pdf_url":    None,
        "sent_at":           None,
        "viewed_at":         None,
        "signed_at":         None,
        "rejected_at":       None,
        "rejection_notes":   None,
        "is_deleted":        False,
        "created_by":        current_user.get("auth_user_id"),
        "created_at":        now,
        "updated_at":        now,
    }

    if not db:
        _MOCK_ENGAGEMENTS.append(row)
        _log_engagement_event(db, engagement_id, firm_id, "created",
                              current_user.get("auth_user_id"))
        # Objective 1: creating a letter advances the linked lead to "Engagement Drafted".
        _advance_lead(row.get("lead_id"), firm_id, "Engagement Drafted", current_user)
        return api_response(True, {"engagement": row})

    try:
        res = db.table("engagements").insert(row).execute()
        created = (res.data or [row])[0]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _log_engagement_event(db, engagement_id, firm_id, "created",
                          current_user.get("auth_user_id"),
                          {"title": body.title, "engagement_number": engagement_number})
    try:
        log_event(firm_id, "engagement", engagement_id, "create",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  new_data={"title": body.title, "engagement_number": engagement_number,
                             "fee_amount_paise": fee_paise})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.audit_create", firm_id=firm_id, engagement_id=engagement_id)
    # Objective 1: creating a letter advances the linked lead to "Engagement Drafted".
    _advance_lead(created.get("lead_id") or body.lead_id, firm_id, "Engagement Drafted", current_user)
    return api_response(True, {"engagement": created})


def _letter_of_proposal(db, firm_id: str, proposal_id: str) -> Optional[dict]:
    if not db:
        return next((e for e in _MOCK_ENGAGEMENTS if e.get("proposal_id") == proposal_id and not e.get("is_deleted")), None)
    rows = (db.table("engagements").select("*").eq("firm_id", firm_id).eq("proposal_id", proposal_id).eq("is_deleted", False).limit(1).execute().data or [])
    return rows[0] if rows else None


def _template_text(db, firm_id: str, template_id: Optional[str]) -> Optional[str]:
    if not template_id:
        return None
    if not db:
        return next((t.get("content") for t in _MOCK_TEMPLATES if t["id"] == template_id and t.get("firm_id") == firm_id), None)
    rows = db.table("engagement_templates").select("content").eq("id", template_id).eq("firm_id", firm_id).eq("is_deleted", False).limit(1).execute().data or []
    return rows[0].get("content") if rows else None


def write_letter_from_proposal(proposal: dict, actor: dict) -> dict:
    """The draft engagement letter of an accepted proposal (POST-A-201): its title, the fee accepted, who accepted it, and the words of what was
    agreed after the firm's template. ONE letter for a proposal, which the database holds (migration 951): asked twice, the one there is comes
    back. It is a DRAFT: the CA reads it, generates it and sends it for signature as any other.

    With the server's own client, because the client accepting through a link is nobody signed in; every row is of the proposal's own firm."""
    db = db_provider.service_db_or_none()
    firm_id, accepted = proposal["firm_id"], proposal.get("accepted_option") or {}
    there = _letter_of_proposal(db, firm_id, proposal["id"])
    if there:
        return there
    now = datetime.now(timezone.utc).isoformat()
    row = {
        "id": str(uuid.uuid4()), "firm_id": firm_id, "lead_id": proposal.get("lead_id"), "client_id": proposal.get("client_id"),
        "template_id": proposal.get("letter_template_id"), "proposal_id": proposal["id"], "title": proposal.get("title"), "status": "Draft",
        "content": proposal_terms.letter_body(proposal, accepted, _template_text(db, firm_id, proposal.get("letter_template_id")),
                                              _display_date(str(ist_date_of(proposal.get("accepted_at") or now)))),
        "fee_amount_paise": int(accepted.get("fee_paise") or 0), "recipient_name": proposal.get("accepted_by_name"),
        "recipient_email": proposal.get("link_emailed_to"), "is_deleted": False, "created_by": proposal.get("created_by"), "created_at": now, "updated_at": now,
    }
    for attempt in (1, 2):
        row["engagement_number"] = _next_engagement_no(_numbering_db(db), firm_id)
        if not db:
            _MOCK_ENGAGEMENTS.append(row)
            break
        try:
            row = (db.table("engagements").insert(row).execute().data or [row])[0]
            break
        except Exception:
            # Two answers at once, or a letter numbered in the same moment. The proposal's letter if it is there now, else the next number once.
            there = _letter_of_proposal(db, firm_id, proposal["id"])
            if there:
                return there
            if attempt == 2:
                raise
    _log_engagement_event(db, row["id"], firm_id, "created", actor.get("auth_user_id"),
                          {"title": row["title"], "engagement_number": row["engagement_number"], "from_proposal": proposal.get("proposal_no")})
    _advance_lead(row.get("lead_id"), firm_id, "Engagement Drafted", actor)
    return row


@router.get("/{engagement_id}")
def get_engagement(
    engagement_id: str,
    current_user: dict = Depends(rbac("engagement", "read")),
):
    """Get a single engagement letter with its audit event history."""
    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]

    if not db:
        eng = next(
            (e for e in _MOCK_ENGAGEMENTS
             if e["id"] == engagement_id and e.get("firm_id") == firm_id
             and not e.get("is_deleted")),
            None,
        )
        if not eng:
            raise HTTPException(status_code=404, detail="Engagement not found")
        events = [ev for ev in _MOCK_EVENTS if ev.get("engagement_id") == engagement_id]
        return api_response(True, {"engagement": expiry.present(eng), "events": events})

    try:
        eng_res = (
            db.table("engagements")
            .select("*")
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .single()
            .execute()
        )
        eng = eng_res.data
    except Exception:
        eng = None
    if not eng or eng.get("is_deleted"):
        raise HTTPException(status_code=404, detail="Engagement not found")

    try:
        ev_res = (
            db.table("engagement_events")
            .select("*")
            .eq("engagement_id", engagement_id)
            .order("created_at")
            .execute()
        )
        events = ev_res.data or []
    except Exception:
        events = []

    return api_response(True, {"engagement": expiry.present(eng), "events": events})


@router.patch("/{engagement_id}")
def update_engagement(
    engagement_id: str,
    body: EngagementUpdate,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """Update an engagement letter. Only allowed when status is Draft. Manager+."""
    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=422, detail="No fields to update")

    # Validate paise if provided
    if "fee_amount_paise" in updates:
        updates["fee_amount_paise"] = int(updates["fee_amount_paise"])
        if updates["fee_amount_paise"] < 0:
            raise HTTPException(status_code=422, detail="fee_amount_paise must be non-negative")

    updates["updated_at"] = now
    # The order of the two dates is judged on what the letter WOULD hold: the model sees only what was sent, so a PATCH of one date is compared with the stored other.
    touches_dates = "start_date" in updates or "expiry_date" in updates

    if not db:
        eng = next(
            (e for e in _MOCK_ENGAGEMENTS
             if e["id"] == engagement_id and e.get("firm_id") == firm_id),
            None,
        )
        if not eng:
            raise HTTPException(status_code=404, detail="Engagement not found")
        if eng["status"] != "Draft":
            raise HTTPException(status_code=409,
                                detail=f"Cannot update engagement in '{eng['status']}' status. Only Draft engagements can be updated.")
        if touches_dates and _lapses_before_it_starts(updates.get("start_date", eng.get("start_date")), updates.get("expiry_date", eng.get("expiry_date"))):
            raise HTTPException(status_code=422, detail=_LAPSE_SENTENCE)
        eng.update(updates)
        _log_engagement_event(db, engagement_id, firm_id, "updated",
                              current_user.get("auth_user_id"))
        return api_response(True, {"engagement": eng})

    try:
        existing_res = (
            db.table("engagements")
            .select("status, start_date, expiry_date")
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .single()
            .execute()
        )
        existing = existing_res.data
    except Exception:
        existing = None
    if not existing:
        raise HTTPException(status_code=404, detail="Engagement not found")

    if existing["status"] != "Draft":
        raise HTTPException(status_code=409,
                            detail=f"Cannot update engagement in '{existing['status']}' status. Only Draft engagements can be updated.")
    if touches_dates and _lapses_before_it_starts(updates.get("start_date", existing.get("start_date")), updates.get("expiry_date", existing.get("expiry_date"))):
        raise HTTPException(status_code=422, detail=_LAPSE_SENTENCE)

    try:
        res = (
            db.table("engagements")
            .update(updates)
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        updated = (res.data or [{}])[0]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _log_engagement_event(db, engagement_id, firm_id, "updated",
                          current_user.get("auth_user_id"), updates)
    try:
        log_event(firm_id, "engagement", engagement_id, "update",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  new_data=updates)
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.audit_update", firm_id=firm_id, engagement_id=engagement_id)
    return api_response(True, {"engagement": updated})


@router.post("/{engagement_id}/generate")
def generate_engagement(
    engagement_id: str,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """
    Transition Draft → Generated.
    Renders all {{merge_fields}} in the content using lead/client data.
    Returns the rendered content. Manager+.
    """
    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()
    today = ist_today().isoformat()

    if not db:
        eng = next(
            (e for e in _MOCK_ENGAGEMENTS
             if e["id"] == engagement_id and e.get("firm_id") == firm_id),
            None,
        )
        if not eng:
            raise HTTPException(status_code=404, detail="Engagement not found")
        if eng["status"] != "Draft":
            raise HTTPException(status_code=409,
                                detail=f"Cannot generate: engagement is '{eng['status']}', expected 'Draft'.")
        fields = {
            "client_name":      eng.get("recipient_name") or "Client",
            "client_pan":       "",
            "client_gstin":     "",
            "firm_name":        _firm_name(db, firm_id),
            # current_user has no "name" key (core/auth.py builds "full_name")
            # — reading "name" was always None and fell through to the raw
            # login email, which is what the client's own sign-off showed.
            "partner_name":     current_user.get("full_name") or current_user.get("email") or "Partner",
            "engagement_fee":   _format_fee(int(eng.get("fee_amount_paise") or 0)),
            "engagement_date":  _display_date(today),
            "start_date":       _display_date(eng.get("start_date") or today),
        }
        rendered = _render_merge_fields(eng.get("content", ""), fields)
        eng["content"] = rendered
        eng["status"] = "Generated"
        eng["updated_at"] = now
        _log_engagement_event(db, engagement_id, firm_id, "generated",
                              current_user.get("auth_user_id"))
        return api_response(True, {"engagement": eng, "rendered_content": rendered})

    try:
        eng_res = (
            db.table("engagements")
            .select("*")
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .single()
            .execute()
        )
        eng = eng_res.data
    except Exception:
        eng = None
    if not eng:
        raise HTTPException(status_code=404, detail="Engagement not found")
    if eng["status"] != "Draft":
        raise HTTPException(status_code=409,
                            detail=f"Cannot generate: engagement is '{eng['status']}', expected 'Draft'.")

    # Resolve lead/client data for merge fields
    client_name = eng.get("recipient_name") or ""
    client_pan = ""
    client_gstin = ""

    if eng.get("lead_id"):
        try:
            lead_res = (
                db.table("leads")
                .select("company_name, contact_name")
                .eq("id", eng["lead_id"])
                .eq("firm_id", firm_id)
                .maybe_single()
                .execute()
            )
            if lead_res.data:
                client_name = client_name or lead_res.data.get("company_name") or lead_res.data.get("contact_name") or ""
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="engagement.merge_lead_read", firm_id=firm_id, engagement_id=engagement_id)

    if eng.get("client_id"):
        try:
            client_res = (
                db.table("clients")
                .select("client_name, pan, gstin")
                .eq("id", eng["client_id"])
                .eq("firm_id", firm_id)
                .maybe_single()
                .execute()
            )
            if client_res.data:
                client_name = client_name or client_res.data.get("client_name") or ""
                client_pan = client_res.data.get("pan") or ""
                client_gstin = client_res.data.get("gstin") or ""
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="engagement.merge_client_read", firm_id=firm_id, engagement_id=engagement_id)

    fields = {
        "client_name":      client_name or "Client",
        "client_pan":       client_pan,
        "client_gstin":     client_gstin,
        "firm_name":        _firm_name(db, firm_id),
        # current_user has no "name" key (core/auth.py builds "full_name")
        # — reading "name" was always None and fell through to the raw
        # login email, which is what the client's own sign-off showed.
        "partner_name":     current_user.get("full_name") or current_user.get("email") or "Partner",
        "engagement_fee":   _format_fee(int(eng.get("fee_amount_paise") or 0)),
        "engagement_date":  _display_date(today),
        "start_date":       _display_date(eng.get("start_date") or today),
    }
    rendered = _render_merge_fields(eng.get("content", ""), fields)

    try:
        res = (
            db.table("engagements")
            .update({"status": "Generated", "content": rendered, "updated_at": now})
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        updated = (res.data or [eng])[0]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _log_engagement_event(db, engagement_id, firm_id, "generated",
                          current_user.get("auth_user_id"),
                          {"merge_fields_resolved": list(fields.keys())})
    try:
        log_event(firm_id, "engagement", engagement_id, "status_change",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  old_data={"status": "Draft"},
                  new_data={"status": "Generated"})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.audit_generate", firm_id=firm_id, engagement_id=engagement_id)
    return api_response(True, {"engagement": updated, "rendered_content": rendered})


@router.post("/{engagement_id}/send")
def send_engagement(
    engagement_id: str,
    body: Optional[SendIn] = None,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """
    Send the engagement letter to the client and transition Generated/Draft → Sent.

    The letter is emailed to the recipient (rendered inline in the body, with a
    PDF copy attached) via the firm's configured email provider. The status only
    advances to "Sent" if the email actually goes out — a failed delivery leaves
    the letter editable/re-sendable and tells the CA why. Manager+.

    CA REVIEW REQUIRED — delivery is to the CLIENT only, never to a government
    portal, and is triggered by this explicit CA action.
    """
    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()
    override = body.to_email if body else None

    _VALID_SEND_STATUSES = {"Draft", "Generated"}

    if not db:
        # Mock mode (no Supabase configured — local/dev/tests): record the status
        # transition only. Real email delivery requires the DB-backed path below.
        eng = next(
            (e for e in _MOCK_ENGAGEMENTS
             if e["id"] == engagement_id and e.get("firm_id") == firm_id),
            None,
        )
        if not eng:
            raise HTTPException(status_code=404, detail="Engagement not found")
        if eng["status"] not in _VALID_SEND_STATUSES:
            raise HTTPException(status_code=409,
                                detail=f"Cannot send: engagement is '{eng['status']}'. Expected one of: {sorted(_VALID_SEND_STATUSES)}.")
        eng["status"] = "Sent"
        eng["sent_at"] = now
        eng["last_sent_at"] = now
        eng["updated_at"] = now
        _log_engagement_event(db, engagement_id, firm_id, "sent",
                              current_user.get("auth_user_id"))
        # Objective 1: sending a letter advances the linked lead to "Engagement Sent".
        _advance_lead(eng.get("lead_id"), firm_id, "Engagement Sent", current_user)
        return api_response(True, {"engagement": eng})

    try:
        eng_res = (
            db.table("engagements")
            .select("*")
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .single()
            .execute()
        )
        eng = eng_res.data
    except Exception:
        eng = None
    if not eng:
        raise HTTPException(status_code=404, detail="Engagement not found")
    if eng["status"] not in _VALID_SEND_STATUSES:
        raise HTTPException(status_code=409,
                            detail=f"Cannot send: engagement is '{eng['status']}'. Expected one of: {sorted(_VALID_SEND_STATUSES)}.")

    # Mint a public, unguessable sign token and build the "Review & Sign Online" link included in the email. Only its hash is kept
    # (POST-B-021), so a send always mints a fresh one; the link is returned once, below, and is not kept anywhere it could be read.
    sign_token, stored_token = sign_token_form.new_token()
    sign_url = _build_sign_url(sign_token)

    # Actually email the letter to the client. Only advance to "Sent" if it goes out.
    delivery = _deliver_engagement_email(db, eng, firm_id, override, sign_url)
    if not delivery["success"]:
        _log_engagement_event(db, engagement_id, firm_id, "send_failed",
                              current_user.get("auth_user_id"),
                              {"to": delivery.get("to"), "error": delivery.get("error")})
        # Return 200 with success=false (matches the invoice send pattern) so the
        # UI shows a clean message; the letter stays in its current status.
        return api_response(False, {"engagement": eng, "delivery": delivery}, delivery["error"])

    try:
        res = (
            db.table("engagements")
            .update({"status": "Sent", "sent_at": now, "last_sent_at": now,
                     "updated_at": now, "sign_token": stored_token})
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        updated = (res.data or [{}])[0]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _log_engagement_event(db, engagement_id, firm_id, "sent",
                          current_user.get("auth_user_id"),
                          {"to": delivery.get("to"),
                           "provider_message_id": delivery.get("provider_message_id")})
    try:
        log_event(firm_id, "engagement", engagement_id, "status_change",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  old_data={"status": eng["status"]},
                  new_data={"status": "Sent", "sent_at": now,
                             "emailed_to": delivery.get("to")})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.audit_send", firm_id=firm_id, engagement_id=engagement_id)
    # Objective 1: sending a letter advances the linked lead to "Engagement Sent".
    _advance_lead(eng.get("lead_id"), firm_id, "Engagement Sent", current_user)
    return api_response(True, {"engagement": expiry.present(updated), "delivery": delivery, "sign_url": sign_url})


@router.post("/{engagement_id}/resend")
def resend_engagement(
    engagement_id: str,
    body: Optional[ResendIn] = None,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """
    Resend the SAME engagement letter — same subject, same PDF, same engagement
    number — with a FRESH signing link (POST-B-021, the owner's decision of 1-12-2026): only a link's hash is kept, so the link sent
    before cannot be sent again, and once the new one goes out the earlier one stops working (a link pasted into WhatsApp before a
    resend no longer opens; the screen says so). Reuses the existing engagement; never creates a new one, never changes status.
    Updates last_sent_at and increments resend_count, and records a 'resent' audit event.

    Pass to_email for a one-off send to a different address (does NOT persist —
    use PATCH /recipient for that). An expired letter is resent only with
    force=true. Manager+.
    """
    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()
    override = body.to_email if body else None
    force = bool(body.force) if body else False

    if not db:
        eng = next((e for e in _MOCK_ENGAGEMENTS
                    if e["id"] == engagement_id and e.get("firm_id") == firm_id
                    and not e.get("is_deleted")), None)
        if not eng:
            raise HTTPException(status_code=404, detail="Engagement not found")
        if eng["status"] not in _RESENDABLE:
            raise HTTPException(status_code=409,
                                detail=f"Cannot resend: engagement is '{eng['status']}'. Only sent letters awaiting signature can be resent.")
        eng["last_sent_at"] = now
        eng["resend_count"] = int(eng.get("resend_count") or 0) + 1
        eng["updated_at"] = now
        _log_engagement_event(db, engagement_id, firm_id, "resent",
                              current_user.get("auth_user_id"),
                              {"to": override or eng.get("recipient_email"),
                               "resend_count": eng["resend_count"]})
        return api_response(True, {"engagement": eng})

    eng = _load_engagement(db, engagement_id, firm_id)
    if not eng or eng.get("is_deleted"):
        raise HTTPException(status_code=404, detail="Engagement not found")
    if eng["status"] not in _RESENDABLE:
        raise HTTPException(status_code=409,
                            detail=f"Cannot resend: engagement is '{eng['status']}'. Only sent letters awaiting signature can be resent.")
    # Security: an expired letter must not be resent without an explicit warning.
    if _is_expired(eng) and not force:
        return api_response(
            False,
            {"engagement": eng, "needs_confirmation": True, "reason": "expired",
             "expiry_date": eng.get("expiry_date")},
            f"This engagement letter expired on {day_text(eng.get('expiry_date'))}. Resend anyway?")

    delivery = _do_resend(db, eng, firm_id, override, current_user)
    if not delivery["success"]:
        return api_response(False, {"engagement": expiry.present(eng), "delivery": delivery}, delivery["error"])
    return api_response(True, {"engagement": expiry.present(eng), "delivery": delivery})


@router.patch("/{engagement_id}/recipient")
def change_recipient(
    engagement_id: str,
    body: RecipientIn,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """
    Change the recipient email on an already-sent letter ("send it to my Gmail
    instead") WITHOUT creating a new engagement or regenerating the token.
    Optionally resend immediately (resend=true). Manager+.
    """
    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    new_email = (body.recipient_email or "").strip()
    if not new_email:
        raise HTTPException(status_code=422, detail="recipient_email is required.")
    try:
        from email_validator import validate_email as _ve
        _ve(new_email, check_deliverability=False)
    except Exception as _cause:
        raise HTTPException(status_code=422, detail=f"Invalid email address: {new_email}") from _cause

    if not db:
        eng = next((e for e in _MOCK_ENGAGEMENTS
                    if e["id"] == engagement_id and e.get("firm_id") == firm_id
                    and not e.get("is_deleted")), None)
        if not eng:
            raise HTTPException(status_code=404, detail="Engagement not found")
        eng["recipient_email"] = new_email
        eng["updated_at"] = now
        _log_engagement_event(db, engagement_id, firm_id, "recipient_changed",
                              current_user.get("auth_user_id"), {"to": new_email})
        return api_response(True, {"engagement": eng})

    eng = _load_engagement(db, engagement_id, firm_id)
    if not eng or eng.get("is_deleted"):
        raise HTTPException(status_code=404, detail="Engagement not found")
    if eng["status"] in ("Signed", "Rejected"):
        raise HTTPException(status_code=409,
                            detail=f"Cannot change the recipient on a '{eng['status']}' letter.")

    try:
        res = (db.table("engagements")
               .update({"recipient_email": new_email, "updated_at": now})
               .eq("id", engagement_id).eq("firm_id", firm_id).execute())
        updated = (res.data or [{}])[0]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    eng["recipient_email"] = new_email   # reflect for an immediate resend below

    _log_engagement_event(db, engagement_id, firm_id, "recipient_changed",
                          current_user.get("auth_user_id"), {"to": new_email})
    try:
        log_event(firm_id, "engagement", engagement_id, "recipient_change",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  new_data={"recipient_email": new_email})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.audit_recipient_change", firm_id=firm_id, engagement_id=engagement_id)

    # Optional immediate resend (only meaningful while awaiting signature).
    if body.resend and eng["status"] in _RESENDABLE:
        if _is_expired(eng) and not body.force:
            return api_response(
                True,
                {"engagement": updated, "needs_confirmation": True,
                 "reason": "expired", "expiry_date": eng.get("expiry_date")},
                None)
        delivery = _do_resend(db, eng, firm_id, new_email, current_user)
        return api_response(bool(delivery["success"]),
                            {"engagement": eng, "delivery": delivery},
                            None if delivery["success"] else delivery["error"])

    return api_response(True, {"engagement": updated})


@router.post("/{engagement_id}/regenerate-link")
def regenerate_link(
    engagement_id: str,
    body: Optional[RegenerateLinkIn] = None,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """
    ADVANCED: mint a brand-new signing token, INVALIDATING every previously
    shared link (the public lookup is by the hash of the presented token, and the row now holds the new one's). The new link is
    returned once, as `sign_url` (POST-B-021).
    The UI confirms this destructive action first. Optionally resend the new link
    (resend=true). Cannot regenerate a signed/rejected/deleted letter's link.
    Manager+.
    """
    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()
    do_resend = bool(body.resend) if body else False
    force = bool(body.force) if body else False
    new_token, new_stored = sign_token_form.new_token()

    if not db:
        eng = next((e for e in _MOCK_ENGAGEMENTS
                    if e["id"] == engagement_id and e.get("firm_id") == firm_id
                    and not e.get("is_deleted")), None)
        if not eng:
            raise HTTPException(status_code=404, detail="Engagement not found")
        if eng["status"] not in _RESENDABLE:
            raise HTTPException(status_code=409,
                                detail=f"Cannot regenerate the link for a '{eng['status']}' letter.")
        eng["sign_token"] = new_stored
        eng["updated_at"] = now
        _log_engagement_event(db, engagement_id, firm_id, "link_regenerated",
                              current_user.get("auth_user_id"))
        return api_response(True, {"engagement": eng, "sign_url": _build_sign_url(new_token)})

    eng = _load_engagement(db, engagement_id, firm_id)
    if not eng or eng.get("is_deleted"):
        raise HTTPException(status_code=404, detail="Engagement not found")
    # Only a letter awaiting signature has a link worth rotating; a signed letter
    # must never have its (now-evidentiary) link silently changed.
    if eng["status"] not in _RESENDABLE:
        raise HTTPException(status_code=409,
                            detail=f"Cannot regenerate the link for a '{eng['status']}' letter.")

    try:
        res = (db.table("engagements")
               .update({"sign_token": new_stored, "updated_at": now})
               .eq("id", engagement_id).eq("firm_id", firm_id).execute())
        updated = (res.data or [{}])[0]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    eng["sign_token"] = new_stored   # the row now holds the NEW link's hash; a resend below sends that same link

    _log_engagement_event(db, engagement_id, firm_id, "link_regenerated",
                          current_user.get("auth_user_id"))
    try:
        log_event(firm_id, "engagement", engagement_id, "link_regenerate",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  new_data={"link_regenerated": True})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.audit_link_regenerate", firm_id=firm_id, engagement_id=engagement_id)

    if do_resend:
        if _is_expired(eng) and not force:
            return api_response(
                True,
                {"engagement": updated, "needs_confirmation": True,
                 "reason": "expired", "expiry_date": eng.get("expiry_date")},
                None)
        delivery = _do_resend(db, eng, firm_id, None, current_user, token=new_token)
        return api_response(bool(delivery["success"]),
                            {"engagement": eng, "delivery": delivery, "sign_url": _build_sign_url(new_token)},
                            None if delivery["success"] else delivery["error"])

    return api_response(True, {"engagement": eng, "sign_url": _build_sign_url(new_token)})


@router.get("/{engagement_id}/pdf")
def download_engagement_pdf(
    engagement_id: str,
    current_user: dict = Depends(rbac("engagement", "read")),
):
    """
    Download the engagement letter PDF. It is re-rendered from the stored
    content, which is deterministic — the same content always yields the same PDF
    — so this is byte-for-byte the copy that was emailed. (The MVP does not
    persist PDFs to object storage; the immutable sent content IS the source of
    truth.) Read access.
    """
    from fastapi.responses import Response
    from services.engagement_pdf_service import render_engagement_pdf

    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]
    if not db:
        eng = next((e for e in _MOCK_ENGAGEMENTS
                    if e["id"] == engagement_id and e.get("firm_id") == firm_id
                    and not e.get("is_deleted")), None)
    else:
        eng = _load_engagement(db, engagement_id, firm_id)
    if not eng or eng.get("is_deleted"):
        raise HTTPException(status_code=404, detail="Engagement not found")

    try:
        pdf_bytes, filename = render_engagement_pdf(
            eng.get("content", ""), eng.get("engagement_number", ""))
    except Exception as exc:
        _logger.warning("engagement PDF download render failed for %s: %s",
                        eng.get("engagement_number"), exc)
        raise HTTPException(status_code=422, detail="Could not render the engagement PDF.") from exc

    return Response(content=pdf_bytes, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/{engagement_id}/sign")
def sign_engagement(
    engagement_id: str,
    body: SignIn,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """
    Transition Sent/Viewed → Signed. Records signed_at and optional signed_pdf_url.
    Manager+. CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
    """
    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    _VALID_SIGN_STATUSES = {"Sent", "Viewed"}

    if not db:
        eng = next(
            (e for e in _MOCK_ENGAGEMENTS
             if e["id"] == engagement_id and e.get("firm_id") == firm_id),
            None,
        )
        if not eng:
            raise HTTPException(status_code=404, detail="Engagement not found")
        if eng["status"] not in _VALID_SIGN_STATUSES:
            raise HTTPException(status_code=409,
                                detail=f"Cannot sign: engagement is '{eng['status']}'. Expected one of: {sorted(_VALID_SIGN_STATUSES)}.")
        eng["status"] = "Signed"
        eng["signed_at"] = now
        eng["updated_at"] = now
        if body.signed_pdf_url:
            eng["signed_pdf_url"] = body.signed_pdf_url
        _log_engagement_event(db, engagement_id, firm_id, "signed",
                              current_user.get("auth_user_id"),
                              {"signed_pdf_url": body.signed_pdf_url})
        # Objective 1: signing a letter advances the linked lead to "Engagement Signed".
        _advance_lead(eng.get("lead_id"), firm_id, "Engagement Signed", current_user)
        return api_response(True, {"engagement": eng, "started": []})

    try:
        eng_res = (
            db.table("engagements")
            .select("status, lead_id")
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .single()
            .execute()
        )
        eng = eng_res.data
    except Exception:
        eng = None
    if not eng:
        raise HTTPException(status_code=404, detail="Engagement not found")
    if eng["status"] not in _VALID_SIGN_STATUSES:
        raise HTTPException(status_code=409,
                            detail=f"Cannot sign: engagement is '{eng['status']}'. Expected one of: {sorted(_VALID_SIGN_STATUSES)}.")

    update: dict = {"status": "Signed", "signed_at": now, "updated_at": now}
    if body.signed_pdf_url:
        update["signed_pdf_url"] = body.signed_pdf_url

    try:
        res = (
            db.table("engagements")
            .update(update)
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        updated = (res.data or [{}])[0]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _log_engagement_event(db, engagement_id, firm_id, "signed",
                          current_user.get("auth_user_id"),
                          {"signed_pdf_url": body.signed_pdf_url})
    try:
        log_event(firm_id, "engagement", engagement_id, "status_change",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  old_data={"status": eng["status"]},
                  new_data={"status": "Signed", "signed_at": now})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.audit_sign", firm_id=firm_id, engagement_id=engagement_id)
    # Objective 1: signing a letter advances the linked lead to "Engagement Signed".
    _advance_lead(eng.get("lead_id"), firm_id, "Engagement Signed", current_user)
    # A letter written from an accepted proposal starts what was agreed (POST-A-201).
    started = proposal_follow_on_service.start_work(firm_id, updated)
    workflow_events.engagement_signed(firm_id, updated)
    return api_response(True, {"engagement": updated, "started": started})


@router.post("/{engagement_id}/reject")
def reject_engagement(
    engagement_id: str,
    body: RejectIn,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """
    Transition Sent/Viewed → Rejected. Records rejected_at and optional rejection_notes.
    Manager+.
    """
    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    _VALID_REJECT_STATUSES = {"Sent", "Viewed"}

    if not db:
        eng = next(
            (e for e in _MOCK_ENGAGEMENTS
             if e["id"] == engagement_id and e.get("firm_id") == firm_id),
            None,
        )
        if not eng:
            raise HTTPException(status_code=404, detail="Engagement not found")
        if eng["status"] not in _VALID_REJECT_STATUSES:
            raise HTTPException(status_code=409,
                                detail=f"Cannot reject: engagement is '{eng['status']}'. Expected one of: {sorted(_VALID_REJECT_STATUSES)}.")
        eng["status"] = "Rejected"
        eng["rejected_at"] = now
        eng["updated_at"] = now
        if body.rejection_notes:
            eng["rejection_notes"] = body.rejection_notes
        _log_engagement_event(db, engagement_id, firm_id, "rejected",
                              current_user.get("auth_user_id"),
                              {"rejection_notes": body.rejection_notes})
        # A rejected letter must not orphan the lead — revert it to an active stage.
        _revert_lead(eng.get("lead_id"), firm_id, current_user)
        return api_response(True, {"engagement": eng})

    try:
        eng_res = (
            db.table("engagements")
            .select("status, lead_id")
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .single()
            .execute()
        )
        eng = eng_res.data
    except Exception:
        eng = None
    if not eng:
        raise HTTPException(status_code=404, detail="Engagement not found")
    if eng["status"] not in _VALID_REJECT_STATUSES:
        raise HTTPException(status_code=409,
                            detail=f"Cannot reject: engagement is '{eng['status']}'. Expected one of: {sorted(_VALID_REJECT_STATUSES)}.")

    update: dict = {"status": "Rejected", "rejected_at": now, "updated_at": now}
    if body.rejection_notes:
        update["rejection_notes"] = body.rejection_notes

    try:
        res = (
            db.table("engagements")
            .update(update)
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        updated = (res.data or [{}])[0]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _log_engagement_event(db, engagement_id, firm_id, "rejected",
                          current_user.get("auth_user_id"),
                          {"rejection_notes": body.rejection_notes})
    try:
        log_event(firm_id, "engagement", engagement_id, "status_change",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  old_data={"status": eng["status"]},
                  new_data={"status": "Rejected", "rejected_at": now,
                             "rejection_notes": body.rejection_notes})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.audit_reject", firm_id=firm_id, engagement_id=engagement_id)
    # A rejected letter must not orphan the lead — revert it to an active stage.
    _revert_lead(eng.get("lead_id"), firm_id, current_user)
    return api_response(True, {"engagement": updated})


@router.delete("/{engagement_id}")
def delete_engagement(
    engagement_id: str,
    current_user: dict = Depends(rbac("engagement", "write")),
):
    """
    Soft-delete (discard/cancel) an engagement letter. Manager+.

    The record is preserved (is_deleted=true) so audit history stays intact — it
    simply stops appearing in lists. A signed letter cannot be deleted (it is the
    binding mandate that gates lead→client conversion). Deleting reverts the linked
    lead to an active pipeline stage so it is never orphaned.
    """
    db = _db()
    _assert_engagement_scope(db, current_user, engagement_id)
    firm_id = current_user["firm_id"]
    now = datetime.now(timezone.utc).isoformat()

    if not db:
        eng = next(
            (e for e in _MOCK_ENGAGEMENTS
             if e["id"] == engagement_id and e.get("firm_id") == firm_id
             and not e.get("is_deleted")),
            None,
        )
        if not eng:
            raise HTTPException(status_code=404, detail="Engagement not found")
        if eng["status"] == "Signed":
            raise HTTPException(status_code=409,
                                detail="Cannot delete a signed engagement letter. It is the binding mandate for this client.")
        eng["is_deleted"] = True
        eng["updated_at"] = now
        _log_engagement_event(db, engagement_id, firm_id, "deleted",
                              current_user.get("auth_user_id"),
                              {"prior_status": eng.get("status")})
        # Discarding a letter must not orphan the lead — revert it to an active stage.
        _revert_lead(eng.get("lead_id"), firm_id, current_user)
        return api_response(True, {"message": "Engagement deleted", "engagement_id": engagement_id})

    try:
        eng_res = (
            db.table("engagements")
            .select("status, lead_id, is_deleted")
            .eq("id", engagement_id)
            .eq("firm_id", firm_id)
            .single()
            .execute()
        )
        eng = eng_res.data
    except Exception:
        eng = None
    if not eng or eng.get("is_deleted"):
        raise HTTPException(status_code=404, detail="Engagement not found")
    if eng["status"] == "Signed":
        raise HTTPException(status_code=409,
                            detail="Cannot delete a signed engagement letter. It is the binding mandate for this client.")

    try:
        db.table("engagements").update({
            "is_deleted": True, "updated_at": now,
        }).eq("id", engagement_id).eq("firm_id", firm_id).execute()
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _log_engagement_event(db, engagement_id, firm_id, "deleted",
                          current_user.get("auth_user_id"),
                          {"prior_status": eng.get("status")})
    try:
        log_event(firm_id, "engagement", engagement_id, "delete",
                  actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"),
                  old_data={"status": eng.get("status")},
                  new_data={"is_deleted": True})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="engagement.audit_delete", firm_id=firm_id, engagement_id=engagement_id)
    # Discarding a letter must not orphan the lead — revert it to an active stage.
    _revert_lead(eng.get("lead_id"), firm_id, current_user)
    return api_response(True, {"message": "Engagement deleted", "engagement_id": engagement_id})
