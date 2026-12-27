-- Rollback of migration 927. WHAT IS LOST: each firm's own stages and its choice of when the task is made by itself. A task already made keeps its
-- checklist. The API must be rolled back before this.
BEGIN;
DROP TABLE IF EXISTS public.obligation_stage_lists;
COMMIT;
