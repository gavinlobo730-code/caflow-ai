-- Migration 947: the Labour Welfare Fund of Maharashtra and Karnataka is taken from pay and kept (POST-A-934).
--
-- WHAT WAS WRONG
--
-- Section 6BB of the Maharashtra Labour Welfare Fund Act, 1953 and section 7A of the Karnataka Labour Welfare Fund Act, 1965 charge a
-- contribution for everybody on an establishment's register on 30 June and 31 December (Maharashtra) or on 31 December (Karnataka): the
-- employee's share is taken from that month's wages and the employer pays both to the State's Board. Payroll took none and only said so.
--
-- WHAT THIS DOES
--
-- 1. `client_lwf_registrations`: one row for a client in a State. Whether it is an establishment the Act reaches, since when, and the
--    Board's number for it. Nothing is deducted until the first is answered: it turns on the count of the last twelve months and on what
--    the establishment is, which payroll cannot see.
-- 2. `payroll_employees.lwf_left_out_as`: the person is one the Act does not count (mainly a manager, a supervisor above the wage line, an
--    apprentice; in Karnataka, work that is none of skilled, unskilled, manual or clerical). Recorded, never inferred.
-- 3. The two shares on the slip, and their sum on the run, as every other statutory due is kept.
-- 4. The ledger the money waits in until it is paid, 'Labour Welfare Fund Payable', added to every chart that has none.
-- 5. The register of statutory payments (365, 935) takes the payment to the Board, State by State.
--
-- WHO MAY TOUCH THE TABLE: the API alone, like every payroll table (migration 549 and after).
--
-- # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. A payment row records something a human did at the Board's own site.

BEGIN;

CREATE TABLE IF NOT EXISTS public.client_lwf_registrations (
  id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id       UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  state         TEXT        NOT NULL,
  -- True: an establishment the State's Act reaches. False: it is not. The row is not made until one of them is said.
  is_reached    BOOLEAN     NOT NULL,
  -- The first day it was one, when that is not from the start.
  reached_since DATE,
  -- The number the State's Board gave the establishment, when it has one.
  board_number  TEXT,
  updated_by    UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT client_lwf_registrations_state CHECK (state ~ '^[A-Z]{2}$'),
  CONSTRAINT client_lwf_registrations_since CHECK (is_reached OR reached_since IS NULL),
  CONSTRAINT client_lwf_registrations_number CHECK (char_length(coalesce(board_number, '')) <= 60),
  CONSTRAINT client_lwf_registrations_one_a_state UNIQUE (firm_id, client_id, state)
);

COMMENT ON TABLE public.client_lwf_registrations IS
  'POST-A-934, migration 947. Whether a client is an establishment a State''s Labour Welfare Fund Act reaches, since when, and its number '
  'with that State''s Board. No row: not answered, so payroll deducts nothing there and says so.';

ALTER TABLE public.client_lwf_registrations ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "client_lwf_registrations_firm_isolation" ON public.client_lwf_registrations;
CREATE POLICY "client_lwf_registrations_firm_isolation" ON public.client_lwf_registrations
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "client_lwf_registrations_assignment_scope" ON public.client_lwf_registrations;
CREATE POLICY "client_lwf_registrations_assignment_scope" ON public.client_lwf_registrations
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "client_lwf_registrations_internal_partner_only" ON public.client_lwf_registrations;
CREATE POLICY "client_lwf_registrations_internal_partner_only" ON public.client_lwf_registrations
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "client_lwf_registrations_ro_insert" ON public.client_lwf_registrations;
CREATE POLICY "client_lwf_registrations_ro_insert" ON public.client_lwf_registrations
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_lwf_registrations_ro_update" ON public.client_lwf_registrations;
CREATE POLICY "client_lwf_registrations_ro_update" ON public.client_lwf_registrations
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_lwf_registrations_ro_delete" ON public.client_lwf_registrations;
CREATE POLICY "client_lwf_registrations_ro_delete" ON public.client_lwf_registrations
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.client_lwf_registrations FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.client_lwf_registrations TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.client_lwf_registrations');
    PERFORM public.guard_member_firm('public.client_lwf_registrations');
END $$;

ALTER TABLE public.payroll_employees ADD COLUMN IF NOT EXISTS lwf_left_out_as TEXT;
ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_lwf_left_out_as_check;
ALTER TABLE public.payroll_employees ADD CONSTRAINT payroll_employees_lwf_left_out_as_check
  CHECK (lwf_left_out_as IS NULL OR lwf_left_out_as IN ('manager', 'supervisor', 'apprentice', 'other_work')) NOT VALID;
ALTER TABLE public.payroll_employees VALIDATE CONSTRAINT payroll_employees_lwf_left_out_as_check;
COMMENT ON COLUMN public.payroll_employees.lwf_left_out_as IS
  'Migration 947. Why the State''s Labour Welfare Fund Act does not count this person: manager, supervisor, apprentice or other_work. NULL: counted.';

ALTER TABLE public.payroll_slips
  ADD COLUMN IF NOT EXISTS lwf_employee_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS lwf_employer_paise BIGINT NOT NULL DEFAULT 0;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_lwf_is_not_negative;
ALTER TABLE public.payroll_slips ADD CONSTRAINT payroll_slips_lwf_is_not_negative
  CHECK (lwf_employee_paise >= 0 AND lwf_employer_paise >= 0) NOT VALID;
ALTER TABLE public.payroll_slips VALIDATE CONSTRAINT payroll_slips_lwf_is_not_negative;
COMMENT ON COLUMN public.payroll_slips.lwf_employee_paise IS
  'Migration 947. The employee''s Labour Welfare Fund contribution, taken from this month''s pay.';
COMMENT ON COLUMN public.payroll_slips.lwf_employer_paise IS
  'Migration 947. The employer''s Labour Welfare Fund contribution for this person. It holds the employee''s share too where there was no pay to take that from.';

ALTER TABLE public.payroll_runs ADD COLUMN IF NOT EXISTS total_lwf_paise BIGINT NOT NULL DEFAULT 0;
COMMENT ON COLUMN public.payroll_runs.total_lwf_paise IS
  'Migration 947. Both shares of the Labour Welfare Fund for the month, employee and employer, as total_esi_paise is for ESI.';

INSERT INTO public.chart_of_accounts
  (firm_id, client_id, account_code, account_name, account_type, account_subtype, is_active, system_account_key)
SELECT DISTINCT c.firm_id, NULL::uuid,
       CASE WHEN EXISTS (SELECT 1 FROM public.chart_of_accounts x WHERE x.firm_id = c.firm_id AND x.account_code = '2011') THEN '2011-LWF' ELSE '2011' END,
       'Labour Welfare Fund Payable', 'Liability', 'Current Liability', TRUE, 'payroll_lwf_payable'
  FROM public.chart_of_accounts c
 WHERE c.client_id IS NULL
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts r
                    WHERE r.firm_id = c.firm_id AND r.client_id IS NULL
                      AND (r.system_account_key = 'payroll_lwf_payable' OR r.account_name ILIKE '%Labour Welfare Fund Payable%'))
ON CONFLICT DO NOTHING;

ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittances_scheme_check;
ALTER TABLE public.statutory_remittances ADD CONSTRAINT statutory_remittances_scheme_check
  CHECK (scheme IN ('esic', 'professional_tax', 'epf', 'lwf'));
ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittance_state_belongs_to_pt;
ALTER TABLE public.statutory_remittances ADD CONSTRAINT statutory_remittance_state_belongs_to_pt
  CHECK ((scheme IN ('professional_tax', 'lwf') AND state IS NOT NULL) OR (scheme IN ('esic', 'epf') AND state IS NULL));
-- What is recorded for the fund is the payment: neither Act read asks a return of its own beside it.
ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittance_lwf_is_a_payment;
ALTER TABLE public.statutory_remittances ADD CONSTRAINT statutory_remittance_lwf_is_a_payment
  CHECK (scheme <> 'lwf' OR status = 'paid');
COMMENT ON COLUMN public.statutory_remittances.scheme IS
  'esic, professional_tax, epf or lwf. An epf row is the month''s PAYMENT to EPFO (the challan with its TRRN), never its return, which is '
  'public.epfo_ecr_filings (migration 935). An lwf row is a payment to a State''s Labour Welfare Board (migration 947).';

COMMIT;
