-- Rollback of migration 852. Refused while any declaration is held: the payer must be able to produce each one for seven
-- years (rule 29C(6), rule 211(5)), and dropping the table would lose them.
BEGIN;
DO $$
BEGIN
    IF to_regclass('public.no_deduction_declarations') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.no_deduction_declarations) THEN
        RAISE EXCEPTION 'rollback refused: a no-deduction declaration is held, and the payer must keep it for seven years';
    END IF;
END $$;
DROP TABLE IF EXISTS public.no_deduction_declarations;
COMMIT;
