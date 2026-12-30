-- Rollback of migration 1008: the two tables of party credit come back EMPTY in the shape migrations 214, 284, 536 and 1007 left them in, with their keys, rules, triggers and grants, and
-- trade_payables_by_supplier_class reads the ledger table again (migration 1007's body). Nothing in the API reads or writes either since POST-A-972.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DROP TABLE IF EXISTS public.party_credit_ledger;
DROP TABLE IF EXISTS public.party_credit_balances;

CREATE TABLE public.party_credit_balances (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    firm_id uuid NOT NULL,
    client_id uuid NOT NULL,
    party_type text NOT NULL,
    party_id uuid NOT NULL,
    balance_paise bigint DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT party_credit_balances_balance_paise_check CHECK ((balance_paise >= 0)),
    CONSTRAINT party_credit_balances_party_type_check CHECK ((party_type = ANY (ARRAY['customer'::text, 'vendor'::text])))
);
CREATE TABLE public.party_credit_ledger (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    firm_id uuid NOT NULL,
    client_id uuid NOT NULL,
    party_type text NOT NULL,
    party_id uuid NOT NULL,
    amount_paise bigint NOT NULL,
    kind text NOT NULL,
    source_type text,
    source_id uuid,
    applied_to_type text,
    applied_to_id uuid,
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by uuid,
    CONSTRAINT party_credit_ledger_amount_paise_check CHECK ((amount_paise <> 0)),
    CONSTRAINT party_credit_ledger_kind_check CHECK ((kind = ANY (ARRAY['grant'::text, 'application'::text, 'revocation'::text]))),
    CONSTRAINT party_credit_ledger_party_type_check CHECK ((party_type = ANY (ARRAY['customer'::text, 'vendor'::text])))
);
COMMENT ON COLUMN public.party_credit_ledger.kind IS 'grant = credit created (+ve amount_paise); application = credit consumed against a specific invoice/bill (-ve); revocation = credit withdrawn because the event that created it was undone (-ve). Balance is the running sum, so every kind is append-only and nothing is ever deleted.';
ALTER TABLE ONLY public.party_credit_balances
    ADD CONSTRAINT party_credit_balances_firm_id_client_id_party_type_party_id_key UNIQUE (firm_id, client_id, party_type, party_id);
ALTER TABLE ONLY public.party_credit_balances
    ADD CONSTRAINT party_credit_balances_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.party_credit_ledger
    ADD CONSTRAINT party_credit_ledger_pkey PRIMARY KEY (id);
CREATE INDEX idx_party_credit_ledger_party ON public.party_credit_ledger USING btree (firm_id, client_id, party_type, party_id);
CREATE INDEX idx_party_credit_ledger_source ON public.party_credit_ledger USING btree (source_type, source_id) WHERE (source_id IS NOT NULL);
CREATE TRIGGER row_client_in_firm_ins AFTER INSERT ON public.party_credit_balances REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION public.assert_inserted_rows_name_a_client_of_their_firm();
CREATE TRIGGER row_client_in_firm_ins AFTER INSERT ON public.party_credit_ledger REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION public.assert_inserted_rows_name_a_client_of_their_firm();
CREATE TRIGGER row_client_in_firm_upd BEFORE UPDATE OF client_id, firm_id ON public.party_credit_balances FOR EACH ROW WHEN (((old.client_id IS DISTINCT FROM new.client_id) OR (old.firm_id IS DISTINCT FROM new.firm_id))) EXECUTE FUNCTION public.assert_updated_row_names_a_client_of_its_firm();
CREATE TRIGGER row_client_in_firm_upd BEFORE UPDATE OF client_id, firm_id ON public.party_credit_ledger FOR EACH ROW WHEN (((old.client_id IS DISTINCT FROM new.client_id) OR (old.firm_id IS DISTINCT FROM new.firm_id))) EXECUTE FUNCTION public.assert_updated_row_names_a_client_of_its_firm();
ALTER TABLE ONLY public.party_credit_balances
    ADD CONSTRAINT party_credit_balances_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.clients(id);
ALTER TABLE ONLY public.party_credit_balances
    ADD CONSTRAINT party_credit_balances_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id);
ALTER TABLE ONLY public.party_credit_ledger
    ADD CONSTRAINT party_credit_ledger_client_id_fkey FOREIGN KEY (client_id) REFERENCES public.clients(id);
ALTER TABLE ONLY public.party_credit_ledger
    ADD CONSTRAINT party_credit_ledger_firm_id_fkey FOREIGN KEY (firm_id) REFERENCES public.firms(id);
CREATE POLICY firm_party_credit_balances ON public.party_credit_balances TO authenticated USING ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id))) WITH CHECK ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id)));
CREATE POLICY firm_party_credit_ledger ON public.party_credit_ledger TO authenticated USING ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id))) WITH CHECK ((firm_id = ( SELECT public.get_my_firm_id() AS get_my_firm_id)));
ALTER TABLE public.party_credit_balances ENABLE ROW LEVEL SECURITY;
CREATE POLICY party_credit_balances_assignment_scope ON public.party_credit_balances AS RESTRICTIVE USING (COALESCE((((client_id)::text IS NULL) OR (( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IN ( SELECT public.my_assigned_client_ids() AS my_assigned_client_ids))), false)) WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IN ( SELECT public.my_assigned_client_ids() AS my_assigned_client_ids))), false));
CREATE POLICY party_credit_balances_internal_partner_only ON public.party_credit_balances AS RESTRICTIVE USING (((( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IS DISTINCT FROM (( SELECT public.my_internal_client_id() AS my_internal_client_id))::text))) WITH CHECK (((( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IS DISTINCT FROM (( SELECT public.my_internal_client_id() AS my_internal_client_id))::text)));
CREATE POLICY party_credit_balances_read_tier ON public.party_credit_balances AS RESTRICTIVE FOR SELECT TO authenticated USING ((( SELECT public.my_permission('accounting'::text, 'approve'::text, 'Partner'::text) AS my_permission) OR ( SELECT public.my_permission('accounting'::text, 'read'::text, 'Executive'::text) AS my_permission) OR ( SELECT public.my_permission('accounting'::text, 'write'::text, 'Executive'::text) AS my_permission) OR ( SELECT public.my_permission('firm'::text, 'admin'::text, 'Partner'::text) AS my_permission) OR ( SELECT public.my_permission('task'::text, 'write'::text, 'Executive'::text) AS my_permission) OR ( SELECT public.my_permission('team'::text, 'write'::text, 'Partner'::text) AS my_permission)));
CREATE POLICY party_credit_balances_ro_delete ON public.party_credit_balances AS RESTRICTIVE FOR DELETE TO authenticated USING (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
CREATE POLICY party_credit_balances_ro_insert ON public.party_credit_balances AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
CREATE POLICY party_credit_balances_ro_update ON public.party_credit_balances AS RESTRICTIVE FOR UPDATE TO authenticated USING (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false)) WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
ALTER TABLE public.party_credit_ledger ENABLE ROW LEVEL SECURITY;
CREATE POLICY party_credit_ledger_assignment_scope ON public.party_credit_ledger AS RESTRICTIVE USING (COALESCE((((client_id)::text IS NULL) OR (( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IN ( SELECT public.my_assigned_client_ids() AS my_assigned_client_ids))), false)) WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IN ( SELECT public.my_assigned_client_ids() AS my_assigned_client_ids))), false));
CREATE POLICY party_credit_ledger_internal_partner_only ON public.party_credit_ledger AS RESTRICTIVE USING (((( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IS DISTINCT FROM (( SELECT public.my_internal_client_id() AS my_internal_client_id))::text))) WITH CHECK (((( SELECT public.get_my_role() AS get_my_role) = 'Partner'::text) OR ((client_id)::text IS DISTINCT FROM (( SELECT public.my_internal_client_id() AS my_internal_client_id))::text)));
CREATE POLICY party_credit_ledger_ro_delete ON public.party_credit_ledger AS RESTRICTIVE FOR DELETE TO authenticated USING (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
CREATE POLICY party_credit_ledger_ro_insert ON public.party_credit_ledger AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
CREATE POLICY party_credit_ledger_ro_update ON public.party_credit_ledger AS RESTRICTIVE FOR UPDATE TO authenticated USING (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false)) WITH CHECK (COALESCE((((client_id)::text IS NULL) OR (NOT ((client_id)::text IN ( SELECT public.my_read_only_client_ids() AS my_read_only_client_ids)))), false));
REVOKE ALL ON TABLE public.party_credit_balances, public.party_credit_ledger FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON TABLE public.party_credit_balances TO authenticated;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.party_credit_balances TO service_role;
GRANT SELECT ON TABLE public.party_credit_ledger TO authenticated;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.party_credit_ledger TO service_role;

CREATE OR REPLACE FUNCTION public.trade_payables_by_supplier_class(p_firm uuid, p_client uuid, p_dates date[])
 RETURNS jsonb
 LANGUAGE sql
 STABLE
 SET search_path TO 'public', 'pg_catalog'
AS $function$
    WITH days AS (
        SELECT DISTINCT d AS as_of FROM unnest(p_dates) AS d WHERE d IS NOT NULL
    ), bills AS (
        SELECT b.id, b.bill_date, b.vendor_id, COALESCE(b.outstanding_paise, 0) AS owed_now,
               CASE WHEN v.msme_status IN ('micro', 'small') THEN 'msme'
                    WHEN v.msme_status IS NULL THEN 'unclassified'
                    ELSE 'others' END AS supplier_class
          FROM public.purchase_bills b
          LEFT JOIN public.vendors v ON v.id = b.vendor_id AND v.firm_id = p_firm AND v.client_id = p_client
         WHERE b.firm_id = p_firm AND b.client_id = p_client
           AND b.deleted_at IS NULL AND b.status NOT IN ('draft', 'cancelled')
    ), payments AS (
        SELECT p.id, p.payment_date, p.purchase_bill_id, p.amount_paise, COALESCE(p.is_reversed, false) AS is_reversed,
               CASE WHEN p.is_reversed THEN
                   (SELECT min(r.entry_date) FROM public.journal_entries r
                     WHERE r.reversal_of = p.journal_entry_id AND r.firm_id = p_firm AND r.client_id = p_client
                       AND r.is_posted AND r.deleted_at IS NULL) END AS reversed_on
          FROM public.purchase_payments p
         WHERE p.firm_id = p_firm AND p.client_id = p_client
    ), paid AS (
        -- What each payment took off each bill, in the two shapes a payment is recorded in.
        -- A part put against the bill later (migration 955) came off it on the day it was applied.
        SELECT a.purchase_bill_id AS bill_id, COALESCE(a.applied_on, p.payment_date) AS payment_date,
               -- one taken back went onto the bill again on the day it was (migration 1007)
               p.is_reversed OR a.taken_back_on IS NOT NULL AS is_reversed, COALESCE(a.taken_back_on, p.reversed_on) AS reversed_on, a.allocated_paise AS off_paise
          FROM payments p
          JOIN public.purchase_payment_allocations a ON a.purchase_payment_id = p.id
         WHERE p.is_reversed OR a.taken_back_on IS NOT NULL OR NOT COALESCE(a.is_voided, false)
        UNION ALL
        SELECT p.purchase_bill_id, p.payment_date, p.is_reversed, p.reversed_on,
               p.amount_paise + COALESCE((SELECT sum(x.base_delta_paise) FROM public.fx_adjustments x
                                           WHERE x.firm_id = p_firm AND x.client_id = p_client
                                             AND x.document_type = 'purchase_payment' AND x.document_id = p.id), 0)
          FROM payments p
         WHERE p.purchase_bill_id IS NOT NULL
    ), moved AS (
        -- Each dated movement of a bill's balance; `off_paise` is what it took OFF, so an addition is negative.
        SELECT bill_id, payment_date AS on_date, off_paise FROM paid WHERE NOT is_reversed OR reversed_on IS NOT NULL
        UNION ALL
        SELECT bill_id, reversed_on, -off_paise FROM paid WHERE is_reversed AND reversed_on IS NOT NULL
        UNION ALL
        -- What was left of a debit note and put against another bill later came off that bill on the day it was applied (migration 1006).
        SELECT a.purchase_bill_id, COALESCE(a.applied_on, n.debit_note_date), a.allocated_paise
          FROM public.debit_note_allocations a
          JOIN public.debit_notes n ON n.id = a.debit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        -- and went onto it again on the day it was taken back (migration 1007).
        SELECT a.purchase_bill_id, a.taken_back_on, -a.allocated_paise
          FROM public.debit_note_allocations a
          JOIN public.debit_notes n ON n.id = a.debit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client AND a.taken_back_on IS NOT NULL
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        SELECT a.purchase_bill_id, n.credit_note_date, -a.allocated_paise
          FROM public.purchase_credit_note_allocations a
          JOIN public.purchase_credit_notes n ON n.id = a.credit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        SELECT l.applied_to_id, (l.created_at AT TIME ZONE 'Asia/Kolkata')::date, -l.amount_paise
          FROM public.party_credit_ledger l
         WHERE l.firm_id = p_firm AND l.client_id = p_client
           AND l.kind = 'application' AND l.applied_to_type = 'purchase_bill'
        UNION ALL
        -- A bill settled by a line of a manual journal (migration 983 moves `paid_paise` for it, and this never took it back; migration 1006).
        SELECT jl.settles_bill_id, je.entry_date, jl.debit_paise - jl.credit_paise
          FROM public.journal_lines jl
          JOIN public.journal_entries je ON je.id = jl.journal_entry_id
         WHERE jl.settles_bill_id IS NOT NULL AND je.firm_id = p_firm AND je.client_id = p_client
           AND je.is_posted AND je.deleted_at IS NULL
    ), owed AS (
        SELECT d.as_of, b.supplier_class, b.vendor_id,
               GREATEST(b.owed_now + COALESCE(sum(m.off_paise) FILTER (WHERE m.on_date > d.as_of), 0), 0) AS owed_paise
          FROM days d
          JOIN bills b ON b.bill_date <= d.as_of
          LEFT JOIN moved m ON m.bill_id = b.id
         GROUP BY d.as_of, b.id, b.supplier_class, b.vendor_id, b.owed_now
    )
    SELECT COALESCE(jsonb_object_agg(as_of, answer), '{}'::jsonb)
      FROM (SELECT d.as_of, jsonb_build_object(
                       'msme_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'msme'), 0),
                       'others_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'others'), 0),
                       'unclassified_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'unclassified'), 0),
                       'unclassified_suppliers', count(DISTINCT o.vendor_id)
                                                 FILTER (WHERE o.supplier_class = 'unclassified' AND o.owed_paise > 0)) AS answer
              FROM days d LEFT JOIN owed o ON o.as_of = d.as_of
             GROUP BY d.as_of) AS each_day;
$function$;

COMMIT;
