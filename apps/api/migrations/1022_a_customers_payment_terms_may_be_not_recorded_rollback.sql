-- Rollback of migration 1022. A customer recorded with no payment terms since takes the thirty days the column used to give it, because the column takes no NULL again.
BEGIN;
UPDATE public.customers SET credit_days = 30 WHERE credit_days IS NULL;
ALTER TABLE public.customers ALTER COLUMN credit_days SET DEFAULT 30;
ALTER TABLE public.customers ALTER COLUMN credit_days SET NOT NULL;
COMMENT ON COLUMN public.customers.credit_days IS NULL;
COMMIT;
