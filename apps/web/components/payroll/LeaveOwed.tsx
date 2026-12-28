"use client";

/** The days of leave somebody is to be paid for on leaving, from the client's leave record (POST-B-154). Nothing is drawn where the client keeps no such leave. */
import { useEffect, useState } from "react";
import { leaveApi, type LeaveOwed as Owed } from "@/lib/api/leave";
import { objectWithLists } from "@/lib/api/shape";
import { daysInWords } from "@/components/payroll/leaveShared";

export function LeaveOwed({ clientId, employeeId, leftOn }: { clientId: string; employeeId: string; leftOn: string }) {
  const [kinds, setKinds] = useState<Owed[]>([]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    setKinds([]); setFailed(false);
    if (!leftOn) return;
    let live = true;
    leaveApi.onLeaving(clientId, employeeId, leftOn)
      .then((res) => {
        const read = objectWithLists<{ kinds: Owed[] }>(res.data, "kinds");
        if (!live) return;
        if (read) setKinds(read.kinds); else setFailed(true);
      })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [clientId, employeeId, leftOn]);
  if (failed) return <p className="text-2xs text-ps-label">The leave record could not be read, so type the days yourself.</p>;
  if (kinds.length === 0) return null;
  return (
    <p className="text-2xs text-ps-label">
      From the leave record: {kinds.map((k) => `${k.kind}, ${k.days === null ? "not known" : daysInWords(k.days)}${k.why ? ` (${k.why.replace(/\.$/, "")})` : ""}`).join("; ")}.
    </p>
  );
}
