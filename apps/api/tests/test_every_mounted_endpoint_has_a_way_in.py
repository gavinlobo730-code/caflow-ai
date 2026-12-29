"""An endpoint the product never calls is an endpoint nobody can use.

WHY THIS IS TREE-WIDE AND NOT ANOTHER PER-MODULE CHECK

`test_a_finished_payroll_endpoint_is_reachable.py` has enforced this for
`/api/payroll` since PAY-11, and it works: that module's own guard names its
one deliberate exception, the ECR retract, and had nothing else to report. The
other 46 prefixes, which have never had such a check, account for the rest —
239 of the 1,036 routes this app mounts, on the measurement of 16-09-2026.

READ `WHAT COUNTS AS "THE PRODUCT CALLS THIS"` BELOW BEFORE ANY NUMBER HERE.
Until 16-09-2026 the answer was "the URL appears somewhere in either frontend",
which the api client alone made true of almost everything; the count was 129
under that rule and is 239 under this one, and the product did not change.

That is the finding, and it is the argument for the file: the defect is not any
particular unreachable endpoint. It is that an endpoint can be written,
reviewed, tested and merged without one line of the product calling it, and
every test in the suite still passes — because every test in the suite calls it
directly.

WHY A BUDGET RATHER THAN A LIST OF EXEMPTIONS

The honest alternative was 137 entries each saying "deliberate". That is not a
policy, it is paperwork — the same conclusion Track F6's rule 3 reached after
its first shape failed on 23 files. Several of the 137 are also FALSE
POSITIVES of the matcher and cannot be cleared by writing prose about them: a
screen that builds a path suffix from a variable

    fetch(`${API}/api/public/engagement-letters/${token}${path}`)   // /sign

is genuinely calling the endpoint, and no static scan of this shape can see it.

So this is a RATCHET, like `MAX_UNREADABLE` in
test_backend_columns_exist_pg.py. The number may fall and may never rise. A new
endpoint with no caller pushes a module over its budget and fails here, naming
it; wiring one up lets the budget be lowered in the same commit. Nothing has to
be explained up front, and the situation cannot quietly get worse.

WHAT THIS CHECKS IS WEAKER THAN IT LOOKS, AND THE DIFFERENCE MATTERS

It matches PATHS, not (method, path) pairs — inherited from the payroll guard,
and a real limit rather than an oversight. One `fetch` to
`/api/dsc/${id}/renew` satisfies the pattern for `PATCH /api/dsc/{dsc_id}` and
`DELETE /api/dsc/{dsc_id}` as well, because all three are `/api/dsc/` followed
by something. This was found by writing the file: budgeting `/api/dsc` at 2 on
the assumption that only renew had been wired produced an actual count of 0
before the edit path existed.

So a green run means "some screen names a URL of this shape", NOT "every verb on
it is used". Tightening it would mean reading the `method:` out of each call
site's options object and pairing it with the URL — fragile against a verb held
in a variable, which is the same blind spot one level down. The looser check is
kept and its looseness written here, because a guard a reader trusts for more
than it proves is worse than one whose limits are on the label.
"""
from __future__ import annotations

import functools
import pathlib
import re

import pytest

from main import app

_REPO = pathlib.Path(__file__).resolve().parents[3]
WEB = _REPO / "apps" / "web"
#: The MARKETING site is a caller too, and until 16-09-2026 this scanner could
#: not see it. apps/marketing is a second frontend on its own origin, and it
#: reaches exactly one endpoint — POST /api/public/demo-request, the "Book a
#: demo" form, plus the GET that serves its firm-size options. Scanning only
#: apps/web reported both as unreachable, which is the opposite of true: they
#: are the most-used public endpoints on the site. An endpoint is reachable if
#: SOME frontend in this repository calls it.
MARKETING = _REPO / "apps" / "marketing"
#: The PLATFORM ADMINISTRATION site (POST-B-351) is the third: a separate site, on its own address, that is the only
#: caller of the platform routes once the product's own platform page is retired. It is plain JavaScript in `src/`.
PLATFORM_ADMIN = _REPO / "apps" / "platform-admin"

#: Per-prefix ceilings, measured against the tree of 2026-09-16. Lower one in
#: the same commit that wires a screen up; raising one is a claim that a new
#: endpoint is deliberately unreachable, and belongs in a review.
#:
#: `/api/payroll`'s 2 are api-client members no screen calls: the run status
#: PATCH and the employee import template. (It was 6 until POST-A-666,
#: POST-A-768 and POST-B-165 gave the attendance settings PUT, both halves of
#: the bonus disqualification and the ECR retract a screen.)
BUDGET: dict[str, int] = {
    # 31-10-2026 (POST-A-365): the pattern for a route whose path ENDS in a parameter was too loose. It matched any URL beneath the
    # route, so `GET /challans/{challan_id}` read as reached because the retract call's URL (`/challans/${id}/retract`) starts the same
    # way. `_pattern` now makes the last parameter one path segment (a template expression, a run with no slash, or an id concatenated on
    # after a closing quote), and sixteen routes that no screen calls came out, each prefix below RAISED to its true count and not
    # wired or deleted in the same change (deleting a dead endpoint is the owner's standing permission, and each is a judgement about
    # who else might call it): approvals 1 -> 2 (`GET /{request_id}`), engagements 1 -> 4 (the detail read, PATCH and DELETE, and
    # `generate-obligations`), health 2 -> 3 (`GET /scores/{client_id}`), mca-workspace 2 -> 3 (`GET /filings/{filing_id}`), payments
    # 0 -> 1 (`GET /links/{link_id}`), purchase-cycle 3 -> 4 (`PATCH /orders/{order_id}`), purchase-payments 0 -> 1, receipts 0 -> 1
    # (the read-one of each), sales-cycle 2 -> 3 (`PATCH /orders/{order_id}`), tds-workspace 0 -> 1 (`GET /challans/{challan_id}`),
    # workflows 10 -> 13 (the template read, PATCH and DELETE) and year-end 10 -> 11 (`PATCH /{engagement_id}/adjustments/{adjustment_id}`).
    "/api/receipts": 1,
    "/api/purchase-payments": 1,
    "/api/payments": 1,
    # /api/banking 8 -> 6 on 18-10-2026 (POST-A-117): the saved statement layouts are listed beside the statement import, with
    # the Forget that deletes one, so both halves of `/statements/column-mappings` have a screen.
    "/api/workflows": 9, "/api/year-end": 11, "/api/banking": 6,
    # /api/copilot 8 -> 6 on 01-10-2026 (ai-10): `POST /actions` and `GET
    # /summaries` were DELETED, not wired — the first marked a row `executed`
    # having executed nothing, the second filtered an in-memory fixture list.
    # (`/recommendations` and its action route were reached by the Insights tab
    # and were deleted with it: nothing ever generated a recommendation.)
    # /api/task-recurring 9 -> 4 on 24-12-2026 (POST-B-334): the list, create, edit, delete and make-due routes have the Recurring Tasks screen. The
    # four assignment-rule routes stay: a role rule picks the first member it finds, so offering one would promise a choice nobody makes.
    "/api/task-recurring": 4, "/api/tasks": 8, "/api/copilot": 6,
    # /api/income-tax 6 -> 5 on 18-09-2026: POST /book-to-tax-bridge got its
    # first caller (FA-06). The engine and the endpoint had been complete for
    # months with two comments in apps/web and nothing calling either.
    # /api/engagements 7 -> 1 on 24-09-2026 (G2). `lib/api/index.ts` had no
    # `engagements` namespace at all, so the whole router was unreachable and
    # the billing screen wrote fee_engagements over PostgREST. Six of the seven
    # now have a caller; the one left is POST /{id}/generate-obligations, which
    # is `compliance:write` and belongs on a compliance screen rather than on
    # the fee-billing one.
    # /api/billing 7 -> 6 on 01-10-2026 (practice_management-11): `unbilled-work`
    # had a `lib/api` method and no screen for as long as it existed; the Time
    # screen's "Unbilled work" tab is its first caller, and its two new siblings
    # (`staff-billable-rates`, GET and PUT) are wired by the "Billing rates" tab in
    # the same commit rather than added to the budget.
    # /api/billing 6 -> 4 on 12-11-2026 (POST-B-321): the two staff cost-rate routes
    # (`staff-cost-rates`, GET and PUT) had a `lib/api` method and no screen for
    # as long as they existed; the Profitability screen's cost-rate panel is their
    # first caller, because profitability now prices an hour at that rate.
    # /api/billing 5 -> 4 on 3-12-2026 (POST-B-193): the earlier fee engine's receipt route DELETED (read-only history).
    "/api/billing": 4, "/api/engagements": 4, "/api/income-tax": 5,
    # /api/ai-insights 6 -> 4 on 25-09-2026 (Phase 3a-6): the client AI
    # Insights screen read `ai_insights` over PostgREST and nothing could
    # write it — `generate_insights_for_client` is written and tested and
    # `api.aiInsights.generate` carried the method with no caller, so the
    # screen showed an empty list for every client for ever AND told the
    # CA the insights arrive "automatically", which nothing does.
    # 4 -> 3 on 01-10-2026 (ai-10): `GET /cross-client` was DELETED — it served
    # the same hardcoded sample (a director called Rajesh Mehta) to every firm.
    "/api/memory": 6, "/api/relationships": 4, "/api/ai-insights": 3,
    # /api/intelligence 6 -> 3 on 25-09-2026 (Phase 3a-5): all six had
    # `lib/api` methods and no screen caller. `/insights` reaches the
    # three client-facing reads — compliance risk, relationship health
    # and recommendations. `workload-insights` and the two
    # journal-suggestion doors are the three still owed a screen.
    # 3 -> 2 on 25-09-2026 (Track 1 §B): `/team/workload` reads
    # `workload-insights` and renders the UNASSIGNED BACKLOG only — the
    # `overload` and `idle` kinds restate what that page's own member
    # grouping already says from the same tasks and capacities, and a
    # second authority on who is overloaded is how two figures come to
    # disagree. The two journal-suggestion doors remain unreached.
    # /api/compliance-records 6 -> 5 on 2-11-2026 (POST-A-208): `GET /firm/summary` had no reader at all (no screen; the tracker pages read
    # the filing calendar instead, and the assistant reads the service function, not the route); the route, its browser method and its
    # frozen-list entry were deleted.
    "/api/compliance-records": 5, "/api/intelligence": 2, "/api/payroll": 2,
    # /api/analytics 5 -> 3 on 25-09-2026 (Phase 3a-2): `profitability` and
    # `revenue-vs-effort` were built, in integer paise, assignment-scoped
    # and tested, with no screen at all — the plan's own "you already own
    # more analysis than the product shows". `/practice/profitability`
    # reaches both.
    # /api/portal 5 -> 3 on 01-10-2026 (practice_management-02): the staff
    # client-portal screen wrote `document_requests` straight over PostgREST
    # because `POST /api/portal/document-requests` failed on every call (it
    # named a column the table lacked, repaired by migration 450). It goes
    # through the API now, so that door is reached, and the new unread count and
    # mark-read endpoints are reached from the same screen.
    "/api/automation": 3, "/api/gst-portal": 5,
    # /api/itr 4 -> 2 on 18-12-2026 (POST-A-610): the additional employee cost
    # working records a settled deduction through `POST /api/itr/deductions`,
    # the claim register Form 3CD clause 33 reads, which no screen reached.
    "/api/itr": 2, "/api/lifecycle": 2, "/api/portal": 3,
    # /api/risks 5 -> 3 on 24-09-2026: `app/risks/page.tsx` derived its
    # whole register in the browser from six PostgREST reads and called no
    # endpoint on this prefix at all. It asks GET /register now, and the
    # ratchet credits what that screen reaches. 4 -> 0 on 22-11-2026 (POST-A-548):
    # the five routes over the risks recorded against documents were RETIRED with
    # their tests (no screen called them and nothing records such a risk), so the
    # prefix holds the register alone and its line is gone.
    # /api/compliance 4 -> 3 on 01-10-2026 (practice_management-17):
    # `GET /obligations/calendar` had a `lib/api` method and no screen — the
    # firm Calendar built its deadlines in the browser instead. It is that
    # screen's one read now.
    "/api/sales-invoices": 3, "/api/compliance": 1,
    # /api/health 4 -> 2 on 25-09-2026 (Phase 3a-4). `DELETE /overrides/{id}`
    # had NO caller at all, so an override recorded without an end date could
    # never be withdrawn; and both health screens read `health_overrides`
    # straight over PostgREST, which is why `GET /overrides` was unreached —
    # whether one is IN FORCE is a rule (IST expiry, an unknown dimension, a
    # later one superseding it) and the score calculation applies the same
    # one, so it is served now rather than re-derived in two browsers. The two
    # left are `GET /dashboard` and `GET /scores/{id}/history`, both of which
    # ARE the recorded read-over-PostgREST convention.
    "/api/gst": 4, "/api/health": 3,
    # /api/mca-workspace 4 -> 2 on 28-09-2026: the Compliance Calendar asked
    # /api/mca/calendar/firm, a route nothing serves, so the firm calendar
    # was counted unreached while its screen 404'd on every load. It asks
    # /api/mca-workspace/calendar/firm now.
    "/api/mca-workspace": 2, "/api/recurring-invoices": 4,
    # /api/xbrl 4 -> 0 on 26-12-2026 (POST-C-170), its line gone: the screen calls every route it has, and the firm's own tag table is deleted.
    # /api/invoices 3 -> 2 on 28-09-2026: the engagement screen's Raise
    # Invoice now asks POST /from-engagement/{id}, which carries the
    # once-per-billing-period refusal a hand-built invoice never did.
    # /api/invoices 4 -> 3 on 21-11-2026 (POST-B-194): `POST /from-time/{engagement_id}` DELETED. It billed time on the earlier fee tables, no
    # screen called it, and time is billed through the sales engine now (`POST /api/billing/time-invoices`, which has its screen).
    # /api/invoices 4 -> 0 on 3-12-2026 (POST-B-193), its line gone: the seeder bills the practice's fees on the sales engine now, so the four
    # earlier fee routes it alone called (raise from an engagement, move a status, read one, delete one) were DELETED with their services.
    "/api/ai-copilot": 3, "/api/purchase-cycle": 1,
    # /api/accounting 2 -> 1 on 25-09-2026 (Phase 3a-3): the client
    # Reports tab renders `GET /statement-analysis`, whose method
    # `lib/api.accounting.statementAnalysis` had carried with no caller
    # since the reporting engine was built.
    # /api/reminders 3 -> 0 and /api/documents 1 -> 0 on 24-12-2026 (POST-B-333, POST-B-303), their lines gone: the reminders stub nothing
    # called and the second document store were deleted with their routes.
    "/api/tds": 3, "/api/accounting": 1,
    "/api/assignments": 2, "/api/customers": 2, "/api/form-26as": 1,
    "/api/identity": 2, "/api/insights": 2, "/api/notifications": 1,
    # /api/public: the letter's sign and reject, the proposal's accept and decline (POST-A-201) and the document acceptance's accept
    # and decline (POST-A-202) are posted by their public pages through a path built from the token and the action, which the scan
    # cannot read as a literal.
    "/api/public": 6, "/api/sales-cycle": 2,
    "/api/scheduler": 2, "/api/settings": 2, "/api/vendors": 1,
    "/api/approvals": 1,
    "/api/document-intelligence-v2": 1,
    "/api/purchase-bills": 1,
    "/api/rcm-documents": 1,
    "/api/tds-workspace": 1,
    # /api/security 0 -> 1 on 7-12-2026 (POST-A-642), a raise with a reason: the owner took the "How this deployment is set up" panel off
    # Settings, then Security, because a CA cannot act on a deployment switch. `GET /api/security/posture` stays (Partner-only, behind
    # the authenticator) because the incident runbook and the deploy checks read it; its reader is the operator, a person, so it is not
    # on NOT_REACHED_BY_A_SCREEN, which is for callers that are not people.
    "/api/security": 1,
    # SEVEN RAISED ON 21-11-2026, AND NOT ONE OF THEM IS A NEW ROUTE (POST-A-547). `_literal_siblings` asked only for static siblings of the
    # SAME verb, and a URL in the source carries no verb, so a read, an edit or a delete of one record was counted as called wherever a
    # static route of ANOTHER verb sat beside it (`POST /gstr2b/upload` beside `GET /gstr2b/{upload_id}`). It was met when
    # `POST /api/approvals/access-requests` made the unused `GET /api/approvals/{request_id}` read as called. With the rule corrected the
    # tree owes seven more than this table said, each a route that was already unreached and that no screen calls:
    #   /api/document-intelligence-v2  1 -> 2  GET /notices/{notice_id}
    #   /api/gst-workspace             0 -> 2  DELETE /gstr1/{return_id}, GET /gstr2b/{upload_id}
    #   /api/invoices                  2 -> 4  DELETE /{invoice_id}, GET /{invoice_id}
    #   /api/risks                     3 -> 4  PATCH /{risk_id}
    #   /api/tds-workspace             1 -> 2  GET /form26as/{upload_id}
    # `/api/approvals` stays at 2 (`GET /{request_id}` is still owed). Each is to be wired or deleted under POST-A-547, lowering its line.
    # DONE THE SAME DAY FOR FIVE OF THE EIGHT (POST-A-547 closed): `DELETE /gstr1/{return_id}` got its button (an unfiled GSTR-1's row offers
    # Delete, as a GSTR-3B's always did), and four reads of one record that no screen opens were DELETED with their tests:
    # `GET /notices/{notice_id}`, `GET /gstr2b/{upload_id}`, `GET /form26as/{upload_id}` and `GET /api/approvals/{request_id}`. So
    # /api/document-intelligence-v2 2 -> 1, /api/gst-workspace 2 -> 0 (its line is gone), /api/tds-workspace 2 -> 1, /api/approvals 2 -> 1.
    # STILL OWED, on a line that says why: `GET` and `DELETE /api/invoices/{invoice_id}` are the earlier fee engine's, whose routes are
    # retired together under POST-B-193. (`PATCH /api/risks/{risk_id}` was one of five document-risk routes with no screen; all five were
    # retired on 22-11-2026, POST-A-548.)
    # /api/gst-workspace and /api/workload 1 -> 0 on 7-11-2026 (POST-A-374): the two routes that had raised them from 0 to 1 on 2-11-2026 were
    # DELETED, not wired. `GET /gstr1/{return_id}` (read one return) and `GET /api/workload/{user_id}` (read one member's workload) had no
    # screen that called them (their static siblings `/gstr1/advances`, `/gstr1/exceptions`, `/gstr1/amendments`; `/capacity`,
    # `/capacity-risk` had been counting as their callers until the scan learnt that a URL naming a static sibling reaches the sibling,
    # `_literal_siblings`). The GST workspace lists returns whole and acts on one by `PATCH /gstr1/{id}/status`; the team screens read
    # `GET /api/workload` whole. The member's task rows the second returned (full rows under overdue_tasks and due_today) are no longer served.
    # /api/time-entries 1 -> 0 on 14-11-2026 (POST-A-156): `GET /summary/me` got its screen (the time screen's hour tiles), so the prefix owes nothing.
    # GONE on 24-09-2026, four prefixes at once — the first sweep through this
    # list's own tail rather than through a module:
    #   /api/eway-bill        POST /records/{id}/extend now has the button the
    #                         expiring-bills panel exists to prompt. Rule
    #                         138(10)'s proviso is the one action on a bill
    #                         about to lapse and it was unreachable.
    #   /api/practice         PATCH /identity — the firm's own PAN and GSTIN on
    #                         the client it raises its fee invoices from,
    #                         frozen at whatever provisioning copied.
    #   /api/recurring-journals  GET /{id}/preview — the next occurrences,
    #                         beside the history that was already shown.
    #   /api/team             PATCH /{user_id}/role DELETED rather than wired:
    #                         a second write path for a fact
    #                         PATCH /api/identity/users/{id}/role already owns
    #                         and the Team screen already calls.
    # And on the same day:
    #   /api/purchase-payments  PATCH /{id}/allocate — the AP mirror of
    #                         SALES-14, written at the same time as the AR one
    #                         and uncalled for just as long, so a stranded
    #                         vendor advance could never be put against a bill.
    #   /api/payments         MOVED to NOT_REACHED_BY_A_SCREEN below rather
    #                         than wired or budgeted — see that block.
    #   /api/tally-migration  POST /jobs/{id}/rollback — undoing a bad Tally
    #                         import, which otherwise meant unpicking two
    #                         thousand customers by hand.
}

# ---------------------------------------------------------------------------
# THE ONE THING A BUDGET CANNOT EXPRESS: AN ENDPOINT NO SCREEN SHOULD CALL
# ---------------------------------------------------------------------------
#
# A budget says "this many are not wired up YET" and is meant to fall to nil.
# `POST /api/payments/webhook/{provider}` can never fall out of it, because its
# caller is a PAYMENT GATEWAY: the router's own header says it is "PUBLIC by
# design (gateways cannot authenticate as a staff user)", protected instead by
# provider signature verification, replay protection and idempotency. A screen
# calling it would be the defect.
#
# Leaving it inside a budget makes that budget permanently un-closable and
# teaches the next reader that 1 is the floor for this prefix. Naming it here
# says which it is. Entries need a REASON, not merely a path — the alternative
# is a second budget wearing a different word, which is what Track F6's rule 3
# found does not work.
NOT_REACHED_BY_A_SCREEN: dict[tuple[str, str], str] = {
    ("POST", "/api/payments/webhook/{provider}"):
        "the caller is the payment gateway, not a person. Public by design, "
        "signature-verified and idempotent inside payment_service; a screen "
        "calling it would be the defect rather than the fix.",
    ("POST", "/api/email/webhook/resend"):
        "the caller is the email provider (Resend), which reports a permanent bounce or "
        "a complaint (ops-21). Public by design, verified by its signature, writes nothing "
        "for an unsigned request; a screen calling it would be the defect.",
    ("POST", "/api/internal/scheduler/run-pending"):
        "the caller is an external scheduler (a Render cron job) holding a shared "
        "token (ops-15). A screen calling it would put that token in a browser; "
        "people use POST /api/scheduler/run, which asks for a login.",
}

# ---------------------------------------------------------------------------
# 129 -> 239 ON 16-09-2026: THE MEASUREMENT CHANGED, THE PRODUCT DID NOT
# ---------------------------------------------------------------------------
# `_sources()` stopped concatenating both frontends into one string and began
# attributing every URL literal to a screen that can reach it — the block over
# that function, below, says how and why. Under the old rule 907 looked reached;
# under this one 797 are. The 110 in between were named by nothing but an
# api-client method with no caller — `api.notifications.count`,
# `api.risks.*`, `api.intelligence.*`, the whole analytics surface T7 is about
# — and a budget of 129 was never a measurement of this product. It was a
# measurement of `lib/api/index.ts`.
#
# So this is a ratchet re-zeroed against an honest scale, not a ratchet let
# out. Every prefix above is the EXACT count on the tree of 16-09-2026,
# because `test_no_budget_entry_is_stale` refuses slack. The direction of
# travel is unchanged: lower one in the commit that wires a screen up, and
# raising one still needs a reason in a review.
#
# Nothing the old ladder recorded is undone. 133 -> 132 -> 130 -> 129 each
# marked a real endpoint being wired to a real screen (the recurring purchase
# bills, POST /api/itr/bf-losses and its siblings, the disallowance status
# PATCH); all four are still reached under the stricter rule, and the reasons
# are in git history at this file's previous revision.
# 239 -> 238: the advance-tax screen now POSTs to
# /api/income-tax/interest/234ab, so a CA sees s.234A and s.234B beside the
# s.234C it has always shown (IT-13). The engine and the endpoint were
# already there; nothing called them.
# 238 -> 231 -> 229 on 24-09-2026: the four prefixes named at the foot of
# BUDGET, plus the three the tree had already shed since the last measurement;
# then the AP allocate mirror, and the gateway webhook moving out of the
# counted population entirely.
# 221 -> 218 on 01-10-2026 (ai-10): three unreached AI routes DELETED as fake —
# `POST /api/copilot/actions`, `GET /api/copilot/summaries` and
# `GET /api/ai-insights/cross-client`.
# 218 -> 216 on 07-11-2026 (POST-A-374): `GET /api/gst-workspace/gstr1/{return_id}` and `GET /api/workload/{user_id}` DELETED.
# 216 -> 195 on 07-11-2026: the total was 21 ABOVE what the tree owes (the sum of the per-prefix budgets, which `test_no_budget_entry_is_stale` keeps equal to the routes
# that reach no screen), so it was slack the ratchet could not see: 21 more routes that reach no screen could have been added, in any prefixes, before this number said anything.
# It is that sum now, and `test_the_total_is_what_the_per_prefix_budgets_add_up_to` keeps it so: lowering a prefix lowers it in the same commit, and net growth (a new prefix, or a prefix
# allowed one more) is a visible edit of two numbers and not of one. A shuffle (one prefix allowed one more, another one fewer) still passes: that is the per-prefix budgets' job to refuse.
# 195 -> 193 on 12-11-2026 (POST-B-321): the two staff cost-rate routes got a screen (the Profitability screen's cost-rate panel), and `/api/billing` fell 6 -> 4.
# 193 -> 192 on 14-11-2026 (POST-A-156): `GET /api/time-entries/summary/me` got a screen, and `/api/time-entries` fell 1 -> 0.
# 187 -> 194 on 21-11-2026 (POST-A-547): no route was added that reaches no screen. The scan's sibling rule was corrected to ignore the verb (see
# `_literal_siblings` and the note in BUDGET), and seven routes that had been reading as called are counted. A raise with a reason: the debt
# was there and the number could not see it.
# 194 -> 193 on 21-11-2026 (POST-B-194): `POST /api/invoices/from-time/{engagement_id}` deleted, and `/api/invoices` fell 4 -> 3.
# 193 -> 188 on 21-11-2026 (POST-A-547 closed): one route wired and four deleted, as the note in BUDGET says.
# 188 -> 184 on 22-11-2026 (POST-A-548): the document-risk routes retired, and `/api/risks` fell 4 -> 0 (its line is gone).
# 184 -> 186 on 28-11-2026 (POST-A-572): a raise with a reason. The old Billing screen has been a record since 21-11-2026 and its dead buttons are now deleted, so two
# routes they called reach no screen: the fee receipt (`/api/billing` 4 -> 5) and Raise Invoice from an engagement (`/api/invoices` 3 -> 4). The debt was already there (a button
# nobody could see is not a way in); the number could not see it. Both stay because the demo seeder files fee invoices and receipts through them. The other two routes the buttons
# called, the engagement transition and the overdue check, had no other caller and are DELETED with their tests, so `/api/engagements` does not rise at all.
# 186 -> 181 on 3-12-2026 (POST-B-193): the five earlier fee routes the demo seeder kept alive were deleted once it billed on the sales
# engine (`/api/invoices` 4 -> 0, `/api/billing` 5 -> 4).
# 180 -> 181 on 7-12-2026 (POST-A-642): `/api/security` 0 -> 1, the posture answer kept for the operator after its panel was taken off.
# 181 -> 183 on 12-12-2026 (POST-A-202): `/api/public` 2 -> 4, the document acceptance page posts accept and decline through a path built
# from the token, the shape the engagement letter's page already has.
# 183 stays 183 on 13-12-2026 (POST-A-201): `/api/public` 4 -> 6, the proposal page posts accept and decline the same way, and
# `/api/lifecycle` 4 -> 2, the proposal routes the pipeline's panel now calls.
# 183 -> 179 on 13-12-2026 (POST-A-200): `/api/workflows` 13 -> 9, the workflow builder now calls the template, schedule
# and failure routes it was built to call.
# 179 -> 177 on 18-12-2026 (POST-A-610): `/api/itr` 4 -> 2, the claim register the additional employee cost working records into.
# 177 -> 173 on 23-12-2026 (POST-A-666, POST-A-768, POST-B-165): `/api/payroll` 6 -> 2, the bonus disqualification's two halves, the payroll
# settings and the ECR retract (now the way a declared month is withdrawn).
# 159 -> 155 on 26-12-2026 (POST-C-170): `/api/xbrl` 4 -> 0.
TOTAL_BUDGET = 151


# ---------------------------------------------------------------------------
# WHAT COUNTS AS "THE PRODUCT CALLS THIS", AND WHY IT IS NOT A CONCATENATION
# ---------------------------------------------------------------------------
#
# Until 16-09-2026 `_sources()` read every .ts/.tsx in both frontends into ONE
# string and asked whether the endpoint's shape appeared anywhere in it. That
# is 7 MB of text in which `apps/web/lib/api/index.ts` — 5,025 lines, 519
# members, 371 distinct URL literals — kept an endpoint "reached" whether or
# not a single screen ever called the method holding it.
#
# So the guard was answering a question nobody asked. It said "some file in
# this repository writes this URL down", and was read as "a CA can get at
# this". Measured against the tree of 16-09-2026: 907 endpoints looked
# reached and 110 of them were named by nothing but an api-client method with
# no caller, `api.notifications.count` among them. The api client itself
# already carried the argument, beside a wrapper that had been deleted rather
# than repointed:
#
#     an unused helper that still builds the URL is the thing someone wires a
#     button to next
#                                       -- lib/api/index.ts, `copilot.clientChat`
#
# THE RULE
#
#     A URL literal counts only where a SCREEN can reach it.
#
# A screen is any file under `app/` or `components/` in either frontend, and
# counts whole. Everything under `lib/` is cut into UNITS — each top-level
# declaration, plus, for `export const api`, each `namespace.method` member —
# and a unit counts only once live code NAMES it. That is a fixed point: a
# screen names `getGstr1Return`, which names `buildPeriod`, which holds the
# URL, and all three are live; nothing names `api.notifications.count`, so its
# body never joins the text and `GET /api/notifications/count` reports itself.
#
# IT MATCHES ON NAMES, NOT ON IMPORTS, AND THAT IS THE DECISION
#
# The import graph is the obvious alternative and it is three things rather
# than one: a module resolver for `@/`, an import parser, and a chaser for
# re-exports — and `lib/api/index.ts` is imported by nearly every screen, so
# it would have needed this member-level cut anyway. Matching the NAME is one
# rule. Its failure mode is also the right way round: two units sharing a name
# make the check GENEROUS, so a collision can leave an endpoint looking
# reached that is not, and can never invent a loss that is not there. A rename
# breaks the link and the endpoint drops out — which is the report wanted, not
# a false alarm.
#
# WHAT IT STILL CANNOT SEE
#
# The second data path. Roughly 320 `.from("…").select(…)` calls read ~83
# tables straight from the browser over PostgREST and name no `/api/` URL at
# all, so a screen built entirely on that path is invisible here in both
# directions — it cannot lose an endpoint and it cannot protect one. That is
# not fixable in this file; it is the frontend's own architecture, recorded in
# CLAUDE.md, and `test_frontend_columns_exist_pg.py` is the guard that covers
# it instead.
#
# AND THE RESIDUAL, MEASURED RATHER THAN ASSERTED
#
# Deleting a route page outright and asking whether this guard notices:
# 133 of 159 pages were silently deletable under the concatenation, 77 under
# this rule. The 77 are pages whose every endpoint is ALSO called by another
# screen — a shared editor component, a second tab on the same module.
# Deleting one of those orphans nothing, and the guard is right to be quiet.
# What it means is that this file is a floor, never a ceiling: it is the
# Playwright walk that checks a screen still renders.

_COMMENT_OR_STRING_START = re.compile(r"//|/\*|[\"'`]")


def _mask(text: str, strings: bool = True) -> str:
    """Comments and string bodies blanked to spaces, newlines kept. With `strings=False` only the comments are blanked and every
    string is kept as written: that is the text an api-client member's URL is searched in, because a URL written in a COMMENT is
    not a call (POST-A-665: a comment naming `/api/security/posture` beside a member a screen calls made the route read as reached).

    Brace counting has to ignore a `{` inside a comment or a string, and a
    naive two-pass (strip comments, then strip strings) gets it backwards: a
    URL in a string loses its `//` first and the unbalanced quote left behind
    then swallows the rest of the file. One left-to-right scan is the only
    order that is right.
    """
    out, i, n = [], 0, len(text)
    while i < n:
        m = _COMMENT_OR_STRING_START.search(text, i)
        if m is None:
            out.append(text[i:])
            break
        out.append(text[i:m.start()])
        i, tok = m.start(), m.group(0)
        if tok == "//":
            j = text.find("\n", i)
            j = n if j < 0 else j
        elif tok == "/*":
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
        elif tok == "`":
            # A template literal ends at the backtick that is not inside a
            # `${ … }` substitution.
            j, inner = i + 1, 0
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "`" and not inner:
                    j += 1
                    break
                if text[j:j + 2] == "${":
                    inner += 1
                    j += 2
                    continue
                if text[j] == "}" and inner:
                    inner -= 1
                j += 1
        else:
            j = i + 1
            while j < n and text[j] != tok:
                if text[j] == "\\":
                    j += 1
                if text[j:j + 1] == "\n":
                    break
                j += 1
            j = min(j + 1, n)
        if tok in ("//", "/*") or strings:
            out.append("".join(c if c == "\n" else " " for c in text[i:j]))
        else:
            out.append(text[i:j])
        i = j
    return "".join(out)


#: A top-level declaration, matched at column 0 and at brace depth 0.
_DECL = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
    r"(?:function\*?|const|let|var|class|type|interface|enum)\s+([A-Za-z_$][\w$]*)")

_API_OPEN = "export const api = {"


def _depth_delta(line: str) -> int:
    return (line.count("{") + line.count("(") + line.count("[")
            - line.count("}") - line.count(")") - line.count("]"))


def _top_level_symbols(masked: list[str], lines: list[str]):
    """[(name, body)] per column-0 declaration; the body runs to the next one.

    Everything between two declarations belongs to the first, which is what
    makes this safe without a parser: a comment, a blank line or a stray
    statement is attributed somewhere rather than dropped.
    """
    depth, starts = 0, []
    for i, line in enumerate(masked):
        if depth == 0 and line[:1] not in (" ", "\t", ""):
            m = _DECL.match(line)
            if m:
                starts.append((i, m.group(1)))
        depth = max(0, depth + _depth_delta(line))
    out = []
    for n, (i, name) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        out.append((name, "\n".join(lines[i:end])))
    head = "\n".join(lines[: starts[0][0]]) if starts else "\n".join(lines)
    return out, head


def _api_members(masked: list[str], lines: list[str]):
    """[(namespace|None, name, body)] for `export const api`'s own members.

    The api client is one 3,000-line object literal, so a top-level cut leaves
    it whole and the concatenation problem survives inside it. Namespaces open
    at two spaces of indent, members at four.
    """
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith(_API_OPEN))
    except StopIteration:
        return []
    out, depth, ns, cur = [], 0, None, None

    def close(at: int) -> None:
        nonlocal cur
        if cur is not None:
            out.append((cur[0], cur[1], "\n".join(lines[cur[2]:at + 1])))
            cur = None

    for i in range(start, len(lines)):
        line = masked[i]
        if depth == 1:
            m = re.match(r"^  ([A-Za-z_$][\w$]*)\s*:", line)
            if m:
                close(i - 1)
                if line.rstrip().endswith("{"):
                    ns = m.group(1)          # a namespace: api.gst, api.tds …
                else:
                    ns, cur = None, (None, m.group(1), i)   # api.search
        elif depth == 2 and ns:
            m = re.match(r"^    ([A-Za-z_$][\w$]*)\s*:", line)
            if m:
                close(i - 1)
                cur = (ns, m.group(1), i)
        depth += _depth_delta(line)
        if depth < 1:
            ns = None
        if depth <= 0 and i > start:
            close(i)
            return out
    close(len(lines) - 1)
    return out


def _frontend_files(roots):
    for root in roots:
        for folder in ("app", "lib", "components", "src"):
            directory = root / folder
            if not directory.exists():
                continue
            for path in sorted(directory.rglob("*")):
                if path.suffix in (".ts", ".tsx", ".js") and ".test." not in path.name:
                    yield folder, path


def _screens_and_units(roots):
    """(screen texts, [(file, unit name or None, body)]).

    A unit named `None` is the module head — its imports and anything above
    the first declaration. It joins only when some other unit of the same file
    does, so a file nothing reaches contributes nothing at all.
    """
    screens, units = [], []
    for folder, path in _frontend_files(roots):
        text = path.read_text(errors="ignore")
        if folder in ("app", "components"):
            screens.append(text)
            continue
        lines = text.split("\n")
        masked = _mask(text).split("\n")
        rel = str(path)
        # A member's body is read without its comments (POST-A-665): its strings stay, since its URL is one.
        members = _api_members(masked, _mask(text, strings=False).split("\n"))
        for namespace, name, body in members:
            units.append((rel, f"{namespace}.{name}" if namespace else name, body))
        symbols, head = _top_level_symbols(masked, lines)
        for name, body in symbols:
            if name == "api" and members:
                continue                      # already cut, member by member
            units.append((rel, name, body))
        units.append((rel, None, head))
    return screens, units


_WORD = re.compile(r"[A-Za-z_$][\w$]*")
#: Overlapping on purpose: `api.tds.sections` has to yield BOTH `api.tds` and
#: `tds.sections`, and a consuming match gives only the first.
_ATTR = re.compile(r"([A-Za-z_$][\w$]*)\s*\.\s*(?=([A-Za-z_$][\w$]*))")


@functools.lru_cache(maxsize=None)
def _sources(roots: tuple = ()) -> str:
    """The code a SCREEN can actually reach, in both frontends.

    Tests are excluded so a test that merely NAMES an endpoint cannot make it
    look reachable — the exact mistake this guards against, one level up.
    """
    screens, units = _screens_and_units(roots or (WEB, MARKETING, PLATFORM_ADMIN))
    seed = "\n".join(screens)
    live = [seed]
    words = set(_WORD.findall(seed))
    pairs = {f"{a}.{b}" for a, b in _ATTR.findall(seed)}
    live_files: set[str] = set()
    pending = [u for u in units if u[1] is not None]
    changed = True
    while changed:
        changed, still, added = False, [], []
        for rel, name, body in pending:
            if (name in pairs) if "." in name else (name in words):
                live.append(body)
                live_files.add(rel)
                added.append(body)
                changed = True
            else:
                still.append((rel, name, body))
        pending = still
        if added:
            chunk = "\n".join(added)
            words |= set(_WORD.findall(chunk))
            pairs |= {f"{a}.{b}" for a, b in _ATTR.findall(chunk)}
    live.extend(body for rel, name, body in units
                if name is None and rel in live_files)
    return "\n".join(live)


def _pattern(path: str, literal_siblings: tuple[str, ...] = ()) -> re.Pattern:
    """The path's static chunks in order, with anything between them. `literal_siblings` are the last segments of the static routes that
    sit beside a path ending in a parameter (`unlinked` beside `/challans/{challan_id}`): a URL that names one of them reaches THAT route
    and not the parameterised one, and without this a new static sibling made the old parameterised route read as reached (POST-A-272: the
    worklist `GET /challans/unlinked` satisfied `GET /challans/{challan_id}`, which nothing calls).

    Matching only the last segment would be far too loose — "settlement" and
    "loans" occur in screens that have nothing to do with the endpoint.
    """
    chunks = re.split(r"\{[^}]+\}", path)
    lazy = r"[^\s\"'`]*?"
    if path.endswith("}") and chunks[-1] == "":
        # A path that ENDS in a parameter ends in one path segment, and joining the chunks with the lazy run above left a lazy run at
        # the end as well, so `GET /challans/{challan_id}` was satisfied by any URL beneath it (`/challans/${id}/retract`): a route
        # nothing calls read as reached, and up to seventeen did (POST-A-365). The last parameter is a template expression or a run
        # with no slash, then the end of the string; or an id concatenated on after a closing quote (`"/api/x/" + id`).
        head = lazy.join(re.escape(c) for c in chunks[:-1])
        segment = r"(?:\$\{[^}]*\}|[^\s\"'`/?$])+(?=[\s\"'`?)]|$)"
        if literal_siblings:
            named = "|".join(re.escape(x) for x in literal_siblings)
            segment = r"(?!(?:" + named + r")(?=[\s\"'`?)]|$))" + segment
        concatenated = r"[\"'`]\s*\+"
        return re.compile(head + "(?:" + segment + "|" + concatenated + ")")
    return re.compile(lazy.join(re.escape(c) for c in chunks))


@functools.lru_cache(maxsize=None)
def _routes() -> frozenset[tuple[str, str]]:
    """Every (method, path) the app mounts under /api/. Read ONCE: reading `app.routes` rebuilds each route's models, and this was
    called again for every route by `_literal_siblings`, about 1.7 million rebuilds, which made the module fixture below take 24 of
    the mock job's 60 minutes in CI (measured 5-12-2026). The answer is the same every time within a run, so a cached frozenset
    gives the identical result."""
    out = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/"):
            continue
        for method in (getattr(route, "methods", set()) or set()):
            if method not in ("HEAD", "OPTIONS"):
                out.add((method, path))
    return frozenset(out)


def _literal_siblings(path: str, method: str) -> tuple[str, ...]:
    """For a path that ends in a parameter, the final segments of the mounted static routes under the same parent, of ANY method.

    It asked for the same method until 21-11-2026, and that was a blind spot the day it was met: the blob is searched for a URL and a URL
    carries no method, so when `POST /api/approvals/access-requests` was added, its literal satisfied `GET /api/approvals/{request_id}`,
    which no screen calls, and the budget for the prefix read one lower than the tree owes. A URL that names a static sibling reaches that
    static route whatever verb it is sent with. `method` stays in the signature for the callers that pass it."""
    if not path.endswith("}"):
        return ()
    parent = path.rsplit("/", 1)[0]
    return tuple(sorted({other.rsplit("/", 1)[1] for _m, other in _routes()
                         if other.rsplit("/", 1)[0] == parent and not other.endswith("}")}))


@pytest.fixture(scope="module")
def unreached() -> dict[str, list[str]]:
    blob = _sources()
    by_prefix: dict[str, list[str]] = {}
    for method, path in sorted(_routes()):
        if (method, path) in NOT_REACHED_BY_A_SCREEN:
            continue
        if not _pattern(path, _literal_siblings(path, method)).search(blob):
            by_prefix.setdefault("/".join(path.split("/")[:3]), []).append(
                f"{method} {path}")
    return by_prefix


def test_a_route_ending_in_a_parameter_is_not_reached_by_a_longer_url():
    """POST-A-365. The pattern for `GET /challans/{challan_id}` matched `/challans/${id}/retract`, so a route nothing calls read as
    reached. The last parameter is one path segment: a template expression, a run with no slash, or an id concatenated on."""
    route = _pattern("/api/tds-workspace/challans/{challan_id}")
    assert not route.search("`/api/tds-workspace/challans/${encodeURIComponent(id)}/retract`"), "a longer URL satisfied the route"
    for url in ("`/api/tds-workspace/challans/${id}`", "`/api/tds-workspace/challans/${encodeURIComponent(id)}`",
                '"/api/tds-workspace/challans/" + id', "'/api/tds-workspace/challans/' + id", '"/api/tds-workspace/challans/abc"'):
        assert route.search(url), f"a URL that does reach the route was not matched: {url}"
    middle = _pattern("/api/x/{a}/lines")                  # a parameter that is NOT last keeps the old, looser reading
    assert middle.search("`/api/x/${id}/lines`")


def test_a_static_route_beside_a_parameterised_one_does_not_make_it_look_reached():
    """POST-A-272. `GET /challans/unlinked` (the worklist) is a URL that also fits `GET /challans/{challan_id}`, so the route nothing calls read
    as reached the day the worklist was wired to a screen and its budget went stale. A URL naming a static sibling reaches the sibling."""
    param = "/api/tds-workspace/challans/{challan_id}"
    sib = _literal_siblings(param, "GET")
    assert "unlinked" in sib, f"the static sibling was not found among {sib}"
    pat = _pattern(param, sib)
    assert not pat.search("`/api/tds-workspace/challans/unlinked?limit=${n}`"), "a static sibling's URL reached the parameterised route"
    assert not pat.search('"/api/tds-workspace/challans/unlinked"')
    for url in ("`/api/tds-workspace/challans/${id}`", '"/api/tds-workspace/challans/" + id', '"/api/tds-workspace/challans/abc"',
                '"/api/tds-workspace/challans/unlinked-1"'):
        assert pat.search(url), f"a URL that does reach the parameterised route was not matched: {url}"
    assert _literal_siblings("/api/tds-workspace/challans", "GET") == (), "only a path ending in a parameter has literal siblings"


def test_the_route_scan_still_sees_the_app(unreached):
    """A scan that stops matching keeps passing while checking nothing."""
    assert len(_routes()) > 500, (
        "the app mounts far fewer routes than expected — the scan is probably "
        "reading a half-imported app, not a shrunken product")


def test_no_module_exceeds_its_unreachable_budget(unreached):
    over = {
        prefix: (len(items), BUDGET.get(prefix, 0), items)
        for prefix, items in unreached.items()
        if len(items) > BUDGET.get(prefix, 0)
    }
    assert not over, "\n".join(
        f"{prefix}: {found} unreachable, budget {allowed} — {items}"
        for prefix, (found, allowed, items) in sorted(over.items())
    ) + (
        "\n\nAn endpoint no screen calls cannot be used by a CA, however well "
        "it is tested. Wire it up, or raise the budget in the same commit and "
        "say why."
    )


def test_the_total_is_what_the_per_prefix_budgets_add_up_to():
    """A total above the sum is slack the ratchet cannot see (it stood 21 above from 24-09-2026 until 07-11-2026), and one below it is a budget no prefix can meet."""
    assert TOTAL_BUDGET == sum(BUDGET.values()), (
        f"TOTAL_BUDGET is {TOTAL_BUDGET} and the per-prefix budgets add up to {sum(BUDGET.values())}: lower (or raise, with a reason) one in the same commit as the other")


def test_the_total_only_goes_down(unreached):
    """The per-module budgets can hide a shuffle; the total cannot."""
    found = sum(len(v) for v in unreached.values())
    assert found <= TOTAL_BUDGET, (
        f"{found} endpoints reach no screen, budget {TOTAL_BUDGET}. Lower the "
        f"budget when you wire one up; raising it needs a reason.")


def test_nothing_hides_in_the_not_reached_list():
    """It is an exemption, so it has to stay small, real and reasoned.

    Every entry must name a route the app actually mounts — otherwise a
    renamed endpoint silently leaves the count AND the exemption behind — and
    must say WHY no screen calls it. The size cap is the point: this is not a
    second budget, and the moment it grows it is one.
    """
    routes = _routes()
    for key, reason in NOT_REACHED_BY_A_SCREEN.items():
        assert key in routes, (
            f"{key} is exempted here and the app does not mount it — either it "
            f"moved, in which case update the key, or it is gone, in which case "
            f"delete the entry")
        assert len(reason) > 40, (
            f"{key} needs a reason saying why NO SCREEN should call it, not a "
            f"note that none does")
    assert len(NOT_REACHED_BY_A_SCREEN) <= 3, (
        "this list is for endpoints whose caller is not a person at all. More "
        "than a handful means it has become a second budget under another "
        "name — put them back in BUDGET, where the ratchet can see them.")


def test_no_budget_entry_is_stale(unreached):
    """A budget that outlives its debt is how a ratchet stops ratcheting."""
    slack = {
        prefix: (allowed, len(unreached.get(prefix, [])))
        for prefix, allowed in BUDGET.items()
        if allowed > len(unreached.get(prefix, []))
    }
    assert not slack, (
        f"these budgets are above what the tree actually owes — lower them: "
        f"{ {p: f'budget {a}, actual {n}' for p, (a, n) in sorted(slack.items())} }"
    )
