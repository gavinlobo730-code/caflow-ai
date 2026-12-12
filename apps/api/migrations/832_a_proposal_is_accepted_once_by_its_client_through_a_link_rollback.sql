-- Rollback of 832: the proposal acceptance link and its evidence. A proposal's status and dates stay.
ALTER TABLE public.proposals DROP CONSTRAINT IF EXISTS proposals_acceptance_texts_check;
ALTER TABLE public.proposals DROP CONSTRAINT IF EXISTS proposals_sign_token_is_a_hash;
DROP INDEX IF EXISTS public.uq_proposals_sign_token;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS rejected_reason;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS accepted_user_agent;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS accepted_ip;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS accepted_by_name;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS viewed_at;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS sign_token;
