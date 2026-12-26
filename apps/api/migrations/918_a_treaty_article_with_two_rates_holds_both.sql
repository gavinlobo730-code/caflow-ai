-- Migration 918: a treaty article with two rates holds both, and a supplier says which one it meets (POST-C-119).
--
-- WHAT WAS WRONG
--
-- `dtaa_treaty_rates` (migration 310) holds one rate for a country and a nature of income. Many articles give two. Singapore taxes a
-- dividend at 10% where a company owns at least 25% of the payer's shares and at 15% otherwise (Article 10), and interest at 10% on a
-- loan from a bank or a similar institution and at 15% otherwise (Article 11); the UAE's interest is 5% on such a loan and 12.5%
-- otherwise. The second rate could not be recorded, and nothing asked which of the two a supplier met.
--
-- WHAT THIS DOES
--
-- 1. Three columns on the reading: the second rate, and the condition each rate is for, in words. All three or none: a row with one
--    rate stays exactly as it is, and a row with two names what each is for.
-- 2. One column on the supplier: the condition it meets, in the reading's own words. NULL is "not chosen", which for an article with
--    two rates is a question to answer and never a default.
--
-- A third rate is still recorded on the supplier itself (`vendors.treaty_rate_bps`), which outranks the reading. No existing row changes.

BEGIN;

ALTER TABLE public.dtaa_treaty_rates
  ADD COLUMN IF NOT EXISTS rate_condition        TEXT,
  ADD COLUMN IF NOT EXISTS second_rate_bps       INTEGER,
  ADD COLUMN IF NOT EXISTS second_rate_condition TEXT;

ALTER TABLE public.dtaa_treaty_rates DROP CONSTRAINT IF EXISTS dtaa_treaty_rates_two_rates_are_told_apart;
ALTER TABLE public.dtaa_treaty_rates ADD CONSTRAINT dtaa_treaty_rates_two_rates_are_told_apart CHECK (
  num_nonnulls(rate_condition, second_rate_bps, second_rate_condition) = 0
  OR (num_nonnulls(rate_condition, second_rate_bps, second_rate_condition) = 3
      AND NOT no_article
      AND second_rate_bps BETWEEN 0 AND 10000
      AND second_rate_bps <> rate_bps
      AND char_length(btrim(rate_condition)) BETWEEN 1 AND 300
      AND char_length(btrim(second_rate_condition)) BETWEEN 1 AND 300
      AND lower(btrim(rate_condition)) <> lower(btrim(second_rate_condition)))) NOT VALID;
ALTER TABLE public.dtaa_treaty_rates VALIDATE CONSTRAINT dtaa_treaty_rates_two_rates_are_told_apart;

COMMENT ON COLUMN public.dtaa_treaty_rates.rate_condition IS
  'POST-C-119, migration 918. What rate_bps is for, where the article gives two rates. NULL: the article has one.';
COMMENT ON COLUMN public.dtaa_treaty_rates.second_rate_bps IS
  'POST-C-119, migration 918. The article''s other rate, for a payee that meets second_rate_condition.';
COMMENT ON COLUMN public.dtaa_treaty_rates.second_rate_condition IS
  'POST-C-119, migration 918. What second_rate_bps is for, in words.';

ALTER TABLE public.vendors
  ADD COLUMN IF NOT EXISTS treaty_rate_condition TEXT;
ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_treaty_rate_condition_is_words;
ALTER TABLE public.vendors ADD CONSTRAINT vendors_treaty_rate_condition_is_words CHECK (
  treaty_rate_condition IS NULL OR char_length(btrim(treaty_rate_condition)) BETWEEN 1 AND 300) NOT VALID;
ALTER TABLE public.vendors VALIDATE CONSTRAINT vendors_treaty_rate_condition_is_words;
COMMENT ON COLUMN public.vendors.treaty_rate_condition IS
  'POST-C-119, migration 918. Which of a two-rate treaty article''s conditions this payee meets, in the reading''s own words '
  '(dtaa_treaty_rates.rate_condition or second_rate_condition). NULL: not chosen, so a bill under such an article is refused until it is.';

COMMIT;
