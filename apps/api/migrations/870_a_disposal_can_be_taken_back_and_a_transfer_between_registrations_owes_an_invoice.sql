-- Migration 870: a disposal keeps what the register stood at before it, and stock moved between two GST registrations is a supply the
-- books keep a record of until its tax invoice is raised (ledger POST-A-773 and POST-B-221).
--
-- WHY
--   (1) A disposal recorded by mistake could not be taken back. Its entry could be reversed from the ledger, which left the asset sold on the
--       register, and the register's own check told a CA to "un-dispose the asset" although nothing did. A sale also changes the register
--       (the depreciation charged to its day, the mark of the last month posted, the asset's note), so taking it back needs what stood before.
--   (2) A transfer between godowns under different registrations of one client is a supply without consideration (CGST Act s.25(4) and
--       Schedule I paragraph 2) and needs a tax invoice at a value Rule 28 gives several ways to reach. The product said so when the stock was
--       moved and then forgot it: nothing listed the transfers still owing an invoice, and nothing recorded which way its value was reached.
--
-- WHAT THIS DOES
--   (1) `fixed_assets.before_disposal`: the figures and the note as they stood before the sale, written with the sale and cleared when it is
--       taken back. It exists only beside a sale. A sale recorded before this migration has none.
--   (2) `stock_transfer_supplies`: one row for each transfer that is a supply, with both registrations, the quantity and its cost, and, once a
--       draft invoice is prepared, that invoice and the way its value was reached. A draft that is deleted leaves the transfer owing one again.
--
-- SECURITY
--   No signed-in session holds a privilege on the new table: the API uses its privileged client, naming the firm, after the route has asked
--   whether the caller may see the client. The policies are the second lock, and a trigger refuses a row that names another client's
--   movement, item, godown or invoice.
--
-- NO BACKFILL: transfers recorded before this migration are not listed. NO STORED ROW CHANGES. SAFE TO RE-RUN. Reversible: 870_..._rollback.sql.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.fixed_assets ADD COLUMN IF NOT EXISTS before_disposal jsonb;
ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_before_disposal_is_beside_a_sale;
ALTER TABLE public.fixed_assets ADD CONSTRAINT fixed_assets_before_disposal_is_beside_a_sale CHECK (
    before_disposal IS NULL OR (is_disposed AND jsonb_typeof(before_disposal) = 'object'));
COMMENT ON COLUMN public.fixed_assets.before_disposal IS
    'POST-A-773. The register''s figures and the note as they stood before the sale recorded on this row, for taking the sale back. NULL where there is no sale, or for one recorded before migration 870.';

CREATE TABLE IF NOT EXISTS public.stock_transfer_supplies (
  id                    UUID          PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id               UUID          NOT NULL REFERENCES public.firms(id)             ON DELETE CASCADE,
  client_id             UUID          NOT NULL REFERENCES public.clients(id)           ON DELETE CASCADE,
  -- The movement out of the source godown. One supply for each.
  movement_id           UUID          NOT NULL REFERENCES public.inventory_stock_ledger(id) ON DELETE CASCADE,
  service_catalogue_id  UUID          NOT NULL REFERENCES public.service_catalogue(id) ON DELETE CASCADE,
  from_godown_id        UUID          NOT NULL REFERENCES public.godowns(id)           ON DELETE CASCADE,
  to_godown_id          UUID          NOT NULL REFERENCES public.godowns(id)           ON DELETE CASCADE,
  -- The two registrations as they stood on the day, because a godown's can be corrected later.
  from_gstin            TEXT          NOT NULL,
  to_gstin              TEXT          NOT NULL,
  movement_date         DATE          NOT NULL,
  quantity              NUMERIC(10,3) NOT NULL,
  cost_paise            BIGINT        NOT NULL,
  sales_invoice_id      UUID          REFERENCES public.client_sales_invoices(id) ON DELETE SET NULL,
  value_basis           TEXT,
  stated_per_unit_paise BIGINT,
  created_by            UUID          REFERENCES public.users(id) ON DELETE SET NULL,
  created_at            TIMESTAMPTZ   NOT NULL DEFAULT now(),
  updated_at            TIMESTAMPTZ   NOT NULL DEFAULT now(),

  CONSTRAINT stock_transfer_supplies_one_a_movement UNIQUE (movement_id),
  CONSTRAINT stock_transfer_supplies_two_registrations CHECK (from_gstin <> to_gstin),
  CONSTRAINT stock_transfer_supplies_moves_something CHECK (quantity > 0 AND cost_paise >= 0),
  CONSTRAINT stock_transfer_supplies_an_invoice_says_its_basis CHECK (sales_invoice_id IS NULL OR value_basis IS NOT NULL),
  CONSTRAINT stock_transfer_supplies_basis_is_known CHECK (
    value_basis IS NULL OR value_basis IN ('declared', 'open_market', 'like_kind', 'ninety_percent', 'cost_110', 'residual')),
  CONSTRAINT stock_transfer_supplies_stated_is_positive CHECK (stated_per_unit_paise IS NULL OR stated_per_unit_paise > 0)
);

COMMENT ON TABLE public.stock_transfer_supplies IS
  'POST-B-221, migration 870. Stock moved between two GST registrations of one client, which is a supply (CGST Act s.25(4), Schedule I paragraph 2), '
  'its draft tax invoice and the limb of Rule 28 its value was reached by. Read and written by the API''s privileged client alone.';

CREATE INDEX IF NOT EXISTS idx_stock_transfer_supplies_client ON public.stock_transfer_supplies (firm_id, client_id, movement_date);
CREATE INDEX IF NOT EXISTS idx_stock_transfer_supplies_invoice ON public.stock_transfer_supplies (sales_invoice_id);
CREATE INDEX IF NOT EXISTS idx_stock_transfer_supplies_item ON public.stock_transfer_supplies (service_catalogue_id);
CREATE INDEX IF NOT EXISTS idx_stock_transfer_supplies_from ON public.stock_transfer_supplies (from_godown_id);
CREATE INDEX IF NOT EXISTS idx_stock_transfer_supplies_to ON public.stock_transfer_supplies (to_godown_id);

ALTER TABLE public.stock_transfer_supplies ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "stock_transfer_supplies_firm_isolation" ON public.stock_transfer_supplies;
CREATE POLICY "stock_transfer_supplies_firm_isolation" ON public.stock_transfer_supplies
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "stock_transfer_supplies_assignment_scope" ON public.stock_transfer_supplies;
CREATE POLICY "stock_transfer_supplies_assignment_scope" ON public.stock_transfer_supplies
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "stock_transfer_supplies_internal_partner_only" ON public.stock_transfer_supplies;
CREATE POLICY "stock_transfer_supplies_internal_partner_only" ON public.stock_transfer_supplies
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

-- A member made read-only on a client writes nothing in it (797), as on every table that asks the assignment scope.
DROP POLICY IF EXISTS "stock_transfer_supplies_ro_insert" ON public.stock_transfer_supplies;
CREATE POLICY "stock_transfer_supplies_ro_insert" ON public.stock_transfer_supplies
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "stock_transfer_supplies_ro_update" ON public.stock_transfer_supplies;
CREATE POLICY "stock_transfer_supplies_ro_update" ON public.stock_transfer_supplies
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "stock_transfer_supplies_ro_delete" ON public.stock_transfer_supplies;
CREATE POLICY "stock_transfer_supplies_ro_delete" ON public.stock_transfer_supplies
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.stock_transfer_supplies FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.stock_transfer_supplies TO service_role;

CREATE OR REPLACE FUNCTION public.stock_transfer_supply_is_one_clients()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_catalog
AS $fn$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.inventory_stock_ledger l
                    WHERE l.id = NEW.movement_id AND l.firm_id = NEW.firm_id AND l.client_id = NEW.client_id
                      AND l.service_catalogue_id = NEW.service_catalogue_id AND l.godown_id = NEW.from_godown_id) THEN
        RAISE EXCEPTION 'The stock movement is not this client''s, or is not this item leaving this godown.' USING ERRCODE = '23514';
    END IF;
    IF (SELECT count(*) FROM public.godowns g
         WHERE g.id IN (NEW.from_godown_id, NEW.to_godown_id) AND g.firm_id = NEW.firm_id AND g.client_id = NEW.client_id) <> 2 THEN
        RAISE EXCEPTION 'Both godowns must be this client''s, and two different ones.' USING ERRCODE = '23514';
    END IF;
    IF NEW.sales_invoice_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.client_sales_invoices i
         WHERE i.id = NEW.sales_invoice_id AND i.firm_id = NEW.firm_id AND i.client_id = NEW.client_id) THEN
        RAISE EXCEPTION 'The invoice is not this client''s.' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$fn$;

DROP TRIGGER IF EXISTS trg_stock_transfer_supply_is_one_clients ON public.stock_transfer_supplies;
CREATE TRIGGER trg_stock_transfer_supply_is_one_clients
    BEFORE INSERT OR UPDATE ON public.stock_transfer_supplies
    FOR EACH ROW EXECUTE FUNCTION public.stock_transfer_supply_is_one_clients();

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.stock_transfer_supplies');
    PERFORM public.guard_member_firm('public.stock_transfer_supplies');
END $$;

REVOKE ALL ON FUNCTION public.stock_transfer_supply_is_one_clients() FROM PUBLIC, anon, authenticated;

COMMIT;
