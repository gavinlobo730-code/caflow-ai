-- Migration 951: an accepted proposal leads to its engagement letter and, once that is signed, to its billing (POST-A-201, second slice).
--
-- WHAT WAS MISSING
--   A client could accept a proposal through its link (832) and nothing followed: the letter was typed again from nothing, the fee was one
--   figure with no word of how often it is charged, and a billing schedule was set up by hand from memory of what had been agreed.
--
-- WHAT THIS ADDS
--   proposals.options            the prices offered, as [{id, name, detail, fee_paise, how_often}]; empty: the one fee, as before.
--   proposals.how_often          how often that one fee is charged (the words of billing_schedules.cadence).
--   proposals.accepted_option    what was accepted, as it stood that day. A later change to the proposal changes no agreement.
--   proposals.letter_template_id the firm's letter template the letter is written from.
--   proposals.link_emailed_to / link_emailed_at  the address the link was mailed to, and when.
--   engagements.proposal_id      the proposal a letter was written from. ONE letter for a proposal, so two answers or two clicks make one.
--   proposal_billing_terms       the service and the SAC a Partner said an accepted proposal is billed under, and the schedule made from it.
--                                A table of its own, reached by the service role alone: the practice's billing is a Partner's, while anybody
--                                who may write a client may write a proposal, over the browser's own connection too.
--
-- Columns and one table only; nothing existing changes. One transaction.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS options JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS how_often TEXT;
ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS accepted_option JSONB;
ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS letter_template_id UUID REFERENCES public.engagement_templates(id) ON DELETE SET NULL;
ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS link_emailed_to TEXT;
ALTER TABLE public.proposals ADD COLUMN IF NOT EXISTS link_emailed_at TIMESTAMPTZ;

ALTER TABLE public.proposals DROP CONSTRAINT IF EXISTS proposals_offer_is_well_formed;
ALTER TABLE public.proposals ADD CONSTRAINT proposals_offer_is_well_formed CHECK (
  jsonb_typeof(options) = 'array' AND jsonb_array_length(options) <= 6
  AND (how_often IS NULL OR how_often IN ('one_time', 'monthly', 'quarterly', 'annual'))
  AND (accepted_option IS NULL OR jsonb_typeof(accepted_option) = 'object')) NOT VALID;
ALTER TABLE public.proposals VALIDATE CONSTRAINT proposals_offer_is_well_formed;

COMMENT ON COLUMN public.proposals.options IS 'Migration 951. The prices offered: [{id, name, detail, fee_paise, how_often}]. Empty: fee_paise, charged how_often.';
COMMENT ON COLUMN public.proposals.accepted_option IS 'Migration 951. What the client accepted, as it stood that day.';

ALTER TABLE public.engagements ADD COLUMN IF NOT EXISTS proposal_id UUID REFERENCES public.proposals(id) ON DELETE SET NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_engagements_one_letter_for_a_proposal ON public.engagements (proposal_id) WHERE proposal_id IS NOT NULL AND is_deleted IS NOT TRUE;
COMMENT ON COLUMN public.engagements.proposal_id IS 'Migration 951. The accepted proposal this letter was written from.';

CREATE TABLE IF NOT EXISTS public.proposal_billing_terms (
    proposal_id  UUID        PRIMARY KEY REFERENCES public.proposals(id) ON DELETE CASCADE,
    firm_id      UUID        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    service_id   UUID        NOT NULL REFERENCES public.service_catalogue(id),
    sac_code     TEXT        NOT NULL CHECK (sac_code ~ '^99[0-9]{4}$'),
    gst_rate     NUMERIC(5,2) NOT NULL CHECK (gst_rate >= 0 AND gst_rate <= 100),
    schedule_id  UUID        REFERENCES public.billing_schedules(id) ON DELETE SET NULL,
    started_at   TIMESTAMPTZ,
    set_by       UUID,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS proposal_billing_terms_firm_idx ON public.proposal_billing_terms (firm_id);
COMMENT ON TABLE public.proposal_billing_terms IS
  'Migration 951. How an accepted proposal is billed, said by a Partner beforehand. started_at is claimed before the schedule is made, so a letter signed twice over makes one.';
COMMENT ON COLUMN public.proposal_billing_terms.set_by IS 'The auth id of the Partner who said it.';

ALTER TABLE public.proposal_billing_terms ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.proposal_billing_terms FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.proposal_billing_terms TO service_role;

DO $$
BEGIN
    PERFORM public.guard_member_firm('public.proposal_billing_terms');
END $$;

COMMIT;
