-- Migration 817: a firm's permanent delete removes the rows that hang from its rows, and names its stored files (POST-A-694).
--
-- WHAT WAS WRONG
--   `platform_purge_firm` (last defined by migration 141) deletes every row that carries the firm's `firm_id` or one of its clients'
--   `client_id`, then the clients, the users and the firm, with foreign keys switched off for its own transaction
--   (`session_replication_role = replica`, which also switches off ON DELETE CASCADE). A table that carries neither column and hangs
--   only from a parent row was never reached: journal lines, invoice, bill and note lines, receipt and payment allocations and
--   payslips among them. Their rows survived the purge, pointing at nothing, so a firm "deleted permanently" left its employees' pay
--   and its books' lines in the database. Found on 8-12-2026 (IST) when the owner asked what a permanent delete removes; none was
--   left at the time (the clean-up of that morning checked every foreign key and found none broken).
--
-- WHAT THIS DOES
--   The body is migration 141's, carried forward whole (the authorisation guard, the two delete loops, the clients, users and firm),
--   with three additions:
--     * BEFORE anything is deleted, the firm's stored files are named from `storage.objects`: every key that starts with the firm's
--       id (the Documents and year-end layouts, `{firm}/{client}/...`), the firm's logo folder (`logos/{firm}/...`) and the shared
--       reports of its clients (`shared_reports/{client}/...`), the layouts `core/storage_door.py` records. They are returned as
--       `files`, for the API to remove through its one storage door once the database purge has committed; SQL does not delete a
--       stored object, since removing the row would leave the file behind.
--     * BEFORE anything is deleted, every foreign key of a table that carries neither `firm_id` nor `client_id` is read, with the
--       rows it already finds broken (almost always none). Those rows are not the firm's to remove and are left as they were.
--     * AFTER the firm is gone, the rows of those tables left pointing at a deleted row are deleted, foreign key by foreign key,
--       pass after pass until a pass removes nothing (a line of a line goes in the second pass). Their count is returned as
--       `dependent_rows_deleted`. More than twelve passes refuses, and the whole purge rolls back with the firm intact.
--   Nothing else changes: the same arguments, the same answer keys (two added), the same SECURITY DEFINER and search path, and
--   EXECUTE for the service role only, restated below.
--
-- WHAT IT DOES NOT DO
--   It does not reach a row of a table that carries `firm_id` or `client_id` (those are the firm's by their own column and the
--   loops remove them), and it does not delete a sign-in account (left on purpose, migration 772) or a platform record
--   (`platform_audit`, `platform_purge_requests`, `closed_account_markers` name the firm in a column the loops do not read).

BEGIN;

CREATE OR REPLACE FUNCTION public.platform_purge_firm(p_firm_id uuid)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $function$
declare
  r            record;
  f            record;
  v_client_ids text[];
  v_client_n   int;
  v_user_n     int;
  v_files      jsonb := '[]'::jsonb;
  v_fk_child   text[] := '{}';
  v_fk_cond    text[] := '{}';
  v_fk_key     text[] := '{}';
  v_broken     text[] := '{}';
  v_found      text[];
  v_cond       text;
  v_n          bigint;
  v_rows       bigint := 0;
  v_pass       int := 0;
  v_progress   boolean;
  i            int;
begin
  -- (2) Defense-in-depth authorization, independent of the SQL EXECUTE grant (migration 141).
  if coalesce(auth.role(), '') <> 'service_role'
     and not exists (
       select 1 from public.platform_admins pa where pa.auth_user_id = auth.uid()
     )
  then
    raise exception 'platform_purge_firm: not authorized — platform administrator required'
      using errcode = '42501';   -- insufficient_privilege
  end if;

  if p_firm_id is null then
    raise exception 'firm id required';
  end if;

  -- Compare ids as text so a *_id column typed as either uuid OR text matches.
  select array(select id::text from clients where firm_id = p_firm_id) into v_client_ids;
  v_client_n := coalesce(array_length(v_client_ids, 1), 0);
  select count(*) into v_user_n from users where firm_id = p_firm_id;

  -- (817) The firm's stored files, named before anything goes. Removed by the API through its storage door after this commits.
  if to_regclass('storage.objects') is not null then
    execute $q$
      select coalesce(jsonb_agg(jsonb_build_object('bucket', o.bucket_id, 'name', o.name) order by o.bucket_id, o.name), '[]'::jsonb)
        from storage.objects o
       where o.name like $1 || '/%'
          or o.name like 'logos/' || $1 || '/%'
          or (o.name like 'shared_reports/%' and split_part(o.name, '/', 2) = any($2))
    $q$ into v_files using p_firm_id::text, v_client_ids;
  end if;

  -- (817) The foreign keys of the tables that carry neither firm_id nor client_id, and the rows each already finds broken.
  for f in
    select con.oid::text as key, con.conrelid::regclass::text as child, con.confrelid::regclass::text as parent,
           (select string_agg(format('ch.%I is not null', a.attname), ' and ')
              from unnest(con.conkey) k join pg_attribute a on a.attrelid = con.conrelid and a.attnum = k) as notnull,
           (select string_agg(format('p.%I = ch.%I', pa.attname, ca.attname), ' and ')
              from unnest(con.conkey, con.confkey) as u(ck, pk)
              join pg_attribute ca on ca.attrelid = con.conrelid and ca.attnum = u.ck
              join pg_attribute pa on pa.attrelid = con.confrelid and pa.attnum = u.pk) as joincond
      from pg_constraint con
      join pg_class cc on cc.oid = con.conrelid
      join pg_namespace ns on ns.oid = cc.relnamespace
     where con.contype = 'f' and ns.nspname = 'public' and cc.relkind = 'r'
       and not exists (select 1 from pg_attribute x
                        where x.attrelid = con.conrelid and x.attnum > 0 and not x.attisdropped
                          and x.attname in ('firm_id', 'client_id'))
  loop
    v_cond := format('%s and not exists (select 1 from %s p where %s)', f.notnull, f.parent, f.joincond);
    v_fk_key := v_fk_key || f.key;
    v_fk_child := v_fk_child || f.child;
    v_fk_cond := v_fk_cond || v_cond;
    execute format('select coalesce(array_agg(%L || ''|'' || ch.ctid::text), ''{}''::text[]) from %s ch where %s', f.key, f.child, v_cond)
       into v_found;
    v_broken := v_broken || v_found;
  end loop;

  set local session_replication_role = 'replica';

  for r in
    select c.table_name from information_schema.columns c
    join information_schema.tables t
      on t.table_schema = c.table_schema and t.table_name = c.table_name and t.table_type = 'BASE TABLE'
    where c.table_schema = 'public' and c.column_name = 'firm_id'
  loop
    execute format('delete from public.%I where firm_id::text = $1', r.table_name) using p_firm_id::text;
  end loop;

  if v_client_n > 0 then
    for r in
      select c.table_name from information_schema.columns c
      join information_schema.tables t
        on t.table_schema = c.table_schema and t.table_name = c.table_name and t.table_type = 'BASE TABLE'
      where c.table_schema = 'public' and c.column_name = 'client_id'
    loop
      execute format('delete from public.%I where client_id::text = any($1)', r.table_name) using v_client_ids;
    end loop;
  end if;

  delete from clients where firm_id = p_firm_id;
  delete from users   where firm_id = p_firm_id;
  delete from firms   where id = p_firm_id;

  -- (817) The rows left pointing at a deleted row, until a pass removes nothing; a row broken before the purge is left alone.
  loop
    v_pass := v_pass + 1;
    v_progress := false;
    if v_pass > 12 then
      raise exception 'platform_purge_firm: rows were still left pointing at deleted rows after 12 passes; nothing was deleted';
    end if;
    for i in 1 .. coalesce(array_length(v_fk_key, 1), 0) loop
      execute format('delete from %s ch where %s and not ((%L || ''|'' || ch.ctid::text) = any($1))',
                     v_fk_child[i], v_fk_cond[i], v_fk_key[i]) using v_broken;
      get diagnostics v_n = row_count;
      if v_n > 0 then
        v_rows := v_rows + v_n;
        v_progress := true;
      end if;
    end loop;
    exit when not v_progress;
  end loop;

  return jsonb_build_object('firm_id', p_firm_id, 'clients_deleted', v_client_n, 'users_deleted', v_user_n,
                            'dependent_rows_deleted', v_rows, 'files', v_files);
end;
$function$;

REVOKE ALL ON FUNCTION public.platform_purge_firm(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.platform_purge_firm(uuid) TO service_role;

COMMIT;
