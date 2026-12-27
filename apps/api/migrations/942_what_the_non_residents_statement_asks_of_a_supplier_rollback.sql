-- Rollback of 942: the three facts the non-residents' statement asks are no longer kept on the supplier.
BEGIN;

ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_tds_statement_status_check;
ALTER TABLE public.vendors
  DROP COLUMN IF EXISTS tds_statement_status,
  DROP COLUMN IF EXISTS tds_opts_out_of_new_regime,
  DROP COLUMN IF EXISTS tds_grossed_up;

COMMIT;
