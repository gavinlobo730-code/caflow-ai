-- 984_a_loans_instalments_are_known_and_offered_to_the_bank_line_that_paid_them.sql  (POST-B-240)
--
-- WHAT IS WRONG
--     A loan is recorded with its principal, its rate and its instalment, and nothing knows what an instalment repays. So each one arrives on the bank statement as
--     a single debit, and the CA works out by hand how much of it is interest (a cost of the year) and how much repays the loan. Coded whole to either, the year's
--     profit and the loan's balance are both wrong by the same amount and the balance sheet still balances.
--
-- WHAT THIS DOES
--   1. loan_schedules: for one loan, where its schedule came from (the lender's own, or worked out here), and the two ledgers an instalment goes to.
--   2. loan_instalments: each instalment's date, its two parts and what is owed after it, and the bank line that paid it. A line that is taken back out of the books
--      leaves the instalment open again by itself, because what is asked is whether that line is in the books and not whether a line is named.
--   3. The bank queue may propose that a debit is the instalment of a loan: the sixth source. Always proposed and never ready, like a tax challan's.
--   4. replace_loan_schedule: a schedule and its instalments change together, and what has been paid stays.
--   5. An undone Tally import asks a loan too before it takes an account away (accounts_named_elsewhere, 969's body with one line added).
--
-- Both tables are the API's alone. No row is written and no figure moves.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.loan_schedules (
  id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id              UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  client_id            UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  loan_id              UUID NOT NULL UNIQUE REFERENCES public.loans(id) ON DELETE CASCADE,
  source               TEXT NOT NULL CHECK (source IN ('lenders_own', 'worked_out')),
  principal_account_id UUID NOT NULL REFERENCES public.chart_of_accounts(id),
  interest_account_id  UUID NOT NULL REFERENCES public.chart_of_accounts(id),
  lender_is_a_bank     BOOLEAN,
  annual_rate_bps      INTEGER CHECK (annual_rate_bps IS NULL OR annual_rate_bps >= 0),
  file_name            TEXT,
  made_by              UUID REFERENCES public.users(id),
  made_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT loan_schedules_two_ledgers CHECK (principal_account_id <> interest_account_id)
);

CREATE TABLE IF NOT EXISTS public.loan_instalments (
  id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id             UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  client_id           UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  loan_id             UUID NOT NULL REFERENCES public.loan_schedules(loan_id) ON DELETE CASCADE,
  instalment_no       INTEGER NOT NULL CHECK (instalment_no > 0),
  due_on              DATE NOT NULL,
  instalment_paise    BIGINT NOT NULL CHECK (instalment_paise > 0),
  principal_paise     BIGINT NOT NULL CHECK (principal_paise >= 0),
  interest_paise      BIGINT NOT NULL CHECK (interest_paise >= 0),
  balance_paise       BIGINT NOT NULL CHECK (balance_paise >= 0),
  bank_transaction_id UUID REFERENCES public.bank_transactions(id) ON DELETE SET NULL,
  CONSTRAINT loan_instalments_two_parts CHECK (principal_paise + interest_paise = instalment_paise),
  UNIQUE (loan_id, instalment_no)
);

CREATE INDEX IF NOT EXISTS loan_instalments_due_idx ON public.loan_instalments (client_id, due_on);
CREATE UNIQUE INDEX IF NOT EXISTS loan_instalments_one_line_idx ON public.loan_instalments (bank_transaction_id) WHERE bank_transaction_id IS NOT NULL;

COMMENT ON TABLE public.loan_schedules IS 'Migration 984 (POST-B-240): where a loan''s repayment schedule came from and the two ledgers its instalments go to.';
COMMENT ON TABLE public.loan_instalments IS 'Migration 984: one instalment of a loan. It is paid where bank_transaction_id names a line that is in the books.';
COMMENT ON COLUMN public.loan_schedules.lender_is_a_bank IS 'NULL: nobody said. False: interest paid to this lender may bear tax at source (section 194A; a banking company is outside it), so the line is marked for that decision when it is passed.';

ALTER TABLE public.loan_schedules ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "loan_schedules_firm_isolation" ON public.loan_schedules;
CREATE POLICY "loan_schedules_firm_isolation" ON public.loan_schedules
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "loan_schedules_assignment_scope" ON public.loan_schedules;
CREATE POLICY "loan_schedules_assignment_scope" ON public.loan_schedules
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "loan_schedules_internal_partner_only" ON public.loan_schedules;
CREATE POLICY "loan_schedules_internal_partner_only" ON public.loan_schedules
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "loan_schedules_ro_insert" ON public.loan_schedules;
CREATE POLICY "loan_schedules_ro_insert" ON public.loan_schedules
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "loan_schedules_ro_update" ON public.loan_schedules;
CREATE POLICY "loan_schedules_ro_update" ON public.loan_schedules
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "loan_schedules_ro_delete" ON public.loan_schedules;
CREATE POLICY "loan_schedules_ro_delete" ON public.loan_schedules
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.loan_schedules FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.loan_schedules TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.loan_schedules');
    PERFORM public.guard_member_firm('public.loan_schedules');
END $$;

ALTER TABLE public.loan_instalments ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "loan_instalments_firm_isolation" ON public.loan_instalments;
CREATE POLICY "loan_instalments_firm_isolation" ON public.loan_instalments
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "loan_instalments_assignment_scope" ON public.loan_instalments;
CREATE POLICY "loan_instalments_assignment_scope" ON public.loan_instalments
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "loan_instalments_internal_partner_only" ON public.loan_instalments;
CREATE POLICY "loan_instalments_internal_partner_only" ON public.loan_instalments
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "loan_instalments_ro_insert" ON public.loan_instalments;
CREATE POLICY "loan_instalments_ro_insert" ON public.loan_instalments
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "loan_instalments_ro_update" ON public.loan_instalments;
CREATE POLICY "loan_instalments_ro_update" ON public.loan_instalments
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "loan_instalments_ro_delete" ON public.loan_instalments;
CREATE POLICY "loan_instalments_ro_delete" ON public.loan_instalments
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.loan_instalments FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.loan_instalments TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.loan_instalments');
    PERFORM public.guard_member_firm('public.loan_instalments');
END $$;

DO $$
BEGIN
    PERFORM public.guard_ledger_account('public.loan_schedules', 'principal_account_id');
    PERFORM public.guard_ledger_account('public.loan_schedules', 'interest_account_id');
END $$;

-- One schedule and its instalments, replaced together. An instalment whose bank line is in the books is what was paid and stays as it is; every other one goes and
-- the new ones come. The loan's row is held for the length of it, so two uploads cannot mix.
CREATE OR REPLACE FUNCTION public.replace_loan_schedule(p_firm_id uuid, p_client_id uuid, p_loan_id uuid, p_schedule jsonb, p_instalments jsonb)
RETURNS integer
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
  v_n integer;
BEGIN
  PERFORM 1 FROM public.loans l WHERE l.id = p_loan_id AND l.firm_id = p_firm_id AND l.client_id = p_client_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'LOAN_NOT_FOUND'; END IF;
  INSERT INTO public.loan_schedules (firm_id, client_id, loan_id, source, principal_account_id, interest_account_id, lender_is_a_bank, annual_rate_bps, file_name, made_by)
  VALUES (p_firm_id, p_client_id, p_loan_id, p_schedule->>'source', (p_schedule->>'principal_account_id')::uuid, (p_schedule->>'interest_account_id')::uuid,
          (p_schedule->>'lender_is_a_bank')::boolean, (p_schedule->>'annual_rate_bps')::integer, p_schedule->>'file_name', (p_schedule->>'made_by')::uuid)
  ON CONFLICT (loan_id) DO UPDATE SET source = EXCLUDED.source, principal_account_id = EXCLUDED.principal_account_id, interest_account_id = EXCLUDED.interest_account_id,
          lender_is_a_bank = EXCLUDED.lender_is_a_bank, annual_rate_bps = EXCLUDED.annual_rate_bps, file_name = EXCLUDED.file_name, made_by = EXCLUDED.made_by, made_at = now();
  DELETE FROM public.loan_instalments i
   WHERE i.loan_id = p_loan_id
     AND NOT EXISTS (SELECT 1 FROM public.bank_transactions b WHERE b.id = i.bank_transaction_id AND b.match_status = 'posted');
  INSERT INTO public.loan_instalments (firm_id, client_id, loan_id, instalment_no, due_on, instalment_paise, principal_paise, interest_paise, balance_paise)
  SELECT p_firm_id, p_client_id, p_loan_id, r.instalment_no, r.due_on, r.instalment_paise, r.principal_paise, r.interest_paise, r.balance_paise
    FROM jsonb_to_recordset(p_instalments) AS r(instalment_no integer, due_on date, instalment_paise bigint, principal_paise bigint, interest_paise bigint, balance_paise bigint);
  GET DIAGNOSTICS v_n = ROW_COUNT;
  RETURN v_n;
END;
$$;

REVOKE ALL ON FUNCTION public.replace_loan_schedule(uuid, uuid, uuid, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.replace_loan_schedule(uuid, uuid, uuid, jsonb, jsonb) TO service_role;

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
    UNION ALL SELECT a.id, 'loan' FROM a JOIN public.loan_schedules x ON a.id IN (x.principal_account_id, x.interest_account_id)
    UNION ALL SELECT a.id, 'account_under_it' FROM a JOIN public.chart_of_accounts x ON x.parent_id = a.id
  )
  SELECT DISTINCT said.account_id, said.named_by FROM said;
$$;

REVOKE ALL ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) TO service_role;

ALTER TABLE public.bank_transactions DROP CONSTRAINT IF EXISTS bank_transactions_draft_source_check;
ALTER TABLE public.bank_transactions ADD CONSTRAINT bank_transactions_draft_source_check
  CHECK (draft_source IS NULL OR draft_source IN ('rule', 'document', 'history', 'transfer', 'challan', 'loan_instalment'));

COMMENT ON COLUMN public.bank_transactions.draft_source IS
  'Where the proposal came from: rule (a human wrote it), document (an open '
  'invoice/bill/receipt/payment with this amount), history (how this payee was '
  'coded before), transfer (the counterpart line on another own account), challan '
  '(a debit equal to the total of exactly one recorded TDS challan not yet tied to the '
  'ledger; always proposed, never ready), loan_instalment (a debit equal to exactly one '
  'open instalment of a loan due that week; always proposed). NULL = nothing defensible to propose. '
  'Written only by bank_entry_service.redraft.';

COMMIT;
