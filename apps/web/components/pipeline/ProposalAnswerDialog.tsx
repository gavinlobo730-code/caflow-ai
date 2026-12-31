"use client";

/** The client's answer to a fee proposal, where they gave it by phone or in person and not through the link (POST-A-162). What was
 *  agreed is read from the proposal by the server: this names the option where there are several and never a fee. */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Select } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";
import { api, type Proposal } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { feeWords } from "@/lib/practice/proposalOffer";

export function ProposalAnswerDialog({ proposal, onClose, onSaved }: { proposal: Proposal; onClose: () => void; onSaved: () => void }) {
  const options = proposal.options ?? [];
  const [option, setOption] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();

  async function record(status: "Accepted" | "Rejected") {
    setProblem(null);
    try {
      const res = await api.proposals.recordAnswer(proposal.id, { status, option_id: status === "Accepted" && option ? option : undefined });
      if (!res.success) throw new Error(res.error ?? "The answer was not recorded.");
      onSaved();
    } catch (e) {
      setProblem(failureSentence(e, "The answer was not recorded.", "write"));
    }
  }

  return (
    <Modal title="Record the client's answer" onClose={onClose} maxWidthClass="max-w-md"
      footer={<div className="flex flex-wrap justify-end gap-2">
        <Button variant="outline" onClick={onClose}>Cancel</Button>
        <Button variant="outline" flight={flight} onClick={() => record("Rejected")}>They declined</Button>
        <Button flight={flight} disabled={options.length > 1 && !option} onClick={() => record("Accepted")}>They accepted</Button>
      </div>}>
      <div className="grid gap-3 text-sm text-ps-body">
        <p>For an answer given by phone or in person. The link stops working once an answer is recorded.</p>
        {options.length > 1 && (
          <Field label="What they accepted">
            <Select value={option} onChange={(e) => setOption(e.target.value)}>
              <option value="">Choose the option</option>
              {options.map((o) => <option key={o.id} value={o.id}>{o.name}: {feeWords(o.fee_paise, o.how_often)}</option>)}
            </Select>
          </Field>
        )}
        {problem && <Callout tone="problem">{problem}</Callout>}
      </div>
    </Modal>
  );
}
