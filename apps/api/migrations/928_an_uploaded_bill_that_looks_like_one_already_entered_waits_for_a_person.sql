-- Migration 928: an uploaded bill that looks like one already entered waits for a person instead of becoming a second draft (POST-B-083).
--
-- WHAT WAS MISSING
--   A file of a batch upload that was a second copy of a bill became a draft, and the warning was shown after it. Nothing posts by itself, but a second
--   draft is a second thing to find and delete, and one received by mistake claims the same credit twice.
--   And a batch whose reading stopped with the server waited for somebody to press Read again.
--
-- WHAT THIS DOES
--   Two more words for a row of the queue. `looks_entered`: the reading found another bill of the same supplier with the same number, or the same total
--   within seven days, so no draft is made until a person says it is a different bill. `set_aside`: a person said it is the same bill, so none is made; the
--   file and its reading are kept, and it can be taken up again. The list is a superset of migration 831's.
--   `resumed_at`: when the server itself took up a file a restart had dropped. It does so ONCE for a file, so one that stops the server is not read for ever;
--   after that a person presses Read again. The partial index holds only the files still waiting, which is what the server asks for every few minutes.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.bill_upload_items DROP CONSTRAINT IF EXISTS bill_upload_items_status_check;
ALTER TABLE public.bill_upload_items ADD CONSTRAINT bill_upload_items_status_check
    CHECK (status IN ('waiting', 'reading', 'drafted', 'needs_vendor', 'failed', 'looks_entered', 'set_aside'));

ALTER TABLE public.bill_upload_items ADD COLUMN IF NOT EXISTS resumed_at timestamptz;
COMMENT ON COLUMN public.bill_upload_items.resumed_at IS
    'When the server took up this file by itself after a restart had stopped its reading; once for a file (migration 928).';
CREATE INDEX IF NOT EXISTS idx_bill_upload_items_unread ON public.bill_upload_items (updated_at) WHERE status IN ('waiting', 'reading');

COMMIT;
