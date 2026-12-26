# What GSTN's own offline tools wrote, 26-12-2026 (IST)

Three files the government's tools produced, not this product, for made-up companies. `tests/test_the_gst_departments_own_tools_took_our_files.py`
holds the product's own files to them.

**`gstr1-every-table.json`, `gstr1-every-amendment.json`**: the Returns Offline Tool V3.2.4 (`gst_offline_tool.zip`, the SHA-256 beginning
`f0a7d6f6`), unpacked from its installer and run here as the web application it is, with no network. Our file was zipped under the name the portal
gives a download (`returns_<date>_R1_<GSTIN>_offline.json`), because the tool opens only a zip and reads the form and the GSTIN off the name. It
showed each table with its tax, and "Generate file" wrote these. The tool's `hash`, which is the word "hash", is left out.

**`gstr3b.json`**: the GSTR-3B Excel utility V5.8 (`GSTR3B_Excel_Utility_V5.8.xlsm`, the SHA-256 beginning `e7d2f3f5`), run in LibreOffice 24.2,
again with no network. The utility opens no file: the figures were typed in its boxes, its own `ValidateJson` answered "Validation Successful" and its
own `CreateJson` wrote this. Two Windows objects it asks for do not exist here and were stood in for: the file writer (the same text, to our file)
and the pattern test on the GSTIN (the utility's own pattern, asked in Python). MsgBox was recorded rather than shown. Microsoft Excel was not used.

The same two runs took every month of four demo companies that had anything to declare: 44 GSTR-1 files opened and generated again with every value the same, and 48 GSTR-3B returns
validated and written with every value the same.

**What a pass is worth.** The utility refuses: a GSTIN one character short, IGST in Table 3.2 above that in 3.1(a), and a reversal below nil were each
turned away in words, with no file written. The Returns Offline Tool asks nothing of a file it opens that we could find: a customer's
GSTIN that cannot exist, a rate of 17%, an invoice number of 26 characters and an invoice with no tax line were each opened and generated again
without a word. So its pass is a pass of layout and arithmetic. Neither is the portal, and only the portal accepts a return.
