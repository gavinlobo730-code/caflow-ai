-- Rollback of 934. Refused while a transporter's declaration is on the register: the old check would reject the row, and deleting it is not this file's to do.
BEGIN;

ALTER TABLE public.no_deduction_declarations DROP CONSTRAINT IF EXISTS no_deduction_declarations_transporter_check;
ALTER TABLE public.no_deduction_declarations DROP CONSTRAINT IF EXISTS no_deduction_declarations_form_check;
ALTER TABLE public.no_deduction_declarations
    ADD CONSTRAINT no_deduction_declarations_form_check CHECK (form IN ('15G', '15H', '121'));

COMMIT;
