-- Rollback of migration 932. Refused while any declaration carries the year's total: it was read off a form a person signed, and dropping the column would
-- lose it.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'no_deduction_declarations'
               AND column_name = 'aggregate_income_paise') THEN
        IF EXISTS (SELECT 1 FROM public.no_deduction_declarations WHERE aggregate_income_paise IS NOT NULL) THEN
            RAISE EXCEPTION 'rollback refused: a declaration carries the total its declarant stated for the year';
        END IF;
    END IF;
END $$;
ALTER TABLE public.no_deduction_declarations DROP CONSTRAINT IF EXISTS no_deduction_declarations_aggregate_check;
ALTER TABLE public.no_deduction_declarations DROP COLUMN IF EXISTS aggregate_income_paise;
COMMIT;
