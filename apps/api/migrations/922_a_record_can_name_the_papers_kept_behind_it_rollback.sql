-- Rollback of migration 922. The list of attachments goes with the column; the documents themselves stay in the store.
BEGIN;
ALTER TABLE public.sales_quotations DROP CONSTRAINT IF EXISTS sales_quotations_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.sales_orders DROP CONSTRAINT IF EXISTS sales_orders_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.credit_notes DROP CONSTRAINT IF EXISTS credit_notes_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.sales_debit_notes DROP CONSTRAINT IF EXISTS sales_debit_notes_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.receipts DROP CONSTRAINT IF EXISTS receipts_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.purchase_payments DROP CONSTRAINT IF EXISTS purchase_payments_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.customers DROP CONSTRAINT IF EXISTS customers_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.tds_challans DROP CONSTRAINT IF EXISTS tds_challans_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.tasks DROP CONSTRAINT IF EXISTS tasks_attachments_is_a_short_list, DROP COLUMN IF EXISTS attachments;
ALTER TABLE public.task_templates DROP CONSTRAINT IF EXISTS task_templates_checklist_is_a_short_list, DROP COLUMN IF EXISTS checklist;
COMMIT;
