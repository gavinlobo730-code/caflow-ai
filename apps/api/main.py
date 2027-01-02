from typing import Any, cast
from core.brand import AI_NAME
from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from core.env import env_or_default
from core.exceptions import PermissionDeniedError, unhandled_failure

load_dotenv()

import os
import contextlib
import logging
import threading

_logger = logging.getLogger("caflow.main")
# basicConfig's own format, plus the request id on every line written while a request is in flight
# (ops-11: core/request_context.py says what is bound and what never may be).
from core.request_context import configure_logging, request_id_of, route_template, REQUEST_ID_HEADER
configure_logging(logging.INFO)

# Error reporting. What is sent, and why tracing is off, is decided in
# core.observability.init_error_reporting — it moved out of this file so a test can start
# it with a capturing transport and read what would have left the process (ops-10).
from core.observability import boot_notice, error_reporting_enabled, init_error_reporting, running_build

_SENTRY_DSN = os.environ.get("SENTRY_DSN")
init_error_reporting(
    _SENTRY_DSN,
    environment=env_or_default("ENVIRONMENT", "production"),
    traces_sample_rate=float(env_or_default("SENTRY_TRACES_SAMPLE_RATE", "0")),
)
_level, _sentence = boot_notice(_SENTRY_DSN, os.environ.get("APP_ENV"))
_logger.log(_level, _sentence)

# ── CORS origins — parse before router imports so value is fixed early ─────────
# The parse lives in core/urls.py (parse_origins / allowed_origins) so the boot
# report counts the list with the same code the middleware is built from.
from core.urls import allowed_origins

_ALLOWED_ORIGINS = allowed_origins()
_logger.info("CORS allowed origins: %s", _ALLOWED_ORIGINS)

from routers import clients, compliance, assistant, tasks, team
from routers import due_date_extensions  # POST-B-324: the central list of due-date extensions
from routers import bill_uploads  # POST-B-083: the batch bill upload and its review queue
from routers import accounting
from routers import currencies  # Multi-Currency Phase 1 (read-only currency master + policy)
from routers import firms  # the practice's own profile — the one door that writes it
from routers import fx_reports  # Multi-Currency Phase 5 (read-only FX reporting)
from routers import fx_revaluation  # AS 11 period-end revaluation (its own router: this one POSTS)
from routers import risks, ai_insights, notifications
from routers import gst, tds, income_tax
from routers import task_templates, task_extras, task_recurring
from routers import time_tracking, timesheets, workload, analytics, engagements, invoices
from routers import hub
from routers import reports  # unified transaction feed for /reports + /client-portal
from routers import intelligence
from routers import scheduler_status, audit, onboarding, reconciliation
from routers import scheduler_trigger  # ops-15 — the daily run, triggered from outside (shared token)
from routers import search
from routers import dsc  # H6: DSC (Digital Signature Certificate) backend
from routers import assignments
from routers import staff_teams
from routers import approvals
from routers import identity
from routers import security_policy  # the MFA policy, readable at aal1
from routers import ai_status  # is the AI answering? Partner status + one probe button (ai-06)
from routers import customers, vendors, sales_invoices, receipts, credit_notes, customer_statements, debit_notes
from routers import sales_debit_notes, purchase_credit_notes  # CGST §34(3) increase-side correction notes
from routers import hsn  # HSN/SAC smart lookup (search firm_hsn_library merged with firm history)
from routers import service_catalogue  # Product & Service master (Batch 6; goods+services)
from routers import inventory  # Stock register + per-item ledger (migration 188)
from routers import bills_of_materials  # What a finished good is made of (migration 812, POST-B-217)
from routers import production  # Goods made from their components (migration 813, POST-B-217)
from routers import firm_hsn_library  # Firm-owned, CA-curated HSN/SAC library (HSN/SAC redesign)
from routers import firm_hsn_rate_history  # Per-firm rate history, mechanism only (Decision D)
from routers import recurring_invoices
from routers import recurring_purchase_bills
from routers import tds_statement_file  # POST-B-132 — the file the government's utility imports
from routers import challan_statements  # POST-A-592 — tax paid with a statement of its own: property, rent, a large contract
from routers import tds_carried_in     # POST-B-139 — what a supplier was credited earlier in the year
from routers import itc_reversals     # POST-B-100, 101, 105 — ITC that rests on a supplier, and giving it back
from routers import advance_vouchers  # POST-A-770 — s.31(3)(d) receipt voucher, s.31(3)(e) refund voucher
from routers import rcm_documents  # PUR-19 — s.31(3)(f) self-invoice, s.31(3)(g) payment voucher
from routers import bills_of_entry  # PUR-18 — the customs assessment on an import of goods
from routers import client_gst_registrations  # GST-20 — a client may hold several GSTINs
from routers import ecommerce_operator  # GST-25 — GSTR-8, what a seller supplied through it
from routers import gstr4_annual  # GST-25 — GSTR-4 Annual, a composition dealer's inward supplies
from routers import gstr9c  # GST-25 — GSTR-9C, the audited-books reconciliation
from routers import opening_documents  # ACC-14 — the bill-wise breakup of an opening balance
from routers import client_invoice_look  # POST-B-207 — a client's own look for its own invoices
from routers import month_summary  # POST-B-181 — a client's month on one page
from routers import sales_cycle  # SALES-21 — quotation, proforma, order, Rule 55 challan
from routers import purchase_cycle  # PUR-25 — purchase order, goods receipt, three-way match
from routers import recurring_journals
from routers import narration_templates
from routers import compliance_ops
from routers import purchase_bills, purchase_payments, foreign_advances, note_currency, tax_heads, credits_held, document_intelligence_v1, llp_annual
from routers import gst_workspace, tds_workspace, mca_workspace, document_intelligence_v2
from routers import payroll, payroll_increment, payroll_lwf, payroll_employer_nps, payroll_pf_terms, payroll_portal_invites, payroll_claims, payroll_leave, payroll_pay_heads, payroll_pf_rate, payroll_voluntary_pf, fixed_assets, banking
from routers import salary_tds_certificates  # POST-B-147: the TRACES salary certificates, shown to employees in the portal
from routers import fixed_asset_movements
from routers import fixed_asset_shift_days
from routers import fixed_asset_gst_uses
from routers import gst_exempt_turnover
from routers import gst_variance_reviews
from routers import gstr1a
from routers import gstr5 as gstr5_router
from routers import isd as isd_router
from routers import gst_tds as gst_tds_router
from routers import fixed_asset_splits
from routers import fixed_asset_valuations
from routers import fixed_asset_verifications
from routers import cwip as cwip_router
from routers import chart_groups as chart_groups_router
from routers import consolidation as consolidation_router
from routers import cost_centres as cost_centres_router
from routers import supplier_treatment as supplier_treatment_router
from routers import returns_desk  # POST-B-328 — one return for every client, with where each stands
# 3b-2. Its own router rather than a seventh /api/accounting/reports entry:
# that prefix serves the AS-3 cash flow STATEMENT (migration 277), which is
# what happened, and this is a projection of what is expected to.
from routers import cash_flow_forecast
from routers import timeline
from routers import engagement_letters
# Phase 14 routers that existed but were never mounted (production-readiness fix)
from routers import einvoice, eway_bill, tally_migration, xbrl_engine, itr_workspace, form_26as
from routers import ais
from routers import income_tax_worksheets
# Phase 6 — Year End
from routers import year_end, year_end_checklist, year_end_adjustments
from routers import year_end_statements, year_end_notes, year_end_reviews
from routers import year_end_exports, year_end_gratuity
# Phase 7 — Unified Intelligence Layer
from routers.lifecycle import router as lifecycle_router
from routers.relationships import router as relationships_router
from routers.health import router as health_router
# Phase 10 — Workflow Automation Engine
from routers.workflow_builder import router as workflow_builder_router
# Phase 11 — AI Copilot Platform
from routers.ai_copilot_v2 import router as ai_copilot_v2_router
# Phase 13 — AI Memory & Intelligence
from routers.memory_intelligence import router as memory_intelligence_router
# Client Portal
from routers.portal import router as portal_router
from routers import portal_questions, questionnaires
from routers import portal_access, portal_self, portal_data, portal_employee, portal_employee_claims, portal_employee_leave
# Phase 4.6 — Online Payments (links + public gateway webhook)
from routers import payments
from routers import email_webhooks  # ops-21 — the email provider's signed bounce / complaint webhook

@contextlib.asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Start the slow boot work on a thread, so /health can answer at once.

    WHY THIS EXISTS — every Render deploy was failing

    The schema-drift check, the scheduler start, its health log and the
    catch-up sweep all used to run at MODULE IMPORT, which is before uvicorn
    binds a socket. Three of the four make a round trip to Postgres, and this
    service runs in Singapore while the database is in Mumbai, so that is three
    cross-region round trips before the process can say anything at all.

    Render gives a new deploy a fixed window to answer its health check and
    then declares it failed. Every deploy for weeks timed out that way —
    "Timed out after waiting for internal health check to return a successful
    response code" — on code that was fine, which a manual re-deploy of the
    SAME commit then proved by succeeding. The real damage was not the noise:
    a failed deploy leaves Render serving the PREVIOUS image while the
    migration job applies that commit's migrations anyway, so the database ran
    ahead of the code until somebody clicked Manual Deploy.

    A FastAPI lifespan startup does NOT help on its own — it completes before
    the server accepts connections, so it has exactly the import-time problem.
    The work has to move off the startup path entirely, onto a thread.

    THE TRADE-OFF WITH TASK #244, STATED PLAINLY

    #244 made a deploy carrying code that depends on an unapplied migration
    fail its OWN health check, so Render would not cut traffic to it. That
    protection is now delayed rather than removed: /health answers 200 while
    the check is outstanding, and flips to 503 the moment drift is found, at
    which point Render pulls the instance.

    So the exposure changes from "no deploy ever succeeds" to "a deploy with
    real drift serves traffic for about as long as one Mumbai round trip takes".
    That is the right side of the trade: the old behaviour was failing every
    good deploy to guard against a rare bad one, and a bad one is still caught
    seconds later. What must NOT happen is /health returning 503 while the
    check is merely outstanding — that reproduces the original bug exactly.
    """
    threading.Thread(target=_boot_background, name="boot", daemon=True).start()
    yield


# SECURITY-PRIVACY-26: /docs, /redoc and /openapi.json list every route this app
# mounts, so outside an explicitly development-like APP_ENV none of the three is
# served. core.security_config.docs_kwargs is the one place that decides; an unset
# APP_ENV keeps them OFF, which is how core/auth.py already reads it.
from core.security_config import docs_kwargs, api_docs_enabled

app = FastAPI(title=f"{AI_NAME} API", version="2.0.0", lifespan=_lifespan, **docs_kwargs())


def _failure_response(request: Request, exc: Exception) -> JSONResponse:
    """The body both catch-alls return.

    WHY THIS IS NOT ALWAYS "Internal server error"
        core.exceptions.document_failure_detail turns a database refusal into a
        sentence a CA can act on, and FIVE routers call it. Everywhere else the
        refusal fell through to here and became 500 "Internal server error",
        with the sentence naming what was wrong written to a log the CA cannot
        read. Walking a client with foreign suppliers through a year hit that
        on an engagement: a CHECK constraint refused the row, and the CA was
        told the server had a problem.

        Nothing about a refused CHECK is internal, and 500 says "this might
        work next time" about a request that never can.

    unhandled_failure speaks only where the exception carries a SQLSTATE it
    recognises and returns None otherwise — so a KeyError, a timeout or a bug
    still gets "Internal server error", which for those is the honest answer.
    The exception is logged either way: the CA gets a sentence, support still
    gets the traceback.
    """
    # The ROUTE, never the URL: `request.url` carries the raw path and the query string, and a token can be in
    # either (ops-11). The request id is on the line through the record factory.
    _logger.exception("Unhandled exception for %s %s", request.method, route_template(request.scope))
    spoken = None
    try:
        spoken = unhandled_failure(exc)
    except Exception:                                        # noqa: BLE001
        # This runs while reporting a failure and must never become a second
        # one. Losing the better wording is survivable; losing the response
        # is not.
        _logger.exception("unhandled_failure raised while classifying")
    status, message = spoken if spoken else (500, "Internal server error")
    # A server-side failure carries the request's id in its sentence, so a CA who reads the screen out can be
    # traced to one request (ops-11). The envelope keeps exactly {success, data, error}: the id rides IN the
    # error text and in the X-Request-ID header, never as a fourth key. A 4xx the database spoke for (a refused
    # CHECK) is the CA's to fix and does not need a reference.
    request_id = request_id_of(request.scope)
    headers = {}
    if request_id:
        headers[REQUEST_ID_HEADER] = request_id
        if status >= 500:
            message = f"{message} (reference {request_id})"
    return JSONResponse(
        status_code=status,
        content={"success": False, "data": None, "error": message},
        headers=headers,
    )


# Middleware ordering (Starlette applies the LAST-added as the OUTERMOST):
#   _carry_user_token  ->  SecurityHeadersMiddleware  ->  CORSMiddleware  ->  RequestContextMiddleware
#                      ->  BodySizeLimitMiddleware  ->  _errors_with_cors  ->  routes
# _errors_with_cors is INNERMOST, so any unhandled exception it converts to a
# JSONResponse travels back OUT through CORSMiddleware and carries the CORS
# headers. This matters because FastAPI's built-in catch-all `Exception` handler
# runs in Starlette's ServerErrorMiddleware, which sits OUTSIDE CORS — a raw 500
# there reaches the browser with no Access-Control-Allow-Origin header and shows
# up as an opaque "Failed to fetch" instead of a readable error.
@app.middleware("http")
async def _errors_with_cors(request: Request, call_next):
    try:
        return await call_next(request)
    except Exception as exc:                                 # noqa: BLE001
        return _failure_response(request, exc)


# SECURITY-PRIVACY-20: a request body over 32 MB is refused from its
# Content-Length before the multipart parser spools it to disk (middleware/
# body_limit.py). It is added HERE — after _errors_with_cors, before CORS — so it
# sits INSIDE CORSMiddleware: a 413 from outside it would carry no
# Access-Control-Allow-Origin header and reach the browser as an opaque "Failed to
# fetch", the exact failure the paragraph above describes for unhandled errors.
from middleware.body_limit import BodySizeLimitMiddleware
app.add_middleware(BodySizeLimitMiddleware)

# ops-11: an id on every request (header, log line, Sentry tag, the 5xx body) and one JSON line per request.
# Added AFTER the body limit so it is OUTSIDE it — a 413 gets an id and a line too — and BEFORE CORS so it is
# INSIDE it, for the reason the body limit gives above: a response from outside CORS reaches the browser with
# no Access-Control-Allow-Origin. Pure ASGI (middleware/request_context.py says why).
from middleware.request_context import RequestContextMiddleware
app.add_middleware(RequestContextMiddleware)


# `expose_headers` is NOT cosmetic. A browser lets script read only the seven
# CORS-safelisted response headers unless the server names the others here, and
# the web app is on Cloudflare Pages while this API is on Render — every request
# is cross-origin. So `Content-Disposition` was invisible to `lib/api`'s
# downloadFile across all twelve download endpoints: it reads the header for the
# filename, never found it, and silently used its own fallback. That is why a
# downloaded payslip arrived named for the month rather than the person.
# `X-Payslip-Problems` is the bulk-payslip zip saying which employees it could
# not render; unreadable, it would be the same as not sending it.
app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Payslip-Problems", "X-Export-Problems", REQUEST_ID_HEADER],
)

# security_privacy-05: nosniff on every response, `Cache-Control: no-store` on JSON, and HSTS where the
# request was secure and the deployment says production — each only if the route did not set it (see
# middleware/security_headers.py). Added AFTER CORS so it is OUTSIDE it: unlike the two layers above it
# generates no response of its own, so it has no CORS header to lose, and outside is what lets it cover the
# preflight answers CORSMiddleware itself produces. Pure ASGI, for the same reason as the other two.
from middleware.security_headers import SecurityHeadersMiddleware
app.add_middleware(SecurityHeadersMiddleware)


@app.middleware("http")
async def _carry_user_token(request: Request, call_next):
    """M6 JWT cutover: stash the caller's bearer token for the request so the
    request-scoped Supabase client (get_supabase) can run as the end user when
    USE_USER_JWT is enabled. No-op when the header is absent (background jobs)."""
    from core.supabase_client import set_request_token, reset_request_token
    from core import request_actor
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    token = auth[7:].strip() if auth and auth[:7].lower() == "bearer " else None
    handle = set_request_token(token)
    actor_handle = request_actor.begin()
    try:
        return await call_next(request)
    finally:
        request_actor.end(actor_handle)
        reset_request_token(handle)


@app.exception_handler(PermissionDeniedError)
async def permission_denied_handler(request: Request, exc: PermissionDeniedError):
    return JSONResponse(
        status_code=403,
        content={"success": False, "data": None, "error": str(exc)},
    )


# A YEAR WHOSE RATES ARE NOT HELD HAS NO FIGURE (POST-A-998), and every route that reaches one says so in the registry's own sentence.
from domain.income_tax.statutory_rates import YearNotHeld


@app.exception_handler(YearNotHeld)
async def year_not_held_handler(request: Request, exc: YearNotHeld):
    return JSONResponse(status_code=422, content={"success": False, "data": None, "error": str(exc), "detail": str(exc)})


# ops-30: a public route's 429 in the house envelope, with Retry-After (middleware/public_rate_limit.py).
# `TooManyRequests` is an HTTPException, so this one is looked up first by its own class and every other
# HTTPException keeps FastAPI's default answer.
from middleware.public_rate_limit import TooManyRequests, too_many_requests_handler
app.add_exception_handler(TooManyRequests, cast(Any, too_many_requests_handler))


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    # Catch-all: ensures unhandled 500s are returned as JSONResponse so they
    # travel back through CORSMiddleware and carry the CORS header.
    return _failure_response(request, exc)

# Amendment v1.1 Batch 2.1 — Guardrail G1 (by-id): client-scoped routers reject
# non-Partner access to the internal practice client (client_id in path/query).
# Applied at include time (the only reliable mechanism — router.dependencies
# post-hoc does not apply to already-decorated routes). Portal is excluded
# (separate auth audience); firm-level routers are excluded (no client_id surface).
from services.internal_client_service import require_client_access
_CLIENT_GUARD = [Depends(require_client_access)]

# M6 MFA enforcement: sensitive firm-administration routers require an aal2
# (MFA-satisfied) token for MFA-required roles when REQUIRE_MFA is enabled.
# No-op pass-through while the flag is off, so it ships dark.
from core.auth import mfa_guard
_MFA_GUARD = [Depends(mfa_guard)]
# POST-B-013 (the owner's decision of 29-11-2026): every staff router that can reach a client's data carries the
# authenticator guard as well as the client guard, and MFA_REQUIRED_ROLES covers all four staff roles, so the books,
# the bank, GST, TDS, income tax, payroll, the documents and the client records answer an aal1 session with the one
# refusal the browser turns into "Set up your authenticator app". Only what must answer BEFORE a person has an
# authenticator stays off it, each named in tests/test_every_staff_route_asks_for_the_authenticator.py with its reason:
# the policy question the enrol screen asks, the lost-authenticator request and its cancel, the new firm's chart seeding
# and the adding of a code to the firm's own HSN list, which the new-firm wizard does before its last step sends the owner
# to enrol (the HSN router and the three mixed routers, approvals, onboarding and payments, carry the guard route by route).
_STAFF = _CLIENT_GUARD + _MFA_GUARD

app.include_router(clients.router, dependencies=_STAFF)
app.include_router(compliance.router, dependencies=_STAFF)
# POST-B-324: the central list of due-date extensions, read by every firm (no client in it; written on the platform pages).
app.include_router(due_date_extensions.router, dependencies=_MFA_GUARD)
from routers import client_documents  # POST-A-010, POST-B-303 — every document the practice keeps for a client, on each screen that shows one
app.include_router(client_documents.router, dependencies=_STAFF)
from routers import income_tax_notices  # POST-B-123 — the income-tax notices screen's list, its new notice, its status and its delete
app.include_router(income_tax_notices.router, dependencies=_STAFF)
from routers import employee_papers  # POST-A-736 — an employee's own papers, the payroll tier's alone
app.include_router(employee_papers.router, dependencies=_STAFF)
from routers import kept_documents  # POST-A-736 — the papers kept behind a quotation, a receipt, a supplier, an asset, a challan, a task
app.include_router(kept_documents.router, dependencies=_STAFF)
from routers import it_notice_attachments  # POST-A-010 — a tax notice's own document and the reply to it
app.include_router(it_notice_attachments.router, dependencies=_STAFF)
# ⚠️ GUARDED FROM 25-09-2026, AND THE ORDER MATTERED. `routers/assistant`
# was a pure Groq passthrough that loaded no client data, and its own
# model recorded why it must not grow a `client_id` before this line
# changed: "this router carries NO mount-level client guard, so a dead
# client_id is a trap — the moment someone wires it up to real client
# context, there is nothing enforcing assignment scope. If the assistant
# ever becomes client-aware, add _CLIENT_GUARD to its include_router
# FIRST." Phase 3a-7 made it client-aware; this is that FIRST.
# `require_client_access` inspects a JSON POST body as well as the path
# and query (the Module 9.0 hardening), which is where this endpoint's
# client_id lives.
app.include_router(assistant.router, dependencies=_STAFF)
app.include_router(tasks.router, dependencies=_STAFF)
# The legacy Phase-2 workflows router was DELETED in R2.7 (audit F11): its
# GET /{workflow_id} catch-all shadowed every single-segment GET on the
# /api/workflows prefix (/templates, /instances, /approvals, /schedules,
# /analytics, /failures, /executions all 404'd), and all three of its
# endpoints returned hardcoded, never-persisted data with zero frontend
# callers. The real engine is workflow_builder_router (registered below).
# POST-B-322: a firm's automatic reminders to clients about documents it asked for, off until the firm switches them on.
from routers import client_reminders  # noqa: E402
app.include_router(client_reminders.router, dependencies=_STAFF)
app.include_router(team.router, dependencies=_MFA_GUARD)
app.include_router(accounting.router, dependencies=_STAFF)
# Multi-Currency Phase 1 — read-only currency master + policy resolution. The
# guard is a no-op for the global master list (no client_id) and enforces
# client-assignment scope for the /policy route (which carries client_id).
app.include_router(currencies.router, dependencies=_STAFF)
# The practice's OWN profile. Firm administration, so it carries the MFA
# guard alongside identity and assignments; no client_id ever reaches it, so
# the client guard would be a no-op and is left off. Until 17-09-2026 both
# screens that edit this wrote public.firms straight over PostgREST, where
# neither rbac() nor the GSTIN check digit ran — see routers/firms.py.
app.include_router(firms.router, dependencies=_MFA_GUARD)
app.include_router(fx_reports.router, dependencies=_STAFF)
app.include_router(fx_revaluation.router, dependencies=_STAFF)
app.include_router(risks.router, dependencies=_STAFF)
app.include_router(ai_insights.router, dependencies=_STAFF)
app.include_router(notifications.router, dependencies=_MFA_GUARD)
app.include_router(gst.router, dependencies=_STAFF)
app.include_router(tds.router, dependencies=_STAFF)
app.include_router(income_tax.router, dependencies=_STAFF)
# The house-property and salary working papers (TDS-INCOME-TAX-14, -15). Every
# route names its client in the query or the body, so the mount guard fires.
app.include_router(income_tax_worksheets.router, dependencies=_STAFF)
app.include_router(task_templates.router, dependencies=_STAFF)
app.include_router(task_extras.router, dependencies=_MFA_GUARD)
app.include_router(task_recurring.router, dependencies=_STAFF)
app.include_router(time_tracking.router, dependencies=_STAFF)
app.include_router(timesheets.router, dependencies=_STAFF)
app.include_router(workload.router, dependencies=_MFA_GUARD)
app.include_router(analytics.router, dependencies=_STAFF)
app.include_router(reports.router, dependencies=_STAFF)
app.include_router(engagements.router, dependencies=_STAFF)
app.include_router(hub.router, dependencies=_STAFF)
app.include_router(engagement_letters.router, dependencies=_STAFF)
app.include_router(invoices.router, dependencies=_STAFF)
app.include_router(intelligence.router, dependencies=_STAFF)
app.include_router(scheduler_status.router, dependencies=_MFA_GUARD)
# ops-15. Authenticated by a shared token in X-Scheduler-Token, not by a person: its caller is an
# external scheduler. No client_id, no MFA (there is no user); see routers/scheduler_trigger.py.
app.include_router(scheduler_trigger.router)
app.include_router(audit.router, dependencies=_MFA_GUARD)
# task #244: "Verify Books" — Partner-only, no _CLIENT_GUARD (client_id lives
# in the request body/query per endpoint, not a uniform path param — each
# handler calls assert_client_access itself, same posture as audit.router above).
app.include_router(reconciliation.router, dependencies=_MFA_GUARD)
app.include_router(onboarding.router)
# POST-A-538: "Where is…?", which screen answers a person's question. It replaced the guided tips (POST-A-531), whose routes
# are gone with them. It names no client and reads nothing of the firm's, so NO _CLIENT_GUARD.
from routers import guide  # noqa: E402
app.include_router(guide.router, dependencies=_MFA_GUARD)
app.include_router(search.router, dependencies=_MFA_GUARD)  # M2: authorization-scoped global search
# H6: DSC tracker — firm-level settings resource (no client_id surface), so NO _CLIENT_GUARD
app.include_router(dsc.router, dependencies=_MFA_GUARD)
app.include_router(assignments.router, dependencies=_MFA_GUARD)  # M3: client-assignment administration
app.include_router(staff_teams.router, dependencies=_MFA_GUARD)  # POST-B-043: teams, their clients and what a lead may give
app.include_router(approvals.router)  # M4: governance approval workflows; the guard is per route, because the lost-authenticator request and its cancel must answer at aal1 (POST-A-006)
app.include_router(identity.router, dependencies=_MFA_GUARD)  # M6: identity administration (audited, server-side)
app.include_router(identity.invite_router)  # accept-invite only: the invitee has no users row for mfa_guard to find
# NOT behind _MFA_GUARD: it tells an aal1 Partner or Manager to enrol, so
# guarding it would answer only the people who have already done so.
app.include_router(security_policy.router)
# Firm-level (no client_id surface) and carrying `mfa_guard` route by route: it reports what
# the deployment is configured with and spends the firm's AI quota. See routers/ai_status.py.
app.include_router(ai_status.router)
# Phase 14 — Tax/XBRL/integrations routers (previously written but never mounted;
# their frontend pages were dead 404s until now). All client-scoped → guarded.
app.include_router(itr_workspace.router, dependencies=_STAFF)
app.include_router(xbrl_engine.router, dependencies=_STAFF)
app.include_router(form_26as.router, dependencies=_STAFF)
# AIS (IT Act s.285BB). Row-addressed routes carry no client_id, so the mount
# guard cannot fire on them and each scopes explicitly; see routers/ais.py.
app.include_router(ais.router, dependencies=_STAFF)
app.include_router(einvoice.router, dependencies=_STAFF)
app.include_router(eway_bill.router, dependencies=_STAFF)
app.include_router(tally_migration.router, dependencies=_STAFF)
app.include_router(customers.router, dependencies=_STAFF)
app.include_router(vendors.router, dependencies=_STAFF)
app.include_router(sales_invoices.router, dependencies=_STAFF)
app.include_router(hsn.router, dependencies=_STAFF)
app.include_router(service_catalogue.router, dependencies=_STAFF)
app.include_router(inventory.router, dependencies=_STAFF)
app.include_router(bills_of_materials.router, dependencies=_STAFF)
app.include_router(production.router, dependencies=_STAFF)
app.include_router(firm_hsn_library.router, dependencies=_CLIENT_GUARD)  # POST-B-013: the authenticator per route, the wizard's add left open
app.include_router(firm_hsn_rate_history.router, dependencies=_STAFF)
app.include_router(receipts.router, dependencies=_STAFF)
app.include_router(credit_notes.router, dependencies=_STAFF)
app.include_router(debit_notes.router, dependencies=_STAFF)
app.include_router(sales_debit_notes.router, dependencies=_STAFF)
app.include_router(purchase_credit_notes.router, dependencies=_STAFF)
app.include_router(customer_statements.router, dependencies=_STAFF)
app.include_router(recurring_invoices.router, dependencies=_STAFF)
app.include_router(recurring_purchase_bills.router, dependencies=_STAFF)
app.include_router(rcm_documents.router, dependencies=_STAFF)
app.include_router(advance_vouchers.router, dependencies=_STAFF)
app.include_router(itc_reversals.router, dependencies=_STAFF)
app.include_router(tds_statement_file.router, dependencies=_STAFF)
app.include_router(challan_statements.router, dependencies=_STAFF)
app.include_router(tds_carried_in.router, dependencies=_STAFF)
app.include_router(bills_of_entry.router, dependencies=_STAFF)
app.include_router(client_gst_registrations.router, dependencies=_STAFF)
app.include_router(ecommerce_operator.router, dependencies=_STAFF)
app.include_router(gstr4_annual.router, dependencies=_STAFF)
app.include_router(gstr9c.router, dependencies=_STAFF)
app.include_router(opening_documents.router, dependencies=_STAFF)
app.include_router(sales_cycle.router, dependencies=_STAFF)
app.include_router(client_invoice_look.router, dependencies=_STAFF)
app.include_router(month_summary.router, dependencies=_STAFF)
app.include_router(purchase_cycle.router, dependencies=_STAFF)
app.include_router(recurring_journals.router, dependencies=_STAFF)
app.include_router(narration_templates.router, dependencies=_STAFF)
app.include_router(compliance_ops.router, dependencies=_STAFF)
# The batch bill upload (POST-B-083), mounted BEFORE purchase_bills so /api/purchase-bills/uploads is not read as a bill id.
app.include_router(bill_uploads.router, dependencies=_STAFF)
app.include_router(purchase_bills.router, dependencies=_STAFF)
app.include_router(purchase_payments.router, dependencies=_STAFF)
app.include_router(foreign_advances.router, dependencies=_STAFF)
app.include_router(note_currency.router, dependencies=_STAFF)
app.include_router(tax_heads.router, dependencies=_STAFF)
app.include_router(credits_held.router, dependencies=_STAFF)
app.include_router(llp_annual.router, dependencies=_STAFF)
app.include_router(document_intelligence_v1.router, dependencies=_STAFF)
app.include_router(gst_workspace.router, dependencies=_STAFF)
# Filing-demo walk-throughs (services/filing_demo/) — read-only, portal-
# faithful, cannot transmit. Same client guard as every client-scoped router.
from routers import filing_demo as filing_demo_router  # noqa: E402
app.include_router(filing_demo_router.router, dependencies=_STAFF)
app.include_router(tds_workspace.router, dependencies=_STAFF)
app.include_router(mca_workspace.router, dependencies=_STAFF)
app.include_router(document_intelligence_v2.router, dependencies=_STAFF)
# Payroll carries BOTH guards. It is the highest-exposure personal data in the
# product — employee PAN, Aadhaar-linked UAN, ESIC number, date of birth, bank
# account, salary and Form 12BB family data — and DPDP Rule 6 names multi-factor
# authentication as a specific obligation from 13-05-2027. The other four MFA
# routers are firm ADMINISTRATION; this is the first one that guards the DATA.
#
# It was also why MFA_REQUIRED_ROLES grew from Partner to Partner,Manager:
# payroll RBAC is Manager+ (core/permissions.py), so a guarded router and a role
# list that leaves out its readers is enforced-looking and not enforced. The
# same reasoning made it all four staff roles when every client-data router took
# the guard (POST-B-013, `_STAFF` above).
app.include_router(payroll.router, dependencies=_STAFF)
app.include_router(payroll_voluntary_pf.router, dependencies=_STAFF)
app.include_router(payroll_employer_nps.router, dependencies=_STAFF)
app.include_router(payroll_pf_terms.router, dependencies=_STAFF)
app.include_router(payroll_portal_invites.router, dependencies=_STAFF)
app.include_router(payroll_increment.router, dependencies=_STAFF)
app.include_router(payroll_pf_rate.router, dependencies=_STAFF)
app.include_router(payroll_lwf.router, dependencies=_STAFF)
app.include_router(payroll_pay_heads.router, dependencies=_STAFF)
app.include_router(payroll_leave.router, dependencies=_STAFF)
app.include_router(payroll_claims.router, dependencies=_STAFF)
# The TRACES salary certificates (POST-B-147): payroll data, so the same client scope and two-factor guard as payroll.
app.include_router(salary_tds_certificates.router, dependencies=_STAFF)
app.include_router(fixed_assets.router, dependencies=_STAFF)
app.include_router(fixed_asset_movements.router, dependencies=_STAFF)
app.include_router(fixed_asset_shift_days.router, dependencies=_STAFF)
app.include_router(fixed_asset_gst_uses.router, dependencies=_STAFF)
app.include_router(gst_exempt_turnover.router, dependencies=_STAFF)
app.include_router(gst_variance_reviews.router, dependencies=_STAFF)
app.include_router(gstr1a.router, dependencies=_STAFF)
app.include_router(gstr5_router.router, dependencies=_STAFF)
app.include_router(isd_router.router, dependencies=_STAFF)
app.include_router(gst_tds_router.router, dependencies=_STAFF)
app.include_router(fixed_asset_splits.router, dependencies=_STAFF)
app.include_router(fixed_asset_valuations.router, dependencies=_STAFF)
app.include_router(fixed_asset_verifications.router, dependencies=_STAFF)
# Capital work-in-progress (FA-11a). Its own router BECAUSE it is not a fixed
# asset: no depreciation, and its own Schedule III line and two schedules.
app.include_router(cwip_router.router, dependencies=_STAFF)
app.include_router(chart_groups_router.router, dependencies=_STAFF)
app.include_router(consolidation_router.router, dependencies=_STAFF)
app.include_router(cost_centres_router.router, dependencies=_STAFF)
app.include_router(supplier_treatment_router.router, dependencies=_STAFF)
app.include_router(returns_desk.router, dependencies=_STAFF)
app.include_router(cash_flow_forecast.router, dependencies=_STAFF)
app.include_router(banking.router, dependencies=_STAFF)
app.include_router(timeline.router, dependencies=_STAFF)
# Phase 6 — Year End routers (client-scoped reads guarded by G1)
app.include_router(year_end.router, prefix="/api", dependencies=_STAFF)
app.include_router(year_end_gratuity.router, prefix="/api", dependencies=_MFA_GUARD)
app.include_router(year_end_checklist.router, prefix="/api", dependencies=_MFA_GUARD)
app.include_router(year_end_adjustments.router, prefix="/api", dependencies=_MFA_GUARD)
app.include_router(year_end_statements.router, prefix="/api", dependencies=_MFA_GUARD)
app.include_router(year_end_notes.router, prefix="/api", dependencies=_MFA_GUARD)
app.include_router(year_end_reviews.router, prefix="/api", dependencies=_MFA_GUARD)
app.include_router(year_end_exports.router, prefix="/api", dependencies=_STAFF)
# Phase 7 — Unified Intelligence Layer
app.include_router(lifecycle_router, dependencies=_MFA_GUARD)
app.include_router(relationships_router, dependencies=_STAFF)
app.include_router(health_router, dependencies=_STAFF)
# Phase 10 — Workflow Automation Engine
app.include_router(workflow_builder_router, dependencies=_MFA_GUARD)
# Phase 11 — AI Copilot Platform
app.include_router(ai_copilot_v2_router, dependencies=_STAFF)
# Phase 13 — AI Memory & Intelligence
app.include_router(memory_intelligence_router, dependencies=_STAFF)
# Client Portal
app.include_router(portal_router, dependencies=_MFA_GUARD)
# Phase 4.5.1 — portal foundation. Like portal_router, these use a separate auth
# audience (CA rbac for invites; get_current_portal_client for the client surface)
# and are intentionally NOT behind the staff _CLIENT_GUARD.
app.include_router(portal_access.router, dependencies=_MFA_GUARD)
app.include_router(portal_self.router)
# Phase 4.5.2 — client-facing portal data surfaces (invoices, canonical dues,
# statements, reminders, compliance). Client-authenticated; NOT behind _CLIENT_GUARD.
app.include_router(portal_data.router)
# POST-A-207 — the questions a practice sends: the client answers on their portal sign-in; staff send and read them under the staff guards.
app.include_router(portal_questions.router)
app.include_router(questionnaires.router, dependencies=_STAFF)
# The employee-facing API (PAY-26). Read-only and self-scoped — its principal
# is middleware.portal_auth.get_current_portal_employee, not rbac().
app.include_router(portal_employee.router)
app.include_router(portal_employee_leave.router)
app.include_router(portal_employee_claims.router)
# Phase 4.6 — Online Payments. Staff endpoints carry their own accounting rbac;
# the gateway webhook is public (signature-verified). NOT behind _CLIENT_GUARD.
app.include_router(payments.router)
# ops-21. Public like the payment webhook (the caller is the email provider) and protected the
# same way: its signature. Unsigned requests write nothing. NOT behind _CLIENT_GUARD.
app.include_router(email_webhooks.router)
# Public engagement-letter signing — a prospect reviews and e-signs via a
# tokenized link (no login; the unguessable sign_token is the credential).
# Intentionally public, like the hosted payment link. NOT behind _CLIENT_GUARD.
from routers import engagement_sign_public
app.include_router(engagement_sign_public.router)
# Public proposal acceptance (POST-A-201): like the letter signing page, no staff guard; the token is the credential.
from routers import proposal_public
app.include_router(proposal_public.router)
# A client accepts a stored document from a link (POST-A-202): the public routes have no staff guard (the token is the credential);
# the staff routes are mounted with the staff guard like every other.
from routers import document_acceptance
app.include_router(document_acceptance.public_router)
app.include_router(document_acceptance.router, dependencies=_STAFF)
# Demo requests from the marketing site. Public for the same reason the two
# above are: the sender has no account, which is the point. It reads nothing,
# writes no row and takes no firm_id — a honeypot, a rate limit and Pydantic's
# length caps stand in for the auth it cannot have. NOT behind _CLIENT_GUARD.
from routers import demo_request
app.include_router(demo_request.router)
# Sign-up links (POST-A-485, 497). Public like the two above: the person has no account yet. The form's request is limited per network
# address (`signup`) and per mailed address (the row's counters); the page the link opens is limited as the staff invitation's is
# (`invite`). The secret is read from a POST body, never a path. NOT behind _CLIENT_GUARD.
from routers import signup as signup_links
app.include_router(signup_links.router)
# Amendment v1.1 — Practice (firm-as-internal-client), Partner-only
from routers.practice import router as practice_router
app.include_router(practice_router, dependencies=_MFA_GUARD)
# Amendment v1.1 Batch 3 — Billing / Revenue Operations, Partner-only
from routers.billing import router as billing_router
app.include_router(billing_router, dependencies=_MFA_GUARD)

# Platform Admin (Super Admin) — ABOVE firms, separate from firm RBAC. Its own
# allowlist-based auth (require_platform_admin); no firm guard applies.
from routers.platform import router as platform_router
app.include_router(platform_router)
from routers import platform_rate_list  # POST-B-107: the GST rate list, checked row by row on the administration site
app.include_router(platform_rate_list.router)
# Amendment v1.1 Batch 6 — Knowledge Base + Client Instructions. The client-scoped
# endpoints (/api/clients/{client_id}/...) are gated by require_client_access (G1);
# firm /api/knowledge endpoints carry no client_id so the guard is a no-op there.
from routers.knowledge import router as knowledge_router
app.include_router(knowledge_router, dependencies=_STAFF)

# Firm Branding & Document Customization — firm-level settings (no client_id surface).
# MFA guard applied: branding mutations are irreversible and firm-wide.
from routers.branding import router as branding_router
app.include_router(branding_router, dependencies=_MFA_GUARD)

# Sharing a statement to a client's portal is a privileged write: the browser
# used to upload to storage and insert the row itself, so rbac() ran on neither.
from routers.shared_reports import router as shared_reports_router
app.include_router(shared_reports_router, dependencies=_MFA_GUARD)

# accounting-16 — the live reports as a server-made PDF / spreadsheet. Its own router:
# it returns a FILE, not the {success, data, error} envelope /api/accounting
# returns, and it calls the same report functions that router's screens do.
from routers.report_exports import router as report_exports_router
app.include_router(report_exports_router, dependencies=_STAFF)
# POST-A-205: one client's books as a ZIP of CSV files. firm:admin (the Partner's alone), the client scope and the same two-factor guard as payroll.
from routers.data_export import router as data_export_router
app.include_router(data_export_router, dependencies=_STAFF)

# accounting-22 — interest on an overdue customer balance: a figure and a PREPARED
# draft, never posted or invoiced on its own. `client_id` is required on every
# route, so the mount guard sees it.
from routers.late_interest import router as late_interest_router
app.include_router(late_interest_router, dependencies=_STAFF)

# accounting-21 — the post-dated cheque register. A MEMORANDUM that posts nothing until
# a due cheque is converted, and then only through the receipt / vendor-payment
# engines. `client_id` is required on every route.
from routers.post_dated_cheques import router as post_dated_cheques_router
app.include_router(post_dated_cheques_router, dependencies=_STAFF)

# accounting-20 — price lists and a default list per customer. A PRE-FILL source for an
# invoice line's rate: it changes no tax and posts nothing, and the invoice keeps
# whatever rate it was given. `client_id` is required on every route.
from routers.price_lists import router as price_lists_router
app.include_router(price_lists_router, dependencies=_STAFF)

# gst-06 — the electronic credit ledger's opening balance, keyed from the portal. An
# INPUT to the GSTR-3B set-off (domain/gst/credit_ledger): it posts and files nothing.
# `client_id` is required on every route, so the mount guard sees it.
from routers.gst_credit_ledger import router as gst_credit_ledger_router
app.include_router(gst_credit_ledger_router, dependencies=_STAFF)
from routers.gst_portal_statements import router as gst_portal_statements_router
app.include_router(gst_portal_statements_router, dependencies=_STAFF)
from routers.gst_refunds import router as gst_refunds_router
app.include_router(gst_refunds_router, dependencies=_STAFF)
from routers.gst_iff import router as gst_iff_router
app.include_router(gst_iff_router, dependencies=_STAFF)

# PRE-B-002 — a scheduled report the daily run PREPARED is listed, opened, sent when a person presses Send, or put aside. Nothing in it
# runs by itself; each route that names a run asks whether the caller reaches the run's client.
from routers.scheduled_reports import router as scheduled_reports_router
app.include_router(scheduled_reports_router, dependencies=_STAFF)
# POST-B-014 — the Tax Audit tracker, the Loans and Fixed Deposits screen and the Section 80 planner read and write through these
from routers import tax_audits, loans_and_deposits, tax_planning
app.include_router(tax_audits.router, dependencies=_STAFF)
app.include_router(loans_and_deposits.router, dependencies=_STAFF)
from routers import loan_schedules

app.include_router(loan_schedules.router, dependencies=_STAFF)
app.include_router(tax_planning.router, dependencies=_STAFF)
# The data-protection registers and the record of processing (POST-B-009, migration 800).
from routers import data_protection
app.include_router(data_protection.router, dependencies=_STAFF)


# Beta hardening (Phase F) — validate configuration at boot so missing env vars are
# visible immediately in the logs rather than surfacing as opaque runtime errors.
try:
    from core.config_validation import validate_config
    validate_config()
except Exception:
    _logger.exception("config validation failed")

# Everything below runs on the boot thread started by _lifespan, NOT at import.
# Read that docstring before moving any of it back: three of these four make a
# cross-region round trip to Postgres, and doing them before uvicorn binds is
# what was failing every Render deploy.
#
# task #244 — schema-drift guard: flips /health to 503 if a migration the
# deployed code depends on was never applied to this database. Starts as
# "not yet checked", which /health must treat as healthy rather than as drift.
# See core/schema_guard.py's module docstring for the incident this closes.
_SCHEMA_DRIFT: dict = {"checked": False, "missing": []}

# Phase 10B — Workflow Scheduler (daily jobs + workflow schedule runner)
from jobs.scheduler import start_scheduler, log_scheduler_startup_health


def _apply_schema_drift(result: dict) -> None:
    """The one setter of the verdict /health reads, for the re-check thread.

    A module-level function (not a closure over `_boot_background`) so a test can
    watch the verdict change the way a request would see it.
    """
    global _SCHEMA_DRIFT
    _SCHEMA_DRIFT = result
    # A deploy that booted before its migration landed has not asked the database whether the acting header arrives (the probe is a
    # function migration 547 creates). The moment the verdict turns healthy is when it can be asked.
    _probe_audit_actor()


def _probe_audit_actor() -> None:
    """POST-A-339: ask the database whether the header the API labels its privileged statements with reaches it (migration 547's
    probe), so /health can SAY so. Only when the schema is in order, because the probe is a function that migration creates, and not
    again once the answer is `carried`. Never raises: a probe that cannot run is a word on /health, not a failed boot."""
    try:
        if not (_SCHEMA_DRIFT.get("checked") and not _SCHEMA_DRIFT.get("missing")):
            return
        from core import audit_actor_probe
        if audit_actor_probe.words() != "carried":
            audit_actor_probe.run()
    except Exception:
        _logger.exception("audit actor probe failed to run")


def _watch_schema_drift(initial: dict) -> None:
    """ops-19: keep asking while the verdict is "drifted" or "not yet checked".

    Before this the check ran once at boot, so a deploy that booted in the minutes
    before its migration landed answered 503 until the next restart. See
    core/schema_guard.start_drift_watch for what the watcher will and will not do
    (it only ever moves the verdict TOWARDS healthy). Non-fatal like every step.
    """
    try:
        from core.schema_guard import start_drift_watch
        start_drift_watch(initial, _apply_schema_drift)
    except Exception:
        _logger.exception("schema drift watch failed to start")


def _boot_background() -> None:
    """The slow half of startup. Every step is non-fatal and logs its own failure.

    Ordered deliberately: the schema check first, because it is the one that can
    say "do not serve traffic", and the scheduler last, because a job firing
    against a drifted schema is the thing #244 exists to prevent.
    """
    global _SCHEMA_DRIFT
    # POST-A-661: the route table first, so the first request a person sends after a deploy or a wake-up does not spend four
    # seconds building it. On this thread, which uvicorn does not wait for: /health still answers at once.
    try:
        from core.route_warmup import warm_route_table
        warm_route_table(app)
    except Exception:
        _logger.exception("the route table could not be built ahead of the first request")
    try:
        from core.schema_guard import run_startup_check
        _SCHEMA_DRIFT = run_startup_check()
    except Exception:
        _logger.exception("schema drift check failed")
        # Left as not-checked: an exception is not evidence of drift, and
        # reporting one as drift would fail every deploy on a transient DB
        # hiccup — which is the failure mode this whole change exists to end.
        _SCHEMA_DRIFT = {"checked": False, "missing": []}

    # Straight after the first verdict and before the scheduler: it starts a
    # daemon thread and returns, so it delays nothing, and it starts nothing at
    # all when the first check found the schema in order.
    _watch_schema_drift(_SCHEMA_DRIFT)

    # POST-A-339: the audit-header probe, now (and again by the watcher if the schema only turns healthy later).
    _probe_audit_actor()

    # POST-A-701: a permanent delete an administrator confirmed waits thirty minutes on a timer in this process; after a restart the
    # timer is set again for each one still scheduled, so a confirmed delete neither runs early nor is left waiting on a dead timer.
    try:
        from routers.platform import resume_scheduled_deletes
        resume_scheduled_deletes()
    except Exception:
        _logger.exception("the scheduled permanent deletes could not be set going again")

    # POST-A-653: the due-date extensions the repository holds, read from their notifications, are written to the list the
    # calendar reads and applied, so a deploy that adds one moves the obligations it covers. Before the scheduler, whose jobs
    # read the calendar. Non-fatal: the list as it stood stays in force.
    try:
        from core.ist_clock import ist_now as _ist_now
        from services.due_date_extension_service import sync_from_repository
        sync_from_repository(_ist_now().isoformat())
    except Exception:
        _logger.exception("due-date extensions could not be synced from the repository")

    try:
        start_scheduler()
    except Exception:
        _logger.exception("scheduler start failed")

    # H11: emit a clear startup health line so operators see at boot whether the
    # scheduler is actually enabled/running (otherwise compliance reminders +
    # recurring jobs silently never run).
    try:
        log_scheduler_startup_health()
    except Exception:
        _logger.exception("scheduler startup health check failed")

    # task #155: H11 only ever LOGGED the stale state above. Act on it — if this
    # process is starting after 06:00 IST and today's jobs have not run, the
    # timer fired while the instance was asleep (GitHub's wake cron is
    # best-effort and runs late or not at all), and APScheduler will not catch
    # up on its own. Each job is idempotent and skipped if it already succeeded
    # today.
    try:
        from jobs.scheduler import run_catchup_if_stale
        run_catchup_if_stale()
    except Exception:
        _logger.exception("scheduler catch-up check failed")

# Phase 13 — the AI memory pipeline is job #11 of run_daily_jobs above, not a
# thread started here (task #158). Its old 24-hour sleep loop ran the whole
# pipeline again on every cold start and never once on the nightly schedule it
# advertised. Do not re-add a start_memory_scheduler() call.


@app.get("/")
def root():
    from models.common import api_response
    data = {"message": f"{AI_NAME} API v2.0"}
    if api_docs_enabled():
        # Pointing a stranger at a page that 404s is worse than saying nothing.
        data["docs"] = "/docs"
    return api_response(True, data)


# GET and HEAD (3-12-2026): UptimeRobot's free plan checks with HEAD and cannot be told otherwise, and a
# FastAPI GET route refuses HEAD with 405, which a monitor reads as down. The body is the GET's; the
# server sends none for a HEAD.
@app.api_route("/health", methods=["GET", "HEAD"])
def healthcheck():
    from fastapi.responses import JSONResponse
    from models.common import api_response
    from core import audit_actor_probe
    from services import ai_status_service, ledger_door
    from core import schema_guard

    # ops-19: tables and functions the code calls and the database lacks. A copy of
    # a dict the check keeps in memory — this route still touches no network.
    objects = schema_guard.object_drift()
    objects_missing = bool(objects["missing_tables"] or objects["missing_functions"])
    schema_objects = {
        "tables_checked": objects["tables_checked"],
        "functions_checked": objects["functions_checked"],
        "missing_tables": objects["missing_tables"][:50],
        "missing_functions": objects["missing_functions"][:50],
    }

    # task #244: a deploy whose code depends on a migration that was never
    # applied to this database fails its own health check instead of going
    # live and silently corrupting data — Render's healthCheckPath will not
    # cut traffic over to an unhealthy deploy. See core/schema_guard.py.
    #
    # The object verdict joins the 503 when OBJECT_DRIFT_FAILS_HEALTH says so, which
    # it has since production's schema_objects was read empty (POST-B-075).
    if _SCHEMA_DRIFT.get("missing") or (schema_guard.OBJECT_DRIFT_FAILS_HEALTH and objects_missing):
        return JSONResponse(
            status_code=503,
            content=api_response(
                False,
                {"status": "schema_drift", "missing_columns": _SCHEMA_DRIFT.get("missing", []),
                 "schema_objects": schema_objects},
                "Deployed code depends on database objects that don't exist — a migration "
                "was committed but never applied. See scripts/db/apply_migrations.py. "
                "This clears by itself within a few minutes of the migration applying.",
            ),
        )
    # 200 while the check is still running, and the body says so. Answering 503
    # here would BE the bug this endpoint was rewritten to fix: Render's deploy
    # health check would time out on a perfectly good deploy, exactly as it did
    # for weeks. "Not yet checked" is not evidence of drift. See _lifespan.
    return api_response(True, {
        "status": "ok",
        # The commit this process was built from, or `unknown` (POST-A-514): the owner's Where-you-are-signed-in card failed on production
        # while the website, which redeploys on merge, was already newer, and nothing outside could say which build the API ran. A fact
        # about this process, read from the environment: this route still touches no network.
        "build": running_build(),
        "schema": "ok" if _SCHEMA_DRIFT.get("checked") else "checking",
        # What the code calls that the database lacks. Empty here, since anything in
        # it is a 503 above while schema_guard.OBJECT_DRIFT_FAILS_HEALTH is on.
        "schema_objects": schema_objects,
        # Whether a swallowed financial-posting failure would reach anybody (ops-10). SENTRY_DSN is
        # set in Render's dashboard and the repo cannot see it, so this is how it is confirmed:
        # `curl .../health`. A fact about this process, not a call to Sentry: this route touches
        # no network, and the ops-05 note on /ready below says why it must stay that way.
        "error_reporting": "on" if error_reporting_enabled() else "off",
        # Whether each AI provider has been SEEN to answer by this process (ai-06): one word each
        # — ok, failing, unverified (nothing asked since boot) or not_configured — from memory, so
        # like the line above it touches no network and cannot turn this route into a 503. Model
        # names and times are configuration and live behind the Partner's AI status screen.
        "ai": ai_status_service.health_words(),
        # Who calls the two ledger-writing database functions in this process (POST-A-317): `server` once the posting kernel and the
        # plain receipt go through services/ledger_door on the privileged client. Migration 546 revokes the signed-in grant, so it is
        # not merged until a deployment answers `server` here.
        "ledger_door": ledger_door.door_words(),
        # Whether the header the API puts on its privileged statements reaches the database, so the edit log can name the person who made
        # a payroll, bank or document write (POST-A-339, migration 547): `carried` once the boot-time probe has seen it arrive. Anything
        # else (`not_seen`, `wrong_role`, `failed`, `unchecked`) is said in docs/design-record/tenancy-and-security.md. Memory only.
        "audit_actor": audit_actor_probe.words(),
    })


# ops-05. The question a MONITOR asks — never Render's healthCheckPath, which
# must stay on /health above (see core/readiness.py for why, and for what this
# probes). Unauthenticated on purpose: a monitor has no JWT. It answers 503
# within five seconds when the database is unreachable, hung, or refuses our
# key, and says which, so the person paged knows whether to look at Supabase or
# at a rotated service-role key.
# GET and HEAD, for the same reason as /health above: the uptime monitor of POST-B-050 asks this one with HEAD.
@app.api_route("/ready", methods=["GET", "HEAD"])
def readiness():
    from fastapi.responses import JSONResponse
    from core.readiness import check, readiness_payload
    from models.common import api_response

    result, reused = check()
    if result.ready:
        return api_response(True, readiness_payload(result, reused))
    return JSONResponse(
        status_code=503,
        content=api_response(False, readiness_payload(result, reused), result.sentence),
    )
