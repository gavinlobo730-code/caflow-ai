"use client";

/**
 * The sales ledger a line posts to (POST-B-177): the client's income ledgers, read once when something needs them, and the picker the
 * invoice line and the product form share.
 *
 * The server settles the ledger when the document is saved (`apps/api/services/income_ledger.py`): the line's own, else its item's, else
 * the client's Sales ledger. So an empty box is an answer and not a gap, and what is shown here is only what somebody chose.
 */
import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api/index";
import { arrayOrEmpty } from "@/lib/api/shape";
import { AccountLookup, type AccountLike } from "@/components/lookups/AccountLookup";

type LedgerRow = AccountLike & { is_active?: boolean | null };

export interface IncomeLedgers { ledgers: AccountLike[]; unread: boolean; read: boolean }

/** The client's active income ledgers, its own and the firm's shared ones. Asked for only once `wanted` is true. */
export function useIncomeLedgers(clientId: string, wanted: boolean): IncomeLedgers {
  const [rows, setRows] = useState<{ of: string; ledgers: AccountLike[]; unread: boolean } | null>(null);
  const have = rows?.of === clientId;
  useEffect(() => {
    if (!wanted || have || !clientId || clientId === "_placeholder") return;
    let live = true;
    api.productionRuns.accounts(clientId)
      .then((r) => {
        if (!live) return;
        if (!r.success) { setRows({ of: clientId, ledgers: [], unread: true }); return; }
        const ledgers = arrayOrEmpty<LedgerRow>(r.data).filter((a) => a.account_type === "Revenue" && a.is_active !== false);
        setRows({ of: clientId, ledgers, unread: false });
      })
      .catch(() => { if (live) setRows({ of: clientId, ledgers: [], unread: true }); });
    return () => { live = false; };
  }, [clientId, wanted, have]);
  return useMemo(() => ({ ledgers: have ? rows.ledgers : [], unread: have && rows.unread, read: have && !rows.unread }), [have, rows]);
}

/** Said beside the picker when the chart could not be read, so an empty list is never taken for "this client has no income ledgers". */
export function IncomeLedgersUnread({ of: { unread } }: { of: IncomeLedgers }) {
  if (!unread) return null;
  return <p className="mt-1 text-2xs text-state-problem" role="status">The client&apos;s income ledgers could not be read. Reload the page to choose one.</p>;
}

export function IncomeLedgerPicker({ from, value, onChange, ariaLabel, placeholder, disabled, size = "sm" }: {
  from: IncomeLedgers;
  value: string;
  onChange: (id: string) => void;
  ariaLabel: string;
  placeholder: string;
  disabled?: boolean;
  size?: "sm" | "md";
}) {
  // A ledger that is chosen and cannot be named is said to be so: the box must not read as one nobody has filled in.
  const unnamed = value && !from.ledgers.some((a) => a.id === value);
  const says = !unnamed ? placeholder : from.unread ? "Ledger not read" : from.read ? "Not an active income ledger" : "Reading the ledgers…";
  return (
    <AccountLookup accounts={from.ledgers} value={value} onChange={onChange} size={size} clearable disabled={disabled} placeholder={says}
      ariaLabel={ariaLabel} />
  );
}
