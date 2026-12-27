-- 934: the register of no-deduction declarations takes a transporter's declaration (POST-A-940).
--
-- Section 194C(6) of the Income-tax Act 1961, and section 393(4), Table Sl. No. 8, of the Income-tax Act 2025: no tax is deducted from what is paid to a
-- contractor for plying, hiring or leasing goods carriages who owns ten or fewer of them and says so in a declaration with the PAN. The payment still goes on the
-- quarter's statement (Rule 31A(4)(vi)), so the payer has to know which suppliers gave one. No form and no number is prescribed for it.
--
-- One more word in the `form` check, and a check that such a row carries no identification number, which belongs to Form 15G, 15H and No. 121. No row changes.

BEGIN;

ALTER TABLE public.no_deduction_declarations DROP CONSTRAINT IF EXISTS no_deduction_declarations_form_check;
ALTER TABLE public.no_deduction_declarations
    ADD CONSTRAINT no_deduction_declarations_form_check CHECK (form IN ('15G', '15H', '121', 'TRANSPORTER'));

ALTER TABLE public.no_deduction_declarations DROP CONSTRAINT IF EXISTS no_deduction_declarations_transporter_check;
ALTER TABLE public.no_deduction_declarations
    ADD CONSTRAINT no_deduction_declarations_transporter_check CHECK (form <> 'TRANSPORTER' OR identification_number IS NULL);

COMMIT;
