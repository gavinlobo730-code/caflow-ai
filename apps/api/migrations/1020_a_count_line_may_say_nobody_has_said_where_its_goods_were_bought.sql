-- 1020: a stock count line may say that nobody has said where its goods were bought (POST-A-998).
--
-- Units of a shortage that came on no bill recorded here give back the credit at the item's own rate, in integrated tax where they were bought from another State
-- and in central and State tax where they were not (CGST Act s.17(5)(h)). The column was NOT NULL DEFAULT false (migration 387) and no screen ever asked the question, so
-- every such shortage was split as central and State tax on nobody's word. NULL is "not said", and the sheet does not post such a line until it is.
--
-- On a sheet still open a stored false was the default and not an answer, so it is put back to not said. A posted sheet is left as it was posted.
ALTER TABLE public.stock_count_lines ALTER COLUMN itc_reversal_is_interstate DROP NOT NULL;
ALTER TABLE public.stock_count_lines ALTER COLUMN itc_reversal_is_interstate DROP DEFAULT;

UPDATE public.stock_count_lines AS line
   SET itc_reversal_is_interstate = NULL
  FROM public.stock_count_sessions AS sheet
 WHERE sheet.id = line.session_id
   AND sheet.status = 'open'
   AND line.itc_reversal_is_interstate IS FALSE;

COMMENT ON COLUMN public.stock_count_lines.itc_reversal_is_interstate IS
  'Were the units of this shortage that are on no bill bought from another State? NULL: nobody has said, and the line does not post while it matters.';
