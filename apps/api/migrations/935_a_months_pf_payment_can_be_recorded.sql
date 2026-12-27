-- 935: the register of statutory payments takes the monthly EPF payment (POST-A-267).
--
-- THE GAP
--
-- public.statutory_remittances (migration 365) holds the ESI and the professional tax a CA paid. EPF was left out because it had a
-- record of its own, public.epfo_ecr_filings (335). That record is of the RETURN: its type, its Return File ID, whether it was approved.
-- It holds no payment date and no amount, so nothing here could say that a month's provident fund was PAID, the calendar's EPF deposit
-- was closed by hand every month, and PF Payable could not be tied to the bank entry that cleared it.
--
-- WHAT THIS DOES
--
-- One more word in the scheme's list, 'epf', and the rule on the state says so (EPF is a central levy and carries none). The return keeps
-- its own table and its own sequence; a row here is the PAYMENT and nothing else. No row changes: the table held none of the kind.
--
-- The table stays the API's alone (549: a signed-in session reads and writes none of the payroll tables); no grant is touched here.
--
-- # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. A row records something a human did at EPFO's portal.

BEGIN;

ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittances_scheme_check;
ALTER TABLE public.statutory_remittances ADD CONSTRAINT statutory_remittances_scheme_check
  CHECK (scheme IN ('esic', 'professional_tax', 'epf'));

ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittance_state_belongs_to_pt;
ALTER TABLE public.statutory_remittances ADD CONSTRAINT statutory_remittance_state_belongs_to_pt
  CHECK ((scheme = 'professional_tax' AND state IS NOT NULL) OR (scheme IN ('esic', 'epf') AND state IS NULL));

-- The return of a month is recorded in public.epfo_ecr_filings and nowhere else: a row here that says only "submitted" would be a second,
-- weaker record of it.
ALTER TABLE public.statutory_remittances DROP CONSTRAINT IF EXISTS statutory_remittance_epf_is_a_payment;
ALTER TABLE public.statutory_remittances ADD CONSTRAINT statutory_remittance_epf_is_a_payment
  CHECK (scheme <> 'epf' OR status = 'paid');

COMMENT ON COLUMN public.statutory_remittances.scheme IS
  'esic, professional_tax or epf. An epf row is the month''s PAYMENT to EPFO (the challan with its TRRN), never its return, which is public.epfo_ecr_filings (migration 935).';

COMMIT;
