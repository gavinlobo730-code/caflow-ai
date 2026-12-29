-- Migration 995: a cost centre may be under another, share a cost by a rule, have a budget and show what it owns and owes (POST-B-182).
--
-- WHAT WAS WRONG
--
-- A cost centre (migration 418) was a flat label. A region could not hold its branches, a rent shared by three shops was typed as three lines by hand or left with no centre, a budget was for
-- an account and never for a centre, and nothing said what a centre owns and owes.
--
-- WHAT THIS DOES
--
-- 1. `cost_centre_parents`: the centre each one is under. A row a centre, so taking the row away puts it back at the top.
-- 2. `cost_centre_split_rules`: how the part of an account that carries no centre is shared, from a month. The rule is `domain/accounting/cost_centre_split`, and it is this report's alone:
--    nothing is posted.
-- 3. `cost_centre_budgets`: a year's budget of a centre for an account.
-- 4. `cost_centre_allocation` (last stated in 435) also says the month, because a rule starts from one. A caller that adds its rows up by centre and account reads the same figures as before.
-- 5. `cost_centre_standings`: each centre's balance of each account up to a day, added up where the rows are.
-- 6. `accounts_named_elsewhere` (last stated in 985) asks about the two new columns that name a ledger account.
--
-- EVERY CENTRE NAMED IS THE ROW'S OWN CLIENT'S, by the key and not by a promise: the keys are on (id, client_id).
--
-- WHO MAY TOUCH THE TABLES: the API alone, which asks the person's accounting permission and the client.

BEGIN;

ALTER TABLE public.cost_centres DROP CONSTRAINT IF EXISTS cost_centres_id_and_client CASCADE;
ALTER TABLE public.cost_centres ADD CONSTRAINT cost_centres_id_and_client UNIQUE (id, client_id);

CREATE TABLE IF NOT EXISTS public.cost_centre_parents (
  id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  cost_centre_id UUID        NOT NULL,
  firm_id        UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id      UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  parent_id      UUID        NOT NULL,
  updated_by     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT cost_centre_parents_one_a_centre UNIQUE (cost_centre_id),
  CONSTRAINT cost_centre_parents_not_itself CHECK (parent_id <> cost_centre_id)
);
CREATE INDEX IF NOT EXISTS idx_cost_centre_parents_client ON public.cost_centre_parents (firm_id, client_id);

CREATE TABLE IF NOT EXISTS public.cost_centre_split_rules (
  id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id    UUID        NOT NULL REFERENCES public.firms(id)             ON DELETE CASCADE,
  client_id  UUID        NOT NULL REFERENCES public.clients(id)           ON DELETE CASCADE,
  account_id UUID        NOT NULL REFERENCES public.chart_of_accounts(id) ON DELETE CASCADE,
  from_month TEXT        NOT NULL,
  basis      TEXT        NOT NULL,
  -- {"<centre id>": basis points}. For a rule by equal shares or by what each earned, only the centres count.
  shares     JSONB       NOT NULL,
  updated_by UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT cost_centre_split_rules_from CHECK (from_month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
  CONSTRAINT cost_centre_split_rules_basis CHECK (basis IN ('percent', 'equal', 'income')),
  CONSTRAINT cost_centre_split_rules_shares CHECK (jsonb_typeof(shares) = 'object'),
  CONSTRAINT cost_centre_split_rules_one_from_a_month UNIQUE (client_id, account_id, from_month)
);
CREATE INDEX IF NOT EXISTS idx_cost_centre_split_rules_client ON public.cost_centre_split_rules (firm_id, client_id);

CREATE TABLE IF NOT EXISTS public.cost_centre_budgets (
  id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id        UUID        NOT NULL REFERENCES public.firms(id)             ON DELETE CASCADE,
  client_id      UUID        NOT NULL REFERENCES public.clients(id)           ON DELETE CASCADE,
  cost_centre_id UUID        NOT NULL,
  account_id     UUID        NOT NULL REFERENCES public.chart_of_accounts(id) ON DELETE CASCADE,
  fy             TEXT        NOT NULL,
  -- Nil is a budget ("we plan to spend nothing here"); no budget is no row. It may be below nil, as an account's may (migration 376).
  budget_paise   BIGINT      NOT NULL,
  updated_by     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT cost_centre_budgets_fy CHECK (fy ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT cost_centre_budgets_one_a_year UNIQUE (cost_centre_id, account_id, fy)
);
CREATE INDEX IF NOT EXISTS idx_cost_centre_budgets_client ON public.cost_centre_budgets (firm_id, client_id, fy);

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'cost_centre_parents_own_client') THEN
    ALTER TABLE public.cost_centre_parents
      ADD CONSTRAINT cost_centre_parents_own_client FOREIGN KEY (cost_centre_id, client_id) REFERENCES public.cost_centres (id, client_id) ON DELETE CASCADE,
      ADD CONSTRAINT cost_centre_parents_parents_own_client FOREIGN KEY (parent_id, client_id) REFERENCES public.cost_centres (id, client_id) ON DELETE CASCADE;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'cost_centre_budgets_own_client') THEN
    ALTER TABLE public.cost_centre_budgets
      ADD CONSTRAINT cost_centre_budgets_own_client FOREIGN KEY (cost_centre_id, client_id) REFERENCES public.cost_centres (id, client_id) ON DELETE CASCADE;
  END IF;
END $$;

COMMENT ON TABLE public.cost_centre_parents IS 'POST-B-182, migration 995. The cost centre each one is under. No row is a centre at the top.';
COMMENT ON TABLE public.cost_centre_split_rules IS
  'POST-B-182, migration 995. How the part of an account that carries no cost centre is shared between centres in the centre report, from a month until another begins. Nothing is posted.';
COMMENT ON TABLE public.cost_centre_budgets IS 'POST-B-182, migration 995. A financial year''s budget of one cost centre for one ledger account.';

ALTER TABLE public.cost_centre_parents ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "cost_centre_parents_firm_isolation" ON public.cost_centre_parents;
CREATE POLICY "cost_centre_parents_firm_isolation" ON public.cost_centre_parents
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "cost_centre_parents_assignment_scope" ON public.cost_centre_parents;
CREATE POLICY "cost_centre_parents_assignment_scope" ON public.cost_centre_parents
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "cost_centre_parents_internal_partner_only" ON public.cost_centre_parents;
CREATE POLICY "cost_centre_parents_internal_partner_only" ON public.cost_centre_parents
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "cost_centre_parents_ro_insert" ON public.cost_centre_parents;
CREATE POLICY "cost_centre_parents_ro_insert" ON public.cost_centre_parents
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "cost_centre_parents_ro_update" ON public.cost_centre_parents;
CREATE POLICY "cost_centre_parents_ro_update" ON public.cost_centre_parents
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "cost_centre_parents_ro_delete" ON public.cost_centre_parents;
CREATE POLICY "cost_centre_parents_ro_delete" ON public.cost_centre_parents
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.cost_centre_parents FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.cost_centre_parents TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.cost_centre_parents');
    PERFORM public.guard_member_firm('public.cost_centre_parents');
END $$;

ALTER TABLE public.cost_centre_split_rules ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "cost_centre_split_rules_firm_isolation" ON public.cost_centre_split_rules;
CREATE POLICY "cost_centre_split_rules_firm_isolation" ON public.cost_centre_split_rules
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "cost_centre_split_rules_assignment_scope" ON public.cost_centre_split_rules;
CREATE POLICY "cost_centre_split_rules_assignment_scope" ON public.cost_centre_split_rules
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "cost_centre_split_rules_internal_partner_only" ON public.cost_centre_split_rules;
CREATE POLICY "cost_centre_split_rules_internal_partner_only" ON public.cost_centre_split_rules
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "cost_centre_split_rules_ro_insert" ON public.cost_centre_split_rules;
CREATE POLICY "cost_centre_split_rules_ro_insert" ON public.cost_centre_split_rules
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "cost_centre_split_rules_ro_update" ON public.cost_centre_split_rules;
CREATE POLICY "cost_centre_split_rules_ro_update" ON public.cost_centre_split_rules
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "cost_centre_split_rules_ro_delete" ON public.cost_centre_split_rules;
CREATE POLICY "cost_centre_split_rules_ro_delete" ON public.cost_centre_split_rules
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.cost_centre_split_rules FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.cost_centre_split_rules TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.cost_centre_split_rules');
    PERFORM public.guard_member_firm('public.cost_centre_split_rules');
END $$;

ALTER TABLE public.cost_centre_budgets ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "cost_centre_budgets_firm_isolation" ON public.cost_centre_budgets;
CREATE POLICY "cost_centre_budgets_firm_isolation" ON public.cost_centre_budgets
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "cost_centre_budgets_assignment_scope" ON public.cost_centre_budgets;
CREATE POLICY "cost_centre_budgets_assignment_scope" ON public.cost_centre_budgets
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "cost_centre_budgets_internal_partner_only" ON public.cost_centre_budgets;
CREATE POLICY "cost_centre_budgets_internal_partner_only" ON public.cost_centre_budgets
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "cost_centre_budgets_ro_insert" ON public.cost_centre_budgets;
CREATE POLICY "cost_centre_budgets_ro_insert" ON public.cost_centre_budgets
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "cost_centre_budgets_ro_update" ON public.cost_centre_budgets;
CREATE POLICY "cost_centre_budgets_ro_update" ON public.cost_centre_budgets
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "cost_centre_budgets_ro_delete" ON public.cost_centre_budgets;
CREATE POLICY "cost_centre_budgets_ro_delete" ON public.cost_centre_budgets
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.cost_centre_budgets FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.cost_centre_budgets TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.cost_centre_budgets');
    PERFORM public.guard_member_firm('public.cost_centre_budgets');
END $$;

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
               'month',          g.month,
               'debit_paise',    g.debit_paise,
               'credit_paise',   g.credit_paise
           )), '[]'::jsonb)
      INTO v_out
      FROM (
          SELECT jl.cost_centre_id,
                 jl.account_id,
                 coa.account_name,
                 coa.account_type,
                 to_char(je.entry_date, 'YYYY-MM') AS month,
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
           GROUP BY jl.cost_centre_id, jl.account_id, coa.account_name, coa.account_type, to_char(je.entry_date, 'YYYY-MM')
      ) g;

    RETURN v_out;
END;
$fn$;

REVOKE ALL ON FUNCTION public.cost_centre_allocation(uuid, uuid, date, date) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.cost_centre_allocation(uuid, uuid, date, date) FROM anon;
GRANT EXECUTE ON FUNCTION public.cost_centre_allocation(uuid, uuid, date, date) TO authenticated;
GRANT EXECUTE ON FUNCTION public.cost_centre_allocation(uuid, uuid, date, date) TO service_role;


CREATE OR REPLACE FUNCTION public.cost_centre_standings(p_firm uuid, p_client uuid, p_as_at date, p_year_start date)
RETURNS jsonb
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $fn$
  -- Debit less credit. An income or expense account also says how much of it was before the year began.
  SELECT COALESCE(jsonb_agg(jsonb_build_object(
             'cost_centre_id', g.cost_centre_id, 'account_id', g.account_id, 'account_code', g.account_code, 'account_name', g.account_name,
             'account_type', g.account_type, 'net_paise', g.net_paise, 'earlier_paise', g.earlier_paise)), '[]'::jsonb)
    FROM (
      SELECT jl.cost_centre_id, jl.account_id, coa.account_code, coa.account_name, coa.account_type,
             SUM(jl.debit_paise - jl.credit_paise)::bigint AS net_paise,
             COALESCE(SUM(jl.debit_paise - jl.credit_paise) FILTER (WHERE je.entry_date < p_year_start), 0)::bigint AS earlier_paise
        FROM public.journal_lines jl
        JOIN public.journal_entries je    ON je.id = jl.journal_entry_id
        JOIN public.chart_of_accounts coa ON coa.id = jl.account_id
       WHERE je.firm_id = p_firm AND je.client_id = p_client AND je.is_posted AND je.deleted_at IS NULL AND je.entry_date <= p_as_at
       GROUP BY jl.cost_centre_id, jl.account_id, coa.account_code, coa.account_name, coa.account_type
    ) g;
$fn$;

REVOKE ALL ON FUNCTION public.cost_centre_standings(uuid, uuid, date, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.cost_centre_standings(uuid, uuid, date, date) TO service_role;

DO $$
BEGIN
    PERFORM public.guard_ledger_account('public.cost_centre_split_rules', 'account_id');
    PERFORM public.guard_ledger_account('public.cost_centre_budgets', 'account_id');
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

COMMIT;
