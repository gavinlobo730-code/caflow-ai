"use client";

/**
 * PaperPdfButton: saves a credit note, a debit note or a delivery challan as the paper that is given out (POST-A-922).
 *
 * Shown on an ISSUED document only: the server refuses a draft in words. The page and what it must say are the server's (`services/note_pdf_service`, CGST Rule 53(1A);
 * `services/challan_pdf_service`, Rule 55); a refusal is shown here, beside the button that was pressed.
 */
import { useState } from "react";
import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { failureSentence } from "@/lib/api/failureSentence";

export function PaperPdfButton({ save, label = "PDF" }: { save: () => Promise<unknown>; label?: string }) {
  const [problem, setProblem] = useState<string | null>(null);
  async function press() {
    setProblem(null);
    try { await save(); } catch (e) { setProblem(failureSentence(e, "The PDF could not be made.", "read")); }
  }
  return (
    <>
      <Button variant="plain" size="none" icon={<Download size={12} />} onClick={press}
        className="text-xs px-3 py-1.5 rounded-lg border flex items-center gap-1 disabled:opacity-60 border-ps-border text-ps-label hover:bg-ps-bg">
        {label}
      </Button>
      {problem && <p role="alert" className="basis-full text-2xs text-state-problem">{problem}</p>}
    </>
  );
}
