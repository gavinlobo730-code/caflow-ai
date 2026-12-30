-- Migration 1006: a credit or a debit note is in the currency of the document it corrects (ledger POST-A-585).
--
-- WHAT WAS MISSING
--   An invoice or a bill in a foreign currency carries two amounts that move together, its rupees and its own currency. A note carried rupees only, so the API
--   refused every credit and debit note against one (POST-A-579): a CA whose client's buyer abroad returned goods had no way to record it.
--
-- WHAT THIS DOES
--   1. Each of the four notes has a currency. Its lines are in it, as the document's are; its header stays in rupees at the rate frozen on the document, because
--      a note corrects the value of THAT supply (CGST Act s.34(1) and (3)) and that value was taken at the rate of that supply's own day (CGST Rules, rule 34).
--      `rate_basis` keeps the answer to the one point Accounting Standard 11 leaves open (paragraphs 9 and 14): whether the books take the note at that same rate, or
--      at the rate of its own day with the difference an exchange gain or loss. The person who issues it says, and it is not chosen here.
--   2. The invoice and the bill have the two amounts beside their rupee ones (`credited_txn`, `debit_note_txn`; `debited_txn`, `credit_note_txn`) and what is
--      open in their currency counts them.
--   3. The three functions that settle a document in its currency (a receipt, a payment, an advance applied) measure it by what is open, and compare what is open
--      with what their caller read. Until now they took the total less what was paid, which a note does not change.
--   4. What a note is worth beyond what its document still owes is the party's credit, in the note's currency, kept on the note; a note in rupees keeps it the same
--      way. `apply_foreign_advance_atomic` puts it against another document of that party in that currency, with the exchange difference between the two rates, exactly
--      as it does for an advance.
--   5. A note is issued in ONE transaction (`issue_note_atomic`): the document moves, the entry is posted and the note is marked issued, or none of it happens. The API did
--      these in four statements, and a note whose last one failed was a draft whose invoice had already moved: issued again, it kept the same money a second time as the
--      party's credit. Two notes issued at the same moment are held to what the document charged under its lock.
--   6. Three reads: a party's opening position (a note in its own currency, and what applying one moved), what each class of supplier was owed on a past day (the day
--      a note was applied, and a bill settled by a manual journal, which it left out), and the annual return's purchases by code (a foreign note's lines in rupees).
--
-- NOTHING CHANGES FOR A DOCUMENT IN RUPEES: every new amount is nil and every new column empty. No note in the database is in a foreign currency, because none could be.
-- Rollback: 1006_a_credit_or_debit_note_is_in_the_currency_of_the_document_it_corrects_rollback.sql, which refuses once a note in a foreign currency is on record.
BEGIN;

SELECT set_config('lock_timeout', '15s', true);

-- ── 1. The notes ────────────────────────────────────────────────────────────
ALTER TABLE public.credit_notes
  ADD COLUMN IF NOT EXISTS txn_currency      char(3)       NOT NULL DEFAULT 'INR' REFERENCES public.currencies(code),
  ADD COLUMN IF NOT EXISTS exchange_rate     numeric(18,8) NOT NULL DEFAULT 1 CHECK (exchange_rate > 0),
  ADD COLUMN IF NOT EXISTS txn_taxable       bigint,
  ADD COLUMN IF NOT EXISTS txn_total_gst     bigint,
  ADD COLUMN IF NOT EXISTS txn_total         bigint,
  ADD COLUMN IF NOT EXISTS rate_basis        text,
  ADD COLUMN IF NOT EXISTS books_rate        numeric(18,8),
  ADD COLUMN IF NOT EXISTS books_rate_source text,
  ADD COLUMN IF NOT EXISTS party_paise       bigint,
  ADD COLUMN IF NOT EXISTS applied_txn       bigint        NOT NULL DEFAULT 0;
ALTER TABLE public.credit_notes DROP CONSTRAINT IF EXISTS credit_notes_a_note_abroad_is_whole;
ALTER TABLE public.credit_notes ADD CONSTRAINT credit_notes_a_note_abroad_is_whole CHECK (
  (txn_currency = 'INR' AND rate_basis IS NULL AND books_rate IS NULL AND party_paise IS NULL AND applied_txn = 0)
  OR (txn_currency <> 'INR' AND txn_taxable IS NOT NULL AND txn_total_gst IS NOT NULL AND txn_total IS NOT NULL
      AND (rate_basis IS NULL OR rate_basis = 'document_rate' OR (rate_basis = 'own_day_rate' AND COALESCE(books_rate, 0) > 0))
      AND (status = 'draft' OR (rate_basis IS NOT NULL AND party_paise IS NOT NULL))));
ALTER TABLE public.debit_notes
  ADD COLUMN IF NOT EXISTS txn_currency      char(3)       NOT NULL DEFAULT 'INR' REFERENCES public.currencies(code),
  ADD COLUMN IF NOT EXISTS exchange_rate     numeric(18,8) NOT NULL DEFAULT 1 CHECK (exchange_rate > 0),
  ADD COLUMN IF NOT EXISTS txn_taxable       bigint,
  ADD COLUMN IF NOT EXISTS txn_total_gst     bigint,
  ADD COLUMN IF NOT EXISTS txn_total         bigint,
  ADD COLUMN IF NOT EXISTS rate_basis        text,
  ADD COLUMN IF NOT EXISTS books_rate        numeric(18,8),
  ADD COLUMN IF NOT EXISTS books_rate_source text,
  ADD COLUMN IF NOT EXISTS party_paise       bigint,
  ADD COLUMN IF NOT EXISTS applied_txn       bigint        NOT NULL DEFAULT 0;
ALTER TABLE public.debit_notes DROP CONSTRAINT IF EXISTS debit_notes_a_note_abroad_is_whole;
ALTER TABLE public.debit_notes ADD CONSTRAINT debit_notes_a_note_abroad_is_whole CHECK (
  (txn_currency = 'INR' AND rate_basis IS NULL AND books_rate IS NULL AND party_paise IS NULL AND applied_txn = 0)
  OR (txn_currency <> 'INR' AND txn_taxable IS NOT NULL AND txn_total_gst IS NOT NULL AND txn_total IS NOT NULL
      AND (rate_basis IS NULL OR rate_basis = 'document_rate' OR (rate_basis = 'own_day_rate' AND COALESCE(books_rate, 0) > 0))
      AND (status = 'draft' OR (rate_basis IS NOT NULL AND party_paise IS NOT NULL))));
ALTER TABLE public.sales_debit_notes
  ADD COLUMN IF NOT EXISTS txn_currency      char(3)       NOT NULL DEFAULT 'INR' REFERENCES public.currencies(code),
  ADD COLUMN IF NOT EXISTS exchange_rate     numeric(18,8) NOT NULL DEFAULT 1 CHECK (exchange_rate > 0),
  ADD COLUMN IF NOT EXISTS txn_taxable       bigint,
  ADD COLUMN IF NOT EXISTS txn_total_gst     bigint,
  ADD COLUMN IF NOT EXISTS txn_total         bigint,
  ADD COLUMN IF NOT EXISTS rate_basis        text,
  ADD COLUMN IF NOT EXISTS books_rate        numeric(18,8),
  ADD COLUMN IF NOT EXISTS books_rate_source text,
  ADD COLUMN IF NOT EXISTS party_paise       bigint,
  ADD COLUMN IF NOT EXISTS applied_txn       bigint        NOT NULL DEFAULT 0;
ALTER TABLE public.sales_debit_notes DROP CONSTRAINT IF EXISTS sales_debit_notes_a_note_abroad_is_whole;
ALTER TABLE public.sales_debit_notes ADD CONSTRAINT sales_debit_notes_a_note_abroad_is_whole CHECK (
  (txn_currency = 'INR' AND rate_basis IS NULL AND books_rate IS NULL AND party_paise IS NULL AND applied_txn = 0)
  OR (txn_currency <> 'INR' AND txn_taxable IS NOT NULL AND txn_total_gst IS NOT NULL AND txn_total IS NOT NULL
      AND (rate_basis IS NULL OR rate_basis = 'document_rate' OR (rate_basis = 'own_day_rate' AND COALESCE(books_rate, 0) > 0))
      AND (status = 'draft' OR (rate_basis IS NOT NULL AND party_paise IS NOT NULL))));
ALTER TABLE public.purchase_credit_notes
  ADD COLUMN IF NOT EXISTS txn_currency      char(3)       NOT NULL DEFAULT 'INR' REFERENCES public.currencies(code),
  ADD COLUMN IF NOT EXISTS exchange_rate     numeric(18,8) NOT NULL DEFAULT 1 CHECK (exchange_rate > 0),
  ADD COLUMN IF NOT EXISTS txn_taxable       bigint,
  ADD COLUMN IF NOT EXISTS txn_total_gst     bigint,
  ADD COLUMN IF NOT EXISTS txn_total         bigint,
  ADD COLUMN IF NOT EXISTS rate_basis        text,
  ADD COLUMN IF NOT EXISTS books_rate        numeric(18,8),
  ADD COLUMN IF NOT EXISTS books_rate_source text,
  ADD COLUMN IF NOT EXISTS party_paise       bigint,
  ADD COLUMN IF NOT EXISTS applied_txn       bigint        NOT NULL DEFAULT 0;
ALTER TABLE public.purchase_credit_notes DROP CONSTRAINT IF EXISTS purchase_credit_notes_a_note_abroad_is_whole;
ALTER TABLE public.purchase_credit_notes ADD CONSTRAINT purchase_credit_notes_a_note_abroad_is_whole CHECK (
  (txn_currency = 'INR' AND rate_basis IS NULL AND books_rate IS NULL AND party_paise IS NULL AND applied_txn = 0)
  OR (txn_currency <> 'INR' AND txn_taxable IS NOT NULL AND txn_total_gst IS NOT NULL AND txn_total IS NOT NULL
      AND (rate_basis IS NULL OR rate_basis = 'document_rate' OR (rate_basis = 'own_day_rate' AND COALESCE(books_rate, 0) > 0))
      AND (status = 'draft' OR (rate_basis IS NOT NULL AND party_paise IS NOT NULL))));
COMMENT ON COLUMN public.credit_notes.txn_currency IS 'The currency of the document this credit note corrects. Its lines are in it; its header is in rupees at exchange_rate. Migration 1006.';
COMMENT ON COLUMN public.credit_notes.exchange_rate IS 'The rate frozen on the document this credit note corrects, which is the rate of the value it corrects (CGST Act s.34 with rule 34). Migration 1006.';
COMMENT ON COLUMN public.credit_notes.rate_basis IS 'How the books take this credit note, chosen by the person who issued it: document_rate, at the rate of the document it corrects, or own_day_rate, at the rate of its own day with the difference an exchange gain or loss (AS 11 paragraphs 9 and 14 leave it open). NULL in rupees and on a draft nobody has answered it for.';
COMMENT ON COLUMN public.credit_notes.books_rate IS 'The rate of the note''s own day, where rate_basis is own_day_rate.';
COMMENT ON COLUMN public.credit_notes.party_paise IS 'The rupees this credit note moved the party''s account by. NULL in rupees: total_paise. It differs from total_paise where the note cleared the last of its document''s currency, and took the last of its rupees with it, or where the note was taken at its own day''s rate.';
COMMENT ON COLUMN public.credit_notes.applied_txn IS 'How much of txn_total has been put against documents; applied_paise is the same in the rupees of party_paise. Nil in rupees.';
COMMENT ON COLUMN public.debit_notes.txn_currency IS 'The currency of the document this debit note corrects. Its lines are in it; its header is in rupees at exchange_rate. Migration 1006.';
COMMENT ON COLUMN public.debit_notes.exchange_rate IS 'The rate frozen on the document this debit note corrects, which is the rate of the value it corrects (CGST Act s.34 with rule 34). Migration 1006.';
COMMENT ON COLUMN public.debit_notes.rate_basis IS 'How the books take this debit note, chosen by the person who issued it: document_rate, at the rate of the document it corrects, or own_day_rate, at the rate of its own day with the difference an exchange gain or loss (AS 11 paragraphs 9 and 14 leave it open). NULL in rupees and on a draft nobody has answered it for.';
COMMENT ON COLUMN public.debit_notes.books_rate IS 'The rate of the note''s own day, where rate_basis is own_day_rate.';
COMMENT ON COLUMN public.debit_notes.party_paise IS 'The rupees this debit note moved the party''s account by. NULL in rupees: total_paise. It differs from total_paise where the note cleared the last of its document''s currency, and took the last of its rupees with it, or where the note was taken at its own day''s rate.';
COMMENT ON COLUMN public.debit_notes.applied_txn IS 'How much of txn_total has been put against documents; applied_paise is the same in the rupees of party_paise. Nil in rupees.';
COMMENT ON COLUMN public.sales_debit_notes.txn_currency IS 'The currency of the document this sales debit note corrects. Its lines are in it; its header is in rupees at exchange_rate. Migration 1006.';
COMMENT ON COLUMN public.sales_debit_notes.exchange_rate IS 'The rate frozen on the document this sales debit note corrects, which is the rate of the value it corrects (CGST Act s.34 with rule 34). Migration 1006.';
COMMENT ON COLUMN public.sales_debit_notes.rate_basis IS 'How the books take this sales debit note, chosen by the person who issued it: document_rate, at the rate of the document it corrects, or own_day_rate, at the rate of its own day with the difference an exchange gain or loss (AS 11 paragraphs 9 and 14 leave it open). NULL in rupees and on a draft nobody has answered it for.';
COMMENT ON COLUMN public.sales_debit_notes.books_rate IS 'The rate of the note''s own day, where rate_basis is own_day_rate.';
COMMENT ON COLUMN public.sales_debit_notes.party_paise IS 'The rupees this sales debit note moved the party''s account by. NULL in rupees: total_paise. It differs from total_paise where the note cleared the last of its document''s currency, and took the last of its rupees with it, or where the note was taken at its own day''s rate.';
COMMENT ON COLUMN public.sales_debit_notes.applied_txn IS 'How much of txn_total has been put against documents; applied_paise is the same in the rupees of party_paise. Nil in rupees.';
COMMENT ON COLUMN public.purchase_credit_notes.txn_currency IS 'The currency of the document this purchase credit note corrects. Its lines are in it; its header is in rupees at exchange_rate. Migration 1006.';
COMMENT ON COLUMN public.purchase_credit_notes.exchange_rate IS 'The rate frozen on the document this purchase credit note corrects, which is the rate of the value it corrects (CGST Act s.34 with rule 34). Migration 1006.';
COMMENT ON COLUMN public.purchase_credit_notes.rate_basis IS 'How the books take this purchase credit note, chosen by the person who issued it: document_rate, at the rate of the document it corrects, or own_day_rate, at the rate of its own day with the difference an exchange gain or loss (AS 11 paragraphs 9 and 14 leave it open). NULL in rupees and on a draft nobody has answered it for.';
COMMENT ON COLUMN public.purchase_credit_notes.books_rate IS 'The rate of the note''s own day, where rate_basis is own_day_rate.';
COMMENT ON COLUMN public.purchase_credit_notes.party_paise IS 'The rupees this purchase credit note moved the party''s account by. NULL in rupees: total_paise. It differs from total_paise where the note cleared the last of its document''s currency, and took the last of its rupees with it, or where the note was taken at its own day''s rate.';
COMMENT ON COLUMN public.purchase_credit_notes.applied_txn IS 'How much of txn_total has been put against documents; applied_paise is the same in the rupees of party_paise. Nil in rupees.';
ALTER TABLE public.credit_notes ADD COLUMN IF NOT EXISTS left_paise bigint GENERATED ALWAYS AS (COALESCE(party_paise, total_paise) - applied_paise) STORED;
COMMENT ON COLUMN public.credit_notes.left_paise IS 'The rupees of this credit note no document has taken: the party''s credit, once it is issued. Generated, so it cannot drift from its parts, and so a report can ask for the notes that have some left instead of reading them all (as migration 278 did for a document). Migration 1006.';
CREATE INDEX IF NOT EXISTS idx_credit_notes_with_credit_left ON public.credit_notes (firm_id, client_id) WHERE status = 'issued' AND left_paise > 0;
ALTER TABLE public.debit_notes ADD COLUMN IF NOT EXISTS left_paise bigint GENERATED ALWAYS AS (COALESCE(party_paise, total_paise) - applied_paise) STORED;
COMMENT ON COLUMN public.debit_notes.left_paise IS 'The rupees of this debit note no document has taken: the party''s credit, once it is issued. Generated, so it cannot drift from its parts, and so a report can ask for the notes that have some left instead of reading them all (as migration 278 did for a document). Migration 1006.';
CREATE INDEX IF NOT EXISTS idx_debit_notes_with_credit_left ON public.debit_notes (firm_id, client_id) WHERE status = 'issued' AND left_paise > 0;

ALTER TABLE public.credit_note_allocations
  ADD COLUMN IF NOT EXISTS allocated_txn bigint,
  ADD COLUMN IF NOT EXISTS applied_on    date,
  ADD COLUMN IF NOT EXISTS advance_paise bigint,
  ADD COLUMN IF NOT EXISTS fx_entry_id   uuid;
ALTER TABLE public.credit_note_allocations DROP CONSTRAINT IF EXISTS credit_note_allocations_allocated_paise_check;
ALTER TABLE public.credit_note_allocations ADD CONSTRAINT credit_note_allocations_allocated_paise_check CHECK (allocated_paise > 0 OR (allocated_paise = 0 AND COALESCE(allocated_txn, 0) > 0));
ALTER TABLE public.credit_note_allocations DROP CONSTRAINT IF EXISTS credit_note_allocations_an_application_is_whole;
ALTER TABLE public.credit_note_allocations ADD CONSTRAINT credit_note_allocations_an_application_is_whole CHECK (
  (applied_on IS NULL AND advance_paise IS NULL AND fx_entry_id IS NULL)
  OR (applied_on IS NOT NULL AND advance_paise IS NOT NULL AND advance_paise >= 0 AND (fx_entry_id IS NOT NULL OR advance_paise = allocated_paise)));
-- A note corrects its own document once, and what is left of it may be put against another, or against the same one again, on a later day.
ALTER TABLE public.credit_note_allocations DROP CONSTRAINT IF EXISTS credit_note_allocations_credit_note_id_sales_invoice_id_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_credit_note_allocations_with_the_note ON public.credit_note_allocations (credit_note_id, sales_invoice_id) WHERE applied_on IS NULL;
COMMENT ON COLUMN public.credit_note_allocations.allocated_txn IS 'The same in the currency of the note and its document; NULL in rupees. Migration 1006.';
COMMENT ON COLUMN public.credit_note_allocations.applied_on IS 'The day what was left of the note was put against this document; NULL where the note was issued to correct it. Migration 1006.';
COMMENT ON COLUMN public.credit_note_allocations.advance_paise IS 'What this part of the note was carried at in rupees; allocated_paise is what the document was booked at.';
ALTER TABLE public.debit_note_allocations
  ADD COLUMN IF NOT EXISTS allocated_txn bigint,
  ADD COLUMN IF NOT EXISTS applied_on    date,
  ADD COLUMN IF NOT EXISTS advance_paise bigint,
  ADD COLUMN IF NOT EXISTS fx_entry_id   uuid;
ALTER TABLE public.debit_note_allocations DROP CONSTRAINT IF EXISTS debit_note_allocations_allocated_paise_check;
ALTER TABLE public.debit_note_allocations ADD CONSTRAINT debit_note_allocations_allocated_paise_check CHECK (allocated_paise > 0 OR (allocated_paise = 0 AND COALESCE(allocated_txn, 0) > 0));
ALTER TABLE public.debit_note_allocations DROP CONSTRAINT IF EXISTS debit_note_allocations_an_application_is_whole;
ALTER TABLE public.debit_note_allocations ADD CONSTRAINT debit_note_allocations_an_application_is_whole CHECK (
  (applied_on IS NULL AND advance_paise IS NULL AND fx_entry_id IS NULL)
  OR (applied_on IS NOT NULL AND advance_paise IS NOT NULL AND advance_paise >= 0 AND (fx_entry_id IS NOT NULL OR advance_paise = allocated_paise)));
-- A note corrects its own document once, and what is left of it may be put against another, or against the same one again, on a later day.
ALTER TABLE public.debit_note_allocations DROP CONSTRAINT IF EXISTS debit_note_allocations_debit_note_id_purchase_bill_id_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_debit_note_allocations_with_the_note ON public.debit_note_allocations (debit_note_id, purchase_bill_id) WHERE applied_on IS NULL;
COMMENT ON COLUMN public.debit_note_allocations.allocated_txn IS 'The same in the currency of the note and its document; NULL in rupees. Migration 1006.';
COMMENT ON COLUMN public.debit_note_allocations.applied_on IS 'The day what was left of the note was put against this document; NULL where the note was issued to correct it. Migration 1006.';
COMMENT ON COLUMN public.debit_note_allocations.advance_paise IS 'What this part of the note was carried at in rupees; allocated_paise is what the document was booked at.';
ALTER TABLE public.sales_debit_note_allocations ADD COLUMN IF NOT EXISTS allocated_txn bigint;
ALTER TABLE public.purchase_credit_note_allocations ADD COLUMN IF NOT EXISTS allocated_txn bigint;
-- A note that raises a document is all taken by it, once: a second row would be the same issue counted twice. The other two tables have had this since they were made.
CREATE UNIQUE INDEX IF NOT EXISTS uq_sales_debit_note_allocations_with_the_note ON public.sales_debit_note_allocations (debit_note_id, sales_invoice_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_purchase_credit_note_allocations_with_the_note ON public.purchase_credit_note_allocations (credit_note_id, purchase_bill_id);
COMMENT ON COLUMN public.sales_debit_note_allocations.allocated_txn IS 'The same in the currency of the note and its invoice; NULL in rupees. Migration 1006.';
COMMENT ON COLUMN public.purchase_credit_note_allocations.allocated_txn IS 'The same in the currency of the note and its bill; NULL in rupees. Migration 1006.';

-- ── 2. The invoice and the bill ─────────────────────────────────────────────
ALTER TABLE public.client_sales_invoices
  ADD COLUMN IF NOT EXISTS credited_txn bigint NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS debit_note_txn bigint NOT NULL DEFAULT 0;
COMMENT ON COLUMN public.client_sales_invoices.credited_txn IS 'What credit notes have taken off this invoice in ITS currency; the rupees are credited_paise. Nil on a invoice in rupees. Migration 1006.';
COMMENT ON COLUMN public.client_sales_invoices.debit_note_txn IS 'What debit notes have added to this invoice in ITS currency; the rupees are debit_note_paise. Nil on a invoice in rupees. Migration 1006.';
DO $open$
BEGIN
  -- Dropped and added again, in this one transaction: PostgreSQL 16 cannot change the expression of a generated column. Nothing but its index stands on it.
  IF NOT COALESCE((SELECT pg_get_expr(d.adbin, d.adrelid) FROM pg_attrdef d JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum
       WHERE a.attrelid = 'public.client_sales_invoices'::regclass AND a.attname = 'txn_outstanding' AND NOT a.attisdropped) LIKE '%credited_txn%', false) THEN
    DROP INDEX IF EXISTS public.idx_csi_open_foreign;
    ALTER TABLE public.client_sales_invoices DROP COLUMN IF EXISTS txn_outstanding;
    ALTER TABLE public.client_sales_invoices ADD COLUMN txn_outstanding bigint GENERATED ALWAYS AS (COALESCE(txn_total, 0) + COALESCE(debit_note_txn, 0) - COALESCE(paid_txn, 0) - COALESCE(credited_txn, 0)) STORED;
    COMMENT ON COLUMN public.client_sales_invoices.txn_outstanding IS 'What is still open on this invoice in ITS currency, in minor units: txn_total + debit_note_txn - paid_txn - credited_txn. Generated, so it cannot drift from its parts. The rupee figure is outstanding_paise (migration 278). Migrations 280 and 1006.';
    CREATE INDEX idx_csi_open_foreign ON public.client_sales_invoices (firm_id, client_id, invoice_date)
      WHERE txn_currency <> 'INR' AND txn_outstanding > 0 AND status NOT IN ('draft', 'cancelled', 'paid');
  END IF;
END $open$;
ALTER TABLE public.purchase_bills
  ADD COLUMN IF NOT EXISTS debited_txn bigint NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS credit_note_txn bigint NOT NULL DEFAULT 0;
COMMENT ON COLUMN public.purchase_bills.debited_txn IS 'What debit notes have taken off this bill in ITS currency; the rupees are debited_paise. Nil on a bill in rupees. Migration 1006.';
COMMENT ON COLUMN public.purchase_bills.credit_note_txn IS 'What credit notes have added to this bill in ITS currency; the rupees are credit_note_paise. Nil on a bill in rupees. Migration 1006.';
DO $open$
BEGIN
  -- Dropped and added again, in this one transaction: PostgreSQL 16 cannot change the expression of a generated column. Nothing but its index stands on it.
  IF NOT COALESCE((SELECT pg_get_expr(d.adbin, d.adrelid) FROM pg_attrdef d JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum
       WHERE a.attrelid = 'public.purchase_bills'::regclass AND a.attname = 'txn_outstanding' AND NOT a.attisdropped) LIKE '%debited_txn%', false) THEN
    DROP INDEX IF EXISTS public.idx_pb_open_foreign;
    ALTER TABLE public.purchase_bills DROP COLUMN IF EXISTS txn_outstanding;
    ALTER TABLE public.purchase_bills ADD COLUMN txn_outstanding bigint GENERATED ALWAYS AS (COALESCE(txn_net_payable, 0) + COALESCE(credit_note_txn, 0) - COALESCE(paid_txn, 0) - COALESCE(debited_txn, 0)) STORED;
    COMMENT ON COLUMN public.purchase_bills.txn_outstanding IS 'What is still open on this bill in ITS currency, in minor units: txn_net_payable + credit_note_txn - paid_txn - debited_txn. Generated, so it cannot drift from its parts. The rupee figure is outstanding_paise (migration 278). Migrations 280 and 1006.';
    CREATE INDEX idx_pb_open_foreign ON public.purchase_bills (firm_id, client_id, bill_date)
      WHERE txn_currency <> 'INR' AND txn_outstanding > 0 AND status NOT IN ('draft', 'cancelled', 'paid');
  END IF;
END $open$;

-- A signed-in session writes none of these (migration 563); this is the second lock, and it lists the new amounts beside the old (migration 544).
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, issued_at, paid_paise, paid_txn, credited_paise, debit_note_paise, credited_txn, debit_note_txn ON public.client_sales_invoices
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,issued_at,paid_paise,paid_txn,credited_paise,debit_note_paise,credited_txn,debit_note_txn', 'invoice');
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, received_at, cancelled_at, paid_paise, paid_txn, debited_paise, credit_note_paise, debited_txn, credit_note_txn ON public.purchase_bills
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,received_at,cancelled_at,paid_paise,paid_txn,debited_paise,credit_note_paise,debited_txn,credit_note_txn', 'bill');
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, applied_paise, applied_txn, party_paise ON public.credit_notes
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,applied_paise,applied_txn,party_paise', 'credit note');
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, applied_paise, applied_txn, party_paise ON public.debit_notes
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,applied_paise,applied_txn,party_paise', 'debit note');
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, applied_paise, applied_txn, party_paise ON public.sales_debit_notes
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,applied_paise,applied_txn,party_paise', 'sales debit note');
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, applied_paise, applied_txn, party_paise ON public.purchase_credit_notes
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,applied_paise,applied_txn,party_paise', 'purchase credit note');
-- And the lock on the rest of an issued document (migration 541) leaves the note's generated column out of what was edited, as it does the document's own two.
CREATE OR REPLACE FUNCTION public.refuse_a_signed_in_edit_of_a_document_that_is_not_a_draft()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_role     text := COALESCE(current_setting('role', true), 'none');
  v_allowed  text[] := string_to_array(COALESCE(TG_ARGV[0], ''), ',');
  v_opening  boolean := COALESCE(TG_ARGV[1], '') LIKE 'opening:%';
  v_open_st  text := split_part(COALESCE(TG_ARGV[1], ''), ':', 2);
  v_label    text := COALESCE(TG_ARGV[2], 'document');
  v_old_open boolean;
  v_changed  text[];
  v_frozen   text[];
  v_loaded   text[];
  v_old      jsonb;
  v_new      jsonb;
BEGIN
  -- The test of 498 and 539: PostgREST sets the role setting for a caller, and inside a SECURITY DEFINER function it stays the
  -- caller's. The privileged client, the database owner and the firm purge (replica triggers off) pass untouched.
  IF v_role NOT IN ('authenticated', 'anon') THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;

  IF TG_OP = 'INSERT' THEN
    IF NEW.status IS DISTINCT FROM 'draft' THEN
      v_new := to_jsonb(NEW);                           -- read once, and only on the path that needs it
      IF NOT (v_opening AND COALESCE((v_new ->> 'is_opening')::boolean, false)) THEN
        RAISE EXCEPTION 'A % can only be created as a draft from a signed-in session (this one is %). Nothing was saved.',
          v_label, COALESCE(NEW.status, 'without a status') USING ERRCODE = '42501';
      END IF;
      -- an opening document is a balance carried over from the old books: the status the API gives it, no tax, nothing paid or
      -- applied and no journal (the API's opening_documents.row_for writes exactly that), so the exemption cannot be used to
      -- create an issued, paid or cancelled document with tax on it
      IF NEW.status IS DISTINCT FROM v_open_st THEN
        RAISE EXCEPTION 'An opening % can only be created as %, from a signed-in session (this one is %). Nothing was saved.',
          v_label, v_open_st, COALESCE(NEW.status, 'without a status') USING ERRCODE = '42501';
      END IF;
      SELECT array_agg(n.key ORDER BY n.key) INTO v_loaded
        FROM jsonb_each_text(v_new) AS n
       WHERE n.key IN ('taxable_amount_paise', 'cgst_paise', 'sgst_paise', 'igst_paise', 'total_gst_paise', 'cess_paise',
                       'tds_paise', 'tds_rate_bps', 'tds_surcharge_paise', 'tds_cess_paise', 'tds_advance_adjusted_paise',
                       'ineligible_itc_igst_paise', 'ineligible_itc_cgst_paise', 'ineligible_itc_sgst_paise',
                       'ineligible_itc_cess_paise', 'discount_paise', 'discount_percent_bps', 'round_off_paise',
                       'paid_paise', 'paid_txn', 'credited_paise', 'debit_note_paise', 'debited_paise', 'credit_note_paise',
                       'credited_txn', 'debit_note_txn', 'debited_txn', 'credit_note_txn')
         AND COALESCE(n.value::numeric, 0) <> 0;
      IF v_loaded IS NOT NULL OR (v_new ->> 'journal_entry_id') IS NOT NULL THEN
        RAISE EXCEPTION 'An opening % carries no tax, no payment and no journal entry, from a signed-in session (% set). Nothing was saved.',
          v_label, array_to_string(COALESCE(v_loaded, ARRAY['journal_entry_id']), ', ') USING ERRCODE = '42501';
      END IF;
    END IF;
    RETURN NEW;
  END IF;

  IF TG_OP = 'DELETE' THEN
    -- a foreign-key cascade (the delete of the customer, vendor, client or firm) reaches here one trigger level deeper than a statement
    IF OLD.status IS DISTINCT FROM 'draft' AND pg_trigger_depth() <= 1 THEN
      RAISE EXCEPTION 'The % that is % cannot be deleted from a signed-in session. Only a draft can be deleted; correct an issued document with a credit or debit note.',
        v_label, COALESCE(OLD.status, 'without a status') USING ERRCODE = '42501';
    END IF;
    RETURN OLD;
  END IF;

  -- UPDATE. A draft is the API's to judge, and a foreign-key action (ON DELETE SET NULL of a link) runs one level deeper.
  IF OLD.status = 'draft' OR pg_trigger_depth() > 1 THEN
    RETURN NEW;
  END IF;

  -- read once, and only for a document that is not a draft: a draft's update is not judged and costs nothing here
  v_old := to_jsonb(OLD);
  v_new := to_jsonb(NEW);

  -- the generated outstanding columns, and what is left of a note (migration 1006), are recomputed AFTER a BEFORE trigger, so NEW does not carry their new value: they are
  -- derived from the paid columns and are never what a person changed
  SELECT array_agg(n.key ORDER BY n.key) INTO v_changed
    FROM jsonb_each(v_new) AS n
   WHERE n.value IS DISTINCT FROM (v_old -> n.key)
     AND n.key NOT IN ('outstanding_paise', 'txn_outstanding', 'left_paise');
  IF v_changed IS NULL THEN
    RETURN NEW;                                       -- nothing changed
  END IF;

  -- the journal link, once made, is not a signed-in member's to move or clear (the writers only ever link a document that has none:
  -- the receive, the repost and the issue), and it is what the way back to a draft below stands on
  IF 'journal_entry_id' = ANY (v_changed) AND (v_old ->> 'journal_entry_id') IS NOT NULL THEN
    RAISE EXCEPTION 'The % that is % keeps the journal entry it was posted with: the link cannot be changed from a signed-in session.',
      v_label, COALESCE(OLD.status, 'without a status') USING ERRCODE = '42501';
  END IF;

  -- back to a draft: only the received bill whose journal failed, the one move of that kind the API makes: a bill the API received
  -- in this request (received_at set within the last ten minutes, an opening bill has none), with no journal link yet, nothing
  -- paid, debited or credited against it, and nothing changed but the status and received_at
  IF NEW.status IS NOT DISTINCT FROM 'draft' THEN
    IF TG_TABLE_NAME = 'purchase_bills' AND OLD.status = 'received'
       AND (v_old ->> 'journal_entry_id') IS NULL
       AND NOT COALESCE((v_old ->> 'is_opening')::boolean, false)
       AND (v_old ->> 'received_at') IS NOT NULL
       AND (v_old ->> 'received_at')::timestamptz > now() - interval '10 minutes'
       AND (v_new ->> 'received_at') IS NULL
       AND COALESCE((v_old ->> 'paid_paise')::numeric, 0) = 0
       AND COALESCE((v_old ->> 'debited_paise')::numeric, 0) = 0
       AND COALESCE((v_old ->> 'credit_note_paise')::numeric, 0) = 0
       AND v_changed <@ ARRAY['status', 'received_at', 'updated_at'] THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'The % that is % cannot be moved back to a draft from a signed-in session.',
      v_label, COALESCE(OLD.status, 'without a status') USING ERRCODE = '42501';
  END IF;

  -- the soft delete is the opening document's alone, and only while nothing has been paid against it (the API's own 409)
  v_old_open := v_opening AND COALESCE((v_old ->> 'is_opening')::boolean, false)
                AND COALESCE((v_old ->> 'paid_paise')::numeric, 0) = 0;
  SELECT array_agg(c ORDER BY c) INTO v_frozen
    FROM unnest(v_changed) AS c
   WHERE NOT (c = ANY (v_allowed))
     AND NOT (c = 'deleted_at' AND v_old_open);
  IF v_frozen IS NOT NULL THEN
    RAISE EXCEPTION 'The % that is % cannot be changed from a signed-in session: % can no longer be edited. Correct an issued document with a credit or debit note.',
      v_label, COALESCE(OLD.status, 'without a status'), array_to_string(v_frozen[1:6], ', ') USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END;
$$;

-- ── 3. The functions that settle a document in its own currency ─────────────
CREATE OR REPLACE FUNCTION public.settle_receipt_atomic__unguarded(
  p_receipt jsonb,
  p_journal_entry jsonb,
  p_journal_lines jsonb,
  p_allocations jsonb
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
DECLARE
  v_journal_id        uuid;
  v_receipt_id        uuid;
  v_receipt_row       public.receipts;
  v_invoice_id        uuid;
  v_invoice_status     text;
  v_invoice_customer  uuid;      -- migration 785
  v_total_paise       bigint;
  v_paid_paise        bigint;
  v_credited_paise    bigint;
  v_debit_note_paise  bigint;
  v_allocated_paise   bigint;
  v_new_paid          bigint;
  v_new_status        text;
  v_alloc_results     jsonb := '[]'::jsonb;
  v_total_debit       bigint;
  v_total_credit      bigint;
  -- migration 781: a receipt in a foreign currency
  v_ccy               text := upper(COALESCE(NULLIF(btrim(p_receipt->>'txn_currency'), ''), 'INR'));
  v_foreign           boolean;
  v_invoice_ccy       text;
  v_open_txn          bigint;      -- migration 1006: what the invoice has open in its currency, its notes counted
  v_open_paise        bigint;
  v_expect_open_txn   bigint;
  v_expect_open_paise bigint;
  v_paid_txn          bigint;
  v_allocated_txn     bigint;
  v_new_paid_txn      bigint;
  v_expect_paid       bigint;
  v_expect_paid_txn   bigint;
  v_expect_credited   bigint;
  v_readings_agree    boolean;
  v_fx                jsonb := p_receipt->'fx_adjustment';
  v_fx_delta          bigint := 0;
BEGIN
  v_foreign := v_ccy <> 'INR';

  -- 0. Balance/non-zero guard (mirrors phase2_journal_service._create_journal)
  SELECT COALESCE(sum(COALESCE((l->>'debit_paise')::bigint, 0)), 0),
         COALESCE(sum(COALESCE((l->>'credit_paise')::bigint, 0)), 0)
    INTO v_total_debit, v_total_credit
    FROM jsonb_array_elements(p_journal_lines) AS l;

  IF v_total_debit <> v_total_credit THEN
    RAISE EXCEPTION 'settle_receipt_atomic: journal imbalance debit=% credit=% for ref=%',
      v_total_debit, v_total_credit, p_journal_entry->>'reference_no';
  END IF;
  IF v_total_debit = 0 THEN
    RAISE EXCEPTION 'settle_receipt_atomic: refusing to post a zero-value journal entry for ref=%',
      p_journal_entry->>'reference_no';
  END IF;

  -- 1. Journal header. The three rate columns are what the posting kernel stamps when a rate was chosen (migration 781): for a
  -- rupee receipt the payload carries none of them and the row takes the same values the column defaults gave it.
  INSERT INTO public.journal_entries (
    firm_id, client_id, entry_date, reference_no, narration, entry_type,
    is_posted, status, posted_at, posted_by, created_by, source_type, source_id,
    rate_overridden, rate_selected_by, rate_selected_at
  )
  VALUES (
    (p_journal_entry->>'firm_id')::uuid,
    (p_journal_entry->>'client_id')::uuid,
    (p_journal_entry->>'entry_date')::date,
    p_journal_entry->>'reference_no',
    p_journal_entry->>'narration',
    p_journal_entry->>'entry_type',
    COALESCE((p_journal_entry->>'is_posted')::boolean, true),
    COALESCE(p_journal_entry->>'status', 'posted'),
    NULLIF(p_journal_entry->>'posted_at', '')::timestamptz,
    NULLIF(p_journal_entry->>'posted_by', '')::uuid,
    NULLIF(p_journal_entry->>'created_by', '')::uuid,
    p_journal_entry->>'source_type',
    NULLIF(p_journal_entry->>'source_id', '')::uuid,
    COALESCE((p_journal_entry->>'rate_overridden')::boolean, false),
    NULLIF(p_journal_entry->>'rate_selected_by', '')::uuid,
    NULLIF(p_journal_entry->>'rate_selected_at', '')::timestamptz
  )
  RETURNING id INTO v_journal_id;

  -- 2. Journal lines (same transaction -- no orphan header possible)
  -- `line_order` (migration 781): the position each line held in the array, as post_journal_atomic and edit_posted_journal record it
  -- (migration 384). This function never did, so a receipt's lines were shown in the fallback order (debits, then credits); a foreign
  -- receipt used to be posted through post_journal_atomic and would have lost the order it had.
  INSERT INTO public.journal_lines (
    journal_entry_id, account_id, debit_paise, credit_paise, narration,
    txn_currency, base_currency, exchange_rate, txn_debit, txn_credit,
    rate_source, rate_type, rate_date, line_order
  )
  SELECT
    v_journal_id,
    (l->>'account_id')::uuid,
    COALESCE((l->>'debit_paise')::bigint, 0),
    COALESCE((l->>'credit_paise')::bigint, 0),
    l->>'narration',
    COALESCE(NULLIF(l->>'txn_currency', ''), 'INR'),
    COALESCE(NULLIF(l->>'base_currency', ''), 'INR'),
    COALESCE((l->>'exchange_rate')::numeric, 1),
    NULLIF(l->>'txn_debit', '')::bigint,
    NULLIF(l->>'txn_credit', '')::bigint,
    l->>'rate_source',
    COALESCE(NULLIF(l->>'rate_type', ''), 'booking'),
    NULLIF(l->>'rate_date', '')::date,
    (ord - 1)::integer
  FROM jsonb_array_elements(p_journal_lines) WITH ORDINALITY AS t(l, ord);

  -- 3. Receipt row. The eight currency columns (migration 781) default to what the table's own defaults are, so a rupee receipt,
  -- whose payload names none of them, is stored exactly as it was.
  INSERT INTO public.receipts (
    id, firm_id, client_id, customer_id, receipt_no, receipt_date, amount_paise,
    tds_paise, unallocated_paise, payment_mode, reference_no, notes,
    bank_account_id, gst_rate_bps, place_of_supply, is_interstate,
    journal_entry_id, created_at,
    txn_currency, exchange_rate, txn_amount, rate_source, rate_type, rate_date, rate_selected_by, rate_overridden,
    registration_gstin,  -- migration 795 (POST-B-091)
    writeoff_paise, writeoff_kind   -- migration 826 (POST-B-172)
  )
  VALUES (
    COALESCE(NULLIF(p_receipt->>'id', '')::uuid, gen_random_uuid()),
    (p_receipt->>'firm_id')::uuid,
    (p_receipt->>'client_id')::uuid,
    (p_receipt->>'customer_id')::uuid,
    p_receipt->>'receipt_no',
    (p_receipt->>'receipt_date')::date,
    COALESCE((p_receipt->>'amount_paise')::bigint, 0),
    COALESCE((p_receipt->>'tds_paise')::bigint, 0),
    COALESCE((p_receipt->>'unallocated_paise')::bigint, 0),
    COALESCE(NULLIF(p_receipt->>'payment_mode', ''), 'bank'),
    p_receipt->>'reference_no',
    p_receipt->>'notes',
    NULLIF(p_receipt->>'bank_account_id', '')::uuid,
    NULLIF(p_receipt->>'gst_rate_bps', '')::integer,
    NULLIF(p_receipt->>'place_of_supply', ''),
    NULLIF(p_receipt->>'is_interstate', '')::boolean,
    v_journal_id,
    COALESCE((p_receipt->>'created_at')::timestamptz, now()),
    v_ccy,
    COALESCE(NULLIF(p_receipt->>'exchange_rate', '')::numeric, 1),
    NULLIF(p_receipt->>'txn_amount', '')::bigint,
    NULLIF(p_receipt->>'rate_source', ''),
    COALESCE(NULLIF(p_receipt->>'rate_type', ''), 'booking'),
    NULLIF(p_receipt->>'rate_date', '')::date,
    NULLIF(p_receipt->>'rate_selected_by', '')::uuid,
    COALESCE((p_receipt->>'rate_overridden')::boolean, false),
    NULLIF(btrim(p_receipt->>'registration_gstin'), ''),
    COALESCE((p_receipt->>'writeoff_paise')::bigint, 0),
    NULLIF(btrim(p_receipt->>'writeoff_kind'), '')
  )
  RETURNING * INTO v_receipt_row;

  v_receipt_id := v_receipt_row.id;

  -- 4. Allocations -- pre-aggregate duplicate rows per invoice, then lock,
  -- re-validate, update, record. (See migration 162 for the full rationale on
  -- pre-aggregation and row locking -- unchanged here.)
  --
  -- A FOREIGN receipt (migration 781) settles each invoice in TWO amounts: `allocated_txn`, the foreign money applied, and
  -- `allocated_paise`, the rupees of receivable it relieves at the INVOICE's own booked rate. The second was worked out by the
  -- caller from a read of the invoice taken before this transaction, so each row also says what that read saw
  -- (`expect_paid_paise`, `expect_paid_txn`, `expect_credited_paise`) and the row, once locked, must still say the same: if
  -- another settlement or a credit note landed in between, the rupee figure (and the journal built from it) is stale and the
  -- whole receipt is refused (state RC001) for the caller to prepare again. Nothing is recomputed here, so there
  -- is no second copy of the conversion rule.
  FOR v_invoice_id, v_allocated_paise, v_allocated_txn, v_expect_paid, v_expect_paid_txn, v_expect_credited, v_expect_open_txn, v_expect_open_paise, v_readings_agree IN
    SELECT (x->>'sales_invoice_id')::uuid,
           sum(COALESCE((x->>'allocated_paise')::bigint, 0)),
           sum(COALESCE(NULLIF(x->>'allocated_txn', '')::bigint, 0)),
           min(NULLIF(x->>'expect_paid_paise', '')::bigint),
           min(NULLIF(x->>'expect_paid_txn', '')::bigint),
           min(NULLIF(x->>'expect_credited_paise', '')::bigint),
           min(NULLIF(x->>'expect_open_txn', '')::bigint),
           min(NULLIF(x->>'expect_open_paise', '')::bigint),
           -- several rows for one invoice are one settlement, so they must say ONE thing about what was read of it
           count(DISTINCT COALESCE(x->>'expect_paid_paise', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_paid_txn', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_credited_paise', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_open_txn', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_open_paise', '')) = 1
      FROM jsonb_array_elements(p_allocations) AS x
     WHERE COALESCE((x->>'allocated_paise')::bigint, 0) > 0
        OR (v_foreign AND COALESCE(NULLIF(x->>'allocated_txn', '')::bigint, 0) > 0)
     GROUP BY (x->>'sales_invoice_id')::uuid
     -- migration 785 (POST-A-581): in one order, so two receipts across the same invoices cannot each lock one and wait for the
     -- other (a deadlock, one of them killed). The supplier payment's function has taken its bills this way since migration 784.
     ORDER BY 1
  LOOP
    SELECT status, total_paise, paid_paise, credited_paise, debit_note_paise,
           upper(COALESCE(NULLIF(btrim(txn_currency), ''), 'INR')), COALESCE(txn_outstanding, 0), COALESCE(outstanding_paise, 0), COALESCE(paid_txn, 0), customer_id
      INTO v_invoice_status, v_total_paise, v_paid_paise, v_credited_paise, v_debit_note_paise,
           v_invoice_ccy, v_open_txn, v_open_paise, v_paid_txn, v_invoice_customer
      FROM public.client_sales_invoices
     WHERE id = v_invoice_id
       AND firm_id = (p_receipt->>'firm_id')::uuid
       AND client_id = (p_receipt->>'client_id')::uuid
     FOR UPDATE;

    IF NOT FOUND THEN
      RAISE EXCEPTION 'settle_receipt_atomic: invoice % is not part of this client''s books', v_invoice_id;
    END IF;

    -- One customer's receipt does not settle another customer's invoice (migration 785, POST-A-580): both statements would be
    -- wrong, one showing an invoice paid by a receipt it never made and the other no advance. The API refuses it first, in a
    -- person's words; this is the second lock.
    IF v_invoice_customer IS DISTINCT FROM NULLIF(p_receipt->>'customer_id', '')::uuid THEN
      RAISE EXCEPTION 'settle_receipt_atomic: invoice % was issued to another customer', v_invoice_id;
    END IF;

    -- task #227: a draft invoice was never issued (no AR journal exists to
    -- settle) and a cancelled one is terminal -- neither can be settled.
    IF v_invoice_status IN ('draft', 'cancelled') THEN
      RAISE EXCEPTION 'settle_receipt_atomic: invoice % is % and cannot receive a payment',
        v_invoice_id, v_invoice_status;
    END IF;

    -- A sales debit note (CGST Act sec 34(3)) increases what's collectible.
    v_total_paise := v_total_paise + COALESCE(v_debit_note_paise, 0);

    v_new_paid := COALESCE(v_paid_paise, 0) + v_allocated_paise;

    -- A FOREIGN receipt's amounts mean something only against the invoice the caller read, so whether the invoice still reads the
    -- same is asked BEFORE any amount is judged: a receipt that lost a race is told so (RC001, prepare it again), never that its
    -- stale rupee figure "exceeds the outstanding", which is what the amount check below would say of the same receipt.
    IF v_foreign THEN
      IF v_invoice_ccy <> v_ccy THEN
        RAISE EXCEPTION 'settle_receipt_atomic: the receipt is in % and invoice % is billed in %', v_ccy, v_invoice_id, v_invoice_ccy;
      END IF;
      IF v_allocated_txn <= 0 THEN
        RAISE EXCEPTION 'settle_receipt_atomic: the allocation to invoice % names no foreign amount', v_invoice_id;
      END IF;
      -- A foreign allocation that does not say what was read of the invoice cannot be checked at all: that is a caller's defect, said
      -- as one, and never the "changed" refusal a caller answers by preparing the receipt again.
      IF NOT v_readings_agree THEN
        RAISE EXCEPTION 'settle_receipt_atomic: the allocations to invoice % do not agree about what was read of the invoice', v_invoice_id;
      END IF;
      IF v_expect_paid IS NULL OR v_expect_paid_txn IS NULL THEN
        RAISE EXCEPTION 'settle_receipt_atomic: the allocation to invoice % does not say what was read of the invoice (expect_paid_paise, expect_paid_txn)', v_invoice_id;
      END IF;
      IF COALESCE(v_paid_paise, 0) <> v_expect_paid OR v_paid_txn <> v_expect_paid_txn
         OR (v_expect_credited IS NOT NULL AND COALESCE(v_credited_paise, 0) <> v_expect_credited)
         -- migration 1006: a note of either kind moves what is open in both amounts, so what is open is what is compared
         OR (v_expect_open_txn IS NOT NULL AND v_open_txn <> v_expect_open_txn)
         OR (v_expect_open_paise IS NOT NULL AND v_open_paise <> v_expect_open_paise) THEN
        -- RC001, a state of this function's own, and NOT serialization_failure (40001). PostgREST runs every request inside a
        -- transaction that its database library re-runs by itself when the server answers 40001 (read in PostgREST's source by the
        -- review of this change; not tried against the live gateway), and this refusal is permanent for the payload that met it
        -- (the figures have to be worked out again), so a re-run could only loop.
        RAISE EXCEPTION 'settle_receipt_atomic: invoice % changed while this receipt was being prepared', v_invoice_id
          USING ERRCODE = 'RC001';
      END IF;
    END IF;

    -- A RUPEE receipt does not settle an invoice billed in a foreign currency (migration 782). It moved the rupees paid and left the
    -- foreign amount paid at nothing, so the invoice read 'paid' by its rupee total with its whole foreign amount outstanding and no
    -- realised difference recorded. The API refuses it first, in a person's words; this is the second lock.
    IF NOT v_foreign AND v_invoice_ccy <> 'INR' THEN
      RAISE EXCEPTION 'settle_receipt_atomic: the receipt is in INR and invoice % is billed in %', v_invoice_id, v_invoice_ccy;
    END IF;

    IF v_new_paid + COALESCE(v_credited_paise, 0) > v_total_paise THEN
      RAISE EXCEPTION 'settle_receipt_atomic: allocation to invoice % (% paise) exceeds its outstanding',
        v_invoice_id, v_allocated_paise;
    END IF;

    IF v_foreign THEN
      IF v_allocated_txn > v_open_txn THEN
        RAISE EXCEPTION 'settle_receipt_atomic: allocation to invoice % (% in %) exceeds its outstanding',
          v_invoice_id, v_allocated_txn, v_ccy;
      END IF;
      v_new_paid_txn := v_paid_txn + v_allocated_txn;
      -- a foreign invoice is paid when nothing of it is left open in ITS currency, what its notes took off or added counted
      -- (migration 1006); the rupees clear exactly because the caller snaps the last settlement to what is left
      v_new_status := CASE WHEN v_allocated_txn >= v_open_txn THEN 'paid' ELSE 'partially_paid' END;

      UPDATE public.client_sales_invoices
         SET paid_paise = v_new_paid, paid_txn = v_new_paid_txn, status = v_new_status
       WHERE id = v_invoice_id;

      INSERT INTO public.receipt_allocations (receipt_id, sales_invoice_id, allocated_paise, allocated_txn)
      VALUES (v_receipt_id, v_invoice_id, v_allocated_paise, v_allocated_txn);

      v_alloc_results := v_alloc_results || jsonb_build_object(
        'sales_invoice_id', v_invoice_id,
        'allocated_paise', v_allocated_paise,
        'allocated_txn', v_allocated_txn,
        'new_paid_paise', v_new_paid,
        'new_paid_txn', v_new_paid_txn,
        'new_status', v_new_status
      );
    ELSE
      v_new_status := CASE WHEN v_new_paid + COALESCE(v_credited_paise, 0) >= v_total_paise
                            THEN 'paid' ELSE 'partially_paid' END;

      UPDATE public.client_sales_invoices
         SET paid_paise = v_new_paid, status = v_new_status
       WHERE id = v_invoice_id;

      INSERT INTO public.receipt_allocations (receipt_id, sales_invoice_id, allocated_paise)
      VALUES (v_receipt_id, v_invoice_id, v_allocated_paise);

      v_alloc_results := v_alloc_results || jsonb_build_object(
        'sales_invoice_id', v_invoice_id,
        'allocated_paise', v_allocated_paise,
        'new_paid_paise', v_new_paid,
        'new_status', v_new_status
      );
    END IF;
  END LOOP;

  -- 5. The realised exchange difference of a foreign receipt (migration 781): the record of it is written with the receipt, the
  -- entry and the settlements, or not at all. It used to be a separate write after them.
  IF v_foreign AND v_fx IS NOT NULL AND jsonb_typeof(v_fx) = 'object' THEN
    v_fx_delta := COALESCE(NULLIF(v_fx->>'base_delta_paise', '')::bigint, 0);
    IF v_fx_delta <> 0 THEN
      INSERT INTO public.fx_adjustments (
        firm_id, client_id, kind, document_type, document_id, currency,
        settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by
      )
      VALUES (
        (p_receipt->>'firm_id')::uuid, (p_receipt->>'client_id')::uuid, 'realized', 'receipt', v_receipt_id, v_ccy,
        NULLIF(v_fx->>'settlement_rate', '')::numeric, v_fx_delta, v_journal_id,
        NULLIF(v_fx->>'rate_source', ''), NULLIF(v_fx->>'created_by', '')::uuid
      );
    END IF;
  END IF;

  RETURN jsonb_build_object(
    'receipt_id', v_receipt_id,
    'journal_entry_id', v_journal_id,
    'receipt', to_jsonb(v_receipt_row),
    'allocations', v_alloc_results,
    'realized_fx_paise', v_fx_delta
  );
END
$$;


CREATE OR REPLACE FUNCTION public.settle_payment_atomic__unguarded(
  p_payment jsonb,
  p_journal_entry jsonb,
  p_journal_lines jsonb,
  p_allocations jsonb
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
DECLARE
  v_firm              uuid := NULLIF(p_payment->>'firm_id', '')::uuid;
  v_client            uuid := NULLIF(p_payment->>'client_id', '')::uuid;
  v_vendor            uuid := NULLIF(p_payment->>'vendor_id', '')::uuid;
  v_payment_id        uuid := NULLIF(p_payment->>'id', '')::uuid;
  v_single_bill       uuid := NULLIF(p_payment->>'purchase_bill_id', '')::uuid;
  v_ccy               text := upper(COALESCE(NULLIF(btrim(p_payment->>'txn_currency'), ''), 'INR'));
  v_foreign           boolean;
  v_journal_id        uuid;
  v_row               jsonb;
  v_keys              text;
  v_payment_row       public.purchase_payments;
  v_total_debit       bigint;
  v_total_credit      bigint;
  v_bill_id           uuid;
  v_bills             integer := 0;
  v_total_allocated   bigint := 0;
  v_allocated_paise   bigint;
  v_allocated_txn     bigint;
  v_expect_paid       bigint;
  v_expect_paid_txn   bigint;
  v_expect_debited    bigint;
  v_expect_open_txn   bigint;      -- migration 1006
  v_expect_open_paise bigint;
  v_readings_agree    boolean;
  v_bill              record;
  v_new_paid          bigint;
  v_new_paid_txn      bigint;
  v_new_status        text;
  v_alloc_results     jsonb := '[]'::jsonb;
  v_fx                jsonb := p_payment->'fx_adjustment';
  v_fx_delta          bigint := 0;
BEGIN
  v_foreign := v_ccy <> 'INR';

  -- The payment's id is the caller's, chosen before the call, because the entry names the payment it belongs to (source_id) and the
  -- reversal finds the entry by it. An entry that names another document is a caller's defect and is said as one.
  IF v_payment_id IS NULL THEN
    RAISE EXCEPTION 'settle_payment_atomic: the payment carries no id';
  END IF;
  IF NULLIF(p_journal_entry->>'source_id', '')::uuid IS DISTINCT FROM v_payment_id THEN
    RAISE EXCEPTION 'settle_payment_atomic: the entry does not name this payment as its source';
  END IF;

  -- A payment is recorded live: the reversal is its own act, with its own entry.
  IF COALESCE((p_payment->>'is_reversed')::boolean, false) THEN
    RAISE EXCEPTION 'settle_payment_atomic: a payment is not recorded as already reversed';
  END IF;
  -- The realised exchange difference of a foreign payment, read here because the older shape's settlement is checked against it.
  IF v_foreign AND v_fx IS NOT NULL AND jsonb_typeof(v_fx) = 'object' THEN
    v_fx_delta := COALESCE(NULLIF(v_fx->>'base_delta_paise', '')::bigint, 0);
  END IF;

  -- 0. Balance/non-zero guard (mirrors phase2_journal_service._create_journal)
  SELECT COALESCE(sum(COALESCE((l->>'debit_paise')::bigint, 0)), 0),
         COALESCE(sum(COALESCE((l->>'credit_paise')::bigint, 0)), 0)
    INTO v_total_debit, v_total_credit
    FROM jsonb_array_elements(p_journal_lines) AS l;

  IF v_total_debit <> v_total_credit THEN
    RAISE EXCEPTION 'settle_payment_atomic: journal imbalance debit=% credit=% for ref=%',
      v_total_debit, v_total_credit, p_journal_entry->>'reference_no';
  END IF;
  IF v_total_debit = 0 THEN
    RAISE EXCEPTION 'settle_payment_atomic: refusing to post a zero-value journal entry for ref=%',
      p_journal_entry->>'reference_no';
  END IF;

  -- 1. Journal header: the columns the receipt function writes (migration 781), which are the ones the posting kernel stamps.
  INSERT INTO public.journal_entries (
    firm_id, client_id, entry_date, reference_no, narration, entry_type,
    is_posted, status, posted_at, posted_by, created_by, source_type, source_id,
    rate_overridden, rate_selected_by, rate_selected_at
  )
  VALUES (
    (p_journal_entry->>'firm_id')::uuid,
    (p_journal_entry->>'client_id')::uuid,
    (p_journal_entry->>'entry_date')::date,
    p_journal_entry->>'reference_no',
    p_journal_entry->>'narration',
    p_journal_entry->>'entry_type',
    COALESCE((p_journal_entry->>'is_posted')::boolean, true),
    COALESCE(p_journal_entry->>'status', 'posted'),
    NULLIF(p_journal_entry->>'posted_at', '')::timestamptz,
    NULLIF(p_journal_entry->>'posted_by', '')::uuid,
    NULLIF(p_journal_entry->>'created_by', '')::uuid,
    p_journal_entry->>'source_type',
    v_payment_id,
    COALESCE((p_journal_entry->>'rate_overridden')::boolean, false),
    NULLIF(p_journal_entry->>'rate_selected_by', '')::uuid,
    NULLIF(p_journal_entry->>'rate_selected_at', '')::timestamptz
  )
  RETURNING id INTO v_journal_id;

  -- 2. Journal lines, each in the position it held in the array (journal_lines.line_order, migration 384).
  INSERT INTO public.journal_lines (
    journal_entry_id, account_id, debit_paise, credit_paise, narration,
    txn_currency, base_currency, exchange_rate, txn_debit, txn_credit,
    rate_source, rate_type, rate_date, line_order
  )
  SELECT
    v_journal_id,
    (l->>'account_id')::uuid,
    COALESCE((l->>'debit_paise')::bigint, 0),
    COALESCE((l->>'credit_paise')::bigint, 0),
    l->>'narration',
    COALESCE(NULLIF(l->>'txn_currency', ''), 'INR'),
    COALESCE(NULLIF(l->>'base_currency', ''), 'INR'),
    COALESCE((l->>'exchange_rate')::numeric, 1),
    NULLIF(l->>'txn_debit', '')::bigint,
    NULLIF(l->>'txn_credit', '')::bigint,
    l->>'rate_source',
    COALESCE(NULLIF(l->>'rate_type', ''), 'booking'),
    NULLIF(l->>'rate_date', '')::date,
    (ord - 1)::integer
  FROM jsonb_array_elements(p_journal_lines) WITH ORDINALITY AS t(l, ord);

  -- 3. The payment row, from the payload's OWN keys (the posting function's way, migration 384): a column the caller names is stored,
  -- a column it leaves out takes the table's default, and a key that is no column fails the whole call. `fx_adjustment` is the one
  -- key that is not the row's (it is the exchange record written at step 5), and the entry's id is this function's to set.
  v_row := (p_payment - 'fx_adjustment') || jsonb_build_object('journal_entry_id', v_journal_id);
  SELECT string_agg(quote_ident(k), ', ' ORDER BY k) INTO v_keys FROM jsonb_object_keys(v_row) AS k;
  EXECUTE format(
    'INSERT INTO public.purchase_payments (%1$s) '
    'SELECT %1$s FROM jsonb_populate_record(NULL::public.purchase_payments, $1) '
    'RETURNING *', v_keys
  ) INTO v_payment_row USING v_row;

  -- 4. The bills. Rows for one bill are one settlement and are added up first; the bills are locked in one order (by id), so two
  -- payments for the same bills wait for each other and cannot each hold what the other wants.
  FOR v_bill_id, v_allocated_paise, v_allocated_txn, v_expect_paid, v_expect_paid_txn, v_expect_debited, v_expect_open_txn, v_expect_open_paise, v_readings_agree IN
    SELECT (x->>'purchase_bill_id')::uuid,
           sum(COALESCE((x->>'allocated_paise')::bigint, 0)),
           sum(COALESCE(NULLIF(x->>'allocated_txn', '')::bigint, 0)),
           min(NULLIF(x->>'expect_paid_paise', '')::bigint),
           min(NULLIF(x->>'expect_paid_txn', '')::bigint),
           min(NULLIF(x->>'expect_debited_paise', '')::bigint),
           min(NULLIF(x->>'expect_open_txn', '')::bigint),
           min(NULLIF(x->>'expect_open_paise', '')::bigint),
           -- several rows for one bill must say ONE thing about what was read of it
           count(DISTINCT COALESCE(x->>'expect_paid_paise', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_paid_txn', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_debited_paise', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_open_txn', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_open_paise', '')) = 1
      FROM jsonb_array_elements(COALESCE(p_allocations, '[]'::jsonb)) AS x
     WHERE COALESCE((x->>'allocated_paise')::bigint, 0) > 0
        OR (v_foreign AND COALESCE(NULLIF(x->>'allocated_txn', '')::bigint, 0) > 0)
     GROUP BY (x->>'purchase_bill_id')::uuid
     ORDER BY 1
  LOOP
    v_bills := v_bills + 1;
    v_total_allocated := v_total_allocated + v_allocated_paise;

    SELECT b.status, b.vendor_id,
           COALESCE(b.net_payable_paise, 0) AS net_payable, COALESCE(b.paid_paise, 0) AS paid,
           COALESCE(b.debited_paise, 0) AS debited, COALESCE(b.credit_note_paise, 0) AS credit_note,
           upper(COALESCE(NULLIF(btrim(b.txn_currency), ''), 'INR')) AS ccy,
           COALESCE(b.txn_outstanding, 0) AS open_txn, COALESCE(b.outstanding_paise, 0) AS open_paise, COALESCE(b.paid_txn, 0) AS paid_txn
      INTO v_bill
      FROM public.purchase_bills b
     WHERE b.id = v_bill_id
       AND b.firm_id = v_firm
       AND b.client_id = v_client
     -- FOR NO KEY UPDATE, and not FOR UPDATE. The payment row inserted at step 3 may name this bill (purchase_bill_id), and its
     -- foreign-key check holds FOR KEY SHARE on the bill until the transaction ends. FOR UPDATE conflicts with that: two payments
     -- that name the same bill would each hold the key share and each wait for the other's to go, and one would be killed as a
     -- deadlock (the window migration 572 closed on the receipt side). NO KEY UPDATE is what the UPDATE below takes anyway (it
     -- changes no key column); it lets a key share stand and still makes the second payment wait for the first.
     FOR NO KEY UPDATE;

    IF NOT FOUND THEN
      RAISE EXCEPTION 'settle_payment_atomic: bill % is not part of this client''s books', v_bill_id;
    END IF;

    -- A payment that names its bill on its own row settles that bill and no other (the reversal rolls that one bill back).
    IF v_single_bill IS NOT NULL AND v_bill_id <> v_single_bill THEN
      RAISE EXCEPTION 'settle_payment_atomic: the payment names bill % and its settlement names bill %', v_single_bill, v_bill_id;
    END IF;

    -- One supplier's payment does not settle another supplier's bill (POST-A-580): both statements would be wrong.
    IF v_bill.vendor_id IS DISTINCT FROM v_vendor THEN
      RAISE EXCEPTION 'settle_payment_atomic: bill % was raised by another supplier', v_bill_id;
    END IF;

    -- A draft bill was never received (no payable was posted) and a cancelled one is terminal: neither can be paid.
    IF v_bill.status IN ('draft', 'cancelled') THEN
      RAISE EXCEPTION 'settle_payment_atomic: bill % is % and cannot be paid', v_bill_id, v_bill.status;
    END IF;

    -- A settlement never takes rupees back from a bill. (A foreign row is admitted by its foreign amount alone, so its rupees are
    -- asked here: a bill whose debit notes exceed what was left would otherwise be "relieved" of a negative figure.)
    IF v_allocated_paise < 0 THEN
      RAISE EXCEPTION 'settle_payment_atomic: the allocation to bill % relieves a negative amount', v_bill_id;
    END IF;

    v_new_paid := v_bill.paid + v_allocated_paise;

    IF v_foreign THEN
      -- A FOREIGN payment's amounts mean something only against the bill the caller read, so whether the bill still reads the
      -- same is asked BEFORE any amount is judged: a payment that lost a race is told so (VP001, prepare it again), never that
      -- its stale rupee figure "exceeds the outstanding".
      IF v_bill.ccy <> v_ccy THEN
        RAISE EXCEPTION 'settle_payment_atomic: the payment is in % and bill % is billed in %', v_ccy, v_bill_id, v_bill.ccy;
      END IF;
      IF v_allocated_txn <= 0 THEN
        RAISE EXCEPTION 'settle_payment_atomic: the allocation to bill % names no foreign amount', v_bill_id;
      END IF;
      IF NOT v_readings_agree THEN
        RAISE EXCEPTION 'settle_payment_atomic: the allocations to bill % do not agree about what was read of the bill', v_bill_id;
      END IF;
      IF v_expect_paid IS NULL OR v_expect_paid_txn IS NULL THEN
        RAISE EXCEPTION 'settle_payment_atomic: the allocation to bill % does not say what was read of the bill (expect_paid_paise, expect_paid_txn)', v_bill_id;
      END IF;
      IF v_bill.paid <> v_expect_paid OR v_bill.paid_txn <> v_expect_paid_txn
         OR (v_expect_debited IS NOT NULL AND v_bill.debited <> v_expect_debited)
         -- migration 1006: a note of either kind moves what is open in both amounts, so what is open is what is compared
         OR (v_expect_open_txn IS NOT NULL AND v_bill.open_txn <> v_expect_open_txn)
         OR (v_expect_open_paise IS NOT NULL AND v_bill.open_paise <> v_expect_open_paise) THEN
        -- VP001, a state of this function's own, and NOT serialization_failure (40001), which the gateway re-runs by itself: this
        -- refusal is permanent for the payload that met it (the figures have to be worked out again), so a re-run could only loop.
        RAISE EXCEPTION 'settle_payment_atomic: bill % changed while this payment was being prepared', v_bill_id
          USING ERRCODE = 'VP001';
      END IF;
    ELSIF v_bill.ccy <> 'INR' THEN
      -- A rupee payment would move the bill's rupee paid amount and not its foreign one (the receipt function's rule, migration 782).
      RAISE EXCEPTION 'settle_payment_atomic: the payment is in rupees and bill % is billed in %', v_bill_id, v_bill.ccy;
    END IF;

    -- What is payable: the bill's net payable, raised by a purchase credit note (the increase document, migration 210) and
    -- already reduced by what was paid and by debit notes.
    IF v_new_paid + v_bill.debited > v_bill.net_payable + v_bill.credit_note THEN
      RAISE EXCEPTION 'settle_payment_atomic: allocation to bill % (% paise) exceeds its outstanding', v_bill_id, v_allocated_paise;
    END IF;

    IF v_foreign THEN
      IF v_allocated_txn > v_bill.open_txn THEN
        RAISE EXCEPTION 'settle_payment_atomic: allocation to bill % (% in %) exceeds its outstanding', v_bill_id, v_allocated_txn, v_ccy;
      END IF;
      -- the older shape's reversal gives the bill back the payment's whole foreign amount, so that is what it must have taken
      IF v_single_bill IS NOT NULL AND v_allocated_txn IS DISTINCT FROM NULLIF(p_payment->>'txn_amount', '')::bigint THEN
        RAISE EXCEPTION 'settle_payment_atomic: a payment that names its bill settles it for the payment''s whole foreign amount';
      END IF;
      -- and the rupees it relieves are the cash that left plus the realised difference, which is the figure the reversal works
      -- out from the payment's row and the exchange record when it gives the bill its money back
      IF v_single_bill IS NOT NULL
         AND v_allocated_paise IS DISTINCT FROM COALESCE((p_payment->>'amount_paise')::bigint, 0) + v_fx_delta THEN
        RAISE EXCEPTION 'settle_payment_atomic: a payment that names its bill relieves it of the cash paid plus the exchange difference';
      END IF;
      v_new_paid_txn := v_bill.paid_txn + v_allocated_txn;
      -- a foreign bill is paid when nothing of it is left open in ITS currency, what its notes took off or added counted
      -- (migration 1006); the rupees clear exactly because the caller snaps the last settlement to what is left
      v_new_status := CASE WHEN v_allocated_txn >= v_bill.open_txn THEN 'paid' ELSE 'partially_paid' END;

      UPDATE public.purchase_bills
         SET paid_paise = v_new_paid, paid_txn = v_new_paid_txn, status = v_new_status, updated_at = now()
       WHERE id = v_bill_id;

      IF v_single_bill IS NULL THEN
        INSERT INTO public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id, allocated_paise, allocated_txn)
        VALUES (v_payment_row.id, v_bill_id, v_allocated_paise, v_allocated_txn);
      END IF;

      v_alloc_results := v_alloc_results || jsonb_build_object(
        'purchase_bill_id', v_bill_id,
        'allocated_paise', v_allocated_paise,
        'allocated_txn', v_allocated_txn,
        'new_paid_paise', v_new_paid,
        'new_paid_txn', v_new_paid_txn,
        'new_status', v_new_status
      );
    ELSE
      -- the older shape's reversal gives the bill back the payment's whole amount, so that is what it must have taken
      IF v_single_bill IS NOT NULL AND v_allocated_paise IS DISTINCT FROM COALESCE((p_payment->>'amount_paise')::bigint, 0) THEN
        RAISE EXCEPTION 'settle_payment_atomic: a payment that names its bill settles it for the payment''s whole amount';
      END IF;
      v_new_status := CASE WHEN v_new_paid + v_bill.debited >= v_bill.net_payable + v_bill.credit_note
                            THEN 'paid' ELSE 'partially_paid' END;

      UPDATE public.purchase_bills
         SET paid_paise = v_new_paid, status = v_new_status, updated_at = now()
       WHERE id = v_bill_id;

      IF v_single_bill IS NULL THEN
        INSERT INTO public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id, allocated_paise)
        VALUES (v_payment_row.id, v_bill_id, v_allocated_paise);
      END IF;

      v_alloc_results := v_alloc_results || jsonb_build_object(
        'purchase_bill_id', v_bill_id,
        'allocated_paise', v_allocated_paise,
        'new_paid_paise', v_new_paid,
        'new_status', v_new_status
      );
    END IF;
  END LOOP;

  -- A payment that names its bill and settled nothing has claimed a bill it did not pay.
  IF v_single_bill IS NOT NULL AND v_bills <> 1 THEN
    RAISE EXCEPTION 'settle_payment_atomic: the payment names bill % and settles nothing against it', v_single_bill;
  END IF;

  -- What a RUPEE payment says is left of it (the advance: the AP ageing and a later re-allocation read it) is its amount less
  -- what this call gave to bills. A foreign payment's is carried at the payment's own rate and is the caller's figure.
  IF NOT v_foreign AND v_payment_row.unallocated_paise IS DISTINCT FROM v_payment_row.amount_paise - v_total_allocated THEN
    RAISE EXCEPTION 'settle_payment_atomic: the payment says % paise are left of it and % are (amount % less % allocated)',
      v_payment_row.unallocated_paise, v_payment_row.amount_paise - v_total_allocated, v_payment_row.amount_paise, v_total_allocated;
  END IF;

  -- 5. The realised exchange difference of a foreign payment: its record is written with the payment, the entry and the
  -- settlements, or not at all.
  IF v_foreign AND v_fx IS NOT NULL AND jsonb_typeof(v_fx) = 'object' THEN
    IF v_fx_delta <> 0 THEN
      INSERT INTO public.fx_adjustments (
        firm_id, client_id, kind, document_type, document_id, currency,
        settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by
      )
      VALUES (
        v_firm, v_client, 'realized', 'purchase_payment', v_payment_row.id, v_ccy,
        NULLIF(v_fx->>'settlement_rate', '')::numeric, v_fx_delta, v_journal_id,
        NULLIF(v_fx->>'rate_source', ''), NULLIF(v_fx->>'created_by', '')::uuid
      );
    END IF;
  END IF;

  RETURN jsonb_build_object(
    'payment_id', v_payment_row.id,
    'journal_entry_id', v_journal_id,
    'payment', to_jsonb(v_payment_row),
    'allocations', v_alloc_results,
    'realized_fx_paise', v_fx_delta
  );
END
$$;


-- ── 4. What is left of an advance, or of a note, put against another document ─
CREATE OR REPLACE FUNCTION public.apply_foreign_advance_atomic(p_apply jsonb, p_journal_entry jsonb, p_journal_lines jsonb)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $fn$
DECLARE
  v_kind      text := p_apply->>'kind';                               -- 'payment', 'receipt', 'credit_note' or 'debit_note'
  v_on_a_bill boolean := COALESCE(p_apply->>'kind', '') IN ('payment', 'debit_note');
  v_a_note    boolean := COALESCE(p_apply->>'kind', '') IN ('credit_note', 'debit_note');
  v_firm      uuid := NULLIF(p_apply->>'firm_id', '')::uuid;
  v_client    uuid := NULLIF(p_apply->>'client_id', '')::uuid;
  v_paid_id   uuid := NULLIF(p_apply->>'paid_id', '')::uuid;
  v_on        date := NULLIF(p_apply->>'applied_on', '')::date;
  v_ccy       text := upper(COALESCE(NULLIF(btrim(p_apply->>'txn_currency'), ''), 'INR'));
  v_advance   record;
  v_applied   bigint;
  v_left_txn  bigint;
  v_txn       bigint;
  v_carried   bigint;
  v_booked    bigint;
  v_moved     bigint;
  v_entry     uuid;
  v_row       jsonb;
  v_doc       record;
  v_f         bigint;
  v_r         bigint;
  v_a         bigint;
  v_status    text;
  v_alloc     uuid;
  v_out       jsonb := '[]'::jsonb;
  v_reason    text;
BEGIN
  IF v_kind IS NULL OR v_kind NOT IN ('payment', 'receipt', 'credit_note', 'debit_note') THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: say whether a payment, a receipt, a credit note or a debit note is applied';
  END IF;
  IF v_on IS NULL THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: the day it is applied is missing';
  END IF;
  -- No signed-in caller holds EXECUTE (below); a grant restored by hand would meet this check first.
  PERFORM public.assert_caller_acts_for('apply_foreign_advance_atomic', v_firm, v_client, '[["accounting","write","Executive"]]'::jsonb);
  -- The server's own call names a client of its firm (the ledger functions' rule, migration 546).
  IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = v_client AND c.firm_id = v_firm) THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: client % is not a client of firm %', v_client, v_firm USING ERRCODE = '42501';
  END IF;
  PERFORM public.carry_audit_actor(p_apply->>'audit_actor', p_apply->>'created_by', v_firm);
  -- A closed year is asked for every application and not only one with an entry: what a bill had paid at that date moves with it.
  v_reason := public.period_closure_reason(v_firm, v_client, v_on);
  IF v_reason IS NOT NULL THEN
    RAISE EXCEPTION '%', v_reason;
  END IF;

  -- 1. The advance, locked first.
  IF v_kind = 'payment' THEN
    SELECT p.id, p.payment_no AS doc_no, p.vendor_id AS party, p.payment_date AS on_date, COALESCE(p.is_reversed, false) AS reversed,
           upper(COALESCE(p.txn_currency, 'INR')) AS ccy, COALESCE(p.txn_amount, 0) AS txn, COALESCE(p.unallocated_paise, 0) AS carried,
           p.purchase_bill_id AS named
      INTO v_advance FROM public.purchase_payments p
     WHERE p.id = v_paid_id AND p.firm_id = v_firm AND p.client_id = v_client FOR NO KEY UPDATE;
    SELECT COALESCE(sum(a.allocated_txn), 0) INTO v_applied FROM public.purchase_payment_allocations a
     WHERE a.purchase_payment_id = v_paid_id AND NOT COALESCE(a.is_voided, false);
  -- Migration 1006. What is left of a customer's credit note, or of a debit note on a supplier: it was issued for more than its own invoice
  -- or bill still owed, or against none. The note keeps both figures itself, and a note in rupees has one: its paise are its currency.
  ELSIF v_kind = 'credit_note' THEN
    SELECT n.id, n.credit_note_no AS doc_no, n.customer_id AS party, n.credit_note_date AS on_date,
           (n.status IS DISTINCT FROM 'issued' OR n.deleted_at IS NOT NULL) AS reversed, upper(COALESCE(n.txn_currency, 'INR')) AS ccy,
           CASE WHEN n.txn_currency = 'INR' THEN n.total_paise ELSE COALESCE(n.txn_total, 0) END AS txn,
           COALESCE(n.party_paise, n.total_paise) - n.applied_paise AS carried, NULL::uuid AS named,
           CASE WHEN n.txn_currency = 'INR' THEN n.applied_paise ELSE n.applied_txn END AS used
      INTO v_advance FROM public.credit_notes n
     WHERE n.id = v_paid_id AND n.firm_id = v_firm AND n.client_id = v_client FOR NO KEY UPDATE;
    v_applied := v_advance.used;
  ELSIF v_kind = 'debit_note' THEN
    SELECT n.id, n.debit_note_no AS doc_no, n.vendor_id AS party, n.debit_note_date AS on_date,
           (n.status IS DISTINCT FROM 'issued' OR n.deleted_at IS NOT NULL) AS reversed, upper(COALESCE(n.txn_currency, 'INR')) AS ccy,
           CASE WHEN n.txn_currency = 'INR' THEN n.total_paise ELSE COALESCE(n.txn_total, 0) END AS txn,
           COALESCE(n.party_paise, n.total_paise) - n.applied_paise AS carried, NULL::uuid AS named,
           CASE WHEN n.txn_currency = 'INR' THEN n.applied_paise ELSE n.applied_txn END AS used
      INTO v_advance FROM public.debit_notes n
     WHERE n.id = v_paid_id AND n.firm_id = v_firm AND n.client_id = v_client FOR NO KEY UPDATE;
    v_applied := v_advance.used;
  ELSE
    SELECT r.id, r.receipt_no AS doc_no, r.customer_id AS party, r.receipt_date AS on_date, COALESCE(r.is_reversed, false) AS reversed,
           upper(COALESCE(r.txn_currency, 'INR')) AS ccy, COALESCE(r.txn_amount, 0) AS txn, COALESCE(r.unallocated_paise, 0) AS carried,
           NULL::uuid AS named
      INTO v_advance FROM public.receipts r
     WHERE r.id = v_paid_id AND r.firm_id = v_firm AND r.client_id = v_client FOR NO KEY UPDATE;
    SELECT COALESCE(sum(a.allocated_txn), 0) INTO v_applied FROM public.receipt_allocations a
     WHERE a.receipt_id = v_paid_id AND NOT COALESCE(a.is_voided, false);
  END IF;
  IF v_advance.id IS NULL THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % is not part of this client''s books', v_kind, v_paid_id;
  END IF;
  IF v_advance.reversed THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % has been reversed, or was never issued', v_kind, v_advance.doc_no;
  END IF;
  IF v_advance.named IS NOT NULL OR (v_ccy = 'INR' AND NOT v_a_note) OR v_advance.ccy <> v_ccy THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % is not an advance in %', v_kind, v_advance.doc_no, v_ccy;
  END IF;
  IF v_on < v_advance.on_date THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % was made on % and cannot be applied on %', v_kind, v_advance.doc_no, v_advance.on_date, v_on;
  END IF;
  v_left_txn := v_advance.txn - v_applied;
  -- VP001 is `settle_payment_atomic`'s state for "what you read has moved: prepare it again" (migration 784), never 40001.
  IF v_left_txn IS DISTINCT FROM NULLIF(p_apply->>'expect_left_txn', '')::bigint
     OR v_advance.carried IS DISTINCT FROM NULLIF(p_apply->>'expect_unallocated_paise', '')::bigint THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % changed while this was being prepared', v_kind, v_advance.doc_no USING ERRCODE = 'VP001';
  END IF;

  SELECT COALESCE(sum((x->>'txn')::bigint), 0), COALESCE(sum((x->>'advance_paise')::bigint), 0), COALESCE(sum((x->>'booked_paise')::bigint), 0)
    INTO v_txn, v_carried, v_booked FROM jsonb_array_elements(COALESCE(p_apply->'allocations', '[]'::jsonb)) AS x;
  IF v_txn <= 0 OR v_txn > v_left_txn THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % of % is applied and % is left of it', v_txn, v_ccy, v_left_txn;
  END IF;
  -- the last of the foreign money takes the last of the rupees, and nothing takes more than is there
  IF v_carried > v_advance.carried OR (v_txn = v_left_txn AND v_carried <> v_advance.carried) THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: the advance is carried at % paise and % are applied', v_advance.carried, v_carried;
  END IF;

  -- 2. The exchange difference: one entry, and only where there is one. Gain (+) or loss (-) as the settlement functions sign it: a
  -- payable cleared for less than it was booked at is a gain, a receivable cleared for more than it was booked at is a gain.
  v_moved := CASE WHEN v_on_a_bill THEN v_booked - v_carried ELSE v_carried - v_booked END;
  IF v_ccy = 'INR' AND EXISTS (SELECT 1 FROM jsonb_array_elements(p_apply->'allocations') AS x
                                WHERE (x->>'advance_paise')::bigint IS DISTINCT FROM (x->>'txn')::bigint OR (x->>'booked_paise')::bigint IS DISTINCT FROM (x->>'txn')::bigint) THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: an amount in rupees is worth itself and has no exchange difference';
  END IF;
  IF EXISTS (SELECT 1 FROM jsonb_array_elements(p_apply->'allocations') AS x WHERE (x->>'advance_paise')::bigint <> (x->>'booked_paise')::bigint) THEN
    IF p_journal_entry IS NULL OR jsonb_typeof(p_journal_entry) <> 'object' THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: the exchange difference has no entry';
    END IF;
    IF (p_journal_entry->>'firm_id')::uuid IS DISTINCT FROM v_firm OR (p_journal_entry->>'client_id')::uuid IS DISTINCT FROM v_client
       OR (p_journal_entry->>'entry_date')::date IS DISTINCT FROM v_on OR (p_journal_entry->>'source_id')::uuid IS DISTINCT FROM v_paid_id THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: the entry is not of this client, this day and this %', v_kind USING ERRCODE = '42501';
    END IF;
    v_entry := public.post_journal_atomic(p_journal_entry, p_journal_lines);
  END IF;

  -- 3. The documents, each once, locked in one order.
  FOR v_row IN SELECT x FROM jsonb_array_elements(p_apply->'allocations') AS x ORDER BY (x->>'document_id')::uuid LOOP
    v_f := (v_row->>'txn')::bigint; v_r := (v_row->>'booked_paise')::bigint; v_a := (v_row->>'advance_paise')::bigint;
    IF v_on_a_bill THEN
      SELECT b.id, b.bill_no AS doc_no, b.vendor_id AS party, b.bill_date AS on_date, b.status, upper(COALESCE(b.txn_currency, 'INR')) AS ccy,
             CASE WHEN COALESCE(b.txn_currency, 'INR') = 'INR' THEN COALESCE(b.outstanding_paise, 0) ELSE COALESCE(b.txn_outstanding, 0) END AS open_txn,
             COALESCE(b.outstanding_paise, 0) AS open_paise, COALESCE(b.paid_txn, 0) AS paid_txn, COALESCE(b.paid_paise, 0) AS paid,
             COALESCE(b.debited_paise, 0) AS lowered, COALESCE(b.net_payable_paise, 0) + COALESCE(b.credit_note_paise, 0) AS payable
        INTO v_doc FROM public.purchase_bills b
       WHERE b.id = (v_row->>'document_id')::uuid AND b.firm_id = v_firm AND b.client_id = v_client FOR NO KEY UPDATE;
    ELSE
      SELECT i.id, i.invoice_no AS doc_no, i.customer_id AS party, i.invoice_date AS on_date, i.status, upper(COALESCE(i.txn_currency, 'INR')) AS ccy,
             CASE WHEN COALESCE(i.txn_currency, 'INR') = 'INR' THEN COALESCE(i.outstanding_paise, 0) ELSE COALESCE(i.txn_outstanding, 0) END AS open_txn,
             COALESCE(i.outstanding_paise, 0) AS open_paise, COALESCE(i.paid_txn, 0) AS paid_txn, COALESCE(i.paid_paise, 0) AS paid,
             COALESCE(i.credited_paise, 0) AS lowered, COALESCE(i.total_paise, 0) + COALESCE(i.debit_note_paise, 0) AS payable
        INTO v_doc FROM public.client_sales_invoices i
       WHERE i.id = (v_row->>'document_id')::uuid AND i.firm_id = v_firm AND i.client_id = v_client FOR NO KEY UPDATE;
    END IF;
    IF v_doc.id IS NULL THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: document % is not part of this client''s books', v_row->>'document_id';
    END IF;
    IF v_doc.party IS DISTINCT FROM v_advance.party THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % belongs to another party', v_doc.doc_no;
    END IF;
    IF v_doc.status IN ('draft', 'cancelled') OR v_doc.ccy <> v_ccy OR v_on < v_doc.on_date THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % (%, %, %) cannot take this advance on %', v_doc.doc_no, v_doc.status, v_doc.ccy, v_doc.on_date, v_on;
    END IF;
    IF v_doc.paid IS DISTINCT FROM NULLIF(v_row->>'expect_paid_paise', '')::bigint
       OR v_doc.paid_txn IS DISTINCT FROM NULLIF(v_row->>'expect_paid_txn', '')::bigint
       OR v_doc.lowered IS DISTINCT FROM NULLIF(v_row->>'expect_lowered_paise', '')::bigint
       -- migration 1006: what is open in both amounts, which a note of either kind moves
       OR (NULLIF(v_row->>'expect_open_txn', '') IS NOT NULL AND v_doc.open_txn <> (v_row->>'expect_open_txn')::bigint)
       OR (NULLIF(v_row->>'expect_open_paise', '') IS NOT NULL AND v_doc.open_paise <> (v_row->>'expect_open_paise')::bigint) THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % changed while this was being prepared', v_doc.doc_no USING ERRCODE = 'VP001';
    END IF;
    IF v_f <= 0 OR v_r < 0 OR v_a < 0 OR v_f > v_doc.open_txn OR v_doc.paid + v_r + v_doc.lowered > v_doc.payable THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % is more than % has left', v_f, v_doc.doc_no;
    END IF;
    v_status := CASE WHEN v_f >= v_doc.open_txn THEN 'paid' ELSE 'partially_paid' END;
    IF v_on_a_bill THEN
      UPDATE public.purchase_bills SET paid_paise = v_doc.paid + v_r, paid_txn = v_doc.paid_txn + CASE WHEN v_ccy = 'INR' THEN 0 ELSE v_f END,
             status = v_status, updated_at = now() WHERE id = v_doc.id;
    ELSE
      UPDATE public.client_sales_invoices SET paid_paise = v_doc.paid + v_r, paid_txn = v_doc.paid_txn + CASE WHEN v_ccy = 'INR' THEN 0 ELSE v_f END,
             status = v_status, updated_at = now() WHERE id = v_doc.id;
    END IF;
    IF v_kind = 'payment' THEN
      INSERT INTO public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_paid_id, v_doc.id, v_r, v_f, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    ELSIF v_kind = 'receipt' THEN
      INSERT INTO public.receipt_allocations (receipt_id, sales_invoice_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_paid_id, v_doc.id, v_r, v_f, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    ELSIF v_kind = 'credit_note' THEN
      INSERT INTO public.credit_note_allocations (firm_id, credit_note_id, sales_invoice_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_firm, v_paid_id, v_doc.id, v_r, CASE WHEN v_ccy = 'INR' THEN NULL ELSE v_f END, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    ELSE
      INSERT INTO public.debit_note_allocations (firm_id, debit_note_id, purchase_bill_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_firm, v_paid_id, v_doc.id, v_r, CASE WHEN v_ccy = 'INR' THEN NULL ELSE v_f END, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    END IF;
    IF v_a <> v_r THEN
      INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate,
                                         base_delta_paise, journal_entry_id, rate_source, created_by)
      VALUES (v_firm, v_client, 'realized', CASE v_kind WHEN 'payment' THEN 'purchase_payment_allocation' WHEN 'receipt' THEN 'receipt_allocation'
                                                WHEN 'credit_note' THEN 'credit_note_allocation' ELSE 'debit_note_allocation' END, v_alloc,
              v_ccy, NULLIF(v_row->>'document_rate', '')::numeric, NULLIF(p_apply->>'settlement_rate', '')::numeric,
              CASE WHEN v_on_a_bill THEN v_r - v_a ELSE v_a - v_r END, v_entry, CASE WHEN v_a_note THEN 'note' ELSE 'advance' END,
              NULLIF(p_apply->>'created_by', '')::uuid);
    END IF;
    v_out := v_out || jsonb_build_object('allocation_id', v_alloc, 'document_id', v_doc.id, 'document_no', v_doc.doc_no, 'txn', v_f,
                                         'booked_paise', v_r, 'advance_paise', v_a, 'new_status', v_status);
  END LOOP;

  -- 4. What is left of the advance.
  IF v_kind = 'payment' THEN
    UPDATE public.purchase_payments SET unallocated_paise = v_advance.carried - v_carried, updated_at = now() WHERE id = v_paid_id;
  ELSIF v_kind = 'receipt' THEN
    UPDATE public.receipts SET unallocated_paise = v_advance.carried - v_carried, updated_at = now() WHERE id = v_paid_id;
  ELSIF v_kind = 'credit_note' THEN
    UPDATE public.credit_notes SET applied_paise = applied_paise + v_carried, applied_txn = applied_txn + CASE WHEN v_ccy = 'INR' THEN 0 ELSE v_txn END WHERE id = v_paid_id;
  ELSE
    UPDATE public.debit_notes SET applied_paise = applied_paise + v_carried, applied_txn = applied_txn + CASE WHEN v_ccy = 'INR' THEN 0 ELSE v_txn END WHERE id = v_paid_id;
  END IF;
  RETURN jsonb_build_object('allocations', v_out, 'journal_entry_id', v_entry, 'realized_fx_paise', v_moved,
                            'left_txn', v_left_txn - v_txn, 'unallocated_paise', v_advance.carried - v_carried);
END
$fn$;


-- ── 5. Issuing a note ───────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION public.issue_note_atomic(p_note jsonb, p_entry jsonb, p_lines jsonb)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $fn$
DECLARE
  v_kind        text := p_note->>'kind';                              -- 'credit_note', 'sales_debit_note', 'debit_note' or 'purchase_credit_note'
  v_lowers      boolean := COALESCE(p_note->>'kind', '') IN ('credit_note', 'debit_note');
  v_note_id     uuid := NULLIF(p_note->>'note_id', '')::uuid;
  v_firm        uuid := NULLIF(p_entry->>'firm_id', '')::uuid;
  v_client      uuid := NULLIF(p_entry->>'client_id', '')::uuid;
  v_applied     bigint := COALESCE(NULLIF(p_note->>'applied_paise', '')::bigint, 0);
  v_applied_txn bigint := COALESCE(NULLIF(p_note->>'applied_txn', '')::bigint, 0);
  v_party       bigint := NULLIF(p_note->>'party_paise', '')::bigint;
  v_exchange    bigint := COALESCE(NULLIF(p_note->>'exchange_paise', '')::bigint, 0);
  v_expect      jsonb := COALESCE(p_note->'expect', '{}'::jsonb);
  v_note        record;
  v_doc         record;
  v_abroad      boolean;
  v_total       bigint;
  v_before      bigint := 0;
  v_open        bigint;
  v_status      text;
  v_entry       uuid;
BEGIN
  IF v_kind IS NULL OR v_kind NOT IN ('credit_note', 'sales_debit_note', 'debit_note', 'purchase_credit_note') THEN
    RAISE EXCEPTION 'issue_note_atomic: say which of the four notes is issued';
  END IF;
  IF v_note_id IS NULL OR p_entry IS NULL OR p_entry = '{}'::jsonb OR p_lines IS NULL THEN
    RAISE EXCEPTION 'issue_note_atomic: a note, its entry and its lines are all required';
  END IF;
  -- No signed-in caller holds EXECUTE (below); a grant restored by hand would meet this check first.
  PERFORM public.assert_caller_acts_for('issue_note_atomic', v_firm, v_client, '[["accounting","write","Executive"]]'::jsonb);
  IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = v_client AND c.firm_id = v_firm) THEN
    RAISE EXCEPTION 'issue_note_atomic: client % is not a client of firm %', v_client, v_firm USING ERRCODE = '42501';
  END IF;
  PERFORM public.carry_audit_actor(p_entry->>'audit_actor', p_entry->>'created_by', v_firm);

  -- 1. THE LOCK. A second issue of this note waits here and then finds it issued.
  IF v_kind = 'credit_note' THEN
    SELECT n.id, n.credit_note_no AS note_no, n.credit_note_date AS on_date, n.customer_id AS party, n.sales_invoice_id AS document_id, n.status, n.deleted_at, n.total_paise,
           n.txn_currency AS ccy, n.txn_total, n.exchange_rate, n.rate_basis, n.books_rate, n.books_rate_source
      INTO v_note FROM public.credit_notes n WHERE n.id = v_note_id AND n.firm_id = v_firm AND n.client_id = v_client FOR UPDATE;
  ELSIF v_kind = 'sales_debit_note' THEN
    SELECT n.id, n.debit_note_no AS note_no, n.debit_note_date AS on_date, n.customer_id AS party, n.sales_invoice_id AS document_id, n.status, n.deleted_at, n.total_paise,
           n.txn_currency AS ccy, n.txn_total, n.exchange_rate, n.rate_basis, n.books_rate, n.books_rate_source
      INTO v_note FROM public.sales_debit_notes n WHERE n.id = v_note_id AND n.firm_id = v_firm AND n.client_id = v_client FOR UPDATE;
  ELSIF v_kind = 'debit_note' THEN
    SELECT n.id, n.debit_note_no AS note_no, n.debit_note_date AS on_date, n.vendor_id AS party, n.purchase_bill_id AS document_id, n.status, n.deleted_at, n.total_paise,
           n.txn_currency AS ccy, n.txn_total, n.exchange_rate, n.rate_basis, n.books_rate, n.books_rate_source
      INTO v_note FROM public.debit_notes n WHERE n.id = v_note_id AND n.firm_id = v_firm AND n.client_id = v_client FOR UPDATE;
  ELSE
    SELECT n.id, n.credit_note_no AS note_no, n.credit_note_date AS on_date, n.vendor_id AS party, n.purchase_bill_id AS document_id, n.status, n.deleted_at, n.total_paise,
           n.txn_currency AS ccy, n.txn_total, n.exchange_rate, n.rate_basis, n.books_rate, n.books_rate_source
      INTO v_note FROM public.purchase_credit_notes n WHERE n.id = v_note_id AND n.firm_id = v_firm AND n.client_id = v_client FOR UPDATE;
  END IF;
  IF v_note.id IS NULL THEN
    RAISE EXCEPTION 'issue_note_atomic: % is not a note of this client', v_note_id USING ERRCODE = '42501';
  END IF;
  IF v_note.status IS DISTINCT FROM 'draft' OR v_note.deleted_at IS NOT NULL THEN
    RAISE EXCEPTION 'issue_note_atomic: the note is % and not a draft', CASE WHEN v_note.deleted_at IS NOT NULL THEN 'removed' ELSE COALESCE(v_note.status, 'unknown') END
      USING ERRCODE = '55000';
  END IF;
  v_abroad := upper(COALESCE(v_note.ccy, 'INR')) <> 'INR';
  v_total := CASE WHEN v_abroad THEN COALESCE(v_note.txn_total, 0) ELSE v_note.total_paise END;
  -- What was worked out was worked out from this note as it stood: a draft edited meanwhile is prepared again.
  IF v_note.document_id IS DISTINCT FROM NULLIF(p_note->>'document_id', '')::uuid OR v_total IS DISTINCT FROM NULLIF(p_note->>'total', '')::bigint
     OR v_note.total_paise IS DISTINCT FROM NULLIF(p_note->>'total_paise', '')::bigint THEN
    RAISE EXCEPTION 'issue_note_atomic: % changed while this was being prepared', v_note.note_no USING ERRCODE = 'VP001';
  END IF;
  -- The entry is this note's own: its number, its day, its source.
  IF p_entry->>'reference_no' IS DISTINCT FROM v_note.note_no OR NULLIF(p_entry->>'entry_date', '')::date IS DISTINCT FROM v_note.on_date
     OR p_entry->>'source_id' IS DISTINCT FROM v_note.id::text OR p_entry->>'source_type' IS DISTINCT FROM v_kind
     OR COALESCE((p_entry->>'is_posted')::boolean, false) IS NOT TRUE THEN
    RAISE EXCEPTION 'issue_note_atomic: the entry is not the posted entry of this note (number, date and source must be its own)' USING ERRCODE = '42501';
  END IF;
  IF (v_abroad AND v_party IS NULL) OR (NOT v_abroad AND (v_party IS NOT NULL OR v_applied_txn <> 0 OR v_exchange <> 0)) THEN
    RAISE EXCEPTION 'issue_note_atomic: a note in rupees is worth itself, and one in another currency says what it moved the party''s account by';
  END IF;

  -- 2. The document it corrects.
  IF v_note.document_id IS NOT NULL THEN
    IF v_kind IN ('credit_note', 'sales_debit_note') THEN
      SELECT d.id, d.invoice_no AS doc_no, d.status, d.deleted_at, COALESCE(d.txn_currency, 'INR') AS ccy, COALESCE(d.total_paise, 0) - COALESCE(d.round_off_paise, 0) AS charged,
             COALESCE(d.txn_total, 0) AS charged_txn, COALESCE(d.paid_paise, 0) AS paid, COALESCE(d.paid_txn, 0) AS paid_txn, COALESCE(d.credited_paise, 0) AS less,
             COALESCE(d.credited_txn, 0) AS less_txn, COALESCE(d.debit_note_paise, 0) AS more, COALESCE(d.debit_note_txn, 0) AS more_txn,
             COALESCE(d.outstanding_paise, 0) AS open_paise, COALESCE(d.txn_outstanding, 0) AS open_txn
        INTO v_doc FROM public.client_sales_invoices d WHERE d.id = v_note.document_id AND d.firm_id = v_firm AND d.client_id = v_client FOR NO KEY UPDATE;
    ELSE
      SELECT d.id, d.bill_no AS doc_no, d.status, d.deleted_at, COALESCE(d.txn_currency, 'INR') AS ccy, COALESCE(d.total_paise, 0) - COALESCE(d.round_off_paise, 0) AS charged,
             COALESCE(d.txn_total, 0) AS charged_txn, COALESCE(d.paid_paise, 0) AS paid, COALESCE(d.paid_txn, 0) AS paid_txn, COALESCE(d.debited_paise, 0) AS less,
             COALESCE(d.debited_txn, 0) AS less_txn, COALESCE(d.credit_note_paise, 0) AS more, COALESCE(d.credit_note_txn, 0) AS more_txn,
             COALESCE(d.outstanding_paise, 0) AS open_paise, COALESCE(d.txn_outstanding, 0) AS open_txn
        INTO v_doc FROM public.purchase_bills d WHERE d.id = v_note.document_id AND d.firm_id = v_firm AND d.client_id = v_client FOR NO KEY UPDATE;
    END IF;
    IF v_doc.id IS NULL THEN
      RAISE EXCEPTION 'issue_note_atomic: document % is not part of this client''s books', v_note.document_id USING ERRCODE = '42501';
    END IF;
    IF v_doc.paid IS DISTINCT FROM NULLIF(v_expect->>'paid_paise', '')::bigint OR v_doc.paid_txn IS DISTINCT FROM NULLIF(v_expect->>'paid_txn', '')::bigint
       OR v_doc.less IS DISTINCT FROM NULLIF(v_expect->>'less_paise', '')::bigint OR v_doc.less_txn IS DISTINCT FROM NULLIF(v_expect->>'less_txn', '')::bigint
       OR v_doc.more IS DISTINCT FROM NULLIF(v_expect->>'more_paise', '')::bigint OR v_doc.more_txn IS DISTINCT FROM NULLIF(v_expect->>'more_txn', '')::bigint
       OR v_doc.status IS DISTINCT FROM v_expect->>'status' THEN
      RAISE EXCEPTION 'issue_note_atomic: % changed while this was being prepared', v_doc.doc_no USING ERRCODE = 'VP001';
    END IF;
    IF v_doc.status IN ('draft', 'cancelled') OR v_doc.deleted_at IS NOT NULL OR upper(v_doc.ccy) <> upper(COALESCE(v_note.ccy, 'INR')) THEN
      RAISE EXCEPTION 'issue_note_atomic: % (%, %) cannot take this note', v_doc.doc_no, v_doc.status, v_doc.ccy;
    END IF;
    v_open := CASE WHEN v_abroad THEN v_doc.open_txn ELSE v_doc.open_paise END;
    IF v_lowers THEN
      -- A note takes back no more than was charged, with the notes already issued counted under this lock (CGST Act s.34(1)): two issued at once cannot pass it together.
      IF v_kind = 'credit_note' THEN
      SELECT COALESCE(sum(CASE WHEN v_abroad THEN COALESCE(n.txn_total, 0) ELSE n.total_paise END), 0) INTO v_before
        FROM public.credit_notes n WHERE n.firm_id = v_firm AND n.client_id = v_client AND n.sales_invoice_id = v_doc.id AND n.id <> v_note.id AND n.status IN ('issued', 'applied') AND n.deleted_at IS NULL;
      ELSE
      SELECT COALESCE(sum(CASE WHEN v_abroad THEN COALESCE(n.txn_total, 0) ELSE n.total_paise END), 0) INTO v_before
        FROM public.debit_notes n WHERE n.firm_id = v_firm AND n.client_id = v_client AND n.purchase_bill_id = v_doc.id AND n.id <> v_note.id AND n.status IN ('issued', 'applied') AND n.deleted_at IS NULL;
      END IF;
      IF v_total + v_before > (CASE WHEN v_abroad THEN v_doc.charged_txn + v_doc.more_txn ELSE v_doc.charged + v_doc.more END) THEN
        RAISE EXCEPTION 'issue_note_atomic: % changed while this was being prepared: the notes on it now come to more than it charged', v_doc.doc_no USING ERRCODE = 'VP001';
      END IF;
      IF v_applied < 0 OR v_applied_txn < 0 OR v_applied > GREATEST(v_doc.open_paise, 0) OR (CASE WHEN v_abroad THEN v_applied_txn ELSE v_applied END) <> LEAST(v_total, GREATEST(v_open, 0)) THEN
        RAISE EXCEPTION 'issue_note_atomic: % of the note is taken off %, which owes %', CASE WHEN v_abroad THEN v_applied_txn ELSE v_applied END, v_doc.doc_no, v_open;
      END IF;
      v_open := v_open - CASE WHEN v_abroad THEN v_applied_txn ELSE v_applied END;
    ELSE
      IF v_applied < 0 OR (CASE WHEN v_abroad THEN v_applied_txn ELSE v_applied END) <> v_total THEN
        RAISE EXCEPTION 'issue_note_atomic: a note that raises % is all added to it', v_doc.doc_no;
      END IF;
      v_open := v_open + CASE WHEN v_abroad THEN v_applied_txn ELSE v_applied END;
    END IF;
    v_status := CASE WHEN v_open <= 0 THEN 'paid' WHEN v_doc.paid + v_doc.less + CASE WHEN v_lowers THEN v_applied ELSE 0 END > 0 THEN 'partially_paid' ELSE v_doc.status END;
    IF v_applied > 0 OR v_applied_txn > 0 THEN
      IF v_kind = 'credit_note' THEN
        UPDATE public.client_sales_invoices SET credited_paise = COALESCE(credited_paise, 0) + v_applied, credited_txn = credited_txn + CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
               status = v_status, updated_at = now() WHERE id = v_doc.id;
        INSERT INTO public.credit_note_allocations (firm_id, credit_note_id, sales_invoice_id, allocated_paise, allocated_txn)
        VALUES (v_firm, v_note.id, v_doc.id, v_applied, CASE WHEN v_abroad THEN v_applied_txn END);
      ELSIF v_kind = 'sales_debit_note' THEN
        UPDATE public.client_sales_invoices SET debit_note_paise = COALESCE(debit_note_paise, 0) + v_applied, debit_note_txn = debit_note_txn + CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
               status = v_status, updated_at = now() WHERE id = v_doc.id;
        INSERT INTO public.sales_debit_note_allocations (firm_id, debit_note_id, sales_invoice_id, allocated_paise, allocated_txn)
        VALUES (v_firm, v_note.id, v_doc.id, v_applied, CASE WHEN v_abroad THEN v_applied_txn END);
      ELSIF v_kind = 'debit_note' THEN
        UPDATE public.purchase_bills SET debited_paise = COALESCE(debited_paise, 0) + v_applied, debited_txn = debited_txn + CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
               status = v_status, updated_at = now() WHERE id = v_doc.id;
        INSERT INTO public.debit_note_allocations (firm_id, debit_note_id, purchase_bill_id, allocated_paise, allocated_txn)
        VALUES (v_firm, v_note.id, v_doc.id, v_applied, CASE WHEN v_abroad THEN v_applied_txn END);
      ELSE
        UPDATE public.purchase_bills SET credit_note_paise = COALESCE(credit_note_paise, 0) + v_applied, credit_note_txn = credit_note_txn + CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
               status = v_status, updated_at = now() WHERE id = v_doc.id;
        INSERT INTO public.purchase_credit_note_allocations (firm_id, credit_note_id, purchase_bill_id, allocated_paise, allocated_txn)
        VALUES (v_firm, v_note.id, v_doc.id, v_applied, CASE WHEN v_abroad THEN v_applied_txn END);
      END IF;
    END IF;
  ELSIF v_applied <> 0 OR v_applied_txn <> 0 OR v_abroad THEN
    RAISE EXCEPTION 'issue_note_atomic: a note against no document is in rupees and is put against nothing';
  END IF;

  -- 3. The entry, by the ledger's own writer: it asks the balance and whether the year is closed, and answers a retry with the entry that is already there.
  v_entry := public.post_journal_atomic(p_entry, p_lines);
  IF NOT EXISTS (SELECT 1 FROM public.journal_entries e WHERE e.id = v_entry AND e.firm_id = v_firm AND e.client_id = v_client AND e.source_type = v_kind AND e.source_id = v_note.id
                    AND e.is_posted AND e.deleted_at IS NULL AND NOT COALESCE(e.is_reversed, false)) THEN
    RAISE EXCEPTION 'issue_note_atomic: the ledger entry under this note''s number and date is not this note''s own' USING ERRCODE = '42501';
  END IF;
  IF v_exchange <> 0 AND NOT EXISTS (SELECT 1 FROM public.fx_adjustments f WHERE f.firm_id = v_firm AND f.document_type = v_kind AND f.document_id = v_note.id AND f.journal_entry_id = v_entry) THEN
    INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by)
    VALUES (v_firm, v_client, 'realized', v_kind, v_note.id, v_note.ccy, v_note.exchange_rate, CASE WHEN v_note.rate_basis = 'own_day_rate' THEN v_note.books_rate ELSE v_note.exchange_rate END,
            v_exchange, v_entry, CASE WHEN v_note.rate_basis = 'own_day_rate' THEN v_note.books_rate_source ELSE 'document' END, NULLIF(p_entry->>'created_by', '')::uuid);
  END IF;

  -- 4. The note.
  IF v_kind = 'credit_note' THEN
    UPDATE public.credit_notes SET status = 'issued', journal_entry_id = v_entry, applied_paise = v_applied, applied_txn = CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
           party_paise = CASE WHEN v_abroad THEN v_party END, updated_at = now() WHERE id = v_note.id;
  ELSIF v_kind = 'sales_debit_note' THEN
    UPDATE public.sales_debit_notes SET status = 'issued', journal_entry_id = v_entry, applied_paise = v_applied, applied_txn = CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
           party_paise = CASE WHEN v_abroad THEN v_party END, updated_at = now() WHERE id = v_note.id;
  ELSIF v_kind = 'debit_note' THEN
    UPDATE public.debit_notes SET status = 'issued', journal_entry_id = v_entry, applied_paise = v_applied, applied_txn = CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
           party_paise = CASE WHEN v_abroad THEN v_party END WHERE id = v_note.id;
  ELSE
    UPDATE public.purchase_credit_notes SET status = 'issued', journal_entry_id = v_entry, applied_paise = v_applied, applied_txn = CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
           party_paise = CASE WHEN v_abroad THEN v_party END WHERE id = v_note.id;
  END IF;
  RETURN jsonb_build_object('journal_entry_id', v_entry, 'document_status', v_status);
END
$fn$;
COMMENT ON FUNCTION public.issue_note_atomic(jsonb, jsonb, jsonb) IS 'Issues a credit or a debit note: its document moves, its entry is posted and it is marked issued, or none of it happens. Migration 1006.';
REVOKE ALL ON FUNCTION public.issue_note_atomic(jsonb, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.issue_note_atomic(jsonb, jsonb, jsonb) TO service_role;


-- ── 6. The reads ────────────────────────────────────────────────────────────
CREATE OR REPLACE FUNCTION public.party_opening_position(p_firm uuid, p_client uuid, p_party uuid, p_kind text, p_before date)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
    v_my_firm  uuid;
    v_internal uuid;
    v_seed     bigint := 0;
    v_out      jsonb;
BEGIN
    IF p_kind NOT IN ('customer', 'vendor') THEN
        RAISE EXCEPTION 'party_opening_position: p_kind must be customer or vendor, got %', p_kind
            USING ERRCODE = '22023';
    END IF;

    IF auth.uid() IS NOT NULL THEN
        v_my_firm := public.get_my_firm_id();

        IF v_my_firm IS NULL THEN
            RAISE EXCEPTION 'party_opening_position: caller has no user record in this database'
                USING ERRCODE = '42501';
        END IF;

        IF p_firm IS DISTINCT FROM v_my_firm THEN
            RAISE EXCEPTION 'party_opening_position: firm % is not the caller''s firm', p_firm
                USING ERRCODE = '42501';
        END IF;

        IF NOT public.can_access_client(p_client::text) THEN
            RAISE EXCEPTION 'party_opening_position: client % is not assigned to the caller', p_client
                USING ERRCODE = '42501';
        END IF;

        v_internal := public.my_internal_client_id();
        IF v_internal IS NOT NULL
           AND p_client = v_internal
           AND COALESCE(public.get_my_role(), '') <> 'Partner' THEN
            RAISE EXCEPTION 'party_opening_position: only a Partner may read the firm''s internal client'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    IF p_kind = 'customer' THEN
        SELECT COALESCE(c.opening_balance_paise, 0) INTO v_seed
          FROM public.customers c
         WHERE c.id = p_party AND c.firm_id = p_firm AND c.client_id = p_client;
    ELSE
        SELECT COALESCE(v.opening_balance_paise, 0) INTO v_seed
          FROM public.vendors v
         WHERE v.id = p_party AND v.firm_id = p_firm AND v.client_id = p_client;
    END IF;
    v_seed := COALESCE(v_seed, 0);

    WITH ev AS (
        -- ── receivable side ──────────────────────────────────────────────────
        -- Invoice: DEBIT. Foreign leg is txn_total, falling back to the base
        -- amount, which is _ccy_view's rule for every stream below too.
        SELECT i.invoice_date AS when_on,
               COALESCE(i.total_paise, 0) AS dr, 0::bigint AS cr,
               upper(COALESCE(i.txn_currency, 'INR')) AS cur,
               COALESCE(i.txn_total, COALESCE(i.total_paise, 0)) AS txn
          FROM public.client_sales_invoices i
         WHERE p_kind = 'customer'
           AND i.firm_id = p_firm AND i.client_id = p_client AND i.customer_id = p_party
           AND i.deleted_at IS NULL
           AND COALESCE(i.status, '') NOT IN ('draft', 'cancelled')
           AND NOT i.is_opening          -- already in the seed: it is the breakup of the opening balance (POST-A-943)
           AND i.invoice_date < p_before

        UNION ALL
        -- Debit note: DEBIT (CGST Act §34(3) undercharge correction).
        SELECT d.debit_note_date, COALESCE(d.party_paise, d.total_paise, 0), 0::bigint,
               upper(COALESCE(d.txn_currency, 'INR')), COALESCE(d.txn_total, COALESCE(d.party_paise, d.total_paise, 0))
          FROM public.sales_debit_notes d
         WHERE p_kind = 'customer'
           AND d.firm_id = p_firm AND d.client_id = p_client AND d.customer_id = p_party
           AND d.deleted_at IS NULL
           AND COALESCE(d.status, '') NOT IN ('draft', 'cancelled')
           AND d.debit_note_date < p_before

        UNION ALL
        -- Credit note: CREDIT.
        SELECT n.credit_note_date, 0::bigint, COALESCE(n.party_paise, n.total_paise, 0),
               upper(COALESCE(n.txn_currency, 'INR')), COALESCE(n.txn_total, COALESCE(n.party_paise, n.total_paise, 0))
          FROM public.credit_notes n
         WHERE p_kind = 'customer'
           AND n.firm_id = p_firm AND n.client_id = p_client AND n.customer_id = p_party
           AND n.deleted_at IS NULL
           AND COALESCE(n.status, '') NOT IN ('draft', 'cancelled')
           AND n.credit_note_date < p_before

        UNION ALL
        -- Receipt: CREDIT, by its true AR relief — allocations at each invoice's
        -- BOOKED rate plus any unallocated excess, not the cash-rate total.
        -- receipt_allocations deliberately unfiltered on is_voided: see header.
        -- A part put against an invoice LATER came off the customer on the receipt's own day at what the advance was carried at; the
        -- difference from the invoice's booked rate is a movement of the day it was applied, the arm below (migration 955).
        SELECT r.receipt_date, 0::bigint,
               COALESCE((SELECT SUM(COALESCE(ra.advance_paise, ra.allocated_paise, 0))
                           FROM public.receipt_allocations ra
                          WHERE ra.receipt_id = r.id), 0)
             + COALESCE(r.unallocated_paise, 0),
               upper(COALESCE(r.txn_currency, 'INR')),
               COALESCE(r.txn_amount,
                        COALESCE((SELECT SUM(COALESCE(ra.advance_paise, ra.allocated_paise, 0))
                                    FROM public.receipt_allocations ra
                                   WHERE ra.receipt_id = r.id), 0)
                      + COALESCE(r.unallocated_paise, 0))
          FROM public.receipts r
         WHERE p_kind = 'customer'
           AND r.firm_id = p_firm AND r.client_id = p_client AND r.customer_id = p_party
           AND NOT COALESCE(r.is_reversed, false)
           AND r.receipt_date < p_before

        UNION ALL
        -- An advance put against an invoice after it was received: the exchange difference, on the day it was applied (migration 955).
        SELECT ra.applied_on, GREATEST(ra.advance_paise - ra.allocated_paise, 0), GREATEST(ra.allocated_paise - ra.advance_paise, 0),
               upper(COALESCE(r.txn_currency, 'INR')), 0::bigint
          FROM public.receipt_allocations ra
          JOIN public.receipts r ON r.id = ra.receipt_id
         WHERE p_kind = 'customer'
           AND r.firm_id = p_firm AND r.client_id = p_client AND r.customer_id = p_party
           AND NOT COALESCE(r.is_reversed, false)
           AND ra.applied_on IS NOT NULL AND ra.advance_paise <> ra.allocated_paise
           AND ra.applied_on < p_before

        UNION ALL
        -- What was left of a credit note, put against another invoice: the exchange difference, on the day it was applied (migration 1006).
        SELECT ca.applied_on, GREATEST(ca.advance_paise - ca.allocated_paise, 0), GREATEST(ca.allocated_paise - ca.advance_paise, 0),
               upper(COALESCE(n.txn_currency, 'INR')), 0::bigint
          FROM public.credit_note_allocations ca
          JOIN public.credit_notes n ON n.id = ca.credit_note_id
         WHERE p_kind = 'customer'
           AND n.firm_id = p_firm AND n.client_id = p_client AND n.customer_id = p_party
           AND n.deleted_at IS NULL AND n.status = 'issued'
           AND ca.applied_on IS NOT NULL AND ca.advance_paise <> ca.allocated_paise
           AND ca.applied_on < p_before

        UNION ALL
        -- A voucher of the old books that names this customer, on whichever side it moved them (migration 944).
        SELECT w.voucher_date, w.debit_paise, w.credit_paise, 'INR', w.debit_paise + w.credit_paise
          FROM public.carried_over_voucher_parties w
         WHERE p_kind = 'customer'
           AND w.firm_id = p_firm AND w.client_id = p_client AND w.customer_id = p_party
           AND w.voucher_date < p_before

        UNION ALL
        -- A manual journal that names this customer, on whichever side it moved them (migration 983).
        SELECT je.entry_date, jl.debit_paise, jl.credit_paise, 'INR', jl.debit_paise + jl.credit_paise
          FROM public.journal_lines jl
          JOIN public.journal_entries je ON je.id = jl.journal_entry_id
         WHERE p_kind = 'customer'
           AND jl.customer_id = p_party
           AND je.firm_id = p_firm AND je.client_id = p_client
           AND je.is_posted AND je.deleted_at IS NULL
           AND je.entry_date < p_before

        -- ── payable side ─────────────────────────────────────────────────────
        UNION ALL
        -- Bill: CREDIT (increases what is owed to the vendor).
        SELECT b.bill_date, 0::bigint, COALESCE(b.net_payable_paise, 0),
               upper(COALESCE(b.txn_currency, 'INR')),
               COALESCE(b.txn_net_payable, COALESCE(b.net_payable_paise, 0))
          FROM public.purchase_bills b
         WHERE p_kind = 'vendor'
           AND b.firm_id = p_firm AND b.client_id = p_client AND b.vendor_id = p_party
           AND b.deleted_at IS NULL
           AND COALESCE(b.status, '') NOT IN ('draft', 'cancelled')
           AND NOT b.is_opening          -- already in the seed, as above
           AND b.bill_date < p_before

        UNION ALL
        -- Purchase credit note: CREDIT.
        SELECT pn.credit_note_date, 0::bigint, COALESCE(pn.party_paise, pn.total_paise, 0),
               upper(COALESCE(pn.txn_currency, 'INR')), COALESCE(pn.txn_total, COALESCE(pn.party_paise, pn.total_paise, 0))
          FROM public.purchase_credit_notes pn
         WHERE p_kind = 'vendor'
           AND pn.firm_id = p_firm AND pn.client_id = p_client AND pn.vendor_id = p_party
           AND pn.deleted_at IS NULL
           AND COALESCE(pn.status, '') NOT IN ('draft', 'cancelled')
           AND pn.credit_note_date < p_before

        UNION ALL
        -- Debit note raised on the vendor: DEBIT (reduces the payable).
        SELECT vd.debit_note_date, COALESCE(vd.party_paise, vd.total_paise, 0), 0::bigint,
               upper(COALESCE(vd.txn_currency, 'INR')), COALESCE(vd.txn_total, COALESCE(vd.party_paise, vd.total_paise, 0))
          FROM public.debit_notes vd
         WHERE p_kind = 'vendor'
           AND vd.firm_id = p_firm AND vd.client_id = p_client AND vd.vendor_id = p_party
           AND vd.deleted_at IS NULL
           AND COALESCE(vd.status, '') NOT IN ('draft', 'cancelled')
           AND vd.debit_note_date < p_before

        UNION ALL
        -- Payment: DEBIT, by its true AP relief — the cash amount plus the
        -- booked/settlement rate delta that fx_adjustments recorded. Zero for an
        -- INR payment, so this is the same number the old formula gave there.
        SELECT p.payment_date,
               COALESCE(p.amount_paise, 0)
             + COALESCE((SELECT SUM(COALESCE(a.base_delta_paise, 0))
                           FROM public.fx_adjustments a
                          WHERE a.firm_id = p_firm AND a.client_id = p_client
                            AND a.document_type = 'purchase_payment'
                            AND a.document_id = p.id), 0),
               0::bigint,
               upper(COALESCE(p.txn_currency, 'INR')),
               COALESCE(p.txn_amount,
                        COALESCE(p.amount_paise, 0)
                      + COALESCE((SELECT SUM(COALESCE(a.base_delta_paise, 0))
                                    FROM public.fx_adjustments a
                                   WHERE a.firm_id = p_firm AND a.client_id = p_client
                                     AND a.document_type = 'purchase_payment'
                                     AND a.document_id = p.id), 0))
          FROM public.purchase_payments p
         WHERE p_kind = 'vendor'
           AND p.firm_id = p_firm AND p.client_id = p_client AND p.vendor_id = p_party
           AND NOT COALESCE(p.is_reversed, false)
           AND p.payment_date < p_before

        UNION ALL
        -- An advance put against a bill after it was paid: the exchange difference, on the day it was applied (migration 955).
        SELECT pa.applied_on, GREATEST(pa.allocated_paise - pa.advance_paise, 0), GREATEST(pa.advance_paise - pa.allocated_paise, 0),
               upper(COALESCE(p.txn_currency, 'INR')), 0::bigint
          FROM public.purchase_payment_allocations pa
          JOIN public.purchase_payments p ON p.id = pa.purchase_payment_id
         WHERE p_kind = 'vendor'
           AND p.firm_id = p_firm AND p.client_id = p_client AND p.vendor_id = p_party
           AND NOT COALESCE(p.is_reversed, false)
           AND pa.applied_on IS NOT NULL AND pa.advance_paise <> pa.allocated_paise
           AND pa.applied_on < p_before

        UNION ALL
        -- What was left of a debit note, put against another bill: the exchange difference, on the day it was applied (migration 1006).
        SELECT da.applied_on, GREATEST(da.allocated_paise - da.advance_paise, 0), GREATEST(da.advance_paise - da.allocated_paise, 0),
               upper(COALESCE(vd.txn_currency, 'INR')), 0::bigint
          FROM public.debit_note_allocations da
          JOIN public.debit_notes vd ON vd.id = da.debit_note_id
         WHERE p_kind = 'vendor'
           AND vd.firm_id = p_firm AND vd.client_id = p_client AND vd.vendor_id = p_party
           AND vd.deleted_at IS NULL AND vd.status = 'issued'
           AND da.applied_on IS NOT NULL AND da.advance_paise <> da.allocated_paise
           AND da.applied_on < p_before

        UNION ALL
        -- A voucher of the old books that names this supplier (migration 944).
        SELECT w.voucher_date, w.debit_paise, w.credit_paise, 'INR', w.debit_paise + w.credit_paise
          FROM public.carried_over_voucher_parties w
         WHERE p_kind = 'vendor'
           AND w.firm_id = p_firm AND w.client_id = p_client AND w.vendor_id = p_party
           AND w.voucher_date < p_before

        UNION ALL
        -- A manual journal that names this supplier, on whichever side it moved them (migration 983).
        SELECT je.entry_date, jl.debit_paise, jl.credit_paise, 'INR', jl.debit_paise + jl.credit_paise
          FROM public.journal_lines jl
          JOIN public.journal_entries je ON je.id = jl.journal_entry_id
         WHERE p_kind = 'vendor'
           AND jl.vendor_id = p_party
           AND je.firm_id = p_firm AND je.client_id = p_client
           AND je.is_posted AND je.deleted_at IS NULL
           AND je.entry_date < p_before
    ),
    signed AS (
        -- One place decides the sign, as build_statement does: receivable is
        -- debit-positive, payable is credit-positive. The foreign leg moves with
        -- the base leg, which is attach_currency_outstanding's fx_signed rule.
        SELECT cur,
               CASE WHEN p_kind = 'customer' THEN dr - cr ELSE cr - dr END AS base_delta,
               txn
          FROM ev
    ),
    per_ccy AS (
        SELECT cur,
               SUM(base_delta)::bigint AS base_paise,
               SUM(CASE WHEN base_delta >= 0 THEN txn ELSE -txn END)::bigint AS foreign_minor
          FROM signed
         GROUP BY cur
    ),
    -- The seed is booked to INR, and the INR slot must exist even when the party
    -- has no INR movements at all, or the split loses it.
    with_seed AS (
        SELECT 'INR'::text AS currency, v_seed AS base_paise, v_seed AS foreign_minor
        UNION ALL
        SELECT cur, base_paise, foreign_minor FROM per_ccy
    ),
    rolled AS (
        SELECT currency,
               SUM(base_paise)::bigint    AS base_paise,
               SUM(foreign_minor)::bigint AS foreign_minor
          FROM with_seed
         GROUP BY currency
    )
    SELECT jsonb_build_object(
               'opening_balance_paise',
               v_seed + COALESCE((SELECT SUM(base_delta) FROM signed), 0),
               'by_currency',
               COALESCE((SELECT jsonb_agg(jsonb_build_object(
                                    'currency',      currency,
                                    'base_paise',    base_paise,
                                    'foreign_minor', foreign_minor)
                                ORDER BY currency)
                           FROM rolled), '[]'::jsonb)
           )
      INTO v_out;

    RETURN v_out;
END
$function$;

CREATE OR REPLACE FUNCTION public.trade_payables_by_supplier_class(
    p_firm   uuid,
    p_client uuid,
    p_dates  date[]
) RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, pg_catalog
AS $fn$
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
        SELECT a.purchase_bill_id AS bill_id, COALESCE(a.applied_on, p.payment_date) AS payment_date, p.is_reversed, p.reversed_on, a.allocated_paise AS off_paise
          FROM payments p
          JOIN public.purchase_payment_allocations a ON a.purchase_payment_id = p.id
         WHERE p.is_reversed OR NOT COALESCE(a.is_voided, false)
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
$fn$;

CREATE OR REPLACE FUNCTION public.gstr9_inward_by_code(
  p_firm_id UUID, p_client_id UUID, p_from DATE, p_to DATE, p_gstin TEXT DEFAULT NULL, p_is_main BOOLEAN DEFAULT TRUE)
RETURNS TABLE (hsn TEXT, unit TEXT, gst_rate_bps INTEGER, quantity NUMERIC, taxable_paise BIGINT, igst_paise BIGINT, cgst_paise BIGINT, sgst_paise BIGINT, cess_paise BIGINT)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, pg_catalog
AS $$
  WITH imports AS (
    SELECT b.id, b.purchase_bill_id
      FROM bills_of_entry b
     WHERE b.firm_id = p_firm_id AND b.client_id = p_client_id AND b.deleted_at IS NULL AND b.status = 'posted' AND p_is_main
       AND EXISTS (SELECT 1 FROM bill_of_entry_lines l WHERE l.bill_of_entry_id = b.id AND l.firm_id = p_firm_id)
  ),
  parts AS (
    -- A bill's own lines, in rupees: a foreign bill's are in its own currency and its header was converted once (`amount_in_rupees`).
    SELECT l.hsn_sac AS hsn, l.unit, l.gst_rate_bps, l.quantity,
           CASE WHEN f.is_foreign AND b.txn_taxable > 0 THEN floor((2 * l.taxable_amount_paise::numeric * b.taxable_amount_paise + b.txn_taxable) / (2 * b.txn_taxable))
                ELSE l.taxable_amount_paise END AS taxable,
           CASE WHEN f.is_foreign AND b.txn_taxable > 0 THEN floor((2 * coalesce(l.igst_paise, 0)::numeric * b.taxable_amount_paise + b.txn_taxable) / (2 * b.txn_taxable))
                ELSE coalesce(l.igst_paise, 0) END AS igst,
           coalesce(l.cgst_paise, 0) AS cgst, coalesce(l.sgst_paise, 0) AS sgst, coalesce(l.cess_paise, 0) AS cess
      FROM purchase_bills b
      JOIN purchase_bill_lines l ON l.bill_id = b.id
      CROSS JOIN LATERAL (SELECT upper(btrim(coalesce(b.txn_currency, 'INR'))) <> 'INR' AS is_foreign) f
     WHERE b.firm_id = p_firm_id AND b.client_id = p_client_id AND b.status IN ('received', 'partially_paid', 'paid') AND NOT coalesce(b.is_opening, FALSE)
       AND b.bill_date BETWEEN p_from AND p_to
       AND (p_gstin IS NULL OR upper(b.registration_gstin) = p_gstin OR (p_is_main AND b.registration_gstin IS NULL))
       AND NOT EXISTS (SELECT 1 FROM imports i WHERE i.purchase_bill_id = b.id)
    UNION ALL
    -- A note is in the currency of its bill, and its lines are read in rupees as the bill's are (migration 1006).
    SELECT l.hsn_sac, l.unit, l.gst_rate_bps, l.quantity,
           CASE WHEN n.txn_currency <> 'INR' AND n.txn_taxable > 0 THEN floor((2 * l.taxable_amount_paise::numeric * n.taxable_amount_paise + n.txn_taxable) / (2 * n.txn_taxable)) ELSE l.taxable_amount_paise END,
           CASE WHEN n.txn_currency <> 'INR' AND n.txn_taxable > 0 THEN floor((2 * coalesce(l.igst_paise, 0)::numeric * n.taxable_amount_paise + n.txn_taxable) / (2 * n.txn_taxable)) ELSE coalesce(l.igst_paise, 0) END,
           CASE WHEN n.txn_currency <> 'INR' AND n.txn_taxable > 0 THEN floor((2 * coalesce(l.cgst_paise, 0)::numeric * n.taxable_amount_paise + n.txn_taxable) / (2 * n.txn_taxable)) ELSE coalesce(l.cgst_paise, 0) END,
           CASE WHEN n.txn_currency <> 'INR' AND n.txn_taxable > 0 THEN floor((2 * coalesce(l.sgst_paise, 0)::numeric * n.taxable_amount_paise + n.txn_taxable) / (2 * n.txn_taxable)) ELSE coalesce(l.sgst_paise, 0) END,
           CASE WHEN n.txn_currency <> 'INR' AND n.txn_taxable > 0 THEN floor((2 * coalesce(l.cess_paise, 0)::numeric * n.taxable_amount_paise + n.txn_taxable) / (2 * n.txn_taxable)) ELSE coalesce(l.cess_paise, 0) END
      FROM purchase_credit_notes n JOIN purchase_credit_note_lines l ON l.credit_note_id = n.id
     WHERE n.firm_id = p_firm_id AND n.client_id = p_client_id AND n.status = 'issued' AND n.credit_note_date BETWEEN p_from AND p_to
       AND (p_gstin IS NULL OR upper(n.registration_gstin) = p_gstin OR (p_is_main AND n.registration_gstin IS NULL))
    UNION ALL
    -- Quantity is reported net of returns (the form's instruction 8).
    SELECT l.hsn_sac, l.unit, l.gst_rate_bps, -l.quantity,
           -(CASE WHEN n.txn_currency <> 'INR' AND n.txn_taxable > 0 THEN floor((2 * l.taxable_amount_paise::numeric * n.taxable_amount_paise + n.txn_taxable) / (2 * n.txn_taxable)) ELSE l.taxable_amount_paise END),
           -(CASE WHEN n.txn_currency <> 'INR' AND n.txn_taxable > 0 THEN floor((2 * coalesce(l.igst_paise, 0)::numeric * n.taxable_amount_paise + n.txn_taxable) / (2 * n.txn_taxable)) ELSE coalesce(l.igst_paise, 0) END),
           -(CASE WHEN n.txn_currency <> 'INR' AND n.txn_taxable > 0 THEN floor((2 * coalesce(l.cgst_paise, 0)::numeric * n.taxable_amount_paise + n.txn_taxable) / (2 * n.txn_taxable)) ELSE coalesce(l.cgst_paise, 0) END),
           -(CASE WHEN n.txn_currency <> 'INR' AND n.txn_taxable > 0 THEN floor((2 * coalesce(l.sgst_paise, 0)::numeric * n.taxable_amount_paise + n.txn_taxable) / (2 * n.txn_taxable)) ELSE coalesce(l.sgst_paise, 0) END),
           -(CASE WHEN n.txn_currency <> 'INR' AND n.txn_taxable > 0 THEN floor((2 * coalesce(l.cess_paise, 0)::numeric * n.taxable_amount_paise + n.txn_taxable) / (2 * n.txn_taxable)) ELSE coalesce(l.cess_paise, 0) END)
      FROM debit_notes n JOIN debit_note_lines l ON l.debit_note_id = n.id
     WHERE n.firm_id = p_firm_id AND n.client_id = p_client_id AND n.status = 'issued' AND n.debit_note_date BETWEEN p_from AND p_to
       AND (p_gstin IS NULL OR upper(n.registration_gstin) = p_gstin OR (p_is_main AND n.registration_gstin IS NULL))
    UNION ALL
    -- The rate is not kept on a Bill of Entry's item, so it is left empty and never worked back from the tax.
    SELECT l.hsn_code, l.uqc, NULL, l.quantity, l.assessable_value_paise, l.igst_paise, 0, 0, l.cess_paise
      FROM imports i JOIN bills_of_entry b ON b.id = i.id JOIN bill_of_entry_lines l ON l.bill_of_entry_id = i.id
     WHERE l.firm_id = p_firm_id AND b.be_date BETWEEN p_from AND p_to
  ), named AS (
    SELECT nullif(btrim(p.hsn), '') AS code, nullif(upper(btrim(p.unit)), '') AS uqc, p.gst_rate_bps::integer AS rate, p.quantity, p.taxable, p.igst, p.cgst, p.sgst, p.cess
      FROM parts p
  )
  SELECT n.code, n.uqc, n.rate, sum(coalesce(n.quantity, 0)), sum(n.taxable)::bigint, sum(n.igst)::bigint, sum(n.cgst)::bigint, sum(n.sgst)::bigint, sum(n.cess)::bigint
    FROM named n
   GROUP BY n.code, n.uqc, n.rate
   ORDER BY n.code COLLATE "C" NULLS LAST, n.uqc COLLATE "C" NULLS LAST, n.rate NULLS LAST;
$$;

COMMIT;
