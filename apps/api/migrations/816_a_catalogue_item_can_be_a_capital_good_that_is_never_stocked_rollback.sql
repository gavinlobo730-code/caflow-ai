-- Rollback of migration 816. It refuses while any item is a capital good: put those items right first (they cannot be turned
-- into goods without putting a machine into stock, so archive them and enter the bills again), because a narrower check
-- cannot be added over rows it would refuse.

BEGIN;

ALTER TABLE public.service_catalogue DROP CONSTRAINT IF EXISTS service_catalogue_kind_check;
ALTER TABLE public.service_catalogue
    ADD CONSTRAINT service_catalogue_kind_check CHECK (kind IN ('good', 'service'));

COMMENT ON COLUMN public.service_catalogue.kind IS NULL;

COMMIT;
