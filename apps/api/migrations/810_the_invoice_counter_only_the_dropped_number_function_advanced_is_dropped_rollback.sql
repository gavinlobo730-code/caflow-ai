-- Rollback of migration 810.
--
-- Recreates the empty table as a database built from the migrations held it just before 810: migration 124's shape and comment,
-- row security on with the one firm policy, SELECT for a signed-in session (migration 513 had revoked its writes) and the
-- service role's verbs. Nothing writes it: `next_invoice_number`, its only writer, is gone (migration 805 does not recreate it).

CREATE TABLE IF NOT EXISTS public.invoice_sequences (
    firm_id     UUID        NOT NULL PRIMARY KEY REFERENCES public.firms(id) ON DELETE CASCADE,
    last_number INTEGER     NOT NULL DEFAULT 0,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE public.invoice_sequences IS
  'Atomic per-firm invoice sequence counter. Mutated only via next_invoice_number().';
ALTER TABLE public.invoice_sequences ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS invoice_sequences_own_firm ON public.invoice_sequences;
CREATE POLICY invoice_sequences_own_firm ON public.invoice_sequences
  USING (firm_id = (SELECT public.get_my_firm_id()));
GRANT SELECT ON public.invoice_sequences TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.invoice_sequences TO service_role;
