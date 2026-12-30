"use client";

import { useEffect, useState } from "react";
import { api, type ApprovalRequest, type ClientSummary } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { askedFor, clientNamed, type ClientAccess } from "@/lib/access/clientRequest";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { AccessChoice } from "@/components/clients/AskForClient";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Modal } from "@/components/ui/modal";

/** A Partner approves a request for a client (POST-B-043): they choose which client it is, until when, and whether the member may change things in it.
 *  The boxes start from what was asked; a client is filled only where exactly one has the name typed. */
export default function GiveClient({ request, onClose, onGiven }: { request: ApprovalRequest; onClose: () => void; onGiven: () => void }) {
  const asked = askedFor(request.payload);
  const [clients, setClients] = useState<ClientSummary[] | null>(null);
  const [clientId, setClientId] = useState("");
  const [access, setAccess] = useState<ClientAccess>(asked.access);
  const [until, setUntil] = useState(asked.until);
  const [error, setError] = useState<string | null>(null);
  const { flight, pending } = useSingleFlight();
  const dates = useDateProblems();
  const typed = asked.clientName;

  useEffect(() => {
    let live = true;
    api.clients.list().then((res) => {
      if (!live) return;
      const rows = res.data?.clients ?? [];
      setClients(rows);
      setClientId(clientNamed(rows, typed));
    }).catch((e) => { if (live) setError(failureSentence(e, "The client list could not be read.", "read")); });
    return () => { live = false; };
  }, [typed]);

  async function give() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!clientId) { setError("Choose the client to give."); return; }
    setError(null);
    try {
      const res = await api.approvals.approve(request.id, { client_id: clientId, ends_on: until || null, access });
      if (!res.success) throw new Error(res.error ?? "The client was not given.");
      onGiven();
    } catch (e) {
      setError(failureSentence(e, "The client was not given."));
    }
  }

  return (
    <Modal title={`Give ${asked.who} a client`} maxWidthClass="max-w-md" onClose={() => { if (!pending) onClose(); }}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={pending}>Cancel</Button>
          <Button size="sm" flight={flight} onClick={give} disabled={!clients}>Give the client</Button>
        </div>
      }>
      <div className="space-y-3 text-sm">
        <p className="text-xs text-ps-body">They wrote: <span className="font-medium text-ps-ink">{typed}</span>.{asked.note ? ` Their note: ${asked.note}` : ""}</p>
        <div>
          <span className="mb-1 block text-xs font-medium text-ps-label">Client</span>
          <ClientLookup clients={clients ?? []} value={clientId} onChange={setClientId} ariaLabel="Client" disabled={!clients} />
          {clients && !clientId && <p className="mt-1 text-xs text-ps-hint">No single client has exactly that name. Choose the one they mean.</p>}
        </div>
        <AccessChoice name="give-access" value={access} onChange={setAccess} />
        <label className="block text-xs font-medium text-ps-label">Last day (leave empty for no end)
          <DateInput className="py-1.5 w-auto" id="give-client-until" aria-label="Last day" value={until} anchor={todayIstISO()} notBefore={todayIstISO()} onChange={(v) => setUntil(v)} onStateChange={dates.watch("until", "Last day")} />
        </label>
        <p className="text-xs text-ps-hint">They are told at once. You can change or end this at any time from Team, under Client Assignments.</p>
        {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}
