-- Rollback of migration 841: the GSTR-3B return's GSTIN may be blank again. Nothing is lost: the values stay, only the constraint
-- goes. The comment is put back to none.

BEGIN;

ALTER TABLE public.gstr3b_returns ALTER COLUMN gstin DROP NOT NULL;

COMMENT ON COLUMN public.gstr3b_returns.gstin IS NULL;

COMMIT;
