-- Migration 901: salary from another employer in the same year, and the tax that employer deducted (POST-A-084).
--
-- WHAT WAS WRONG
--
-- An employee who joins part-way through a year, or works for two employers at once, may furnish to one of them the salary due or
-- received from the other and the tax deducted from it, and that employer "shall take into account the details so furnished for
-- the purposes of making the deduction" (Income-tax Act 1961 s.192(2), Form No. 12B under Rule 26A; Income-tax Act 2025 s.392(4)(a),
-- Form No. 122 under rule 204 of the Income-tax Rules 2026). Payroll held no such record, so a mid-year joiner was withheld on this
-- employer's pay alone, at too low a slab, and the 24Q annexure's "Reported Taxable Amount on which tax is deducted by previous
-- employer(s)" and "Reported amount of tax deducted at source by other employer(s)" were always nil.
--
-- WHAT THIS DOES
--
-- 1. `payroll_other_employer_salary`: one row per other employer per employee per financial year, as the employee furnished it. The
--    reported salary (after any exemption that employer allowed, before the standard deduction, which is given once on the year's
--    total), the tax that employer deducted, any professional tax it deducted, the period, the day it was furnished and the papers
--    behind it. A fact about somebody else's payroll: nothing is posted, no slip is made, nothing is remitted from here.
--    It is NOT the opening position (migration 641), which is THIS employer's own pay before the product ran.
-- 2. Four columns on `payroll_slips`, so a released slip keeps what its tax was computed with after the record is edited: the
--    reported salary that was in the year's estimate, the reported tax that was credited, and, where a record counted, the month's
--    tax with the particulars and on this employer's salary alone (the two differ in what s.392(4)(b) of the 2025 Act may bar).
--
-- WHO MAY TOUCH IT: the API alone. No privilege is granted to `authenticated` (the browser reaches no payroll table, migrations 549
-- and after); the row policies are kept as the second lock, with the assignment scope every client table carries.

BEGIN;

CREATE TABLE IF NOT EXISTS public.payroll_other_employer_salary (
  id                      UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id                 UUID        NOT NULL REFERENCES public.firms(id)             ON DELETE CASCADE,
  client_id               UUID        NOT NULL REFERENCES public.clients(id)           ON DELETE CASCADE,
  employee_id             UUID        NOT NULL REFERENCES public.payroll_employees(id) ON DELETE CASCADE,
  financial_year          TEXT        NOT NULL,
  employer_name           TEXT        NOT NULL,
  employer_tan            TEXT,
  period_from             DATE        NOT NULL,
  period_to               DATE        NOT NULL,
  -- The 24Q annexure's column 339: after any exemption the other employer allowed, before the standard deduction.
  salary_paise            BIGINT      NOT NULL,
  -- Column 388: the tax the other employer deducted from that salary.
  tds_paise               BIGINT      NOT NULL,
  -- s.16(iii): tax on employment the employee paid through the other employer.
  professional_tax_paise  BIGINT      NOT NULL DEFAULT 0,
  -- "Thereupon" (s.192(2)): the particulars count from the month the employee furnished them.
  furnished_on            DATE        NOT NULL,
  proof_attachments       JSONB       NOT NULL DEFAULT '[]'::jsonb,
  source_note             TEXT,
  entered_by              UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_other_employer_salary_fy_label CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT payroll_other_employer_salary_name CHECK (char_length(btrim(employer_name)) BETWEEN 1 AND 200),
  CONSTRAINT payroll_other_employer_salary_tan CHECK (employer_tan IS NULL OR employer_tan ~ '^[A-Z]{4}[0-9]{5}[A-Z]$'),
  CONSTRAINT payroll_other_employer_salary_period CHECK (period_from <= period_to),
  -- The period and the day it was furnished lie inside the financial year the row names (1 April to 31 March).
  CONSTRAINT payroll_other_employer_salary_in_the_year CHECK (
    period_from  >= make_date(left(financial_year, 4)::int, 4, 1)
    AND period_to    <= make_date(left(financial_year, 4)::int + 1, 3, 31)
    AND furnished_on >= make_date(left(financial_year, 4)::int, 4, 1)
    AND furnished_on <= make_date(left(financial_year, 4)::int + 1, 3, 31)),
  CONSTRAINT payroll_other_employer_salary_amounts CHECK (
    salary_paise > 0 AND tds_paise >= 0 AND professional_tax_paise >= 0
    AND tds_paise + professional_tax_paise <= salary_paise),
  CONSTRAINT payroll_other_employer_salary_proofs CHECK (
    jsonb_typeof(proof_attachments) = 'array' AND jsonb_array_length(proof_attachments) <= 20),
  CONSTRAINT payroll_other_employer_salary_note CHECK (char_length(coalesce(source_note, '')) <= 500)
);

COMMENT ON TABLE public.payroll_other_employer_salary IS
  'POST-A-084, migration 901. Salary an employee reported from another employer in the same financial year and the tax that employer '
  'deducted (Income-tax Act 1961 s.192(2), Form 12B; Income-tax Act 2025 s.392(4)(a), Form 122). Read by the salary withholding for '
  'run months on or after the month it was furnished, and by the 24Q annexure. Not the opening position (641); posts nothing.';

CREATE INDEX IF NOT EXISTS idx_payroll_other_employer_salary_client_year
  ON public.payroll_other_employer_salary (firm_id, client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_payroll_other_employer_salary_employee
  ON public.payroll_other_employer_salary (employee_id);

ALTER TABLE public.payroll_other_employer_salary ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "payroll_other_employer_salary_firm_isolation" ON public.payroll_other_employer_salary;
CREATE POLICY "payroll_other_employer_salary_firm_isolation" ON public.payroll_other_employer_salary
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "payroll_other_employer_salary_assignment_scope" ON public.payroll_other_employer_salary;
CREATE POLICY "payroll_other_employer_salary_assignment_scope" ON public.payroll_other_employer_salary
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "payroll_other_employer_salary_internal_partner_only" ON public.payroll_other_employer_salary;
CREATE POLICY "payroll_other_employer_salary_internal_partner_only" ON public.payroll_other_employer_salary
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

-- A member made read-only on a client writes nothing in it (797), as on every table that asks the assignment scope.
DROP POLICY IF EXISTS "payroll_other_employer_salary_ro_insert" ON public.payroll_other_employer_salary;
CREATE POLICY "payroll_other_employer_salary_ro_insert" ON public.payroll_other_employer_salary
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_other_employer_salary_ro_update" ON public.payroll_other_employer_salary;
CREATE POLICY "payroll_other_employer_salary_ro_update" ON public.payroll_other_employer_salary
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_other_employer_salary_ro_delete" ON public.payroll_other_employer_salary;
CREATE POLICY "payroll_other_employer_salary_ro_delete" ON public.payroll_other_employer_salary
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.payroll_other_employer_salary FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_other_employer_salary TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_other_employer_salary');
    PERFORM public.guard_member_firm('public.payroll_other_employer_salary');
END $$;

-- What a slip's tax was computed with. Nil and NULL on every slip written before this migration, which is true of all of them:
-- nothing could record another employer's salary.
ALTER TABLE public.payroll_slips
  ADD COLUMN IF NOT EXISTS other_employer_salary_in_tds_estimate_paise BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS other_employer_tds_credited_paise           BIGINT NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS tds_with_other_employer_paise               BIGINT,
  ADD COLUMN IF NOT EXISTS tds_on_own_salary_alone_paise               BIGINT;
ALTER TABLE public.payroll_slips DROP CONSTRAINT IF EXISTS payroll_slips_other_employer_figures_check;
ALTER TABLE public.payroll_slips ADD CONSTRAINT payroll_slips_other_employer_figures_check CHECK (
  other_employer_salary_in_tds_estimate_paise >= 0 AND other_employer_tds_credited_paise >= 0
  AND (tds_with_other_employer_paise IS NULL) = (tds_on_own_salary_alone_paise IS NULL)
  AND (tds_with_other_employer_paise IS NULL OR (tds_with_other_employer_paise >= 0 AND tds_on_own_salary_alone_paise >= 0))) NOT VALID;
ALTER TABLE public.payroll_slips VALIDATE CONSTRAINT payroll_slips_other_employer_figures_check;

COMMIT;
