-- POST-A-600: FORM GSTR-9C Table 17, "Late fee payable and paid", inserted by Notification 13/2025-Central Tax (17-09-2025; the
-- text is stored at docs/compliance/sources/gst-notifications/13-2025-central-tax.txt). Its instruction says the fee "will be
-- payable as per section 47(2)". The PAYABLE column is worked out by the API on every read, from the annual-return fee in
-- domain/gst/late_filing.py, so it is never stored and cannot go stale. Two facts that figure needs and nothing records, and the
-- fee the client PAID, are the CA's to state, so five nullable columns go on the year's reconciliation:
--
--   gstr9c_required           whether a GSTR-9C is due for this registration and year. NULL is "not stated", never "no": whether
--                             one is due turns on a turnover threshold the product does not decide.
--   gstr9c_furnished_on       the day the GSTR-9C was furnished. Circular 246/03/2025-GST para 3.3: where a 9C is due and came
--                             after the GSTR-9, the s.47(2) fee runs to the 9C's date.
--   late_fee_paid_*_paise     Table 17's "Paid" column, one per row of the form (Integrated, Central, State or UT tax). NULL is
--                             "not recorded", never a nil payment.
--
-- One transaction, as every migration is. The table already carries its row security, assignment scope and audit trigger
-- (migration 423 and those after it); new columns inherit them.

ALTER TABLE public.gstr9c_reconciliations
    ADD COLUMN IF NOT EXISTS gstr9c_required boolean,
    ADD COLUMN IF NOT EXISTS gstr9c_furnished_on date,
    ADD COLUMN IF NOT EXISTS late_fee_paid_igst_paise bigint,
    ADD COLUMN IF NOT EXISTS late_fee_paid_cgst_paise bigint,
    ADD COLUMN IF NOT EXISTS late_fee_paid_sgst_paise bigint;

ALTER TABLE public.gstr9c_reconciliations DROP CONSTRAINT IF EXISTS gstr9c_reconciliations_late_fee_paid_igst_check;
ALTER TABLE public.gstr9c_reconciliations
    ADD CONSTRAINT gstr9c_reconciliations_late_fee_paid_igst_check
    CHECK (late_fee_paid_igst_paise IS NULL OR late_fee_paid_igst_paise >= 0);
ALTER TABLE public.gstr9c_reconciliations DROP CONSTRAINT IF EXISTS gstr9c_reconciliations_late_fee_paid_cgst_check;
ALTER TABLE public.gstr9c_reconciliations
    ADD CONSTRAINT gstr9c_reconciliations_late_fee_paid_cgst_check
    CHECK (late_fee_paid_cgst_paise IS NULL OR late_fee_paid_cgst_paise >= 0);
ALTER TABLE public.gstr9c_reconciliations DROP CONSTRAINT IF EXISTS gstr9c_reconciliations_late_fee_paid_sgst_check;
ALTER TABLE public.gstr9c_reconciliations
    ADD CONSTRAINT gstr9c_reconciliations_late_fee_paid_sgst_check
    CHECK (late_fee_paid_sgst_paise IS NULL OR late_fee_paid_sgst_paise >= 0);
-- A GSTR-9C cannot be furnished before the year it reconciles has ended.
ALTER TABLE public.gstr9c_reconciliations DROP CONSTRAINT IF EXISTS gstr9c_reconciliations_furnished_after_year_check;
ALTER TABLE public.gstr9c_reconciliations
    ADD CONSTRAINT gstr9c_reconciliations_furnished_after_year_check
    CHECK (gstr9c_furnished_on IS NULL
           OR gstr9c_furnished_on > make_date(substring(financial_year from 1 for 4)::int + 1, 3, 31));

COMMENT ON COLUMN public.gstr9c_reconciliations.gstr9c_required IS
    'POST-A-600: whether a GSTR-9C is due for this registration and year, as the CA states it. NULL is not stated.';
COMMENT ON COLUMN public.gstr9c_reconciliations.gstr9c_furnished_on IS
    'POST-A-600: the day the GSTR-9C was furnished. Where one is due and came after the GSTR-9, the s.47(2) fee runs to it (Circular 246/03/2025-GST para 3.3).';
COMMENT ON COLUMN public.gstr9c_reconciliations.late_fee_paid_igst_paise IS
    'POST-A-600: GSTR-9C Table 17A, late fee paid, integrated tax, in paise. NULL is not recorded.';
COMMENT ON COLUMN public.gstr9c_reconciliations.late_fee_paid_cgst_paise IS
    'POST-A-600: GSTR-9C Table 17B, late fee paid, central tax, in paise. NULL is not recorded.';
COMMENT ON COLUMN public.gstr9c_reconciliations.late_fee_paid_sgst_paise IS
    'POST-A-600: GSTR-9C Table 17C, late fee paid, State or UT tax, in paise. NULL is not recorded.';
