-- Rollback of migration 928. A row in one of the two new states becomes a failed one that says so, so nothing is lost and it can be read again. The API
-- must be rolled back before this.
BEGIN;
UPDATE public.bill_upload_items
   SET status = 'failed', error = 'This bill looked like one already entered. Read it again to make a draft.'
 WHERE status IN ('looks_entered', 'set_aside');
DROP INDEX IF EXISTS public.idx_bill_upload_items_unread;
ALTER TABLE public.bill_upload_items DROP COLUMN IF EXISTS resumed_at;
ALTER TABLE public.bill_upload_items DROP CONSTRAINT IF EXISTS bill_upload_items_status_check;
ALTER TABLE public.bill_upload_items ADD CONSTRAINT bill_upload_items_status_check
    CHECK (status IN ('waiting', 'reading', 'drafted', 'needs_vendor', 'failed'));
COMMIT;
