-- Rollback of migration 874. It refuses while the facts it would lose are recorded: export them first. SAFE TO RE-RUN.
BEGIN;
DO $$
DECLARE
    held BOOLEAN := FALSE;
BEGIN
    IF to_regclass('public.vendor_tds_carried_in') IS NOT NULL THEN
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM public.vendor_tds_carried_in)' INTO held;
        IF held THEN
            RAISE EXCEPTION 'Migration 874 rollback: vendor_tds_carried_in holds rows. Export them first.';
        END IF;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'vendors' AND column_name = 'tds_payment_kind') THEN
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM public.vendors WHERE tds_payment_kind IS NOT NULL) '
                'OR EXISTS (SELECT 1 FROM public.tds_deductions WHERE payment_kind IS NOT NULL)' INTO held;
        IF held THEN
            RAISE EXCEPTION 'Migration 874 rollback: what some payments are has been recorded. Export vendors(id, tds_payment_kind) and tds_deductions(id, payment_kind) first.';
        END IF;
    END IF;
END $$;
DROP TABLE IF EXISTS public.vendor_tds_carried_in;
ALTER TABLE public.tds_deductions DROP CONSTRAINT IF EXISTS tds_deductions_payment_kind_check;
ALTER TABLE public.tds_deductions DROP COLUMN IF EXISTS payment_kind;
ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_tds_payment_kind_check;
ALTER TABLE public.vendors DROP COLUMN IF EXISTS tds_payment_kind;
COMMIT;
