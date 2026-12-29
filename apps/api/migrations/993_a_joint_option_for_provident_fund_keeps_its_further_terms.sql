-- 993_a_joint_option_for_provident_fund_keeps_its_further_terms.sql
--
-- WHAT IS WRONG
--     An employee and the employer may opt in writing to contribute to the provident fund above the wage ceiling (paragraph 9(4) of the Employees' Provident Funds Scheme, 2026). The
--     product held one form of it: the whole wage. An option that states a figure below the whole wage could not be recorded, and a member EPFO has accepted for pension on higher wages
--     (second proviso to paragraph 4(2) of the Employees' Pension Scheme, 2026) had a pension share worked on the ceiling, so the return declared the wrong split.
--
-- WHAT THIS DOES
--     One row an employee: the monthly wage the option states, where it states one, and the first salary month of pension on higher wages with EPFO's reference for it. A table of its own:
--     few employees have either.
--
-- No payslip already made changes. Written and read by the API alone, after it has asked who is calling.

BEGIN;

CREATE TABLE IF NOT EXISTS public.payroll_pf_terms (
  id                       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id                  UUID        NOT NULL REFERENCES public.firms(id)             ON DELETE CASCADE,
  client_id                UUID        NOT NULL REFERENCES public.clients(id)           ON DELETE CASCADE,
  employee_id              UUID        NOT NULL REFERENCES public.payroll_employees(id) ON DELETE CASCADE,
  agreed_wage_paise        BIGINT,
  higher_pension_from      DATE,
  higher_pension_reference TEXT,
  updated_by               UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_pf_terms_one_an_employee UNIQUE (employee_id),
  CONSTRAINT payroll_pf_terms_agreed CHECK (agreed_wage_paise IS NULL OR agreed_wage_paise > 0),
  CONSTRAINT payroll_pf_terms_pension CHECK (
    (higher_pension_from IS NULL) = (higher_pension_reference IS NULL)
    AND (higher_pension_from IS NULL OR (EXTRACT(day FROM higher_pension_from) = 1 AND higher_pension_from >= DATE '2014-09-01'))),
  CONSTRAINT payroll_pf_terms_reference CHECK (char_length(coalesce(higher_pension_reference, '')) <= 200)
);
CREATE INDEX IF NOT EXISTS idx_payroll_pf_terms_client ON public.payroll_pf_terms (firm_id, client_id);

ALTER TABLE public.payroll_pf_terms ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "payroll_pf_terms_firm_isolation" ON public.payroll_pf_terms;
CREATE POLICY "payroll_pf_terms_firm_isolation" ON public.payroll_pf_terms
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "payroll_pf_terms_assignment_scope" ON public.payroll_pf_terms;
CREATE POLICY "payroll_pf_terms_assignment_scope" ON public.payroll_pf_terms
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "payroll_pf_terms_internal_partner_only" ON public.payroll_pf_terms;
CREATE POLICY "payroll_pf_terms_internal_partner_only" ON public.payroll_pf_terms
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "payroll_pf_terms_ro_insert" ON public.payroll_pf_terms;
CREATE POLICY "payroll_pf_terms_ro_insert" ON public.payroll_pf_terms
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_pf_terms_ro_update" ON public.payroll_pf_terms;
CREATE POLICY "payroll_pf_terms_ro_update" ON public.payroll_pf_terms
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_pf_terms_ro_delete" ON public.payroll_pf_terms;
CREATE POLICY "payroll_pf_terms_ro_delete" ON public.payroll_pf_terms
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.payroll_pf_terms FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_pf_terms TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_pf_terms');
    PERFORM public.guard_member_firm('public.payroll_pf_terms');
END $$;

COMMIT;
