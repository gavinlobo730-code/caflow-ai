-- POST-A-201 (first slice): a proposal is sent to the client as a link, and the client reads it and accepts or declines it ONCE,
-- without an account, as an engagement letter is signed (routers/engagement_sign_public.py). The link's token is kept as its hash
-- (domain/engagement/sign_token: `sha256:<hex>`), so a stored value read from anywhere opens nothing; the acceptance keeps the name
-- typed, the moment, the address and the browser it came from. One transaction, as every migration is.

ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS sign_token text;
ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS viewed_at timestamptz;
ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS accepted_by_name text;
ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS accepted_ip text;
ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS accepted_user_agent text;
ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS rejected_reason text;

CREATE UNIQUE INDEX IF NOT EXISTS uq_proposals_sign_token ON public.proposals (sign_token) WHERE sign_token IS NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'proposals_sign_token_is_a_hash') THEN
        ALTER TABLE public.proposals ADD CONSTRAINT proposals_sign_token_is_a_hash
            CHECK (sign_token IS NULL OR sign_token LIKE 'sha256:%');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'proposals_acceptance_texts_check') THEN
        ALTER TABLE public.proposals ADD CONSTRAINT proposals_acceptance_texts_check
            CHECK ((accepted_by_name IS NULL OR length(accepted_by_name) <= 200)
               AND (rejected_reason IS NULL OR length(rejected_reason) <= 2000)
               AND (accepted_user_agent IS NULL OR length(accepted_user_agent) <= 500));
    END IF;
END $$;

COMMENT ON COLUMN public.proposals.sign_token IS
    'POST-A-201: the hash of the token in the proposal''s acceptance link (sha256:<hex>), never the token itself. Null: no link made.';
