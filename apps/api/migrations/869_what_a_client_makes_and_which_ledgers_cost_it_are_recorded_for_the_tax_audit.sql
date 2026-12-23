-- Migration 869: what a client's business is for the tax audit's ratios, and which of its ledgers are the cost of making goods
-- (ledger POST-A-750; Form 3CD clause 40, Form No. 26 item 12(d)).
--
-- WHY
--   Clause 40 asks five ratios. The fifth, material consumed to finished goods produced, is taken by value (ICAI Guidance Note on Tax Audit,
--   Revised 2023, paragraph 78.2): finished goods produced is raw materials, stores and spare parts, wages and the other manufacturing
--   expenses except depreciation, plus the opening and less the closing stock in process (78.6). A trading concern need not give it, and a
--   service provider gives only its turnover and net profit (78.1). The books held neither what the business is nor which wages and expenses
--   are manufacturing ones, so the ratio was never computed.
--
-- WHAT THIS DOES
--   (1) `clients.clause_40_concern`: manufacturing, trading or services, as the CA states it. NULL is not stated, and nothing infers it.
--   (2) `manufacturing_ledgers`: for one client, the part of the working a ledger account belongs to. It is per client and not a column of the
--       chart, because a ledger every client of the firm shares may be a factory cost in one client's books and an office cost in another's.
--   (3) `production_year_totals(firm, client, from, to)`: from the client's production runs, the value of each material used in the period (a
--       reversed run's put back), the conversion each ledger had credited when a run took it into the goods, and which items runs have ever
--       used and made up to the end of it. It is a SUM over the stock ledger and the journal, so it is worked out where the rows are.
--
-- SECURITY
--   No signed-in session holds a privilege on the table or may execute the function: the API uses its privileged client, naming the firm,
--   after the route has asked whether the caller may see the client. The policies are the second lock.
--
-- NO BACKFILL AND NO STORED ROW CHANGES. SAFE TO RE-RUN. Reversible: 869_..._rollback.sql.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.clients ADD COLUMN IF NOT EXISTS clause_40_concern text;
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_clause_40_concern_is_known;
ALTER TABLE public.clients ADD CONSTRAINT clients_clause_40_concern_is_known CHECK (
    clause_40_concern IS NULL OR clause_40_concern IN ('manufacturing', 'trading', 'services'));
COMMENT ON COLUMN public.clients.clause_40_concern IS
    'What the business is for Form 3CD clause 40, as its CA states: manufacturing (all five ratios), trading (not the fifth) or services (turnover and net profit only). NULL: not stated. Never inferred.';

CREATE TABLE IF NOT EXISTS public.manufacturing_ledgers (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id     UUID        NOT NULL REFERENCES public.firms(id)             ON DELETE CASCADE,
  client_id   UUID        NOT NULL REFERENCES public.clients(id)           ON DELETE CASCADE,
  account_id  UUID        NOT NULL REFERENCES public.chart_of_accounts(id) ON DELETE CASCADE,
  part        TEXT        NOT NULL,
  created_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT manufacturing_ledgers_one_part_an_account UNIQUE (client_id, account_id),
  CONSTRAINT manufacturing_ledgers_part_is_known CHECK (part IN ('raw_materials', 'stores', 'wages', 'other_expenses', 'in_process'))
);

COMMENT ON TABLE public.manufacturing_ledgers IS
  'POST-A-750, migration 869. Which part of the cost of goods made a client''s ledger account is, as its CA marked it, for Form 3CD clause 40. '
  'Read and written by the API''s privileged client alone.';

CREATE INDEX IF NOT EXISTS idx_manufacturing_ledgers_client ON public.manufacturing_ledgers (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_manufacturing_ledgers_account ON public.manufacturing_ledgers (account_id);

ALTER TABLE public.manufacturing_ledgers ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "manufacturing_ledgers_firm_isolation" ON public.manufacturing_ledgers;
CREATE POLICY "manufacturing_ledgers_firm_isolation" ON public.manufacturing_ledgers
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "manufacturing_ledgers_assignment_scope" ON public.manufacturing_ledgers;
CREATE POLICY "manufacturing_ledgers_assignment_scope" ON public.manufacturing_ledgers
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "manufacturing_ledgers_internal_partner_only" ON public.manufacturing_ledgers;
CREATE POLICY "manufacturing_ledgers_internal_partner_only" ON public.manufacturing_ledgers
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

-- A member made read-only on a client writes nothing in it (797), as on every table that asks the assignment scope.
DROP POLICY IF EXISTS "manufacturing_ledgers_ro_insert" ON public.manufacturing_ledgers;
CREATE POLICY "manufacturing_ledgers_ro_insert" ON public.manufacturing_ledgers
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "manufacturing_ledgers_ro_update" ON public.manufacturing_ledgers;
CREATE POLICY "manufacturing_ledgers_ro_update" ON public.manufacturing_ledgers
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "manufacturing_ledgers_ro_delete" ON public.manufacturing_ledgers;
CREATE POLICY "manufacturing_ledgers_ro_delete" ON public.manufacturing_ledgers
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.manufacturing_ledgers FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.manufacturing_ledgers TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.manufacturing_ledgers');
    PERFORM public.guard_member_firm('public.manufacturing_ledgers');
    PERFORM public.guard_ledger_account('public.manufacturing_ledgers', 'account_id');
END $$;

CREATE OR REPLACE FUNCTION public.production_year_totals(p_firm uuid, p_client uuid, p_from date, p_to date)
RETURNS jsonb
LANGUAGE sql
STABLE
SET search_path = public, pg_catalog
AS $fn$
    WITH ever AS (
        SELECT l.service_catalogue_id AS item_id, l.movement_type
          FROM public.inventory_stock_ledger l
         WHERE l.firm_id = p_firm AND l.client_id = p_client
           AND l.movement_date <= p_to
           AND l.movement_type IN ('production_consumption', 'production_output')
         GROUP BY 1, 2
    ), used AS (
        -- What went into runs, less what a reversal of a run put back. A reversal's movements carry one kind for what came back and for the
        -- goods taken out again, so the ones that put a material back are those a run's own component line names.
        SELECT m.item_id, SUM(m.value_paise) AS value_paise
          FROM (
            SELECT l.service_catalogue_id AS item_id, -l.value_delta_paise AS value_paise
              FROM public.inventory_stock_ledger l
             WHERE l.firm_id = p_firm AND l.client_id = p_client
               AND l.movement_date BETWEEN p_from AND p_to
               AND l.movement_type = 'production_consumption'
            UNION ALL
            SELECT l.service_catalogue_id, -l.value_delta_paise
              FROM public.production_voucher_components c
              JOIN public.inventory_stock_ledger l ON l.id = c.reversal_movement_id
             WHERE c.firm_id = p_firm AND c.client_id = p_client
               AND l.firm_id = p_firm AND l.client_id = p_client
               AND l.movement_date BETWEEN p_from AND p_to
          ) m
         GROUP BY m.item_id
    ), absorbed AS (
        SELECT j.account_id, SUM(j.credit_paise - j.debit_paise) AS paise
          FROM public.journal_entries e
          JOIN public.journal_lines j ON j.journal_entry_id = e.id
          -- The other side of a run's entry is the stock it went into, which is not a cost taken from a ledger.
          JOIN public.chart_of_accounts a ON a.id = j.account_id AND lower(a.account_type::text) = 'expense'
         WHERE e.firm_id = p_firm AND e.client_id = p_client
           AND e.entry_date BETWEEN p_from AND p_to
           AND e.source_type = 'production_voucher'
           AND e.is_posted AND e.deleted_at IS NULL
         GROUP BY j.account_id
    )
    SELECT jsonb_build_object(
      'materials', (SELECT COALESCE(jsonb_agg(jsonb_build_object('item_id', u.item_id, 'value_paise', u.value_paise) ORDER BY u.item_id), '[]'::jsonb)
                      FROM used u WHERE u.value_paise <> 0),
      'absorbed', (SELECT COALESCE(jsonb_agg(jsonb_build_object('account_id', a.account_id, 'paise', a.paise) ORDER BY a.account_id), '[]'::jsonb)
                     FROM absorbed a WHERE a.paise <> 0),
      'used_items', (SELECT COALESCE(jsonb_agg(ever.item_id ORDER BY ever.item_id), '[]'::jsonb) FROM ever WHERE ever.movement_type = 'production_consumption'),
      'made_items', (SELECT COALESCE(jsonb_agg(ever.item_id ORDER BY ever.item_id), '[]'::jsonb) FROM ever WHERE ever.movement_type = 'production_output'),
      'runs_in_flight', (SELECT COUNT(*) FROM public.production_vouchers v
                          WHERE v.firm_id = p_firm AND v.client_id = p_client AND v.production_date BETWEEN p_from AND p_to
                            AND v.status IN ('posting', 'reversing')));
$fn$;

COMMENT ON FUNCTION public.production_year_totals(uuid, uuid, date, date) IS
  'POST-A-750. A period''s production runs in value: each material used, the conversion each ledger had taken into the goods, and which items runs have used and made up to its end. Service role only.';

REVOKE ALL ON FUNCTION public.production_year_totals(uuid, uuid, date, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.production_year_totals(uuid, uuid, date, date) TO service_role;

COMMIT;
