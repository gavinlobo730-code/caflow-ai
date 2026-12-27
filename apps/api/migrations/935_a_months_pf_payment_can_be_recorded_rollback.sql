-- Rollback of 935. IT FAILS WHILE AN EPF PAYMENT IS ON THE REGISTER, retracted ones included, and that is meant: the checks of 365 do not
-- allow such a row, and deleting the record that a client's provident fund was paid is not a rollback's to do. Decide what becomes of
-- those rows first.

BEGIN;

ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittance_epf_is_a_payment;

ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittance_state_belongs_to_pt;
ALTER TABLE public.statutory_remittances ADD CONSTRAINT statutory_remittance_state_belongs_to_pt
  CHECK ((scheme = 'professional_tax' AND state IS NOT NULL) OR (scheme = 'esic' AND state IS NULL));

ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittances_scheme_check;
ALTER TABLE public.statutory_remittances ADD CONSTRAINT statutory_remittances_scheme_check
  CHECK (scheme IN ('esic', 'professional_tax'));

COMMENT ON COLUMN public.statutory_remittances.scheme IS NULL;

COMMIT;
