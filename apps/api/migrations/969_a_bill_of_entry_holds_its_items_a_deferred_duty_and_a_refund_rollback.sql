-- Rolls back migration 969. Refuses while a document uses what it added: dropping the columns would leave a deferred duty reading as paid, and dropping the
-- tables would lose what Customs assessed on each item and what was refunded.
BEGIN;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.bill_of_entry_lines) OR EXISTS (SELECT 1 FROM public.customs_duty_refunds)
     OR EXISTS (SELECT 1 FROM public.bills_of_entry WHERE is_deferred)
     OR EXISTS (SELECT 1 FROM public.bills_of_entry WHERE status = 'posted' AND duty_expense_account_id IS NULL) THEN
    RAISE EXCEPTION 'migration 969 cannot be rolled back: a Bill of Entry uses its items, a deferred duty, a refund, or no duty account';
  END IF;
END $$;

DROP INDEX IF EXISTS public.uq_purchase_bill_landed_costs_per_boe_line;
DROP INDEX IF EXISTS public.uq_purchase_bill_landed_costs_spread_per_boe;
ALTER TABLE public.purchase_bill_landed_costs DROP CONSTRAINT IF EXISTS purchase_bill_landed_costs_line_is_of_a_boe;
ALTER TABLE public.purchase_bill_landed_costs DROP COLUMN IF EXISTS bill_of_entry_line_id;
ALTER TABLE public.purchase_bill_landed_costs ADD CONSTRAINT purchase_bill_landed_costs_one_row_per_boe UNIQUE (bill_id, bill_of_entry_id);
-- Back to migration 943's body, which names neither the refund nor the deferred duty.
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
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.bills_of_entry x ON a.id IN (x.duty_expense_account_id, x.payment_account_id)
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

DROP TABLE IF EXISTS public.customs_duty_refunds;
DROP TABLE IF EXISTS public.bill_of_entry_lines;

DROP TRIGGER IF EXISTS row_ledger_account_tax_waiting_account_id_ins ON public.bills_of_entry;
DROP TRIGGER IF EXISTS row_ledger_account_tax_waiting_account_id_upd ON public.bills_of_entry;
DROP TRIGGER IF EXISTS row_ledger_account_duty_paid_from_account_id_ins ON public.bills_of_entry;
DROP TRIGGER IF EXISTS row_ledger_account_duty_paid_from_account_id_upd ON public.bills_of_entry;
DROP TRIGGER IF EXISTS row_ledger_account_duty_interest_account_id_ins ON public.bills_of_entry;
DROP TRIGGER IF EXISTS row_ledger_account_duty_interest_account_id_upd ON public.bills_of_entry;
ALTER TABLE public.bills_of_entry DROP CONSTRAINT IF EXISTS bills_of_entry_deferral;
ALTER TABLE public.bills_of_entry DROP CONSTRAINT IF EXISTS bills_of_entry_posted_rows_are_complete;
ALTER TABLE public.bills_of_entry
  DROP COLUMN IF EXISTS is_deferred, DROP COLUMN IF EXISTS deferral_class, DROP COLUMN IF EXISTS returned_for_payment_on, DROP COLUMN IF EXISTS duty_due_on,
  DROP COLUMN IF EXISTS tax_waiting_account_id, DROP COLUMN IF EXISTS duty_paid_on, DROP COLUMN IF EXISTS duty_paid_from_account_id,
  DROP COLUMN IF EXISTS duty_interest_paise, DROP COLUMN IF EXISTS duty_interest_account_id, DROP COLUMN IF EXISTS duty_payment_reference,
  DROP COLUMN IF EXISTS duty_payment_journal_id;
ALTER TABLE public.bills_of_entry ADD CONSTRAINT bills_of_entry_posted_rows_are_complete CHECK (
  status <> 'posted' OR (journal_entry_id IS NOT NULL AND payment_account_id IS NOT NULL AND duty_expense_account_id IS NOT NULL));

COMMIT;
