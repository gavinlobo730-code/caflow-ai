-- Rolls back migration 998. Refuses while a list has been sent or a firm has written one: a client's answers are kept nowhere else.
BEGIN;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public.client_questionnaires) OR EXISTS (SELECT 1 FROM public.questionnaire_lists) THEN
    RAISE EXCEPTION 'migration 998 is not rolled back: questions sent to a client, or a firm''s own list, are recorded';
  END IF;
EXCEPTION WHEN undefined_table THEN NULL;
END $$;
DROP TABLE IF EXISTS public.client_questionnaire_answers;
DROP TABLE IF EXISTS public.client_questionnaires;
DROP TABLE IF EXISTS public.questionnaire_lists;
COMMIT;
