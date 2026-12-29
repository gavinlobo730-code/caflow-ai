-- 992_a_write_off_names_the_bills_its_goods_came_on.sql
--
-- WHAT IS WRONG
--     Goods lost, destroyed or given away give their input tax credit back (CGST Act s.17(5)(h)). The credit is a fact about the bills the goods came on, and no record tied a
--     loss to a bill: the amount was worked at the rate the item is sold at today and put under central and State tax unless somebody said otherwise.
--
-- WHAT THIS DOES
--     One row for each bill the units of a write-off came on: how many, and the credit given back under each head. It is what the next write-off reads so that one bill's units
--     are not given back twice, and what a person opens to see where a reversal on the return came from.
--
-- Nothing posted before changes. Written and read by the API alone, after it has asked who is calling.

BEGIN;

CREATE TABLE IF NOT EXISTS public.stock_write_off_credits (
  id                   UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id              UUID          NOT NULL REFERENCES public.firms(id)                  ON DELETE CASCADE,
  client_id            UUID          NOT NULL REFERENCES public.clients(id)                ON DELETE CASCADE,
  service_catalogue_id UUID          NOT NULL REFERENCES public.service_catalogue(id)      ON DELETE CASCADE,
  stock_ledger_id      UUID          NOT NULL REFERENCES public.inventory_stock_ledger(id) ON DELETE CASCADE,
  purchase_bill_id     UUID          NOT NULL REFERENCES public.purchase_bills(id)         ON DELETE CASCADE,
  quantity             NUMERIC(10,3) NOT NULL,
  cgst_paise           BIGINT        NOT NULL DEFAULT 0,
  sgst_paise           BIGINT        NOT NULL DEFAULT 0,
  igst_paise           BIGINT        NOT NULL DEFAULT 0,
  cess_paise           BIGINT        NOT NULL DEFAULT 0,
  created_by           UUID          REFERENCES public.users(id) ON DELETE SET NULL,
  created_at           TIMESTAMPTZ   NOT NULL DEFAULT now(),

  CONSTRAINT stock_write_off_credits_one_a_bill UNIQUE (stock_ledger_id, purchase_bill_id),
  CONSTRAINT stock_write_off_credits_units CHECK (quantity > 0),
  CONSTRAINT stock_write_off_credits_not_negative CHECK (cgst_paise >= 0 AND sgst_paise >= 0 AND igst_paise >= 0 AND cess_paise >= 0)
);
CREATE INDEX IF NOT EXISTS idx_stock_write_off_credits_firm ON public.stock_write_off_credits (firm_id);
CREATE INDEX IF NOT EXISTS idx_stock_write_off_credits_client ON public.stock_write_off_credits (client_id);
CREATE INDEX IF NOT EXISTS idx_stock_write_off_credits_item ON public.stock_write_off_credits (service_catalogue_id);
CREATE INDEX IF NOT EXISTS idx_stock_write_off_credits_bill ON public.stock_write_off_credits (purchase_bill_id);

ALTER TABLE public.stock_write_off_credits ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "stock_write_off_credits_firm_isolation" ON public.stock_write_off_credits;
CREATE POLICY "stock_write_off_credits_firm_isolation" ON public.stock_write_off_credits
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "stock_write_off_credits_assignment_scope" ON public.stock_write_off_credits;
CREATE POLICY "stock_write_off_credits_assignment_scope" ON public.stock_write_off_credits
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "stock_write_off_credits_internal_partner_only" ON public.stock_write_off_credits;
CREATE POLICY "stock_write_off_credits_internal_partner_only" ON public.stock_write_off_credits
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "stock_write_off_credits_ro_insert" ON public.stock_write_off_credits;
CREATE POLICY "stock_write_off_credits_ro_insert" ON public.stock_write_off_credits
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "stock_write_off_credits_ro_update" ON public.stock_write_off_credits;
CREATE POLICY "stock_write_off_credits_ro_update" ON public.stock_write_off_credits
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "stock_write_off_credits_ro_delete" ON public.stock_write_off_credits;
CREATE POLICY "stock_write_off_credits_ro_delete" ON public.stock_write_off_credits
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.stock_write_off_credits FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.stock_write_off_credits TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.stock_write_off_credits');
    PERFORM public.guard_member_firm('public.stock_write_off_credits');
END $$;

COMMIT;
