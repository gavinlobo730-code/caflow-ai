-- Migration 809: twelve format rules that bound only new rows now bind every row (POST-B-312).
--
-- WHAT THEY ARE
--   Migration 112 declared format CHECKs (a PAN, a GSTIN, a PIN code, a BSR code, an invoice number's length) and migration 316 put
--   twelve of them on production NOT VALID: Postgres then refuses a new or changed row that breaks one, but never looked at the rows
--   already there. 316 left them unvalidated on purpose, so that production matched what the migrations declared rather than
--   exceeding it, and recorded zero violating rows on 3-9-2026.
--
-- WHY NOW
--   The owner allowed read-only checks on production on 5-12-2026. On 6-12-2026 (IST) every one of the twelve was counted against
--   production's rows and none has a violating row; the one firm with a GSTIN (migration 399 had left a malformed one alone) holds
--   a GSTIN whose check digit the product's own validator accepts. So the rules can bind every row, on both sides at once: this
--   migration runs on production and on every database built from the migrations, so neither side reads as drift.
--
-- HOW
--   Each rule is counted first; a violating row refuses the whole migration with the table, the rule and the count, and nothing
--   changes (the migration is one transaction). Then each is dropped and added again WITHOUT `NOT VALID`, which scans every row.
--   They are spelled one by one, not in a loop, so the guard that compares the migrations with production
--   (`tests/test_guards_match_production_pg.py`) reads each name as on its way. The expressions are 316's, unchanged.

SELECT set_config('lock_timeout', '15s', true);

DO $$
DECLARE
  spec record;
  v_bad bigint;
BEGIN
  FOR spec IN SELECT * FROM (VALUES
    ('customers', 'customers_gstin_format', $q$gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'$q$),
    ('customers', 'customers_pan_format', $q$pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'$q$),
    ('fee_invoices', 'fee_invoices_invoice_no_length', $q$invoice_no IS NULL OR length(invoice_no) <= 16$q$),
    ('firms', 'firms_gstin_format', $q$gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'$q$),
    ('firms', 'firms_pan_format', $q$pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'$q$),
    ('firms', 'firms_pincode_format', $q$pincode IS NULL OR pincode ~ '^[1-9][0-9]{5}$'$q$),
    ('gstr1_returns', 'gstr1_returns_gstin_format', $q$gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'$q$),
    ('payroll_employees', 'payroll_employees_pan_format', $q$pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'$q$),
    ('tds_certificates', 'tds_certificates_pan_format', $q$deductee_pan IS NULL OR deductee_pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$' OR deductee_pan IN ('PANNOTAVBL', 'PANAPPLIED')$q$),
    ('tds_challans', 'tds_challans_bsr_code_format', $q$bsr_code IS NULL OR bsr_code ~ '^[0-9]{7}$'$q$),
    ('vendors', 'vendors_gstin_format', $q$gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'$q$),
    ('vendors', 'vendors_pan_format', $q$pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'$q$)
  ) AS v(tbl, con, expr)
  LOOP
    IF to_regclass('public.' || spec.tbl) IS NULL THEN CONTINUE; END IF;
    EXECUTE format('SELECT count(*) FROM public.%I WHERE NOT (%s)', spec.tbl, spec.expr) INTO v_bad;
    IF v_bad > 0 THEN
      RAISE EXCEPTION 'migration 809: %.% has % row(s) that break %; correct them before the rule can bind every row (POST-B-312)',
        'public', spec.tbl, v_bad, spec.con;
    END IF;
  END LOOP;
END $$;

ALTER TABLE public.customers DROP CONSTRAINT IF EXISTS customers_gstin_format;
ALTER TABLE public.customers ADD CONSTRAINT customers_gstin_format CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
ALTER TABLE public.customers DROP CONSTRAINT IF EXISTS customers_pan_format;
ALTER TABLE public.customers ADD CONSTRAINT customers_pan_format CHECK (pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$');
ALTER TABLE public.fee_invoices DROP CONSTRAINT IF EXISTS fee_invoices_invoice_no_length;
ALTER TABLE public.fee_invoices ADD CONSTRAINT fee_invoices_invoice_no_length CHECK (invoice_no IS NULL OR length(invoice_no) <= 16);
ALTER TABLE public.firms DROP CONSTRAINT IF EXISTS firms_gstin_format;
ALTER TABLE public.firms ADD CONSTRAINT firms_gstin_format CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
ALTER TABLE public.firms DROP CONSTRAINT IF EXISTS firms_pan_format;
ALTER TABLE public.firms ADD CONSTRAINT firms_pan_format CHECK (pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$');
ALTER TABLE public.firms DROP CONSTRAINT IF EXISTS firms_pincode_format;
ALTER TABLE public.firms ADD CONSTRAINT firms_pincode_format CHECK (pincode IS NULL OR pincode ~ '^[1-9][0-9]{5}$');
ALTER TABLE public.gstr1_returns DROP CONSTRAINT IF EXISTS gstr1_returns_gstin_format;
ALTER TABLE public.gstr1_returns ADD CONSTRAINT gstr1_returns_gstin_format CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_pan_format;
ALTER TABLE public.payroll_employees ADD CONSTRAINT payroll_employees_pan_format CHECK (pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$');
ALTER TABLE public.tds_certificates DROP CONSTRAINT IF EXISTS tds_certificates_pan_format;
ALTER TABLE public.tds_certificates ADD CONSTRAINT tds_certificates_pan_format CHECK (deductee_pan IS NULL OR deductee_pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$' OR deductee_pan IN ('PANNOTAVBL', 'PANAPPLIED'));
ALTER TABLE public.tds_challans DROP CONSTRAINT IF EXISTS tds_challans_bsr_code_format;
ALTER TABLE public.tds_challans ADD CONSTRAINT tds_challans_bsr_code_format CHECK (bsr_code IS NULL OR bsr_code ~ '^[0-9]{7}$');
ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_gstin_format;
ALTER TABLE public.vendors ADD CONSTRAINT vendors_gstin_format CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_pan_format;
ALTER TABLE public.vendors ADD CONSTRAINT vendors_pan_format CHECK (pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$');
