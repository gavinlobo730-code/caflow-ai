-- Rollback of migration 872. WHAT IS LOST: every receipt voucher and refund voucher issued, with its number and particulars. They are statutory
-- documents a customer may hold, so export the table first. The API must be rolled back before this: it reads the table for GSTR-1 Table 13.
BEGIN;
DROP TABLE IF EXISTS public.advance_vouchers;
DROP FUNCTION IF EXISTS public.advance_voucher_is_one_clients();
COMMIT;
