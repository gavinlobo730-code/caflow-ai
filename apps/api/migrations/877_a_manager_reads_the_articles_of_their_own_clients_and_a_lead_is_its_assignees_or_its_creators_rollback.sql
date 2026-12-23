-- Rollback of migration 877. THIS RE-OPENS BOTH: every Manager reads every client's articles and instructions, and every member reads every lead with the
-- letters and proposals made to it. The filled `leads.created_by` stays, because it is true and nothing before 877 reads it.
BEGIN;
DROP POLICY IF EXISTS "client_lifecycle_events_lead_visible" ON public.client_lifecycle_events;
DROP POLICY IF EXISTS "onboarding_workflows_lead_visible" ON public.onboarding_workflows;
DROP POLICY IF EXISTS "proposals_lead_visible" ON public.proposals;
DROP POLICY IF EXISTS "engagements_lead_visible" ON public.engagements;
DROP POLICY IF EXISTS "leads_assigned_or_created" ON public.leads;
DROP POLICY IF EXISTS "knowledge_articles_assignment" ON public.knowledge_articles;
CREATE POLICY "knowledge_articles_assignment" ON public.knowledge_articles
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) IN ('Partner', 'Manager') OR client_id IS NULL
         OR EXISTS (SELECT 1 FROM public.user_client_assignments a
                    WHERE a.user_id = (SELECT public.get_my_user_id()) AND a.client_id = knowledge_articles.client_id))
  WITH CHECK ((SELECT public.get_my_role()) IN ('Partner', 'Manager') OR client_id IS NULL
              OR EXISTS (SELECT 1 FROM public.user_client_assignments a
                         WHERE a.user_id = (SELECT public.get_my_user_id()) AND a.client_id = knowledge_articles.client_id));
DROP POLICY IF EXISTS "client_instructions_assignment" ON public.client_instructions;
CREATE POLICY "client_instructions_assignment" ON public.client_instructions
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) IN ('Partner', 'Manager')
         OR EXISTS (SELECT 1 FROM public.user_client_assignments a
                    WHERE a.user_id = (SELECT public.get_my_user_id()) AND a.client_id = client_instructions.client_id))
  WITH CHECK ((SELECT public.get_my_role()) IN ('Partner', 'Manager')
              OR EXISTS (SELECT 1 FROM public.user_client_assignments a
                         WHERE a.user_id = (SELECT public.get_my_user_id()) AND a.client_id = client_instructions.client_id));
COMMIT;
