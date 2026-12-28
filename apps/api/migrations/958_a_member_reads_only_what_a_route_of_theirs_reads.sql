-- 958_a_member_reads_only_what_a_route_of_theirs_reads.sql
-- Ledger POST-A-008, the read half of its last tranche (28-12-2026).
--
-- WHAT WAS WRONG. PostgREST answers for every table the signed-in role is granted. The access matrix observed the tables the browser reads;
-- the others were only listed. Observed for the first time, three things were found:
--
--   1. THE FIRM'S OWN PRACTICE. `clients.is_internal` is a Partner's alone (Guardrail G1), and the API's assignment read leaves it out for
--      everybody else (`core/authz.py`). The database's did not: an assignment row that names it (written before the door refused one, or by
--      the server) opened the practice's fee invoices, its ledger and some two hundred other tables to that member's own sign-in.
--   2. TABLES NOTHING READS FOR A MEMBER. No route any role may open reads them, and no screen does. The signed-in role could.
--   3. A ROLE WITH NO USE FOR A TABLE COULD READ IT. A Reviewer holds no accounting, year-end, team or billing permission, no screen shows
--      them these records, and a hand-made request did.
--
-- WHAT THIS DOES.
--   1. `can_access_client` and `my_assigned_client_ids` leave the practice out, so every policy that asks either does.
--   2. SELECT is taken from the signed-in role, the anonymous role and PUBLIC on the tables of (2). The server's role keeps it.
--   3. Each table of (3) gets ONE RESTRICTIVE SELECT policy, `<table>_read_tier`: the caller must hold at least one of the permissions a
--      route that reads the table asks for. The pairs are not a judgement: `tests/_read_map.py` reads them off the routes, erring on the
--      side of too many, and `tests/test_a_role_reads_only_what_a_route_of_theirs_reads_pg.py` fails when a route with another pair begins to
--      read one, because a policy narrower than a screen shows that screen an empty list and not a refusal.
--      Each permission is asked in a (SELECT ...) of its own, so it is asked once a query and not once a row (migration 525). `invoice:write` is on the
--      four tables a mail is worded from ahead of the route that needs it: the practice's fee invoice is mailed by whoever may write one (POST-A-960).
--
-- WHAT IT DOES NOT DO. The books themselves (the journal, invoices, bills, parties) stay readable by a Reviewer assigned to the client: the
-- GST, TDS and income-tax work a Reviewer may open is built from them on the Reviewer's own sign-in. A policy only narrows a member of staff:
-- a portal contact, who has no role, is still judged by the portal's own policy.
--
-- Idempotent. Reversible: the rollback puts back 530's two functions, drops the policies and gives SELECT back.

SELECT set_config('lock_timeout', '15s', true);

-- ── 1. the firm's own practice is no member's by assignment ─────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION public.can_access_client(p_client_id text)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
  SELECT
    p_client_id IS NULL
    OR COALESCE(public.get_my_role() = 'Partner', FALSE)
    OR EXISTS (
      SELECT 1
        FROM public.user_client_assignments a
        JOIN public.clients c ON c.id = a.client_id AND c.firm_id = a.firm_id AND NOT c.is_internal
       WHERE a.user_id = public.get_my_user_id()
         AND a.firm_id = public.get_my_firm_id()
         AND a.client_id::text = p_client_id
    );
$$;

CREATE OR REPLACE FUNCTION public.my_assigned_client_ids()
RETURNS SETOF text
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
  SELECT a.client_id::text
    FROM public.user_client_assignments a
    JOIN public.clients c ON c.id = a.client_id AND c.firm_id = a.firm_id AND NOT c.is_internal
   WHERE a.user_id = (SELECT public.get_my_user_id())
     AND a.firm_id = (SELECT public.get_my_firm_id())
$$;

-- ── 2. tables no route and no screen reads for anybody signed in ─────────────────────────────────────────────
REVOKE SELECT ON public.client_health_overrides FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.customer_payment_events FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.health_dimension_scores FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.hsn_master FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.retainer_clients FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.tax_notices FROM PUBLIC, authenticated, anon;

-- ── 3. a member reads these only with a permission some route that reads them asks for ─────────────────────
DROP POLICY IF EXISTS account_budgets_read_tier ON public.account_budgets;
CREATE POLICY account_budgets_read_tier ON public.account_budgets AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS auto_journal_suggestions_read_tier ON public.auto_journal_suggestions;
CREATE POLICY auto_journal_suggestions_read_tier ON public.auto_journal_suggestions AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner')));
DROP POLICY IF EXISTS automation_executions_read_tier ON public.automation_executions;
CREATE POLICY automation_executions_read_tier ON public.automation_executions AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('automation', 'read', 'Manager'))
      OR (SELECT public.my_permission('automation', 'write', 'Partner'))
      OR (SELECT public.my_permission('client', 'write', 'Manager'))
      OR (SELECT public.my_permission('document', 'write', 'Executive'))
      OR (SELECT public.my_permission('engagement', 'write', 'Manager'))
      OR (SELECT public.my_permission('pipeline', 'write', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS automation_rules_read_tier ON public.automation_rules;
CREATE POLICY automation_rules_read_tier ON public.automation_rules AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('automation', 'read', 'Manager'))
      OR (SELECT public.my_permission('automation', 'write', 'Partner'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS bills_of_entry_read_tier ON public.bills_of_entry;
CREATE POLICY bills_of_entry_read_tier ON public.bills_of_entry AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('compliance_record', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('gst', 'compute', 'Executive')));
DROP POLICY IF EXISTS capital_work_in_progress_read_tier ON public.capital_work_in_progress;
CREATE POLICY capital_work_in_progress_read_tier ON public.capital_work_in_progress AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('income_tax', 'compute', 'Executive'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner'))
      OR (SELECT public.my_permission('year_end', 'read', 'Executive'))
      OR (SELECT public.my_permission('year_end', 'write', 'Executive')));
DROP POLICY IF EXISTS client_lifecycle_events_read_tier ON public.client_lifecycle_events;
CREATE POLICY client_lifecycle_events_read_tier ON public.client_lifecycle_events AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('client', 'write', 'Manager'))
      OR (SELECT public.my_permission('engagement', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('pipeline', 'write', 'Manager')));
DROP POLICY IF EXISTS client_period_metrics_read_tier ON public.client_period_metrics;
CREATE POLICY client_period_metrics_read_tier ON public.client_period_metrics AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('analytics', 'read', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'read', 'Manager'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS client_profile_history_read_tier ON public.client_profile_history;
CREATE POLICY client_profile_history_read_tier ON public.client_profile_history AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('banking', 'read', 'Executive'))
      OR (SELECT public.my_permission('banking', 'write', 'Executive'))
      OR (SELECT public.my_permission('client', 'delete', 'Partner'))
      OR (SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('payroll', 'write', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS client_profiles_read_tier ON public.client_profiles;
CREATE POLICY client_profiles_read_tier ON public.client_profiles AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('banking', 'read', 'Executive'))
      OR (SELECT public.my_permission('banking', 'write', 'Executive'))
      OR (SELECT public.my_permission('client', 'delete', 'Partner'))
      OR (SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('payroll', 'write', 'Manager'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS cost_centres_read_tier ON public.cost_centres;
CREATE POLICY cost_centres_read_tier ON public.cost_centres AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('gst', 'compute', 'Executive'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS credit_note_allocations_read_tier ON public.credit_note_allocations;
CREATE POLICY credit_note_allocations_read_tier ON public.credit_note_allocations AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS customer_payment_links_read_tier ON public.customer_payment_links;
CREATE POLICY customer_payment_links_read_tier ON public.customer_payment_links AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.get_my_role()) IS NULL);
DROP POLICY IF EXISTS customer_payments_read_tier ON public.customer_payments;
CREATE POLICY customer_payments_read_tier ON public.customer_payments AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS debit_note_allocations_read_tier ON public.debit_note_allocations;
CREATE POLICY debit_note_allocations_read_tier ON public.debit_note_allocations AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner'))
      OR (SELECT public.my_permission('year_end', 'read', 'Executive'))
      OR (SELECT public.my_permission('year_end', 'write', 'Executive')));
DROP POLICY IF EXISTS email_templates_read_tier ON public.email_templates;
CREATE POLICY email_templates_read_tier ON public.email_templates AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('billing', 'read', 'Partner'))
      OR (SELECT public.my_permission('branding', 'read', 'Manager'))
      OR (SELECT public.my_permission('branding', 'write', 'Partner'))
      OR (SELECT public.my_permission('engagement', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('invoice', 'write', 'Executive'))
      OR (SELECT public.my_permission('portal', 'write', 'Executive')));
DROP POLICY IF EXISTS engagement_events_read_tier ON public.engagement_events;
CREATE POLICY engagement_events_read_tier ON public.engagement_events AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('engagement', 'read', 'Manager'))
      OR (SELECT public.my_permission('engagement', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS engagement_letters_read_tier ON public.engagement_letters;
CREATE POLICY engagement_letters_read_tier ON public.engagement_letters AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('banking', 'read', 'Executive'))
      OR (SELECT public.my_permission('banking', 'write', 'Executive'))
      OR (SELECT public.my_permission('client', 'delete', 'Partner'))
      OR (SELECT public.my_permission('engagement', 'read', 'Manager'))
      OR (SELECT public.my_permission('engagement', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('payroll', 'write', 'Manager')));
DROP POLICY IF EXISTS entity_client_links_read_tier ON public.entity_client_links;
CREATE POLICY entity_client_links_read_tier ON public.entity_client_links AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS financial_statement_versions_read_tier ON public.financial_statement_versions;
CREATE POLICY financial_statement_versions_read_tier ON public.financial_statement_versions AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('year_end', 'read', 'Executive'))
      OR (SELECT public.my_permission('year_end', 'write', 'Executive')));
DROP POLICY IF EXISTS firm_branding_read_tier ON public.firm_branding;
CREATE POLICY firm_branding_read_tier ON public.firm_branding AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('billing', 'read', 'Partner'))
      OR (SELECT public.my_permission('branding', 'read', 'Manager'))
      OR (SELECT public.my_permission('branding', 'write', 'Partner'))
      OR (SELECT public.my_permission('engagement', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('invoice', 'write', 'Executive'))
      OR (SELECT public.my_permission('portal', 'write', 'Executive')));
DROP POLICY IF EXISTS firm_hsn_library_read_tier ON public.firm_hsn_library;
CREATE POLICY firm_hsn_library_read_tier ON public.firm_hsn_library AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS firm_hsn_rate_history_read_tier ON public.firm_hsn_rate_history;
CREATE POLICY firm_hsn_rate_history_read_tier ON public.firm_hsn_rate_history AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS firm_profiles_read_tier ON public.firm_profiles;
CREATE POLICY firm_profiles_read_tier ON public.firm_profiles AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('copilot', 'read', 'Manager'))
      OR (SELECT public.my_permission('copilot', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS fixed_asset_movements_read_tier ON public.fixed_asset_movements;
CREATE POLICY fixed_asset_movements_read_tier ON public.fixed_asset_movements AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS fixed_asset_verification_findings_read_tier ON public.fixed_asset_verification_findings;
CREATE POLICY fixed_asset_verification_findings_read_tier ON public.fixed_asset_verification_findings AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS fixed_asset_verifications_read_tier ON public.fixed_asset_verifications;
CREATE POLICY fixed_asset_verifications_read_tier ON public.fixed_asset_verifications AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS godowns_read_tier ON public.godowns;
CREATE POLICY godowns_read_tier ON public.godowns AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS goods_receipt_lines_read_tier ON public.goods_receipt_lines;
CREATE POLICY goods_receipt_lines_read_tier ON public.goods_receipt_lines AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS gst_challans_read_tier ON public.gst_challans;
CREATE POLICY gst_challans_read_tier ON public.gst_challans AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS gstr2b_uploads_read_tier ON public.gstr2b_uploads;
CREATE POLICY gstr2b_uploads_read_tier ON public.gstr2b_uploads AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('gst', 'compute', 'Executive')));
DROP POLICY IF EXISTS hsn_sac_preferences_read_tier ON public.hsn_sac_preferences;
CREATE POLICY hsn_sac_preferences_read_tier ON public.hsn_sac_preferences AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('billing', 'write', 'Partner'))
      OR (SELECT public.my_permission('compliance', 'write', 'Executive'))
      OR (SELECT public.my_permission('document', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS inventory_batches_read_tier ON public.inventory_batches;
CREATE POLICY inventory_batches_read_tier ON public.inventory_batches AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS invoice_deliveries_read_tier ON public.invoice_deliveries;
CREATE POLICY invoice_deliveries_read_tier ON public.invoice_deliveries AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('invoice', 'read', 'Executive'))
      OR (SELECT public.my_permission('invoice', 'write', 'Executive'))
      OR (SELECT public.get_my_role()) IS NULL);
DROP POLICY IF EXISTS invoice_settings_read_tier ON public.invoice_settings;
CREATE POLICY invoice_settings_read_tier ON public.invoice_settings AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('billing', 'read', 'Partner'))
      OR (SELECT public.my_permission('billing', 'write', 'Partner'))
      OR (SELECT public.my_permission('branding', 'read', 'Manager'))
      OR (SELECT public.my_permission('branding', 'write', 'Partner'))
      OR (SELECT public.my_permission('compliance', 'write', 'Executive'))
      OR (SELECT public.my_permission('document', 'write', 'Executive'))
      OR (SELECT public.my_permission('engagement', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('invoice', 'write', 'Executive'))
      OR (SELECT public.my_permission('portal', 'write', 'Executive'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS invoice_templates_read_tier ON public.invoice_templates;
CREATE POLICY invoice_templates_read_tier ON public.invoice_templates AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('billing', 'read', 'Partner'))
      OR (SELECT public.my_permission('branding', 'read', 'Manager'))
      OR (SELECT public.my_permission('branding', 'write', 'Partner'))
      OR (SELECT public.my_permission('engagement', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('invoice', 'write', 'Executive'))
      OR (SELECT public.my_permission('portal', 'write', 'Executive')));
DROP POLICY IF EXISTS it_deductions_read_tier ON public.it_deductions;
CREATE POLICY it_deductions_read_tier ON public.it_deductions AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS itr_filing_versions_read_tier ON public.itr_filing_versions;
CREATE POLICY itr_filing_versions_read_tier ON public.itr_filing_versions AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('income_tax', 'compute', 'Executive')));
DROP POLICY IF EXISTS late_interest_charges_read_tier ON public.late_interest_charges;
CREATE POLICY late_interest_charges_read_tier ON public.late_interest_charges AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS price_list_items_read_tier ON public.price_list_items;
CREATE POLICY price_list_items_read_tier ON public.price_list_items AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS price_lists_read_tier ON public.price_lists;
CREATE POLICY price_lists_read_tier ON public.price_lists AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('client', 'write', 'Manager'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS purchase_bill_landed_costs_read_tier ON public.purchase_bill_landed_costs;
CREATE POLICY purchase_bill_landed_costs_read_tier ON public.purchase_bill_landed_costs AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS purchase_credit_note_allocations_read_tier ON public.purchase_credit_note_allocations;
CREATE POLICY purchase_credit_note_allocations_read_tier ON public.purchase_credit_note_allocations AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner'))
      OR (SELECT public.my_permission('year_end', 'read', 'Executive'))
      OR (SELECT public.my_permission('year_end', 'write', 'Executive')));
DROP POLICY IF EXISTS purchase_order_lines_read_tier ON public.purchase_order_lines;
CREATE POLICY purchase_order_lines_read_tier ON public.purchase_order_lines AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS purchase_orders_read_tier ON public.purchase_orders;
CREATE POLICY purchase_orders_read_tier ON public.purchase_orders AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS recurring_invoice_runs_read_tier ON public.recurring_invoice_runs;
CREATE POLICY recurring_invoice_runs_read_tier ON public.recurring_invoice_runs AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS recurring_journal_runs_read_tier ON public.recurring_journal_runs;
CREATE POLICY recurring_journal_runs_read_tier ON public.recurring_journal_runs AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS recurring_purchase_bill_runs_read_tier ON public.recurring_purchase_bill_runs;
CREATE POLICY recurring_purchase_bill_runs_read_tier ON public.recurring_purchase_bill_runs AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS reminder_settings_read_tier ON public.reminder_settings;
CREATE POLICY reminder_settings_read_tier ON public.reminder_settings AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('billing', 'read', 'Partner'))
      OR (SELECT public.my_permission('billing', 'write', 'Partner'))
      OR (SELECT public.my_permission('invoice', 'write', 'Executive')));
DROP POLICY IF EXISTS sales_debit_note_allocations_read_tier ON public.sales_debit_note_allocations;
CREATE POLICY sales_debit_note_allocations_read_tier ON public.sales_debit_note_allocations AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS sales_order_lines_read_tier ON public.sales_order_lines;
CREATE POLICY sales_order_lines_read_tier ON public.sales_order_lines AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('billing', 'write', 'Partner'))
      OR (SELECT public.my_permission('compliance', 'write', 'Executive'))
      OR (SELECT public.my_permission('document', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('invoice', 'read', 'Executive'))
      OR (SELECT public.my_permission('invoice', 'write', 'Executive'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS sales_orders_read_tier ON public.sales_orders;
CREATE POLICY sales_orders_read_tier ON public.sales_orders AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('billing', 'write', 'Partner'))
      OR (SELECT public.my_permission('compliance', 'write', 'Executive'))
      OR (SELECT public.my_permission('document', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('invoice', 'read', 'Executive'))
      OR (SELECT public.my_permission('invoice', 'write', 'Executive'))
      OR (SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS sales_quotation_lines_read_tier ON public.sales_quotation_lines;
CREATE POLICY sales_quotation_lines_read_tier ON public.sales_quotation_lines AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('invoice', 'read', 'Executive'))
      OR (SELECT public.my_permission('invoice', 'write', 'Executive')));
DROP POLICY IF EXISTS sales_quotations_read_tier ON public.sales_quotations;
CREATE POLICY sales_quotations_read_tier ON public.sales_quotations AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('invoice', 'read', 'Executive'))
      OR (SELECT public.my_permission('invoice', 'write', 'Executive')));
DROP POLICY IF EXISTS schedule_iii_ratio_explanations_read_tier ON public.schedule_iii_ratio_explanations;
CREATE POLICY schedule_iii_ratio_explanations_read_tier ON public.schedule_iii_ratio_explanations AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS schedule_iii_ratio_inputs_read_tier ON public.schedule_iii_ratio_inputs;
CREATE POLICY schedule_iii_ratio_inputs_read_tier ON public.schedule_iii_ratio_inputs AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS schedule_iii_unbilled_reviews_read_tier ON public.schedule_iii_unbilled_reviews;
CREATE POLICY schedule_iii_unbilled_reviews_read_tier ON public.schedule_iii_unbilled_reviews AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS scheduler_runs_read_tier ON public.scheduler_runs;
CREATE POLICY scheduler_runs_read_tier ON public.scheduler_runs AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'read', 'Manager'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS stock_count_lines_read_tier ON public.stock_count_lines;
CREATE POLICY stock_count_lines_read_tier ON public.stock_count_lines AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS stock_count_sessions_read_tier ON public.stock_count_sessions;
CREATE POLICY stock_count_sessions_read_tier ON public.stock_count_sessions AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner')));
DROP POLICY IF EXISTS tally_migration_jobs_read_tier ON public.tally_migration_jobs;
CREATE POLICY tally_migration_jobs_read_tier ON public.tally_migration_jobs AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive')));
DROP POLICY IF EXISTS task_escalations_read_tier ON public.task_escalations;
CREATE POLICY task_escalations_read_tier ON public.task_escalations AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('task', 'write', 'Executive'))
      OR (SELECT public.my_permission('team', 'write', 'Partner')));
DROP POLICY IF EXISTS year_end_adjustments_read_tier ON public.year_end_adjustments;
CREATE POLICY year_end_adjustments_read_tier ON public.year_end_adjustments AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('year_end', 'approve', 'Manager'))
      OR (SELECT public.my_permission('year_end', 'read', 'Executive'))
      OR (SELECT public.my_permission('year_end', 'write', 'Executive')));
DROP POLICY IF EXISTS year_end_checklist_items_read_tier ON public.year_end_checklist_items;
CREATE POLICY year_end_checklist_items_read_tier ON public.year_end_checklist_items AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('year_end', 'read', 'Executive'))
      OR (SELECT public.my_permission('year_end', 'write', 'Executive')));
DROP POLICY IF EXISTS year_end_exports_read_tier ON public.year_end_exports;
CREATE POLICY year_end_exports_read_tier ON public.year_end_exports AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('year_end', 'read', 'Executive'))
      OR (SELECT public.my_permission('year_end', 'write', 'Executive')));
DROP POLICY IF EXISTS year_end_notes_read_tier ON public.year_end_notes;
CREATE POLICY year_end_notes_read_tier ON public.year_end_notes AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('year_end', 'approve', 'Manager'))
      OR (SELECT public.my_permission('year_end', 'read', 'Executive'))
      OR (SELECT public.my_permission('year_end', 'write', 'Executive')));
DROP POLICY IF EXISTS year_end_review_events_read_tier ON public.year_end_review_events;
CREATE POLICY year_end_review_events_read_tier ON public.year_end_review_events AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('year_end', 'approve', 'Manager'))
      OR (SELECT public.my_permission('year_end', 'final_approve', 'Partner'))
      OR (SELECT public.my_permission('year_end', 'read', 'Executive'))
      OR (SELECT public.my_permission('year_end', 'write', 'Executive')));

DO $$
DECLARE
  t text;
  r text;
BEGIN
  FOREACH t IN ARRAY ARRAY['client_health_overrides',
                         'customer_payment_events',
                         'health_dimension_scores',
                         'hsn_master',
                         'retainer_clients',
                         'tax_notices'] LOOP
    FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
      IF has_table_privilege(r, 'public.' || t, 'SELECT') OR has_any_column_privilege(r, 'public.' || t, 'SELECT') THEN
        RAISE EXCEPTION 'migration 958: % still holds SELECT on %', r, t;
      END IF;
    END LOOP;
  END LOOP;
END $$;
