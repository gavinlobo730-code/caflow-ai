-- Migration 974: a month opened for a GSTR-1A, and the GSTR-1A once it is filed (POST-B-097).
--
-- WHAT WAS MISSING. The proviso to CGST rule 59(1) (Notification 12/2024-Central Tax, in force 10-07-2024) lets a person correct or add to a filed GSTR-1 in FORM GSTR-1A until the
-- GSTR-3B of the same period is filed. The product knew of the form and could neither prepare one, nor be told one was filed, nor let the missed invoice into the books: a filed
-- GSTR-1 closes its month to sales documents (`period_lock_reason`).
--
-- WHAT THIS IS. One row for each time a month is opened for one. `open`: a Manager has opened it, so its sales documents may be entered and corrected although the GSTR-1 is filed
-- (`services/period_lock_service.py` reads it; a filed GSTR-3B closes the month whatever this says). `filed`: the CA filed it on the portal and recorded it here, with the entries
-- made and the GSTR-1 as the two leave it, which is what later months are compared with. `closed`: opened and not used.
--
-- ONE A PERIOD. GSTN's FAQs: a GSTR-1A "can be filed only once for a particular tax period". The partial index holds one open or filed row for a registration's period.
--
-- Additive and idempotent. Rollback: 974_..._rollback.sql.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.gstr1a_statements (
  id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id       UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  -- The return's own key, MMYYYY; a quarter is its key month, as gstr1_returns keeps it. The days it covers are beside it, for the lock.
  period        TEXT        NOT NULL,
  period_start  DATE        NOT NULL,
  period_end    DATE        NOT NULL,
  gstin         TEXT        NOT NULL,
  status        TEXT        NOT NULL DEFAULT 'open',
  opened_by     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  opened_at     TIMESTAMPTZ,
  -- Of a filed one.
  arn           TEXT,
  filed_on      DATE,
  entries       JSONB,
  as_amended    JSONB,
  recorded_by   UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  recorded_at   TIMESTAMPTZ,
  -- Of one opened and not used.
  closed_by     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  closed_at     TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT gstr1a_statements_period CHECK (period ~ '^(0[1-9]|1[0-2])20[0-9]{2}$' AND period_end >= period_start),
  CONSTRAINT gstr1a_statements_status CHECK (status IN ('open', 'filed', 'closed')),
  CONSTRAINT gstr1a_statements_filed_is_whole CHECK (status <> 'filed' OR (arn IS NOT NULL AND filed_on IS NOT NULL AND entries IS NOT NULL AND as_amended IS NOT NULL)),
  CONSTRAINT gstr1a_statements_only_filed_has_a_number CHECK (status = 'filed' OR (arn IS NULL AND filed_on IS NULL AND entries IS NULL AND as_amended IS NULL)),
  CONSTRAINT gstr1a_statements_in_force CHECK (filed_on IS NULL OR filed_on >= DATE '2024-07-10')
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_gstr1a_statements_one_a_period ON public.gstr1a_statements (client_id, period, gstin) WHERE status IN ('open', 'filed');
CREATE INDEX IF NOT EXISTS idx_gstr1a_statements_client ON public.gstr1a_statements (firm_id, client_id, status);
COMMENT ON TABLE public.gstr1a_statements IS
  'POST-B-097, migration 974. A month opened for FORM GSTR-1A, and the form once filed on the portal and recorded here. Written by the API only. An open row lets the month''s '
  'sales documents be entered after its GSTR-1 is filed; a filed one carries the GSTR-1 as amended, which later months are compared with.';

ALTER TABLE public.gstr1a_statements ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "gstr1a_statements_firm_isolation" ON public.gstr1a_statements;
CREATE POLICY "gstr1a_statements_firm_isolation" ON public.gstr1a_statements
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "gstr1a_statements_assignment_scope" ON public.gstr1a_statements;
CREATE POLICY "gstr1a_statements_assignment_scope" ON public.gstr1a_statements
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "gstr1a_statements_internal_partner_only" ON public.gstr1a_statements;
CREATE POLICY "gstr1a_statements_internal_partner_only" ON public.gstr1a_statements
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "gstr1a_statements_ro_insert" ON public.gstr1a_statements;
CREATE POLICY "gstr1a_statements_ro_insert" ON public.gstr1a_statements
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gstr1a_statements_ro_update" ON public.gstr1a_statements;
CREATE POLICY "gstr1a_statements_ro_update" ON public.gstr1a_statements
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gstr1a_statements_ro_delete" ON public.gstr1a_statements;
CREATE POLICY "gstr1a_statements_ro_delete" ON public.gstr1a_statements
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

-- The project grants everything on a new table to service_role by default: taken away first, so what follows is all it holds.
REVOKE ALL ON public.gstr1a_statements FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON public.gstr1a_statements TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gstr1a_statements');
    PERFORM public.guard_member_firm('public.gstr1a_statements');
END $$;

COMMIT;
