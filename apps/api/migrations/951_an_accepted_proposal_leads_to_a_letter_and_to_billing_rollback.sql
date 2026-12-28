-- Rollback of 951. The letters and the schedules already made stay: only what says where they came from goes.
BEGIN;
DROP TABLE IF EXISTS public.proposal_billing_terms;
DROP INDEX IF EXISTS public.uq_engagements_one_letter_for_a_proposal;
ALTER TABLE public.engagements DROP COLUMN IF EXISTS proposal_id;
ALTER TABLE public.proposals DROP CONSTRAINT IF EXISTS proposals_offer_is_well_formed;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS link_emailed_at;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS link_emailed_to;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS letter_template_id;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS accepted_option;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS how_often;
ALTER TABLE public.proposals DROP COLUMN IF EXISTS options;
COMMIT;
