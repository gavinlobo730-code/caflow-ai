-- Migration 922: a record can name the papers kept behind it (POST-A-736 and POST-A-199, the owner's decision of 16 December 2026).
--
-- WHAT WAS MISSING
--
-- A document in the firm's store can be attached to a purchase bill, a supplier's note, a bank line, a manual journal and, since migration 876, a sales
-- invoice. The owner asked for it wherever a CA needs the paper behind an entry: the other sales documents, receipts and payments, the customer and
-- supplier records, fixed assets, recorded challans and employee records. A task needs it for the same reason, and a task template has nowhere to
-- keep the checklist each of its tasks begins with.
--
-- WHAT THIS DOES
--
-- `attachments` on twelve tables, in the shape 876 gave the sales invoice and 259 the bank line: a list of {name, url} or {name, document_id}, at most
-- twenty, validated by domain/attachments.py. A stored file is named by its document id and never by a signed link, which expires. An empty list is "nothing
-- attached". It is never part of a tax, a return or a posting.
--
-- `task_templates.checklist`: the lines a task made from the template begins with, at most fifty.
--
-- Nothing reads any of them yet. No existing row changes in meaning, and each table keeps the policies and grants it has.

BEGIN;

ALTER TABLE public.sales_quotations ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.sales_quotations DROP CONSTRAINT IF EXISTS sales_quotations_attachments_is_a_short_list;
ALTER TABLE public.sales_quotations ADD CONSTRAINT sales_quotations_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.sales_quotations VALIDATE CONSTRAINT sales_quotations_attachments_is_a_short_list;

ALTER TABLE public.sales_orders ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.sales_orders DROP CONSTRAINT IF EXISTS sales_orders_attachments_is_a_short_list;
ALTER TABLE public.sales_orders ADD CONSTRAINT sales_orders_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.sales_orders VALIDATE CONSTRAINT sales_orders_attachments_is_a_short_list;

ALTER TABLE public.credit_notes ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.credit_notes DROP CONSTRAINT IF EXISTS credit_notes_attachments_is_a_short_list;
ALTER TABLE public.credit_notes ADD CONSTRAINT credit_notes_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.credit_notes VALIDATE CONSTRAINT credit_notes_attachments_is_a_short_list;

ALTER TABLE public.sales_debit_notes ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.sales_debit_notes DROP CONSTRAINT IF EXISTS sales_debit_notes_attachments_is_a_short_list;
ALTER TABLE public.sales_debit_notes ADD CONSTRAINT sales_debit_notes_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.sales_debit_notes VALIDATE CONSTRAINT sales_debit_notes_attachments_is_a_short_list;

ALTER TABLE public.receipts ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.receipts DROP CONSTRAINT IF EXISTS receipts_attachments_is_a_short_list;
ALTER TABLE public.receipts ADD CONSTRAINT receipts_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.receipts VALIDATE CONSTRAINT receipts_attachments_is_a_short_list;

ALTER TABLE public.purchase_payments ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.purchase_payments DROP CONSTRAINT IF EXISTS purchase_payments_attachments_is_a_short_list;
ALTER TABLE public.purchase_payments ADD CONSTRAINT purchase_payments_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.purchase_payments VALIDATE CONSTRAINT purchase_payments_attachments_is_a_short_list;

ALTER TABLE public.customers ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.customers DROP CONSTRAINT IF EXISTS customers_attachments_is_a_short_list;
ALTER TABLE public.customers ADD CONSTRAINT customers_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.customers VALIDATE CONSTRAINT customers_attachments_is_a_short_list;

ALTER TABLE public.vendors ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_attachments_is_a_short_list;
ALTER TABLE public.vendors ADD CONSTRAINT vendors_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.vendors VALIDATE CONSTRAINT vendors_attachments_is_a_short_list;

ALTER TABLE public.fixed_assets ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_attachments_is_a_short_list;
ALTER TABLE public.fixed_assets ADD CONSTRAINT fixed_assets_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.fixed_assets VALIDATE CONSTRAINT fixed_assets_attachments_is_a_short_list;

ALTER TABLE public.tds_challans ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.tds_challans DROP CONSTRAINT IF EXISTS tds_challans_attachments_is_a_short_list;
ALTER TABLE public.tds_challans ADD CONSTRAINT tds_challans_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.tds_challans VALIDATE CONSTRAINT tds_challans_attachments_is_a_short_list;

ALTER TABLE public.payroll_employees ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_attachments_is_a_short_list;
ALTER TABLE public.payroll_employees ADD CONSTRAINT payroll_employees_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.payroll_employees VALIDATE CONSTRAINT payroll_employees_attachments_is_a_short_list;

ALTER TABLE public.tasks ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.tasks DROP CONSTRAINT IF EXISTS tasks_attachments_is_a_short_list;
ALTER TABLE public.tasks ADD CONSTRAINT tasks_attachments_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END) NOT VALID;
ALTER TABLE public.tasks VALIDATE CONSTRAINT tasks_attachments_is_a_short_list;

ALTER TABLE public.task_templates ADD COLUMN IF NOT EXISTS checklist JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.task_templates DROP CONSTRAINT IF EXISTS task_templates_checklist_is_a_short_list;
ALTER TABLE public.task_templates ADD CONSTRAINT task_templates_checklist_is_a_short_list CHECK (
  CASE WHEN jsonb_typeof(checklist) = 'array' THEN jsonb_array_length(checklist) <= 50 ELSE false END) NOT VALID;
ALTER TABLE public.task_templates VALIDATE CONSTRAINT task_templates_checklist_is_a_short_list;

COMMENT ON COLUMN public.sales_quotations.attachments IS 'POST-A-736, migration 922. Documents kept with a quotation: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.sales_orders.attachments IS 'POST-A-736, migration 922. Documents kept with a sales order: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.credit_notes.attachments IS 'POST-A-736, migration 922. Documents kept with a credit note to a customer: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.sales_debit_notes.attachments IS 'POST-A-736, migration 922. Documents kept with a debit note to a customer: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.receipts.attachments IS 'POST-A-736, migration 922. Documents kept with a customer receipt: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.purchase_payments.attachments IS 'POST-A-736, migration 922. Documents kept with a supplier payment: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.customers.attachments IS 'POST-A-736, migration 922. Documents kept with a customer: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.vendors.attachments IS 'POST-A-736, migration 922. Documents kept with a supplier: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.fixed_assets.attachments IS 'POST-A-736, migration 922. Documents kept with a fixed asset: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.tds_challans.attachments IS 'POST-A-736, migration 922. Documents kept with a recorded TDS challan: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.payroll_employees.attachments IS 'POST-A-736, migration 922. Documents kept with an employee: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.tasks.attachments IS 'POST-A-736, migration 922. Documents kept with a task: a list of {name, url} or {name, document_id}, validated by domain/attachments.py.';
COMMENT ON COLUMN public.task_templates.checklist IS 'POST-A-199, migration 922. The checklist lines a task made from the template begins with.';

COMMIT;
