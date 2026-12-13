-- Rollback of migration 830: the appraisals table goes, with what it held.
DROP TABLE IF EXISTS public.team_appraisals;
