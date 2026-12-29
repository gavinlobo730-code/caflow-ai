"use client";

/**
 * How this client's own invoices look, where they ask to be paid, and how the mail that carries one opens (POST-B-207).
 *
 * It reaches this client's sales invoices and their mail, and nothing else. The practice's logo and bank account never appear on them. The bank account is chosen from the
 * client's own accounts on Banking, never typed. Changing any of it asks the branding permission, because it says whom the customer pays.
 */
import { useCallback, useEffect, useState } from "react";
import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { UploadProgress } from "@/components/ui/upload-progress";
import { failureSentence } from "@/lib/api/failureSentence";
import { invoiceLookApi, type InvoiceLook, type InvoiceLookAnswer } from "@/lib/api/invoiceLook";
import { objectWithLists } from "@/lib/api/shape";
import type { UploadProgress as Sent } from "@/lib/api/uploadWithProgress";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";

const BLANK: InvoiceLook = { tagline: null, accent_colour: null, bank_account_id: null, upi_id: null, footer_text: null, mail_opening: null };
const inUse = "Used from now on whenever one of this client's invoices is printed or sent, an earlier one included.";

export default function InvoiceLookPanel({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayChange = can("branding", "write");
  const [data, setData] = useState<InvoiceLookAnswer | null>(null);
  const [draft, setDraft] = useState<InvoiceLook>(BLANK);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [sent, setSent] = useState<Sent | null>(null);
  const { flight } = useSingleFlight();

  const take = useCallback((payload: unknown): boolean => {
    const got = objectWithLists<InvoiceLookAnswer>(payload, "accounts", "fields");
    if (!got) return false;
    setData(got);
    setDraft({ ...BLANK, ...got.look });
    return true;
  }, []);
  const load = useCallback(async () => {
    try {
      const res = await invoiceLookApi.read(clientId);
      if (!res.success || !take(res.data)) throw new Error(res.error ?? "How this client's invoices look could not be read.");
    } catch (e) {
      setProblem(failureSentence(e, "How this client's invoices look could not be read.", "read"));
    }
  }, [clientId, take]);
  useEffect(() => { setData(null); setProblem(null); setNote(null); void load(); }, [load]);

  async function write(ask: () => Promise<{ success: boolean; data?: unknown; error?: string | null }>, said: string) {
    setProblem(null); setNote(null);
    try {
      const res = await ask();
      if (!res.success || !take(res.data)) throw new Error(res.error ?? "That was not saved.");
      setNote(said);
    } catch (e) {
      setProblem(failureSentence(e, "That was not saved.", "write"));
    } finally {
      setSent(null);
    }
  }
  async function sample() {
    setProblem(null);
    try { await invoiceLookApi.sample(clientId); } catch (e) { setProblem(failureSentence(e, "The sample could not be made.", "read")); }
  }
  const set = (key: keyof InvoiceLook) => (e: { target: { value: string } }) => setDraft((d) => ({ ...d, [key]: e.target.value || null }));

  if (!data && !problem) return <LoadingRegion label="Reading how this client's invoices look"><SkeletonText lines={6} /></LoadingRegion>;
  if (!data) return <Callout tone="problem">{problem}</Callout>;
  if (data.practice) return <Callout tone="note">{data.practice}</Callout>;
  return (
    <div className="max-w-3xl space-y-4 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div>
        <h2 className="text-sm font-semibold text-ps-ink">How this client&apos;s invoices look</h2>
        <p className="mt-0.5 text-xs text-ps-label">Printed on this client&apos;s own sales invoices and nowhere else. {inUse}</p>
      </div>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {note && !problem && <p role="status" className="text-sm text-state-ready">{note}</p>}
      {!mayChange && <Callout tone="note">Changing this needs permission to change branding, because it says where the client&apos;s customers pay.</Callout>}

      <fieldset disabled={!mayChange} className="space-y-4">
        <legend className="sr-only">How this client&apos;s invoices look</legend>
        <div className="space-y-2">
          <Field label="Logo" hint="A PNG, JPEG or WebP picture of up to 2 MB. It is printed above the title.">
            <Input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) void write(() => invoiceLookApi.saveLogo(clientId, file, setSent), "The logo is saved.");
            }} />
          </Field>
          <UploadProgress progress={sent} what="the logo" />
          {data.has_logo && (
            <p className="text-xs text-ps-body">A logo is saved.{" "}
              {mayChange && <Button size="sm" variant="link" flight={flight} onClick={() => write(() => invoiceLookApi.removeLogo(clientId), "The logo is removed.")}>Remove it</Button>}
            </p>
          )}
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Line under the title"><Input value={draft.tagline ?? ""} onChange={set("tagline")} maxLength={120} /></Field>
          <Field label="Colour of the title" hint="A # and six digits or letters from A to F. Left blank, it is dark blue."><Input value={draft.accent_colour ?? ""} onChange={set("accent_colour")} maxLength={7} /></Field>
          <Field label="Bank account customers pay into" hint={data.accounts.length ? "One of this client's accounts on Banking." : "Add the client's bank account on Banking first."}>
            <Select value={draft.bank_account_id ?? ""} onChange={set("bank_account_id")}>
              <option value="">None</option>
              {data.accounts.map((a) => <option key={a.id} value={a.id}>{a.label}{a.has_ifsc ? "" : ", no IFSC recorded"}</option>)}
            </Select>
          </Field>
          <Field label="UPI ID"><Input value={draft.upi_id ?? ""} onChange={set("upi_id")} placeholder="acmetraders@okhdfcbank" maxLength={100} /></Field>
        </div>
        {data.account_switched_off && <Callout tone="attention">The bank account chosen here has been switched off on Banking, so no account is printed. Choose another one.</Callout>}
        <Field label="Footer"><Textarea rows={2} value={draft.footer_text ?? ""} onChange={set("footer_text")} maxLength={400} /></Field>
        <Field label="How the mail that carries an invoice opens"
          hint={`Left blank, it opens in the usual words. It can use ${data.fields.map((f) => `{{${f.name}}}`).join(", ")}. The figures, the invoice and the client's name follow it whatever it says.`}>
          <Textarea rows={4} value={draft.mail_opening ?? ""} onChange={set("mail_opening")} maxLength={2000} />
        </Field>
      </fieldset>
      <div className="flex flex-wrap items-center gap-2">
        {mayChange && <Button size="sm" flight={flight} onClick={() => write(() => invoiceLookApi.save(clientId, draft), `Saved. ${inUse}`)}>Save</Button>}
        <Button size="sm" variant="outline" icon={<Download size={12} />} flight={flight} onClick={() => sample()}>See a sample as saved</Button>
      </div>
    </div>
  );
}
