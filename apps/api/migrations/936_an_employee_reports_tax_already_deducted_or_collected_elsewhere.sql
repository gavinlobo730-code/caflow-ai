-- 936: an employee reports the tax already deducted or collected elsewhere, and payroll takes it into account (POST-A-929).
--
-- THE GAP
--
-- From 1 October 2024 section 192(2B) of the Income-tax Act 1961 (as substituted by section 50 of the Finance (No. 2) Act 2024) lets an
-- employee send the employer, beside other income, "any tax deducted or collected" under the other TDS provisions and under TCS, and the
-- employer "shall take into account the particulars"; section 392(4)(a)(v) of the 2025 Act says the same from tax year 2026-27. The
-- declaration here held the other income and no such tax, so the income was taxed through the salary and the tax already taken from it was
-- not given: too much was deducted until the return.
--
-- WHAT THIS DOES
--
-- Two amounts on the declaration, nil where nothing was reported, and the function that files one reads and writes them. The function's body
-- is migration 783's (its last definition, found by number; written by a script from that file, and a test compares the two). A request that
-- does not carry them files nil, so the API before this change keeps working against this function. No row changes.
--
-- Reversible: 936_an_employee_reports_tax_already_deducted_or_collected_elsewhere_rollback.sql puts 783's body back and drops the two columns.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.payroll_it_declarations ADD COLUMN IF NOT EXISTS other_tds_declared_paise BIGINT NOT NULL DEFAULT 0;
ALTER TABLE public.payroll_it_declarations ADD COLUMN IF NOT EXISTS other_tcs_declared_paise BIGINT NOT NULL DEFAULT 0;

ALTER TABLE public.payroll_it_declarations DROP CONSTRAINT IF EXISTS payroll_it_declarations_other_tax_not_negative;
ALTER TABLE public.payroll_it_declarations ADD CONSTRAINT payroll_it_declarations_other_tax_not_negative
  CHECK (other_tds_declared_paise >= 0 AND other_tcs_declared_paise >= 0);

COMMENT ON COLUMN public.payroll_it_declarations.other_tds_declared_paise IS
  'Tax deducted at source by somebody other than an employer in the year (a bank''s on interest, say), as the employee reported it. Reduces the year''s tax on salary.';
COMMENT ON COLUMN public.payroll_it_declarations.other_tcs_declared_paise IS
  'Tax collected at source from the employee in the year (on a car or a foreign remittance, say), as the employee reported it. Reduces the year''s tax on salary.';

CREATE OR REPLACE FUNCTION public.file_it_declaration(p_declaration jsonb, p_items jsonb, p_refuse_verified boolean DEFAULT false)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $fn$
DECLARE
    v_firm      uuid := nullif(p_declaration->>'firm_id', '')::uuid;
    v_client    uuid := nullif(p_declaration->>'client_id', '')::uuid;
    v_employee  uuid := nullif(p_declaration->>'employee_id', '')::uuid;
    v_fy        text := nullif(p_declaration->>'fy', '');
    v_id        uuid;
    v_verified  boolean;
    v_now       timestamptz := now();
    v_tries     int := 0;
BEGIN
    IF v_firm IS NULL OR v_client IS NULL OR v_employee IS NULL OR v_fy IS NULL THEN
        RAISE EXCEPTION 'file_it_declaration: a declaration names its firm, client, employee and year' USING ERRCODE = '22023';
    END IF;
    IF jsonb_typeof(coalesce(p_items, '[]'::jsonb)) <> 'array' THEN
        RAISE EXCEPTION 'file_it_declaration: the lines must be a JSON array' USING ERRCODE = '22023';
    END IF;
    -- A privileged call names a scope it proved; the employee must be that firm's and that client's.
    IF NOT EXISTS (SELECT 1 FROM public.payroll_employees e WHERE e.id = v_employee AND e.firm_id = v_firm AND e.client_id = v_client) THEN
        RAISE EXCEPTION 'file_it_declaration: employee % is not an employee of client % of firm %', v_employee, v_client, v_firm
            USING ERRCODE = '42501';
    END IF;

    LOOP
        v_tries := v_tries + 1;
        -- The row for this employee and year, locked so a second filing waits for this one and then sees its result.
        SELECT d.id, d.proofs_verified INTO v_id, v_verified
          FROM public.payroll_it_declarations d
         WHERE d.employee_id = v_employee AND d.fy = v_fy AND d.firm_id = v_firm
         FOR UPDATE;
        EXIT WHEN v_id IS NOT NULL;
        -- None yet: create it. A filing from another window that got here first makes this insert do nothing, and the loop
        -- reads (and locks) its row on the next pass.
        INSERT INTO public.payroll_it_declarations (
            firm_id, client_id, employee_id, fy, regime, status,
            rent_paid_declared_paise, rent_paid_verified_paise, landlord_name, landlord_address, landlord_pan, rent_is_metro,
            lta_declared_paise, lta_verified_paise, home_loan_interest_declared_paise, home_loan_interest_verified_paise,
            lender_name, lender_pan, other_income_declared_paise, house_property_loss_declared_paise,
            other_tds_declared_paise, other_tcs_declared_paise,
            proofs_verified, verified_at, verified_by, submitted_at, updated_at)
        VALUES (
            v_firm, v_client, v_employee, v_fy,
            coalesce(p_declaration->>'regime', 'new'), 'submitted',
            coalesce((p_declaration->>'rent_paid_declared_paise')::bigint, 0), 0,
            coalesce(p_declaration->>'landlord_name', ''), coalesce(p_declaration->>'landlord_address', ''),
            coalesce(p_declaration->>'landlord_pan', ''), coalesce((p_declaration->>'rent_is_metro')::boolean, false),
            coalesce((p_declaration->>'lta_declared_paise')::bigint, 0), 0,
            coalesce((p_declaration->>'home_loan_interest_declared_paise')::bigint, 0), 0,
            coalesce(p_declaration->>'lender_name', ''), coalesce(p_declaration->>'lender_pan', ''),
            coalesce((p_declaration->>'other_income_declared_paise')::bigint, 0),
            coalesce((p_declaration->>'house_property_loss_declared_paise')::bigint, 0),
            coalesce((p_declaration->>'other_tds_declared_paise')::bigint, 0),
            coalesce((p_declaration->>'other_tcs_declared_paise')::bigint, 0),
            false, NULL, NULL, v_now, v_now)
        ON CONFLICT (employee_id, fy) DO NOTHING
        RETURNING id INTO v_id;
        IF v_id IS NOT NULL THEN
            v_verified := false;
            EXIT;
        END IF;
        IF v_tries >= 3 THEN
            -- DC001, a state of this function's own (migration 783), and not serialization_failure: the gateway in front of the
            -- database runs a request inside a transaction its library re-runs by itself on that state, so the API never saw this
            -- refusal and the three tries above became as many as the gateway chose to make.
            RAISE EXCEPTION 'file_it_declaration: could not take the declaration for employee % and year %', v_employee, v_fy
                USING ERRCODE = 'DC001';
        END IF;
    END LOOP;

    IF v_verified AND p_refuse_verified THEN
        RAISE EXCEPTION 'declaration_verified: the declaration for % is verified and is not the employee''s to change', v_fy
            USING ERRCODE = 'P0001';
    END IF;

    -- The header: declared figures replaced, every verified column reset (the figures claimed are no longer the ones that were
    -- checked, and carrying the old verdict forward would let a raised claim inherit the proof for a smaller one).
    UPDATE public.payroll_it_declarations d SET
        regime                             = coalesce(p_declaration->>'regime', 'new'),
        status                             = 'submitted',
        rent_paid_declared_paise           = coalesce((p_declaration->>'rent_paid_declared_paise')::bigint, 0),
        rent_paid_verified_paise           = 0,
        landlord_name                      = coalesce(p_declaration->>'landlord_name', ''),
        landlord_address                   = coalesce(p_declaration->>'landlord_address', ''),
        landlord_pan                       = coalesce(p_declaration->>'landlord_pan', ''),
        rent_is_metro                      = coalesce((p_declaration->>'rent_is_metro')::boolean, false),
        lta_declared_paise                 = coalesce((p_declaration->>'lta_declared_paise')::bigint, 0),
        lta_verified_paise                 = 0,
        home_loan_interest_declared_paise  = coalesce((p_declaration->>'home_loan_interest_declared_paise')::bigint, 0),
        home_loan_interest_verified_paise  = 0,
        lender_name                        = coalesce(p_declaration->>'lender_name', ''),
        lender_pan                         = coalesce(p_declaration->>'lender_pan', ''),
        other_income_declared_paise        = coalesce((p_declaration->>'other_income_declared_paise')::bigint, 0),
        house_property_loss_declared_paise = coalesce((p_declaration->>'house_property_loss_declared_paise')::bigint, 0),
        other_tds_declared_paise           = coalesce((p_declaration->>'other_tds_declared_paise')::bigint, 0),
        other_tcs_declared_paise           = coalesce((p_declaration->>'other_tcs_declared_paise')::bigint, 0),
        proofs_verified                    = false,
        verified_at                        = NULL,
        verified_by                        = NULL,
        submitted_at                       = v_now,
        updated_at                         = v_now
     WHERE d.id = v_id AND d.firm_id = v_firm;

    -- The lines: replaced wholesale. A declaration states the whole year's intent, and merging would leave a withdrawn
    -- investment in place.
    DELETE FROM public.payroll_it_declaration_items i WHERE i.declaration_id = v_id AND i.firm_id = v_firm;
    INSERT INTO public.payroll_it_declaration_items
        (firm_id, declaration_id, section, label, amount_declared_paise, amount_verified_paise, status, proof_reference, proof_attachments)
    SELECT v_firm, v_id, x->>'section', coalesce(x->>'label', ''), coalesce((x->>'amount_declared_paise')::bigint, 0), 0, 'declared',
           coalesce(x->>'proof_reference', ''), coalesce(x->'proof_attachments', '[]'::jsonb)
      FROM jsonb_array_elements(coalesce(p_items, '[]'::jsonb)) AS x;

    RETURN v_id;
END;
$fn$;

-- The privileges and the security mode are not this migration's to change; it says so by checking them.
DO $$
BEGIN
    IF (SELECT p.prosecdef FROM pg_proc p WHERE p.oid = 'public.file_it_declaration(jsonb, jsonb, boolean)'::regprocedure) THEN
        RAISE EXCEPTION 'migration 936: file_it_declaration must be SECURITY INVOKER';
    END IF;
    IF has_function_privilege('anon', 'public.file_it_declaration(jsonb, jsonb, boolean)', 'EXECUTE')
       OR has_function_privilege('authenticated', 'public.file_it_declaration(jsonb, jsonb, boolean)', 'EXECUTE')
       OR NOT has_function_privilege('service_role', 'public.file_it_declaration(jsonb, jsonb, boolean)', 'EXECUTE') THEN
        RAISE EXCEPTION 'migration 936: file_it_declaration must be executable by the service role alone';
    END IF;
END
$$;

COMMIT;
