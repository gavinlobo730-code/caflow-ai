-- Migration 790: an engagement letter's signing link is kept as a hash, never as the secret itself (ledger POST-B-021).
--
-- WHAT WAS WRONG. engagements.sign_token (migration 129) held the token of the link a client opens to read and accept their engagement
-- letter, as it was sent, and the public signing route looked it up by equality. So any member of staff who could read engagements,
-- and anyone with a read of the database, could read every live signing link, and a link is a bearer credential: whoever holds it can
-- accept or decline the letter on the client's behalf. Decided by the owner on 1-12-2026: store only a one-way hash and look it up by
-- hash; a resend issues a fresh link; the link is shown once; the plaintext is backfilled away.
--
-- WHAT THIS DOES. The column keeps its name, its type and its unique index (migration 129) and holds `sha256:<hex>`, the form
-- domain/engagement/sign_token.py computes (staff invitations are kept the same way since POST-A-445):
--   * every token stored before this is rewritten into that form, so a link already sent keeps working: the link carries the token,
--     the column its hash, and the API hashes what is presented;
--   * a CHECK keeps it that way: the column is NULL or a sha256 in that form, so no writer, old or new, can store a token in the clear
--     again. An API still on the earlier code during the minutes between this and its deploy (the pipeline deploys after the
--     migration) is refused when it sends a letter, which it reports as a failed send; it reads no link in that window.
-- engagements carries no audit trigger, so the rewrite copies no token anywhere.
--
-- One transaction. Reversible only in part: the rollback drops the CHECK; a hash cannot be turned back into its token, so the code
-- that hashes what is presented must stay with it.

UPDATE public.engagements
   SET sign_token = 'sha256:' || encode(sha256(convert_to(sign_token, 'UTF8')), 'hex')
 WHERE sign_token IS NOT NULL
   AND sign_token NOT LIKE 'sha256:%';

ALTER TABLE public.engagements DROP CONSTRAINT IF EXISTS engagements_sign_token_is_a_hash;
ALTER TABLE public.engagements
  ADD CONSTRAINT engagements_sign_token_is_a_hash
  CHECK (sign_token IS NULL OR sign_token ~ '^sha256:[0-9a-f]{64}$');

COMMENT ON COLUMN public.engagements.sign_token IS
  'The HASH of the engagement letter''s public signing token, as sha256:<hex> (domain/engagement/sign_token.py), never the token: '
  'the token is in the link and is shown once, when it is created. Migration 790 (POST-B-021).';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.engagements WHERE sign_token IS NOT NULL AND sign_token !~ '^sha256:[0-9a-f]{64}$') THEN
        RAISE EXCEPTION 'migration 790: a signing token is still stored in the clear';
    END IF;
END $$;
