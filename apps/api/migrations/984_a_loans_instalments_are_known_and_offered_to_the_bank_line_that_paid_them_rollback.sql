-- Undoes 984. The schedules go; the entries the bank lines posted stay as they are.
BEGIN;

SELECT set_config('lock_timeout', '15s', true);

UPDATE public.bank_transactions
   SET draft_source = NULL, draft_grade = NULL, draft_label = NULL, draft_reason = NULL,
       draft_account_id = NULL, draft_entity_type = NULL, draft_entity_id = NULL, drafted_at = NULL
 WHERE draft_source = 'loan_instalment';
ALTER TABLE public.bank_transactions DROP CONSTRAINT IF EXISTS bank_transactions_draft_source_check;
ALTER TABLE public.bank_transactions ADD CONSTRAINT bank_transactions_draft_source_check
  CHECK (draft_source IS NULL OR draft_source IN ('rule', 'document', 'history', 'transfer', 'challan'));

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
    UNION ALL SELECT a.id, 'year_end' FROM a JOIN public.account_group_mappings x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'budget' FROM a JOIN public.account_budgets x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'account_under_it' FROM a JOIN public.chart_of_accounts x ON x.parent_id = a.id
  )
  SELECT DISTINCT said.account_id, said.named_by FROM said;
$$;

REVOKE ALL ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) TO service_role;

DROP FUNCTION IF EXISTS public.replace_loan_schedule(uuid, uuid, uuid, jsonb, jsonb);
DROP TABLE IF EXISTS public.loan_instalments;
DROP TABLE IF EXISTS public.loan_schedules;

COMMIT;
