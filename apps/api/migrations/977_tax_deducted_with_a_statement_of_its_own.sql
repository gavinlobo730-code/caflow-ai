-- 977: the tax a payer deducts on property, rent, a large contract or a virtual digital asset, and the statement filed with it (POST-A-592).
--
-- A buyer of property, and an individual or a HUF paying rent, a contractor, a professional or for a virtual digital asset, deducts with no TAN and files a
-- challan-cum-statement of its own (Forms 26QB, 26QC, 26QD and 26QE of the 1962 Rules; Form No. 141 of the 2026 Rules, rules 218(3) and 219(5)). It is not on the
-- quarterly statement and not in the monthly challan, so it is not a row of `tds_deductions`: that register's `return_type` has no value for it.
--
-- ONE ROW A STATEMENT AND ONE A PERSON PAID. A person paid is a row of their own so that the answer to a person who asks what is held about them can find them.
-- What each kind of payment asks is `facts` and `particulars`, typed by the API's models; the tax is worked out from them on every read until the statement is
-- recorded as filed, and `figures` then keeps what was filed.
--
-- WRITTEN BY THE API ONLY, with its privileged client. `save_tds_challan_statement` writes the statement and its people in one transaction and refuses one already filed.

BEGIN;

CREATE TABLE IF NOT EXISTS public.tds_challan_statements (
  id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id             UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id           UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  kind                TEXT        NOT NULL,
  -- The day of the credit or the payment, whichever came first: it decides the Act, the rate and the year.
  event_on            DATE        NOT NULL,
  -- NULL: not deducted yet, or not said.
  deducted_on         DATE,
  facts               JSONB       NOT NULL DEFAULT '{}'::jsonb,
  status              TEXT        NOT NULL DEFAULT 'draft',
  acknowledgement_no  TEXT,
  filed_on            DATE,
  paid_on             DATE,
  bsr_code            TEXT,
  challan_serial      TEXT,
  -- What was filed: the tax, the interest and the fee, and each person's, as they stood. NULL on a draft.
  figures             JSONB,
  created_by          UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_by          UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT tds_challan_statements_kind CHECK (kind IN ('property', 'rent', 'contract', 'virtual_asset', 'property_non_resident')),
  CONSTRAINT tds_challan_statements_status CHECK (status IN ('draft', 'filed')),
  CONSTRAINT tds_challan_statements_days CHECK (deducted_on IS NULL OR deducted_on >= event_on),
  CONSTRAINT tds_challan_statements_facts CHECK (jsonb_typeof(facts) = 'object'),
  -- A filed statement says what the portal gave it, and what was filed.
  CONSTRAINT tds_challan_statements_filed CHECK (status <> 'filed' OR (length(btrim(coalesce(acknowledgement_no, ''))) > 0 AND filed_on IS NOT NULL AND paid_on IS NOT NULL
                                                    AND deducted_on IS NOT NULL AND figures IS NOT NULL)),
  CONSTRAINT tds_challan_statements_paid CHECK (paid_on IS NULL OR deducted_on IS NULL OR paid_on >= deducted_on)
);
CREATE INDEX IF NOT EXISTS idx_tds_challan_statements_client ON public.tds_challan_statements (firm_id, client_id, event_on DESC);
COMMENT ON TABLE public.tds_challan_statements IS
  'POST-A-592, migration 977. Tax deducted with a challan-cum-statement of its own (Form 26QB, 26QC, 26QD, 26QE; Form 141 from 1 April 2026). Prepared here, filed by the payer on the portal.';

ALTER TABLE public.tds_challan_statements ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "tds_challan_statements_firm_isolation" ON public.tds_challan_statements;
CREATE POLICY "tds_challan_statements_firm_isolation" ON public.tds_challan_statements
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "tds_challan_statements_assignment_scope" ON public.tds_challan_statements;
CREATE POLICY "tds_challan_statements_assignment_scope" ON public.tds_challan_statements
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "tds_challan_statements_internal_partner_only" ON public.tds_challan_statements;
CREATE POLICY "tds_challan_statements_internal_partner_only" ON public.tds_challan_statements
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "tds_challan_statements_ro_insert" ON public.tds_challan_statements;
CREATE POLICY "tds_challan_statements_ro_insert" ON public.tds_challan_statements
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "tds_challan_statements_ro_update" ON public.tds_challan_statements;
CREATE POLICY "tds_challan_statements_ro_update" ON public.tds_challan_statements
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "tds_challan_statements_ro_delete" ON public.tds_challan_statements;
CREATE POLICY "tds_challan_statements_ro_delete" ON public.tds_challan_statements
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.tds_challan_statements FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.tds_challan_statements TO service_role;

CREATE TABLE IF NOT EXISTS public.tds_challan_statement_payees (
  id                    UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id               UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id             UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  statement_id          UUID        NOT NULL REFERENCES public.tds_challan_statements(id) ON DELETE CASCADE,
  position              INTEGER     NOT NULL,
  name                  TEXT        NOT NULL,
  pan                   TEXT,
  pan_state             TEXT        NOT NULL,
  email                 TEXT,
  phone                 TEXT,
  address               TEXT,
  -- Their share of the rent or the price, in basis points. NULL where the form asks for none.
  share_bps             INTEGER,
  certificate_no        TEXT,
  certificate_rate_bps  INTEGER,
  particulars           JSONB       NOT NULL DEFAULT '{}'::jsonb,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT tds_challan_statement_payees_position CHECK (position > 0),
  CONSTRAINT tds_challan_statement_payees_name CHECK (char_length(btrim(name)) BETWEEN 1 AND 200),
  CONSTRAINT tds_challan_statement_payees_pan CHECK (pan_state IN ('valid', 'missing', 'inoperative') AND (pan_state = 'missing') = (pan IS NULL)),
  CONSTRAINT tds_challan_statement_payees_share CHECK (share_bps IS NULL OR share_bps BETWEEN 1 AND 10000),
  CONSTRAINT tds_challan_statement_payees_certificate CHECK (certificate_rate_bps IS NULL OR certificate_rate_bps BETWEEN 0 AND 10000),
  CONSTRAINT tds_challan_statement_payees_particulars CHECK (jsonb_typeof(particulars) = 'object'),
  CONSTRAINT tds_challan_statement_payees_once UNIQUE (statement_id, position)
);
CREATE INDEX IF NOT EXISTS idx_tds_challan_statement_payees_client ON public.tds_challan_statement_payees (firm_id, client_id);
COMMENT ON TABLE public.tds_challan_statement_payees IS
  'POST-A-592, migration 977. The people a statement of `tds_challan_statements` was deducted from: seller, landlord, contractor, broker or professional.';

ALTER TABLE public.tds_challan_statement_payees ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "tds_challan_statement_payees_firm_isolation" ON public.tds_challan_statement_payees;
CREATE POLICY "tds_challan_statement_payees_firm_isolation" ON public.tds_challan_statement_payees
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "tds_challan_statement_payees_assignment_scope" ON public.tds_challan_statement_payees;
CREATE POLICY "tds_challan_statement_payees_assignment_scope" ON public.tds_challan_statement_payees
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "tds_challan_statement_payees_internal_partner_only" ON public.tds_challan_statement_payees;
CREATE POLICY "tds_challan_statement_payees_internal_partner_only" ON public.tds_challan_statement_payees
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "tds_challan_statement_payees_ro_insert" ON public.tds_challan_statement_payees;
CREATE POLICY "tds_challan_statement_payees_ro_insert" ON public.tds_challan_statement_payees
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "tds_challan_statement_payees_ro_update" ON public.tds_challan_statement_payees;
CREATE POLICY "tds_challan_statement_payees_ro_update" ON public.tds_challan_statement_payees
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "tds_challan_statement_payees_ro_delete" ON public.tds_challan_statement_payees;
CREATE POLICY "tds_challan_statement_payees_ro_delete" ON public.tds_challan_statement_payees
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.tds_challan_statement_payees FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.tds_challan_statement_payees TO service_role;

CREATE OR REPLACE FUNCTION public.save_tds_challan_statement(p_firm_id UUID, p_client_id UUID, p_statement_id UUID, p_is_new BOOLEAN, p_statement JSONB, p_payees JSONB, p_by UUID)
RETURNS UUID
LANGUAGE plpgsql SECURITY INVOKER
SET search_path = public, pg_catalog
AS $$
BEGIN
  IF p_is_new THEN
    INSERT INTO tds_challan_statements (id, firm_id, client_id, kind, event_on, deducted_on, facts, created_by, updated_by)
    VALUES (p_statement_id, p_firm_id, p_client_id, p_statement->>'kind', (p_statement->>'event_on')::date, (p_statement->>'deducted_on')::date,
            coalesce(p_statement->'facts', '{}'::jsonb), p_by, p_by);
  ELSE
    UPDATE tds_challan_statements
       SET kind = p_statement->>'kind', event_on = (p_statement->>'event_on')::date, deducted_on = (p_statement->>'deducted_on')::date,
           facts = coalesce(p_statement->'facts', '{}'::jsonb), updated_by = p_by, updated_at = now()
     WHERE id = p_statement_id AND firm_id = p_firm_id AND client_id = p_client_id AND status = 'draft';
    IF NOT FOUND THEN
      RETURN NULL;
    END IF;
    DELETE FROM tds_challan_statement_payees WHERE statement_id = p_statement_id AND firm_id = p_firm_id;
  END IF;
  INSERT INTO tds_challan_statement_payees (firm_id, client_id, statement_id, position, name, pan, pan_state, email, phone, address, share_bps, certificate_no, certificate_rate_bps, particulars)
  SELECT p_firm_id, p_client_id, p_statement_id, ord::integer, e->>'name', e->>'pan', e->>'pan_state', e->>'email', e->>'phone', e->>'address', (e->>'share_bps')::integer,
         e->>'certificate_no', (e->>'certificate_rate_bps')::integer, coalesce(e->'particulars', '{}'::jsonb)
    FROM jsonb_array_elements(p_payees) WITH ORDINALITY AS t(e, ord);
  RETURN p_statement_id;
END;
$$;
COMMENT ON FUNCTION public.save_tds_challan_statement(UUID, UUID, UUID, BOOLEAN, JSONB, JSONB, UUID) IS
  'POST-A-592, migration 977. Keeps a draft statement and its people in one transaction. NULL: no such draft of this client (removed, or already recorded as filed).';
REVOKE ALL ON FUNCTION public.save_tds_challan_statement(UUID, UUID, UUID, BOOLEAN, JSONB, JSONB, UUID) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_tds_challan_statement(UUID, UUID, UUID, BOOLEAN, JSONB, JSONB, UUID) TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.tds_challan_statements');
    PERFORM public.guard_member_firm('public.tds_challan_statements');
    PERFORM public.guard_client_firm('public.tds_challan_statement_payees');
END $$;

COMMIT;
