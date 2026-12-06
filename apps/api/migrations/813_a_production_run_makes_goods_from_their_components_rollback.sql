-- Rollback of migration 813. Refused while a production run exists, or while the stock ledger holds a movement of either kind
-- this migration added: the check below could not be put back over them, and dropping the runs would leave those movements with
-- no document behind them.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.production_vouchers') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.production_vouchers) THEN
        RAISE EXCEPTION 'rollback of migration 813 refused: production_vouchers holds runs';
    END IF;
    IF EXISTS (SELECT 1 FROM public.inventory_stock_ledger
                WHERE movement_type IN ('production_consumption', 'production_output', 'production_reversal')) THEN
        RAISE EXCEPTION 'rollback of migration 813 refused: the stock ledger holds production movements';
    END IF;
END $$;

DROP TABLE IF EXISTS public.production_voucher_costs;
DROP TABLE IF EXISTS public.production_voucher_components;
DROP TABLE IF EXISTS public.production_vouchers;
DROP FUNCTION IF EXISTS public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid);
DROP FUNCTION IF EXISTS public.production_items_are_the_clients_goods();

ALTER TABLE public.inventory_stock_ledger
  DROP CONSTRAINT IF EXISTS inventory_stock_ledger_movement_type_check;
ALTER TABLE public.inventory_stock_ledger
  ADD CONSTRAINT inventory_stock_ledger_movement_type_check
    CHECK (movement_type IN
      ('opening', 'purchase', 'sale', 'sale_reversal', 'purchase_reversal',
       'adjustment', 'sale_return', 'purchase_return', 'nrv_writedown',
       'transfer'));

COMMIT;
