-- Migration 960: an appraisal keeps the salary revision its increment became (ledger POST-A-589).
--
-- WHAT WAS MISSING. An appraisal holds the increment a Partner decided (migration 830) and the firm's own payroll holds its staff's salaries (`payroll_employees`
-- and `payroll_salary_revisions`), matched to the team by `staff_user_id` (migration 776). Nothing carried the one into the other, and nothing could have said
-- that it had been, so the same increment could have been added twice.
--
-- WHAT THIS DOES. One column, `team_appraisals.salary_revision_id`: the revision the increment was carried in as, NULL while it has not been, which is every row
-- today. One revision is one appraisal's (the partial unique index). A revision that is deleted with its employee leaves the appraisal uncarried again. The table
-- stays the API's alone (no grant to a signed-in session, migration 830), and the API tells a member only WHETHER theirs is in the payroll.
--
-- Idempotent. Reversible: 960_..._rollback.sql drops the column and its index.

ALTER TABLE public.team_appraisals
    ADD COLUMN IF NOT EXISTS salary_revision_id uuid NULL REFERENCES public.payroll_salary_revisions(id) ON DELETE SET NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_team_appraisals_salary_revision
    ON public.team_appraisals (salary_revision_id) WHERE salary_revision_id IS NOT NULL;

COMMENT ON COLUMN public.team_appraisals.salary_revision_id IS
    'The salary revision in the firm''s own payroll this increment was carried in as, or NULL while it has not been (POST-A-589, migration 960).';
COMMENT ON TABLE public.team_appraisals IS
    'POST-A-589: one appraisal per member per financial year. Written and read by the API only, which shows a Partner every one and '
    'a member their own. The increment changes no salary until it is carried into the firm''s own payroll (salary_revision_id).';
