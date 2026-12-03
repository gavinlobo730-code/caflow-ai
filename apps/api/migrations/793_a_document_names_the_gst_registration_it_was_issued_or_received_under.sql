-- Migration 793: a document names the GST registration it was issued or received under (POST-B-091, the schema).
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT WAS WRONG
-- ═════════════════════════════════════════════════════════════════
-- A client may hold several GSTINs (CGST s.25(1): one per State it supplies from; s.25(2)'s proviso: more than one in a State), and
-- since migration 390 each registration files its own GSTR-1 and GSTR-3B. But no sales invoice, purchase bill, credit or debit note
-- or receipt records which registration it belongs to, and every return is built from the client's documents. So a return built
-- "for" a second GSTIN contains ALL the client's documents (the screens say so: `documents_not_split_caveat`), a second registration's
-- GSTR-2B matches against every bill, and its amendments are never proposed. The owner decided on 29 November 2026 that this is built
-- before the pilots (multi-state clients are common among them): each document names its registration, defaulting to the client's
-- main one, and the returns, the 2B reconciliation and the amendments split by registration.
--
-- ═════════════════════════════════════════════════════════════════
-- WHAT THIS DOES (the schema only; the API, the editors and the return builders follow)
-- ═════════════════════════════════════════════════════════════════
--   1. `registration_gstin TEXT` on the seven documents a return reads: client_sales_invoices, credit_notes and sales_debit_notes (the
--      supply side, GSTR-1), receipts (an advance on which tax is paid, GSTR-1 Table 11), and purchase_bills, purchase_credit_notes and
--      debit_notes (the credit side, GSTR-3B Table 4 and the 2B reconciliation). The GSTIN as TEXT, not a key to a row, because the main
--      registration is `clients.gstin` and has no row (migration 390 keeps it there on purpose), and because a tax invoice prints the
--      supplier's GSTIN (CGST Rule 46(a)): the document keeps the number it was issued under even if the client's record changes later.
--   2. NULL MEANS THE CLIENT'S MAIN REGISTRATION, as the owner decided ("defaulting to the client's main one"). Every document written
--      before this has NULL and is read as the main registration's; nothing is back-filled, for the reason 390 gives (a copy of
--      `clients.gstin` would drift from it).
--   3. A CHECK holds the GSTIN's shape, and a trigger holds that it is the client's OWN registration: its `clients.gstin` or one of its
--      `client_gst_registrations` that has not been withdrawn (a withdrawn row was recorded in error, and its GSTIN may since be another
--      client's: 390's partial unique index frees it). A document naming another client's GSTIN, or a GSTIN nobody holds, is refused.
--      Whether the registration was in force on the document's date (`effective_from`, `effective_to`) is the API's question, asked
--      with the date in hand. The trigger asks only when the value is written or changed (an update that sets it to what it already
--      was asks nothing), so a later edit of an old document whose
--      client has since corrected its main GSTIN is not refused for a number the document legitimately carries.
--   4. An index on (client_id, registration_gstin) on each table, for the per-registration return builds that follow.
--
-- DEPLOY ORDER: nothing reads or writes the column until the next change; the API works as before when this applies.
-- Idempotent. Reversible: 793_..._rollback.sql drops the trigger, the function, the indexes and the columns (what was recorded is lost).

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE OR REPLACE FUNCTION public.a_document_names_one_of_its_clients_registrations()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF NEW.registration_gstin IS NULL THEN
        RETURN NEW;
    END IF;
    -- An update that names the column but leaves its value alone (a whole-row save of an old document) asks nothing.
    IF TG_OP = 'UPDATE' AND NEW.registration_gstin IS NOT DISTINCT FROM OLD.registration_gstin THEN
        RETURN NEW;
    END IF;
    IF EXISTS (SELECT 1 FROM public.clients c WHERE c.id = NEW.client_id AND c.gstin = NEW.registration_gstin)
       OR EXISTS (SELECT 1 FROM public.client_gst_registrations r
                  WHERE r.client_id = NEW.client_id AND r.gstin = NEW.registration_gstin AND r.deleted_at IS NULL) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'The GSTIN % is not a registration of this client, so a document cannot be issued or received under it.',
        NEW.registration_gstin
        USING ERRCODE = '23514';
END;
$$;

COMMENT ON FUNCTION public.a_document_names_one_of_its_clients_registrations() IS
  'POST-B-091, migration 793. A document''s registration_gstin is its client''s own: clients.gstin or one of its live client_gst_registrations. '
  'NULL is the client''s main registration. Asked on insert and when the value changes.';

-- One plain statement per table, not a loop over their names: `core/schema_guard` reads each ALTER TABLE ... ADD COLUMN to know
-- which columns production must have, and a table name built at run time is one it cannot read.
--
-- THE TRIGGER'S NAME SETS ITS TURN. Postgres fires the BEFORE triggers of a table in the order of their names, and migration 541's
-- `a_document_that_is_not_a_draft_keeps_its_particulars` must answer first: a signed-in edit of an issued document's registration
-- is refused as a frozen particular, in that trigger's words, before this one asks whose GSTIN it is. A name beginning "the_" comes
-- after it.

ALTER TABLE public.client_sales_invoices ADD COLUMN IF NOT EXISTS registration_gstin TEXT;
ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_registration_gstin_shape;
ALTER TABLE public.client_sales_invoices ADD CONSTRAINT client_sales_invoices_registration_gstin_shape
  CHECK (registration_gstin IS NULL OR registration_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
COMMENT ON COLUMN public.client_sales_invoices.registration_gstin IS 'POST-B-091, migration 793: the client''s GST registration this document was issued or received under. NULL is the client''s main registration (clients.gstin). A trigger holds that it is the client''s own.';
DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.client_sales_invoices;
CREATE TRIGGER the_registration_a_document_names_is_its_clients_own
  BEFORE INSERT OR UPDATE OF registration_gstin ON public.client_sales_invoices
  FOR EACH ROW EXECUTE FUNCTION public.a_document_names_one_of_its_clients_registrations();
CREATE INDEX IF NOT EXISTS idx_client_sales_invoices_registration ON public.client_sales_invoices (client_id, registration_gstin);

ALTER TABLE public.credit_notes ADD COLUMN IF NOT EXISTS registration_gstin TEXT;
ALTER TABLE public.credit_notes DROP CONSTRAINT IF EXISTS credit_notes_registration_gstin_shape;
ALTER TABLE public.credit_notes ADD CONSTRAINT credit_notes_registration_gstin_shape
  CHECK (registration_gstin IS NULL OR registration_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
COMMENT ON COLUMN public.credit_notes.registration_gstin IS 'POST-B-091, migration 793: the client''s GST registration this document was issued or received under. NULL is the client''s main registration (clients.gstin). A trigger holds that it is the client''s own.';
DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.credit_notes;
CREATE TRIGGER the_registration_a_document_names_is_its_clients_own
  BEFORE INSERT OR UPDATE OF registration_gstin ON public.credit_notes
  FOR EACH ROW EXECUTE FUNCTION public.a_document_names_one_of_its_clients_registrations();
CREATE INDEX IF NOT EXISTS idx_credit_notes_registration ON public.credit_notes (client_id, registration_gstin);

ALTER TABLE public.sales_debit_notes ADD COLUMN IF NOT EXISTS registration_gstin TEXT;
ALTER TABLE public.sales_debit_notes DROP CONSTRAINT IF EXISTS sales_debit_notes_registration_gstin_shape;
ALTER TABLE public.sales_debit_notes ADD CONSTRAINT sales_debit_notes_registration_gstin_shape
  CHECK (registration_gstin IS NULL OR registration_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
COMMENT ON COLUMN public.sales_debit_notes.registration_gstin IS 'POST-B-091, migration 793: the client''s GST registration this document was issued or received under. NULL is the client''s main registration (clients.gstin). A trigger holds that it is the client''s own.';
DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.sales_debit_notes;
CREATE TRIGGER the_registration_a_document_names_is_its_clients_own
  BEFORE INSERT OR UPDATE OF registration_gstin ON public.sales_debit_notes
  FOR EACH ROW EXECUTE FUNCTION public.a_document_names_one_of_its_clients_registrations();
CREATE INDEX IF NOT EXISTS idx_sales_debit_notes_registration ON public.sales_debit_notes (client_id, registration_gstin);

ALTER TABLE public.receipts ADD COLUMN IF NOT EXISTS registration_gstin TEXT;
ALTER TABLE public.receipts DROP CONSTRAINT IF EXISTS receipts_registration_gstin_shape;
ALTER TABLE public.receipts ADD CONSTRAINT receipts_registration_gstin_shape
  CHECK (registration_gstin IS NULL OR registration_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
COMMENT ON COLUMN public.receipts.registration_gstin IS 'POST-B-091, migration 793: the client''s GST registration this document was issued or received under. NULL is the client''s main registration (clients.gstin). A trigger holds that it is the client''s own.';
DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.receipts;
CREATE TRIGGER the_registration_a_document_names_is_its_clients_own
  BEFORE INSERT OR UPDATE OF registration_gstin ON public.receipts
  FOR EACH ROW EXECUTE FUNCTION public.a_document_names_one_of_its_clients_registrations();
CREATE INDEX IF NOT EXISTS idx_receipts_registration ON public.receipts (client_id, registration_gstin);

ALTER TABLE public.purchase_bills ADD COLUMN IF NOT EXISTS registration_gstin TEXT;
ALTER TABLE public.purchase_bills DROP CONSTRAINT IF EXISTS purchase_bills_registration_gstin_shape;
ALTER TABLE public.purchase_bills ADD CONSTRAINT purchase_bills_registration_gstin_shape
  CHECK (registration_gstin IS NULL OR registration_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
COMMENT ON COLUMN public.purchase_bills.registration_gstin IS 'POST-B-091, migration 793: the client''s GST registration this document was issued or received under. NULL is the client''s main registration (clients.gstin). A trigger holds that it is the client''s own.';
DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.purchase_bills;
CREATE TRIGGER the_registration_a_document_names_is_its_clients_own
  BEFORE INSERT OR UPDATE OF registration_gstin ON public.purchase_bills
  FOR EACH ROW EXECUTE FUNCTION public.a_document_names_one_of_its_clients_registrations();
CREATE INDEX IF NOT EXISTS idx_purchase_bills_registration ON public.purchase_bills (client_id, registration_gstin);

ALTER TABLE public.purchase_credit_notes ADD COLUMN IF NOT EXISTS registration_gstin TEXT;
ALTER TABLE public.purchase_credit_notes DROP CONSTRAINT IF EXISTS purchase_credit_notes_registration_gstin_shape;
ALTER TABLE public.purchase_credit_notes ADD CONSTRAINT purchase_credit_notes_registration_gstin_shape
  CHECK (registration_gstin IS NULL OR registration_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
COMMENT ON COLUMN public.purchase_credit_notes.registration_gstin IS 'POST-B-091, migration 793: the client''s GST registration this document was issued or received under. NULL is the client''s main registration (clients.gstin). A trigger holds that it is the client''s own.';
DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.purchase_credit_notes;
CREATE TRIGGER the_registration_a_document_names_is_its_clients_own
  BEFORE INSERT OR UPDATE OF registration_gstin ON public.purchase_credit_notes
  FOR EACH ROW EXECUTE FUNCTION public.a_document_names_one_of_its_clients_registrations();
CREATE INDEX IF NOT EXISTS idx_purchase_credit_notes_registration ON public.purchase_credit_notes (client_id, registration_gstin);

ALTER TABLE public.debit_notes ADD COLUMN IF NOT EXISTS registration_gstin TEXT;
ALTER TABLE public.debit_notes DROP CONSTRAINT IF EXISTS debit_notes_registration_gstin_shape;
ALTER TABLE public.debit_notes ADD CONSTRAINT debit_notes_registration_gstin_shape
  CHECK (registration_gstin IS NULL OR registration_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
COMMENT ON COLUMN public.debit_notes.registration_gstin IS 'POST-B-091, migration 793: the client''s GST registration this document was issued or received under. NULL is the client''s main registration (clients.gstin). A trigger holds that it is the client''s own.';
DROP TRIGGER IF EXISTS the_registration_a_document_names_is_its_clients_own ON public.debit_notes;
CREATE TRIGGER the_registration_a_document_names_is_its_clients_own
  BEFORE INSERT OR UPDATE OF registration_gstin ON public.debit_notes
  FOR EACH ROW EXECUTE FUNCTION public.a_document_names_one_of_its_clients_registrations();
CREATE INDEX IF NOT EXISTS idx_debit_notes_registration ON public.debit_notes (client_id, registration_gstin);

-- ── what must hold ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['client_sales_invoices', 'credit_notes', 'sales_debit_notes', 'receipts',
                             'purchase_bills', 'purchase_credit_notes', 'debit_notes'] LOOP
        IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                       WHERE table_schema = 'public' AND table_name = t AND column_name = 'registration_gstin') THEN
            RAISE EXCEPTION 'migration 793: % has no registration_gstin', t;
        END IF;
        IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = format('public.%I', t)::regclass
                       AND tgname = 'the_registration_a_document_names_is_its_clients_own' AND NOT tgisinternal) THEN
            RAISE EXCEPTION 'migration 793: % has no registration trigger', t;
        END IF;
    END LOOP;
END $$;

COMMIT;
