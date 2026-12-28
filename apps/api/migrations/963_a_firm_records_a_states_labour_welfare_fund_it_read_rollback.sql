-- Rollback of 963: the table goes, and with it only what a firm typed into it. Runs already computed keep their figures on the payslips.
BEGIN;
DROP TABLE IF EXISTS public.firm_lwf_amounts;
COMMIT;
