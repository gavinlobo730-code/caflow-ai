-- 836: a books export is prepared in the background, for one client or the whole firm, and kept for seven days (POST-A-205, slice 5).
--
-- WHY
--   The books export (`GET /api/data-export/client-books`) is built inside the request, so it stops at ninety seconds and one
--   client at a time, and the owner decided on 9-12-2026 (IST) that a firm must be able to take everything with it in one download.
--   A whole firm cannot be read inside one request. So the export becomes a job: the request records it, the server builds the
--   file in the background, keeps it in a private bucket, and a Partner downloads it through a link the API signs.
--
-- WHAT THIS ADDS
--   1. The bucket `data-exports`, PRIVATE and with NO object policy: the signed-in role opens nothing in it, the way the
--      Documents bucket has been since migration 551; only the API's server client stores, signs and removes, through
--      `core/storage_door`, under `{firm_id}/exports/`.
--   2. `data_export_jobs`, one row per export asked for: whose (a client, or NULL for the whole firm), the tiers the person who
--      asked may read (so a Partner blocked from a tier on the Team screen is not handed it by the background build either),
--      where it stands, the file's path, size and SHA-256 once built, what the build found per client, and when the file goes.
--      One export at a time per firm (a unique index over the jobs still queued or running), because a build holds a worker,
--      a page of rows and the file. A finished row must carry its file, its fingerprint and its expiry.
--
-- The table is the API's alone: row security on, no grant to the signed-in role, and the firm, assignment and internal-practice
-- policies behind that as on every client table since migration 370. `guard_client_firm` and `guard_member_firm` hold the client
-- and the person to the row's own firm.

BEGIN;

INSERT INTO storage.buckets (id, name, public)
VALUES ('data-exports', 'data-exports', false)
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS public.data_export_jobs (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id         uuid NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id       uuid REFERENCES public.clients(id) ON DELETE CASCADE,
    status          text NOT NULL DEFAULT 'queued',
    readable_tiers  text[] NOT NULL,
    requested_by    uuid REFERENCES public.users(id),
    requested_at    timestamptz NOT NULL DEFAULT now(),
    started_at      timestamptz,
    finished_at     timestamptz,
    file_path       text,
    file_bytes      bigint,
    file_sha256     text,
    summary         jsonb,
    error           text,
    expires_at      timestamptz,
    CONSTRAINT data_export_jobs_status_check CHECK (status IN ('queued', 'running', 'done', 'failed', 'expired')),
    CONSTRAINT data_export_jobs_sha256_check CHECK (file_sha256 IS NULL OR file_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT data_export_jobs_error_check CHECK (error IS NULL OR length(error) <= 2000),
    CONSTRAINT data_export_jobs_done_has_its_file CHECK (
        status <> 'done' OR (file_path IS NOT NULL AND file_sha256 IS NOT NULL AND expires_at IS NOT NULL AND finished_at IS NOT NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_data_export_jobs_one_active_per_firm
    ON public.data_export_jobs (firm_id) WHERE status IN ('queued', 'running');
CREATE INDEX IF NOT EXISTS idx_data_export_jobs_firm_requested ON public.data_export_jobs (firm_id, requested_at DESC);

COMMENT ON TABLE public.data_export_jobs IS
    'A books export prepared in the background for one client or the whole firm (POST-A-205, slice 5). Written by the API only.';

SELECT public.guard_client_firm('public.data_export_jobs');
SELECT public.guard_member_firm('public.data_export_jobs');

-- A books export job keeps an edit log: the row-level audit trigger records who changed a row, and when.
DROP TRIGGER IF EXISTS trg_audit_capture ON public.data_export_jobs;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.data_export_jobs
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

ALTER TABLE public.data_export_jobs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.data_export_jobs FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.data_export_jobs TO service_role;

-- Defence in depth, the shape every client table created since migration 370 carries.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['data_export_jobs'] LOOP
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_firm_isolation', t);
    EXECUTE format('CREATE POLICY %I ON public.%I FOR ALL TO authenticated '
                   'USING (firm_id = (SELECT public.get_my_firm_id())) WITH CHECK (firm_id = (SELECT public.get_my_firm_id()))',
                   t || '_firm_isolation', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_assignment_scope', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                   'USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false)) '
                   'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))',
                   t || '_assignment_scope', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_internal_partner_only', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                   'USING ((SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text) '
                   'WITH CHECK ((SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)',
                   t || '_internal_partner_only', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_insert', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_insert', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_update', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR UPDATE TO authenticated USING '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false)) '
                   'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_update', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_delete', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR DELETE TO authenticated USING '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_delete', t);
    END LOOP;
END $$;

COMMIT;
