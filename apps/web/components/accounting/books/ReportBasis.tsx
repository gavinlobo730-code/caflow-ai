"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { cachedReport, reportKey } from "@/lib/accounting/reportCache";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { toast } from "@/components/ui/use-toast";

/**
 * Accrual or cash: the one switch the Trial Balance, Profit and Loss, Balance Sheet, exports and analysis share (POST-B-187).
 *
 * The address holds a choice made for one look (`?basis=cash`), so a link and a saved report keep it. Where it holds none the report opens
 * on the client's own default, which the server keeps with what must be said when that client is shown on cash. `ready` is false until the
 * default is known, and nothing is loaded before then: a report must not draw itself on one basis and redraw on the other.
 */
export type Basis = "accrual" | "cash";
export interface BasisDefault { default_basis: Basis; is_chosen: boolean; cash_notes: string[] }

export interface ReportBasisValue {
  basis: Basis;
  ready: boolean;
  /** Set in the address, so it outranks the default. */
  fromAddress: boolean;
  choose: (b: Basis) => void;
  clientId: string;
  /** Null when it could not be read. */
  own: BasisDefault | null;
  setOwn: (d: BasisDefault) => void;
}

const isBasis = (v: unknown): v is Basis => v === "accrual" || v === "cash";

export function useReportBasis(clientId: string): ReportBasisValue {
  const params = useSearchParams();
  const router = useRouter();
  const named = params.get("basis");
  const fromAddress = isBasis(named);
  const [read, setRead] = useState<{ client: string; own: BasisDefault | null } | null>(null);

  useEffect(() => {
    if (!clientId || clientId === "_placeholder") return;
    let mine = true;
    cachedReport(reportKey([clientId, "report-basis"]), () => api.accounting.reportBasis(clientId))
      .then((res) => {
        const own = (res as { success?: boolean; data?: BasisDefault | null } | null)?.data ?? null;
        if (mine) setRead({ client: clientId, own: own && isBasis(own.default_basis) ? own : null });
      })
      .catch(() => { if (mine) setRead({ client: clientId, own: null }); });
    return () => { mine = false; };
  }, [clientId]);

  const own = read?.client === clientId ? read.own : null;
  const choose = useCallback((b: Basis) => {
    const next = new URLSearchParams(params.toString());
    next.set("basis", b);
    router.replace(`?${next.toString()}`, { scroll: false });
  }, [params, router]);
  const setOwn = useCallback((d: BasisDefault) => setRead({ client: clientId, own: d }), [clientId]);
  return {
    basis: fromAddress ? named : own?.default_basis ?? "accrual",
    ready: fromAddress || read?.client === clientId,
    fromAddress, choose, clientId, own, setOwn,
  };
}

const NAME: Record<Basis, string> = { accrual: "Accrual", cash: "Cash" };

export function ReportBasisSwitch({ value }: { value: ReportBasisValue }) {
  return (
    <div role="group" aria-label="Basis" className="flex rounded border border-ps-border overflow-hidden text-xs">
      {(["accrual", "cash"] as const).map((b, i) => (
        <button key={b} type="button" aria-pressed={value.ready && value.basis === b} onClick={() => value.choose(b)}
          className={`px-3 py-1 font-medium transition-colors ${i ? "border-l border-ps-border" : ""} ${value.ready && value.basis === b ? "bg-brand-dark text-white" : "bg-white text-ps-label hover:bg-ps-bg"}`}>
          {NAME[b]}
        </button>
      ))}
    </div>
  );
}

/** Under the switch: what a cash view is and what the server says of this client on it, and the offer to open on this basis from now on. */
export function ReportBasisNote({ value, leavesOut }: { value: ReportBasisValue; leavesOut?: string }) {
  const { can, resolved } = usePermissions();
  const [busy, setBusy] = useState(false);
  const { basis, own, clientId, ready } = value;
  if (!ready) return null;
  const offer = own !== null && own.default_basis !== basis && resolved && can("accounting", "write");

  const makeDefault = async () => {
    setBusy(true);
    try {
      const res = await api.accounting.setReportBasis(clientId, basis);
      if (!res.success || !res.data) throw new Error(res.error ?? "");
      value.setOwn(res.data);
      await cachedReport(reportKey([clientId, "report-basis"]), async () => res, { force: true });
      toast({ title: `This client's reports now open on ${basis}` });
    } catch (e) {
      toast({ title: "The default was not changed", description: failureSentence(e, "Try again.", "write"), variant: "destructive" });
    } finally {
      setBusy(false);
    }
  };

  // On accrual from the address there is nothing the missing answer would have said.
  const unread = own === null && (basis === "cash" || !value.fromAddress);
  if (basis === "accrual" && !offer && !unread) return null;
  return (
    <div className={`rounded border px-3 py-2 text-xs space-y-1 ${basis === "cash" ? "bg-state-attention-surface border-state-attention-border text-state-attention" : "bg-ps-bg border-ps-border text-ps-label"}`}>
      {basis === "cash" && (
        <p>
          Cash basis: income is counted when it is collected and expenses when they are paid.{leavesOut ? ` ${leavesOut}` : ""} The books stay on
          accrual and no GST or income-tax return is changed.
        </p>
      )}
      {basis === "cash" && (own?.cash_notes ?? []).map((note) => <p key={note}>{note}</p>)}
      {unread && (
        <p role="status">
          {value.fromAddress ? "What applies to this client's cash view" : "Which basis this client's reports open on"} could not be read
          {value.fromAddress ? "." : ", so accrual is shown."} Reload to try again.
        </p>
      )}
      {offer && (
        <p className="print:hidden">
          This client&apos;s reports open on {own.default_basis}.{" "}
          <Button variant="plain" size="none" onClick={makeDefault} disabled={busy} className="font-medium underline underline-offset-2">
            {`Open on ${basis} from now on`}
          </Button>
        </p>
      )}
    </div>
  );
}
