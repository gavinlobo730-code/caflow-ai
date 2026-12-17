-- 840: a billing schedule carries the service code (SAC) a Partner chose for it (POST-A-606).
--
-- Every fee line the practice billed carried SAC 998211 from one constant. GSTN's HSN and SAC master names 998211 "Legal advisory
-- and representation services concerning criminal law" (docs/compliance/sources/gst-hsn-sac/sac-master.csv). A CA's services take
-- a code per kind of service (auditing 998221, accounting and bookkeeping 998222, payroll 998223, corporate tax 998231, individual
-- tax 998232, other tax work 998239), so the code is carried on each schedule, chosen by a Partner, with no default.
--
-- NULLABLE, AND EVERY EXISTING ROW STAYS NULL. A NULL is "no code chosen yet": the screen says so and the billing run makes no
-- draft from the schedule until a Partner chooses one. Filling the old rows with any code would be the guess this migration
-- exists to stop.
--
-- The CHECK is the SHAPE of a services code (six digits, chapter 99), not the list: which codes a Partner may choose is the API's
-- (domain/billing/practice_sac.PRACTICE_SAC_CODES), and a second copy of that list here would drift from it.

ALTER TABLE public.billing_schedules ADD COLUMN IF NOT EXISTS sac_code text;

ALTER TABLE public.billing_schedules DROP CONSTRAINT IF EXISTS billing_schedules_sac_code_check;
ALTER TABLE public.billing_schedules ADD CONSTRAINT billing_schedules_sac_code_check
  CHECK (sac_code IS NULL OR sac_code ~ '^99[0-9]{4}$');

COMMENT ON COLUMN public.billing_schedules.sac_code IS
  'The service code (SAC) a Partner chose for the fees this schedule bills (POST-A-606). NULL: none chosen yet, and no draft is made.';
