-- Migration 994: a client's own pay head may be worked out by a formula, from a month (POST-B-153).
--
-- WHAT WAS WRONG
--
-- An own pay head (migration 967) was one typed amount a person. "5% of basic" had to be worked out by hand for everybody and again at every increment.
--
-- WHAT THIS DOES
--
-- 1. `payroll_pay_head_formulas`: a head's formula from a salary month. The latest to have begun works a month out, so a change restates no earlier month. The language is
--    `domain/payroll/pay_formula`; the text is kept as it was typed.
-- 2. A person's amount may be NULL, which means "by the head's formula". An amount of their own still stands.
--
-- WHO MAY TOUCH THE TABLE: the API alone, like every payroll table (migration 549 and after).

BEGIN;

CREATE TABLE IF NOT EXISTS public.payroll_pay_head_formulas (
  id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id    UUID        NOT NULL REFERENCES public.firms(id)             ON DELETE CASCADE,
  client_id  UUID        NOT NULL REFERENCES public.clients(id)           ON DELETE CASCADE,
  head_id    UUID        NOT NULL REFERENCES public.payroll_pay_heads(id) ON DELETE CASCADE,
  from_month TEXT        NOT NULL,
  formula    TEXT        NOT NULL,
  updated_by UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_pay_head_formulas_from CHECK (from_month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
  CONSTRAINT payroll_pay_head_formulas_text CHECK (char_length(formula) BETWEEN 1 AND 200),
  CONSTRAINT payroll_pay_head_formulas_one_from_a_month UNIQUE (head_id, from_month)
);
CREATE INDEX IF NOT EXISTS idx_payroll_pay_head_formulas_client ON public.payroll_pay_head_formulas (firm_id, client_id);

COMMENT ON TABLE public.payroll_pay_head_formulas IS
  'POST-B-153, migration 994. The formula of one of a client''s own pay heads, from a salary month until another begins.';

ALTER TABLE public.payroll_employee_pay_heads ALTER COLUMN amount_paise DROP NOT NULL;
COMMENT ON COLUMN public.payroll_employee_pay_heads.amount_paise IS
  'Integer paise a month. NULL (migration 994) is worked out by the head''s own formula, public.payroll_pay_head_formulas.';

ALTER TABLE public.payroll_pay_head_formulas ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "payroll_pay_head_formulas_firm_isolation" ON public.payroll_pay_head_formulas;
CREATE POLICY "payroll_pay_head_formulas_firm_isolation" ON public.payroll_pay_head_formulas
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "payroll_pay_head_formulas_assignment_scope" ON public.payroll_pay_head_formulas;
CREATE POLICY "payroll_pay_head_formulas_assignment_scope" ON public.payroll_pay_head_formulas
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "payroll_pay_head_formulas_internal_partner_only" ON public.payroll_pay_head_formulas;
CREATE POLICY "payroll_pay_head_formulas_internal_partner_only" ON public.payroll_pay_head_formulas
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "payroll_pay_head_formulas_ro_insert" ON public.payroll_pay_head_formulas;
CREATE POLICY "payroll_pay_head_formulas_ro_insert" ON public.payroll_pay_head_formulas
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_pay_head_formulas_ro_update" ON public.payroll_pay_head_formulas;
CREATE POLICY "payroll_pay_head_formulas_ro_update" ON public.payroll_pay_head_formulas
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_pay_head_formulas_ro_delete" ON public.payroll_pay_head_formulas;
CREATE POLICY "payroll_pay_head_formulas_ro_delete" ON public.payroll_pay_head_formulas
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.payroll_pay_head_formulas FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_pay_head_formulas TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_pay_head_formulas');
    PERFORM public.guard_member_firm('public.payroll_pay_head_formulas');
END $$;

COMMIT;
