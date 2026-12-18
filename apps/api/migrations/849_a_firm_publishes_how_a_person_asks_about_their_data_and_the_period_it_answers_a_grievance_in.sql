-- Migration 849: a firm publishes how a person asks about their data, who answers questions about it, and the period it answers a
-- grievance in; and a request records the door it came through (POST-B-261).
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT THE TEXT SAYS (read 18-12-2026 from the stored Rules, docs/compliance/sources/dpdp/)
-- ═══════════════════════════════════════════════════════════════════════════
-- The Digital Personal Data Protection Rules, 2025 (G.S.R. 846(E) of 13-11-2025), in force from 13-05-2027 (rule 1(4)):
--   rule 14(1): the Data Fiduciary "shall prominently publish on its website or app, or both, as the case may be, — (a) the details of
--     the means using which a Data Principal may make a request for the exercise of such rights; and (b) the particulars, if any, such
--     as the username or other identifier of such a Data Principal, which may be required to identify her under its terms of service";
--   rule 14(3): it shall publish, "within a reasonable period not exceeding ninety days under its grievance redressal system for
--     responding to the grievances of Data Principals", the period it answers a grievance in;
--   rule 9: it shall "prominently publish on its website or app, and mention in every response to a communication for the exercise of
--     the rights of a Data Principal under the Act, the business contact information of the Data Protection Officer, if applicable, or
--     a person who is able to answer on behalf of the Data Fiduciary the questions of the Data Principal about the processing of her
--     personal data" (the Act's section 8(9)).
--
-- ═══════════════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═══════════════════════════════════════════════════════════════════════════
-- 1. `public.data_rights_notices`: one row per firm, the four things it publishes: the means of making a request, the particulars it
--    needs to identify the person, the contact who answers questions, and its period for answering a grievance, in days, from one to
--    ninety (rule 14(3)'s "not exceeding ninety days"). The firm writes every word; the product supplies none. The API shows the row
--    on the client and employee portals, which are the firm's "app".
-- 2. `data_principal_requests.raised_through`: the door a request came through: recorded by the firm ('firm'), or made by the person on
--    the client portal ('client_portal') or the employee portal ('employee_portal'). Every row already there was recorded by the firm.
--
-- SECURITY, the shape of migration 800: row security on, nothing granted to the signed-in or anonymous roles (the API reads and writes
-- with its privileged client, asking the firm's own `admin` permission, and the portals read through the API only), the service
-- role's usual four privileges, the firm-isolation policy as the second lock, and the member guard on the person who last changed it.
-- The notice names no client, so the client-table policies do not apply to it.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.data_rights_notices (
    firm_id                  UUID PRIMARY KEY REFERENCES public.firms(id) ON DELETE CASCADE,
    request_means            TEXT NOT NULL,
    identifying_particulars  TEXT,
    questions_contact        TEXT NOT NULL,
    grievance_days           SMALLINT NOT NULL,
    updated_by               UUID REFERENCES public.users(id) ON DELETE SET NULL,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT data_rights_notices_means_said CHECK (length(btrim(request_means)) BETWEEN 1 AND 2000),
    CONSTRAINT data_rights_notices_particulars_size
        CHECK (identifying_particulars IS NULL OR length(btrim(identifying_particulars)) BETWEEN 1 AND 1000),
    CONSTRAINT data_rights_notices_contact_said CHECK (length(btrim(questions_contact)) BETWEEN 1 AND 500),
    -- DPDP Rules 2025, rule 14(3): "within a reasonable period not exceeding ninety days".
    CONSTRAINT data_rights_notices_grievance_days_in_range CHECK (grievance_days BETWEEN 1 AND 90)
);

COMMENT ON TABLE public.data_rights_notices IS
  'POST-B-261, migration 849. What a firm publishes on its portals under DPDP Rules 2025 rules 9 and 14 (in force 13-05-2027): '
  'the means of making a rights request, the particulars needed to identify the person, the contact who answers questions about '
  'the processing, and the period for answering a grievance (one to ninety days, rule 14(3)). Every word is the firm''s.';

ALTER TABLE public.data_principal_requests
    ADD COLUMN IF NOT EXISTS raised_through TEXT NOT NULL DEFAULT 'firm';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'data_principal_requests_raised_through_check') THEN
        ALTER TABLE public.data_principal_requests ADD CONSTRAINT data_principal_requests_raised_through_check
            CHECK (raised_through IN ('firm', 'client_portal', 'employee_portal'));
    END IF;
END $$;

COMMENT ON COLUMN public.data_principal_requests.raised_through IS
  'POST-B-261, migration 849. The door the request came through: recorded by the firm, or made by the person on the client portal '
  'or the employee portal.';

ALTER TABLE public.data_rights_notices ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.data_rights_notices FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.data_rights_notices TO service_role;

DROP POLICY IF EXISTS data_rights_notices_firm_isolation ON public.data_rights_notices;
CREATE POLICY data_rights_notices_firm_isolation ON public.data_rights_notices FOR ALL TO authenticated
    USING (firm_id = (SELECT public.get_my_firm_id())) WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

SELECT public.guard_member_firm('public.data_rights_notices'::regclass);

DO $$
BEGIN
    IF has_table_privilege('authenticated', 'public.data_rights_notices', 'SELECT, INSERT, UPDATE, DELETE')
       OR has_table_privilege('anon', 'public.data_rights_notices', 'SELECT, INSERT, UPDATE, DELETE') THEN
        RAISE EXCEPTION 'migration 849: a signed-in or anonymous role still reaches data_rights_notices';
    END IF;
END $$;

COMMIT;
