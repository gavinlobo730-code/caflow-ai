-- Rollback of migration 845: drops the two columns. A recorded pension deferral and a recorded inoperative PAN are lost. For fidelity
-- with the previous schema, not for use.
ALTER TABLE public.vendors DROP COLUMN IF EXISTS pan_inoperative_from;
ALTER TABLE public.payroll_employees DROP COLUMN IF EXISTS eps_deferred_to_60;
