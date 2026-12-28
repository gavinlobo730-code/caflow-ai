-- Migration 961: the late filings `team_performance` counts are listed, so each can be given what it cost (ledger POST-B-344, its last measure).
--
-- `team_performance` (migrations 802 and 926) counts, for each member, the filings on the clients assigned to them that were filed after their due date. The owner
-- also asked what those cost in fee and interest, and that is worked out filing by filing, by the engines the API holds, so the filings themselves are needed. This
-- returns exactly the ones counted: the same status, the same two dates, the same assignment. A client nobody is assigned to is in no member's count, so it is not
-- here. The answer is as long as the year's LATE filings and not as its obligations.
--
-- Read by the API alone, like the count. Idempotent. Reversible: the rollback drops the function.

CREATE OR REPLACE FUNCTION public.team_late_filings(p_firm_id uuid, p_from date, p_to date, p_client_ids uuid[] DEFAULT NULL)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
  WITH late AS (
    SELECT r.id, r.client_id, r.obligation_type, r.period_label, r.period_start, r.period_end, r.due_date, r.filed_date, r.closing_tds_challan_ids
    FROM public.compliance_records r
    WHERE r.firm_id = p_firm_id AND r.deleted_at IS NULL
      AND r.due_date BETWEEN p_from AND p_to
      AND r.status IN ('Filed', 'Completed') AND r.filed_date > r.due_date
      AND (p_client_ids IS NULL OR r.client_id = ANY (p_client_ids))
  ),
  carried AS (
    SELECT a.client_id, jsonb_agg(DISTINCT a.user_id::text) AS members
    FROM public.user_client_assignments a
    WHERE a.firm_id = p_firm_id AND a.client_id IN (SELECT client_id FROM late)
    GROUP BY a.client_id
  )
  SELECT COALESCE(jsonb_agg(jsonb_build_object(
           'id', l.id, 'client_id', l.client_id, 'client_name', k.client_name, 'entity_type', k.entity_type, 'obligation_type', l.obligation_type,
           'period_label', l.period_label, 'period_start', l.period_start, 'period_end', l.period_end, 'due_date', l.due_date, 'filed_date', l.filed_date,
           'closing_tds_challan_ids', l.closing_tds_challan_ids, 'members', c.members)
           ORDER BY l.due_date, k.client_name, l.id), '[]'::jsonb)
  FROM late l
  JOIN carried c ON c.client_id = l.client_id
  JOIN public.clients k ON k.id = l.client_id AND k.firm_id = p_firm_id;
$$;

COMMENT ON FUNCTION public.team_late_filings(uuid, date, date, uuid[]) IS
  'POST-B-344, migration 961. The filings due in [p_from, p_to] that team_performance counts as late on a member''s clients, one row each, with the members '
  'assigned to the client. p_client_ids NULL is no narrowing. Read by the API alone.';

REVOKE ALL ON FUNCTION public.team_late_filings(uuid, date, date, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.team_late_filings(uuid, date, date, uuid[]) TO service_role;
