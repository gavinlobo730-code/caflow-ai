"""
Migration 287 — the API's own Postgres role can read itc_reversal_register,
and every other table it needs, against a real Postgres.

WHAT THIS IS ABOUT
    Migration 285 created itc_reversal_register with RLS and a policy but no
    GRANT. `authenticated` was left holding REFERENCES/TRIGGER/TRUNCATE — the
    ACL noise a table has when nobody granted it anything. With USE_USER_JWT
    on, the API *is* `authenticated` as far as Postgres is concerned, so
    itc_register_service.for_period() got SQLSTATE 42501, PostgREST turned it
    into a 403, and "Compute from Books" 500ed for every client and every
    period from the moment 285 reached production.

WHY NOTHING CAUGHT IT
    Grants do not exist in mock mode, so the ~7,000-test suite could not see
    it. The migration-apply job DOES run real Postgres — but as a superuser,
    which every grant is irrelevant to. The only thing that finds this is a
    test that assumes the role the API actually runs as. That is this file.

THE INVARIANT, NOT THE ONE TABLE
    test_every_table_the_backend_can_read_the_api_can_read_too is the one that
    matters. Naming itc_reversal_register alone would pass forever the moment
    287 lands. Migration 269 gave service_role ALTER DEFAULT PRIVILEGES, so
    every new table gets the backend grant free and only the `authenticated`
    one has to be written by hand — which means this is a hole that reopens on
    its own, every time somebody creates a table. It should fail here rather
    than in production a day later.

    269 deliberately did NOT set default privileges for `authenticated`, and
    should not: `authenticated` is the browser's role through PostgREST, and
    several tables are SELECT-only for it on purpose. Writing the grant by hand
    is the correct design. Asserting it was the missing half.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode CI job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from tests._cross_tenant_rows import LEGACY_ROWS_ALLOWED
from tests._signed_in_writes_handed_back import hand_back

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="itc_reversal_register grant proof requires HARNESS_PG + psql",
)

# Tables `authenticated` is not meant to reach. Every one of these is either
# platform-operator machinery or migration scaffolding, and none of them is
# read by apps/api on the user-JWT path or by the frontend's PostgREST calls.
NOT_FOR_THE_API = {
    # Migration 956 (POST-A-614): an LLP's partners and the papers behind its Form 11 and Form 8. `services/llp_annual_service` is their one reader and writer, on
    # the service-role client and scoped to the firm and the client; a partner's name, capital and address are personal data no screen reads directly.
    "llp_partners", "llp_form_papers",
    # Migration 958 (POST-A-008): tables no route reads with a member's own sign-in and no screen reads at all, so the read was taken from every signed-in role. Five
    # have no reader in the product; `customer_payment_events` is the payment gateway's own notices, read and written by the webhook on the service-role client.
    "client_health_overrides", "customer_payment_events", "health_dimension_scores", "hsn_master", "retainer_clients", "tax_notices",
    # Migration 1011 (POST-A-023): the escalation engine is deleted, and nothing else read its two tables.
    "escalation_rules", "task_escalations",
    # Migration 1012 (POST-A-162): the routes that read these had no screen and are deleted. The export of a firm's records reads them on the service-role client.
    "account_group_mappings", "assignment_rules", "automation_executions", "automation_rules", "gst_portal_snapshots", "gst_sync_jobs", "itr_filing_versions",
    "reminder_settings",
    # Migration 963 (POST-B-159): a State's Labour Welfare Fund as the firm read it. `services/lwf_service` is its one reader and writer, on the service-role client;
    # the Settings page asks the API.
    "firm_lwf_amounts",
    # Migration 951 (POST-A-201): how an accepted proposal is billed, said by a Partner. Read and written by `services/proposal_follow_on_service`
    # with the service-role client only, because a proposal itself may be written by anybody who may write a client.
    "proposal_billing_terms",
    "schema_migrations",     # the migration runner's own bookkeeping
    # Its sibling: which migrations failed, so a permanently-broken one is not
    # retried forever and cannot re-apply its partial effects over a later fix.
    # Same reason as schema_migrations — deploy machinery, never application
    # data, and nothing in the API reads it.
    "schema_migration_failures",
    "platform_admins",       # cross-firm operator accounts; RLS would not save us
    "platform_audit",        # what those operators did
    # Three tables migrations 471 and 472 created for the backend ALONE (ops-14, ops-21). Each has row-level
    # security on, no policy and no grant to `authenticated`, which is the point, and every reader and writer is
    # the service-role client (`db_provider.service_db`); no screen reads any of them. The deny-list test below
    # proves the denial is real for each name.
    "scheduler_claims",      # which scheduled job a process holds, for which firm, until when: the lease that
                             # keeps two instances from both running a job. Runtime machinery, not application data.
    "email_outbox",          # the practice's queued mail: recipient addresses and message bodies, and the
                             # provider's own error codes. A browser read would hand any signed-in person every
                             # other person's queued mail.
    "email_suppressions",    # addresses the provider reported as a hard bounce or a complaint: personal data
                             # about people who are not the firm's users, read only by the sender.
    # Migration 480 (POST-A-004): the firm's year-lock PIN as a salted hash. It lives here and not in `firms`
    # precisely because every member of the firm can read `firms` over PostgREST; row-level security is on with
    # no policy and `authenticated` holds no privilege, which the deny-list test below proves for this name.
    "firm_lock_pins",
    # Migration 500 (POST-A-233): the CA's own answers for the Form 3CD clauses the product cannot derive, and whether the
    # checklist is finalised. Its one reader and writer is the income-tax router on the service-role client
    # (`form_3cd_service`); no screen touches it over PostgREST, and a signed-in write of the status would have bypassed
    # the approver check the route asks.
    "tax_audit_checklists",
    # Migration 512 (POST-A-260): four AI tables whose read policy nobody had read, taken from every signed-in role. None of the
    # four is read over PostgREST: `ai_summaries` (the executive dashboard and compliance summary cache, keyed by the asker's
    # client scope, so a Partner's row names every client and the practice's revenue) has one reader, the repository's
    # `get_summary`, on the service-role client; the other three have no reader at all. The deny-list test below proves the
    # denial is real for each name.
    "ai_context_windows",
    "ai_summaries",
    "ai_feedback",
    "ai_actions",
    # Migration 798 (POST-B-279): the keys the money-document creates are sent with, so a save sent again makes no second
    # document. Row-level security on, nothing granted to a signed-in role; its one reader and writer is
    # `services/idempotency` on the service-role client, and no screen reads it.
    "idempotent_requests",
    # Migration 799 (POST-B-008): who opened a person's payroll, bank or document record, or exported it. Row-level security on,
    # nothing granted to a signed-in role; it is appended and read by `services/personal_data_access` on the service-role client
    # alone, and the audit log screen reads it through the API.
    "personal_data_access_log",
    # Migration 800 (POST-B-009): the register of people's requests about their data and the breach register. Row-level security
    # on, nothing granted to a signed-in role; the data-protection routes read and write them on the service-role client.
    "data_principal_requests",
    "personal_data_breaches",
    # Migration 803 (POST-B-324): the central list of due-date extensions. Row-level security on, nothing granted to a signed-in
    # role; the platform routes write it and every firm reads it through the API, on the service-role client.
    "due_date_extensions",
    # Migration 801 (POST-B-147): the salary TDS certificates uploaded from TRACES. Row-level security on, nothing granted to a
    # signed-in role; the staff routes and the employee portal read and write it on the service-role client.
    "employee_tax_certificates",
    # Migration 812 (POST-B-217): a client's recipes (bills of materials) and their components. Row-level security on, nothing granted
    # to a signed-in role; the API reads and writes both on the service-role client, and saves through save_bill_of_materials.
    "bills_of_materials",
    "bill_of_materials_components",
    # Migration 813 (POST-B-217): a client's production runs, their components and their conversion costs. Row-level security
    # on, nothing granted to a signed-in role; the API reads and writes them on the service-role client.
    "production_vouchers",
    "production_voucher_components",
    "production_voucher_costs",
    # Migrations 911, 912 and 915 (POST-C-031, POST-A-850, POST-A-806, POST-C-151): a client's portal statement openings, the months it furnished
    # early, an employee's voluntary provident fund, and a company's share count. Row-level security on, nothing granted to a signed-in role; the
    # API reads and writes each on the service-role client after it has asserted the client.
    "gst_portal_statement_openings",
    "gst_iff_furnished",
    "payroll_voluntary_pf",
    "goods_accrual_lines",   # migration 985
    "goods_accruals",   # migration 985
    "goods_receipts_billed",   # migration 985
    "loan_schedules",   # migration 984
    "loan_instalments",   # migration 984
    "bill_of_entry_lines",   # migration 969
    "customs_duty_refunds",   # migration 969
    "fixed_asset_gst_uses",   # migration 971
    "fixed_asset_valuations",   # migration 1002
    "fixed_asset_valuation_lines",   # migration 1002
    "isd_recipient_years", "isd_transfers", "isd_service_users", "isd_documents", "isd_document_lines", "isd_returns",   # migration 1003
    "gst_tds_deductions", "gst_tds_not_due", "gst_tds_returns", "gst_tds_credits",   # migration 1004
    "party_refunds", "party_refund_lines",   # migration 1007
    "gst_exempt_turnover_exclusions",   # migration 971
    "gstr2b_variance_reviews",   # migration 972
    "gstr1a_statements",   # migration 974
    "gstr5_returns",   # migration 1010
    "gst_rate_list",   # migration 976
    "tds_challan_statement_payees",   # migration 977
    "tds_challan_statements",   # migration 977
    "xbrl_filing_classes",   # migration 986
    "payroll_claim_kinds",   # migration 987
    "payroll_claims",   # migration 987
    "payroll_flexible_plans",   # migration 987
    "trade_document_deliveries",   # migration 988
    "client_invoice_looks",   # migration 989
    "client_month_summaries", "client_month_summary_sends",   # migration 990
    "questionnaire_lists", "client_questionnaires", "client_questionnaire_answers",   # migration 998
    "staff_teams", "staff_team_members", "staff_team_clients",   # migration 1001
    "item_freight_measures",   # migration 991
    "stock_write_off_credits",   # migration 992
    "payroll_pf_terms",   # migration 993
    "payroll_pay_head_formulas",   # migration 994
    "cost_centre_parents", "cost_centre_split_rules", "cost_centre_budgets",   # migration 995
    "chart_groups", "chart_group_accounts",   # migration 996
    "payroll_leave_settings",   # migration 981
    "payroll_leave_kinds",   # migration 981
    "payroll_leave_holidays",   # migration 981
    "payroll_leave_openings",   # migration 981
    "payroll_leave_requests",   # migration 981
    "gratuity_provisions",   # migration 979
    "payroll_employer_nps",   # migration 978
    "client_equity_shares",
    # Migration 814 (POST-B-217): a run's by-products, scrap and joint products, the same shape.
    "production_voucher_outputs",
    # Migration 791 (PRE-B-002): the scheduled reports the daily run prepared, where their files are stored, who each was sent to and
    # who sent it. Row-level security is on and `authenticated` holds no privilege, which is the point: the daily run and the
    # scheduled-report routes read and write it on the service-role client, and the screen reaches it only through those routes.
    "scheduled_report_runs",
    # Migration 792 (POST-B-350): each request to delete a firm permanently, its 24-hour wait and who cancelled or confirmed it. The
    # platform routes read and write it on the service-role client for an administrator `require_platform_admin_mfa` has judged;
    # no firm member, signed in or not, has any business with it, so `authenticated` and `anon` hold no privilege (the platform_audit
    # shape).
    "platform_purge_requests",
    # Migration 822 (POST-A-700): the steps of a permanent delete and the rows found broken before it, read and written only by
    # `platform_purge_firm_step` and the platform routes on the service-role client; the platform_purge_requests shape.
    "platform_purge_steps", "platform_purge_broken",
    # Migration 538 (POST-A-305): ten tables the signed-in role neither reads nor writes (nine that nothing in `apps/api` or
    # `apps/web` uses at all, found by the table-use scanner and a grep of both trees, and one used only on `service_db`), each of
    # which held every privilege for every signed-in member behind a firm policy. 538 took every privilege away from
    # `authenticated`, `anon` and PUBLIC. The deny-list test below proves the denial is real. (An eleventh,
    # which only production had, was dropped by migration 933.)
    "ai_trigger_registry",   # nothing reads or writes it
    "entity_addresses",      # nothing reads or writes it (the entities screen reads `entities` alone)
    "entity_documents",      # nothing reads or writes it
    "lead_activities",       # nothing reads or writes it (the lifecycle router writes `leads` alone)
    "lead_contacts",         # nothing reads or writes it
    "pending_invites",       # nothing reads or writes it (a staff invite is a `users` row)
    "permission_grants",     # nothing reads or writes it (the per-person grid is `user_permissions`)
    "recurring_journal_template_lines",  # read and written only by the recurring-journal service on `service_db`
    "retainer_logs",         # nothing reads or writes it
    "team_members",          # the retired staff table (`users` is the staff table; three comments still mention it)
    # Migration 543 (POST-A-327, POST-A-333): three tables with no reader and no writer anywhere (the table-use scanner finds a
    # retention-position tuple naming the first and nothing for the other two; `apps/web` names none of them; production holds no
    # row in any). Each held every write verb for every signed-in member, behind migration 540's trigger alone. 543 took every
    # privilege away from `authenticated`, `anon` and PUBLIC and gave `service_role` its four explicitly. The deny-list test below
    # proves the denial is real for each name.
    "activity_logs",
    "ai_evidence",
    "ai_signals",
    # Migration 549 (POST-A-339): the twenty-three payroll tables. `apps/web` reads and writes none of them since POST-A-010, and
    # every query `apps/api` makes on them is made with the privileged client, naming the firm (POST-A-339 step 1, merged and
    # running before 549); 549 took every privilege away from `authenticated`, `anon` and PUBLIC, and their row policies stay as
    # the second lock. They are not the user-JWT path's to read, which is what this list says. The deny-list test below proves the
    # denial is real for each name. (`salary_slips` is a view over them and is closed with them; this list holds base tables.)
    "payroll_employees", "payroll_runs", "payroll_slips", "payroll_run_transitions",
    "salary_structures", "payroll_salary_revisions", "payroll_loans", "payroll_perquisites",
    "payroll_one_time_earnings", "attendance", "leave_balances", "bonus_declarations", "bonus_disqualifications",
    "payroll_loan_recoveries", "payroll_settlements", "payroll_settlement_components",
    "statutory_remittances", "epfo_ecr_filings",
    "payroll_it_declarations", "payroll_it_declaration_items",
    "client_payroll_settings", "client_pt_registrations", "firm_pt_slabs",
    # Migration 550 (POST-A-339): the eight bank tables, on the same reasoning as the payroll group above. `apps/web` has read
    # none of them since POST-A-010; every query `apps/api` makes on them is made with the privileged client, naming the firm and
    # the client the caller's role would have been limited to; 550 took every privilege away from `authenticated`, `anon` and
    # PUBLIC, and their row policies stay as the second lock. (`bank_register` and `bank_reconciling_items`, the two reports over
    # them, lost EXECUTE in the same migration; this list holds tables.)
    "bank_accounts", "bank_statements", "bank_transactions", "bank_transaction_splits",
    "bank_reconciliation_matches", "bank_matching_rules", "bank_reconciliations", "bank_statement_column_mappings",
    # Migration 551 (POST-A-339): the document tables (five of them until migration 879 dropped the retired store's three), on the same reasoning. `apps/web` has read none of them since
    # POST-A-010 (the Documents page, the vault, the portal page and the bank entry's attachment ask the API), every query
    # `apps/api` makes on them is made with the privileged client naming the firm (the document repository and the three document
    # routers), and 551 took every privilege away from `authenticated`, `anon` and PUBLIC; their row policies stay as the second
    # lock. (`entity_documents` lost its privileges in 538.)
    "client_documents", "document_requests",
    # Migration 617 (POST-A-056): the two GSTR-8 amendment tables (Table 4 and 4.1). Created for the API's privileged client alone,
    # which is their one reader and writer (`ecommerce_operator_service`, naming the firm and the client after the route's own
    # client check); `authenticated`, `anon` and PUBLIC hold no privilege, and the deny-list test below proves it for each name.
    "ecommerce_operator_supply_amendments", "ecommerce_operator_unregistered_supply_amendments",
    # Migration 620 (POST-A-092): the marks that a document's stock was put right by hand. Created for the API's privileged client
    # alone, which is its one reader and writer (the stock-effect retry service, naming the firm and the client); `authenticated`,
    # `anon` and PUBLIC hold no privilege, and the deny-list test below proves it.
    "stock_effect_settlements",
    # Migration 641 (POST-A-082): a mid-year client's payroll opening position per employee, a payroll table like the twenty-three
    # above; the API's privileged client is its only reader and writer, and `authenticated`, `anon` and PUBLIC hold no privilege.
    "payroll_opening_positions",
    # Migration 901 (POST-A-084): what an employee furnished of another employer's salary and tax in the year, a payroll table like
    # the one above; the API's privileged client is its only reader and writer, and `authenticated`, `anon` and PUBLIC hold no
    # privilege.
    "payroll_other_employer_salary",
    # Migration 671 (POST-A-212): how long one filing of each kind takes in this firm. Its review of 17-11-2026 took the read away
    # too: `repositories/compliance_effort_repository.py` reads and writes it through the privileged client naming the firm, and
    # `authenticated`, `anon` and PUBLIC hold no privilege.
    "compliance_effort_estimates",
    # Migration 715 (POST-A-057): what a bulk GSTR-2B drop did to each file. `services/gst_2b_drop_record` reads and writes both
    # through the privileged client naming the firm, and `authenticated`, `anon` and PUBLIC hold no privilege.
    "gstr2b_bulk_drops",
    "gstr2b_bulk_drop_files",
    # Migration 765 (POST-A-486): which sessions a login is signed in on. `services/login_devices_service` reads and writes it through
    # the privileged client naming the firm and the member, and `authenticated`, `anon` and PUBLIC hold no privilege (a person's
    # session id and address are not for the browser's own role to read).
    "login_sessions",
    # Migration 830 (POST-A-589): a team member's yearly appraisal. `services/team_appraisal_service` reads and writes it through the
    # privileged client naming the firm, and the routes decide who sees which (a Partner every one, a member their own);
    # `authenticated`, `anon` and PUBLIC hold no privilege and no policy exists.
    "team_appraisals",
    # Migration 831 (POST-B-083): the batch bill upload queue, one row per uploaded file. `services/bill_upload_service` reads and writes it through the privileged client naming the firm, and
    # `authenticated`, `anon` and PUBLIC hold no privilege; its policies are defence in depth.
    "bill_upload_items",
    # Migration 833 (POST-A-202): a request that a client accept a stored document, answered once through a link. `services/document_acceptance_service` reads and writes it through the privileged client naming the firm, and
    # `authenticated`, `anon` and PUBLIC hold no privilege; its policies are defence in depth.
    "document_acceptance_requests",
    # Migration 834 (POST-A-203): the firm's own document types, beside the built-in ones. `services/client_document_types` reads and writes it through the privileged client naming the firm, and
    # `authenticated`, `anon` and PUBLIC hold no privilege; its policies are defence in depth.
    "client_document_types",
    # Migration 835 (POST-B-322): the firm's rule for reminding clients of open document requests. `services/client_reminder_service` reads and writes it through the privileged client naming the firm, and
    # `authenticated`, `anon` and PUBLIC hold no privilege; its policies are defence in depth.
    "client_reminder_settings",
    # Migration 836 (POST-A-205): a books export prepared in the background. `services/data_export_job_service` reads and writes it through the privileged client naming the firm, and
    # `authenticated`, `anon` and PUBLIC hold no privilege; its policies are defence in depth.
    "data_export_jobs",
    # Migration 771 (POST-A-485, POST-A-497): a sign-up link as the server holds it (the hash of its secret and the firm and person names
    # typed on the form), one row per address and no firm, because the person has not signed up yet. `services/signup_link_service`
    # reads and writes it through the privileged client alone (`repositories/signup_link_repository`); `authenticated`, `anon` and
    # PUBLIC hold no privilege and no policy exists, and the deny-list test below proves it.
    "signup_links",
    # Migration 772 (POST-A-499): who of a purged firm had a sign-in account, written by the platform administrator's purge (behind MFA)
    # before the firm's rows go and read by `core/auth` for the caller's own verified account alone, both on the privileged client;
    # `authenticated`, `anon` and PUBLIC hold no privilege and no policy exists, and the deny-list test below proves it.
    "closed_account_markers",
    # Migration 777 (POST-A-544): the related-party register. `entities` holds a PAN, a date of birth, a phone number and an address,
    # and the server shows a member who is not firm-wide only the entities of their own clients; the database's row rule asked the
    # firm alone, so a hand-made request was answered with the whole register. The server has read all three with its own client
    # since 22-11-2026 and no screen reads them over PostgREST, so 777 took every privilege from `authenticated`, `anon` and PUBLIC.
    # The deny-list test below proves the denial is real for each name.
    "entities",
    "entity_relationships",
    "entity_to_entity_relationships",
    # Migration 806 (POST-A-605): five tables the API alone uses: the report schedules, the tax-audit rows, the loans, the fixed
    # deposits and the tax plans. Their readers and writers moved to the service-role client first, 806 took every privilege
    # from `authenticated` and `anon`, and the row policies stay as the second lock. The deny-list test below proves the
    # denial is real for each name.
    "scheduled_reports", "tax_audits", "loans", "fixed_deposits", "tax_planning_records",
    # Migration 849 (POST-B-261): the firm's published data-rights notice (how a person asks, who answers, the grievance
    # period under rule 14 of the DPDP Rules). Read and written by `services/data_rights_service` with the service-role
    # client only, and no screen reads it over PostgREST, so 849 grants `authenticated` and `anon` nothing; the row policy
    # stays as the second lock.
    "data_rights_notices",
    # Migration 852 (POST-A-724): the register of no-deduction declarations (Forms 15G, 15H and 121) a payer receives. Read and
    # written by `services/no_deduction_declaration_service` with the service-role client only; 852 grants `authenticated` and
    # `anon` nothing, and the row policies stay as the second lock.
    "no_deduction_declarations",
    # Migration 853 (POST-A-612): a client's business turnover for a year, the s.194Q buyer test. Read and written by
    # `services/buyer_turnover_service` with the service-role client only; 853 grants `authenticated` and `anon` nothing.
    "client_business_turnover",
    # Migration 866 (POST-A-597): the days of a month an asset worked extra shifts. Read by `services/fixed_asset_shift_days` and the books
    # export with the service-role client only, after the route has asked whether the caller may see the client, and written by one
    # function only it may call; 866 grants `authenticated` and `anon` nothing.
    "fixed_asset_shift_days",
    # Migration 869 (POST-A-750): which part of the cost of goods made a client's ledger is, for Form 3CD clause 40. Read and written by
    # `services/clause_40_service` with the service-role client only; 869 grants `authenticated` and `anon` nothing.
    "manufacturing_ledgers",
    # Migration 870 (POST-B-221): stock moved between two registrations of one client, and the invoice that answers for it. Read and written by
    # `services/stock_transfer_supply_service` with the service-role client only; 870 grants `authenticated` and `anon` nothing.
    "stock_transfer_supplies",
    # Migration 871 (POST-B-130): the years a client opted out of the new regime or withdrew the option. Read and written by
    # `services/regime_election_service` with the service-role client only; 871 grants `authenticated` and `anon` nothing.
    "regime_elections",
    # Migration 872 (POST-A-770): the receipt vouchers and refund vouchers of advances. Read and written by `services/advance_voucher_service`
    # and read by GSTR-1's Table 13 with the service-role client only; 872 grants `authenticated` and `anon` nothing.
    "advance_vouchers",
    # Migration 876 (POST-B-205): the customer groups that share a price list. Read and written by `services/customer_group_service` with the
    # service-role client only; 876 grants `authenticated` and `anon` nothing.
    "customer_groups",
    # Migration 873 (POST-B-100): whether a supplier's GSTR-3B was found filed. Read and written by `services/supplier_return_check_service`
    # (and read by `supplier_reliability`) with the service-role client only; 873 grants `authenticated` and `anon` nothing.
    "supplier_return_checks",
    # An old voucher and the parties it moved (944): written by the import's own database functions and read by `services/carried_over_voucher_service` with
    # the service-role client only.
    "carried_over_vouchers", "carried_over_voucher_parties",
    # Whether the State's Labour Welfare Fund Act reaches a client (947): the payroll routes read and write it with the service-role client only, as
    # they do the client's other payroll settings.
    "client_lwf_registrations",
    # A client's own pay heads and what each employee has of them (967): `services/pay_head_service` with the service-role client only.
    "payroll_pay_heads", "payroll_employee_pay_heads",
    # Migration 874 (POST-B-139): what a supplier was credited earlier in the year than the client's books came here. Read and written by
    # `services/vendor_tds_carried_in_service` (and read by `vendor_tds`) with the service-role client only; 874 grants nobody else anything.
    "vendor_tds_carried_in",
    # Migration 924 (POST-B-325): a member's week of time sent for approval, and an invoice of time that asks for less than the time was worth. Read and
    # written by `services/timesheet_service` and `services/time_billing_service` with the service-role client only; 924 grants nobody else anything.
    "timesheet_weeks", "time_write_downs",
    # Migration 927 (POST-A-206): a firm's own stages for a kind of obligation. Read and written by `services/obligation_stage_lists_service` with the
    # service-role client only; 927 grants nobody else anything.
    "obligation_stage_lists",
    # Migration 929 (POST-A-068): the day a client's income-tax papers for a year were in hand. Read and written by `services/filing_season_service`
    # with the privileged client, naming the firm and the client.
    "itr_papers_received",
    # Migration 931 (POST-B-132): who signs a client's TDS statements. Read and written by `services/tds_statement_file_service` with the privileged
    # client, naming the firm and the client.
    "client_tds_signatories",
    # Migration 878 (POST-B-086): a monthly AI limit for one person or one feature. Read by the budget gate and written by
    # `services/ai_usage_service` with the service-role client only; 878 grants nobody else anything.
    "ai_usage_limits",
}
# Scaffolding left behind by data migrations. Prefixed, not enumerated, because
# the next one will have a different number.
SCAFFOLD_PREFIXES = ("_backup_", "_mig")

FIRM = "f7000000-0000-0000-0000-000000000001"
OTHER_FIRM = "f7000000-0000-0000-0000-000000000002"
ASSIGNED = "c7000000-0000-0000-0000-000000000001"
UNASSIGNED = "c7000000-0000-0000-0000-000000000002"
EXEC_AUTH = "77777777-7777-7777-7777-777777777777"
EXEC_USER = "d7000000-0000-0000-0000-000000000001"
JE_ASSIGNED = "a7000000-0000-0000-0000-000000000001"
JE_UNASSIGNED = "a7000000-0000-0000-0000-000000000002"
# Two more posted journals with NO register row against them. The unique index
# uq_itc_reversal_register_journal means an insert naming an already-registered
# journal fails on the constraint, not on the policy — which would make the
# write tests below pass without ever exercising RLS.
JE_SPARE_ASSIGNED = "a7000000-0000-0000-0000-000000000004"
JE_SPARE_UNASSIGNED = "a7000000-0000-0000-0000-000000000005"

SEED = f"""
INSERT INTO auth.users (id) VALUES ('{EXEC_AUTH}') ON CONFLICT DO NOTHING;
INSERT INTO firms (id,name,email) VALUES
  ('{FIRM}','F','f7@t.in'), ('{OTHER_FIRM}','G','g7@t.in');
INSERT INTO clients (id,firm_id,client_name,entity_type) VALUES
  ('{ASSIGNED}','{FIRM}','Assigned','Proprietorship'),
  ('{UNASSIGNED}','{FIRM}','Unassigned','Proprietorship');
INSERT INTO users (id,firm_id,full_name,email,role,auth_user_id)
  VALUES ('{EXEC_USER}','{FIRM}','Exec','exec7@t.in','Executive','{EXEC_AUTH}');
INSERT INTO user_client_assignments (user_id,client_id,firm_id)
  VALUES ('{EXEC_USER}','{ASSIGNED}','{FIRM}');
INSERT INTO journal_entries
  (id, firm_id, client_id, entry_date, narration, entry_type, is_posted, status)
VALUES
  ('{JE_ASSIGNED}','{FIRM}','{ASSIGNED}','2026-03-31','Rule 37 reversal','Journal',true,'posted'),
  ('{JE_UNASSIGNED}','{FIRM}','{UNASSIGNED}','2026-03-31','Rule 37 reversal','Journal',true,'posted'),
  ('{JE_SPARE_ASSIGNED}','{FIRM}','{ASSIGNED}','2026-04-30','Spare','Journal',true,'posted'),
  ('{JE_SPARE_UNASSIGNED}','{FIRM}','{UNASSIGNED}','2026-04-30','Spare','Journal',true,'posted');
INSERT INTO itc_reversal_register
  (firm_id, client_id, journal_entry_id, kind, reason_code, period, igst_paise)
VALUES
  ('{FIRM}','{ASSIGNED}','{JE_ASSIGNED}','reversal','rule_37','032026',500000),
  ('{FIRM}','{UNASSIGNED}','{JE_UNASSIGNED}','reversal','rule_37','032026',700000);
"""


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"]
    if tuples:
        args += ["-tA"]
    args += ["-c", sql]
    return subprocess.run(args, capture_output=True, text=True)


def _as_user(sql: str, auth_uid: str = EXEC_AUTH) -> str:
    """Run sql the way PostgREST does: role `authenticated`, JWT claims set."""
    claims = json.dumps({"sub": auth_uid, "role": "authenticated"}).replace("'", "''")
    return (f"SET LOCAL ROLE authenticated; "
            f"SELECT set_config('request.jwt.claims', '{claims}', true); {sql}")


@pytest.fixture()
def seeded_db(pg_template):
    admin = _ADMIN.strip()
    dbname = f"itcg_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not clone the migrated template")
    dsn = f"{admin} dbname={dbname}"
    try:
        seed = _psql(dsn, SEED)
        assert seed.returncode == 0, f"seed failed: {seed.stderr}"
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


def _rows(result: subprocess.CompletedProcess) -> list[str]:
    return [line for line in result.stdout.strip().splitlines() if line]


# ── The invariant ────────────────────────────────────────────────────────────

def test_every_table_the_backend_can_read_the_api_can_read_too(seeded_db):
    """The mirror of R269's invariant, and the half that was missing.

    R269 asserts: if `authenticated` can read it, service_role must be able to.
    That direction was already covered — and it passed all the way through the
    285 outage, because service_role COULD read itc_reversal_register. It was
    `authenticated` that could not.
    """
    result = _psql(seeded_db, """
        SELECT c.relname
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r','p')
          AND has_table_privilege('service_role', c.oid, 'SELECT')
          -- A table granted COLUMN BY COLUMN is readable by the API (migration 497 hides one column of
          -- client_portal_users this way); a table-level check alone called it unreachable.
          AND NOT has_any_column_privilege('authenticated', c.oid, 'SELECT')
        ORDER BY c.relname;
    """, tuples=True)
    assert result.returncode == 0, result.stderr
    unreachable = [
        t for t in _rows(result)
        if t not in NOT_FOR_THE_API and not t.startswith(SCAFFOLD_PREFIXES)
    ]
    assert not unreachable, (
        "these tables cannot be read by `authenticated`, which is the role the "
        "API runs as under USE_USER_JWT and the role every direct PostgREST "
        "call from the frontend uses. PostgREST answers 403 and the endpoint "
        "500s. Add `GRANT SELECT... TO authenticated` in the migration that "
        f"created them, or add them to NOT_FOR_THE_API with a reason: {unreachable}"
    )


def test_the_operator_tables_stay_out_of_reach(seeded_db):
    """The deny-list above is only honest if the things on it really are
    denied. If a migration ever grants `authenticated` on platform_admins, the
    invariant above would go on passing while cross-firm operator rows became
    readable by any logged-in user."""
    for table in sorted(NOT_FOR_THE_API):
        r = _psql(seeded_db,
                  f"SELECT has_table_privilege('authenticated','public.{table}','SELECT');",
                  tuples=True)
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "f", (
            f"`authenticated` gained SELECT on {table} — it is on the deny-list "
            "precisely because no end user should read it"
        )


# ── The table that broke ─────────────────────────────────────────────────────

def test_the_signed_in_role_reads_the_register(seeded_db):
    """The exact grant migration 285 omitted: SELECT is what 500ed, and a signed-in session still reads the register (the GSTR-3B
    computation's period read below is made as the caller)."""
    r = _psql(seeded_db,
              "SELECT has_table_privilege('authenticated','public.itc_reversal_register','SELECT');",
              tuples=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "t", "`authenticated` cannot SELECT itc_reversal_register — this is the 403 that broke Compute from Books"


@pytest.mark.parametrize("privilege", ["INSERT", "UPDATE", "DELETE"])
def test_since_migration_595_the_register_is_written_by_the_api_role_and_not_by_a_signed_in_session(seeded_db, privilege):
    """Recording a reversal needed INSERT, UPDATE and DELETE as the caller while the API wrote with the caller's sign-in (287 granted
    them). Since POST-A-008's GST tranche the API writes the register with its privileged client and migration 595 took the three away
    from `authenticated`, so a reversal is recorded by `service_role` and a hand-made request cannot write one."""
    r = _psql(seeded_db,
              f"SELECT has_table_privilege('authenticated','public.itc_reversal_register','{privilege}'), "
              f"has_table_privilege('service_role','public.itc_reversal_register','{privilege}');",
              tuples=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "f|t", f"{privilege}: authenticated|service_role = {r.stdout.strip()}"


def test_the_backend_role_keeps_its_own_dml(seeded_db):
    """service_role got this free from migration 269's default privileges.
    287 states it explicitly; this pins that it is still true either way."""
    r = _psql(seeded_db, """
        SELECT has_table_privilege('service_role','public.itc_reversal_register','SELECT'),
               has_table_privilege('service_role','public.itc_reversal_register','INSERT');
    """, tuples=True)
    assert r.stdout.strip() == "t|t", r.stdout


def test_the_period_read_the_endpoint_makes_actually_returns_rows(seeded_db):
    """for_period() issues exactly this shape. Reproducing it as `authenticated`
    is the closest a test can get to the request that 500ed."""
    r = _psql(seeded_db, _as_user(f"""
        SELECT count(*) FROM itc_reversal_register
         WHERE firm_id='{FIRM}' AND client_id='{ASSIGNED}' AND period='032026';
    """), tuples=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1] == "1", (
        "the register read the GSTR-3B computation makes returned nothing"
    )


# ── Isolation, which 287 also rewrites to the house shape ────────────────────

def test_another_firms_reversals_are_not_visible(seeded_db):
    # Plants a row migration 565 refuses (a row naming another firm's client): LEGACY_ROWS_ALLOWED switches its six triggers off in this throwaway database; see tests/_cross_tenant_rows.py.
    r = _psql(seeded_db, LEGACY_ROWS_ALLOWED + f"""
        INSERT INTO journal_entries
          (id, firm_id, client_id, entry_date, narration, entry_type, is_posted, status)
        VALUES ('a7000000-0000-0000-0000-000000000003','{OTHER_FIRM}','{ASSIGNED}',
                '2026-03-31','x','Journal',true,'posted');
        INSERT INTO itc_reversal_register
          (firm_id, client_id, journal_entry_id, kind, reason_code, period, igst_paise)
        VALUES ('{OTHER_FIRM}','{ASSIGNED}','a7000000-0000-0000-0000-000000000003',
                'reversal','rule_37','032026',999);
    """)
    assert r.returncode == 0, f"admin seed of the other firm's row failed: {r.stderr}"
    r = _psql(seeded_db, _as_user(
        f"SELECT count(*) FROM itc_reversal_register WHERE firm_id='{OTHER_FIRM}';"),
        tuples=True)
    assert r.stdout.strip().splitlines()[-1] == "0", (
        "one firm read another firm's ITC reversals"
    )


def test_an_unassigned_clients_reversals_are_not_visible(seeded_db):
    """Same firm, so firm isolation alone lets this through — 285's policy did.
    The RESTRICTIVE assignment scope 287 adds is what stops it."""
    r = _psql(seeded_db, _as_user(
        f"SELECT count(*) FROM itc_reversal_register WHERE client_id='{UNASSIGNED}';"),
        tuples=True)
    assert r.stdout.strip().splitlines()[-1] == "0", (
        "a staff member unassigned from this client read its ITC reversals"
    )


def test_a_write_for_an_unassigned_client_is_refused(seeded_db):
    """WITH CHECK, not just USING — otherwise a user could declare a reversal
    on a return they cannot read back. Measured with the signed-in write handed back (migration 595 took it away, so without it the
    privilege would refuse first and this would pass for the wrong reason): the policy is the second lock."""
    assert hand_back(seeded_db, ["itc_reversal_register"]) == ["itc_reversal_register"]
    r = _psql(seeded_db, _as_user(f"""
        INSERT INTO itc_reversal_register
          (firm_id, client_id, journal_entry_id, kind, reason_code, period, igst_paise)
        VALUES ('{FIRM}','{UNASSIGNED}','{JE_SPARE_UNASSIGNED}','reversal','rule_37','042026',100);
    """))
    assert r.returncode != 0, (
        "wrote an ITC reversal for a client the caller is not assigned to"
    )


def test_an_assigned_client_can_still_be_written(seeded_db):
    """The negative control for the two tests above: if the RESTRICTIVE policy
    were simply refusing everything, they would both pass for the wrong reason. With the write handed back, as above."""
    assert hand_back(seeded_db, ["itc_reversal_register"]) == ["itc_reversal_register"]
    r = _psql(seeded_db, _as_user(f"""
        INSERT INTO itc_reversal_register
          (firm_id, client_id, journal_entry_id, kind, reason_code, period, igst_paise)
        VALUES ('{FIRM}','{ASSIGNED}','{JE_SPARE_ASSIGNED}','reversal','rule_37','042026',100);
    """))
    assert r.returncode == 0, (
        "the assignment policy is too tight — a user assigned to this client "
        f"cannot record its own reversal: {r.stderr}"
    )


def test_without_the_write_handed_back_even_an_assigned_clients_reversal_is_refused_by_the_privilege(seeded_db):
    """The first lock, as production holds it since migration 595: the same statement the test above writes is refused with 42501
    before the policy is asked."""
    r = _psql(seeded_db, _as_user(f"""
        INSERT INTO itc_reversal_register
          (firm_id, client_id, journal_entry_id, kind, reason_code, period, igst_paise)
        VALUES ('{FIRM}','{ASSIGNED}','{JE_SPARE_ASSIGNED}','reversal','rule_37','042026',100);
    """))
    assert r.returncode != 0 and "permission denied for table itc_reversal_register" in r.stderr, r.stderr or "it succeeded"


def test_the_old_policy_name_is_gone(seeded_db):
    """285's policy and 287's would both be PERMISSIVE and would OR together,
    so leaving the old one in place would silently defeat the new
    assignment scope. The DROP is load-bearing."""
    r = _psql(seeded_db, """
        SELECT count(*) FROM pg_policy
         WHERE polrelid = 'public.itc_reversal_register'::regclass
           AND polname = 'firm_staff_manage_itc_reversal_register';
    """, tuples=True)
    assert r.stdout.strip() == "0", (
        "migration 285's policy is still attached alongside 287's — being "
        "PERMISSIVE it ORs with the new one and re-opens unassigned clients"
    )
