-- Migration 996: groups and sub-groups of accounts, to any depth, made by the CA (POST-B-189).
--
-- WHAT WAS WRONG
--
-- A chart of accounts was a flat list with two words on each account (`parent_group`, `sub_group`) that no report added up. A CA who keeps books in Tally reads a trial balance by its
-- groups, so a client brought over lost the shape they knew it by.
--
-- WHAT THIS DOES
--
-- 1. `chart_groups`: a client's groups, each of one kind of account and, where it is a sub-group, under another of the same client and the same kind. The key says so.
-- 2. `chart_group_accounts`: the group each account is in, for this client. A firm-level account can be in one client's group and in none of another's.
--
-- NO REPORT THE LAW SETS READS EITHER. The Schedule III lines come from each account's own mapping, as before.
--
-- WHO MAY TOUCH THE TABLES: the API alone, which asks the person's accounting permission and the client.

BEGIN;

CREATE TABLE IF NOT EXISTS public.chart_groups (
  id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id    UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id  UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  name       TEXT        NOT NULL,
  kind       TEXT        NOT NULL,
  parent_id  UUID,
  -- What made it: a person, the chart's own headings, or a Tally import. Undoing an import takes away only the empty groups it made.
  made_by    TEXT        NOT NULL DEFAULT 'person',
  updated_by UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT chart_groups_name CHECK (char_length(btrim(name)) BETWEEN 1 AND 120),
  CONSTRAINT chart_groups_kind CHECK (kind IN ('Asset', 'Liability', 'Equity', 'Revenue', 'Expense')),
  CONSTRAINT chart_groups_made_by CHECK (made_by IN ('person', 'headings', 'tally')),
  CONSTRAINT chart_groups_not_under_itself CHECK (parent_id IS NULL OR parent_id <> id),
  CONSTRAINT chart_groups_id_client_kind UNIQUE (id, client_id, kind),
  CONSTRAINT chart_groups_id_client UNIQUE (id, client_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_chart_groups_one_name_a_place
  ON public.chart_groups (client_id, kind, COALESCE(parent_id, '00000000-0000-0000-0000-000000000000'::uuid), lower(btrim(name)));
CREATE INDEX IF NOT EXISTS idx_chart_groups_client ON public.chart_groups (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_chart_groups_parent ON public.chart_groups (parent_id);

CREATE TABLE IF NOT EXISTS public.chart_group_accounts (
  id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id    UUID        NOT NULL REFERENCES public.firms(id)             ON DELETE CASCADE,
  client_id  UUID        NOT NULL REFERENCES public.clients(id)           ON DELETE CASCADE,
  account_id UUID        NOT NULL REFERENCES public.chart_of_accounts(id) ON DELETE CASCADE,
  group_id   UUID        NOT NULL,
  updated_by UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT chart_group_accounts_one_group_an_account UNIQUE (client_id, account_id)
);
CREATE INDEX IF NOT EXISTS idx_chart_group_accounts_group ON public.chart_group_accounts (group_id);
CREATE INDEX IF NOT EXISTS idx_chart_group_accounts_client ON public.chart_group_accounts (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_chart_group_accounts_account ON public.chart_group_accounts (account_id);

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chart_groups_under_its_own_kind') THEN
    ALTER TABLE public.chart_groups
      ADD CONSTRAINT chart_groups_under_its_own_kind FOREIGN KEY (parent_id, client_id, kind) REFERENCES public.chart_groups (id, client_id, kind);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chart_group_accounts_own_client') THEN
    ALTER TABLE public.chart_group_accounts
      ADD CONSTRAINT chart_group_accounts_own_client FOREIGN KEY (group_id, client_id) REFERENCES public.chart_groups (id, client_id) ON DELETE CASCADE;
  END IF;
END $$;

COMMENT ON TABLE public.chart_groups IS 'POST-B-189, migration 996. A client''s own groups of accounts. Each holds one kind of account and may be under another of that kind.';
COMMENT ON TABLE public.chart_group_accounts IS 'POST-B-189, migration 996. The group an account is in, for one client. No row is an account in no group.';

ALTER TABLE public.chart_groups ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "chart_groups_firm_isolation" ON public.chart_groups;
CREATE POLICY "chart_groups_firm_isolation" ON public.chart_groups
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "chart_groups_assignment_scope" ON public.chart_groups;
CREATE POLICY "chart_groups_assignment_scope" ON public.chart_groups
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "chart_groups_internal_partner_only" ON public.chart_groups;
CREATE POLICY "chart_groups_internal_partner_only" ON public.chart_groups
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "chart_groups_ro_insert" ON public.chart_groups;
CREATE POLICY "chart_groups_ro_insert" ON public.chart_groups
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "chart_groups_ro_update" ON public.chart_groups;
CREATE POLICY "chart_groups_ro_update" ON public.chart_groups
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "chart_groups_ro_delete" ON public.chart_groups;
CREATE POLICY "chart_groups_ro_delete" ON public.chart_groups
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.chart_groups FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.chart_groups TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.chart_groups');
    PERFORM public.guard_member_firm('public.chart_groups');
END $$;

ALTER TABLE public.chart_group_accounts ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "chart_group_accounts_firm_isolation" ON public.chart_group_accounts;
CREATE POLICY "chart_group_accounts_firm_isolation" ON public.chart_group_accounts
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "chart_group_accounts_assignment_scope" ON public.chart_group_accounts;
CREATE POLICY "chart_group_accounts_assignment_scope" ON public.chart_group_accounts
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "chart_group_accounts_internal_partner_only" ON public.chart_group_accounts;
CREATE POLICY "chart_group_accounts_internal_partner_only" ON public.chart_group_accounts
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "chart_group_accounts_ro_insert" ON public.chart_group_accounts;
CREATE POLICY "chart_group_accounts_ro_insert" ON public.chart_group_accounts
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "chart_group_accounts_ro_update" ON public.chart_group_accounts;
CREATE POLICY "chart_group_accounts_ro_update" ON public.chart_group_accounts
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "chart_group_accounts_ro_delete" ON public.chart_group_accounts;
CREATE POLICY "chart_group_accounts_ro_delete" ON public.chart_group_accounts
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.chart_group_accounts FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.chart_group_accounts TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.chart_group_accounts');
    PERFORM public.guard_member_firm('public.chart_group_accounts');
END $$;

DO $$
BEGIN
    PERFORM public.guard_ledger_account('public.chart_group_accounts', 'account_id');
END $$;

COMMIT;
