-- Rollback of 972. Every decision recorded is lost; no figure changes.
BEGIN;
DROP TABLE IF EXISTS public.gstr2b_variance_reviews;
COMMIT;
