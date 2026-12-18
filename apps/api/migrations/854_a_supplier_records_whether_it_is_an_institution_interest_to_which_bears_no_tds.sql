-- Migration 854: a supplier records whether it is one of the institutions that interest paid to bears no TDS (POST-A-737).
--
-- WHAT THE LAW SAYS (read 18-12-2026 IST in the stored texts)
--   * 1961 Act s.194A(3)(iii): section 194A does not apply to interest "credited or paid to" (a) any banking company to which the
--     Banking Regulation Act, 1949 applies, or any co-operative society engaged in carrying on the business of banking (including
--     a co-operative land mortgage bank), (b) any financial corporation established by or under a Central, State or Provincial
--     Act, (c) the Life Insurance Corporation of India, (d) the Unit Trust of India, (e) any company or co-operative society
--     carrying on the business of insurance, or (f) an institution, association or body the Central Government notifies, no such
--     notification to be issued on or after 1 April 2020.
--   * 2025 Act s.393(4), Table Sl. No. 7(a), for interest other than interest on securities [s.393(1) Table Sl. No. 5(ii) and
--     5(iii)]: no deduction on interest credited or paid to (i) any banking company, (ii) any financial corporation established by
--     or under a Central, State or Provincial Act, (iii) the Life Insurance Corporation of India, (iv) the Unit Trust of India,
--     (v) any company or co-operative society carrying on the business of insurance, or (vi) an institution, association or body
--     notified before 1 April 2020. Section 402(5): "banking company" means a banking company to which the Banking Regulation
--     Act, 1949 applies. The row does not name a co-operative society carrying on banking, so whether interest paid to a
--     co-operative bank bears TDS from tax year 2026-27 is not settled by the Act's own words; the product says so and does not
--     choose.
--   Nothing recorded which payee is one of these, so the only way to withhold nothing was to mark the supplier as bearing no TDS
--   at all, which says nothing about why.
--
-- WHAT THIS DOES
--   One nullable column on vendors with the institutions the clauses name, and 'none' as the CA's statement that the payee is
--   none of them (a PATCH cannot set a column back to NULL, as migration 454 records for the interest limit). NULL means nobody
--   said and changes nothing. domain/tds/interest_payee.py is the authority on what each value means for each Act.

BEGIN;

ALTER TABLE public.vendors
  ADD COLUMN IF NOT EXISTS interest_payee_institution TEXT;

ALTER TABLE public.vendors
  DROP CONSTRAINT IF EXISTS vendors_interest_payee_institution_check;
ALTER TABLE public.vendors
  ADD CONSTRAINT vendors_interest_payee_institution_check
  CHECK (interest_payee_institution IS NULL OR interest_payee_institution IN (
    'none', 'banking_company', 'cooperative_bank', 'financial_corporation', 'lic', 'uti', 'insurer', 'notified_institution'))
  NOT VALID;
ALTER TABLE public.vendors
  VALIDATE CONSTRAINT vendors_interest_payee_institution_check;

COMMENT ON COLUMN public.vendors.interest_payee_institution IS
  'Whether this supplier is an institution interest paid to bears no TDS: 1961 Act s.194A(3)(iii)(a) to (f); 2025 Act s.393(4) '
  'Table Sl. No. 7(a)(i) to (vi). none = the CA says it is none of them; NULL = nobody said. A co-operative bank is named by the '
  '1961 Act and not by the 2025 Act row, so from tax year 2026-27 the product says the point is open. Migration 854; '
  'domain/tds/interest_payee.py is the authority.';

COMMIT;
