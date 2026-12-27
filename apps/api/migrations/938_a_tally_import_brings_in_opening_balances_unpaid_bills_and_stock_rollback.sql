-- Rollback of 938. It refuses while an item of one of the three kinds is on record, because the old list would not hold it: discard those jobs first.

BEGIN;

ALTER TABLE public.tally_migration_items DROP CONSTRAINT IF EXISTS tally_migration_items_item_type_check;
ALTER TABLE public.tally_migration_items ADD CONSTRAINT tally_migration_items_item_type_check CHECK (item_type = ANY (ARRAY[
    'ledger', 'journal', 'customer', 'vendor', 'opening_balance', 'master']::text[]));

COMMIT;
