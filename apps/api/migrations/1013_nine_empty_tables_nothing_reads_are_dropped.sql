-- Migration 1013: nine empty tables nothing reads or writes are dropped (POST-A-978).
--
-- WHAT WAS WRONG
--   Each of these was made for something the product no longer has, or never had: the escalation engine (escalation_rules, task_escalations), rules that
--   would have given a task to a member (assignment_rules), an automation engine no screen ever fed (automation_rules, automation_executions), a
--   year-end mapping of accounts beside the Schedule III screen's own answer (account_group_mappings), the pulls from the GST portal the product does
--   not make (gst_portal_snapshots, gst_sync_jobs) and reminder settings no screen offered (reminder_settings). Migrations 1011 and 1012 closed them to
--   every sign-in and their code went with the routes (POST-A-023, POST-A-162). A table under such a name still reads as the place that thing is kept.
--
-- WHAT WAS READ FIRST
--   Production, read-only, on 31-12-2026 (IST): no row in any of the nine; the only foreign keys to one of them come from another of the nine; no view
--   on any; and one function that names one, accounts_named_elsewhere, which asks account_group_mappings whether an account is on it.
--
-- WHAT THIS DOES
--   1. accounts_named_elsewhere (last defined by migration 995) is restated without that one question. Every other line is 995's.
--   2. Refuses if any of the nine holds a row, then drops each without CASCADE, the ones that point at another first, so an object that came to depend on
--      one since the read stops the migration instead of going with the table. IF EXISTS, so a second run passes.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE OR REPLACE FUNCTION public.accounts_named_elsewhere(p_firm_id uuid, p_account_ids uuid[])
RETURNS TABLE (account_id uuid, named_by text)
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $$
  WITH a AS (
    SELECT c.id FROM public.chart_of_accounts c WHERE c.firm_id = p_firm_id AND c.id = ANY (p_account_ids)
  ), said (account_id, named_by) AS (
    SELECT a.id, 'entries' FROM a WHERE EXISTS (
      SELECT 1 FROM public.journal_lines l JOIN public.journal_entries je ON je.id = l.journal_entry_id
       WHERE l.account_id = a.id AND je.deleted_at IS NULL AND COALESCE(je.source_type, '') <> 'TrialBalance')
    UNION ALL SELECT a.id, 'opening_entries' FROM a WHERE EXISTS (
      SELECT 1 FROM public.journal_lines l JOIN public.journal_entries je ON je.id = l.journal_entry_id
       WHERE l.account_id = a.id AND (je.deleted_at IS NOT NULL OR COALESCE(je.source_type, '') = 'TrialBalance'))
    UNION ALL SELECT a.id, 'bank_account' FROM a JOIN public.bank_accounts x ON x.coa_account_id = a.id
    UNION ALL SELECT a.id, 'bank_lines' FROM a JOIN public.bank_transactions x ON a.id IN (x.account_id, x.draft_account_id)
    UNION ALL SELECT a.id, 'bank_lines' FROM a JOIN public.bank_transaction_splits x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'bank_rule' FROM a JOIN public.bank_matching_rules x ON x.suggested_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_bill_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_order_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_bill_landed_costs x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.bills_of_entry x ON a.id IN (x.duty_expense_account_id, x.payment_account_id, x.tax_waiting_account_id, x.duty_paid_from_account_id, x.duty_interest_account_id)
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.customs_duty_refunds x ON a.id IN (x.received_in_account_id, x.credit_account_id, x.interest_account_id)
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.client_sales_invoice_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.credit_note_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.sales_debit_note_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'stock_item' FROM a JOIN public.service_catalogue x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'fixed_asset' FROM a JOIN public.fixed_assets x ON x.accumulated_account_id = a.id
    UNION ALL SELECT a.id, 'schedule' FROM a JOIN public.recurring_journal_template_lines x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'schedule' FROM a JOIN public.recurring_purchase_bill_template_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'production' FROM a JOIN public.manufacturing_ledgers x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'production' FROM a JOIN public.production_voucher_costs x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'year_end' FROM a JOIN public.year_end_adjustments x ON a.id IN (x.debit_account_id, x.credit_account_id)
    UNION ALL SELECT a.id, 'budget' FROM a JOIN public.account_budgets x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'budget' FROM a JOIN public.cost_centre_budgets x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'cost_centre_rule' FROM a JOIN public.cost_centre_split_rules x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.goods_accrual_lines x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'loan' FROM a JOIN public.loan_schedules x ON a.id IN (x.principal_account_id, x.interest_account_id)
    UNION ALL SELECT a.id, 'account_under_it' FROM a JOIN public.chart_of_accounts x ON x.parent_id = a.id
  )
  SELECT DISTINCT said.account_id, said.named_by FROM said;
$$;

REVOKE ALL ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) TO service_role;

DO $$
DECLARE
    t text;
    held boolean;
BEGIN
    FOREACH t IN ARRAY ARRAY['task_escalations', 'escalation_rules', 'assignment_rules', 'automation_executions', 'automation_rules', 'account_group_mappings', 'gst_portal_snapshots', 'gst_sync_jobs', 'reminder_settings'] LOOP
        IF to_regclass('public.' || t) IS NOT NULL THEN
            EXECUTE format('SELECT EXISTS (SELECT 1 FROM public.%I)', t) INTO held;
            IF held THEN
                RAISE EXCEPTION 'public.% holds a row, so it is not dropped. Read it first: all nine were empty on 31-12-2026.', t;
            END IF;
        END IF;
    END LOOP;
END $$;

DROP TABLE IF EXISTS public.task_escalations;
DROP TABLE IF EXISTS public.escalation_rules;
DROP TABLE IF EXISTS public.assignment_rules;
DROP TABLE IF EXISTS public.automation_executions;
DROP TABLE IF EXISTS public.automation_rules;
DROP TABLE IF EXISTS public.account_group_mappings;
DROP TABLE IF EXISTS public.gst_portal_snapshots;
DROP TABLE IF EXISTS public.gst_sync_jobs;
DROP TABLE IF EXISTS public.reminder_settings;

COMMIT;
