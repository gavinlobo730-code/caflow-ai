-- Migration 871: three income-tax facts a computation needs from the CA, kept once instead of typed each time
-- (ledger POST-A-074, POST-B-124 and POST-B-130).
--
-- WHY
--   (1) Income-tax Act 1961 s.32(2) adds depreciation that could not be allowed to the next year's allowance "and so on for the succeeding
--       previous years", and s.73A(2) carries a specified business's loss forward "to the following assessment year and so on". Neither sets a
--       period, and `brought_forward_losses` had no type for either and required a last year on every row, so recording one meant giving it a
--       year in which it would end.
--   (2) s.43B(h) allows a sum paid late to a micro or small enterprise only in the year it is actually paid. A bill carried over from the
--       client's old system may have been disallowed in a return prepared elsewhere, and nothing on the bill said so, so the deduction that
--       comes back when it is paid here could only be named, never computed.
--   (3) s.115BAC(6) lets a person with business income opt out of the new regime, withdraw that once, and then never opt out again. The
--       years a client opted out or withdrew, and the acknowledgement of Form 10-IEA, were typed on the screen each time and forgotten.
--
-- WHAT THIS DOES
--   (1) The type CHECK takes `unabsorbed_depreciation` and `specified_business`. The last assessment year may be NULL, and is NULL exactly
--       for those two types: a loss with a period must carry its last year, and one without may not. `max_carry_forward_years`, a column
--       only production had, is dropped: no code reads or writes it, its default said eight years for every kind (four is right for a
--       speculation loss, and none for these two), and production held no row on 23-12-2026.
--   (2) `purchase_bills.disallowed_43b_h_paise`, on a carried-over bill only: the deduction disallowed and not yet allowed when the books
--       moved. The year that disallowed it is the year the bill is dated in, which the bill holds. NULL is not stated, and zero is none.
--   (3) `regime_elections`: for a client and a financial year, that the client opted out of the new regime or withdrew that option, with the
--       date and the acknowledgement of Form 10-IEA; or that it had made no option before that year, which is a fact of its own, because no
--       row at all means nobody has said. One row a year.
--
-- SECURITY
--   No signed-in session holds a privilege on `regime_elections`: the API uses its privileged client, naming the firm, after the route has
--   asked whether the caller may see the client. The policies are the second lock. The new column rides on its table's own policies, and the
--   trigger of 541 refuses a signed-in edit of it on an issued bill.
--
-- NO BACKFILL AND NO STORED ROW CHANGES. SAFE TO RE-RUN. Reversible: 871_..._rollback.sql.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

-- (1) ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
ALTER TABLE public.brought_forward_losses DROP CONSTRAINT IF EXISTS brought_forward_losses_loss_type_check;
ALTER TABLE public.brought_forward_losses ADD CONSTRAINT brought_forward_losses_loss_type_check CHECK (loss_type IN (
    'business', 'speculation', 'capital_short_term', 'capital_long_term', 'house_property', 'other',
    'unabsorbed_depreciation', 'specified_business'));
ALTER TABLE public.brought_forward_losses ALTER COLUMN expiry_assessment_year DROP NOT NULL;
ALTER TABLE public.brought_forward_losses DROP COLUMN IF EXISTS max_carry_forward_years;
ALTER TABLE public.brought_forward_losses DROP CONSTRAINT IF EXISTS brought_forward_losses_a_last_year_unless_there_is_none;
ALTER TABLE public.brought_forward_losses ADD CONSTRAINT brought_forward_losses_a_last_year_unless_there_is_none CHECK (
    (expiry_assessment_year IS NULL) = (loss_type IN ('unabsorbed_depreciation', 'specified_business')));
COMMENT ON COLUMN public.brought_forward_losses.expiry_assessment_year IS
    'The last assessment year the loss may be set off in. NULL only for unabsorbed depreciation (s.32(2)) and a specified business (s.73A(2)), which the Act carries forward with no limit of time.';

-- (2) ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
ALTER TABLE public.purchase_bills ADD COLUMN IF NOT EXISTS disallowed_43b_h_paise bigint;
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_an_earlier_43b_h_disallowance_is_whole;
ALTER TABLE public.purchase_bills ADD CONSTRAINT purchase_bills_an_earlier_43b_h_disallowance_is_whole CHECK (
    disallowed_43b_h_paise IS NULL OR (is_opening AND disallowed_43b_h_paise BETWEEN 0 AND total_paise)) NOT VALID;
ALTER TABLE public.purchase_bills VALIDATE CONSTRAINT purchase_bills_an_earlier_43b_h_disallowance_is_whole;
COMMENT ON COLUMN public.purchase_bills.disallowed_43b_h_paise IS
    'On a bill carried over from the old system: the deduction s.43B(h) disallowed in an earlier return and not yet allowed, as the CA states it. NULL: not stated. 0: none.';

-- (3) ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.regime_elections (
  id                          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id                     UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id                   UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  financial_year              TEXT        NOT NULL,
  action                      TEXT        NOT NULL,
  form_10iea_filed_on         DATE,
  form_10iea_acknowledgement  TEXT,
  created_by                  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at                  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at                  TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT regime_elections_one_a_year UNIQUE (client_id, financial_year),
  CONSTRAINT regime_elections_year_is_a_label CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT regime_elections_action_is_known CHECK (action IN ('opted_out', 'withdrew', 'none_before')),
  CONSTRAINT regime_elections_acknowledgement_is_short CHECK (length(form_10iea_acknowledgement) BETWEEN 1 AND 60)
);

COMMENT ON TABLE public.regime_elections IS
  'POST-B-130, migration 871. The years a client with business income opted out of the new regime, or withdrew that option, under s.115BAC(6) '
  '(from 2026-27, s.202(4) of the 2025 Act), as the CA records them. none_before: no option was made before that year. Never set from an employee''s intimation to an employer. API only.';

CREATE INDEX IF NOT EXISTS idx_regime_elections_client ON public.regime_elections (firm_id, client_id);

ALTER TABLE public.regime_elections ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "regime_elections_firm_isolation" ON public.regime_elections;
CREATE POLICY "regime_elections_firm_isolation" ON public.regime_elections
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "regime_elections_assignment_scope" ON public.regime_elections;
CREATE POLICY "regime_elections_assignment_scope" ON public.regime_elections
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "regime_elections_internal_partner_only" ON public.regime_elections;
CREATE POLICY "regime_elections_internal_partner_only" ON public.regime_elections
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

-- A member made read-only on a client writes nothing in it (797), as on every table that asks the assignment scope.
DROP POLICY IF EXISTS "regime_elections_ro_insert" ON public.regime_elections;
CREATE POLICY "regime_elections_ro_insert" ON public.regime_elections
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "regime_elections_ro_update" ON public.regime_elections;
CREATE POLICY "regime_elections_ro_update" ON public.regime_elections
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "regime_elections_ro_delete" ON public.regime_elections;
CREATE POLICY "regime_elections_ro_delete" ON public.regime_elections
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.regime_elections FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.regime_elections TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.regime_elections');
    PERFORM public.guard_member_firm('public.regime_elections');
END $$;

COMMIT;
