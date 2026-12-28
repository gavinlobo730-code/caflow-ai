-- Migration 967: a client's own pay heads, and what each of its employees has of them (POST-A-086).
--
-- WHAT WAS WRONG
--
-- Payroll had basic pay, two percentages of it and four fixed amounts. A shift allowance was typed into "other allowances" and lost its name on the
-- payslip; a canteen, a co-operative society or a trade union had no deduction at all.
--
-- WHAT THIS DOES
--
-- 1. `payroll_pay_heads`: the client's heads. What each is (a purpose the law names), whether it is wages for provident fund and ESI, and whether it is
--    salary for income tax. The rule is `domain/payroll/pay_heads`; the CA's answer is what is kept.
-- 2. `payroll_employee_pay_heads`: one person's amount of one head, from a month and until one.
-- 3. The payslip keeps its own lines, names and all, so a head changed or removed later does not restate a released month; and the sums the ledger and the
--    returns read. It keeps the wage ESI was charged on too: a head can be wages for ESI and not for provident fund, and the two could not be told apart.
-- 4. The ledger what was deducted waits in until it is paid over, 'Employee Deductions Payable', added to every chart that has none.
--
-- WHO MAY TOUCH THE TABLES: the API alone, like every payroll table (migration 549 and after).

BEGIN;

CREATE TABLE IF NOT EXISTS public.payroll_pay_heads (
  id                 UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id            UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id          UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  name               TEXT        NOT NULL,
  side               TEXT        NOT NULL,
  -- What the law calls it: a clause of section 2(88) of the Code on Social Security for an earning, of section 18(2) of the Code on Wages for a deduction.
  nature             TEXT        NOT NULL,
  pf_wages           BOOLEAN     NOT NULL DEFAULT FALSE,
  esi_wages          BOOLEAN     NOT NULL DEFAULT FALSE,
  taxable            BOOLEAN     NOT NULL DEFAULT TRUE,
  -- An earning is cut by unpaid days unless this is false.
  follows_attendance BOOLEAN     NOT NULL DEFAULT TRUE,
  -- What a month could not take of a deduction is added to the next month's.
  carries_forward    BOOLEAN     NOT NULL DEFAULT TRUE,
  -- A head no longer offered. What a person already has of it runs until its own last month.
  is_active          BOOLEAN     NOT NULL DEFAULT TRUE,
  updated_by         UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_pay_heads_side CHECK (side IN ('earning', 'deduction')),
  CONSTRAINT payroll_pay_heads_name CHECK (char_length(name) BETWEEN 2 AND 60),
  CONSTRAINT payroll_pay_heads_nature CHECK (
    (side = 'earning'   AND nature IN ('regular', 'conveyance', 'special_expenses', 'house_rent', 'overtime', 'commission')) OR
    (side = 'deduction' AND nature IN ('house', 'amenity', 'approved_loan', 'court_order', 'insurance', 'cooperative', 'trade_union', 'relief_fund'))),
  CONSTRAINT payroll_pay_heads_a_deduction_is_not_wages CHECK (side = 'earning' OR (NOT pf_wages AND NOT esi_wages)),
  CONSTRAINT payroll_pay_heads_what_is_not_salary CHECK (taxable OR nature = 'special_expenses')
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_payroll_pay_heads_name ON public.payroll_pay_heads (firm_id, client_id, lower(name));

COMMENT ON TABLE public.payroll_pay_heads IS
  'POST-A-086, migration 967. A client''s own allowances and deductions, beside the fixed ones on the employee, with the statutory answers the CA saved.';

CREATE TABLE IF NOT EXISTS public.payroll_employee_pay_heads (
  id           UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id      UUID        NOT NULL REFERENCES public.firms(id)             ON DELETE CASCADE,
  client_id    UUID        NOT NULL REFERENCES public.clients(id)           ON DELETE CASCADE,
  employee_id  UUID        NOT NULL REFERENCES public.payroll_employees(id) ON DELETE CASCADE,
  head_id      UUID        NOT NULL REFERENCES public.payroll_pay_heads(id) ON DELETE CASCADE,
  amount_paise BIGINT      NOT NULL,
  from_month   TEXT        NOT NULL,
  last_month   TEXT,
  updated_by   UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_employee_pay_heads_amount CHECK (amount_paise > 0),
  CONSTRAINT payroll_employee_pay_heads_from CHECK (from_month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
  CONSTRAINT payroll_employee_pay_heads_last CHECK (last_month IS NULL OR (last_month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$' AND last_month >= from_month)),
  CONSTRAINT payroll_employee_pay_heads_one_from_a_month UNIQUE (employee_id, head_id, from_month)
);
CREATE INDEX IF NOT EXISTS idx_payroll_employee_pay_heads_client ON public.payroll_employee_pay_heads (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_payroll_employee_pay_heads_head ON public.payroll_employee_pay_heads (head_id);

COMMENT ON TABLE public.payroll_employee_pay_heads IS
  'POST-A-086, migration 967. One employee''s monthly amount of one of the client''s own pay heads, from a month and until one. The row with '
  'the latest from_month that has begun decides a month, so a change is a new row and taking it away brings the one before it back.';

ALTER TABLE public.payroll_pay_heads ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "payroll_pay_heads_firm_isolation" ON public.payroll_pay_heads;
CREATE POLICY "payroll_pay_heads_firm_isolation" ON public.payroll_pay_heads
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "payroll_pay_heads_assignment_scope" ON public.payroll_pay_heads;
CREATE POLICY "payroll_pay_heads_assignment_scope" ON public.payroll_pay_heads
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "payroll_pay_heads_internal_partner_only" ON public.payroll_pay_heads;
CREATE POLICY "payroll_pay_heads_internal_partner_only" ON public.payroll_pay_heads
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "payroll_pay_heads_ro_insert" ON public.payroll_pay_heads;
CREATE POLICY "payroll_pay_heads_ro_insert" ON public.payroll_pay_heads
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_pay_heads_ro_update" ON public.payroll_pay_heads;
CREATE POLICY "payroll_pay_heads_ro_update" ON public.payroll_pay_heads
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_pay_heads_ro_delete" ON public.payroll_pay_heads;
CREATE POLICY "payroll_pay_heads_ro_delete" ON public.payroll_pay_heads
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.payroll_pay_heads FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_pay_heads TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_pay_heads');
    PERFORM public.guard_member_firm('public.payroll_pay_heads');
END $$;

ALTER TABLE public.payroll_employee_pay_heads ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "payroll_employee_pay_heads_firm_isolation" ON public.payroll_employee_pay_heads;
CREATE POLICY "payroll_employee_pay_heads_firm_isolation" ON public.payroll_employee_pay_heads
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "payroll_employee_pay_heads_assignment_scope" ON public.payroll_employee_pay_heads;
CREATE POLICY "payroll_employee_pay_heads_assignment_scope" ON public.payroll_employee_pay_heads
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "payroll_employee_pay_heads_internal_partner_only" ON public.payroll_employee_pay_heads;
CREATE POLICY "payroll_employee_pay_heads_internal_partner_only" ON public.payroll_employee_pay_heads
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "payroll_employee_pay_heads_ro_insert" ON public.payroll_employee_pay_heads;
CREATE POLICY "payroll_employee_pay_heads_ro_insert" ON public.payroll_employee_pay_heads
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_employee_pay_heads_ro_update" ON public.payroll_employee_pay_heads;
CREATE POLICY "payroll_employee_pay_heads_ro_update" ON public.payroll_employee_pay_heads
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_employee_pay_heads_ro_delete" ON public.payroll_employee_pay_heads;
CREATE POLICY "payroll_employee_pay_heads_ro_delete" ON public.payroll_employee_pay_heads
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.payroll_employee_pay_heads FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_employee_pay_heads TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_employee_pay_heads');
    PERFORM public.guard_member_firm('public.payroll_employee_pay_heads');
END $$;

ALTER TABLE public.payroll_slips
  ADD COLUMN IF NOT EXISTS own_heads            JSONB  NOT NULL DEFAULT '[]'::jsonb,
  ADD COLUMN IF NOT EXISTS own_earnings_paise   BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS own_taxable_paise    BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS own_deductions_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS esi_wages_paise      BIGINT;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_own_heads_are_not_negative;
ALTER TABLE public.payroll_slips ADD CONSTRAINT payroll_slips_own_heads_are_not_negative CHECK (
  own_earnings_paise >= 0 AND own_deductions_paise >= 0 AND own_taxable_paise BETWEEN 0 AND own_earnings_paise
  AND jsonb_typeof(own_heads) = 'array') NOT VALID;
ALTER TABLE public.payroll_slips VALIDATE CONSTRAINT payroll_slips_own_heads_are_not_negative;
COMMENT ON COLUMN public.payroll_slips.own_heads IS
  'Migration 967. The lines of the client''s own pay heads on this payslip, each with its name and statutory answers as they were. A released month is read from here.';
COMMENT ON COLUMN public.payroll_slips.own_earnings_paise IS 'Migration 967. The earnings among own_heads, inside gross_paise.';
COMMENT ON COLUMN public.payroll_slips.own_taxable_paise IS 'Migration 967. The part of own_earnings_paise that is salary for income tax (section 17(1)).';
COMMENT ON COLUMN public.payroll_slips.esi_wages_paise IS
  'Migration 967. The wage this slip''s ESI was charged on. NULL on a slip worked out before it was kept: the return then works it out from the slip''s other figures, '
  'which cannot tell a payment that is wages for provident fund and not for ESI.';
COMMENT ON COLUMN public.payroll_slips.own_deductions_paise IS 'Migration 967. The deductions among own_heads, taken from net pay after every other deduction.';

ALTER TABLE public.payroll_runs ADD COLUMN IF NOT EXISTS total_own_deductions_paise BIGINT NOT NULL DEFAULT 0;
COMMENT ON COLUMN public.payroll_runs.total_own_deductions_paise IS
  'Migration 967. The month''s deductions under the client''s own pay heads, owed to whoever each is for.';

INSERT INTO public.chart_of_accounts
  (firm_id, client_id, account_code, account_name, account_type, account_subtype, is_active, system_account_key)
SELECT DISTINCT c.firm_id, NULL::uuid,
       CASE WHEN EXISTS (SELECT 1 FROM public.chart_of_accounts x WHERE x.firm_id = c.firm_id AND x.account_code = '2012') THEN '2012-DED' ELSE '2012' END,
       'Employee Deductions Payable', 'Liability', 'Current Liability', TRUE, 'payroll_own_deductions_payable'
  FROM public.chart_of_accounts c
 WHERE c.client_id IS NULL
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts r
                    WHERE r.firm_id = c.firm_id AND r.client_id IS NULL
                      AND (r.system_account_key = 'payroll_own_deductions_payable' OR r.account_name ILIKE '%Employee Deductions Payable%'))
ON CONFLICT DO NOTHING;

COMMIT;
