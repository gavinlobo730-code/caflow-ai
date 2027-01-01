-- 1021: a capital gains entry says who sold, and the year each improvement was made (POST-A-998).
--
-- Two facts decide the tax on land or a building and the register kept neither. The second proviso to s.112(1)(a) of the Income-tax Act 1961 lets a resident
-- individual or HUF pay the lower of 12.5% without indexation and 20% with it on one acquired before 23-07-2024; the entry form asked who sold and the answer was
-- used once and dropped, so every later reading of the row charged 12.5%. And s.48 indexes an improvement from the year it was made (Explanation (iv)), which
-- nothing asked for, so an improvement went in at its bare cost. Until they are recorded the product now asks, and gives no figure where the tax turns on them.
--
-- Both are NULL on every row there is: NULL is NOT RECORDED.
ALTER TABLE public.capital_gains
  ADD COLUMN IF NOT EXISTS assessee_type TEXT,
  ADD COLUMN IF NOT EXISTS improvements JSONB;

ALTER TABLE public.capital_gains DROP CONSTRAINT IF EXISTS capital_gains_assessee_type_check;
ALTER TABLE public.capital_gains ADD CONSTRAINT capital_gains_assessee_type_check
  CHECK (assessee_type IS NULL OR assessee_type IN ('resident_individual_huf', 'other'));

ALTER TABLE public.capital_gains DROP CONSTRAINT IF EXISTS capital_gains_improvements_check;
ALTER TABLE public.capital_gains ADD CONSTRAINT capital_gains_improvements_check
  CHECK (improvements IS NULL OR jsonb_typeof(improvements) = 'array');

COMMENT ON COLUMN public.capital_gains.assessee_type IS
  'Who sold: resident_individual_huf or other (a company, an LLP, a firm, a non-resident). NULL is NOT RECORDED, and is asked for where the tax turns on it.';
COMMENT ON COLUMN public.capital_gains.improvements IS
  'The improvements that make up improvement_cost_paise, each {"cost_paise", "financial_year"}. A year of null, or NULL here, is NOT RECORDED.';
