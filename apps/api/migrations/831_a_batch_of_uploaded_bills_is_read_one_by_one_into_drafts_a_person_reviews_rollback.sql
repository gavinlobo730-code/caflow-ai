-- Rollback of 831: the batch bill upload queue. The drafts it made are ordinary draft bills and stay.
DROP TABLE IF EXISTS public.bill_upload_items;
