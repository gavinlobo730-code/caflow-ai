-- Migration 883: an employee with a disability can be recorded, so the ESI wage limit asked of them is Rs 25,000 (POST-B-145).
--
-- WHY
--   ESIC's Coverage page (esic.gov.in/coverage, reviewed 04-04-2025, stored as
--   docs/compliance/sources/labour-codes/esic-coverage-page-reviewed-2025-04-04.txt): "The existing wage limit for coverage under the
--   Act, effective from 01.01.2017, is Rs.21,000/- per month (Rs.25,000/- per month in the case of Persons with Disability)." Payroll
--   asked Rs 21,000 of everybody, because nothing recorded that an employee is such a person, so one paid between the two was left
--   out of ESI with nothing deducted and nothing said. The owner decided on 1 December 2026 that the limit and the record are built.
--
-- WHAT THIS DOES
--   payroll_employees.person_with_disability: a fact the CA records. FALSE means nobody has recorded it, never "not such a person",
--   and nothing infers it. An employee whose date of relief from the employer's share is recorded (migration 847) is read as one too,
--   by the code, so no existing row is written here.
--   Additive: no existing row changes meaning; the code that reads it ships after this has applied.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.payroll_employees
  ADD COLUMN IF NOT EXISTS person_with_disability boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN public.payroll_employees.person_with_disability IS
  'POST-B-145: the CA has recorded that this employee is a person with disability (RPwD Act 2016 or the National Trust Act 1999), so the ESI wage limit asked of them is Rs 25,000 a month. FALSE: not recorded, never "is not".';

COMMIT;
