-- Rolls back migration 991. Refuses while a weight or a volume is recorded, or a client or a bill is shared by one.
BEGIN;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public.clients WHERE landed_cost_basis IN ('weight', 'volume')) OR EXISTS (SELECT 1 FROM public.purchase_bills WHERE landed_cost_basis IN ('weight', 'volume')) THEN
    RAISE EXCEPTION 'migration 991 is not rolled back: charges are shared by weight or by volume';
  END IF;
  IF EXISTS (SELECT 1 FROM public.item_freight_measures) THEN
    RAISE EXCEPTION 'migration 991 is not rolled back: an item''s weight or volume is recorded';
  END IF;
EXCEPTION WHEN undefined_table THEN NULL;
END $$;
DROP TABLE IF EXISTS public.item_freight_measures;
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_landed_cost_basis_check;
ALTER TABLE public.clients ADD CONSTRAINT clients_landed_cost_basis_check
  CHECK (landed_cost_basis IS NULL OR landed_cost_basis = ANY (ARRAY['value'::text, 'quantity'::text]));
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_landed_cost_basis_check;
ALTER TABLE public.purchase_bills ADD CONSTRAINT purchase_bills_landed_cost_basis_check
  CHECK (landed_cost_basis IS NULL OR landed_cost_basis = ANY (ARRAY['value'::text, 'quantity'::text]));
COMMIT;
