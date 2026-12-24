-- Migration 884: a line of an invoice, a bill or a note records the order it was typed in (POST-A-801).
--
-- ====================================================================================================================================
-- WHAT WAS WRONG
-- ====================================================================================================================================
-- Four of the six document line tables have had a `sort_order` column since they were made (050, 210), and nothing has ever written it: every
-- line holds 0. The invoice screen, the printed invoice and the GSTR-1 working all sort on it, which is a sort on a tie, so the lines come
-- back in the order the database happens to keep them. That is the order they were typed in until one of them is updated, because Postgres
-- writes an updated row in a new place, beside the old one only where the page has room: filling in a unit on an issued invoice could move
-- that line to the end. The other two tables, `debit_note_lines` (145) and `purchase_credit_note_lines` (210), have no such column at all.
--
-- ====================================================================================================================================
-- WHAT THIS DOES
-- ====================================================================================================================================
-- The database numbers each line as it is written. The column's default is the next value of one sequence, so the lines of a document rise in
-- the order the statement names them, whichever of the doors writes them: the invoice and bill routes insert the rows themselves, a note's
-- first save goes through `numbered_document_atomic`, a later save through `replace_draft_document_lines`, and four services write drafts of
-- their own. None of them names the column, so none of them changes, and a door added later is numbered without being told to be. An update
-- does not touch it. The number says nothing but the order, and it rises across documents: 1 to n within one is not promised.
--
-- The lines already written are numbered 1 to n within their document, in the order they are shown in now. Each document is asked for its
-- lines by the very query the screens and the pages use, because "the order the rows are kept in" is not one thing: a row updated in its own
-- page is found through the index where it always was, and by a scan of the table at the end. The sequence starts above any such number. No
-- amount, rate or description is read or written.
--
-- The user triggers are put aside for that one statement: they judge an edit by a person (a line of an issued document, an order's billed
-- quantity), and a number that says where a line stands is neither.
--
-- Rollback: 884_..._rollback.sql puts the default 0 back on the four, drops the column from the two, and drops the sequence. Idempotent.
-- Nothing here transmits anything to a portal.

BEGIN;

CREATE SEQUENCE IF NOT EXISTS public.document_line_order_seq AS integer START WITH 1000001;
COMMENT ON SEQUENCE public.document_line_order_seq IS
  'The next place for a line of a sales invoice, purchase bill, credit note or debit note, taken as the line is written (migration 884).';
-- The API writes the lines (migration 563 took the write from the signed-in role), and a default is worked out with the writer's rights.
REVOKE ALL ON SEQUENCE public.document_line_order_seq FROM PUBLIC, anon, authenticated;
GRANT USAGE ON SEQUENCE public.document_line_order_seq TO service_role;

ALTER TABLE public.debit_note_lines ADD COLUMN IF NOT EXISTS sort_order integer NOT NULL DEFAULT 0;
ALTER TABLE public.purchase_credit_note_lines ADD COLUMN IF NOT EXISTS sort_order integer NOT NULL DEFAULT 0;

DO $$
DECLARE
    t   record;
    doc uuid;
BEGIN
    FOR t IN SELECT * FROM (VALUES
        ('client_sales_invoice_lines', 'sales_invoice_id'),
        ('purchase_bill_lines',        'bill_id'),
        ('credit_note_lines',          'credit_note_id'),
        ('debit_note_lines',           'debit_note_id'),
        ('sales_debit_note_lines',     'debit_note_id'),
        ('purchase_credit_note_lines', 'credit_note_id')) AS v(lines, parent)
    LOOP
        EXECUTE format('ALTER TABLE public.%I DISABLE TRIGGER USER', t.lines);
        FOR doc IN EXECUTE format('SELECT DISTINCT %2$I FROM public.%1$I WHERE sort_order = 0', t.lines, t.parent)
        LOOP
            EXECUTE format(
                'UPDATE public.%1$I AS l SET sort_order = shown.place '
                '  FROM (SELECT id, row_number() OVER () AS place '
                '          FROM (SELECT id FROM public.%1$I WHERE %2$I = $1 ORDER BY sort_order) AS lines) AS shown '
                ' WHERE shown.id = l.id', t.lines, t.parent) USING doc;
        END LOOP;
        EXECUTE format('ALTER TABLE public.%I ENABLE TRIGGER USER', t.lines);
        EXECUTE format('ALTER TABLE public.%I ALTER COLUMN sort_order SET DEFAULT nextval(''public.document_line_order_seq'')', t.lines);
        EXECUTE format('COMMENT ON COLUMN public.%I.sort_order IS %L', t.lines,
            'Where the line stands on its document: lines are shown in rising order. Taken from a sequence as the line is written (migration 884).');
    END LOOP;
END
$$;

COMMIT;
