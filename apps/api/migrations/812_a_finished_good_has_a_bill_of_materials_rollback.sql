-- Rollback of migration 812. Refused while a recipe exists: dropping the tables would lose what each finished good is made of.
-- The three comments go back to what migrations 394, 398 and 408 wrote.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.bills_of_materials') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.bills_of_materials) THEN
        RAISE EXCEPTION 'rollback of migration 812 refused: bills_of_materials holds recipes';
    END IF;
END $$;

DROP TABLE IF EXISTS public.bill_of_materials_components;
DROP TABLE IF EXISTS public.bills_of_materials;
DROP FUNCTION IF EXISTS public.save_bill_of_materials(uuid, uuid, uuid, uuid, text, numeric, text, jsonb, uuid);
DROP FUNCTION IF EXISTS public.bill_of_materials_items_are_the_clients_goods();

COMMENT ON COLUMN public.clients.inventory_costing_method IS
  'AS-2 paragraph 14''s cost formula for this client''s inventories: '
  '''moving_average'' or ''fifo''. AS-2 paragraph 16 requires the SAME formula '
  'for all inventories of a similar nature and use, which is why it lives here '
  'and not on a receipt. NULL means nobody has chosen — and the engine answers '
  'weighted average for a NULL because that is how these books were ACTUALLY '
  'kept, it being the only formula the product had. No default and no '
  'backfill: a default would make the choice look made.';

COMMENT ON COLUMN public.inventory_stock_ledger.batch_id IS
  'Which lot moved. Nullable and not backfilled, for the same reason as '
  'godown_id. A batch is a TRACEABILITY and EXPIRY device and NOT a cost '
  'formula: AS-2 paragraph 13''s specific identification is a third formula '
  'beside the two migration 394 made a client policy, and costing an issue at '
  'its own batch''s cost would give a client a closing stock figure their own '
  'accounting policy note does not describe.';

COMMENT ON FUNCTION public.stock_ageing_as_at(uuid, uuid, date, uuid) IS
    'Stock ageing as at a date: the units ON HAND bucketed by how long they '
    'have been held, first-in-first-out, with the item''s own carrying amount '
    'split across the bands in proportion to quantity (largest remainder, so '
    'it foots). FIFO whatever the client''s AS-2 paragraph 14 cost formula is — '
    'this is a physical question about the godown, not a cost assignment, and '
    'nothing here reads inventory_costing_method. The bands are a reporting '
    'convention: Schedule III prescribes ageing for trade receivables and '
    'payables only. One row per item, per CLAUDE.md''s reporting rule. '
    'domain/reporting/stock_ageing.py is the identical rule for mock mode and '
    'the two are pinned by tests/test_stock_ageing_parity_pg.py. Migration 408.';

COMMIT;
