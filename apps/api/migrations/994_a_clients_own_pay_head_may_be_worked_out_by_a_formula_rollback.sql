-- Rolls back migration 994. Refuses while somebody's amount is worked out by a formula: without the table nothing would say what they are to be paid.
BEGIN;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.payroll_employee_pay_heads WHERE amount_paise IS NULL) THEN
    RAISE EXCEPTION 'migration 994 cannot be rolled back: somebody''s amount of a pay head is worked out by its formula';
  END IF;
END $$;

DROP TABLE IF EXISTS public.payroll_pay_head_formulas;
ALTER TABLE public.payroll_employee_pay_heads ALTER COLUMN amount_paise SET NOT NULL;
COMMENT ON COLUMN public.payroll_employee_pay_heads.amount_paise IS NULL;

COMMIT;
