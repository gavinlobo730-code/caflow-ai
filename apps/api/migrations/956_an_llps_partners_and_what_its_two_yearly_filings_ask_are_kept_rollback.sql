-- Rollback of 956. Loses the partners and the answers recorded since.
BEGIN;
ALTER TABLE public.client_statutory_identity DROP COLUMN IF EXISTS llpin;
DROP TABLE IF EXISTS public.llp_form_papers;
DROP TABLE IF EXISTS public.llp_partners;
COMMIT;
