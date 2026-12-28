-- Migration 978: an employer's National Pension System contribution is an item of an employee's pay (POST-B-155).
--
-- WHAT WAS WRONG
--
-- Payroll had no place for what an employer puts into an employee's National Pension System account. It is salary (section 17(1)(viii) of the
-- Income-tax Act 1961; section 16(k) of the 2025 Act) and is deducted up to a limit (section 80CCD(2); section 124), so without it the payslip, the
-- books and the year's salary statement were all short of it, and the relief was given only where the EMPLOYEE declared it.
--
-- WHAT THIS DOES
--
-- 1. `payroll_employer_nps`: one row a choice, a rate on basic pay and dearness allowance or a fixed amount a month, from a salary month to
--    another. The one that began last decides a month.
-- 2. `payroll_slips.nps_employer_paise` and its sum on the run, `payroll_runs.total_nps_paise`.
-- 3. The ledger the money waits in until it is paid over, 'NPS Payable', added to every chart that has none.
--
-- WHO MAY TOUCH THE TABLE: the API alone, like every payroll table (migration 549 and after).
--
-- # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here pays or uploads a contribution.

BEGIN;

CREATE TABLE IF NOT EXISTS public.payroll_employer_nps (
  id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id       UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  employee_id   UUID        NOT NULL REFERENCES public.payroll_employees(id) ON DELETE CASCADE,
  -- The first day of the first and of the last salary month it is made for. No last month: it goes on.
  first_month   DATE        NOT NULL,
  last_month    DATE,
  -- Basis points of basic pay and dearness allowance (1,000 is 10%), or a fixed amount a month.
  rate_bps      INTEGER,
  amount_paise  BIGINT,
  note          TEXT,
  recorded_by   UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_employer_nps_months CHECK (
    EXTRACT(day FROM first_month) = 1
    AND (last_month IS NULL OR (EXTRACT(day FROM last_month) = 1 AND last_month >= first_month))),
  CONSTRAINT payroll_employer_nps_rate_or_amount CHECK (num_nonnulls(rate_bps, amount_paise) = 1),
  CONSTRAINT payroll_employer_nps_rate CHECK (rate_bps IS NULL OR rate_bps BETWEEN 1 AND 10000),
  CONSTRAINT payroll_employer_nps_amount CHECK (amount_paise IS NULL OR amount_paise > 0),
  CONSTRAINT payroll_employer_nps_note CHECK (char_length(coalesce(note, '')) <= 500),
  CONSTRAINT payroll_employer_nps_one_per_start UNIQUE (employee_id, first_month)
);

COMMENT ON TABLE public.payroll_employer_nps IS
  'POST-B-155, migration 978. What an employer puts into an employee''s National Pension System account: a rate on basic pay and dearness '
  'allowance or a fixed amount, from first_month to last_month. The row with the latest first_month that has begun decides a month. Never '
  'taken from the employee''s pay.';

CREATE INDEX IF NOT EXISTS idx_payroll_employer_nps_client
  ON public.payroll_employer_nps (firm_id, client_id);

ALTER TABLE public.payroll_employer_nps ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "payroll_employer_nps_firm_isolation" ON public.payroll_employer_nps;
CREATE POLICY "payroll_employer_nps_firm_isolation" ON public.payroll_employer_nps
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "payroll_employer_nps_assignment_scope" ON public.payroll_employer_nps;
CREATE POLICY "payroll_employer_nps_assignment_scope" ON public.payroll_employer_nps
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "payroll_employer_nps_internal_partner_only" ON public.payroll_employer_nps;
CREATE POLICY "payroll_employer_nps_internal_partner_only" ON public.payroll_employer_nps
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "payroll_employer_nps_ro_insert" ON public.payroll_employer_nps;
CREATE POLICY "payroll_employer_nps_ro_insert" ON public.payroll_employer_nps
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_employer_nps_ro_update" ON public.payroll_employer_nps;
CREATE POLICY "payroll_employer_nps_ro_update" ON public.payroll_employer_nps
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_employer_nps_ro_delete" ON public.payroll_employer_nps;
CREATE POLICY "payroll_employer_nps_ro_delete" ON public.payroll_employer_nps
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.payroll_employer_nps FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_employer_nps TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_employer_nps');
    PERFORM public.guard_member_firm('public.payroll_employer_nps');
END $$;

ALTER TABLE public.payroll_slips ADD COLUMN IF NOT EXISTS nps_employer_paise BIGINT NOT NULL DEFAULT 0;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_nps_is_not_negative;
ALTER TABLE public.payroll_slips ADD CONSTRAINT payroll_slips_nps_is_not_negative CHECK (nps_employer_paise >= 0) NOT VALID;
ALTER TABLE public.payroll_slips VALIDATE CONSTRAINT payroll_slips_nps_is_not_negative;
COMMENT ON COLUMN public.payroll_slips.nps_employer_paise IS
  'Migration 978. The employer''s National Pension System contribution for this person for the month. Not in gross_paise and not in net_paise: it is '
  'salary for income tax (section 17(1)(viii)) and is paid to the account, never to the person.';

ALTER TABLE public.payroll_runs ADD COLUMN IF NOT EXISTS total_nps_paise BIGINT NOT NULL DEFAULT 0;
COMMENT ON COLUMN public.payroll_runs.total_nps_paise IS
  'Migration 978. The employer''s National Pension System contributions of the month, for everybody on the run.';

INSERT INTO public.chart_of_accounts
  (firm_id, client_id, account_code, account_name, account_type, account_subtype, is_active, system_account_key)
SELECT DISTINCT c.firm_id, NULL::uuid,
       CASE WHEN EXISTS (SELECT 1 FROM public.chart_of_accounts x WHERE x.firm_id = c.firm_id AND x.account_code = '2013') THEN '2013-NPS' ELSE '2013' END,
       'NPS Payable', 'Liability', 'Current Liability', TRUE, 'payroll_nps_payable'
  FROM public.chart_of_accounts c
 WHERE c.client_id IS NULL
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts r
                    WHERE r.firm_id = c.firm_id AND r.client_id IS NULL
                      AND (r.system_account_key = 'payroll_nps_payable' OR r.account_name ILIKE '%NPS Payable%'))
ON CONFLICT DO NOTHING;

COMMIT;
