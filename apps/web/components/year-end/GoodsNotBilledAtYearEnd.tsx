"use client";

/** Goods that had arrived by the year end and were not billed by it, said where the year is being closed (POST-B-210). The figure is worked out and recorded on Purchases. */
import { useEffect, useState } from "react";
import Link from "next/link";
import { Callout } from "@/components/ui/callout";
import { usePermissions } from "@/lib/auth/AuthContext";
import { api, type NotBilledRead } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { fyRangeFor } from "@/lib/dates/periods";
import { formatPaise } from "@/lib/money/format";

export function GoodsNotBilledAtYearEnd({ clientId, financialYear }: { clientId: string; financialYear?: string }) {
  const { can } = usePermissions();
  const mayRead = can("accounting", "read");
  const [read, setRead] = useState<NotBilledRead | null>(null);
  const [failed, setFailed] = useState(false);
  // A year that is not over yet is not asked about: what will be unbilled on its last day is not known.
  const lastDay = financialYear ? fyRangeFor(financialYear).end : null;
  const yearEnd = lastDay && lastDay <= todayIstISO() ? lastDay : null;

  useEffect(() => {
    if (!mayRead || !clientId || !yearEnd) return;
    let live = true;
    setFailed(false);
    api.purchaseCycle.notBilled(clientId, { as_at: yearEnd, answers: [], rates: {} })
      .then((res) => {
        const got = res.success ? objectWithLists<NotBilledRead>(res.data, "rows", "gaps", "notes", "currencies", "days", "ledgers") : null;
        if (!live) return;
        setRead(got);
        setFailed(!got);
      })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [clientId, mayRead, yearEnd]);

  const where = <Link className="text-link underline-offset-2 hover:underline" href={`/clients/${clientId}/purchases?tab=purchase-cycle&view=unbilled`}>Purchases, Received, not billed</Link>;
  if (failed) return <Callout tone="withheld">Whether goods had arrived and were not billed at the year end could not be read. Look under {where}.</Callout>;
  if (!read || !yearEnd || (!read.rows.length && !read.changed)) return null;
  const standing = read.standing?.total_paise ?? 0;
  if (standing > 0 && !read.changed && !read.gaps.length) {
    return <Callout tone="note" title="Goods received and not billed">{formatPaise(standing)} is recorded as owed on {formatDate(yearEnd)}, under {where}.</Callout>;
  }
  return (
    <Callout tone="attention" title="Goods had arrived by the year end and were not billed">
      <p>{read.rows.length === 1 ? "One delivery is" : `${read.rows.length} deliveries are`} waiting for a bill, {formatPaise(read.total_paise)} at the prices known{read.gaps.length > 0 && ", with some still to be priced"}. {standing > 0 ? `${formatPaise(standing)} is recorded for the day.` : "Nothing is recorded for the day."} See {where}.</p>
    </Callout>
  );
}
