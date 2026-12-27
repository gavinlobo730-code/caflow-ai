-- 939: where in Tamil Nadu an employee works, and the income their council's professional tax is read against (POST-A-885).
--
-- THE GAP
--
-- In Tamil Nadu professional tax is charged by the city or town and not by the State (Tamil Nadu Urban Local Bodies Rules, 2023, rule 275), so
-- payroll_employees.pt_state = 'TN' does not say whose tax it is, and nothing was ever deducted there. The Greater Chennai Corporation's rates and
-- the Rules are held now. Its tax is one amount for a half-year, read against the average half-yearly income of the PREVIOUS financial year (rule
-- 274(a)), which this client's payslips hold only for somebody who was paid here for the whole of that year.
--
-- WHAT THIS DOES
--
--   pt_local_body               'greater_chennai' or 'elsewhere'. NULL: nobody has said.
--   pt_half_yearly_income_paise the average half-yearly income the CA states, used in place of the payslips.
--   pt_half_yearly_income_fy    the financial year that income is of. A figure stated for one year is not used for the next.
--
-- No existing row changes: every employee starts with nothing recorded, and payroll names a Tamil Nadu employee who has not been placed.
-- The table stays the API's alone (549): no grant is touched.

BEGIN;

ALTER TABLE public.payroll_employees
  ADD COLUMN IF NOT EXISTS pt_local_body TEXT,
  ADD COLUMN IF NOT EXISTS pt_half_yearly_income_paise BIGINT,
  ADD COLUMN IF NOT EXISTS pt_half_yearly_income_fy TEXT;

ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_pt_local_body_check;
ALTER TABLE public.payroll_employees ADD CONSTRAINT payroll_employees_pt_local_body_check
  CHECK (pt_local_body IS NULL OR pt_local_body IN ('greater_chennai', 'elsewhere'));

ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_pt_half_yearly_income_check;
ALTER TABLE public.payroll_employees ADD CONSTRAINT payroll_employees_pt_half_yearly_income_check
  CHECK ((pt_half_yearly_income_paise IS NULL AND pt_half_yearly_income_fy IS NULL)
      OR (pt_half_yearly_income_paise IS NOT NULL AND pt_half_yearly_income_paise >= 0
          AND pt_half_yearly_income_fy IS NOT NULL AND pt_half_yearly_income_fy ~ '^[0-9]{4}-[0-9]{2}$'));

COMMENT ON COLUMN public.payroll_employees.pt_local_body IS
  'For an employee in Tamil Nadu, whose professional tax it is: greater_chennai (inside the Corporation''s limits) or elsewhere. NULL: not said (migration 939).';
COMMENT ON COLUMN public.payroll_employees.pt_half_yearly_income_paise IS
  'The average half-yearly income of pt_half_yearly_income_fy as the CA states it, without any bonus or gratuity (rule 274). NULL: read from the payslips.';
COMMENT ON COLUMN public.payroll_employees.pt_half_yearly_income_fy IS
  'The financial year pt_half_yearly_income_paise is of, as 2025-26. Set and cleared with it.';

COMMIT;
