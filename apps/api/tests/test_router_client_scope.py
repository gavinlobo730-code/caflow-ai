"""
Client-assignment scope across every router that has been audited for it.

`core.authz` makes only the **Partner** firm-wide (`_FIRMWIDE_ROLES`); a Manager,
Executive or Reviewer sees only the clients in `user_client_assignments`. Several
routers enforced none of it — `sales_invoices` and `purchase_bills` did not even
import `core.authz` — so an authenticated member of a firm could read and write
any client's records in it.

WHY A REGISTRY RATHER THAN A TEST PER ROUTER
    Per-endpoint tests only cover the endpoints someone remembered to write one
    for, which is the same failure mode as the bug. This walks the REGISTERED
    ROUTES of each audited router and fails for any endpoint that never consults
    the caller's client scope — so the next endpoint added to an audited router
    fails closed, before it ever reaches a database.

    `AUDITED` is the ratchet. Adding a router to it is a claim that every one of
    its endpoints has been looked at; the test then holds that claim true. It is
    deliberately NOT every router yet — see the audit doc for the backlog.

WHAT COUNTS AS CONSULTING THE SCOPE
    Either the endpoint names its client directly and calls `assert_client_access`
    (or narrows a firm-wide list with `filter_by_client` / `_scope_rows`), or it
    is addressed by a row id and calls that router's resolve-then-assert guard.
    Both are listed per router below, so a router cannot pass by accident on a
    helper that means something else.
"""
import inspect
import io
import re
import tokenize

import pytest


# router prefix → the names that count as a client-scope check in it.
# A router is in here only once EVERY endpoint under its prefix has one.
AUDITED: dict[str, tuple[str, ...]] = {
    "/api/banking/": (
        "assert_client_access", "_scope_rows", "filter_by_client",
        "_assert_txn_scope", "_assert_recon_scope", "_assert_statement_scope", "_assert_txn_batch_scope",
        "_assert_bank_account_scope",
    ),
    "/api/sales-invoices": (
        "assert_client_access", "filter_by_client",
        "_assert_invoice_scope", "_assert_batch_scope",
    ),
    "/api/purchase-bills": (
        "assert_client_access", "filter_by_client",
        "_assert_bill_scope", "_assert_batch_scope",
    ),
    "/api/engagement-letters": (
        "assert_client_access", "filter_by_client", "_assert_engagement_scope",
    ),
    "/api/workflows": (
        "assert_client_access", "filter_by_client",
        "_assert_instance_scope", "_scope_by_instance",
    ),
    # knowledge's guards live in the SERVICE, not the router — see FOLLOW below.
    # `_load_article_or_404` is deliberately NOT listed: it is a loader that
    # exists whether or not it checks anything, so naming it let the sweep pass
    # on a service with every check stripped out. Only names that cannot exist
    # without the check belong here.
    "/api/knowledge": (
        "_assert_client_access", "can_view_client_content",
    ),
    # One return for every client (POST-B-328). Its rows are read in the service, and every page starts from `_the_callers_clients`, which is `filter_by_client` over the
    # firm's live clients without its own practice; `test_only_the_callers_clients_…` of the desk's own tests drives a scoped member through all three pages.
    "/api/returns-desk": ("_the_callers_clients",),
    "/api/clients/{client_id}/instructions": (
        "_assert_client_access", "can_view_client_content",
    ),
    "/api/clients/{client_id}/knowledge": (
        "_assert_client_access", "can_view_client_content",
    ),
    "/api/lifecycle": (
        "assert_client_access", "filter_by_client",
        "_assert_row_scope", "_assert_via_parent",
    ),
    # An employee's own papers (POST-A-736): the service finds the employee under the firm and asks the client before it reads or writes.
    "/api/payroll/employee-papers": ("can_access_client",),
    # A member's increment goes into the firm's OWN payroll, which is no client of the caller's list: `_the_practice` finds the firm's internal client and asks
    # for a Partner (guardrail G4) before anything is read (POST-A-589).
    "/api/payroll/increments": ("_the_practice",),
    # Every write of a client's own pay heads goes through `_writable`, which asks `assert_client_access` first and then whether payroll is on for the
    # client (POST-A-086); the two reads ask `assert_client_access` themselves.
    "/api/payroll/pay-heads": ("assert_client_access", "_writable"),
    "/api/payroll/portal-invites": ("assert_client_access",),
    "/api/payroll": (
        "assert_client_access", "filter_by_client", "_assert_run_scope",
        "_assert_employee_scope", "_assert_slip_scope",
        # The Annexure II is assembled once and rendered twice (JSON for the
        # screen, CSV for the file). The assembler is where the client is
        # named and where assert_client_access runs; both endpoints reach the
        # database only through it.
        "_assemble_annexure_ii",
        # The firm-wide payroll lists narrow through this since POST-A-532: it
        # is `filter_by_client` and then guardrail G2 (the practice's own staff
        # are left out of a list across clients). The sweep reads a route's own
        # source, so it is named here; that it really calls `filter_by_client`
        # first is `test_the_payroll_list_narrowing_is_the_assignment_narrowing_first`.
        "_the_firms_clients_only",
    ),
    "/api/recurring-invoices": (
        "assert_client_access", "filter_by_client", "effective_client_ids",
        "_assert_template_scope",
    ),
    # ACC-06's last screen. `_scoped` resolves the template and asserts the
    # caller may reach its client in one step, so no endpoint can load a
    # template without asking — the shape /api/billing's `_assert_invoice_scope`
    # uses, for the same reason.
    "/api/recurring-journals": (
        "assert_client_access", "filter_by_client", "_scoped",
    ),
    "/api/memory": (
        "assert_client_access", "filter_by_client",
        "_assert_trigger_scope", "_assert_anomaly_scope", "_assert_firmwide",
    ),
    # /api/tasks is shared by TWO routers — tasks.py and task_extras.py. The
    # sweep keys on the path prefix, so registering it is a claim about both,
    # which is the honest reading: guarding the tags on a task while leaving
    # PATCH on the same task open would be absurd.
    "/api/tasks": (
        "assert_client_access", "filter_by_client", "effective_client_ids",
        "_assert_task_scope", "_assert_firmwide_job",
    ),
    # A SEPARATE router on its own prefix — /api/tasks does not cover it, which
    # is exactly the trap: the two read as one feature and are two registrations.
    "/api/task-recurring": (
        "assert_client_access", "filter_by_client", "effective_client_ids",
        "_assert_config_scope",
    ),
    # `_visible_or_none` is the row-addressed half: this router reports a
    # missing row as a 200 with {"success": false}, so a 404 refusal would
    # make the status code an oracle. See the note in the router.
    "/api/tds-workspace": (
        "assert_client_access", "_visible_or_none", "can_access_client",
    ),
    # A SECOND TDS router. "/api/tds" is a string PREFIX of "/api/tds-workspace",
    # which is why _routes() takes the longest match rather than the first.
    "/api/tds": ("assert_client_access",),
    # GST is THREE registrations of one feature: /api/gst, /api/gst-workspace
    # and /api/gst-portal. As with TDS, /api/gst is a string prefix of the
    # other two — _prefix_for takes the longest match.
    "/api/gst-workspace": (
        "assert_client_access", "_visible_or_none", "can_access_client",
        "_load_return_or_none",
        # The supplier list adds up the caller's own clients (POST-B-105): None is a Partner's every client, an empty set is none.
        "effective_client_ids",
    ),
    "/api/gst-portal": ("assert_client_access", "_assert_job_scope"),
    "/api/gst": ("assert_client_access",),
    "/api/mca-workspace": (
        "assert_client_access", "_visible_or_none", "can_access_client",
        "_load_or_none",
        # /calendar/firm is a LIST across the caller's clients rather than a
        # row addressed by a named client_id, so it narrows with
        # effective_client_ids the way the reporting endpoints do (ACC-17)
        # instead of asserting access to one id it was handed.
        "effective_client_ids",
    ),
    # `entities` and the two entity↔entity tables carry no client column at all
    # (migrations 059/156) — they are firm-level and EXEMPT below. Everything
    # that names a client is guarded, and `_match_visible` is the sharp one:
    # a cross-client match row names TWO clients, so both are checked.
    "/api/relationships": (
        "assert_client_access", "filter_by_client", "can_access_client",
        "_match_visible", "_assert_role_scope", "is_firmwide",
    ),
    # Audited and found already correct — all four endpoints called
    # assert_client_access before this sweep reached them. Registering it is
    # still worth doing: it holds the claim, and the NEXT endpoint added here
    # fails closed. See the audit doc for what the tests could and could not
    # show, given only the Partner gets past rbac("accounting", "approve").
    "/api/reconciliation": ("assert_client_access",),
    # The small tail of the "guards the body, not the record" list, taken as
    # one batch. compliance_records was already fully guarded (task #238);
    # engagements had row-addressed endpoints that checked
    # only the firm; task_templates is the firm-template pattern — its five
    # template routes are EXEMPT and only /instantiate names a client.
    "/api/engagements": (
        "assert_client_access", "filter_by_client", "_assert_engagement_scope",
    ),
    "/api/compliance-records": (
        "assert_client_access", "filter_by_client", "effective_client_ids",
    ),
    "/api/task-templates": ("assert_client_access",),
    # customers.client_id is required by CustomerIn — never absent on a real
    # row. create/bulk-create were already guarded (task #231); every OTHER
    # endpoint — including a write that can post a real opening-balance
    # journal, a soft delete, and a PERMANENT delete — checked only the firm.
    "/api/customers": (
        "assert_client_access", "can_access_client",
        "_load_customer_or_404", "_assert_customer_scope", "row_refusals",
    ),
    # vendors.py mirrors customers.py exactly — same fix, same helper shape.
    "/api/vendors": (
        "assert_client_access", "can_access_client",
        "_load_vendor_or_404", "_assert_vendor_scope", "row_refusals",
    ),
    # Every endpoint here requires Partner (PERMISSIONS["billing"] in
    # core/permissions.py is Partner-only for both actions) — the sole
    # firm-wide role, so M2 assignment-scope cannot be bypassed by
    # construction. What was real: the firm-boundary half of
    # assert_client_access, unchecked everywhere but create_schedule.
    # list_schedules uses filter_by_client (a no-op for a firm-wide caller
    # today, kept explicit for if "billing" is ever opened to Manager/
    # Executive); record_fee_receipt is row-addressed by invoice_id and uses
    # the named resolver _assert_invoice_scope, same convention as
    # sales_invoices.py's _assert_invoice_scope.
    "/api/billing": (
        "assert_client_access", "filter_by_client", "_assert_invoice_scope",
    ),
    # A live M2 gap, not a firm-boundary one: PERMISSIONS["invoice"] is
    # _AT_LEAST_EXECUTIVE (unlike billing's Partner-only), so Manager and
    # Executive both reach every endpoint here directly. fee_invoices.
    # client_id and fee_engagements.client_id are both NOT NULL (migration
    # 014) — nothing on this router is a firm-level resource in disguise.
    "/api/invoices": (
        "assert_client_access", "filter_by_client",
        "_assert_invoice_scope",
    ),
    # The last of the original twelve "guards the body, not the record"
    # routers. send_message/quick_chat/client_intelligence already guarded
    # their context_id/client_id before this phase; every other row-addressed
    # or query-param endpoint that reaches client-scoped data did not.
    # Four intelligence/dashboard endpoints are EXEMPT below — not because
    # they carry no client data, but because narrowing them properly needs
    # more than a guard; see the EXEMPT reasons and the audit doc.
    "/api/copilot": (
        "assert_client_access", "can_access_client", "filter_by_client",
        "effective_client_ids", "_assert_conversation_scope", "_assert_message_scope",
    ),
    # First of the "long tail" routers (not one of the original twelve).
    # Already the best-guarded file found so far — get_client_health,
    # get_dimension_detail, list_scores, get_score, get_score_history and
    # list_overrides all called assert_client_access/filter_by_client before
    # this phase. calculate_score and create_override (row-addressed by
    # client_id) had NO guard; deactivate_override and resolve_alert were
    # firm-scoped only (health_overrides.client_id / health_alerts.client_id
    # are both NOT NULL, migration 059); recalculate_all is a firm-wide
    # WRITE, confined per-caller via effective_client_ids rather than
    # narrowed as a list; health_dashboard returned NAMED critical/at-risk
    # client rows and alerts firm-wide, unfiltered.
    "/api/health": (
        "assert_client_access", "can_access_client", "filter_by_client",
        "effective_client_ids", "_assert_override_scope", "_assert_alert_scope",
    ),
    # year_end.py, year_end_checklist.py and year_end_adjustments.py all
    # declare the SAME router prefix ("/year-end") and are included at
    # app.include_router(..., prefix="/api") — three DISTINCT routers
    # sharing one namespace, the same shape as /api/gst's three-way split.
    # Registering "/api/year-end" here would sweep in year_end.py's
    # /engagements routes and year_end_checklist.py's /{id}/checklist
    # routes too — neither audited. The literal path segment
    # "/{engagement_id}/adjustments" is what actually distinguishes this
    # router's routes and does not string-prefix-collide with either
    # sibling's paths (they diverge at "engagements" / "checklist" vs
    # "adjustments").
    "/api/year-end/{engagement_id}/adjustments": (
        "can_access_client", "_load_engagement_or_404", "_fetch_engagement_db",
        "_assert_engagement_client_mock", "_guard_locked_mock",
    ),
    # Not one of the original twelve — found while working the long tail.
    # The router delegates 100% to domain/income_tax/{computation_workspace,
    # itr_workflow}.py rather than touching Supabase directly, so the four
    # row-addressed resolvers below live in the ROUTER but call new lookup
    # functions added to those two domain modules (get_snapshot,
    # get_disallowance, get_bf_loss, get_filing) rather than querying inline
    # — matching the router's existing layering instead of breaking it.
    # transition_filing/save_version/record_acknowledgement share ONE
    # resolver, _assert_filing_scope, since all three act on the same
    # itr_filings row via filing_id. create_snapshot/create_filing/
    # create_disallowance/auto_detect_40a3/create_deduction/create_bf_loss
    # were already guarded pre-phase (client_id is on the request body).
    "/api/itr": (
        "assert_client_access", "can_access_client",
        "_assert_snapshot_scope", "_assert_filing_scope",
        "_assert_disallowance_scope", "_assert_bf_loss_scope",
    ),
    # Platform admin tooling — cross-tenant BY DESIGN, gated by a completely
    # separate authorization system (core.platform_auth's require_platform_admin
    # / require_platform_admin_mfa, checked against the platform_admins
    # allowlist) rather than core.authz. It uses get_service_supabase() to
    # bypass firm RLS on purpose: a platform owner suspending or purging a
    # firm is not a firm member reaching a client, it is the operator of the
    # whole system. Every one of its 9 endpoints touches only firms/users
    # rows — never a client — so the empty tuple here is not an oversight;
    # nothing in this router could satisfy a client-scope check because none
    # of it is client data. All 9 endpoints are EXEMPT below with that
    # reasoning; this entry exists only so the sweep counts its routes as
    # looked-at rather than unaudited.
    "/api/platform": (),
    # year_end.py OWNS the collection (create/list/get/PATCH status) and
    # year_end_reviews.py owns a workflow nested one level deeper under the
    # SAME literal path segment ("/engagements/{engagement_id}/reviews/..."
    # is a string prefix of nothing shorter than "/engagements/
    # {engagement_id}" itself) — the sweep's prefix-longest-match can't
    # separate "the collection resource" from "a sub-resource of it owned by
    # a different file" the way it separated year_end_adjustments.py's
    # "/{engagement_id}/adjustments" from its year-end siblings, because
    # here there IS no distinguishing segment above the shared one: every
    # route year_end_reviews.py owns starts with a route year_end.py also
    # owns. Same shape as "/api/tasks" being shared by tasks.py and
    # task_extras.py — registering the shared prefix is a claim about BOTH
    # files, which is the honest reading here too: guarding the engagement
    # CRUD while leaving its review-approval-and-lock workflow open would be
    # absurd. year_end_reviews.py's 5 endpoints delegate to year_end.py's
    # own _assert_engagement_scope by name rather than duplicating the
    # check against the same table in a second file.
    "/api/year-end/engagements": (
        "assert_client_access", "can_access_client", "filter_by_client",
        "_assert_engagement_scope",
    ),
    # year_end_checklist.py — the standard 12-item checklist, addressed by
    # engagement_id (list, PATCH by item_id). "/checklist" is a literal
    # segment that string-prefix-collides with nothing else under
    # "/api/year-end" (siblings use "/adjustments", "/reviews", "/exports",
    # "/notes", "/financial-statements", "/schedules", "/engagements",
    # "mappings"). Delegates to year_end.py's _assert_engagement_scope by
    # name, same pattern as year_end_reviews.py.
    "/api/year-end/{engagement_id}/checklist": (
        "can_access_client", "_assert_engagement_scope",
    ),
    # year_end_statements.py owns TWO distinct literal segments —
    # "/financial-statements" (4 routes) and "/schedules" (1 route) — that
    # neither collide with each other nor with any sibling ("/adjustments",
    # "/reviews", "/checklist", "/exports", "/notes", "/engagements",
    # "mappings"). Registered as two entries since they're separate path
    # segments, both pointing at the same file's resolver. list_versions and
    # get_version never resolved the engagement at all before this fix —
    # live mode applied only an inline firm_id filter on
    # financial_statement_versions, mock mode had no tenancy check
    # whatsoever.
    "/api/year-end/{engagement_id}/financial-statements": (
        "can_access_client", "_assert_engagement_scope",
    ),
    "/api/year-end/{engagement_id}/schedules": (
        "can_access_client", "_assert_engagement_scope",
    ),
    # year_end_notes.py — Notes to Accounts, addressed by engagement_id
    # (list, generate, get/PATCH/lock by note_id). "/notes" doesn't
    # string-prefix-collide with any sibling. list_notes, get_note and
    # lock_note never resolved the engagement at all before this fix.
    "/api/year-end/{engagement_id}/notes": (
        "can_access_client", "_assert_engagement_scope",
    ),
    # year_end_exports.py — the last of the year-end siblings entangled by
    # collision with year_end.py's own "/engagements" branch (all others
    # are "/{engagement_id}/..." like this one, colliding with nothing but
    # each other — "/exports" is disjoint from "/adjustments", "/reviews",
    # "/checklist", "/notes", "/financial-statements", "/schedules").
    # get_download_url was the sharpest gap: it hands back a live signed
    # Storage URL to the export PDF, so an unassigned caller reaching it
    # was a real exfiltration path, not just metadata.
    "/api/year-end/{engagement_id}/exports": (
        "can_access_client", "_assert_engagement_scope",
    ),
    # year_end_mappings.py — Chart of Accounts -> Schedule III line mapping.
    # account_group_mappings has firm_id and no client_id at all: a firm's
    # mapping of its own chart of accounts to statutory line items is a
    # firm-wide configuration, applied uniformly across every client, same
    # reasoning as task_templates/engagement_templates/workflow_templates
    # (all already EXEMPT below). Genuinely disjoint from the rest of the
    # year-end cluster: "/mappings" is a distinct top-level segment, not
    # nested under "/{engagement_id}/...". Empty tuple + EXEMPT entries
    # below complete the entire year-end cluster this sweep started with
    # year_end_adjustments.py.
    "/api/year-end/mappings": (),
    # portal.py — CA-facing document requests, messages and dues for a
    # client's portal. NOT the same surface as portal_self.py/
    # portal_data.py's "/api/portal/self/*" and "/api/portal/me"/
    # "/dashboard"/"/memberships"/"/accept-invite" routes — those serve the
    # CLIENT's own portal login (get_current_portal_client/get_jwt_user), a
    # structurally different authorization model (a portal contact sees
    # only their own bound client_id, not a firm-staff assignment), and are
    # out of scope for this sweep. Confirmed no literal-segment collision:
    # "document-requests"/"messages"/"dues" (this file) vs "clients"/
    # "contacts" (portal_access.py) vs "self"/"me"/"dashboard"/
    # "memberships"/"accept-invite" (portal_self.py/portal_data.py).
    "/api/portal/document-requests": (
        "assert_client_access", "_assert_doc_request_scope",
    ),
    "/api/portal/messages": ("assert_client_access",),
    "/api/portal/dues": ("assert_client_access",),
    # portal_access.py — CA-side portal-contact management (enable a
    # client's portal, invite/resend/deactivate a contact). list/invite are
    # addressed directly by client_id (assert_client_access); resend/
    # deactivate are row-addressed by contact_id and previously had no
    # client check at all — the service layer's get_contact() checked only
    # firm_id.
    "/api/portal/clients": ("assert_client_access",),
    "/api/portal/contacts": (
        "can_access_client", "_assert_contact_scope",
    ),
    # clients.py — the root Client resource. get_client_workspace/update_client/
    # archive_client/restore_client/delete_client all previously checked only
    # _assert_firm(client, firm_id) (firm boundary, not assignment) — any
    # Executive/Reviewer (read) or Manager (write) in the firm could reach ANY
    # client in it, not just their assigned book. _assert_firm now takes
    # current_user and also raises on !can_access_client, reusing the identical
    # "Client not found" text so the firm-check and assignment-check branches
    # cannot be distinguished (message-oracle). delete_client is Partner-only
    # by RBAC (_PARTNER_ONLY, the sole firm-wide role) so the added check can
    # never actually deny a real caller there — it still goes through the same
    # path for consistency. list_clients was already correct (effective_client_ids).
    "/api/clients": (
        "effective_client_ids", "_assert_firm", "can_access_client",
    ),
    # credit_notes.py, debit_notes.py, purchase_credit_notes.py,
    # sales_debit_notes.py — the four GST note-type routers. None imported
    # core.authz at all before this fix, the same shape as sales_invoices.py/
    # purchase_bills.py before THEIR fix earlier in this sweep. list_*/
    # create_* took client_id from the query/body and never checked it;
    # get_*/update_*/issue_*/delete_* (and debit_notes.py's/
    # purchase_credit_notes.py's upload/document-url pair, which mints a live
    # signed Storage URL) are row-addressed and checked only firm_id. Each
    # resolver uses can_access_client with ONE fixed message covering every
    # failure branch (missing / wrong firm / right firm but unassigned) in
    # BOTH mock and live mode — the year_end.py `_assert_engagement_scope`
    # shape, not the older permissive-in-mock/id-embedded-message shape
    # sales_invoices.py used. Confirmed disjoint prefixes — each string is
    # owned by exactly one router file.
    "/api/credit-notes": ("assert_client_access", "can_access_client", "_assert_cn_scope"),
    "/api/debit-notes": ("assert_client_access", "can_access_client", "_assert_dn_scope"),
    "/api/purchase-credit-notes": ("assert_client_access", "can_access_client", "_assert_pcn_scope"),
    "/api/sales-debit-notes": ("assert_client_access", "can_access_client", "_assert_sdn_scope"),
    # service_catalogue.py — the Product/Service catalogue, CLIENT-owned by
    # design (migration 182: "Client B must never inherit Client A's
    # products"). The router never imported core.authz at all before this
    # fix. list_services/create_service take client_id directly (query/
    # body) and use assert_client_access, the sales_invoices.py list/create
    # shape; bulk_create_services checks every DISTINCT client_id in the
    # batch up front via _assert_batch_scope, before any row is processed —
    # same convention as sales_invoices.py's own _assert_batch_scope.
    # update_service/delete_service/record_service_used are row-addressed
    # and used _assert_service_scope (can_access_client, ONE fixed message
    # — "Service not found." — already the pre-existing text every one of
    # these handlers used for its own missing-row branch, so the fix
    # introduces no second wording for the same condition).
    "/api/service-catalogue": (
        "assert_client_access", "can_access_client", "_assert_service_scope",
        "_assert_batch_scope",
    ),
    # time_tracking.py. stop_timer/update_entry/delete_entry are
    # row-addressed and checked only firm_id (list_entries right above them
    # already used filter_by_client — M2/M5); create_manual_entry/
    # start_timer take an optional client_id and never checked it either —
    # assert_client_access is a no-op for client_id=None (client-less/
    # internal-work entries), so this doesn't break that case.
    # _assert_entry_scope is the row-addressed resolver (can_access_client,
    # ONE fixed "Time entry not found" message, already the pre-existing
    # text). Also fixed beyond the audit doc's original 2-route count for
    # this path: export_entries had NO assignment filtering at all — now
    # threads effective_client_ids into time_export_service.export_time_entries,
    # which drops any entry outside it (client-less entries always kept).
    "/api/time-entries": (
        "assert_client_access", "can_access_client", "filter_by_client",
        "effective_client_ids", "_assert_entry_scope",
    ),
    # dsc.py — Digital Signature Certificate tracker. dsc_records has a
    # firm_id and NO client_id column at all (migration 014, grepped the
    # whole table + router) — a DSC belongs to the FIRM (a partner, staff
    # member, or the firm's own token), not to any one client's book. There
    # is no assignment to check against; every route is EXEMPT below.
    "/api/dsc": (),
    # firm_hsn_library.py — the firm's own CA-curated HSN/SAC code list.
    # firm_hsn_library has a firm_id and NO client_id column (migration
    # 179) — firm-wide BY DESIGN per the module's own docstring: "the
    # library itself stays firm-wide, shared across all of the firm's
    # clients, even though the Product/Service referencing a code is
    # client-owned" (service_catalogue.py, which IS client-owned, is fixed
    # above). Every route is EXEMPT below.
    "/api/firm-hsn-library": (),
    # branding.py — firm Branding, Invoice Settings, Invoice Templates and
    # Email Templates, all under "/api/settings". Grepped the whole file:
    # no client_id anywhere. Firm-level configuration applied uniformly
    # across every client the firm serves — the same reasoning as
    # task-templates/engagement-templates/workflow-templates/year-end
    # mappings, all already EXEMPT above. Every route is EXEMPT below.
    # reports.py — the unified transaction feed replacing the dropped
    # `transactions` table. Both routes narrow to the caller's book before any
    # query: a named client goes through assert_client_access (404, not 403, so
    # a client outside the caller's assignments is not even disclosed), and an
    # omitted client_id resolves to effective_client_ids — None for firm-wide
    # roles, an explicit id list otherwise, which the service reads as its
    # `client_ids` filter.
    "/api/reports": ("assert_client_access", "effective_client_ids", "_scoped_client_ids"),
    "/api/settings": (),
    # identity.py — staff (users) administration: create/invite, activate,
    # suspend, role change, force-logout, login history. `users` and
    # `login_events` both have a firm_id and NO client_id column at all
    # (migrations 003/085, grepped) — a "user" here is a STAFF MEMBER of the
    # firm, not a client; there is no assignment to check. Every route is
    # EXEMPT below.
    "/api/identity": (),
    # tally_migration.py — tally_migration_jobs.client_id is OPTIONAL
    # (ledgers/journals can be a firm-level migration; customers/vendors
    # need a target client — domain/tally/migration_service.py's
    # _import_single_item). create_job checks the request-body client_id
    # directly via assert_client_access (replacing a bespoke inline
    # firm-only query that never checked assignment); list_jobs returned
    # EVERY job in the firm unfiltered — now narrowed with filter_by_client
    # (an Executive/Reviewer/Manager could otherwise see which other
    # clients had a migration in progress outside their own book);
    # get_job/parse_xml/preview_import/execute_import/rollback_import are
    # row-addressed by job_id and use the new _assert_job_scope resolver
    # (can_access_client, ONE fixed "Migration job not found" message — was
    # two different strings, "Migration job not found" vs "Job not found",
    # before this fix, a pre-existing message-oracle inconsistency closed
    # as a side effect). can_access_client(user, None) is always True, so a
    # client-less (firm-level) job is unaffected throughout.
    "/api/tally-migration": (
        "assert_client_access", "can_access_client", "filter_by_client",
        "_assert_job_scope",
    ),
    # accounting.py — Chart of Accounts, Journal Entries, Ledger, Trial
    # Balance, P&L, Balance Sheet. chart_of_accounts.client_id is NULLABLE
    # (migration 003: NULL = firm-level template); journal_entries.client_id
    # is NOT NULL (every journal belongs to exactly one client).
    # list_journal_entries/create_journal_entry/post_opening_balances_endpoint/
    # list_journals_queue took client_id from the query/body and never
    # checked it. update_account/post_journal_entry (the row-addressed,
    # legacy in-memory engine — see the module note above
    # create_journal_entry) are row-addressed and had NO check at all, not
    # even firm_id; _assert_account_scope/_assert_journal_scope replace the
    # id-embedded NotFoundError text with ONE fixed message covering missing
    # and hidden alike (year_end.py's shape). post_draft_journal
    # (/journals/{journal_id}/post) and reverse_journal_entry
    # (/journal/{entry_id}/reverse) require `accounting.approve`, Partner-only
    # by RBAC (the sole firm-wide role) — M2 cannot be bypassed by
    # construction there, so _assert_draft_scope and the inline
    # can_access_client check close only the firm-BOUNDARY half, the same
    # convention billing.py's Partner-only record_fee_receipt used. The seven
    # reporting endpoints (ledger/trial-balance/profit-loss/balance-sheet/
    # schedule-iii/cash-flow/statement-analysis) check a NAMED client_id, and
    # since ACC-17 an OMITTED one narrows to the caller's assigned clients as
    # well: _reporting_service builds the ledger source from
    # effective_client_ids, so "all clients" means all clients this caller may
    # read. Pinned by test_a_report_without_a_client_id_is_still_scoped.py.
    # /api/copilot/intelligence/* is still the line not yet drawn.
    "/api/accounting": (
        "assert_client_access", "can_access_client", "filter_by_client",
        "_assert_account_scope", "_assert_draft_scope", "_assert_journal_scope", "_assert_loan_scope",
    ),
    # approvals.py — Module 9.0/M4 maker-checker governance inbox.
    # approval_requests has a firm_id and NO client_id column at all
    # (migration 083) — a request (today only a lost-authenticator reset; the
    # staff, assignment and chart-of-accounts types are retired) is a FIRM
    # governance object, not a client's. A request names no client at all, and
    # the ROW ITSELF has no client column to check assignment against — there
    # is no narrower scope to apply than the RBAC already in place (read:
    # Manager+, approve: Partner-only, core/permissions.py). The one answer that
    # names a client is the approval that GIVES one (POST-B-043), and it asks for
    # it; every other route is EXEMPT below.
    "/api/approvals": ("assert_client_access",),
    # xbrl_engine.py — MCA XBRL package generation. xbrl_packages.client_id
    # is NOT NULL (migration 156). create_package/list_packages took
    # client_id from the body/query and never checked it; update_package_data/
    # validate_package/generate_xml/review_package are row-addressed by
    # package_id and checked only firm_id — an unassigned Executive (write)
    # or Manager (approve) could read/edit/validate/generate-XML/review
    # another staff member's assigned client's Balance Sheet and P&L data.
    # _assert_package_scope is the year_end.py-shaped resolver (can_access_
    # client, ONE fixed "XBRL package not found." message) in both mock and
    # live mode.
    "/api/xbrl": ("assert_client_access", "can_access_client", "_assert_package_scope"),
    # income_tax.py — ITR/HRA/capital-gains/advance-tax computation. /compute,
    # /hra/compute, /capital-gains/cii-table, /capital-gains/compute and
    # /advance-tax/compute are stateless calculators with no client_id in
    # their request models — EXEMPT below. create_capital_gains and
    # save_advance_tax already called assert_client_access pre-phase (tasks
    # #238/#230). list_capital_gains/list_advance_tax took client_id from the
    # query string and only ever filtered it into the firm-scoped WHERE
    # clause, never checking the caller's assignment; delete_capital_gains is
    # row-addressed by record_id and checked only firm_id.
    # _assert_capital_gains_scope is the new resolver (can_access_client, one
    # fixed "Capital gains record not found" message, the year_end.py shape) —
    # a no-op in mock mode, which has no persistent store to protect.
    # IT-19 added a second row-addressed resolver, _entry_and_claims: it
    # fetches the register entry by id, 404s on another firm's or an
    # unassigned client's with the same fixed "Capital gains record not
    # found" message, and returns its claims — so every s.54-family endpoint
    # is scoped through the ENTRY, which is what carries the client_id.
    # `filter_by_client` (core.authz, the caller's effective client set) narrows a list: the Tax Audit tracker's (POST-B-014).
    "/api/income-tax": ("assert_client_access", "can_access_client", "filter_by_client",
                        "_assert_capital_gains_scope", "_entry_and_claims"),
    # "/api/compliance" is a SHARED prefix — TWO DISTINCT FILES both declare
    # APIRouter(prefix="/api/compliance"): compliance.py (the ITR and payroll
    # due-date routes, /due-dates/calculate and PATCH /calendar/{id}/filed; its
    # /tasks, /calendar and /seed routes were retired with the System B table, POST-A-322) and compliance_ops.py (8 routes: /obligations/*, /dashboard,
    # /run-escalations — the canonical compliance_records entity, Phase
    # 4.4). Same shape as "/api/tasks" (tasks.py + task_extras.py) and "/api
    # /gst" (three files) — registering the shared prefix is a claim about
    # BOTH files.
    #
    # compliance.py: calculate_due_dates is a stateless due-date calculator
    # (year/month only) — EXEMPT below.
    #
    # compliance_ops.py: list_obligations and obligations_calendar already
    # used filter_by_client pre-phase. assign_obligation/transition_
    # obligation/mark_filed_obligation called the domain service directly
    # (get_record/update_record/mark_filed), which checks only firm_id — the
    # SAME compliance_records table routers/compliance_records.py
    # additionally guards with assert_client_access at its own call site
    # (_assert_obligation_scope mirrors that call site rather than pushing
    # the check into the shared domain service). generate_obligations/
    # compliance_dashboard/run_escalations ran across the WHOLE FIRM with no
    # assignment check at all — compliance.write/read are Executive+, not
    # firm-wide-only (core/permissions.py) — confined via allowed_client_ids
    # =effective_client_ids(...), the same F2 convention compliance_record_
    # service.get_firm_summary already used.
    "/api/compliance": (
        "assert_client_access", "filter_by_client", "effective_client_ids",
        "_assert_obligation_scope",
    ),
    # ai_insights.py — the AI-generated insight feed (Chapter 17). ai_insights
    # has a client_id column (repositories/ai_insights_repository.py).
    # list_insights took client_id from the query string and never checked
    # it when supplied; when NOT supplied it returned every insight in the
    # FIRM, now narrowed with filter_by_client (the tally_migration.py-shaped
    # gap). generate_insights is row-addressed by client_id in the path and
    # had no check at all — an unassigned Executive/Manager could trigger a
    # real AI generation run against another staff member's client.
    # ack_insight/dismiss_insight are row-addressed by insight_id and checked
    # only firm_id; new _assert_insight_scope resolver (can_access_client,
    # one fixed "Insight not found" message, the year_end.py shape).
    # insight_feed returns NAMED insight rows (each carrying client_id/
    # client_name) firm-wide with no narrowing at all — confined via
    # allowed_client_ids=effective_client_ids(...) threaded into
    # get_insight_feed, the same F2 convention compliance_ops.py's
    # generate_obligations/compliance_dashboard/run_escalations used.
    # (GET /cross-client, the one route here with no client-scoped data, was
    # deleted as a hardcoded sample — ai-10 — so nothing in this router is EXEMPT.)
    "/api/ai-insights": (
        "assert_client_access", "filter_by_client", "effective_client_ids",
        "_assert_insight_scope",
    ),
    # eway_bill.py — CGST Act §68/Rule 138. create_eway_bill already called
    # assert_client_access pre-phase. list_eway_bills took client_id from
    # the query string and never checked it. record_ewb_generated/
    # extend_ewb/cancel_ewb are row-addressed by record_id with NO client_id
    # in the request body at all and checked only firm_id — an unassigned
    # staff member with gst.approve could record/extend/cancel another
    # client's E-Way Bill just by guessing or observing a record_id. New
    # get_eway_bill lookup (domain/income_tax/eway_service.py) + router-level
    # _assert_ewb_scope resolver (can_access_client, one fixed "E-Way Bill
    # record not found" message) closes the row-addressed gap.
    # `effective_client_ids` joins the two row-addressed guards for
    # GET /expiring (SALES-28), which is FIRM-WIDE by nature — the deadlines
    # screen shows every client's expiring e-way bills at once, so there is no
    # client_id to assert and the caller's assigned book is the scope. Exactly
    # the ACC-17 convention the reporting endpoints use: None means firm-wide
    # and an EMPTY set means nothing, never "no filter".
    "/api/eway-bill": ("assert_client_access", "_assert_ewb_scope",
                       "effective_client_ids"),
    # inventory.py — stock register, per-item ledger, manual adjustment and
    # NRV write-down for kind='good' catalogue items (migration 188).
    # service_catalogue.client_id is NOT NULL (migration 182, service_
    # catalogue.py's own AUDITED entry). None of the four endpoints here
    # imported core.authz at all before this fix — list_stock_items/
    # get_item_stock_ledger take client_id from the query string,
    # adjust_stock/writedown_stock_to_nrv from the request body
    # (StockAdjustmentIn.client_id / NrvWritedownIn.client_id, both
    # required), and none of the four checked it — an unassigned Executive
    # (read) or Manager (write) could read another staff member's client's
    # stock register or post a real inventory adjustment (with its own GL
    # journal, CGST Act §17(5)(h) ITC reversal) against it.
    "/api/inventory": ("assert_client_access",),
    # engagement_sign_public.py — client-facing engagement-letter signing,
    # registered WITHOUT the staff auth guard at all (see the module
    # docstring): there is no firm-staff JWT, no core.authz applicable, and
    # no user to check an assignment for. The unguessable sign_token IS the
    # credential, and every query is already constrained to the single row
    # it resolves to via `.eq("sign_token", token)` — structurally the same
    # "different authorization model" carve-out already recorded for
    # portal_self.py/portal_data.py's "/api/portal/self/*" client-portal-
    # login surface (see the AUDITED note on portal.py above). Registered
    # with an empty tuple (the /api/platform shape) purely so the sweep
    # counts its 3 routes as looked-at rather than silently skipped; every
    # one is EXEMPT below with this same reasoning.
    "/api/public/engagement-letters": (),
    # receipts.py — customer receipts, the AR settlement engine's thin
    # router. list_receipts took the required client_id from the query
    # string and never checked it. create_receipt takes client_id in the
    # body (ReceiptIn) and delegates to services.receipt_service.
    # create_receipt_core, which only ever scopes by firm+client for data
    # isolation — never checks the CALLER's assignment — so the guard is
    # added here at the call site, the same shape as sales_invoices.py's
    # create. get_receipt/update_allocations/reverse_receipt are all
    # row-addressed by receipt_id and previously checked only firm_id; new
    # _assert_receipt_scope resolver (can_access_client, one fixed "Receipt
    # {id} not found" message — already the pre-existing text every handler
    # here used) closes all three. reverse_receipt delegates to
    # reversal_service.reverse_receipt, which reads client_id off the row
    # AFTER loading it by firm_id alone — the resolver call happens in the
    # router BEFORE that delegation, the same "check before delegating"
    # shape compliance_ops.py used for assign_obligation/
    # transition_obligation.
    "/api/receipts": (
        "assert_client_access", "can_access_client", "_assert_receipt_scope",
    ),
    # purchase_payments.py — the AP mirror of receipts.py. list_purchase_
    # payments took the required client_id from the query string and never
    # checked it. create_purchase_payment takes client_id in the body
    # (PurchasePaymentIn) — validated it belonged to the vendor's own books
    # but never checked the CALLER's assignment; the added
    # assert_client_access covers BOTH the domestic and the foreign-
    # currency (_create_foreign_payment) branches, since both read the same
    # client_id checked once at entry. get_purchase_payment/
    # reverse_purchase_payment are row-addressed by payment_id and checked
    # only firm_id; new _assert_payment_scope resolver (can_access_client,
    # one fixed "Payment not found" message, already the pre-existing text)
    # closes both. update_purchase_payment_allocations is a genuine
    # one-line delegation to services/purchase_payment_service.py's
    # update_allocations_core — confirmed its ONLY caller (grepped the
    # whole tree) — so the can_access_client check lives there, right where
    # client_id is resolved off the payment row, rather than duplicating a
    # second lookup at the call site; see FOLLOW below.
    "/api/purchase-payments": (
        "assert_client_access", "can_access_client", "_assert_payment_scope",
    ),
    # routers/foreign_advances.py (POST-A-957): every route names a payment or a receipt, so the row is read under the firm and its client is asked.
    "/api/foreign-advances": ("_advance_in_reach",),
    # routers/note_currency.py (POST-A-585): the client is asked by name, and the document is read under it.
    "/api/note-currency": ("assert_client_access",),
    # document_intelligence_v2.py — AI government-notice extraction
    # (Chapter "CA REVIEW REQUIRED" — no government portal is ever touched
    # here, only Groq extraction + task/notification creation).
    # extract_notice takes client_id in the body and had no check at all —
    # an unassigned Executive/Manager could spend the firm's Groq quota
    # extracting and persisting a notice against another staff member's
    # client, plus notify every partner about it. list_notices took the
    # required client_id from the query string and never checked it.
    # get_notice/update_notice_status/approve_notice are row-addressed by
    # notice_id and checked only firm_id; new _assert_notice_scope resolver
    # (can_access_client, one fixed "Notice not found" message — already
    # the pre-existing text every handler here used) closes all three.
    "/api/document-intelligence-v2": (
        "assert_client_access", "can_access_client", "_assert_notice_scope",
    ),
    # payments.py (Phase 4.6) — online payment links + the public gateway
    # webhook. Every staff endpoint is a genuine one-line delegation to
    # services/payment_service.py — create_link/send_link_email already
    # threaded `actor=current_user` through pre-phase, but the service
    # never checked it against anything. list_links/get_link/history took
    # only invoice_id/link_id and returned whatever the firm-scoped query
    # found, with no client-assignment check at all. The check now lives in
    # payment_service.py itself (create_link, list_links, get_link, history
    # — get_link is also send_link_email's own resolver, so fixing it there
    # closes that endpoint too) — see FOLLOW below. payment_webhook is the
    # one EXEMPT route: it is PUBLIC by design (a gateway cannot
    # authenticate as a staff user, per the module's own docstring) and is
    # protected instead by provider signature verification, replay
    # protection and idempotency inside payment_service — there is no
    # current_user for a client-assignment check to run against.
    "/api/payments": ("can_access_client",),
    # insights.py — the LEGACY /api/insights alias over the same ai_insights
    # table ai_insights.py serves under /api/ai-insights (both are mounted;
    # the frontend's lib/api/index.ts calls this one). list_insights already
    # used filter_by_client pre-phase. update_insight_status is row-addressed
    # by insight_id and ai_insights_repo.update_status filters on firm_id
    # alone — the newer router's identically-named _assert_insight_scope
    # resolver closed exactly this hole for the ack/dismiss transitions and
    # this alias kept it open for the generic status transition.
    "/api/insights": (
        "assert_client_access", "filter_by_client", "_assert_insight_scope",
    ),
    # assignments.py — M3 client-assignment administration. Mounts the MFA
    # guard, NOT main.py's _CLIENT_GUARD, so nothing was checking client_id
    # for it. list_client_assignments (assignment:read = Manager+) let a
    # Manager enumerate the staff roster of any client in the firm.
    # list_user_assignments was the sharper one: addressed by a STAFF
    # user_id, so there is no client_id to gate — a Manager could pass a
    # colleague's user_id and read back that person's ENTIRE client book,
    # defeating the M3 "one manager cannot see another manager's book"
    # decision core.authz is built around. Narrowed with effective_client_ids
    # (None for the Partner, who still sees the full list) rather than
    # refused outright, so the legitimate "who else works on MY clients"
    # question still answers. create/bulk/remove are Partner-only by RBAC —
    # the sole firm-wide role — so their assert_client_access can never deny
    # a real caller today; it is the fail-closed default for if assignment
    # administration is ever opened to Manager, where granting yourself
    # access to a client outside your own book is the escalation Module 9
    # exists to prevent. Same convention as billing.py's Partner-only routes.
    "/api/assignments": ("assert_client_access", "effective_client_ids"),
    # risks.py — the firm-wide statutory risk register, and nothing else since 22-11-2026 (POST-A-548): the five routes over
    # the risks recorded against documents (the list, the counts, one client's, the firm's score and the route that marked
    # one resolved) were retired with their tests, because no screen called them and nothing records such a risk.
    # GET /register is a LIST across the caller's whole book rather than a row
    # addressed by a named client_id, so it narrows with `effective_client_ids`
    # the way the reporting endpoints and /api/mca-workspace/calendar/firm do
    # (ACC-17) instead of asserting access to one id it was handed. None means
    # firm-wide and an EMPTY set means nothing — never "no filter".
    "/api/risks": ("effective_client_ids",),
    # notifications.py — the in-app notification feed. notifications.client_id
    # is nullable (migration 004): a notification is EITHER about a client or
    # firm-level. This router mounts no client guard at all, and
    # create_notification wrote body.client_id straight into the row with no
    # check anywhere — an unassigned caller could plant a notification
    # against another staff member's client. list_notifications is
    # recipient-scoped (user_id=caller) and so was never cross-user, but a
    # notification about a client the recipient has since been UNASSIGNED
    # from should stop being readable, the same rule the underlying record
    # obeys — hence filter_by_client. The five remaining routes are
    # recipient-owned tallies and transitions with no client_id in them at
    # all; all EXEMPT below.
    # The unread count joined them (POST-A-451): it counts the notifications the
    # list shows, narrowed by effective_client_ids, so it is audited and no
    # longer exempt.
    "/api/notifications": ("assert_client_access", "filter_by_client", "effective_client_ids"),
    # workload.py — team capacity/utilisation. No mount-level client guard.
    # tasks.client_id is NOT NULL (migration 002). get_team_workload computed
    # every named colleague's active/overdue/due-this-week/utilisation figures
    # over EVERY client in the firm; client_id is now selected purely so the
    # rows can be narrowed first. (get_user_workload, which selected "*" and
    # returned FULL task rows, was deleted on 7-11-2026: POST-A-374.)
    # The two /capacity routes are EXEMPT below.
    "/api/workload": ("filter_by_client",),
    # team.py — the roster with per-member workload counts. No mount-level
    # client guard. list_team fed task_repo.find_all(firm_id=...) — every task
    # in the firm — straight into compute_team_workload. Aggregate counts
    # only, so lower severity than workload.py's raw-row leak, but the same
    # underlying firm-wide read; narrowed with filter_by_client. The role
    # change is EXEMPT below (users has no client_id).
    # /team/performance (POST-B-344) is counted in the database by
    # `public.team_performance`, which takes the caller's clients as an argument:
    # `effective_client_ids` is the narrowing, done where the rows are, because
    # filter_by_client narrows a row list and this answer is one row per member.
    "/api/team": ("filter_by_client", "effective_client_ids"),
    # ai_copilot.py — the FIRM-context copilot on /api/ai-copilot. NOT the
    # same router as ai_copilot_v2.py, which owns /api/copilot and is already
    # audited above; two files, two prefixes, one feature name — the same
    # trap as /api/tasks vs /api/task-recurring.
    # client_copilot_chat takes client_id in the path (mount-guard-covered;
    # explicit assert_client_access added so the check is visible where the
    # Groq call is made). get_firm_context and copilot_chat have NO client_id
    # anywhere, so the mount guard never fires on them — and both built a
    # NAMED list of every client in the firm: copilot_chat puts those names
    # verbatim into the Groq system prompt, so an unassigned Executive could
    # simply ask the copilot to list them. Narrowed via filter_by_client(...,
    # key="id") — `clients` rows key their own id as "id", not "client_id" —
    # and get_firm_summary now takes allowed_client_ids (the F2 convention).
    # So do the task-dashboard and risk tallies (POST-A-054): they were left
    # firm-wide COUNTS while they had no scoping parameter, and a scoped caller
    # is now told counts of their own clients.
    "/api/ai-copilot": (
        "assert_client_access", "filter_by_client", "effective_client_ids",
    ),
    # All three routers below already carry main.py's mount-level guard, so
    # their client_id-bearing routes were covered. What the guard structurally
    # cannot see is a route addressed by a ROW ID that carries no client_id
    # anywhere — it never fires, and each of these scoped on firm_id alone.
    "/api/einvoice": (
        "assert_client_access", "_assert_record_scope",
    ),
    "/api/form-26as": (
        "assert_client_access", "_assert_upload_scope",
    ),
    # depreciate/dispose are financial WRITES that post a journal — the same
    # IDOR family as the task #241 read-side fix on depreciation-schedule, but
    # capable of moving another book's ledger rather than just reading it.
    # `_asset_in_reach` is fixed_asset_splits' resolve-then-assert guard: the asset under the firm, then `can_access_client`, one 404 for both.
    "/api/fixed-assets": (
        "assert_client_access", "can_access_client", "_asset_in_reach",
        # fixed_asset_valuations' two: the client named in the request, and an entry found under the firm; both ask `can_access_client`.
        "_of_a_client_in_reach", "_entry_in_reach",
    ),
    # analytics.py — three of the five routes build NAMED per-client lists
    # (client_name alongside revenue, cost, margin, realization rate). clients
    # was already narrowed by the M6 #6 fix; profitability and
    # revenue-vs-effort were not, and handed an unassigned Executive the
    # commercial position of the firm's entire book. Firm-level TOTALS are
    # deliberately left firm-wide in all three — they name no client, the same
    # line drawn for /api/copilot/intelligence/* and the task dashboard.
    "/api/analytics": ("effective_client_ids",),
    # intelligence.py — compliance-risk, relationship-health and
    # recommendations each emit one row PER CLIENT with client_name, and none
    # of the three services had a narrowing parameter at all. Added
    # allowed_client_ids (the F2 convention) rather than filtering in the
    # router, because compute_recommendations is built entirely from the other
    # two plus journal-suggestions — narrowing at the source covers all four.
    "/api/intelligence": ("assert_client_access", "effective_client_ids"),
    "/api/hsn": ("assert_client_access",),
    "/api/fx-reports": ("assert_client_access",),
    "/api/currencies": ("assert_client_access",),
    # ── Final batch: everything left uncovered by the sweep ────────────────
    "/api/customer-statements": ("assert_client_access",),
    "/api/party-credits": ("assert_client_access",),
    "/api/timeline": ("assert_client_access",),
    # search.py was already fully narrowed before this sweep reached it —
    # effective_client_ids plus a per-entity _in_scope helper across accounts,
    # journals, leads and engagements. Registered so it stays that way.
    "/api/search": ("effective_client_ids", "_in_scope"),
    "/api/document-intelligence-v1": ("assert_client_access",),
    # practice.py never accepts a caller-supplied client_id: it DERIVES the
    # firm's own internal practice client from firm_id server-side
    # (get_internal_client_id / provision) and every write is additionally
    # pinned to is_internal=True. That derivation IS the guard here, so it is
    # what the sweep checks — there is no id for a caller to tamper with.
    "/api/practice": ("get_internal_client_id", "provision"),
    # Routers with no client-scoped resource at all. They need an AUDITED entry
    # so their routes enter ROUTES and their EXEMPT reasons are validated; every
    # route on each is exempt below, which is the point — an exemption you have
    # to write down is different from a router nobody looked at.
    "/api/firm-hsn-rate-history": ("assert_client_access",),
    "/api/assistant": ("assert_client_access",),
    "/api/audit": ("assert_client_access",),
    "/api/scheduler": ("assert_client_access",),
    "/api/automation": ("assert_client_access",),
    "/api/onboarding": ("assert_client_access",),
    # The CLIENT PORTAL — a separate auth audience, which is why
    # require_client_access deliberately skips it (see its docstring). Staff
    # assignment scope is not the control here and could not be: the caller is
    # the client. The equivalent control is that client_id is resolved from the
    # authenticated portal MEMBERSHIP (get_current_portal_client) or from the
    # caller's own JWT (get_jwt_user) — never accepted from the request — so
    # there is no id to tamper with. That resolution is what the sweep checks.
    "/api/portal/self": ("get_current_portal_client",),
    "/api/portal/me": ("get_current_portal_client",),
    "/api/portal/dashboard": ("get_current_portal_client",),
    "/api/portal/memberships": ("get_jwt_user",),
    "/api/portal/accept-invite": ("get_jwt_user",),
}

# Routers whose endpoints are one-line delegations, with the client-scope check
# living in the service they call. Following the call is the only way to tell a
# thin-but-guarded router from an unguarded one — refusing to follow would force
# a pointless second check into the router just to satisfy a test.
#
# Bounded to the named module and two levels, so this stays a check rather than
# a whole-program analysis: endpoint → service function → the helper it calls
# (knowledge's `_load_article_or_404` is exactly that second level).
FOLLOW: dict[str, str] = {
    # Each page is a line over the service, which reads the caller's clients before anything else.
    "/api/returns-desk": "services.returns_desk_service",
    # The routes are a line each over the service, where the employee is found and the client is asked (`service.employee`).
    "/api/payroll/employee-papers": "services.employee_papers_service",
    # complete_filing is a one-line delegation to update_filing_status IN THE
    # SAME MODULE — the guard lives there, and forcing a second check into the
    # wrapper just to satisfy the sweep would be a check that means nothing.
    "/api/mca-workspace": "routers.mca_workspace",
    "/api/knowledge": "services.knowledge_service",
    # capacity_risk_forecast is the one endpoint on this prefix that does not
    # fetch: the service does, and `filter_by_client` narrows all three of its
    # reads there. Narrowing again in the router would mean the router fetching
    # — the opposite of where that belongs — so the sweep follows the call.
    # Every other /api/workload endpoint still narrows in its own body and
    # passes without this.
    "/api/workload": "services.capacity_risk_service",
    "/api/clients/{client_id}/instructions": "services.knowledge_service",
    "/api/clients/{client_id}/knowledge": "services.knowledge_service",
    # update_purchase_payment_allocations is the one route on this prefix
    # that's a genuine delegation — every other route calls
    # assert_client_access/_assert_payment_scope directly in the router.
    "/api/purchase-payments": "services.purchase_payment_service",
    # Every staff route on this prefix delegates to payment_service.
    "/api/payments": "services.payment_service",
    # copilot_chat builds its whole context through _build_firm_context IN THE
    # SAME MODULE (the mca_workspace shape above) — that is where the narrowing
    # belongs, since get_firm_context needs the identical scoping and the two
    # would otherwise drift. Verified by mutation: stripping the narrowing from
    # _build_firm_context fails BOTH endpoints' sweep entries.
    "/api/ai-copilot": "routers.ai_copilot",
}

# Endpoints whose RESOURCE has no client to scope to, with the reason. An
# exemption you have to write down and justify is a different thing from an
# endpoint nobody looked at — which is the whole point of listing them here
# rather than loosening the sweep.
EXEMPT: dict[str, str] = {
    # ── /api/assistant: whether this firm lets its AI read client books ─────
    "/api/assistant/books": "the firm's one switch (POST-B-082): it takes no client, reads no client's row and answers the same for every member of the firm.",
    # ── /api/accounting: the Schedule III vocabulary, which holds no data ────
    # A list of the captions a mapping may be set to. It reads no table, takes
    # no client_id, and returns the same words for every firm in India, because
    # they come from Schedule III to the Companies Act rather than from anybody's
    # ledger. A client guard here would have to invent a client to check.
    #
    # It exists so the mapping SCREEN stops carrying its own copy: the hardcoded
    # list had drifted in two directions, offering captions the engine could not
    # honour and spelling others differently, which is how nine live mappings
    # were being discarded. The write path that USES a caption —
    # PATCH /api/accounting/accounts/{id} — is client-guarded where it belongs.
    # ── /api/accounting: the firm's manual-journal approval rule (POST-A-456) ──
    "/api/accounting/journal-approval":
        "firms.manual_journals_need_approval is a column on FIRMS (migration 681) and both methods scope to "
        "`current_user['firm_id']`; the request names no client and none could be checked. The GET answers what the "
        "CALLER may do under the rule (their own permissions, no client's data); the PUT is rbac('settings', 'write'), "
        "a Partner's. The doors that post a journal are client-guarded where they belong.",
    # ── /api/accounting: the firm's shared chart import (POST-A-619) ──────────
    "/api/accounting/accounts/import":
        "imports into the FIRM's shared chart only (client_id NULL), as the import screen always did: the request names "
        "no client and none could be checked. It asks rbac('accounting', 'write'), the pair the single firm-level account "
        "create asks; the doors that write a client's own accounts are client-guarded where they belong.",
    # ── /api/accounting: which of the practice's shared ledgers the product posts to (POST-B-174) ──
    "/api/accounting/ledger-uses":
        "the FIRM's shared chart only (client_id NULL): the GET lists it and names no client. The PUT marks one ledger and finds it through "
        "`_account_in_reach`, which answers 404 for another firm's ledger and for one of a client the caller cannot reach.",
    # ── /api/compliance: the firm's own stages for each kind of obligation (POST-A-206) ──
    "/api/compliance/obligation-stages":
        "obligation_stage_lists holds the FIRM's words for a kind of obligation (migration 927) and has no client column; the service names "
        "`current_user['firm_id']` on every read and write. The request names no client. The PUT is rbac('settings', 'write').",
    "/api/compliance/obligation-stages/{obligation_type}":
        "the PUT of the same firm-level list, for one kind of obligation.",
    "/api/accounting/schedule-iii/captions":
        "a statutory vocabulary, not data: no table, no client_id, and the same "
        "captions for every firm. The PATCH that stores one is guarded.",
    # ── /api/accounting: the loans screen's EMI calculator (POST-A-266) ──────
    "/api/accounting/fixed-deposits/maturity":
        "arithmetic on the terms typed on the form (POST-A-266): it takes no client, reads no row and stores nothing",
    "/api/sales-invoices/classification-notice":
        "takes the boxes typed on the invoice form (POST-A-854): it takes no client, reads no row and stores nothing",
    "/api/accounting/emi":
        "arithmetic on three numbers the caller typed (principal, rate, months): it reads no table, takes no "
        "client_id and stores nothing, so there is no client to check. domain/loans/emi.py.",
    # ── /api/reconciliation: the check vocabulary, which holds no data ──────
    # What "Verify Books" checks, and what it deliberately does not. It reads
    # no table, takes no client_id, and returns the same sixteen entries for
    # every firm, because they are properties of
    # `services/reconciliation_service._CHECKS` rather than of anybody's
    # ledger. A client guard here would have to invent a client to check.
    #
    # The captions shape a third time, and the same history: the accounting tab
    # held its own `CHECK_LABEL` map of SIX against those sixteen, so a CA
    # reading a real finding on a bank reconciliation, an orphan money journal
    # or the fixed-asset register got the raw snake_case identifier. The paths
    # that touch a client's own books — POST /verify and the two run reads —
    # are client-guarded where they belong.
    "/api/reconciliation/checks":
        "the engine's own check vocabulary, not data: no table, no client_id, "
        "and the same list for every firm. POST /verify is guarded.",
    # ── /api/itr: the list of ITR forms, which is the Department's not ours ──
    # The seven forms the product can prepare, derived from `itr_json.ITRForm`
    # and paired with the committed Department schema backing each. It reads no
    # table, takes no client_id, and returns the same seven for every firm in
    # India. A client guard here would have to invent a client to check.
    #
    # Same reason as the captions above, and the same history: the filing SCREEN
    # held its own list of four while the mappings and schemas existed for all
    # seven, so a salaried (ITR-1/2) or presumptive (ITR-4) client could not
    # have a filing record created at all. POST /api/itr/filings — the path that
    # USES a form — is client-guarded where it belongs.
    "/api/itr/forms":
        "the Department's form list, not data: no table, no client_id, and the "
        "same seven for every firm. The POST that stores one is guarded.",
    # ── /api/itr: the three KINDS of return, which are the Act's not ours ────
    # s. 139(1), s. 139(5) and s. 139(8A), their windows and s. 140B's bands.
    # Pure statute over an assessment year — it reads no table, takes no
    # client_id, and answers the same for every firm in India. The s. 140B
    # figures it can be given (tax, interest, a filing date) come from the
    # CALLER and are computed on, never fetched: nothing about a client is read
    # or written. POST /api/itr/filings, which records the kind against a
    # client, is client-guarded where it belongs.
    "/api/itr/return-kinds":
        "the Act's own return kinds and windows: no table, no client_id, and "
        "the same answer for every firm. The POST that records one is guarded.",
    # ── /api/identity: the role matrix, which is about ROLES not clients ────
    # What each of the five roles can reach, straight out of
    # core/permissions.py's PERMISSIONS. It reads no table, takes no client_id,
    # and returns the same answer for every firm in the product, because the
    # matrix is a property of the CODE. A client guard here would have to
    # invent a client to check.
    #
    # It exists so the Team screen stops holding its own copy: that copy had
    # drifted in the expensive direction, showing an Executive as reaching
    # Clients and Tasks only when PERMISSIONS gives them accounting, gst,
    # income_tax, mca, report and tds besides. `rbac("team", "read")` gates it,
    # and it is explicitly not a security boundary — rbac() on each endpoint is
    # still the only thing that decides anything.
    # ── /api/team: the appraisals (POST-A-589), which are about a member, not a client ──
    # One appraisal per member per year; `team_appraisals` has no client column, a Partner (team:write) reads every member's and a
    # member reads their own through /mine, the member taken from the token. No client is named, so there is no client to check.
    "/api/team/people":
        "the names and roles of the firm's own staff, for the person a task or a lead is given to (POST-A-924): `users` has no client "
        "column and no client is named; whether the person picked can open the client is asked when they are named on its work",
    "/api/team/appraisals":
        "a member's yearly appraisal, held per member and year with no client column: team:write reads the year's; nothing names "
        "a client",
    "/api/team/appraisals/mine":
        "the caller's own appraisals, addressed from the token with no id to substitute and no client column",
    "/api/team/appraisals/{member_id}":
        "records one member's appraisal (team:write); the member is asked to be the firm's, and the row has no client column",
    "/api/identity/role-matrix":
        "the RBAC matrix itself, not data: no table, no client_id, and the "
        "same answer for every firm. Gated on team:read; rbac() on each "
        "endpoint is what actually decides access.",
    # ── /api/income-tax: the §44AB test, which reads nothing ────────────────
    # Arithmetic on figures the CALLER states — a turnover, a nature, three
    # optional cash aggregates. It opens no table, takes no client_id, and
    # returns the same answer for the same numbers whoever asks, because they
    # come out of §44AB rather than out of anybody's ledger. A client guard
    # here would have to invent a client to check.
    #
    # It exists so the Tax Audit tracker stops deciding this itself: the badge
    # under the turnover box read the NATURE OF THE ACTIVITY off the AMOUNT,
    # so a ₹60 lakh business was told a profession's threshold applied to it
    # (IT-11). The row the answer is recorded against — tax_audits — is written
    # over PostgREST under RLS, and the writes that touch it are elsewhere.
    "/api/income-tax/tax-audit/applicability":
        "a statutory test, not data: no table, no client_id, and the same "
        "answer for the same figures. The turnover it is asked about is "
        "supplied by the caller, not read from a client.",
    # ── /api/payroll: the firm's own reading of a state notification ────────
    # firm_pt_slabs has firm_id and NO client_id (migration 327), and that is
    # the whole point of it: professional tax is levied by the STATE, so the
    # slab a CA reads off the Gujarat notification is the same slab for every
    # client of that firm with staff in Gujarat. Recording it once is what makes
    # the marginal cost of the next state zero, and a client guard here would
    # have to invent a client to check.
    #
    # The figure DOES reach client data — it drives a deduction on a payslip —
    # and that path is guarded where it belongs: create_run calls
    # assert_client_access before it reads these rows.
    "/api/payroll/statutory-values":
        "firm_pt_slabs is firm property with no client_id (migration 327) — "
        "professional tax is a state levy, so one recorded slab set serves "
        "every client of the firm in that state. The run that USES it is "
        "client-guarded.",
    "/api/payroll/statutory-values/pt":
        "same table: recording and removing one state's slab set.",
    "/api/payroll/labour-welfare-fund/amounts":
        "firm_lwf_amounts is firm property with no client_id (migration 963): a State's Labour Welfare Fund as the firm read it, used for every "
        "client of the firm there. Whether a CLIENT is within it is recorded on the client-guarded route beside it.",
    # ── /api/payroll: what the three Acts say about a KIND of payment ───────
    # A pure statutory lookup (migration 331, domain/payroll/one_time_earnings):
    # "is a quarterly incentive ESI wages" is answered by ESI Act s.2(22) and
    # nothing about any client. It reads no table, takes no client_id, and
    # returns the same three booleans and the same sentence for every firm.
    # The endpoint that WRITES against a client — PUT /one-time-earnings —
    # calls assert_client_access, and so does the run that applies the rows.
    "/api/payroll/one-time-earnings/defaults":
        "a statutory lookup by kind, payment interval and month — the Code on "
        "Social Security s.2(88) from 21-11-2025, EPF Act s.2(b) and ESI Act "
        "s.2(22) before it, IT Act s.17(1). Reads no table and takes no client. The "
        "GET and PUT of the earnings themselves are client-guarded.",
    "/api/payroll/profits-in-lieu/kinds":
        "the kinds of payment in lieu of salary, what each is and the section it rests on "
        "(domain/payroll/in_lieu.py). Reads no table and takes no client: the same list for "
        "every firm. The doors that record one name their client and are guarded.",
    # A static header row and nothing else — domain/payroll/employee_import
    # .template_csv(). It reads no table, takes no client, and returns the same
    # bytes for every firm. The IMPORT it is a template for
    # (POST /employees/import) calls assert_client_access.
    "/api/payroll/employees/import-template.csv":
        "the CSV header the bulk import reads, built from a module constant. "
        "No table, no client_id, identical for every caller. POST "
        "/employees/import is client-guarded.",
    "/api/engagement-letters/templates":
        "engagement_templates has firm_id and no client_id (migration 115) — a "
        "template is firm property, reused across every client. A client guard "
        "here would have to invent a client to check.",
    "/api/engagement-letters/templates/{template_id}":
        "same table, addressed by id.",
    "/api/workflows/templates":
        "workflow_templates has firm_id and nothing else (migration 068) — a "
        "template is the DEFINITION of a workflow, firm property. The RUNS "
        "(workflow_instances) carry the client, and those are guarded.",
    "/api/workflows/templates/{template_id}":
        "same table, addressed by id.",
    "/api/workflows/templates/{template_id}/toggle":
        "same table: enabling or disabling a firm-level definition.",
    "/api/workflows/templates/{template_id}/archive":
        "same table: archiving a firm-level definition (POST-A-200).",
    "/api/workflows/templates/{template_id}/restore":
        "same table: restoring a firm-level definition (POST-A-200).",
    "/api/workflows/templates/{template_id}/duplicate":
        "same table: a copy of a firm-level definition, in the same firm (POST-A-200).",
    "/api/workflows/builder-options":
        "what the workflow builder may offer, and which of the six starter definitions the firm has installed: "
        "workflow_templates rows with firm_id and no client (POST-A-200).",
    "/api/workflows/starters/install":
        "installs the six starter DEFINITIONS into workflow_templates, firm property with no client (POST-A-200).",
    "/api/workflows/schedules":
        "workflow_schedules has firm_id and nothing else (migration 068) — when "
        "a firm-level definition runs, not who it runs for.",
    "/api/workflows/schedules/{schedule_id}":
        "same table, addressed by id.",
    "/api/workflows/schedules/{schedule_id}/toggle":
        "same table, addressed by id.",
    "/api/workflows/analytics":
        "firm-wide operational aggregates — counts, success rates and template "
        "names. No client identifier is returned, and the per-template "
        "breakdown is over firm-level definitions.",
    "/api/lifecycle/leads":
        "leads has a firm_id and no client_id (migration 059) — a lead is not "
        "yet a client, so there is no assignment to check against. It has a scope "
        "of its own (POST-B-035): its assignee's or its creator's, "
        "core.authz.can_see_lead, held by test_a_lead_is_its_assignees_or_its_creators.",
    "/api/lifecycle/leads/{lead_id}":
        "same table, addressed by id.",
    "/api/tasks/transitions":
        "the status machine itself (which status a task may move to from each), a constant of the product. No row, no client "
        "and no figure derived from either: the screens read it to offer only the moves the server will accept (POST-A-227).",
    "/api/gst/classify":
        "classifies transaction rows the CALLER supplied into GST buckets. "
        "TransactionClassifyRequest has no client_id — nothing to check.",
    "/api/gst/gstr1/build":
        "builds the GSTR-1 JSON payload from classified rows in the request "
        "body. GSTR1Request has no client_id. The FROM-BOOKS variant, which "
        "reads a client's ledger, is guarded.",
    "/api/gst/gstr3b/compute":
        "computes GSTR-3B from figures in the request body. GSTR3BRequest "
        "has no client_id; the from-books variant is guarded.",
    "/api/gst/validate/gstr1":
        "runs the CGST §37 validators over a payload in the request body. "
        "No client_id, no stored data read.",
    "/api/gst/validate/gstr3b":
        "same, for CGST §39.",
    "/api/task-templates":
        "task_templates has a nullable firm_id and no client_id (migration "
        "063; NULL = shared system template). A template is the firm's "
        "reusable task definition — the same pattern as engagement and "
        "workflow templates, both already exempt. The one endpoint that "
        "names a client, /{template_id}/instantiate, IS guarded.",
    "/api/task-templates/{template_id}":
        "same table, addressed by id. Covers GET, PUT and DELETE; the "
        "system-template write protection (403 on firm_id NULL) is the "
        "router's own concern, not a client-scope one.",
    "/api/relationships/entities":
        "`entities` has a firm_id and NO client_id (migration 059). An entity "
        "is a person or company the firm knows about, and it is deliberately "
        "shared across clients — that sharing is what makes cross-client "
        "match detection possible at all. It can also exist with no roles "
        "yet. It IS traceable to clients through entity_roles, and whether "
        "the register itself should be narrowed that way is a product "
        "decision recorded in the audit doc, not a mechanical one. The "
        "ROLES returned by /entities/{entity_id} ARE narrowed.",
    "/api/relationships/entities/{entity_id}":
        "same table, addressed by id. EXEMPT is keyed by path, so this one "
        "entry covers both the PATCH and the GET. The PATCH edits the "
        "firm-level entity itself and has no client to check. The GET also "
        "returns the entity's ROLES, which do name clients — those ARE "
        "narrowed with filter_by_client, and because this exemption would "
        "let the endpoint pass either way, the narrowing is pinned by a "
        "runtime test rather than by the sweep.",
    "/api/relationships/relationships":
        "`entity_relationships` is an edge between two entities (migration "
        "059) and has no client column. The entities at both ends are "
        "firm-level; the edge cannot be more client-scoped than its ends.",
    "/api/relationships/entity-to-entity":
        "`entity_to_entity_relationships` (migration 156) — holding, "
        "subsidiary, associate and JV edges between firm-level entities. "
        "Companies Act §2(87)/§2(6). Same reasoning, no client column.",
    "/api/tds/compute-amount":
        "a calculator: section + amount in, rate + TDS in paise out. The "
        "request model has no client_id at all — there is nothing to check "
        "and no client data touched.",
    "/api/tds/sections":
        "the statutory TDS rate table for a financial year (domain/tds/"
        "section_rates.py). Reference data from the IT Act, identical for "
        "every firm and every client.",
    "/api/itr/loss-types":
        "the carry-forward period per loss type — §72(3) eight assessment "
        "years, §73(4) FOUR, §74(2) and §71B eight (domain/income_tax/"
        "loss_carry_forward.py). Reference data from the IT Act, identical for "
        "every firm and every client, served so the form holds no vocabulary "
        "and no period. Same shape as /api/tds/sections above; the request "
        "model has no client_id to check.",
    # billing.py: every endpoint requires Partner (PERMISSIONS["billing"] is
    # Partner-only), the sole firm-wide role — these nine paths have no
    # client_id in the request at all (verified by
    # test_no_exemption_covers_a_resource_that_does_carry_a_client below).
    "/api/billing/preview-run":
        "dry run across the firm's due schedules — no client_id in the "
        "request. Partner-only router; same reasoning as list_schedules.",
    "/api/billing/run":
        "firm-wide batch: generate drafts for every due schedule. No single "
        "client_id addressed — the firm-wide-capability pattern used "
        "elsewhere in the sweep (e.g. task-recurring's /run), except here "
        "RBAC already restricts the caller to Partner rather than needing a "
        "403 of its own.",
    "/api/billing/ar-aging":
        "firm-wide AR aging aggregate. No client_id in the request.",
    "/api/billing/collections/dashboard":
        "firm-wide collections KPIs. No client_id in the request.",
    "/api/billing/collections/sweep":
        "firm-wide batch: recompute aging on every open invoice. No single "
        "client addressed, same reasoning as /run above.",
    "/api/billing/collections/flag-followups":
        "firm-wide batch over the practice's OWN fee ledger. No client_id in "
        "the request, and none is possible: it is scoped to "
        "firms.internal_client_id and answers nothing where that is NULL.",
    "/api/billing/collections/reminder-settings":
        "firm-level policy (GET and PUT) — cadence/cap/attach-PDF for the "
        "whole firm. No client_id in the request.",
    "/api/billing/sac-options":
        "the fixed list of service codes a practice's fee may be billed "
        "under (domain/billing/practice_sac.py, POST-A-606). It reads no "
        "table and no client; no client_id in the request.",
    "/api/billing/staff-cost-rates":
        "firm-level staff HR data (list), not client data. No client_id in "
        "the request.",
    "/api/billing/staff-cost-rates/{user_id}":
        "same table, addressed by a STAFF user_id — not a client — for the "
        "write side.",
    # practice_management-11 — what an hour of each PERSON bills at. Firm-level
    # staff data like the cost rates beside it: no client_id anywhere in the
    # request, Partner-only (billing:read / billing:write) through rbac().
    "/api/billing/staff-billable-rates":
        "firm-level staff billing rates (list), not client data. No client_id in "
        "the request; billing:read is Partner-only.",
    "/api/billing/staff-billable-rates/{user_id}":
        "same column, addressed by a STAFF user_id — not a client — for the write "
        "side; the firm filter is on the UPDATE so another firm's member matches "
        "no row.",
    "/api/copilot/suggestions":
        "GLOBAL/CLIENT/COMPLIANCE_SUGGESTED_QUESTIONS are hardcoded prompt "
        "lists in models/ai_copilot.py — no client_id in the request, no "
        "stored data read.",
    # platform.py — the platform OWNER's cross-tenant admin surface, not a
    # firm member's. Every endpoint reads/writes only firms/users rows via
    # get_service_supabase() and is gated by require_platform_admin(_mfa)
    # from core.platform_auth, a separate system from core.authz entirely.
    # GET and DELETE /firms/{firm_id} share this path (soft delete); the
    # HARD delete lives at its own /permanent path.
    "/api/platform/me":
        "UI gating only — returns whether the caller is a platform admin. "
        "Touches no table at all.",
    "/api/platform/activity":
        "the platform owner's own sign-in and action log (`platform_audit`): rows about firms and platform "
        "administrators, never about a client, read by the platform list alone.",
    "/api/platform/stats":
        "firm-count/user-count/client-count TALLIES across the whole "
        "platform — the platform owner's dashboard, not scoped to any one "
        "firm's clients let alone one staff member's assignments.",
    "/api/platform/firms":
        "lists every firm on the platform with per-firm user/client counts. "
        "firms has no client_id — it IS the tenant boundary, one level "
        "above a client.",
    "/api/platform/firms/{firm_id}":
        "same table, addressed by id. Covers GET (firm detail) and DELETE "
        "(soft delete) — both act on the firm row itself, never a client.",
    "/api/platform/firms/{firm_id}/users":
        "lists a firm's staff (name/email/role/status) — users has a "
        "firm_id, not a client_id. Staff roster, not client data.",
    "/api/platform/firms/{firm_id}/suspend":
        "flips firms.is_active — a firm-level operational flag.",
    "/api/platform/firms/{firm_id}/unsuspend":
        "same field, the reverse operation.",
    # The immediate hard delete at /firms/{firm_id}/permanent was replaced on 3-12-2026 by a request, a 24-hour wait and a
    # confirmation (POST-B-350); the four routes below act on the firm, or on a request about the firm, never on a client.
    "/api/platform/firms/{firm_id}/purge-requests":
        "asks for the firm itself to be deleted permanently (it waits 24 hours): the firm IS the unit being removed, there is no "
        "narrower client to scope this to.",
    "/api/platform/purge-requests":
        "lists the platform's own permanent-delete requests (`platform_purge_requests`), rows about firms, never about a client.",
    "/api/platform/purge-requests/{request_id}/cancel":
        "cancels one of those requests: a row about a firm, never a client.",
    # The list of GST rates copied from the notifications (POST-B-107, migration 976): one list for every firm, ticked by a platform administrator. It has neither
    # firm_id nor client_id, so there is no client to scope any of these to.
    "/api/platform/gst-rates":
        "reads the list of rates, and adds one entry typed from a notification: a row of the law's, of no firm and no client.",
    "/api/platform/gst-rates/mark":
        "ticks entries of that list as read against the notification.",
    "/api/platform/gst-rates/{entry_id}":
        "takes away an entry nobody has ticked.",
    "/api/platform/gst-rates/{entry_id}/end":
        "records the day a later notification ended an entry.",
    "/api/platform/gst-rates/{entry_id}/settle":
        "records which of two readings of an entry the text settles.",
    # The central list of due-date extensions (POST-B-324, migration 803): one list for every firm, written from the repository when
    # the API starts (POST-A-653) and only read here. An entry names an obligation type, the periods and the states it covers, never
    # a client; the obligations it moves are every firm's, moved by the database function, not by this route.
    "/api/platform/purge-requests/{request_id}/confirm":
        "carries out a request after its wait via platform_purge_firm: the firm IS the unit being removed, there is no narrower "
        "client to scope this to.",
    "/api/year-end/mappings":
        "account_group_mappings has firm_id and no client_id at all "
        "(grepped the whole file) — a firm's mapping of its own chart of "
        "accounts to Schedule III line items is firm-wide configuration, "
        "identical across every client, the same reasoning as "
        "task-templates/engagement-templates/workflow-templates. Covers "
        "GET and POST, which share this path.",
    "/api/year-end/mappings/bulk":
        "same table, the bulk-upsert variant.",
    "/api/year-end/mappings/defaults":
        "same table — the per-account_type default suggestions, read-only. "
        "It used to auto-initialize the whole firm's mappings from its chart "
        "of accounts on a GET; that write is gone, because the classification "
        "is derived on every read now and freezing it detached the year-end "
        "statements from the CA's own Schedule III decisions.",
    "/api/clients":
        "shared by GET list_clients and POST create_client. create_client "
        "makes a brand-new client — there is no existing client_id to check "
        "assignment against. list_clients already narrows via "
        "effective_client_ids (pre-existing, marked 'M2: assignment scope' "
        "in the code) — real coverage, just not visible to this path-level "
        "check since POST shares the path and this test picks one winner per "
        "path. The row-addressed siblings ({client_id}, {client_id}/archive, "
        "{client_id}/restore) are guarded via _assert_firm and are NOT "
        "exempt — this entry covers only the bare '/api/clients' path.",
    # dsc.py — dsc_records has firm_id and no client_id column at all
    # (migration 014). Covers GET (list) and POST (create), which share
    # this path.
    "/api/dsc":
        "dsc_records has a firm_id and NO client_id column (migration 014) "
        "— a Digital Signature Certificate belongs to the firm (a partner, "
        "staff member, or the firm's own token), not to any client's book. "
        "Covers GET (list_dsc) and POST (create_dsc), which share this path.",
    "/api/dsc/{dsc_id}":
        "same table, addressed by id. Covers PATCH (update_dsc) and DELETE "
        "(delete_dsc).",
    "/api/dsc/{dsc_id}/renew":
        "same table, the renew (extend expiry) operation.",
    # hsn.py — whether a cess typed on a document can still apply on its date (POST-A-764).
    "/api/hsn/rate-list":
        "Takes HSN and SAC codes, a date and goods or services, and answers from gst_rate_list: the notifications' own entries, one list for every firm "
        "(migration 976). It names no client and reads no row of one.",
    "/api/hsn/cess-in-force":
        "Takes a date, the lines' HSN codes and sale or purchase, reads no row and names no client: the answer is the notifications' "
        "alone (domain/gst/cess_in_force).",
    # firm_hsn_library.py — firm_hsn_library has firm_id and no client_id
    # column at all (migration 179), firm-wide by design per the module's
    # own docstring.
    "/api/firm-hsn-library/":
        "firm_hsn_library has a firm_id and NO client_id column (migration "
        "179) — the firm's own HSN/SAC code library is firm-wide by "
        "design, shared across every client the firm serves (see the "
        "module docstring). Covers GET (list_library) and POST (add_code), "
        "which share this path.",
    "/api/firm-hsn-library/rate-check":
        "the firm's own library, which has no client_id, set beside the notifications' list of rates: no client is named and none is read.",
    "/api/firm-hsn-library/bulk":
        "same table, the bulk-import variant.",
    "/api/firm-hsn-library/bulk-delete":
        "same table, the bulk permanent-delete variant.",
    "/api/firm-hsn-library/{library_id}":
        "same table, addressed by id. Covers PATCH (update_code) and "
        "DELETE (retire_code).",
    "/api/firm-hsn-library/{library_id}/purge":
        "same table, the permanent-delete-once-unused operation.",
    # branding.py — firm Branding/Invoice Settings/Invoice Templates/Email
    # Templates, all under /api/settings. Grepped the whole file: no
    # client_id anywhere. Firm-level configuration, applied uniformly
    # across every client — same reasoning as task/engagement/workflow
    # templates and year-end mappings, all already exempt above.
    "/api/settings/branding":
        "firm_branding has a firm_id and no client_id (repositories/"
        "branding_repository.py, grepped) — the firm's own logo/colours/"
        "font, applied to every document it issues. Covers GET "
        "(get_branding) and PUT (upsert_branding).",
    "/api/settings/branding/logo":
        "same resource, the logo-upload endpoint.",
    "/api/settings/invoice-settings":
        "firm invoice numbering/bank-details configuration — firm-level, "
        "no client_id. Covers GET and PUT.",
    "/api/settings/invoice-templates":
        "firm-level invoice template DEFINITIONS (layout/font choices), "
        "reused across every client's invoices — no client_id. Covers GET "
        "(list) and POST (create).",
    "/api/settings/invoice-templates/{template_id}":
        "same table, addressed by id. Covers PATCH (update) and DELETE.",
    "/api/settings/invoice-templates/{template_id}/set-default":
        "same table, the set-default operation.",
    "/api/settings/invoice-templates/{template_id}/unset-default":
        "same table, the unset-default operation (sweep-settings-hub-1-06) — "
        "a firm returning its own invoices to the built-in layout.",
    "/api/settings/email-templates":
        "firm-level email template DEFINITIONS (subject/body per "
        "template_type), reused across every client's correspondence — no "
        "client_id. Covers GET (list) and POST (upsert).",
    "/api/settings/email-templates/{template_id}":
        "same table, addressed by id. Covers PATCH (update) and DELETE.",
    # time_tracking.py — the two "my own" endpoints. Addressed by the
    # caller's own user_id, not a client; there is no OTHER staff member's
    # data being read, so there is nothing for an assignment check to gate.
    "/api/time-entries/summary/me":
        "addressed by the caller's own user_id, not a client — my_summary "
        "aggregates only entries the caller logged "
        "(time_tracking_repo.get_summary(firm, current_user['id'], first, last), "
        "summed by time_entry_summary, migration 586). The "
        "by_client breakdown in the response reflects the caller's OWN "
        "work, never another staff member's assigned book.",
    "/api/time-entries/running/me":
        "same reasoning — addressed by the caller's own user_id "
        "(find_running(user_id=current_user['id'])), returns only the "
        "caller's own currently-running timer, never another staff "
        "member's.",
    # identity.py — staff administration. `users`/`login_events` have a
    # firm_id and NO client_id column (migrations 003/085) — every route
    # manages STAFF accounts, not clients.
    "/api/identity/users":
        "users has a firm_id and NO client_id (migration 003) — a staff "
        "roster, not client data. Covers GET (list_users) and POST "
        "(create_user).",
    "/api/identity/users/{user_id}/role":
        "same table, addressed by a STAFF user_id — not a client.",
    "/api/identity/users/{user_id}/suspend":
        "same table, addressed by a staff user_id.",
    "/api/identity/users/{user_id}/reactivate":
        "same table, addressed by a staff user_id.",
    "/api/identity/users/{user_id}":
        "same table, addressed by a staff user_id: DELETE removes a member who "
        "never signed in (POST-A-705), and its cascades (migrations 022, 403, "
        "450) are the member's own assignments, ticks and mail choices.",
    "/api/identity/users/{user_id}/force-logout":
        "same table, addressed by a staff user_id.",
    "/api/identity/users/{user_id}/login-history":
        "login_events has a firm_id and NO client_id (migration 085) — a "
        "staff member's own sign-in history, addressed by their user_id.",
    "/api/identity/force-logout-all":
        "firm-wide batch: revokes every staff member's sessions. No "
        "client_id in the request or touched table.",
    "/api/identity/login-history":
        "same table as above, the firm-wide feed (GET, no id).",
    "/api/identity/accept-invite":
        "completes a staff invite from a server-issued token — identity is "
        "established from the verified JWT and the pre-created invite row, "
        "never a client_id.",
    "/api/identity/accept-invite/session":
        "opens a sign-in for a staff invitation's own address from its "
        "server-issued token (POST-A-445). `users` has no client_id column.",
    "/api/identity/users/{user_id}/resend-invite":
        "same table, addressed by a staff user_id: a fresh invitation token "
        "for a member who has not joined (POST-A-445).",
    "/api/identity/login-event":
        "records the CALLER's own sign-in/sign-out event. No client_id.",
    "/api/identity/session-seen":
        "a tab says the CALLER's own session is in use (POST-A-486): the session is the verified token's, `login_sessions` has a "
        "firm_id and a member and NO client_id (migration 765).",
    "/api/identity/my-devices":
        "the CALLER's own live sessions, addressed from the verified token: no id of anybody else is taken (POST-A-486). "
        "`login_sessions` has no client_id.",
    "/api/identity/sign-out-other-sessions":
        "the caller acting on their OWN login: ends their other sessions and keeps this one. No id is taken and no client_id exists "
        "on `users` or `login_sessions` (POST-A-486).",
    "/api/identity/users/{user_id}/removal":
        "what still names one STAFF member before a Partner takes them off the team (POST-A-924): counts only, no client named, and "
        "team:write is a Partner's, who reaches every client; the member is checked against the caller's firm (`_get_member`)",
    "/api/identity/users/{user_id}/devices":
        "one STAFF member's live sessions, addressed by their user_id and checked against the caller's firm (`_get_member`): "
        "`login_sessions` has no client_id (POST-A-486).",
    "/api/identity/devices":
        "who in the firm is signed in on which devices now: a staff roster, `login_sessions` has a firm_id and NO client_id "
        "(POST-A-486).",
    "/api/identity/me":
        "the caller's own display name, addressed from the verified token — "
        "there is no user_id parameter, let alone a client_id. `users` has a "
        "firm_id and no client_id column (migration 003).",
    "/api/identity/permissions":
        "returns the caller's own role and its resource:action map, resolved "
        "against the caller's own overrides already on the verified principal. "
        "Reads no table at all, so there is no client row to scope.",
    "/api/identity/permission-vocabulary":
        "the list of (resource, action) pairs that EXIST, derived from the "
        "static PERMISSIONS matrix in core/permissions.py. Reads no table at "
        "all and is the same answer for every firm, let alone every client.",
    "/api/identity/users/{user_id}/permissions":
        "one staff member's access grid (migration 403). `user_permissions` "
        "has firm_id and user_id and NO client_id column — access is per "
        "person per module, and which CLIENTS that person may touch is a "
        "different question answered by user_client_assignments. Both GET and "
        "PUT share this path; the member is resolved through _get_member, "
        "which refuses a user_id belonging to another firm.",
    # accounting.py — the two firm-level path groups.
    "/api/accounting/year-lock":
        "firms.locked_financial_years (migration 136) is a firm-level "
        "financial-year lock, no client_id — the whole firm's books lock "
        "together for a given FY. Covers GET (get_year_lock) and POST "
        "(set_year_lock, Partner-only), which share this path.",
    "/api/accounting/year-lock/pin-reset":
        "firm_lock_pins holds ONE PIN for the whole firm (migration 480), no client_id: resetting a forgotten PIN "
        "(POST-B-335) is a firm-level act behind accounting approve and a fresh authenticator code.",
    # approvals.py — every route, approval_requests has no client_id column
    # at all (migration 083). See the AUDITED entry above for the full
    # reasoning; each entry below just names the path it covers.
    "/api/approvals":
        "approval_requests has a firm_id and NO client_id column (migration "
        "083) — a governance request is a firm object. Covers GET "
        "(list_approvals) and POST (create_approval), which share this path.",
    "/api/approvals/access-requests":
        "same table. A member of staff asks for one permission for "
        "THEMSELVES (POST-A-543): the stored request names the caller and a "
        "permission pair, never a client, and what may be asked for and by "
        "whom is services/access_request_service.prepare.",
    "/api/approvals/access-requests/mine":
        "same table, filtered to the rows the CALLER raised "
        "(approval_repo.by_requester): the asker's own requests for access "
        "and nobody else's.",
    "/api/approvals/types":
        "the static REQUEST_TYPES tuple. No stored data read at all.",
    "/api/approvals/client-requests":
        "same table. A member of staff asks for a client by the NAME they write (POST-B-043) and is never told whether the firm has it: no client is read, "
        "and who may ask is services/client_access_request_service.prepare.",
    "/api/approvals/client-requests/mine":
        "same table, filtered to the rows the CALLER raised (approval_repo.by_requester), with what became of each.",
    "/api/approvals/{request_id}/reject":
        "same table, the reject transition (Partner-only, MFA-guarded).",
    "/api/approvals/{request_id}/cancel":
        "same table, the cancel transition (requester or Partner only, "
        "enforced by services/approval_service.cancel).",
    # income_tax.py — stateless calculators. None of their request models
    # carry a client_id; nothing is persisted or read from a table. (The
    # compute route itself left this list in POST-A-073: it now takes the
    # client being computed so a brought-forward loss named by its record can
    # be read, and it asserts access to that client.)
    "/api/income-tax/hra/compute":
        "plain scalar query params (basic/hra/rent/is_metro) — Section "
        "10(13A) exemption math, nothing stored or read.",
    "/api/income-tax/financial-years":
        "the financial years this build holds rate tables for "
        "(domain.income_tax.statutory_rates.RATES_BY_FY) — a property of the "
        "software, identical for every firm and client, no stored data read.",
    "/api/income-tax/assessee-kind":
        "a pure lookup on the entity-type STRING the caller supplies — "
        "'Private Limited' is a domestic company, 'Proprietorship' is an "
        "individual, a Trust is refused — identical for every firm and client, "
        "no stored data read and no client named.",
    "/api/income-tax/capital-gains/cii-table":
        "the statutory Cost Inflation Index table (Section 48 2nd proviso) "
        "— identical for every firm and client, no stored data read.",
    "/api/banking/account-types":
        "the five kinds of bank account this product supports, out of "
        "domain/banking/account_kind.ACCOUNT_TYPES — a vocabulary, identical "
        "for every firm and client, no stored data read and no client named. "
        "Served so the account form holds no second copy: the type decides "
        "whether the account's ledger is an Asset or a Liability, and for a "
        "credit card which way up its balance reads.",
    "/api/banking/gst-facts":
        "the clauses of CGST Act s.17(5) and GSTR-3B Table 3.2's three "
        "recipients, out of domain/gst/bank_charge_gst — a vocabulary, "
        "identical for every firm and client, no stored data read and no "
        "client named. Served so the posting drawer holds no second copy "
        "(POST-A-615).",
    "/api/income-tax/capital-gains/sections":
        "the four sections of the s.54 family and what each one reaches, out "
        "of domain/income_tax/reinvestment_exemption.RULES — statutory "
        "reference data, identical for every firm and client, no stored data "
        "read and no client named. Served so the screen holds no second copy "
        "of the vocabulary.",
    "/api/income-tax/section-32/appendix-i":
        "the common blocks of Appendix I to the Income-tax Rules 1962 with their item and rate, held in domain/income_tax/section_32 "
        "from the stored Rules — reference data, identical for every firm and client, no stored data read and no client named. "
        "Offered to the block register as a choice the CA confirms (POST-A-634).",
    "/api/income-tax/section-32/itr-rows":
        "the rows of Schedule DPM and DOA of the return a section 32 block can be declared on, read out of the Department's committed ITR "
        "schemas by domain/income_tax/itr_depreciation_rows — reference data, identical for every firm and client, no stored data read and "
        "no client named. Served so the section 32 screen holds no list of rows or rates of its own (POST-A-070).",
    "/api/income-tax/capital-gains/compute":
        "ComputeCapitalGainsRequest has no client_id — a stateless "
        "estimator, does not persist anything (unlike POST /capital-gains, "
        "which does and is guarded).",
    "/api/income-tax/advance-tax/compute":
        "ComputeAdvanceTaxRequest has no client_id — a stateless Section "
        "234C interest estimator, does not persist anything (unlike POST "
        "/advance-tax, which does and is guarded).",
    "/api/income-tax/interest/234ab":
        "ComputeSection234ABRequest has no client_id — the §234A/§234B "
        "companions to the §234C estimator above, and stateless in the same "
        "way. It takes the three FACTS that decide the §139(1) due date "
        "(entity type, audit engagement, §92E report) rather than a client to "
        "read them from, so no row is touched: "
        "compliance_obligation_service.itr_due_date_for_client is pure.",
    "/api/income-tax/presumptive/44ad":
        "Compute44ADRequest has no client_id — §44AD presumptive income over "
        "caller-supplied turnover figures, nothing stored or read.",
    "/api/income-tax/presumptive/44ada":
        "Compute44ADARequest has no client_id — §44ADA presumptive income "
        "over caller-supplied receipts, nothing stored or read.",
    "/api/income-tax/presumptive/44ae":
        "Compute44AERequest has no client_id — §44AE presumptive income over "
        "a caller-supplied list of goods carriages, nothing stored or read.",
    "/api/income-tax/itr/field-placements":
        "ITRFieldPlacementsRequest has no client_id — it maps caller-supplied "
        "figures onto the Department's own committed schema paths and rounds "
        "them to rupees. The mapping is a property of the SOFTWARE, identical "
        "for every firm and client; no row is read and no file is produced.",
    # compliance.py (sharing the /api/compliance prefix with compliance_ops.py
    # — see the AUDITED comment) — the one stateless route.
    "/api/compliance/due-dates/calculate":
        "plain year/month query params — GST/ITR due-date math (CGST Act "
        "§§37/39), no client_id, nothing stored or read.",
    "/api/compliance/statutory-calendar":
        "a row count and nothing else — the firm's general statutory calendar for the home page (POST-A-635), the next GST, TDS, "
        "advance-tax, GSTR-9 and ITR dates from India's today. It names no assessee and reads no row; a date that depends on a "
        "client's facts says which case it shows, and each client's own dates are on the Deadlines list.",
    "/api/compliance/payroll-deposit-due-dates/fy":
        "a financial-year label and nothing else — the same arithmetic as the "
        "per-month route below, for all twelve wage months at once because the "
        "firm-level payroll report is a whole-year calendar. Names no assessee "
        "and reads no row.",
    "/api/compliance/payroll-deposit-due-dates":
        "a year and a month and nothing else — the three statutory deposits a "
        "payroll month gives rise to (EPF Scheme para 38(1), ESI reg. 31, "
        "IT Rule 30(2)) and the four TDS return dates of its financial year "
        "(Rule 31A(2)). It names no assessee and reads no row; the same shape "
        "as /due-dates/calculate above, and exempt for the same reason. It "
        "exists because the two payroll calendars in apps/web were computing "
        "these in the browser and getting them wrong (PAY-19).",
    "/api/compliance/obligation-names":
        "no parameters at all — the fixed list of what each obligation key is called on a screen (POST-A-687), a property of the "
        "SOFTWARE, identical for every firm and client. It names no assessee and reads no row.",
    "/api/compliance/reopenable-types":
        "no parameters at all — the fixed list of obligation types the reopen door accepts and the limit on a reason, a property "
        "of the SOFTWARE, identical for every firm and client. It names no assessee and reads no row; the door it describes "
        "(POST /obligations/{id}/reopen) resolves the row and asserts its client.",
    "/api/compliance/tax-audit-due-dates":
        "a financial-year label and nothing else — IT Act §44AB Explanation "
        "(ii) arithmetic (the specified date is one month before the §139(1) "
        "date). It names no assessee, reads no row and states its own premise "
        "that §44AB applies; whether it does is a turnover question this app "
        "does not hold, and /api/compliance/itr-due-date is the client-scoped "
        "endpoint that answers per assessee.",
    # engagement_sign_public.py — see the AUDITED entry above for the full
    # reasoning (public token-bearer flow, no firm-staff caller at all).
    "/api/public/engagement-letters/{token}":
        "public, token-scoped (view_letter) — no firm-staff user, no "
        "core.authz applicable. Every query is constrained to the single "
        "engagement the unguessable sign_token resolves to.",
    "/api/public/engagement-letters/{token}/sign":
        "same token-scoped flow, the recipient's electronic acceptance "
        "(IT Act 2000 §10A).",
    "/api/public/engagement-letters/{token}/reject":
        "same token-scoped flow, the recipient's decline.",
    # payments.py — the one PUBLIC route on this prefix (see the AUDITED
    # entry above for the full reasoning).
    "/api/payments/webhook/{provider}":
        "the payment gateway's callback — a gateway cannot authenticate as "
        "a firm-staff user, so there is no current_user for a client-"
        "assignment check to run against. Protected instead by provider "
        "signature verification, replay protection (unique "
        "provider_event_id) and idempotency, all inside payment_service.",
    # risks.py — the two firm-wide aggregates were exempt here until POST-A-054:
    # /api/risks/stats and /api/risks/firm/score now narrow to the caller's own
    # clients (effective_client_ids) like the rest of the router, so neither is
    # an exemption any more.
    # notifications.py — the recipient-owned routes. Every one is already "
    # scoped by user_id=the caller's own id, which is STRICTLER than a
    # client-assignment check: they read and write only the caller's own
    # inbox, never another staff member's.
    "/api/notifications/read-all":
        "marks the CALLER's own notifications read (mark_all_read("
        "user_id=caller)). Touches no other user's row and names no client.",
    "/api/notifications/{notification_id}/read":
        "addressed by id but scoped by firm_id AND user_id=the caller, so it "
        "can only ever transition the caller's own notification — a stricter "
        "gate than client assignment, not a looser one.",
    "/api/notifications/{notification_id}/archive":
        "same table, same recipient scoping, the archive transition.",
    # practice_management-03 — the caller's OWN mail settings and record. There
    # is no user id to pass (the caller is always the subject), no client is
    # named, and nothing per-client is returned: a stricter scope than
    # client assignment, for the reason the recipient-owned routes above give.
    "/api/notifications/email-preferences":
        "the caller's own per-event email switches (user_notification_"
        "preferences, keyed on the caller's own user id). No client_id, no "
        "other user's row is reachable, and the GET and the PUT share this path.",
    "/api/notifications/email-log":
        "the mails sent to the CALLER (recipient_user_id = the caller). It "
        "records an event type and what it was about by id, names no client "
        "and returns no other person's row.",
    # workload.py — the capacity configuration pair.
    "/api/workload/capacity":
        "user_capacity has a firm_id and a STAFF user_id, and no client_id "
        "column at all (migration 066) — how many hours a week a staff "
        "member can work is a property of that person, not of any client's "
        "book. Covers GET (list_capacity) and PUT (set_capacity), which "
        "share this path.",
    # POST-A-212. The practice's own statement of how many minutes one filing of a kind takes: firm and an obligation TYPE, no client_id
    # anywhere (migration 671). Covers PUT (set) and DELETE (clear), which share this path; its GET also lists the calendar's types and
    # narrows that read with filter_by_client.
    "/api/workload/obligation-estimates":
        "compliance_effort_estimates has a firm_id and a kind of filing, and no client_id column: how long one GSTR-3B takes in this "
        "practice is a property of the practice, not of any client's book.",
    # POST-A-068. The filing season reads and runs for the caller's OWN clients; the narrowing is in the service
    # (services/filing_season_service: filter_by_client on the list, effective_client_ids on the run, both asked before any row is
    # read or computed), so no client id arrives for the route to assert.
    "/api/itr/season":
        "the list is the caller's own clients: services/filing_season_service narrows it with filter_by_client before counting a row, and a "
        "test drives an assigned-only caller. There is no client_id on the request to assert.",
    "/api/itr/season/compute":
        "each chosen client is checked against effective_client_ids inside services/filing_season_service before its snapshot is read or "
        "anything is computed, and one outside the caller's book is answered 'not your client'. The ids arrive as a list, which a single "
        "assert_client_access cannot judge.",
    # analytics.py — the two routes that aggregate over STAFF, not clients.
    # intelligence.py — the one route built on the workload engine.
    "/api/intelligence/workload-insights":
        "overloaded/idle team members and the unassigned backlog COUNT, keyed "
        "by staff user_id. Names staff, never a client.",
    # firm_hsn_rate_history.py — the firm's own HSN rate-change log.
    "/api/firm-hsn-rate-history/":
        "firm_hsn_rate_history has firm_id + firm_hsn_library_id and NO "
        "client_id column (migration 181) — a rate version is a property of "
        "the FIRM's HSN library entry, shared across every client that uses "
        "that code. Same reasoning as /api/firm-hsn-library itself. Covers GET "
        "(list_history) and POST (add_rate_version), which share this path.",
    "/api/firm-hsn-rate-history/resolve":
        "same table, resolves the rate version in force on a given date.",
    "/api/firm-hsn-rate-history/{rate_history_id}":
        "same table, addressed by id.",
    # ⚠️ assistant.py WAS EXEMPT HERE AND IS NOT ANY MORE (Phase 3a-7).
    # The exemption read: "a stateless Groq passthrough over a static
    # SYSTEM_PROMPT — it loads no client data at all. Its request model carried
    # a client_id field that nothing read; that dead field was REMOVED in this
    # phase, because this router has no mount-level client guard and a dead
    # client_id is a trap for whoever wires it up later."
    #
    # Every clause of that has changed. The field is back, it is read, the
    # router IS mount-guarded (`_CLIENT_GUARD` in main.py, whose
    # `require_client_access` inspects a JSON POST body), and the handler calls
    # `assert_client_access` itself. So the route is guarded rather than
    # exempt, and it stays in the AUDITED map above with that guard named —
    # which is what `test_no_exemption_covers_a_resource_that_does_carry_a_client`
    # noticed the moment the handler first mentioned client_id. That test is
    # the reason this exemption could not quietly outlive its reason.
    # `tests/test_the_copilot_only_sees_a_client_you_may_see.py` pins both
    # checks, each with its own negative control.
    # audit.py / scheduler_status.py / automation.py / onboarding.py —
    # firm-level operations, none of which name a client.
    "/api/audit":
        "the firm's own audit log (audit_log has firm_id and actor user_id, "
        "no client_id) — who did what in this firm's admin surface.",
    "/api/audit/entity/{entity_type}/{entity_id}":
        "the same log, asked about ONE row: 'what ever happened to this "
        "journal entry'. audit_log carries no client_id to scope on, the query "
        "is firm_id-scoped in audit_query_service, and the route is "
        "rbac('accounting', 'approve') — Partner only, and a Partner's "
        "assignment scope is the whole firm. Rule 3(1) of the Companies "
        "(Accounts) Rules 2014 requires the edit log to be readable; a "
        "per-entry history is the question it exists to answer.",
    "/api/scheduler/run":
        "fires the firm's scheduled-job runner. Takes no client_id and returns "
        "job outcomes, not client data.",
    "/api/scheduler/status":
        "whether the in-process scheduler is enabled, plus last-run times.",
    "/api/automation/rules":
        "automation_rules is firm-wide configuration (firm_id, trigger, "
        "action) with no client_id — a rule is firm property, like a workflow "
        "template. Covers GET (list) on this path.",
    "/api/automation/rules/{rule_id}/toggle":
        "same table, addressed by rule id — enables/disables a firm rule.",
    "/api/automation/trigger":
        "manually fires the firm's automation pass.",
    "/api/onboarding/firm":
        "creates the FIRM itself — there is no client yet at this point.",
    "/api/onboarding/seed-coa":
        "seeds the firm-wide master Chart of Accounts (migration 057 seeds it "
        "with client_id NULL by design) so posting can always resolve "
        "accounts.",
    "/api/onboarding/status":
        "which onboarding steps this firm has completed.",
    "/api/onboarding/first-run/dismiss":
        "the caller's own flag on their own `users` row (a person's choice to hide the dashboard checklist); no client is named.",
    # ai_copilot.py — the client-level copilot, WITHDRAWN.
    "/api/ai-copilot/client/{client_id}/chat":
        "withdrawn — returns 410 unconditionally and reads nothing. It used to "
        "post one client's name, entity type, GSTIN, PAN, task titles and "
        "compliance records to Groq, a third-party model provider. There was no "
        "reduced version worth keeping (unlike the firm-level copilot, which "
        "now sends counts only), so the endpoint refuses before touching any "
        "client data. It names no scope guard because it resolves no client — "
        "asserting scope on a 410 would be theatre. See "
        "test_copilot_no_client_data.py, which pins the 410 in both the "
        "in-scope and out-of-scope directions.",
    # currencies.py — the ISO 4217 master.
    "/api/currencies":
        "the global ISO 4217 currency master (currency_service.list_currencies "
        "takes no firm_id or client_id at all) — reference data shared by every "
        "firm, with no client to scope to.",
    "/api/currencies/entitlement":
        "firms.multi_currency_entitled is a column on FIRMS (migration 146) "
        "and both methods here scope to `current_user['firm_id']` — there is "
        "no client_id in the request and none could be checked. It is the L2 "
        "gate of resolve_currency_policy: a firm-wide switch, Partner-only to "
        "write through rbac('settings', 'write'). The GET exists precisely "
        "BECAUSE it has no client: a firm with no clients yet could not read "
        "its own gate off a client's policy. The L3 gate beside it, PUT "
        "/api/currencies/policy, IS per-client and does call "
        "assert_client_access, which is why only this one is here.",
    "/api/currencies/rate-types":
        "the four values fx_rates.rate_type CHECKs (migration 146) and what "
        "each one is for — reference data with no firm_id and no client_id, "
        "served so the screen does not keep a second copy of a database "
        "constraint. Same reasoning as /api/currencies itself.",
    "/api/currencies/rates":
        "public.fx_rates is GLOBAL and deliberately so: USD/INR on a date is a "
        "fact about the world (the RBI publishes one), and the table carries "
        "no firm_id or client_id — migration 146 created it as reference data "
        "beside the ISO 4217 master. A firm-scoped copy would have every firm "
        "re-typing the same number and would make the rate a document was "
        "booked at depend on who typed it. The tenancy answer is on the WRITE "
        "side instead, which is the owner's recorded decision: the PUT is "
        "Partner-only through rbac('settings', 'write') and stamps created_by, "
        "and the screen says the rate is shared. The GET stays open because "
        "every screen showing a foreign amount needs the rate behind it.",
    # tds.py — the firm's own reading of the DTAA articles it withholds under.
    "/api/tds/treaty-rates":
        "dtaa_treaty_rates has firm_id and NO client_id (migration 310), and "
        "that is the point of the table: a treaty rate is a fact about a "
        "COUNTRY and an ARTICLE, not about a client or a supplier. Royalty to "
        "Switzerland is the same rate for every client of the firm paying into "
        "Switzerland, which is exactly why the rate moved off the vendor. A "
        "client guard here would have to invent a client to check. Firm "
        "isolation is the real control and is enforced twice: .eq(firm_id) in "
        "the handler and a firm RLS policy on the table.",
    "/api/tds/rate-coverage":
        "reports which financial years the RATE REGISTRIES hold and whether "
        "each was confirmed against the Finance Act. Statutory reference data "
        "compiled into the application — no firm's or client's rows are read "
        "at all, so there is nothing to scope.",
    "/api/tds/treaty-rates/{rate_id}":
        "same table, addressed by id — and the DELETE still filters on "
        "firm_id so one firm cannot remove another's reading.",
    # ── /api/mca-workspace: the upload pack for an annual form (POST-A-476, POST-A-734 (3)) ──
    "/api/mca-workspace/annual-filing-pack":
        "what AOC-4, MGT-7 or MGT-7A files, its period, fee, penalties, signatories and the Registrar's windows, from the texts "
        "read: it takes a form, a year and an AGM date the screen shows, reads no table and no client, and says the same for "
        "every company, so there is no client to check.",
    # ── /api/tds-workspace: the upload pack for a quarterly statement (POST-A-476) ──
    "/api/tds-workspace/statement-pack":
        "the steps to furnish a statement, its due date, fee and correction route, from the texts read: it takes a financial "
        "year, a quarter and a statement kind, reads no table and no client, and says the same for every deductor in India, "
        "so there is no client to check. The figures it accompanies are on the client-guarded statement screen.",
}

# How many endpoints each audited router is expected to have, at least. Without
# this a prefix typo would silently make the sweep vacuous — it would enumerate
# nothing and pass.
MIN_ROUTES = {"/api/banking/": 50, "/api/sales-invoices": 18,
              "/api/purchase-bills": 10, "/api/engagement-letters": 18,
              "/api/workflows": 20, "/api/knowledge": 7,
              "/api/clients/{client_id}/instructions": 4,
              "/api/clients/{client_id}/knowledge": 1,
              "/api/lifecycle": 19, "/api/payroll": 16, "/api/payroll/increments": 2, "/api/payroll/employee-papers": 4,
              "/api/recurring-invoices": 11,
              "/api/recurring-journals": 9,
              "/api/memory": 13,
              "/api/tasks": 15, "/api/task-recurring": 9,
              "/api/tds-workspace": 12,
              "/api/returns-desk": 6,
              "/api/tds": 8,
              "/api/gst-workspace": 13, "/api/gst-portal": 5,
              "/api/gst": 7, "/api/mca-workspace": 13,
              "/api/relationships": 19,
              "/api/reconciliation": 4,
              "/api/engagements": 7,
              "/api/compliance-records": 5, "/api/task-templates": 6, "/api/customers": 10,
              "/api/vendors": 10, "/api/billing": 18, "/api/invoices": 2,
              "/api/copilot": 13, "/api/health": 13,
              "/api/year-end/{engagement_id}/adjustments": 7,
              "/api/itr": 17, "/api/platform": 12,
              "/api/year-end/engagements": 9,
              "/api/year-end/{engagement_id}/checklist": 2,
              "/api/year-end/{engagement_id}/financial-statements": 4,
              "/api/year-end/{engagement_id}/schedules": 1,
              "/api/year-end/{engagement_id}/notes": 5,
              "/api/year-end/{engagement_id}/exports": 5,
              "/api/year-end/mappings": 4,
              "/api/portal/document-requests": 3, "/api/portal/messages": 3,
              "/api/portal/dues": 1, "/api/portal/clients": 2,
              "/api/portal/contacts": 2,
              "/api/clients": 7,
              "/api/credit-notes": 6, "/api/debit-notes": 8,
              "/api/purchase-credit-notes": 8, "/api/sales-debit-notes": 6,
              "/api/service-catalogue": 6, "/api/time-entries": 10,
              "/api/dsc": 5, "/api/firm-hsn-library": 7, "/api/settings": 14,
              "/api/identity": 18, "/api/tally-migration": 7, "/api/reports": 2,
              "/api/accounting": 21, "/api/approvals": 8, "/api/xbrl": 7,
              "/api/income-tax": 11, "/api/compliance": 12,
              "/api/ai-insights": 5, "/api/eway-bill": 6, "/api/inventory": 6,
              "/api/public/engagement-letters": 3,
              "/api/receipts": 5, "/api/purchase-payments": 5, "/api/foreign-advances": 3,
              "/api/document-intelligence-v2": 5, "/api/payments": 6,
              "/api/insights": 2, "/api/assignments": 5, "/api/risks": 1,
              "/api/notifications": 9, "/api/workload": 4,
              "/api/team": 1, "/api/ai-copilot": 3,
              "/api/einvoice": 4, "/api/form-26as": 5, "/api/fixed-assets": 5,
              "/api/analytics": 4, "/api/intelligence": 6, "/api/hsn": 1,
              "/api/fx-reports": 5, "/api/currencies": 4,
              "/api/customer-statements": 4, "/api/party-credits": 3,
              "/api/timeline": 1, "/api/search": 1,
              "/api/firm-hsn-rate-history": 4, "/api/assistant": 1,
              "/api/audit": 2, "/api/scheduler": 2, "/api/automation": 3,
              "/api/onboarding": 3, "/api/practice": 3,
              "/api/document-intelligence-v1": 1,
              "/api/portal/self": 8, "/api/portal/me": 1,
              "/api/portal/dashboard": 1, "/api/portal/memberships": 1,
              "/api/portal/accept-invite": 1}


def _code_only(src: str) -> str:
    """`src` with comments and string literals removed.

    Without this the sweep can be satisfied by PROSE: a docstring that merely
    explains `can_view_client_content` counts as calling it, so a service with
    every check stripped out still passed on the strength of its own commentary.
    Matching has to be on code.
    """
    out = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type in (tokenize.COMMENT, tokenize.STRING):
                continue
            out.append(tok.string)
    except (tokenize.TokenError, IndentationError):
        # A fragment that will not tokenise on its own (an indented def pulled
        # out of a class): fall back to the raw text rather than skipping it,
        # which would be the permissive direction.
        return src
    return " ".join(out)


def _reachable_source(prefix: str, endpoint, depth: int = 2) -> str:
    """The endpoint's source, plus that of the service functions it delegates to.

    Only for prefixes in FOLLOW, only into the one module named there, and only
    `depth` levels deep — enough for endpoint → service → helper, and no more.
    """
    src = inspect.getsource(endpoint)
    module_name = FOLLOW.get(prefix)
    if not module_name:
        return src
    import importlib
    mod = importlib.import_module(module_name)
    seen, frontier = set(), [src]
    for _ in range(depth):
        nxt = []
        for text in frontier:
            for name in re.findall(r"\b([a-z_][a-z0-9_]*)\s*\(", text):
                fn = getattr(mod, name, None)
                if fn is None or name in seen or not callable(fn):
                    continue
                seen.add(name)
                try:
                    body = inspect.getsource(fn)
                except (OSError, TypeError):      # builtins, C functions
                    continue
                src += "\n" + body
                nxt.append(body)
        frontier = nxt
    return src


def _prefix_for(path: str, registry=None):
    """The AUDITED prefix a route belongs to — the LONGEST match, not the first.

    `/api/tds` is a string prefix of `/api/tds-workspace`. Under first-match,
    which of the two claimed a workspace route depended on their declaration
    order in AUDITED — so the route would be checked against the wrong router's
    guard names, and nobody maintains that ordering deliberately. `registry` is
    a seam for the test that pins this with the shadowing prefix declared first.
    """
    reg = AUDITED if registry is None else registry
    return max((p for p in reg if path.startswith(p)), key=len, default=None)


def _routes():
    from main import app
    out = []
    for r in app.routes:
        path = getattr(r, "path", "")
        prefix = _prefix_for(path)
        if prefix is None:
            continue
        for m in sorted(getattr(r, "methods", set()) - {"HEAD", "OPTIONS"}):
            out.append((prefix, path, m, r.endpoint))
    return out


ROUTES = _routes()


@pytest.mark.parametrize("prefix,minimum", sorted(MIN_ROUTES.items()))
def test_the_sweep_actually_finds_each_audited_router(prefix, minimum):
    """A sweep that matches nothing passes every assertion below vacuously."""
    found = [r for r in ROUTES if r[0] == prefix]
    assert len(found) >= minimum, \
        f"{prefix}: expected at least {minimum} routes, found {len(found)} — bad prefix?"


@pytest.mark.parametrize("prefix,path,method,endpoint",
                         [pytest.param(*r, id=f"{r[2]} {r[1]}") for r in ROUTES])
def test_every_endpoint_in_an_audited_router_consults_client_scope(
        prefix, path, method, endpoint):
    """Source-level on purpose: this has to fail on an endpoint nobody has
    written a runtime test for yet — that is the whole point of it."""
    if path in EXEMPT:
        return
    src = _code_only(_reachable_source(prefix, endpoint))
    if any(name in src for name in AUDITED[prefix]):
        return
    pytest.fail(
        f"{method} {path} never consults the caller's client scope. "
        f"Firm scoping alone lets any member of the firm reach every client in "
        f"it. Expected one of: {', '.join(AUDITED[prefix])}. If this resource "
        f"genuinely has no client_id, add it to EXEMPT with the reason.")


def test_the_payroll_list_narrowing_is_the_assignment_narrowing_first():
    """`_the_firms_clients_only` is on the audited list for payroll. That is only
    honest while it calls `filter_by_client` on what it was given, before anything
    else, and returns nothing wider than that answer."""
    import ast
    import textwrap
    from routers import payroll
    fn = ast.parse(textwrap.dedent(inspect.getsource(payroll._the_firms_clients_only))).body[0]
    stmts = [s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    first = stmts[0]
    assert isinstance(first, ast.Assign) and isinstance(first.value, ast.Call)
    assert getattr(first.value.func, "id", None) == "filter_by_client"
    assert [getattr(a, "id", None) for a in first.value.args] == ["current_user", "rows"]
    assert [t.id for t in first.targets] == ["rows"], "the narrowed rows must replace what came in"
    # Behaviour: it never returns a row the assignment narrowing dropped.
    kept = payroll._the_firms_clients_only({"firm_id": "f", "role": "Partner", "id": "u"}, [{"client_id": "c1"}])
    assert kept == [{"client_id": "c1"}]


def test_a_shadowing_prefix_does_not_capture_a_longer_ones_routes():
    """Declared worst-first on purpose: this is the order that breaks under
    first-match, and dict order is not something anyone maintains on purpose."""
    shadowed = {"/api/tds": (), "/api/tds-workspace": ()}
    assert _prefix_for("/api/tds-workspace/challans", shadowed) == "/api/tds-workspace"
    assert _prefix_for("/api/tds/sections", shadowed) == "/api/tds"


def test_every_exemption_names_a_route_that_exists():
    """A stale exemption is an unguarded endpoint hiding behind a dead entry —
    a rename would silently move the endpoint out of the sweep."""
    live = {p for _prefix, p, _m, _e in ROUTES}
    for path in EXEMPT:
        assert path in live, f"EXEMPT lists {path}, which is no longer a route"


def test_no_exemption_covers_a_resource_that_does_carry_a_client():
    """The exemptions are all 'this table has no client_id'. If one of these
    handlers ever starts reading a client_id, the reason has stopped being true
    and the exemption has to go."""
    by_path = {p: e for _prefix, p, _m, e in ROUTES}
    for path in EXEMPT:
        src = inspect.getsource(by_path[path])
        # Strip the @router decorator lines before checking. The decorator
        # carries the URL, and a URL may legitimately contain {client_id} while
        # the handler reads nothing — a withdrawn endpoint that 410s on its
        # historical path is the case that forced this. What the guard is for is
        # a HANDLER that still resolves a client while claiming it has none, and
        # any such handler names client_id in its signature or body, so this
        # narrowing costs the check nothing. (Mutation-tested: reinstating a
        # client_id read in an exempt handler still fails this test.)
        src = "\n".join(ln for ln in src.splitlines()
                        if not ln.lstrip().startswith("@"))
        assert "client_id" not in src, (
            f"{path} is exempt on the grounds that its resource has no client, "
            f"but its handler now mentions client_id — re-check the exemption.")


def test_a_row_addressed_endpoint_is_not_satisfied_by_a_bare_client_check():
    """`assert_client_access(current_user, client_id)` is meaningless where there
    is no client_id in the request — the id has to be resolved to its owner
    first. Endpoints keyed by a row id must use their router's resolve-then-assert
    guard, not the bare check."""
    resolvers = ("_assert_txn_scope", "_assert_recon_scope",
                 "_assert_invoice_scope", "_assert_bill_scope",
                 "_assert_engagement_scope", "_assert_instance_scope",
                 # The client portal's equivalent: resolves the row and checks
                 # it against the authenticated MEMBERSHIP's client rather than
                 # a caller-supplied id — the same resolve-then-check shape,
                 # for the audience where staff assignment scope cannot apply.
                 "invoice_in_scope")
    checked = 0
    for _prefix, path, method, endpoint in ROUTES:
        # Keyed by a row id, and nothing else in the request names a client.
        if path in EXEMPT:
            continue
        if not re.search(r"\{(txn|recon|invoice|bill|engagement|instance|approval|failure)_id\}", path):
            continue
        src = inspect.getsource(endpoint)
        assert any(r in src for r in resolvers), (
            f"{method} {path} is addressed by a row id but only checks a "
            f"client_id it was handed — there isn't one.")
        checked += 1
    assert checked >= 35, f"expected the row-addressed endpoints, found {checked}"


def test_every_audited_router_actually_imports_the_authz_engine():
    """sales_invoices and purchase_bills passed review for years while importing
    no authz at all. An import is cheap to check and impossible to fake."""
    import importlib
    for module in ("routers.banking", "routers.sales_invoices",
                   "routers.purchase_bills", "routers.engagement_letters",
                   "routers.workflow_builder", "routers.lifecycle",
                   "routers.payroll", "routers.recurring_invoices",
                   "routers.recurring_journals",
                   "routers.memory_intelligence", "routers.tasks",
                   "routers.task_extras", "routers.task_recurring",
                   "routers.tds_workspace", "routers.tds",
                   "routers.gst_workspace", "routers.gst_portal",
                   "routers.gst", "routers.mca_workspace",
                   "routers.relationships", "routers.reconciliation",
                   "routers.engagements",
                   "routers.compliance_records", "routers.task_templates",
                   "routers.customers", "routers.vendors", "routers.billing",
                   "routers.invoices", "routers.ai_copilot_v2", "routers.health",
                   "routers.year_end_adjustments", "routers.itr_workspace",
                   "routers.year_end", "routers.portal", "routers.portal_access",
                   "routers.clients", "routers.credit_notes", "routers.debit_notes",
                   "routers.purchase_credit_notes", "routers.sales_debit_notes",
                   "routers.service_catalogue", "routers.time_tracking",
                   "routers.tally_migration", "routers.accounting",
                   "routers.xbrl_engine", "routers.income_tax",
                   "routers.compliance", "routers.compliance_ops",
                   "routers.ai_insights", "routers.eway_bill",
                   "routers.inventory", "routers.receipts",
                   "routers.purchase_payments", "routers.document_intelligence_v2",
                   "routers.insights", "routers.assignments", "routers.risks",
                   "routers.notifications",
                   "routers.workload", "routers.team", "routers.ai_copilot"):
        src = inspect.getsource(importlib.import_module(module))
        assert re.search(r"^from core\.authz import", src, re.M), \
            f"{module} does not import core.authz"
