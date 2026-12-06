-- Migration 816: a catalogue item can be a capital good, bought to keep and never stocked (POST-A-662).
--
-- WHY
--   Every line of a purchase bill names a catalogue item (models/invoices.py, PurchaseBillLineIn.require_service_catalogue_id),
--   and an item of kind 'good' is stock: receiving the bill puts it into the stock ledger at its cost
--   (domain/inventory_service.apply_purchase_to_inventory). So a machine bought on its supplier's tax invoice could be entered
--   only as stock, where it would be valued in closing stock and offered on sales invoices, or as a 'service', which it is not.
--   Found by the nightly robot CA (POST-A-648) buying a manufacturer's cutting machine on 6 October 2025: a CA enters that
--   invoice as a purchase and capitalises it, and the product had no item to put on the line.
--
-- WHAT THIS DOES
--   `service_catalogue.kind` takes a third value, 'capital_good'. Every stock path asks `kind = 'good'` (receiving, sales,
--   production, counts, ageing, the stock register), so a capital good is never stocked without any of them changing; for GST
--   it is goods, as its HSN code says. The bill posts to purchases as a bill does, and the asset is then capitalised from the
--   bill (the fixed asset door's 'from_bill'), which moves that cost from purchases into the asset.
--
-- Nothing existing changes: no row is 'capital_good' until somebody creates one.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.service_catalogue DROP CONSTRAINT IF EXISTS service_catalogue_kind_check;
ALTER TABLE public.service_catalogue
    ADD CONSTRAINT service_catalogue_kind_check CHECK (kind IN ('good', 'service', 'capital_good'));

COMMENT ON COLUMN public.service_catalogue.kind IS
    'good (stock), service, or capital_good (a good bought to keep: never stocked, capitalised from its bill; migration 816).';

COMMIT;
