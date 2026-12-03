-- Rollback of migration 790: drops the CHECK that keeps engagements.sign_token a hash. The stored hashes stay hashes (a hash cannot be
-- turned back into its token), so links sent before or after 790 open only through code that hashes what is presented. Roll back the
-- code with this and every open letter needs a new link (regenerate it).
ALTER TABLE public.engagements DROP CONSTRAINT IF EXISTS engagements_sign_token_is_a_hash;
COMMENT ON COLUMN public.engagements.sign_token IS NULL;
