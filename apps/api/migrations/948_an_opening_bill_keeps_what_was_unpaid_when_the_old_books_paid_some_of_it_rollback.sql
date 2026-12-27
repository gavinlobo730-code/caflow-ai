-- Rollback of migration 948. It refuses while a carried-over bill has been moved by the old books' vouchers: what it was on the opening day would be lost.
-- Undo those vouchers in the Migration Center first, which puts each bill back.
BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.client_sales_invoices WHERE opening_day_paise IS NOT NULL)
       OR EXISTS (SELECT 1 FROM public.purchase_bills WHERE opening_day_paise IS NOT NULL) THEN
        RAISE EXCEPTION 'Carried-over bills have been brought up to the old vouchers. Undo those imports before taking this migration back.';
    END IF;
END $$;

DROP FUNCTION IF EXISTS public.carried_over_moved(uuid, uuid);
ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_opening_day_check;
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_opening_day_check;
ALTER TABLE public.client_sales_invoices DROP COLUMN IF EXISTS opening_day_paise;
ALTER TABLE public.purchase_bills DROP COLUMN IF EXISTS opening_day_paise;

COMMIT;
