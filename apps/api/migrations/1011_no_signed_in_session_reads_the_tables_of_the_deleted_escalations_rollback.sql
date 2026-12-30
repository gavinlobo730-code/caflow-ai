-- Rollback of 1011: the read of the two tables is given back to the signed-in role.

GRANT SELECT ON public.escalation_rules TO authenticated;
GRANT SELECT ON public.task_escalations TO authenticated;
