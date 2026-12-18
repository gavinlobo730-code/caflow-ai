-- Rollback for 854.
--
-- Dropping the column loses which suppliers the CA recorded as a bank, an insurer or another of the institutions section
-- 194A(3)(iii) and s.393(4) Table Sl. No. 7(a) name, a fact nothing else holds. So it is refused while any supplier carries one;
-- export vendors(id, interest_payee_institution) WHERE interest_payee_institution IS NOT NULL and clear the column first.
-- Section 194A then applies to those suppliers as each is marked, which over-withholds rather than under-withholds.

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'vendors' AND column_name = 'interest_payee_institution')
     AND EXISTS (SELECT 1 FROM public.vendors WHERE interest_payee_institution IS NOT NULL) THEN
    RAISE EXCEPTION 'A supplier''s institution is held: export and clear vendors.interest_payee_institution before rolling back 854.';
  END IF;
END
$$;

ALTER TABLE public.vendors
  DROP CONSTRAINT IF EXISTS vendors_interest_payee_institution_check;

ALTER TABLE public.vendors
  DROP COLUMN IF EXISTS interest_payee_institution;
