-- Migration 803: a due date extended by a notification moves every obligation it covers, in every firm (POST-B-324).
--
-- WHAT THE OWNER DECIDED (29-11-2026)
--   One central list of extensions, kept by the product for every firm. Each entry names its notification (and the form, the
--   period and the class or state it covers); an extension moves the due date for every client it covers in every firm, and a firm
--   cannot change a statutory date itself. The list ships EMPTY, and an entry goes in only from a notification that was read.
--
-- WHY IT WAS NEEDED
--   CBDT and CBIC extend due dates by notification several times a year. `domain/compliance_engine` derives every date by rule, so
--   an extension was a code edit and a deploy, and an obligation already stored kept its original date: after an extension the
--   deadline list called work late that the law said was not yet due.
--
-- WHAT THIS DOES
--   1. `public.due_date_extensions`: one row per extension: which obligation type, the periods it covers (by the obligation's own
--      period start, from and to, inclusive), the states it is limited to (NULL: everywhere; otherwise two-digit codes matched
--      against the client's state), the extended date, the notification as cited and its date, and what was read to record it.
--      Withdrawn, never deleted: a withdrawal keeps the moment, who and why.
--   2. `compliance_records.statutory_due_date` and `.due_date_extension_id`: an obligation an extension covers carries the
--      extension and the date the rule gave; `due_date` is the extended date, so every reader of `due_date` (the deadline list,
--      overdue counts, the health engine, escalations) sees the date the law now sets. Nothing else had to change for that.
--   3. `public.apply_due_date_extensions(type, firm, client)`: for the obligations of one type (or all types), one firm (or all) and
--      one client (or all), sets each obligation's date from the LATEST live extension that covers it and is later than its own
--      date, and puts back the rule's date where no live extension covers it any more. Run after an extension is recorded or
--      withdrawn (every firm), and after obligations are generated (one client). Idempotent: a second run changes nothing. A filed
--      obligation is moved as well, because an extension decides whether a filing made after the rule's date was on time.
--   The product holds no statutory date here: the table is empty until a person records a notification they have read.
--
-- WHO: the API alone, with its service-role client (the product's own administrators record and withdraw; the firm's screens read
--   through the API). Nothing is granted to the signed-in or anonymous roles.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.due_date_extensions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    obligation_type     TEXT NOT NULL,
    covers_from         DATE NOT NULL,
    covers_to           DATE NOT NULL,
    state_codes         TEXT[],
    extended_due_date   DATE NOT NULL,
    notification        TEXT NOT NULL,
    notification_date   DATE NOT NULL,
    read_from           TEXT NOT NULL,
    recorded_by_email   TEXT,
    recorded_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    withdrawn_at        TIMESTAMPTZ,
    withdrawn_by_email  TEXT,
    withdrawn_reason    TEXT,
    CONSTRAINT due_date_extensions_type_shape CHECK (obligation_type ~ '^[A-Z][A-Z0-9_]{1,39}$'),
    CONSTRAINT due_date_extensions_covers_in_order CHECK (covers_to >= covers_from),
    CONSTRAINT due_date_extensions_states_shape CHECK (
        state_codes IS NULL OR (cardinality(state_codes) BETWEEN 1 AND 40
                                AND array_to_string(state_codes, ',') ~ '^[0-9]{2}(,[0-9]{2})*$')),
    CONSTRAINT due_date_extensions_notification_said CHECK (length(btrim(notification)) BETWEEN 3 AND 300),
    CONSTRAINT due_date_extensions_read_from_said CHECK (length(btrim(read_from)) BETWEEN 3 AND 500),
    CONSTRAINT due_date_extensions_withdrawal_whole CHECK (
        (withdrawn_at IS NULL AND withdrawn_reason IS NULL)
        OR (withdrawn_at IS NOT NULL AND length(btrim(coalesce(withdrawn_reason, ''))) BETWEEN 3 AND 500))
);

CREATE INDEX IF NOT EXISTS idx_due_date_extensions_live
    ON public.due_date_extensions (obligation_type, covers_from, covers_to) WHERE withdrawn_at IS NULL;

COMMENT ON TABLE public.due_date_extensions IS
  'POST-B-324, migration 803. The central list of due-date extensions, each recorded from a notification that was read, for every '
  'firm. Ships empty. A live extension moves the due date of every obligation of its type whose period start it covers (in its '
  'states, where it names any). Withdrawn, never deleted.';

ALTER TABLE public.due_date_extensions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.due_date_extensions FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.due_date_extensions TO service_role;

ALTER TABLE public.compliance_records ADD COLUMN IF NOT EXISTS statutory_due_date DATE;
ALTER TABLE public.compliance_records ADD COLUMN IF NOT EXISTS due_date_extension_id UUID
    REFERENCES public.due_date_extensions(id) ON DELETE RESTRICT;
ALTER TABLE public.compliance_records DROP CONSTRAINT IF EXISTS compliance_records_extension_keeps_the_rules_date;
ALTER TABLE public.compliance_records ADD CONSTRAINT compliance_records_extension_keeps_the_rules_date
    CHECK ((due_date_extension_id IS NULL) = (statutory_due_date IS NULL));
CREATE INDEX IF NOT EXISTS idx_compliance_records_extension
    ON public.compliance_records (due_date_extension_id) WHERE due_date_extension_id IS NOT NULL;

COMMENT ON COLUMN public.compliance_records.statutory_due_date IS
  'POST-B-324, migration 803. The date the rule gave, kept while an extension (due_date_extension_id) sets due_date; NULL otherwise.';

CREATE OR REPLACE FUNCTION public.apply_due_date_extensions(p_obligation_type text DEFAULT NULL, p_firm_id uuid DEFAULT NULL,
                                                            p_client_id uuid DEFAULT NULL)
RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_extended integer;
    v_restored integer;
BEGIN
    WITH candidates AS (
        SELECT r.id, COALESCE(r.statutory_due_date, r.due_date) AS rule_date, r.obligation_type, r.period_start, c.state_code
        FROM public.compliance_records r
        JOIN public.clients c ON c.id = r.client_id
        WHERE r.deleted_at IS NULL
          AND (p_obligation_type IS NULL OR r.obligation_type = p_obligation_type)
          AND (p_firm_id IS NULL OR r.firm_id = p_firm_id)
          AND (p_client_id IS NULL OR r.client_id = p_client_id)
    ),
    best AS (
        SELECT DISTINCT ON (k.id) k.id AS record_id, k.rule_date, e.id AS extension_id, e.extended_due_date
        FROM candidates k
        JOIN public.due_date_extensions e
          ON e.withdrawn_at IS NULL
         AND e.obligation_type = k.obligation_type
         AND k.period_start BETWEEN e.covers_from AND e.covers_to
         AND (e.state_codes IS NULL OR k.state_code = ANY (e.state_codes))
         AND e.extended_due_date > k.rule_date
        ORDER BY k.id, e.extended_due_date DESC, e.recorded_at DESC, e.id
    )
    UPDATE public.compliance_records r
       SET statutory_due_date = b.rule_date, due_date = b.extended_due_date, due_date_extension_id = b.extension_id,
           updated_at = now()
      FROM best b
     WHERE r.id = b.record_id
       AND (r.due_date_extension_id IS DISTINCT FROM b.extension_id OR r.due_date IS DISTINCT FROM b.extended_due_date);
    GET DIAGNOSTICS v_extended = ROW_COUNT;

    UPDATE public.compliance_records r
       SET due_date = r.statutory_due_date, statutory_due_date = NULL, due_date_extension_id = NULL, updated_at = now()
     WHERE r.due_date_extension_id IS NOT NULL
       AND (p_obligation_type IS NULL OR r.obligation_type = p_obligation_type)
       AND (p_firm_id IS NULL OR r.firm_id = p_firm_id)
       AND (p_client_id IS NULL OR r.client_id = p_client_id)
       AND NOT EXISTS (
           SELECT 1 FROM public.due_date_extensions e JOIN public.clients c ON c.id = r.client_id
            WHERE e.id = r.due_date_extension_id AND e.withdrawn_at IS NULL
              AND r.period_start BETWEEN e.covers_from AND e.covers_to
              AND (e.state_codes IS NULL OR c.state_code = ANY (e.state_codes)));
    GET DIAGNOSTICS v_restored = ROW_COUNT;

    RETURN v_extended + v_restored;
END
$$;

COMMENT ON FUNCTION public.apply_due_date_extensions(text, uuid, uuid) IS
  'POST-B-324, migration 803. Sets each obligation''s due date from the latest live extension that covers it and is later than the '
  'rule''s date, and puts the rule''s date back where none covers it any more. NULL arguments: every type, firm or client. Returns '
  'how many obligations changed. Idempotent. Called by the API alone.';

REVOKE ALL ON FUNCTION public.apply_due_date_extensions(text, uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.apply_due_date_extensions(text, uuid, uuid) TO service_role;

DO $$
BEGIN
    IF has_table_privilege('authenticated', 'public.due_date_extensions', 'SELECT, INSERT, UPDATE, DELETE')
       OR has_table_privilege('anon', 'public.due_date_extensions', 'SELECT, INSERT, UPDATE, DELETE') THEN
        RAISE EXCEPTION 'migration 803: a signed-in or anonymous role still reaches due_date_extensions';
    END IF;
END $$;

COMMIT;
