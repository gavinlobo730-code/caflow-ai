-- 952: an export is of one kind (the books, the statements, payroll, the documents, the edit log), and a large one is kept in parts (POST-A-205, slice 6)
--
-- WHAT WAS MISSING
--   A firm that leaves could take its books and nothing else: payroll, the uploaded documents and the edit log had no way out. And the storage service refuses a
--   file over its own limit, so a large export was prepared for minutes and then failed.
--
-- WHAT THIS DOES
--   * `data_export_jobs.kind` says which export a job is ('books' for every job there is), and `parts` lists the files of one kept in parts. `file_path`,
--     `file_bytes` and `file_sha256` stay what they were: the first part, the bytes of all of them, and the first part's checksum.
--   * `firm_stored_files` names the files stored for one client of a firm, or the firm's own, read from the storage service's own list and not from the rows
--     that point at files: a file no row names is still the firm's. The layouts are the ones migration 817 reads when a firm is deleted.
--   * `firm_edit_log` reads the edit log in the order it was written, a page at a time, and says which client each row is about. Half the rows name none: a
--     line names its entry, and a status change names only its record. The row's own words come first, then the entry a line belongs to, then the record itself
--     (in the table the row's kind is named for), then another row of the log about the same record, which is what is left of a deleted one.
--
--   Both functions are the service role's alone: the API asks who is calling, and neither asks for itself.
--
-- WHAT IT DOES NOT DO
--   It changes no row of `audit_log`, and a row whose client cannot be told is handed over without one.
BEGIN;

ALTER TABLE public.data_export_jobs ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'books';
ALTER TABLE public.data_export_jobs ADD COLUMN IF NOT EXISTS parts jsonb;
ALTER TABLE public.data_export_jobs DROP CONSTRAINT IF EXISTS data_export_jobs_kind_check;
ALTER TABLE public.data_export_jobs ADD CONSTRAINT data_export_jobs_kind_check CHECK (kind IN ('books', 'statements', 'payroll', 'documents', 'edit_log'));
ALTER TABLE public.data_export_jobs DROP CONSTRAINT IF EXISTS data_export_jobs_parts_check;
ALTER TABLE public.data_export_jobs ADD CONSTRAINT data_export_jobs_parts_check CHECK (parts IS NULL OR jsonb_typeof(parts) = 'array');
COMMENT ON COLUMN public.data_export_jobs.kind IS 'Which export: the books, the statements, payroll, the documents or the edit log (POST-A-205).';
COMMENT ON COLUMN public.data_export_jobs.parts IS 'The files of an export kept in parts: [{part, path, bytes, sha256}]. NULL for one made before migration 952.';

-- Which tables hold nothing for one client, asked once. An export reads some 170 tables for each client and most clients use a third of them; asking each one whether it
-- was empty was a request apiece, minutes for a firm of any size. A row with no client counts, because a file may carry the firm's own beside the client's.
CREATE OR REPLACE FUNCTION public.tables_empty_for_client(p_firm_id uuid, p_client_id uuid)
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE
  v_empty jsonb := '[]'::jsonb;
  v_holds boolean;
  t       record;
BEGIN
  IF p_firm_id IS NULL OR p_client_id IS NULL THEN
    RAISE EXCEPTION 'a firm and a client are needed';
  END IF;
  FOR t IN
    SELECT c.relname FROM pg_class c
     WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
       AND 2 = (SELECT count(*) FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname IN ('firm_id', 'client_id') AND a.atttypid = 'uuid'::regtype AND NOT a.attisdropped)
     ORDER BY c.relname
  LOOP
    EXECUTE format('SELECT EXISTS (SELECT 1 FROM public.%I WHERE firm_id = $1 AND (client_id = $2 OR client_id IS NULL))', t.relname) INTO v_holds USING p_firm_id, p_client_id;
    IF NOT v_holds THEN
      v_empty := v_empty || to_jsonb(t.relname::text);
    END IF;
  END LOOP;
  RETURN v_empty;
END;
$function$;
REVOKE ALL ON FUNCTION public.tables_empty_for_client(uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.tables_empty_for_client(uuid, uuid) TO service_role;

CREATE OR REPLACE FUNCTION public.firm_stored_files(p_firm_id uuid, p_client_id uuid DEFAULT NULL, p_after text DEFAULT NULL, p_limit integer DEFAULT 1000)
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE
  v_files jsonb := '[]'::jsonb;
BEGIN
  IF p_firm_id IS NULL THEN
    RAISE EXCEPTION 'a firm is needed';
  END IF;
  IF p_client_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = p_client_id AND c.firm_id = p_firm_id) THEN
    RETURN v_files;
  END IF;
  IF to_regclass('storage.objects') IS NULL THEN
    RETURN v_files;
  END IF;
  EXECUTE $q$
    SELECT coalesce(jsonb_agg(to_jsonb(f) ORDER BY f.key), '[]'::jsonb) FROM (
      SELECT o.bucket_id || '/' || o.name AS key, o.bucket_id AS bucket, o.name
        FROM storage.objects o
       WHERE ($3 IS NULL OR o.bucket_id || '/' || o.name > $3)
         AND o.bucket_id <> 'data-exports'
         AND CASE WHEN $2 IS NULL THEN o.name LIKE 'logos/' || $1 || '/%'
                  ELSE o.name LIKE $1 || '/' || $2 || '/%' OR o.name LIKE 'shared_reports/' || $2 || '/%' END
       ORDER BY 1 LIMIT $4) f
  $q$ INTO v_files USING p_firm_id::text, p_client_id::text, p_after, least(greatest(p_limit, 1), 1000);
  RETURN v_files;
END;
$function$;
REVOKE ALL ON FUNCTION public.firm_stored_files(uuid, uuid, text, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.firm_stored_files(uuid, uuid, text, integer) TO service_role;

CREATE OR REPLACE FUNCTION public.firm_edit_log(p_firm_id uuid, p_after_at timestamptz DEFAULT NULL, p_after_id uuid DEFAULT NULL, p_limit integer DEFAULT 1000)
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE
  v_rows    jsonb;
  v_clients jsonb := '{}'::jsonb;   -- the log row's id -> the client found for it
  v_found   jsonb;
  t         record;
BEGIN
  IF p_firm_id IS NULL THEN
    RAISE EXCEPTION 'a firm is needed';
  END IF;
  SELECT coalesce(jsonb_agg(to_jsonb(p) ORDER BY p.created_at, p.id), '[]'::jsonb) INTO v_rows FROM (
    SELECT a.id, a.created_at, a.actor_id, a.actor_email, a.entity_type, a.entity_id, a.action, a.old_data, a.new_data, a.metadata,
           coalesce(nullif(a.new_data->>'client_id', ''), nullif(a.old_data->>'client_id', ''), nullif(a.metadata->>'client_id', ''),
                    CASE WHEN a.entity_type = 'client' THEN a.entity_id END) AS client_id
      FROM public.audit_log a
     WHERE a.firm_id = p_firm_id
       AND (p_after_at IS NULL OR (a.created_at, a.id) > (p_after_at, p_after_id))
     ORDER BY a.created_at, a.id
     LIMIT least(greatest(p_limit, 1), 1000)) p;

  -- A line names its entry.
  SELECT coalesce(jsonb_object_agg(r->>'id', e.client_id), '{}'::jsonb) INTO v_found
    FROM jsonb_array_elements(v_rows) r
    JOIN public.journal_entries e ON e.id::text = coalesce(r->'new_data'->>'journal_entry_id', r->'old_data'->>'journal_entry_id') AND e.firm_id = p_firm_id
   WHERE r->>'client_id' IS NULL AND r->>'entity_type' = 'journal_line' AND e.client_id IS NOT NULL;
  v_clients := v_clients || v_found;

  -- The record itself, in the table its kind is named for. The names are the ones `audit_capture` and the API write.
  FOR t IN
    SELECT k.kind, c.relname
      FROM (SELECT DISTINCT r->>'entity_type' AS kind FROM jsonb_array_elements(v_rows) r WHERE r->>'client_id' IS NULL) k
      JOIN pg_class c ON c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' AND c.relname IN (
             k.kind, k.kind || 's', regexp_replace(k.kind, 'y$', 'ies'), 'client_' || k.kind || 's',
             CASE k.kind WHEN 'account' THEN 'chart_of_accounts' WHEN 'compliance' THEN 'compliance_calendar' WHEN 'bank_reconciliation' THEN 'bank_reconciliations' END)
     WHERE EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'client_id' AND NOT a.attisdropped)
       AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'firm_id' AND a.atttypid = 'uuid'::regtype AND NOT a.attisdropped)
       AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'id' AND a.atttypid = 'uuid'::regtype AND NOT a.attisdropped)
  LOOP
    EXECUTE format($q$
      SELECT coalesce(jsonb_object_agg(r->>'id', x.client_id), '{}'::jsonb)
        FROM jsonb_array_elements($1) r
        JOIN public.%I x ON x.id = CASE WHEN r->>'entity_id' ~ '^[0-9a-fA-F-]{36}$' THEN (r->>'entity_id')::uuid END AND x.firm_id = $2
       WHERE r->>'client_id' IS NULL AND r->>'entity_type' = $3 AND x.client_id IS NOT NULL
    $q$, t.relname) INTO v_found USING v_rows, p_firm_id, t.kind;
    v_clients := v_clients || v_found;
  END LOOP;

  -- A record that is gone: what another row of the log about it said.
  SELECT coalesce(jsonb_object_agg(g.id, g.client_id), '{}'::jsonb) INTO v_found FROM (
    SELECT r->>'id' AS id, (
             SELECT coalesce(nullif(b.new_data->>'client_id', ''), nullif(b.old_data->>'client_id', ''), nullif(b.metadata->>'client_id', ''))
               FROM public.audit_log b
              WHERE b.entity_type = r->>'entity_type' AND b.entity_id = r->>'entity_id' AND b.firm_id = p_firm_id
                AND coalesce(nullif(b.new_data->>'client_id', ''), nullif(b.old_data->>'client_id', ''), nullif(b.metadata->>'client_id', '')) IS NOT NULL
              LIMIT 1) AS client_id
      FROM jsonb_array_elements(v_rows) r
     WHERE r->>'client_id' IS NULL AND r->>'entity_id' IS NOT NULL AND NOT v_clients ? (r->>'id')) g
   WHERE g.client_id IS NOT NULL;
  v_clients := v_clients || v_found;

  SELECT coalesce(jsonb_agg(CASE WHEN r->>'client_id' IS NULL THEN r || jsonb_build_object('client_id', v_clients->(r->>'id')) ELSE r END ORDER BY n), '[]'::jsonb)
    INTO v_rows FROM jsonb_array_elements(v_rows) WITH ORDINALITY AS e(r, n);
  RETURN v_rows;
END;
$function$;
REVOKE ALL ON FUNCTION public.firm_edit_log(uuid, timestamptz, uuid, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.firm_edit_log(uuid, timestamptz, uuid, integer) TO service_role;

COMMIT;
