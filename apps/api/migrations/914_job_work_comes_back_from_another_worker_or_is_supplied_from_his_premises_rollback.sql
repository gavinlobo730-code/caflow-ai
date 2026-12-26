-- Rollback of migration 914. A lot recorded as back from another worker or supplied from the premises becomes an ordinary lot again:
-- its quantity still leaves the balance, and which table it belongs in is lost.
BEGIN;
ALTER TABLE public.delivery_challan_returns
  DROP CONSTRAINT IF EXISTS delivery_challan_returns_names_the_supply_invoice,
  DROP CONSTRAINT IF EXISTS delivery_challan_returns_names_the_other_worker,
  DROP CONSTRAINT IF EXISTS delivery_challan_returns_other_worker_state,
  DROP CONSTRAINT IF EXISTS delivery_challan_returns_other_worker_gstin,
  DROP CONSTRAINT IF EXISTS delivery_challan_returns_lot_kind;
ALTER TABLE public.delivery_challan_returns
  DROP COLUMN IF EXISTS lot_kind, DROP COLUMN IF EXISTS other_worker_name, DROP COLUMN IF EXISTS other_worker_gstin,
  DROP COLUMN IF EXISTS other_worker_state_code, DROP COLUMN IF EXISTS supply_invoice_no, DROP COLUMN IF EXISTS supply_invoice_date;
COMMIT;
