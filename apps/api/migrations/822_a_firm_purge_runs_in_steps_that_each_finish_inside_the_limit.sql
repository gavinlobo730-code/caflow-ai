-- Migration 822: a firm's permanent delete runs in steps that each finish well inside the database's time limit (POST-A-700).
--
-- WHAT WAS WRONG
--   `platform_purge_firm` (migration 817) does the whole delete in one request: it names the firm's stored files, reads every foreign
--   key of the tables that carry neither `firm_id` nor `client_id` with the rows each already finds broken, deletes from every
--   table that carries the firm or one of its clients, then the clients, users and the firm, then the rows left pointing at a deleted
--   row. On 9-12-2026 at 00:33 (IST) one of two confirmed deletes was stopped by the 8-second limit on a single request, while the
--   broken-row check ran on a server that had just woken, and undone in full; the platform page said only "Internal server error".
--
-- WHAT THIS DOES
--   * `platform_purge_steps` holds a request's work, one row a step: the broken-row check of one foreign key, the delete from one
--     table, the clients, users and firm, and the clean-up of one foreign key in one pass. `platform_purge_broken` holds the rows
--     each foreign key found broken BEFORE anything was deleted, as a hash of the whole row, so the clean-up leaves them as 817 does.
--     Neither carries `firm_id` or `client_id`, so no purge sweeps them; the API's service role alone reads them.
--   * `platform_purge_firm_step(request, budget_ms)` does the work of one request a little at a time. Its first call plans the steps
--     (and names the stored files and the clients, before anything goes); every later call does steps in order, at least one and
--     then more until `budget_ms` has passed (2.5 seconds unless told), each call one transaction with foreign keys and triggers
--     switched off for itself (`session_replication_role = replica`, as 817). After the clients, users and firm go, the tables are
--     swept once more, for a row written while the delete ran. A clean-up pass that removed anything adds the next pass; a
--     thirteenth is refused, as 817's was. Each call records on the request how far it got (`progress`, `last_step_at`) and answers
--     the same, with 817's answer keys once every step is done.
--   * A request may now be `running`. A request that stopped before any step deleted anything is planned afresh when it is confirmed
--     again (its confirmation is newer than its plan); one that deleted something is carried on from where it stopped.
--   * At most one open request a firm: the unique index covers `waiting`, `running` and `failed`, since a part-done delete is open.
--
-- WHAT IT DOES NOT DO
--   `platform_purge_firm` is left as 817 defined it (nothing calls it once the API calls the steps). A step that fails undoes only
--   itself: what earlier steps deleted stays deleted, and the API says so in words and offers to carry on.
--
-- Idempotent. Reversible: 822_..._rollback.sql drops the two tables and the function and restores 792's constraints and index.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.platform_purge_requests
    ADD COLUMN IF NOT EXISTS progress     JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS last_step_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS failure      TEXT,
    ADD COLUMN IF NOT EXISTS client_ids   TEXT[],
    ADD COLUMN IF NOT EXISTS files        JSONB;

ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_status_check;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_status_check
    CHECK (status IN ('waiting', 'running', 'cancelled', 'wiped', 'failed'));
ALTER TABLE public.platform_purge_requests DROP CONSTRAINT IF EXISTS platform_purge_requests_confirm_is_whole;
ALTER TABLE public.platform_purge_requests ADD CONSTRAINT platform_purge_requests_confirm_is_whole
    CHECK ((status IN ('running', 'wiped', 'failed')) = (confirmed_at IS NOT NULL AND confirmed_by_auth_id IS NOT NULL));

DROP INDEX IF EXISTS public.uq_platform_purge_requests_one_waiting_per_firm;
CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_purge_requests_one_open_per_firm
    ON public.platform_purge_requests (target_firm_id) WHERE status IN ('waiting', 'running', 'failed');

CREATE TABLE IF NOT EXISTS public.platform_purge_steps (
    request_id   UUID NOT NULL REFERENCES public.platform_purge_requests (id),
    seq          INT  NOT NULL,
    kind         TEXT NOT NULL,
    pass         INT  NOT NULL DEFAULT 1,
    target       TEXT,
    cond         TEXT,
    fk_key       TEXT,
    done         BOOLEAN NOT NULL DEFAULT false,
    rows_deleted BIGINT  NOT NULL DEFAULT 0,
    PRIMARY KEY (request_id, seq),
    CONSTRAINT platform_purge_steps_kind_check CHECK (kind IN ('broken', 'firm', 'client', 'core', 'dependent'))
);

CREATE TABLE IF NOT EXISTS public.platform_purge_broken (
    request_id UUID NOT NULL REFERENCES public.platform_purge_requests (id),
    fk_key     TEXT NOT NULL,
    row_hash   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_platform_purge_broken ON public.platform_purge_broken (request_id, fk_key, row_hash);

COMMENT ON TABLE public.platform_purge_steps IS
  'POST-A-700, migration 822. The steps of one permanent delete, done a few at a time by platform_purge_firm_step so no request '
  'meets the time limit. No firm_id or client_id, so no purge sweeps it. The API''s service role alone reads it.';
COMMENT ON TABLE public.platform_purge_broken IS
  'POST-A-700, migration 822. The rows each foreign key found broken before a permanent delete removed anything, as md5 of the '
  'whole row, so the delete''s clean-up leaves them as migration 817 did.';

ALTER TABLE public.platform_purge_steps  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.platform_purge_broken ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.platform_purge_steps  FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.platform_purge_broken FROM PUBLIC, anon, authenticated;
GRANT SELECT ON public.platform_purge_steps, public.platform_purge_broken TO service_role;

CREATE OR REPLACE FUNCTION public.platform_purge_firm_step(p_request_id uuid, p_budget_ms int DEFAULT 2500)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'public', 'pg_catalog'
AS $function$
declare
  v_req        public.platform_purge_requests%rowtype;
  v_step       public.platform_purge_steps%rowtype;
  r            record;
  f            record;
  v_firm       uuid;
  v_clients    text[];
  v_files      jsonb := '[]'::jsonb;
  v_seq        int := 0;
  v_n          bigint;
  v_did        int := 0;
  v_deleted    boolean;
  v_pass_rows  bigint;
  v_total      int;
  v_done_n     int;
  v_rows       bigint;
  v_dep_rows   bigint;
  v_answer     jsonb;
begin
  -- The same guard as platform_purge_firm (migrations 141 and 817), independent of the EXECUTE grant.
  if coalesce(auth.role(), '') <> 'service_role'
     and not exists (select 1 from public.platform_admins pa where pa.auth_user_id = auth.uid())
  then
    raise exception 'platform_purge_firm_step: not authorized — platform administrator required' using errcode = '42501';
  end if;

  select * into v_req from public.platform_purge_requests where id = p_request_id for update;
  if not found then
    raise exception 'platform_purge_firm_step: no such request';
  end if;
  if v_req.status <> 'running' then
    raise exception 'platform_purge_firm_step: the request is not running (it is %)', v_req.status;
  end if;
  v_firm := v_req.target_firm_id;

  select exists (select 1 from public.platform_purge_steps s
                  where s.request_id = p_request_id and s.done and s.kind <> 'broken')
    into v_deleted;

  -- Plan, on the first call or when a confirmation newer than the plan follows an attempt that deleted nothing.
  if not v_deleted
     and (not exists (select 1 from public.platform_purge_steps s where s.request_id = p_request_id)
          or coalesce((v_req.progress ->> 'planned_for')::timestamptz, '-infinity'::timestamptz) < v_req.confirmed_at)
  then
    delete from public.platform_purge_steps  where request_id = p_request_id;
    delete from public.platform_purge_broken where request_id = p_request_id;

    select array(select id::text from public.clients where firm_id = v_firm) into v_clients;

    if to_regclass('storage.objects') is not null then
      execute $q$
        select coalesce(jsonb_agg(jsonb_build_object('bucket', o.bucket_id, 'name', o.name) order by o.bucket_id, o.name), '[]'::jsonb)
          from storage.objects o
         where o.name like $1 || '/%'
            or o.name like 'logos/' || $1 || '/%'
            or (o.name like 'shared_reports/%' and split_part(o.name, '/', 2) = any($2))
      $q$ into v_files using v_firm::text, v_clients;
    end if;

    -- The foreign keys of the tables that carry neither firm_id nor client_id (817's list), each a broken-row check now.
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
         and cc.relname not like 'platform\_purge\_%'
         and not exists (select 1 from pg_attribute x
                          where x.attrelid = con.conrelid and x.attnum > 0 and not x.attisdropped
                            and x.attname in ('firm_id', 'client_id'))
       order by con.conrelid::regclass::text, con.oid
    loop
      v_seq := v_seq + 1;
      insert into public.platform_purge_steps (request_id, seq, kind, pass, target, cond, fk_key)
      values (p_request_id, v_seq, 'broken', 1, f.child,
              format('%s and not exists (select 1 from %s p where %s)', f.notnull, f.parent, f.joincond), f.key);
    end loop;

    -- The tables that carry the firm, then those that carry one of its clients; the core; then both again (pass 2), for a row
    -- written while the delete ran; then the clean-up's first pass.
    for r in
      select c.table_name from information_schema.columns c
      join information_schema.tables t
        on t.table_schema = c.table_schema and t.table_name = c.table_name and t.table_type = 'BASE TABLE'
      where c.table_schema = 'public' and c.column_name = 'firm_id'
      order by c.table_name
    loop
      v_seq := v_seq + 1;
      insert into public.platform_purge_steps (request_id, seq, kind, pass, target) values (p_request_id, v_seq, 'firm', 1, r.table_name);
    end loop;
    if coalesce(array_length(v_clients, 1), 0) > 0 then
      for r in
        select c.table_name from information_schema.columns c
        join information_schema.tables t
          on t.table_schema = c.table_schema and t.table_name = c.table_name and t.table_type = 'BASE TABLE'
        where c.table_schema = 'public' and c.column_name = 'client_id'
        order by c.table_name
      loop
        v_seq := v_seq + 1;
        insert into public.platform_purge_steps (request_id, seq, kind, pass, target) values (p_request_id, v_seq, 'client', 1, r.table_name);
      end loop;
    end if;
    v_seq := v_seq + 1;
    insert into public.platform_purge_steps (request_id, seq, kind, pass) values (p_request_id, v_seq, 'core', 1);
    insert into public.platform_purge_steps (request_id, seq, kind, pass, target)
      select p_request_id, v_seq + row_number() over (order by s.seq), s.kind, 2, s.target
        from public.platform_purge_steps s
       where s.request_id = p_request_id and s.kind in ('firm', 'client');
    select max(seq) into v_seq from public.platform_purge_steps where request_id = p_request_id;
    insert into public.platform_purge_steps (request_id, seq, kind, pass, target, cond, fk_key)
      select p_request_id, v_seq + row_number() over (order by s.seq), 'dependent', 1, s.target, s.cond, s.fk_key
        from public.platform_purge_steps s
       where s.request_id = p_request_id and s.kind = 'broken';

    update public.platform_purge_requests
       set client_ids = v_clients, files = v_files,
           progress = jsonb_build_object('planned_for', v_req.confirmed_at,
                                         'clients', coalesce(array_length(v_clients, 1), 0),
                                         'users', (select count(*) from public.users where firm_id = v_firm))
     where id = p_request_id;
    select * into v_req from public.platform_purge_requests where id = p_request_id;
    v_did := -1;   -- this call planned; it does no step, so the planning alone is what it spent
  end if;

  set local session_replication_role = 'replica';
  v_clients := coalesce(v_req.client_ids, '{}');

  while v_did >= 0 loop
    select * into v_step from public.platform_purge_steps
     where request_id = p_request_id and not done order by seq limit 1;
    exit when not found;
    exit when v_did > 0 and clock_timestamp() - statement_timestamp() > make_interval(secs => p_budget_ms / 1000.0);

    v_n := 0;
    if v_step.kind = 'broken' then
      execute format('insert into public.platform_purge_broken (request_id, fk_key, row_hash) '
                     'select $1, $2, md5(ch::text) from %s ch where %s', v_step.target, v_step.cond)
        using p_request_id, v_step.fk_key;
    elsif v_step.kind = 'firm' then
      execute format('delete from public.%I where firm_id::text = $1', v_step.target) using v_firm::text;
      get diagnostics v_n = row_count;
    elsif v_step.kind = 'client' then
      execute format('delete from public.%I where client_id::text = any($1)', v_step.target) using v_clients;
      get diagnostics v_n = row_count;
    elsif v_step.kind = 'core' then
      delete from public.clients where firm_id = v_firm;
      get diagnostics v_n = row_count;
      delete from public.users where firm_id = v_firm;
      delete from public.firms where id = v_firm;
    elsif v_step.kind = 'dependent' then
      execute format('delete from %s ch where %s and not exists (select 1 from public.platform_purge_broken b '
                     'where b.request_id = $1 and b.fk_key = $2 and b.row_hash = md5(ch::text))', v_step.target, v_step.cond)
        using p_request_id, v_step.fk_key;
      get diagnostics v_n = row_count;
    end if;

    update public.platform_purge_steps set done = true, rows_deleted = v_n
     where request_id = p_request_id and seq = v_step.seq;
    v_did := v_did + 1;

    -- The last step of a clean-up pass: a pass that removed anything adds the next; a thirteenth is refused, as 817's was.
    if v_step.kind = 'dependent'
       and not exists (select 1 from public.platform_purge_steps s
                        where s.request_id = p_request_id and s.kind = 'dependent' and s.pass = v_step.pass and not s.done)
    then
      select coalesce(sum(rows_deleted), 0) into v_pass_rows from public.platform_purge_steps
       where request_id = p_request_id and kind = 'dependent' and pass = v_step.pass;
      if v_pass_rows > 0 then
        if v_step.pass >= 12 then
          raise exception 'platform_purge_firm_step: rows were still left pointing at deleted rows after 12 passes';
        end if;
        select max(seq) into v_seq from public.platform_purge_steps where request_id = p_request_id;
        insert into public.platform_purge_steps (request_id, seq, kind, pass, target, cond, fk_key)
          select p_request_id, v_seq + row_number() over (order by s.seq), 'dependent', v_step.pass + 1, s.target, s.cond, s.fk_key
            from public.platform_purge_steps s
           where s.request_id = p_request_id and s.kind = 'dependent' and s.pass = v_step.pass;
      end if;
    end if;
  end loop;

  select count(*), count(*) filter (where done), coalesce(sum(rows_deleted), 0),
         coalesce(sum(rows_deleted) filter (where kind = 'dependent'), 0),
         bool_or(done and kind <> 'broken')
    into v_total, v_done_n, v_rows, v_dep_rows, v_deleted
    from public.platform_purge_steps where request_id = p_request_id;

  v_answer := jsonb_build_object('done', v_total > 0 and v_done_n = v_total, 'steps_done', v_done_n, 'steps_total', v_total,
                                 'rows_deleted', v_rows, 'deleted_any', coalesce(v_deleted, false));
  update public.platform_purge_requests
     set progress = coalesce(progress, '{}'::jsonb) || v_answer, last_step_at = now()
   where id = p_request_id;

  if v_total > 0 and v_done_n = v_total then
    v_answer := v_answer || jsonb_build_object(
      'firm_id', v_firm, 'clients_deleted', coalesce((v_req.progress ->> 'clients')::int, 0),
      'users_deleted', coalesce((v_req.progress ->> 'users')::int, 0),
      'dependent_rows_deleted', v_dep_rows, 'files', coalesce(v_req.files, '[]'::jsonb));
  end if;
  return v_answer;
end;
$function$;

REVOKE ALL ON FUNCTION public.platform_purge_firm_step(uuid, int) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.platform_purge_firm_step(uuid, int) TO service_role;

-- ── what must hold ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
DO $$
DECLARE
    t text;
    r text;
BEGIN
    FOREACH t IN ARRAY ARRAY['platform_purge_steps', 'platform_purge_broken'] LOOP
        IF EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = t AND column_name IN ('firm_id', 'client_id')) THEN
            RAISE EXCEPTION 'migration 822: % carries firm_id or client_id, which a purge would sweep', t;
        END IF;
        FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
            IF has_table_privilege(r, 'public.' || t, 'SELECT') OR has_table_privilege(r, 'public.' || t, 'INSERT') THEN
                RAISE EXCEPTION 'migration 822: % may read or write %', r, t;
            END IF;
        END LOOP;
    END LOOP;
    IF has_function_privilege('authenticated', 'public.platform_purge_firm_step(uuid, integer)', 'EXECUTE') THEN
        RAISE EXCEPTION 'migration 822: a signed-in session may run platform_purge_firm_step';
    END IF;
END $$;

COMMIT;
