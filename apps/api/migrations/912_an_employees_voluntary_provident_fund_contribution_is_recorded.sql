-- Migration 912: an employee's additional voluntary provident fund contribution (POST-A-806).
--
-- WHAT WAS WRONG
--
-- Paragraph 19 of the Employees' Provident Funds Scheme, 2026 lets an employee contribute "on a voluntary basis, an additional
-- contribution on wages exceeding the statutory wage ceiling at statutory rate or at any rate in excess of statutory rate". The
-- employer need not match it (19(2)), pays administrative charges on those wages (19(3)), and the employee "may at any time, opt to
-- reduce or stop" (19(4)). Payroll knew only the joint option of paragraph 9(4), which charges the employer 12% of the whole wage too,
-- so such an employee was run at the statutory 12% of the ceiling and the extra was on no payslip and in no return file.
--
-- WHAT THIS DOES
--
-- 1. `payroll_voluntary_pf`: one row per choice, from the month it starts. Either a rate on the wages above the ceiling or a fixed
--    amount a month, never both. A later row takes over from an earlier one, and `last_month` ends the choice, so a month already run
--    keeps the answer it was run with.
-- 2. Two columns on `payroll_slips`: how much of the employee's provident fund deduction is voluntary, and the wages above the ceiling
--    it was worked on, so a released slip keeps both after the choice changes.
--
-- WHO MAY TOUCH IT: the API alone, like every payroll table (migration 549 and after).

BEGIN;

CREATE TABLE IF NOT EXISTS public.payroll_voluntary_pf (
  id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id       UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  employee_id   UUID        NOT NULL REFERENCES public.payroll_employees(id) ON DELETE CASCADE,
  -- The first day of the first and of the last salary month it applies to. No last month: it goes on.
  first_month   DATE        NOT NULL,
  last_month    DATE,
  -- Basis points of the wages above the wage ceiling (1,200 is 12%), or a fixed amount a month.
  rate_bps      INTEGER,
  amount_paise  BIGINT,
  note          TEXT,
  recorded_by   UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_voluntary_pf_months CHECK (
    EXTRACT(day FROM first_month) = 1
    AND (last_month IS NULL OR (EXTRACT(day FROM last_month) = 1 AND last_month >= first_month))),
  CONSTRAINT payroll_voluntary_pf_rate_or_amount CHECK (num_nonnulls(rate_bps, amount_paise) = 1),
  CONSTRAINT payroll_voluntary_pf_rate CHECK (rate_bps IS NULL OR rate_bps BETWEEN 1 AND 10000),
  CONSTRAINT payroll_voluntary_pf_amount CHECK (amount_paise IS NULL OR amount_paise > 0),
  CONSTRAINT payroll_voluntary_pf_note CHECK (char_length(coalesce(note, '')) <= 500),
  CONSTRAINT payroll_voluntary_pf_one_per_start UNIQUE (employee_id, first_month)
);

COMMENT ON TABLE public.payroll_voluntary_pf IS
  'POST-A-806, migration 912. An employee''s additional voluntary provident fund contribution (EPF Scheme 2026, paragraph 19): a rate on '
  'the wages above the wage ceiling or a fixed amount, from first_month to last_month. The row with the latest first_month that has '
  'begun decides a month. The employer does not match it. Not the joint option (payroll_employees.pf_on_actual_wages, 477).';

CREATE INDEX IF NOT EXISTS idx_payroll_voluntary_pf_client
  ON public.payroll_voluntary_pf (firm_id, client_id);

ALTER TABLE public.payroll_voluntary_pf ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "payroll_voluntary_pf_firm_isolation" ON public.payroll_voluntary_pf;
CREATE POLICY "payroll_voluntary_pf_firm_isolation" ON public.payroll_voluntary_pf
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "payroll_voluntary_pf_assignment_scope" ON public.payroll_voluntary_pf;
CREATE POLICY "payroll_voluntary_pf_assignment_scope" ON public.payroll_voluntary_pf
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "payroll_voluntary_pf_internal_partner_only" ON public.payroll_voluntary_pf;
CREATE POLICY "payroll_voluntary_pf_internal_partner_only" ON public.payroll_voluntary_pf
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "payroll_voluntary_pf_ro_insert" ON public.payroll_voluntary_pf;
CREATE POLICY "payroll_voluntary_pf_ro_insert" ON public.payroll_voluntary_pf
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_voluntary_pf_ro_update" ON public.payroll_voluntary_pf;
CREATE POLICY "payroll_voluntary_pf_ro_update" ON public.payroll_voluntary_pf
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_voluntary_pf_ro_delete" ON public.payroll_voluntary_pf;
CREATE POLICY "payroll_voluntary_pf_ro_delete" ON public.payroll_voluntary_pf
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.payroll_voluntary_pf FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_voluntary_pf TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_voluntary_pf');
    PERFORM public.guard_member_firm('public.payroll_voluntary_pf');
END $$;

ALTER TABLE public.payroll_slips
  ADD COLUMN IF NOT EXISTS pf_voluntary_paise       BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS pf_voluntary_wages_paise BIGINT NOT NULL DEFAULT 0;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_pf_voluntary_is_within_the_deduction;
ALTER TABLE public.payroll_slips ADD CONSTRAINT payroll_slips_pf_voluntary_is_within_the_deduction CHECK (
  pf_voluntary_paise >= 0 AND pf_voluntary_wages_paise >= 0 AND pf_voluntary_paise <= pf_employee_paise) NOT VALID;
ALTER TABLE public.payroll_slips VALIDATE CONSTRAINT payroll_slips_pf_voluntary_is_within_the_deduction;
COMMENT ON COLUMN public.payroll_slips.pf_voluntary_paise IS
  'Migration 912. How much of pf_employee_paise is the employee''s voluntary contribution (EPF Scheme 2026, paragraph 19). The employer '
  'does not match it.';
COMMENT ON COLUMN public.payroll_slips.pf_voluntary_wages_paise IS
  'Migration 912. The wages above the wage ceiling the voluntary contribution was worked on, which carry administrative charges (19(3)).';

COMMIT;
