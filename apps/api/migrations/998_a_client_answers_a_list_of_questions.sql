-- 998_a_client_answers_a_list_of_questions.sql
--
-- WHAT IS WRONG
--     A practice asks every client the same things every season (salary, what was sold, what was paid, the papers behind each) by phone, on paper and in messages, and nothing
--     held the answers. A document could be asked for; a question could not.
--
-- WHAT THIS DOES
--   1. `questionnaire_lists`: a firm's own lists of questions. The two the product comes with are data in the code and are not rows here.
--   2. `client_questionnaires`: one list sent to one client. It keeps its own copy of the questions, so changing the firm's list never changes what a client was asked, and
--      the client's unfinished answers (`draft`), so they can stop and come back.
--   3. `client_questionnaire_answers`: what the client sent, one row a version. A second sending is a second row; no row is ever changed.
--
-- Written and read by the API alone, after it has asked who is calling (a member of staff on the client, or the client's own portal contact).

BEGIN;

CREATE TABLE IF NOT EXISTS public.questionnaire_lists (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id     UUID        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  name        TEXT        NOT NULL,
  purpose     TEXT        NOT NULL DEFAULT 'other',
  about       TEXT,
  questions   JSONB       NOT NULL,
  archived_at TIMESTAMPTZ,
  created_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT questionnaire_lists_name CHECK (length(btrim(name)) BETWEEN 1 AND 120),
  CONSTRAINT questionnaire_lists_purpose CHECK (purpose IN ('itr', 'gst', 'other')),
  CONSTRAINT questionnaire_lists_questions CHECK (jsonb_typeof(questions) = 'array' AND jsonb_array_length(questions) BETWEEN 1 AND 80)
);
CREATE INDEX IF NOT EXISTS idx_questionnaire_lists_firm ON public.questionnaire_lists (firm_id);

ALTER TABLE public.questionnaire_lists ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "questionnaire_lists_firm_isolation" ON public.questionnaire_lists;
CREATE POLICY "questionnaire_lists_firm_isolation" ON public.questionnaire_lists
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
REVOKE ALL ON public.questionnaire_lists FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.questionnaire_lists TO service_role;

CREATE TABLE IF NOT EXISTS public.client_questionnaires (
  id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id        UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id      UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  -- Which list it was made from: one of the product's own by its key, or a row of the firm's. Neither is read again: the questions are here.
  list_key       TEXT,
  list_id        UUID        REFERENCES public.questionnaire_lists(id) ON DELETE SET NULL,
  title          TEXT        NOT NULL,
  purpose        TEXT        NOT NULL DEFAULT 'other',
  -- What it is about: a financial year (2026-27) or a month (2026-11), or nothing.
  period         TEXT,
  about          TEXT,
  questions      JSONB       NOT NULL,
  due_date       DATE,
  assigned_to    UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  task_id        UUID        REFERENCES public.tasks(id) ON DELETE SET NULL,
  -- What the client has filled in and not sent, and when they last saved it.
  draft          JSONB,
  draft_saved_at TIMESTAMPTZ,
  -- The practice's words when it asks for the answers again.
  asked_again    TEXT,
  -- The preparer's ticks against what the answers ask to be done, each with the answer it was ticked against.
  work_done      JSONB       NOT NULL DEFAULT '{}'::jsonb,
  closed_at      TIMESTAMPTZ,
  closed_by      UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  sent_by        UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT client_questionnaires_title CHECK (length(btrim(title)) BETWEEN 1 AND 160),
  CONSTRAINT client_questionnaires_purpose CHECK (purpose IN ('itr', 'gst', 'other')),
  CONSTRAINT client_questionnaires_period CHECK (period IS NULL OR period ~ '^\d{4}-\d{2}$'),
  CONSTRAINT client_questionnaires_questions CHECK (jsonb_typeof(questions) = 'array' AND jsonb_array_length(questions) BETWEEN 1 AND 80),
  CONSTRAINT client_questionnaires_work_done CHECK (jsonb_typeof(work_done) = 'object')
);
CREATE INDEX IF NOT EXISTS idx_client_questionnaires_firm ON public.client_questionnaires (firm_id);
CREATE INDEX IF NOT EXISTS idx_client_questionnaires_client ON public.client_questionnaires (client_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_client_questionnaires_list ON public.client_questionnaires (list_id);

ALTER TABLE public.client_questionnaires ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "client_questionnaires_firm_isolation" ON public.client_questionnaires;
CREATE POLICY "client_questionnaires_firm_isolation" ON public.client_questionnaires
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "client_questionnaires_assignment_scope" ON public.client_questionnaires;
CREATE POLICY "client_questionnaires_assignment_scope" ON public.client_questionnaires
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "client_questionnaires_internal_partner_only" ON public.client_questionnaires;
CREATE POLICY "client_questionnaires_internal_partner_only" ON public.client_questionnaires
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "client_questionnaires_ro_insert" ON public.client_questionnaires;
CREATE POLICY "client_questionnaires_ro_insert" ON public.client_questionnaires
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_questionnaires_ro_update" ON public.client_questionnaires;
CREATE POLICY "client_questionnaires_ro_update" ON public.client_questionnaires
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_questionnaires_ro_delete" ON public.client_questionnaires;
CREATE POLICY "client_questionnaires_ro_delete" ON public.client_questionnaires
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.client_questionnaires FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.client_questionnaires TO service_role;

CREATE TABLE IF NOT EXISTS public.client_questionnaire_answers (
  id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id           UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id         UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  questionnaire_id  UUID        NOT NULL REFERENCES public.client_questionnaires(id) ON DELETE CASCADE,
  version           INTEGER     NOT NULL,
  answers           JSONB       NOT NULL,
  -- The portal contact who sent it. They are not a member of staff, so no `users` row names them.
  sent_by_name      TEXT,
  sent_by_email     TEXT,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),

  -- Two sendings at once are two versions or one refusal, never one row over another.
  CONSTRAINT client_questionnaire_answers_one_a_version UNIQUE (questionnaire_id, version),
  CONSTRAINT client_questionnaire_answers_version CHECK (version >= 1),
  CONSTRAINT client_questionnaire_answers_answers CHECK (jsonb_typeof(answers) = 'object')
);
CREATE INDEX IF NOT EXISTS idx_client_questionnaire_answers_firm ON public.client_questionnaire_answers (firm_id);
CREATE INDEX IF NOT EXISTS idx_client_questionnaire_answers_client ON public.client_questionnaire_answers (client_id);

ALTER TABLE public.client_questionnaire_answers ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "client_questionnaire_answers_firm_isolation" ON public.client_questionnaire_answers;
CREATE POLICY "client_questionnaire_answers_firm_isolation" ON public.client_questionnaire_answers
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "client_questionnaire_answers_assignment_scope" ON public.client_questionnaire_answers;
CREATE POLICY "client_questionnaire_answers_assignment_scope" ON public.client_questionnaire_answers
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "client_questionnaire_answers_internal_partner_only" ON public.client_questionnaire_answers;
CREATE POLICY "client_questionnaire_answers_internal_partner_only" ON public.client_questionnaire_answers
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "client_questionnaire_answers_ro_insert" ON public.client_questionnaire_answers;
CREATE POLICY "client_questionnaire_answers_ro_insert" ON public.client_questionnaire_answers
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_questionnaire_answers_ro_update" ON public.client_questionnaire_answers;
CREATE POLICY "client_questionnaire_answers_ro_update" ON public.client_questionnaire_answers
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_questionnaire_answers_ro_delete" ON public.client_questionnaire_answers;
CREATE POLICY "client_questionnaire_answers_ro_delete" ON public.client_questionnaire_answers
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
-- No UPDATE, for the server either: a version a client sent is never written over.
REVOKE ALL ON public.client_questionnaire_answers FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, DELETE ON public.client_questionnaire_answers TO service_role;

DO $$
BEGIN
    PERFORM public.guard_member_firm('public.questionnaire_lists');
    PERFORM public.guard_client_firm('public.client_questionnaires');
    PERFORM public.guard_member_firm('public.client_questionnaires');
    PERFORM public.guard_client_firm('public.client_questionnaire_answers');
END $$;

COMMIT;
