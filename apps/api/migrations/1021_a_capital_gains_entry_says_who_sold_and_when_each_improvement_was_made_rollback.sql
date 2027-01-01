ALTER TABLE public.capital_gains DROP CONSTRAINT IF EXISTS capital_gains_improvements_check;
ALTER TABLE public.capital_gains DROP CONSTRAINT IF EXISTS capital_gains_assessee_type_check;
ALTER TABLE public.capital_gains DROP COLUMN IF EXISTS improvements;
ALTER TABLE public.capital_gains DROP COLUMN IF EXISTS assessee_type;
