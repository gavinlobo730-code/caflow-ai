-- Rollback of migration 870. WHAT IS LOST: which transfers between registrations still owe a tax invoice, the Rule 28 basis recorded for the
-- ones that have one (the invoices themselves stay), and the figures kept for taking a sale back. The API must be rolled back first: it reads both.
BEGIN;
DROP TABLE IF EXISTS public.stock_transfer_supplies;
DROP FUNCTION IF EXISTS public.stock_transfer_supply_is_one_clients();
ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_before_disposal_is_beside_a_sale;
ALTER TABLE public.fixed_assets DROP COLUMN IF EXISTS before_disposal;
COMMIT;
