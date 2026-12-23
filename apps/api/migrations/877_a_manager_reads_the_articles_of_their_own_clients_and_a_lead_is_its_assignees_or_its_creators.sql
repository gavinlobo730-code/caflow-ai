-- Migration 877: a Manager reads the knowledge-base articles of the clients assigned to them, and a lead belongs to the person it is
-- assigned to or the person who added it (ledger POST-B-029 and POST-B-035; both decided by the owner on 01-12-2026).
--
-- WHY
--   1. Everywhere else a Manager sees only their own clients (core/authz, module 9). The knowledge base and the standing instructions of a client
--      still let every Manager through (079), so a Manager could read what is written about a client they are not on.
--   2. `leads` has a firm and no client, so it had a firm policy and nothing else: every member read every prospect, with the fee expected of
--      them, and the draft letters and proposals made to them.
--
-- WHAT THIS DOES
--   1. `knowledge_articles_assignment` and `client_instructions_assignment` take the expression every other client table carries (529): a
--      Partner, or a member assigned to the client. A firm or department article has no client and stays open to every member. The version rows
--      follow their article (501), so they need nothing.
--   2. `leads_assigned_or_created`: a Partner, or the member the lead is assigned to, or the member who added it. `assigned_to` holds an AUTH id
--      (059 keys it to auth.users) and `created_by` the internal one, so each is compared with its own.
--   3. A letter, a proposal, an onboarding workflow and a lifecycle event that name a LEAD and no client follow the lead. One that names a
--      client follows the client, as before.
--   4. `leads.created_by` was never written. It is filled, for the leads already there, from the audit log's own record of who created each one
--      (whose actor is an auth id). A lead with no such record keeps NULL, which is "not known": a Partner sees it and can assign it.
--
-- WHAT IT LEAVES ALONE
--   `lead_activities` and `lead_contacts` take no privilege from a signed-in session (538), so no policy is needed. No grant changes here.
--
-- Idempotent. Reversible: 877_..._rollback.sql, which re-opens both; the filled `created_by` stays, because it is true.
BEGIN;
SELECT set_config('lock_timeout', '15s', true);

DROP POLICY IF EXISTS "knowledge_articles_assignment" ON public.knowledge_articles;
CREATE POLICY "knowledge_articles_assignment" ON public.knowledge_articles
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "client_instructions_assignment" ON public.client_instructions;
-- `client_id` is never null here; the wording is the one every client table's scope uses, so 526's rollback can put it back.
CREATE POLICY "client_instructions_assignment" ON public.client_instructions
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

UPDATE public.leads l
   SET created_by = made.user_id
  FROM (SELECT DISTINCT ON (a.firm_id, a.entity_id) a.firm_id, a.entity_id, u.id AS user_id
          FROM public.audit_log a
          JOIN public.users u ON u.auth_user_id = a.actor_id AND u.firm_id = a.firm_id
         WHERE a.entity_type = 'lead' AND a.action = 'create' AND a.actor_id IS NOT NULL
         ORDER BY a.firm_id, a.entity_id, a.created_at) made
 WHERE l.created_by IS NULL AND l.firm_id = made.firm_id AND l.id::text = made.entity_id;

DROP POLICY IF EXISTS "leads_assigned_or_created" ON public.leads;
CREATE POLICY "leads_assigned_or_created" ON public.leads
  AS RESTRICTIVE FOR ALL
  USING (COALESCE((SELECT public.get_my_role()) = 'Partner'::text, false)
         OR COALESCE(assigned_to = (SELECT auth.uid()), false)
         OR COALESCE(created_by = (SELECT public.get_my_user_id()), false))
  WITH CHECK (COALESCE((SELECT public.get_my_role()) = 'Partner'::text, false)
              OR COALESCE(assigned_to = (SELECT auth.uid()), false)
              OR COALESCE(created_by = (SELECT public.get_my_user_id()), false));

DROP POLICY IF EXISTS "engagements_lead_visible" ON public.engagements;
CREATE POLICY "engagements_lead_visible" ON public.engagements
  AS RESTRICTIVE FOR ALL
  USING (client_id IS NOT NULL OR lead_id IS NULL OR EXISTS (SELECT 1 FROM public.leads p WHERE p.id = engagements.lead_id))
  WITH CHECK (client_id IS NOT NULL OR lead_id IS NULL OR EXISTS (SELECT 1 FROM public.leads p WHERE p.id = engagements.lead_id));

DROP POLICY IF EXISTS "proposals_lead_visible" ON public.proposals;
CREATE POLICY "proposals_lead_visible" ON public.proposals
  AS RESTRICTIVE FOR ALL
  USING (client_id IS NOT NULL OR lead_id IS NULL OR EXISTS (SELECT 1 FROM public.leads p WHERE p.id = proposals.lead_id))
  WITH CHECK (client_id IS NOT NULL OR lead_id IS NULL OR EXISTS (SELECT 1 FROM public.leads p WHERE p.id = proposals.lead_id));

DROP POLICY IF EXISTS "onboarding_workflows_lead_visible" ON public.onboarding_workflows;
CREATE POLICY "onboarding_workflows_lead_visible" ON public.onboarding_workflows
  AS RESTRICTIVE FOR ALL
  USING (client_id IS NOT NULL OR lead_id IS NULL OR EXISTS (SELECT 1 FROM public.leads p WHERE p.id = onboarding_workflows.lead_id))
  WITH CHECK (client_id IS NOT NULL OR lead_id IS NULL OR EXISTS (SELECT 1 FROM public.leads p WHERE p.id = onboarding_workflows.lead_id));

DROP POLICY IF EXISTS "client_lifecycle_events_lead_visible" ON public.client_lifecycle_events;
CREATE POLICY "client_lifecycle_events_lead_visible" ON public.client_lifecycle_events
  AS RESTRICTIVE FOR ALL
  USING (client_id IS NOT NULL OR lead_id IS NULL OR EXISTS (SELECT 1 FROM public.leads p WHERE p.id = client_lifecycle_events.lead_id))
  WITH CHECK (client_id IS NOT NULL OR lead_id IS NULL OR EXISTS (SELECT 1 FROM public.leads p WHERE p.id = client_lifecycle_events.lead_id));

COMMENT ON COLUMN public.leads.created_by IS
  'The member who added the lead (public.users.id). A member who is not a Partner sees a lead assigned to them or added by them (migration 877). NULL: not known.';
COMMIT;
