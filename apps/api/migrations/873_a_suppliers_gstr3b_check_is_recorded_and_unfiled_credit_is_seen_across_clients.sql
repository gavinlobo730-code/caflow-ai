-- Migration 873: whether a supplier filed GSTR-3B is recorded, a prepared reversal says what it is for, and the credit suppliers put at
-- risk is seen across a practice's clients (ledger POST-B-100, POST-B-101, POST-B-105).
--
-- WHY
--   CGST Rule 37A reverses credit where the supplier declared the invoice in GSTR-1 and did not furnish the GSTR-3B for that period by 30
--   September after the year. Whether a supplier filed the GSTR-3B is on the portal and in no file this product reads, so a CA checks it
--   there. The owner decided on 1-12-2026 that the answer is recorded by hand, for a supplier and a period.
--   The same supplier often sells to several clients of a practice, and nothing showed a practice which suppliers put credit at risk.
--
-- WHAT THIS DOES
--   1. `supplier_return_checks`: one row for a firm, a supplier's GSTIN and a month, saying whether the CA found the supplier's GSTR-3B filed,
--      the day they looked and who looked. It is a fact about the supplier and not about a client, so it names no client and is read for every
--      client that supplier sells to.
--   2. `itc_reversal_register` gains `supplier_gstin` and `availed_in_fy`: which supplier and which year a Rule 37A reversal answers, so the
--      same credit is not prepared twice. NULL on every row written before this and on every other ground.
--   3. `itc_time_bar_candidates` (616) is restated from 616 with ONE change: the reconciliation a bill is judged against is its own
--      registration's (migration 794 keeps one for each GSTIN). Until now a bill of a client with two registrations reconciled for a month met
--      two headers and came back twice, so its credit was counted twice on the section 16(4) list, and a bill of a registration whose GSTR-2B
--      had not been uploaded was called unfiled by the other registration's.
--   4. `folded_document_number`: the reconciliation's own folding of a document number (`domain/gst/itc_matching.normalise_document_number`),
--      so the join of a bill with a later month's document can run where the rows are. A parity test holds the two together.
--   5. `supplier_reliability`: one row for each supplier with credit at risk in the year, across the clients named (or every client of the
--      firm), built from the stored GSTR-2B rows and the same candidates the section 16(4) list reads. It writes nothing.
--
-- SECURITY
--   No signed-in session holds a privilege on the new table: the API uses its privileged client, naming the firm, after the route has asked
--   whether the caller may see the client whose supplier it is. The functions are SECURITY INVOKER and are given to the API's two roles.
--
-- NO BACKFILL AND NO STORED ROW CHANGES. SAFE TO RE-RUN. Reversible: 873_..._rollback.sql.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

-- ── 1. What the CA found on the portal ──────────────────────────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.supplier_return_checks (
  id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id         UUID        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  supplier_gstin  TEXT        NOT NULL,
  return_period   TEXT        NOT NULL,
  gstr3b_filed    BOOLEAN     NOT NULL,
  checked_on      DATE        NOT NULL,
  checked_by      UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT supplier_return_checks_one_answer_a_month UNIQUE (firm_id, supplier_gstin, return_period),
  CONSTRAINT supplier_return_checks_gstin_shape CHECK (supplier_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
  CONSTRAINT supplier_return_checks_period_is_a_month CHECK (return_period ~ '^(0[1-9]|1[0-2])[0-9]{4}$')
);

COMMENT ON TABLE public.supplier_return_checks IS
  'POST-B-100, migration 873. Whether a supplier''s GSTR-3B for a month was found filed on the portal (CGST Rule 37A), as a member of the firm '
  'recorded it, and the day they looked. Names no client: the filing is the supplier''s. Read and written by the API''s privileged client alone.';

CREATE INDEX IF NOT EXISTS idx_supplier_return_checks_checked_by ON public.supplier_return_checks (checked_by);

ALTER TABLE public.supplier_return_checks ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "supplier_return_checks_firm_isolation" ON public.supplier_return_checks;
CREATE POLICY "supplier_return_checks_firm_isolation" ON public.supplier_return_checks
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

REVOKE ALL ON public.supplier_return_checks FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.supplier_return_checks TO service_role;

DO $$ BEGIN PERFORM public.guard_member_firm('public.supplier_return_checks'); END $$;

-- ── 2. Which supplier and which year a Rule 37A reversal answers ────────────────────────────────────────────────────────────────────────
ALTER TABLE public.itc_reversal_register ADD COLUMN IF NOT EXISTS supplier_gstin TEXT;
ALTER TABLE public.itc_reversal_register ADD COLUMN IF NOT EXISTS availed_in_fy  TEXT;
ALTER TABLE public.itc_reversal_register DROP CONSTRAINT IF EXISTS itc_reversal_register_supplier_is_rule_37a;
ALTER TABLE public.itc_reversal_register ADD CONSTRAINT itc_reversal_register_supplier_is_rule_37a CHECK (
  (supplier_gstin IS NULL AND availed_in_fy IS NULL)
  OR (kind = 'reversal' AND reason_code = 'rule_37a' AND supplier_gstin IS NOT NULL AND availed_in_fy IS NOT NULL AND availed_in_fy ~ '^[0-9]{4}-[0-9]{2}$'));
COMMENT ON COLUMN public.itc_reversal_register.supplier_gstin IS
  'The supplier whose GSTR-3B was not filed, on a Rule 37A reversal prepared from the report. NULL otherwise. Migration 873.';
COMMENT ON COLUMN public.itc_reversal_register.availed_in_fy IS
  'The financial year the credit was availed in, beside supplier_gstin. Migration 873.';

-- ── 3. The section 16(4) candidates: 616's body, with the bill's own registration's reconciliation ──────────────────────────────────────
CREATE OR REPLACE FUNCTION public.itc_time_bar_candidates(
    p_firm_id   uuid,
    p_client_id uuid,
    p_from      date,
    p_to        date,
    p_periods   text[]
) RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public, pg_catalog
AS $$
WITH main AS (
    -- The registration a row with none named belongs to: the client's own GSTIN, or, for a client with none, the first additional one
    -- (`domain/gst/registrations.belongs_to`; the rows are read in the order of their ids).
    SELECT COALESCE(
        (SELECT NULLIF(upper(btrim(c.gstin)), '') FROM public.clients c WHERE c.id = p_client_id AND c.firm_id = p_firm_id),
        (SELECT upper(btrim(r.gstin)) FROM public.client_gst_registrations r
          WHERE r.client_id = p_client_id AND r.firm_id = p_firm_id AND r.deleted_at IS NULL AND btrim(r.gstin) <> ''
          ORDER BY r.id LIMIT 1)) AS gstin
),
bills AS (
    SELECT b.id, b.vendor_id, b.bill_no, b.our_reference, b.bill_date, b.created_at,
           COALESCE(NULLIF(upper(btrim(b.registration_gstin)), ''), (SELECT m.gstin FROM main m)) AS registration,
           COALESCE(b.is_reverse_charge, false) AS is_reverse_charge,
           COALESCE(b.igst_paise, 0) - COALESCE(b.ineligible_itc_igst_paise, 0) AS igst_paise,
           COALESCE(b.cgst_paise, 0) - COALESCE(b.ineligible_itc_cgst_paise, 0) AS cgst_paise,
           COALESCE(b.sgst_paise, 0) - COALESCE(b.ineligible_itc_sgst_paise, 0) AS sgst_paise,
           COALESCE(b.cess_paise, 0) - COALESCE(b.ineligible_itc_cess_paise, 0) AS cess_paise,
           to_char(b.bill_date, 'MMYYYY') AS period
      FROM public.purchase_bills b
     WHERE b.firm_id = p_firm_id
       AND b.client_id = p_client_id
       AND b.status IN ('received', 'partially_paid', 'paid')
       AND b.deleted_at IS NULL
       AND NOT COALESCE(b.is_opening, false)
       AND b.bill_date BETWEEN p_from AND p_to
       AND to_char(b.bill_date, 'MMYYYY') = ANY (p_periods)
),
judged AS (
    SELECT bl.*,
           (bl.created_at IS NOT NULL AND h.reconciled_at IS NOT NULL AND bl.created_at <= h.reconciled_at) AS examined,
           t.rows_matched,
           COALESCE(t.blocked, false) AS blocked,
           t.reason_code,
           COALESCE(t.igst_paise, 0) AS filed_igst_paise,
           COALESCE(t.cgst_paise, 0) AS filed_cgst_paise,
           COALESCE(t.sgst_paise, 0) AS filed_sgst_paise,
           COALESCE(t.cess_paise, 0) AS filed_cess_paise
      FROM bills bl
      LEFT JOIN LATERAL (
            SELECT max(r.reconciled_at) AS reconciled_at
              FROM public.gstr2b_reconciliations r
             WHERE r.firm_id = p_firm_id AND r.client_id = p_client_id AND r.return_period = bl.period
               AND COALESCE(NULLIF(upper(btrim(r.gstin)), ''), (SELECT m.gstin FROM main m)) IS NOT DISTINCT FROM bl.registration
      ) h ON true
      LEFT JOIN LATERAL (
            SELECT count(*) AS rows_matched,
                   bool_or(upper(trim(COALESCE(g.itc_available, ''))) = 'N') AS blocked,
                   (array_agg(g.itc_unavailable_reason_code ORDER BY g.id)
                      FILTER (WHERE COALESCE(g.itc_unavailable_reason_code, '') <> ''))[1] AS reason_code,
                   sum(COALESCE(g.igst_paise, 0)) AS igst_paise,
                   sum(COALESCE(g.cgst_paise, 0)) AS cgst_paise,
                   sum(COALESCE(g.sgst_paise, 0)) AS sgst_paise,
                   sum(COALESCE(g.cess_paise, 0)) AS cess_paise
              FROM public.gstr2a_records g
             WHERE g.firm_id = p_firm_id
               AND g.client_id = p_client_id
               AND g.purchase_bill_id = bl.id
               AND g.return_period = ANY (p_periods)
      ) t ON true
     WHERE NOT bl.is_reverse_charge
       AND (bl.igst_paise <> 0 OR bl.cgst_paise <> 0 OR bl.sgst_paise <> 0 OR bl.cess_paise <> 0)
)
SELECT COALESCE(jsonb_agg(jsonb_build_object(
           'id', j.id, 'vendor_id', j.vendor_id, 'vendor_name', v.name, 'vendor_gstin', v.gstin,
           'bill_no', j.bill_no, 'our_reference', j.our_reference, 'bill_date', j.bill_date,
           'is_reverse_charge', j.is_reverse_charge, 'examined', j.examined,
           'igst_paise', j.igst_paise, 'cgst_paise', j.cgst_paise, 'sgst_paise', j.sgst_paise, 'cess_paise', j.cess_paise,
           'matched', j.rows_matched > 0, 'blocked', j.blocked, 'reason_code', COALESCE(j.reason_code, ''),
           'filed_igst_paise', j.filed_igst_paise, 'filed_cgst_paise', j.filed_cgst_paise,
           'filed_sgst_paise', j.filed_sgst_paise, 'filed_cess_paise', j.filed_cess_paise)
         ORDER BY j.bill_date, j.id), '[]'::jsonb)
  FROM judged j
  LEFT JOIN public.vendors v ON v.id = j.vendor_id AND v.firm_id = p_firm_id
 WHERE NOT j.examined
    OR j.rows_matched = 0
    OR j.blocked
    OR j.igst_paise > j.filed_igst_paise
    OR j.cgst_paise > j.filed_cgst_paise
    OR j.sgst_paise > j.filed_sgst_paise
    OR j.cess_paise > j.filed_cess_paise
$$;

REVOKE ALL ON FUNCTION public.itc_time_bar_candidates(uuid, uuid, date, date, text[]) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.itc_time_bar_candidates(uuid, uuid, date, date, text[]) FROM anon;
GRANT EXECUTE ON FUNCTION public.itc_time_bar_candidates(uuid, uuid, date, date, text[]) TO authenticated, service_role;

-- ── 4. A document number, folded as the reconciliation folds it ─────────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION public.folded_document_number(p_number text)
RETURNS text
LANGUAGE sql
IMMUTABLE
SET search_path = pg_catalog
AS $$
    SELECT COALESCE(string_agg(CASE WHEN s.segment ~ '^[0-9]+$' THEN COALESCE(NULLIF(ltrim(s.segment, '0'), ''), '0') ELSE s.segment END,
                               '' ORDER BY s.n), '')
      FROM regexp_split_to_table(upper(btrim(COALESCE(p_number, ''), E' \t\r\n')), '[[:space:]/\\.-]+') WITH ORDINALITY AS s(segment, n)
$$;
REVOKE ALL ON FUNCTION public.folded_document_number(text) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.folded_document_number(text) TO authenticated, service_role;

-- ── 5. The credit suppliers put at risk, across a practice's clients ────────────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION public.supplier_reliability(
    p_firm_id    uuid,
    p_client_ids uuid[],      -- NULL: every client of the firm. An empty array: none.
    p_from       date,
    p_to         date,
    p_limit      integer
) RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public, pg_catalog
AS $$
WITH scope AS (
    SELECT c.id, COALESCE(NULLIF(btrim(c.trade_name), ''), c.legal_name) AS client_name
      FROM public.clients c
     WHERE c.firm_id = p_firm_id AND c.deleted_at IS NULL AND NOT COALESCE(c.is_internal, false)
       AND (p_client_ids IS NULL OR c.id = ANY (p_client_ids))
),
months AS (
    SELECT to_char(m, 'MMYYYY') AS period
      FROM generate_series(date_trunc('month', p_from::timestamp), date_trunc('month', p_to::timestamp), interval '1 month') AS m
),
reconciled AS (
    SELECT r.client_id, array_agg(DISTINCT r.return_period) AS periods
      FROM public.gstr2b_reconciliations r
      JOIN scope s ON s.id = r.client_id
      JOIN months m ON m.period = r.return_period
     WHERE r.firm_id = p_firm_id
     GROUP BY r.client_id
),
bills AS (
    SELECT rc.client_id,
           upper(btrim(COALESCE(x.j->>'vendor_gstin', ''))) AS gstin, x.j->>'vendor_name' AS supplier_name,
           public.folded_document_number(x.j->>'bill_no') AS number,
           date_trunc('month', (x.j->>'bill_date')::date)::date AS month,
           extract(year FROM (x.j->>'bill_date')::date - interval '3 months')::int AS fy,
           (x.j->>'matched')::boolean AS matched, (x.j->>'blocked')::boolean AS blocked,
           (x.j->>'igst_paise')::bigint + (x.j->>'cgst_paise')::bigint + (x.j->>'sgst_paise')::bigint + (x.j->>'cess_paise')::bigint AS credit,
           GREATEST((x.j->>'igst_paise')::bigint - (x.j->>'filed_igst_paise')::bigint, 0)
             + GREATEST((x.j->>'cgst_paise')::bigint - (x.j->>'filed_cgst_paise')::bigint, 0)
             + GREATEST((x.j->>'sgst_paise')::bigint - (x.j->>'filed_sgst_paise')::bigint, 0)
             + GREATEST((x.j->>'cess_paise')::bigint - (x.j->>'filed_cess_paise')::bigint, 0) AS excess
      FROM reconciled rc
     CROSS JOIN LATERAL jsonb_array_elements(
            public.itc_time_bar_candidates(p_firm_id, rc.client_id, p_from, p_to, rc.periods)) AS x(j)
     -- A bill recorded after its month was reconciled has not been asked about, and one the portal itself blocks is not the supplier's
     -- filing: neither says anything about the supplier.
     WHERE (x.j->>'examined')::boolean AND NOT (x.j->>'blocked')::boolean
),
documents AS (
    SELECT g.client_id, upper(btrim(g.supplier_gstin)) AS gstin, g.supplier_name, g.return_period, g.match_status,
           public.folded_document_number(g.invoice_number) AS number, to_date(g.return_period, 'MMYYYY') AS month,
           extract(year FROM g.invoice_date - interval '3 months')::int AS fy,
           upper(btrim(COALESCE(g.itc_available, ''))) = 'N' AS blocked,
           g.igst_paise + g.cgst_paise + g.sgst_paise + g.cess_paise AS credit
      FROM public.gstr2a_records g
      JOIN reconciled rc ON rc.client_id = g.client_id AND g.return_period = ANY (rc.periods)
     WHERE g.firm_id = p_firm_id AND g.document_type IN ('invoice', 'debit_note')
),
-- A bill the supplier furnished in a LATER month is not unfiled (`itc_time_bar.join_furnished_later`): the same supplier, number and
-- financial year (Rule 46(b)), one bill waiting and one document offering, in a month after the bill's own.
waiting AS (
    SELECT b.client_id, b.gstin, b.number, b.fy, min(b.month) AS month
      FROM bills b WHERE NOT b.matched AND b.gstin <> '' AND b.number <> ''
     GROUP BY 1, 2, 3, 4 HAVING count(*) = 1
),
offered AS (
    SELECT d.client_id, d.gstin, d.number, d.fy, min(d.month) AS month
      FROM documents d
     WHERE d.match_status = 'missing_in_books' AND NOT d.blocked AND d.credit > 0 AND d.number <> '' AND d.fy IS NOT NULL
     GROUP BY 1, 2, 3, 4 HAVING count(*) = 1
),
furnished_later AS (
    SELECT w.client_id, w.gstin, w.number, w.fy
      FROM waiting w JOIN offered o USING (client_id, gstin, number, fy)
     WHERE o.month > w.month
),
from_bills AS (
    SELECT b.client_id, b.gstin, max(b.supplier_name) AS supplier_name,
           count(*) FILTER (WHERE NOT b.matched AND l.gstin IS NULL) AS unfiled_count,
           COALESCE(sum(b.credit) FILTER (WHERE NOT b.matched AND l.gstin IS NULL), 0) AS unfiled_paise,
           count(*) FILTER (WHERE b.matched AND b.excess > 0) AS short_count,
           COALESCE(sum(b.excess) FILTER (WHERE b.matched), 0) AS short_paise,
           count(*) FILTER (WHERE NOT b.matched AND l.gstin IS NOT NULL) AS later_count
      FROM bills b
      LEFT JOIN furnished_later l USING (client_id, gstin, number, fy)
     GROUP BY 1, 2
),
-- Rule 37A: the supplier declared the invoice and the CA found no GSTR-3B for that month.
from_checks AS (
    SELECT d.client_id, d.gstin, max(d.supplier_name) AS supplier_name,
           count(DISTINCT d.return_period) AS unpaid_months, sum(d.credit) AS unpaid_paise
      FROM documents d
      JOIN public.supplier_return_checks k
        ON k.firm_id = p_firm_id AND k.supplier_gstin = d.gstin AND k.return_period = d.return_period AND NOT k.gstr3b_filed
     WHERE d.match_status = 'matched' AND NOT d.blocked
     GROUP BY 1, 2
),
by_client AS (
    SELECT COALESCE(b.client_id, k.client_id) AS client_id, COALESCE(b.gstin, k.gstin) AS gstin,
           COALESCE(b.supplier_name, k.supplier_name) AS supplier_name,
           COALESCE(b.unfiled_count, 0) AS unfiled_count, COALESCE(b.unfiled_paise, 0) AS unfiled_paise,
           COALESCE(b.short_count, 0) AS short_count, COALESCE(b.short_paise, 0) AS short_paise,
           COALESCE(b.later_count, 0) AS later_count,
           COALESCE(k.unpaid_months, 0) AS unpaid_months, COALESCE(k.unpaid_paise, 0) AS unpaid_paise
      FROM from_bills b FULL JOIN from_checks k ON k.client_id = b.client_id AND k.gstin = b.gstin
),
at_risk AS (
    SELECT c.*, c.unfiled_paise + c.short_paise + c.unpaid_paise AS at_risk_paise, s.client_name
      FROM by_client c JOIN scope s ON s.id = c.client_id
     WHERE c.unfiled_paise + c.short_paise + c.unpaid_paise > 0
),
per_supplier AS (
    SELECT a.gstin, max(a.supplier_name) AS supplier_name, count(*) AS client_count,
           sum(a.unfiled_count) AS unfiled_count, sum(a.unfiled_paise) AS unfiled_paise,
           sum(a.short_count) AS short_count, sum(a.short_paise) AS short_paise, sum(a.later_count) AS later_count,
           max(a.unpaid_months) AS unpaid_months, sum(a.unpaid_paise) AS unpaid_paise, sum(a.at_risk_paise) AS at_risk_paise,
           jsonb_agg(jsonb_build_object(
               'client_id', a.client_id, 'client_name', a.client_name, 'unfiled_count', a.unfiled_count, 'unfiled_paise', a.unfiled_paise,
               'short_count', a.short_count, 'short_paise', a.short_paise, 'unpaid_months', a.unpaid_months, 'unpaid_paise', a.unpaid_paise,
               'at_risk_paise', a.at_risk_paise) ORDER BY a.at_risk_paise DESC, a.client_name, a.client_id) AS clients
      FROM at_risk a WHERE a.gstin <> ''
     GROUP BY a.gstin
),
filed AS (
    SELECT d.gstin, count(*) AS documents_filed FROM documents d JOIN per_supplier s ON s.gstin = d.gstin GROUP BY d.gstin
),
shown AS (
    SELECT s.*, COALESCE(f.documents_filed, 0) AS documents_filed
      FROM per_supplier s LEFT JOIN filed f USING (gstin)
     ORDER BY s.at_risk_paise DESC, s.gstin
     LIMIT GREATEST(p_limit, 0)
)
SELECT jsonb_build_object(
    'suppliers', COALESCE((SELECT jsonb_agg(jsonb_build_object(
            'supplier_gstin', w.gstin, 'supplier_name', w.supplier_name, 'client_count', w.client_count, 'clients', w.clients,
            'documents_filed', w.documents_filed, 'unfiled_count', w.unfiled_count, 'unfiled_paise', w.unfiled_paise,
            'short_count', w.short_count, 'short_paise', w.short_paise, 'furnished_later_count', w.later_count,
            'unpaid_months', w.unpaid_months, 'unpaid_paise', w.unpaid_paise, 'at_risk_paise', w.at_risk_paise)
          ORDER BY w.at_risk_paise DESC, w.gstin) FROM shown w), '[]'::jsonb),
    'supplier_count', (SELECT count(*) FROM per_supplier),
    'at_risk_paise', (SELECT COALESCE(sum(s.at_risk_paise), 0) FROM per_supplier s),
    -- Bills whose supplier has no GSTIN recorded can be put against nobody.
    'no_gstin', (SELECT jsonb_build_object('bill_count', COALESCE(sum(a.unfiled_count), 0), 'credit_paise', COALESCE(sum(a.unfiled_paise), 0),
                                           'client_count', count(*)) FROM at_risk a WHERE a.gstin = ''),
    'clients_in_scope', (SELECT count(*) FROM scope),
    'clients_reconciled', (SELECT count(*) FROM reconciled))
$$;

COMMENT ON FUNCTION public.supplier_reliability(uuid, uuid[], date, date, integer) IS
  'POST-B-105, migration 873. One row for each supplier whose filings put input tax credit of the named clients at risk, from the stored '
  'GSTR-2B rows and the bills `itc_time_bar_candidates` keeps. Reads only.';

REVOKE ALL ON FUNCTION public.supplier_reliability(uuid, uuid[], date, date, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.supplier_reliability(uuid, uuid[], date, date, integer) TO service_role;

DO $$
BEGIN
    IF has_table_privilege('authenticated', 'public.supplier_return_checks', 'SELECT') THEN
        RAISE EXCEPTION 'migration 873: a signed-in session can read supplier_return_checks';
    END IF;
    IF (SELECT bool_or(prosecdef) FROM pg_proc WHERE proname IN ('itc_time_bar_candidates', 'supplier_reliability', 'folded_document_number')) THEN
        RAISE EXCEPTION 'migration 873: the functions must be SECURITY INVOKER';
    END IF;
END $$;

COMMIT;
