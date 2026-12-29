-- Rolls back migration 993. Refuses while an employee's option has further terms recorded: a run would go back to the ceiling and the whole wage without a word.
BEGIN;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public.payroll_pf_terms WHERE agreed_wage_paise IS NOT NULL OR higher_pension_from IS NOT NULL) THEN
    RAISE EXCEPTION 'migration 993 is not rolled back: the terms of an employee''s joint option for provident fund are recorded';
  END IF;
EXCEPTION WHEN undefined_table THEN NULL;
END $$;
DROP TABLE IF EXISTS public.payroll_pf_terms;
COMMIT;
