-- Rolls back migration 995. Refuses while a rule or a budget is recorded: nothing else would say how a client's costs are shared or what was planned. The two functions go back to what
-- 435 and 985 stated.
BEGIN;

DO $$
BEGIN
  IF to_regclass('public.cost_centre_split_rules') IS NOT NULL THEN
    IF EXISTS (SELECT 1 FROM public.cost_centre_split_rules) OR EXISTS (SELECT 1 FROM public.cost_centre_budgets) THEN
      RAISE EXCEPTION 'migration 995 cannot be rolled back: a cost centre has a budget or a rule that shares a cost';
    END IF;
  END IF;
END $$;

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
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.goods_accrual_lines x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'loan' FROM a JOIN public.loan_schedules x ON a.id IN (x.principal_account_id, x.interest_account_id)
    UNION ALL SELECT a.id, 'account_under_it' FROM a JOIN public.chart_of_accounts x ON x.parent_id = a.id
  )
  SELECT DISTINCT said.account_id, said.named_by FROM said;
$$;

REVOKE ALL ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) TO service_role;

CREATE OR REPLACE FUNCTION public.cost_centre_allocation(
    p_firm   uuid,
    p_client uuid,
    p_start  date,
    p_end    date
) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = public, pg_catalog
AS $fn$
DECLARE
    v_my_firm  uuid;
    v_internal uuid;
    v_out      jsonb;
BEGIN
    -- Restates the RLS that SECURITY DEFINER bypasses. Transcribed from
    -- post_journal_atomic (271) via cash_flow_report (279) and
    -- schedule_iii_ageing (305), so none of the four can drift in what they
    -- consider an authorised caller.
    IF auth.uid() IS NOT NULL THEN
        v_my_firm := public.get_my_firm_id();

        IF v_my_firm IS NULL THEN
            RAISE EXCEPTION 'cost_centre_allocation: caller has no user record in this database'
                USING ERRCODE = '42501';
        END IF;

        IF p_firm IS DISTINCT FROM v_my_firm THEN
            RAISE EXCEPTION 'cost_centre_allocation: firm % is not the caller''s firm', p_firm
                USING ERRCODE = '42501';
        END IF;

        IF NOT public.can_access_client(p_client::text) THEN
            RAISE EXCEPTION 'cost_centre_allocation: client % is not assigned to the caller', p_client
                USING ERRCODE = '42501';
        END IF;

        v_internal := public.my_internal_client_id();
        IF v_internal IS NOT NULL
           AND p_client = v_internal
           AND COALESCE(public.get_my_role(), '') <> 'Partner' THEN
            RAISE EXCEPTION 'cost_centre_allocation: only a Partner may read the firm''s internal client'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    -- ONE pass over journal_lines, grouped where the rows already are. This is
    -- the whole fix: the old Python path fetched every one of these lines
    -- individually and summed them after the Singapore-to-Mumbai round trip.
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
               'cost_centre_id', g.cost_centre_id,
               'account_id',     g.account_id,
               'account_name',   g.account_name,
               'account_type',   g.account_type,
               'debit_paise',    g.debit_paise,
               'credit_paise',   g.credit_paise
           )), '[]'::jsonb)
      INTO v_out
      FROM (
          SELECT jl.cost_centre_id,
                 jl.account_id,
                 coa.account_name,
                 coa.account_type,
                 SUM(jl.debit_paise)::bigint  AS debit_paise,
                 SUM(jl.credit_paise)::bigint AS credit_paise
            FROM public.journal_lines jl
            JOIN public.journal_entries je   ON je.id = jl.journal_entry_id
            JOIN public.chart_of_accounts coa ON coa.id = jl.account_id
           WHERE je.firm_id = p_firm
             AND je.client_id = p_client
             AND je.is_posted
             AND je.deleted_at IS NULL
             AND je.entry_date >= p_start
             AND je.entry_date <= p_end
             -- The corrected filter (was 'Income', which this schema's CHECK
             -- constraint has never permitted — migration 003).
             AND coa.account_type IN ('Revenue', 'Expense')
           GROUP BY jl.cost_centre_id, jl.account_id, coa.account_name, coa.account_type
      ) g;

    RETURN v_out;
END;
$fn$;

REVOKE ALL ON FUNCTION public.cost_centre_allocation(uuid, uuid, date, date) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.cost_centre_allocation(uuid, uuid, date, date) FROM anon;
GRANT EXECUTE ON FUNCTION public.cost_centre_allocation(uuid, uuid, date, date) TO authenticated;
GRANT EXECUTE ON FUNCTION public.cost_centre_allocation(uuid, uuid, date, date) TO service_role;


DROP FUNCTION IF EXISTS public.cost_centre_standings(uuid, uuid, date, date);
DROP TABLE IF EXISTS public.cost_centre_budgets;
DROP TABLE IF EXISTS public.cost_centre_split_rules;
DROP TABLE IF EXISTS public.cost_centre_parents;
ALTER TABLE public.cost_centres DROP CONSTRAINT IF EXISTS cost_centres_id_and_client;

COMMIT;
