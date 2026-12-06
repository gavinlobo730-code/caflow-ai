-- Rollback of migration 809: the twelve format rules go back to binding new rows only (NOT VALID), as migration 316 left them.
-- No row is changed.
ALTER TABLE public.customers DROP CONSTRAINT IF EXISTS customers_gstin_format;
ALTER TABLE public.customers ADD CONSTRAINT customers_gstin_format CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$') NOT VALID;
ALTER TABLE public.customers DROP CONSTRAINT IF EXISTS customers_pan_format;
ALTER TABLE public.customers ADD CONSTRAINT customers_pan_format CHECK (pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$') NOT VALID;
ALTER TABLE public.fee_invoices DROP CONSTRAINT IF EXISTS fee_invoices_invoice_no_length;
ALTER TABLE public.fee_invoices ADD CONSTRAINT fee_invoices_invoice_no_length CHECK (invoice_no IS NULL OR length(invoice_no) <= 16) NOT VALID;
ALTER TABLE public.firms DROP CONSTRAINT IF EXISTS firms_gstin_format;
ALTER TABLE public.firms ADD CONSTRAINT firms_gstin_format CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$') NOT VALID;
ALTER TABLE public.firms DROP CONSTRAINT IF EXISTS firms_pan_format;
ALTER TABLE public.firms ADD CONSTRAINT firms_pan_format CHECK (pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$') NOT VALID;
ALTER TABLE public.firms DROP CONSTRAINT IF EXISTS firms_pincode_format;
ALTER TABLE public.firms ADD CONSTRAINT firms_pincode_format CHECK (pincode IS NULL OR pincode ~ '^[1-9][0-9]{5}$') NOT VALID;
ALTER TABLE public.gstr1_returns DROP CONSTRAINT IF EXISTS gstr1_returns_gstin_format;
ALTER TABLE public.gstr1_returns ADD CONSTRAINT gstr1_returns_gstin_format CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$') NOT VALID;
ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_pan_format;
ALTER TABLE public.payroll_employees ADD CONSTRAINT payroll_employees_pan_format CHECK (pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$') NOT VALID;
ALTER TABLE public.tds_certificates DROP CONSTRAINT IF EXISTS tds_certificates_pan_format;
ALTER TABLE public.tds_certificates ADD CONSTRAINT tds_certificates_pan_format CHECK (deductee_pan IS NULL OR deductee_pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$' OR deductee_pan IN ('PANNOTAVBL', 'PANAPPLIED')) NOT VALID;
ALTER TABLE public.tds_challans DROP CONSTRAINT IF EXISTS tds_challans_bsr_code_format;
ALTER TABLE public.tds_challans ADD CONSTRAINT tds_challans_bsr_code_format CHECK (bsr_code IS NULL OR bsr_code ~ '^[0-9]{7}$') NOT VALID;
ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_gstin_format;
ALTER TABLE public.vendors ADD CONSTRAINT vendors_gstin_format CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$') NOT VALID;
ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_pan_format;
ALTER TABLE public.vendors ADD CONSTRAINT vendors_pan_format CHECK (pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$') NOT VALID;
