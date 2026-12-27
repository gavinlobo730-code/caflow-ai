-- Migration 938: a Tally import may hold three more kinds of item (POST-C-153, POST-C-157).
--
-- An item says what the export held, and the list of kinds was the one of the first importer: a ledger, a journal, a customer, a vendor, an opening
-- balance and a master. Added: what a customer or supplier owed or was owed when the books began ("party_balance"), each unpaid bill that makes it up
-- ("unpaid_bill"), and a stock item with its opening quantity and value ("stock_item").
--
-- Only the list grows. No row changes and nothing is refused that was taken before.

BEGIN;

ALTER TABLE public.tally_migration_items DROP CONSTRAINT IF EXISTS tally_migration_items_item_type_check;
ALTER TABLE public.tally_migration_items ADD CONSTRAINT tally_migration_items_item_type_check CHECK (item_type = ANY (ARRAY[
    'ledger', 'journal', 'customer', 'vendor', 'opening_balance', 'master', 'party_balance', 'unpaid_bill', 'stock_item']::text[]));

COMMIT;
