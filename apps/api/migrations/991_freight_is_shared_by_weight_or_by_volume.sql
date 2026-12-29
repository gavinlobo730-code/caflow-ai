-- 991_freight_is_shared_by_weight_or_by_volume.sql
--
-- WHAT IS WRONG
--     Freight, insurance and customs duty could be shared over the goods of a bill by value or by quantity only (migration 396). For freight the fair share is the weight or
--     the room each item takes, and nothing held either, so a lorry of steel and foam cushions charged the cushions for the steel.
--
-- WHAT THIS DOES
--   1. `item_freight_measures`: what one unit of an item weighs, in kilograms, and takes up, in cubic metres. One row an item, typed once and used on every bill after. A
--      table of its own and not two columns on the catalogue: most items never need them.
--   2. The basis recorded on a client and on one bill may also be 'weight' or 'volume'.
--
-- No cost already posted changes. Written and read by the API alone, after it has asked who is calling.

BEGIN;

CREATE TABLE IF NOT EXISTS public.item_freight_measures (
  id                   UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id              UUID          NOT NULL REFERENCES public.firms(id)             ON DELETE CASCADE,
  client_id            UUID          NOT NULL REFERENCES public.clients(id)           ON DELETE CASCADE,
  service_catalogue_id UUID          NOT NULL REFERENCES public.service_catalogue(id) ON DELETE CASCADE,
  weight_kg            NUMERIC(14,6),
  volume_cbm           NUMERIC(14,6),
  updated_by           UUID          REFERENCES public.users(id) ON DELETE SET NULL,
  created_at           TIMESTAMPTZ   NOT NULL DEFAULT now(),
  updated_at           TIMESTAMPTZ   NOT NULL DEFAULT now(),

  CONSTRAINT item_freight_measures_one_an_item UNIQUE (service_catalogue_id),
  CONSTRAINT item_freight_measures_more_than_nothing CHECK ((weight_kg IS NULL OR weight_kg > 0) AND (volume_cbm IS NULL OR volume_cbm > 0))
);
CREATE INDEX IF NOT EXISTS idx_item_freight_measures_firm ON public.item_freight_measures (firm_id);
CREATE INDEX IF NOT EXISTS idx_item_freight_measures_client ON public.item_freight_measures (client_id);

ALTER TABLE public.item_freight_measures ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "item_freight_measures_firm_isolation" ON public.item_freight_measures;
CREATE POLICY "item_freight_measures_firm_isolation" ON public.item_freight_measures
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "item_freight_measures_assignment_scope" ON public.item_freight_measures;
CREATE POLICY "item_freight_measures_assignment_scope" ON public.item_freight_measures
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "item_freight_measures_internal_partner_only" ON public.item_freight_measures;
CREATE POLICY "item_freight_measures_internal_partner_only" ON public.item_freight_measures
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "item_freight_measures_ro_insert" ON public.item_freight_measures;
CREATE POLICY "item_freight_measures_ro_insert" ON public.item_freight_measures
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "item_freight_measures_ro_update" ON public.item_freight_measures;
CREATE POLICY "item_freight_measures_ro_update" ON public.item_freight_measures
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "item_freight_measures_ro_delete" ON public.item_freight_measures;
CREATE POLICY "item_freight_measures_ro_delete" ON public.item_freight_measures
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.item_freight_measures FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.item_freight_measures TO service_role;

ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_landed_cost_basis_check;
ALTER TABLE public.clients ADD CONSTRAINT clients_landed_cost_basis_check
  CHECK (landed_cost_basis IS NULL OR landed_cost_basis = ANY (ARRAY['value'::text, 'quantity'::text, 'weight'::text, 'volume'::text]));
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_landed_cost_basis_check;
ALTER TABLE public.purchase_bills ADD CONSTRAINT purchase_bills_landed_cost_basis_check
  CHECK (landed_cost_basis IS NULL OR landed_cost_basis = ANY (ARRAY['value'::text, 'quantity'::text, 'weight'::text, 'volume'::text]));

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.item_freight_measures');
    PERFORM public.guard_member_firm('public.item_freight_measures');
END $$;

COMMIT;
