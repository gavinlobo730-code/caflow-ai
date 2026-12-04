-- Migration 799: who opened a person's payroll, bank or document record, or exported it, is kept (POST-B-008).
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT THE OWNER DECIDED
-- ═══════════════════════════════════════════════════════════════════════════
-- On 1-12-2026 the owner decided that the API keeps an append-only log of the sensitive READS: an employee's payroll record and
-- salary slips, a bank statement and a stored document opened or downloaded, and exports. It blocks change and deletion as the
-- change log does, is kept for 12 months at least, and is shown to Partners client by client. The change log (`audit_log`,
-- migration 082, written by migration 111's trigger) records changes only; nothing recorded who looked.
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═══════════════════════════════════════════════════════════════════════════
-- `public.personal_data_access_log`, one row per sensitive read the API served:
--   * firm_id, client_id (NULL for a read that names no one client, such as a firm-wide export), the member (`read_by`, the
--     internal `users.id`, with their email and role as they were, so the row still names them after they leave), what kind of
--     record it was (payroll, bank, document, export), a short description of what was opened, the route's TEMPLATE (never the
--     path as typed, the rule of the request log), the record's own type and id where there is one, the request id, and when.
--   * No foreign key on the firm, the client or the member, the change log's shape: a key would either delete the row with its
--     parent or be refused by the rule below, and the log must outlive a member who leaves. The firm purge (migration 141) deletes
--     every table with a firm column with triggers off, so a purged firm's log goes with it.
--   * UPDATE and DELETE are refused by trigger for everyone, the service role included, as on `audit_log`.
--   * Row security on, nothing granted to the signed-in or anonymous roles: the API writes the row with its privileged client
--     and serves it to a member who holds the audit permission. The service role holds the API's usual four privileges, as it
--     does on `audit_log` (migration 082), and the triggers above refuse its change and its deletion: a narrower grant would be
--     widened again by any later run of the migrations that grant the service role every table (269, 306), and the trigger is
--     what holds the rule for every role. The policies every client table carries are laid as the second lock, and a row must
--     name a client of its own firm (`guard_client_firm`).
--
-- KEPT 12 MONTHS AT LEAST: nothing here or anywhere removes a row. A tidy-up added later must keep at least the last 12 months
-- (the owner's decision); the comment on the table says so where a person writing one would look.
--
-- WHAT IT DOES NOT DO
--   * It records nothing by itself: the API's routes write the rows (`services/personal_data_access`), in the change that ships
--     after this one. A read made over PostgREST is not seen, which is why the payroll, bank and document tables were taken out of
--     the browser's reach first (POST-A-339).

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.personal_data_access_log (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id       UUID NOT NULL,
    client_id     UUID,
    read_by       UUID NOT NULL,
    reader_email  TEXT,
    reader_role   TEXT,
    kind          TEXT NOT NULL,
    what          TEXT NOT NULL,
    route         TEXT NOT NULL,
    record_type   TEXT,
    record_id     TEXT,
    request_id    TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT personal_data_access_log_kind_check CHECK (kind IN ('payroll', 'bank', 'document', 'export')),
    CONSTRAINT personal_data_access_log_what_said CHECK (length(btrim(what)) BETWEEN 1 AND 200),
    CONSTRAINT personal_data_access_log_route_is_a_template CHECK (route ~ '^/' AND route !~ '[?#]')
);

CREATE INDEX IF NOT EXISTS idx_personal_data_access_log_client
    ON public.personal_data_access_log (firm_id, client_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_personal_data_access_log_firm
    ON public.personal_data_access_log (firm_id, created_at DESC);

COMMENT ON TABLE public.personal_data_access_log IS
  'POST-B-008, migration 799. One row per sensitive read the API served (an employee''s payroll record or slips, a bank statement, '
  'a stored document, an export): who, which client, what, when. Append-only: UPDATE and DELETE are refused by trigger. Kept 12 '
  'months at least (the owner''s decision of 1-12-2026): nothing removes a row, and a tidy-up added later must keep the last 12 months.';

CREATE OR REPLACE FUNCTION public.personal_data_access_log_block_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'public', 'pg_catalog'
AS $$
BEGIN
  RAISE EXCEPTION 'personal_data_access_log is append-only; % is not permitted', TG_OP;
END;
$$;

DROP TRIGGER IF EXISTS trg_personal_data_access_log_no_update ON public.personal_data_access_log;
CREATE TRIGGER trg_personal_data_access_log_no_update
  BEFORE UPDATE ON public.personal_data_access_log
  FOR EACH ROW EXECUTE FUNCTION public.personal_data_access_log_block_mutation();

DROP TRIGGER IF EXISTS trg_personal_data_access_log_no_delete ON public.personal_data_access_log;
CREATE TRIGGER trg_personal_data_access_log_no_delete
  BEFORE DELETE ON public.personal_data_access_log
  FOR EACH ROW EXECUTE FUNCTION public.personal_data_access_log_block_mutation();

ALTER TABLE public.personal_data_access_log ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.personal_data_access_log FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.personal_data_access_log TO service_role;

-- The signed-in role holds no privilege here, so the policies below are the second lock, in the shape every client table carries
-- (migration 791's block): the firm, the assignment scope, the firm's own practice a Partner's, and the three rules of a member made
-- read-only on a client (migration 797, which made them for the tables that existed then; a table made after it carries its own).
DROP POLICY IF EXISTS "personal_data_access_log_firm_isolation" ON public.personal_data_access_log;
CREATE POLICY "personal_data_access_log_firm_isolation" ON public.personal_data_access_log
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "personal_data_access_log_assignment_scope" ON public.personal_data_access_log;
CREATE POLICY "personal_data_access_log_assignment_scope" ON public.personal_data_access_log
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "personal_data_access_log_internal_partner_only" ON public.personal_data_access_log;
CREATE POLICY "personal_data_access_log_internal_partner_only" ON public.personal_data_access_log
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "personal_data_access_log_ro_insert" ON public.personal_data_access_log;
CREATE POLICY "personal_data_access_log_ro_insert" ON public.personal_data_access_log
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "personal_data_access_log_ro_update" ON public.personal_data_access_log;
CREATE POLICY "personal_data_access_log_ro_update" ON public.personal_data_access_log
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "personal_data_access_log_ro_delete" ON public.personal_data_access_log;
CREATE POLICY "personal_data_access_log_ro_delete" ON public.personal_data_access_log
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

DO $$
DECLARE
    r text;
    verb text;
BEGIN
    -- A row names a client of its own firm (the tenant guard every client table carries).
    PERFORM public.guard_client_firm('public.personal_data_access_log');
    FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
        FOREACH verb IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'] LOOP
            IF has_table_privilege(r, 'public.personal_data_access_log', verb) THEN
                RAISE EXCEPTION 'migration 799: % still holds % on personal_data_access_log', r, verb;
            END IF;
        END LOOP;
    END LOOP;
    IF NOT has_table_privilege('service_role', 'public.personal_data_access_log', 'INSERT')
       OR NOT has_table_privilege('service_role', 'public.personal_data_access_log', 'SELECT') THEN
        RAISE EXCEPTION 'migration 799: the API (service_role) cannot write and read personal_data_access_log';
    END IF;
    IF (SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.personal_data_access_log'::regclass
          AND tgname IN ('trg_personal_data_access_log_no_update', 'trg_personal_data_access_log_no_delete')) <> 2 THEN
        RAISE EXCEPTION 'migration 799: the triggers that refuse a change and a deletion are not both on personal_data_access_log';
    END IF;
END $$;

COMMIT;
