-- Migration 878: AI limits for one person or one feature, a notice when the firm's own limit is near, the fingerprint of a stored file, and an index
-- the 90-day rule on old client profiles needs (ledger POST-B-086, POST-B-329, POST-B-313).
--
-- WHY
--   A firm could cap its month of AI use as a whole (migration 476) and learnt it was spent when a call was refused. The owner's decision of
--   30-11-2026: a notice at a level the firm sets, and limits for one person and for one feature. No figure is a default anywhere.
--   Two copies of one file sat beside each other in a client's documents without a word. The owner's decision of 30-11-2026: a warning and never a
--   refusal, from the file's own content.
--   A client's profile is written afresh every day and nothing removed an old one. The owner's decision of 30-11-2026: 90 days, the current one always
--   kept. The deletion is the nightly job's; what is here is the index its cascade reads, without which every deleted version read the whole history.
--
-- WHAT THIS DOES
--   `ai_firm_budgets.alert_percent` (1 to 99, NULL is no notice) and `alerted_month` (the IST month, YYYY-MM, the notice was last raised for, so it is
--   raised once a month whichever server crosses the line first).
--   `ai_usage_limits`: a monthly token or page limit for ONE person or ONE feature of a firm, never both on a row.
--   `ai_usage_by_person_and_feature`: a month's totals per person and feature, summed by the database.
--   `notifications_type_check` restated from migration 828 (the last definition, found by number) with 'ai_allowance' added.
--   `client_documents.content_sha256`: NULL on every document stored before this, which is "not known" and is never compared.
--   No row changes.
--
-- SECURITY
--   No signed-in session holds a privilege on `ai_usage_limits` or runs the new function: the API reads and writes them with its privileged client,
--   naming the firm, behind the firm-administration permission.
--
-- ROLLBACK: the file beside this one, which says what is lost.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.ai_firm_budgets ADD COLUMN IF NOT EXISTS alert_percent SMALLINT;
ALTER TABLE public.ai_firm_budgets ADD COLUMN IF NOT EXISTS alerted_month TEXT;
ALTER TABLE public.ai_firm_budgets DROP CONSTRAINT IF EXISTS ai_firm_budgets_alert_percent_is_a_share;
ALTER TABLE public.ai_firm_budgets
  ADD CONSTRAINT ai_firm_budgets_alert_percent_is_a_share CHECK (alert_percent IS NULL OR alert_percent BETWEEN 1 AND 99);
ALTER TABLE public.ai_firm_budgets DROP CONSTRAINT IF EXISTS ai_firm_budgets_alerted_month_is_a_month;
ALTER TABLE public.ai_firm_budgets
  ADD CONSTRAINT ai_firm_budgets_alerted_month_is_a_month CHECK (alerted_month IS NULL OR alerted_month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$');
COMMENT ON COLUMN public.ai_firm_budgets.alert_percent IS
  'POST-B-086, migration 878. The share of a limit this firm set at which its Partners are told, 1 to 99. NULL is no notice; there is no default.';
COMMENT ON COLUMN public.ai_firm_budgets.alerted_month IS
  'POST-B-086, migration 878. The IST month (YYYY-MM) the notice was last raised for, claimed before it is raised so it is raised once a month.';

CREATE TABLE IF NOT EXISTS public.ai_usage_limits (
  id                   UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id              UUID        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  -- One of the two names what the limit is on.
  user_id              UUID        REFERENCES public.users(id) ON DELETE CASCADE,
  feature              TEXT,
  monthly_token_limit  BIGINT,
  monthly_page_limit   INTEGER,
  set_by               UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT ai_usage_limits_is_on_one_person_or_one_feature CHECK ((user_id IS NULL) <> (feature IS NULL)),
  CONSTRAINT ai_usage_limits_feature_present CHECK (feature IS NULL OR btrim(feature) <> ''),
  CONSTRAINT ai_usage_limits_says_a_limit CHECK (monthly_token_limit IS NOT NULL OR monthly_page_limit IS NOT NULL),
  CONSTRAINT ai_usage_limits_token_limit_is_positive CHECK (monthly_token_limit IS NULL OR monthly_token_limit > 0),
  CONSTRAINT ai_usage_limits_page_limit_is_positive CHECK (monthly_page_limit IS NULL OR monthly_page_limit > 0)
);
COMMENT ON TABLE public.ai_usage_limits IS
  'POST-B-086, migration 878. A monthly AI limit for one person or one feature of a firm, beside the firm''s own (ai_firm_budgets) and never above it: '
  'each is asked and the first one spent refuses. Read and written by the API''s privileged client alone.';

CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_usage_limits_firm_user ON public.ai_usage_limits (firm_id, user_id) WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_ai_usage_limits_firm_feature ON public.ai_usage_limits (firm_id, feature) WHERE feature IS NOT NULL;

ALTER TABLE public.ai_usage_limits ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "ai_usage_limits_firm_isolation" ON public.ai_usage_limits;
CREATE POLICY "ai_usage_limits_firm_isolation" ON public.ai_usage_limits
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "ai_usage_limits_partner_only" ON public.ai_usage_limits;
CREATE POLICY "ai_usage_limits_partner_only" ON public.ai_usage_limits
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text);
REVOKE ALL ON public.ai_usage_limits FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.ai_usage_limits TO service_role;

DO $$
BEGIN
    PERFORM public.guard_member_firm('public.ai_usage_limits');
END $$;

CREATE OR REPLACE FUNCTION public.ai_usage_by_person_and_feature(p_firm uuid, p_from timestamptz, p_to timestamptz)
RETURNS TABLE (user_id uuid, feature text, tokens bigint, pages bigint)
LANGUAGE sql STABLE
SET search_path TO 'public', 'pg_catalog'
AS $$
    SELECT e.user_id, e.feature,
           COALESCE(sum(e.total_tokens), 0)::bigint,
           COALESCE(sum(e.input_units), 0)::bigint
      FROM public.ai_usage_events e
     WHERE e.firm_id = p_firm
       AND e.created_at >= p_from
       AND e.created_at <  p_to
     GROUP BY 1, 2
$$;
COMMENT ON FUNCTION public.ai_usage_by_person_and_feature(uuid, timestamptz, timestamptz) IS
  'POST-B-086, migration 878. A firm''s AI use over a window, one row per person and feature, for the limits in ai_usage_limits. The API''s alone.';
REVOKE ALL ON FUNCTION public.ai_usage_by_person_and_feature(uuid, timestamptz, timestamptz) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.ai_usage_by_person_and_feature(uuid, timestamptz, timestamptz) TO service_role;

ALTER TABLE public.notifications DROP CONSTRAINT IF EXISTS notifications_type_check;
ALTER TABLE public.notifications
    ADD CONSTRAINT notifications_type_check CHECK (type IN (
        'task_assigned', 'risk_detected', 'document_processed',
        'compliance_due', 'ai_recommendation', 'status_changed',
        'task_reassigned', 'due_soon', 'overdue', 'task_overdue',
        'recurring_generated',
        'workflow',
        'portal_message',
        -- migration 765: a login that already had a live session signed in on another device
        'second_device',
        -- migration 828: a member mentioned in a comment on a task
        'task_mention',
        -- migration 878: the firm's AI use has reached the level it asked to be told at
        'ai_allowance'
    ));
COMMENT ON CONSTRAINT notifications_type_check ON public.notifications IS
    'Superset of migration 828''s list (which was a superset of 765''s, 450''s, 157''s and 122''s). The next widening must extend THIS list, found '
    'by number, not re-derive it. Migration 878 added ai_allowance.';

ALTER TABLE public.client_documents ADD COLUMN IF NOT EXISTS content_sha256 TEXT;
ALTER TABLE public.client_documents DROP CONSTRAINT IF EXISTS client_documents_content_sha256_is_a_digest;
ALTER TABLE public.client_documents
  ADD CONSTRAINT client_documents_content_sha256_is_a_digest CHECK (content_sha256 IS NULL OR content_sha256 ~ '^[0-9a-f]{64}$');
CREATE INDEX IF NOT EXISTS idx_client_documents_client_content
  ON public.client_documents (client_id, content_sha256) WHERE deleted_at IS NULL AND content_sha256 IS NOT NULL;
COMMENT ON COLUMN public.client_documents.content_sha256 IS
  'POST-B-329, migration 878. SHA-256 of the file''s bytes, set by the API when it stores one, so an identical file already kept for the client is named '
  'beside the upload (a warning, never a refusal). NULL is a document stored before this: not known, and never compared.';

CREATE INDEX IF NOT EXISTS idx_client_profile_history_profile ON public.client_profile_history (profile_id);

COMMIT;
