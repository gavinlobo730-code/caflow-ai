-- Migration 801: an employee's salary TDS certificate from TRACES reaches them in the employee portal (POST-B-147).
--
-- ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
-- WHAT THE OWNER DECIDED
-- ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
-- On 1-12-2026 the owner decided that the salary TDS certificate reaches an employee as the certificate TRACES issues, and only
-- that: the CA downloads it from TRACES, uploads it here, and the employee portal shows it to the employee it belongs to. The product
-- never produces a Part B of its own. Until now nothing delivered a finished certificate: the portal served the TDS projection and
-- the payslips, and the documents screen had a FORM16 type no employee could reach.
--
-- ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
-- `public.employee_tax_certificates`: one row per certificate file the firm uploads for a client's employee and a financial year:
-- the form it is (Form 16 for a year under the 1961 Act, Form 130 under the 2025 Act; the API takes the number from
-- `domain/tds/vocabulary`), the file's name as uploaded, where it is stored, its size, and the PAN its name carries when it carries
-- one. The employee it belongs to is NULL until it is matched (by that PAN) or a member assigns it, and a file nobody can match is
-- kept and listed, never dropped.
--
-- A certificate is HELD when uploaded and the employee sees nothing until a member shows it: a certificate matched to the wrong
-- person is another person's tax record, so a person looks before it is shown. Shown is withdrawn by a member, with the moment and
-- who; at most one certificate is shown per employee and year (a corrected one replaces the earlier, which the API withdraws first).
-- When the employee row is deleted the certificate keeps its row and loses the link (the portal reads rows by the employee, so an
-- unlinked one is shown to nobody).
--
-- Who uploaded, showed and withdrew are kept on the row, because this table carries no change-log trigger: that trigger copies the
-- whole row, PAN included, into the audit log.
--
-- SECURITY, the shape of migrations 641 and 799: row security on, nothing granted to the signed-in or anonymous roles (the staff
-- routes and the employee portal read and write it with the API's privileged client), the service role's usual four, and the
-- policies every client table carries as the second lock, migration 797's three read-only rules among them. The client and the
-- members named are the row's own firm's (`guard_client_firm`, `guard_member_firm`); that the employee is the row's own client's
-- is asked by the API before it writes.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.employee_tax_certificates (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    employee_id      UUID REFERENCES public.payroll_employees(id) ON DELETE SET NULL,
    financial_year   TEXT NOT NULL,
    form             TEXT NOT NULL,
    file_name        TEXT NOT NULL,
    storage_path     TEXT NOT NULL,
    file_size_bytes  INTEGER NOT NULL,
    pan_in_name      TEXT,
    status           TEXT NOT NULL DEFAULT 'held',
    shown_at         TIMESTAMPTZ,
    withdrawn_at     TIMESTAMPTZ,
    uploaded_by      UUID REFERENCES public.users(id) ON DELETE SET NULL,
    shown_by         UUID REFERENCES public.users(id) ON DELETE SET NULL,
    withdrawn_by     UUID REFERENCES public.users(id) ON DELETE SET NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT employee_tax_certificates_year_shape CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
    CONSTRAINT employee_tax_certificates_form_check CHECK (form IN ('16', '130')),
    CONSTRAINT employee_tax_certificates_name_said CHECK (length(btrim(file_name)) BETWEEN 1 AND 200),
    CONSTRAINT employee_tax_certificates_path_said CHECK (length(btrim(storage_path)) BETWEEN 1 AND 500),
    CONSTRAINT employee_tax_certificates_size_positive CHECK (file_size_bytes > 0),
    CONSTRAINT employee_tax_certificates_pan_shape CHECK (pan_in_name IS NULL OR pan_in_name ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'),
    CONSTRAINT employee_tax_certificates_status_check CHECK (status IN ('held', 'shown', 'withdrawn')),
    -- Held: neither moment. Shown: the moment it was shown and no withdrawal. Withdrawn: the moment it was withdrawn.
    -- (A status the table does not know is the status check's to refuse, so it is not refused here a second time.)
    CONSTRAINT employee_tax_certificates_moments_follow_status CHECK (
        status NOT IN ('held', 'shown', 'withdrawn')
        OR (status = 'held' AND shown_at IS NULL AND withdrawn_at IS NULL)
        OR (status = 'shown' AND shown_at IS NOT NULL AND withdrawn_at IS NULL)
        OR (status = 'withdrawn' AND withdrawn_at IS NOT NULL)),
    CONSTRAINT employee_tax_certificates_one_file_one_row UNIQUE (storage_path)
);

-- At most one certificate shown per employee and year: a corrected certificate replaces the earlier one.
CREATE UNIQUE INDEX IF NOT EXISTS uq_employee_tax_certificates_one_shown
    ON public.employee_tax_certificates (client_id, employee_id, financial_year)
    WHERE status = 'shown';

CREATE INDEX IF NOT EXISTS idx_employee_tax_certificates_client_year
    ON public.employee_tax_certificates (firm_id, client_id, financial_year, created_at DESC, id);
CREATE INDEX IF NOT EXISTS idx_employee_tax_certificates_employee
    ON public.employee_tax_certificates (employee_id) WHERE employee_id IS NOT NULL;

COMMENT ON TABLE public.employee_tax_certificates IS
  'POST-B-147, migration 801. A salary TDS certificate (Form 16, or Form 130 under the 2025 Act) as TRACES issued it, uploaded by the '
  'firm for a client''s employee and a year, matched by the PAN in its file name or assigned by a member, held until a member shows it '
  'in the employee portal. The product makes no certificate of its own.';

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['employee_tax_certificates'] LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC, anon, authenticated', t);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I TO service_role', t);

    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_firm_isolation', t);
    EXECUTE format('CREATE POLICY %I ON public.%I FOR ALL TO authenticated '
                   'USING (firm_id = (SELECT public.get_my_firm_id())) WITH CHECK (firm_id = (SELECT public.get_my_firm_id()))',
                   t || '_firm_isolation', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_assignment_scope', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                   'USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false)) '
                   'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))',
                   t || '_assignment_scope', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_internal_partner_only', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                   'USING ((SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text) '
                   'WITH CHECK ((SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)',
                   t || '_internal_partner_only', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_insert', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_insert', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_update', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR UPDATE TO authenticated USING '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false)) '
                   'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_update', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_delete', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR DELETE TO authenticated USING '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_delete', t);

    PERFORM public.guard_client_firm(format('public.%I', t)::regclass);
    PERFORM public.guard_member_firm(format('public.%I', t)::regclass);

    IF has_table_privilege('authenticated', format('public.%I', t), 'SELECT, INSERT, UPDATE, DELETE')
       OR has_table_privilege('anon', format('public.%I', t), 'SELECT, INSERT, UPDATE, DELETE') THEN
        RAISE EXCEPTION 'migration 801: a signed-in or anonymous role still reaches %', t;
    END IF;
    END LOOP;
END $$;

-- The policies above are made in a loop, so their names are declared here for the guard that compares the migrations with
-- production (`tests/test_guards_match_production_pg.py`), which treats a policy a newer migration creates as on its way:
-- guards in flight: policies named like ^employee_tax_certificates_

COMMIT;
