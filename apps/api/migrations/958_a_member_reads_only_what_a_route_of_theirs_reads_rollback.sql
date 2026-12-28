-- Rollback of 958: 530's two functions, the read policies gone, SELECT given back to the signed-in role.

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
        JOIN public.clients c ON c.id = a.client_id AND c.firm_id = a.firm_id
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
    JOIN public.clients c ON c.id = a.client_id AND c.firm_id = a.firm_id
   WHERE a.user_id = (SELECT public.get_my_user_id())
     AND a.firm_id = (SELECT public.get_my_firm_id())
$$;

DROP POLICY IF EXISTS account_budgets_read_tier ON public.account_budgets;
DROP POLICY IF EXISTS auto_journal_suggestions_read_tier ON public.auto_journal_suggestions;
DROP POLICY IF EXISTS automation_executions_read_tier ON public.automation_executions;
DROP POLICY IF EXISTS automation_rules_read_tier ON public.automation_rules;
DROP POLICY IF EXISTS bills_of_entry_read_tier ON public.bills_of_entry;
DROP POLICY IF EXISTS capital_work_in_progress_read_tier ON public.capital_work_in_progress;
DROP POLICY IF EXISTS client_lifecycle_events_read_tier ON public.client_lifecycle_events;
DROP POLICY IF EXISTS client_period_metrics_read_tier ON public.client_period_metrics;
DROP POLICY IF EXISTS client_profile_history_read_tier ON public.client_profile_history;
DROP POLICY IF EXISTS client_profiles_read_tier ON public.client_profiles;
DROP POLICY IF EXISTS cost_centres_read_tier ON public.cost_centres;
DROP POLICY IF EXISTS credit_note_allocations_read_tier ON public.credit_note_allocations;
DROP POLICY IF EXISTS customer_payment_links_read_tier ON public.customer_payment_links;
DROP POLICY IF EXISTS customer_payments_read_tier ON public.customer_payments;
DROP POLICY IF EXISTS debit_note_allocations_read_tier ON public.debit_note_allocations;
DROP POLICY IF EXISTS email_templates_read_tier ON public.email_templates;
DROP POLICY IF EXISTS engagement_events_read_tier ON public.engagement_events;
DROP POLICY IF EXISTS engagement_letters_read_tier ON public.engagement_letters;
DROP POLICY IF EXISTS entity_client_links_read_tier ON public.entity_client_links;
DROP POLICY IF EXISTS financial_statement_versions_read_tier ON public.financial_statement_versions;
DROP POLICY IF EXISTS firm_branding_read_tier ON public.firm_branding;
DROP POLICY IF EXISTS firm_hsn_library_read_tier ON public.firm_hsn_library;
DROP POLICY IF EXISTS firm_hsn_rate_history_read_tier ON public.firm_hsn_rate_history;
DROP POLICY IF EXISTS firm_profiles_read_tier ON public.firm_profiles;
DROP POLICY IF EXISTS fixed_asset_movements_read_tier ON public.fixed_asset_movements;
DROP POLICY IF EXISTS fixed_asset_verification_findings_read_tier ON public.fixed_asset_verification_findings;
DROP POLICY IF EXISTS fixed_asset_verifications_read_tier ON public.fixed_asset_verifications;
DROP POLICY IF EXISTS godowns_read_tier ON public.godowns;
DROP POLICY IF EXISTS goods_receipt_lines_read_tier ON public.goods_receipt_lines;
DROP POLICY IF EXISTS gst_challans_read_tier ON public.gst_challans;
DROP POLICY IF EXISTS gstr2b_uploads_read_tier ON public.gstr2b_uploads;
DROP POLICY IF EXISTS hsn_sac_preferences_read_tier ON public.hsn_sac_preferences;
DROP POLICY IF EXISTS inventory_batches_read_tier ON public.inventory_batches;
DROP POLICY IF EXISTS invoice_deliveries_read_tier ON public.invoice_deliveries;
DROP POLICY IF EXISTS invoice_settings_read_tier ON public.invoice_settings;
DROP POLICY IF EXISTS invoice_templates_read_tier ON public.invoice_templates;
DROP POLICY IF EXISTS it_deductions_read_tier ON public.it_deductions;
DROP POLICY IF EXISTS itr_filing_versions_read_tier ON public.itr_filing_versions;
DROP POLICY IF EXISTS late_interest_charges_read_tier ON public.late_interest_charges;
DROP POLICY IF EXISTS price_list_items_read_tier ON public.price_list_items;
DROP POLICY IF EXISTS price_lists_read_tier ON public.price_lists;
DROP POLICY IF EXISTS purchase_bill_landed_costs_read_tier ON public.purchase_bill_landed_costs;
DROP POLICY IF EXISTS purchase_credit_note_allocations_read_tier ON public.purchase_credit_note_allocations;
DROP POLICY IF EXISTS purchase_order_lines_read_tier ON public.purchase_order_lines;
DROP POLICY IF EXISTS purchase_orders_read_tier ON public.purchase_orders;
DROP POLICY IF EXISTS recurring_invoice_runs_read_tier ON public.recurring_invoice_runs;
DROP POLICY IF EXISTS recurring_journal_runs_read_tier ON public.recurring_journal_runs;
DROP POLICY IF EXISTS recurring_purchase_bill_runs_read_tier ON public.recurring_purchase_bill_runs;
DROP POLICY IF EXISTS reminder_settings_read_tier ON public.reminder_settings;
DROP POLICY IF EXISTS sales_debit_note_allocations_read_tier ON public.sales_debit_note_allocations;
DROP POLICY IF EXISTS sales_order_lines_read_tier ON public.sales_order_lines;
DROP POLICY IF EXISTS sales_orders_read_tier ON public.sales_orders;
DROP POLICY IF EXISTS sales_quotation_lines_read_tier ON public.sales_quotation_lines;
DROP POLICY IF EXISTS sales_quotations_read_tier ON public.sales_quotations;
DROP POLICY IF EXISTS schedule_iii_ratio_explanations_read_tier ON public.schedule_iii_ratio_explanations;
DROP POLICY IF EXISTS schedule_iii_ratio_inputs_read_tier ON public.schedule_iii_ratio_inputs;
DROP POLICY IF EXISTS schedule_iii_unbilled_reviews_read_tier ON public.schedule_iii_unbilled_reviews;
DROP POLICY IF EXISTS scheduler_runs_read_tier ON public.scheduler_runs;
DROP POLICY IF EXISTS stock_count_lines_read_tier ON public.stock_count_lines;
DROP POLICY IF EXISTS stock_count_sessions_read_tier ON public.stock_count_sessions;
DROP POLICY IF EXISTS tally_migration_jobs_read_tier ON public.tally_migration_jobs;
DROP POLICY IF EXISTS task_escalations_read_tier ON public.task_escalations;
DROP POLICY IF EXISTS year_end_adjustments_read_tier ON public.year_end_adjustments;
DROP POLICY IF EXISTS year_end_checklist_items_read_tier ON public.year_end_checklist_items;
DROP POLICY IF EXISTS year_end_exports_read_tier ON public.year_end_exports;
DROP POLICY IF EXISTS year_end_notes_read_tier ON public.year_end_notes;
DROP POLICY IF EXISTS year_end_review_events_read_tier ON public.year_end_review_events;

GRANT SELECT ON public.client_health_overrides TO authenticated;
GRANT SELECT ON public.customer_payment_events TO authenticated;
GRANT SELECT ON public.health_dimension_scores TO authenticated;
GRANT SELECT ON public.hsn_master TO authenticated;
GRANT SELECT ON public.retainer_clients TO authenticated;
GRANT SELECT ON public.tax_notices TO authenticated;
