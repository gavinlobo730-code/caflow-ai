-- Migration 847: an employee with a disability can be recorded, so the employer's ESI share is not charged for them (POST-A-746).
--
-- WHY
--   Rule 19(2) of the Code on Social Security (Central) Rules, 2026 (G.S.R. 344(E), stored under
--   docs/compliance/sources/labour-codes/, read 18-12-2026): "In respect of an employee who is a person with disability under the
--   Rights of Persons with Disabilities Act, 2016 (49 of 2016) and under the National Trust for Welfare of Persons with Autism,
--   Cerebral Palsy, Mental Retardation and Multiple Disabilities Act, 1999 (44 of 1999), the employer shall not be required to pay
--   employer's share of contribution up to a maximum period of three years or for such period as may be specified by the Central
--   Government, from the date of commencement of the contribution period." Rule 19(3) has the Central Government reimburse the
--   Corporation. Payroll charges the employer's three and one-fourth per cent for every insured employee, because nothing recorded
--   that an employee is such a person.
--
-- WHAT THIS DOES
--   payroll_employees.esi_disability_relief_from: the date of commencement of the contribution period from which rule 19(2)
--   relieves the employer's share for this employee, as the CA records it. NULL means nobody has recorded it, never "not such a
--   person". The date is not checked against the 1 April / 1 October periods: the 2026 Rules leave a contribution period to the
--   regulations under section 157 (rule 2(q)), whose standing is itself open (POST-A-747), so it is taken as recorded.
--   Additive: no existing row changes meaning; the code that reads it ships after this has applied.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.payroll_employees
  ADD COLUMN IF NOT EXISTS esi_disability_relief_from date;

COMMENT ON COLUMN public.payroll_employees.esi_disability_relief_from IS
  'POST-A-746: the date of commencement of the contribution period from which rule 19(2) of the Code on Social Security (Central) Rules 2026 relieves the employer''s ESI share for this employee, a person with disability under the RPwD Act 2016 or the National Trust Act 1999, for up to three years. NULL: not recorded.';

COMMIT;
