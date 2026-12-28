-- Rollback of migration 960: which appraisals' increments are already in the payroll is forgotten, so one could be carried again. The salary revisions stay.
DROP INDEX IF EXISTS public.uq_team_appraisals_salary_revision;
ALTER TABLE public.team_appraisals DROP COLUMN IF EXISTS salary_revision_id;
