"use client";

/** On the client's own pages: the year that ended last neither provides for gratuity nor says why (POST-B-163). It says nothing where the question does not arise,
 *  and nothing where the answer could not be read or is not this person's to read: the year end itself refuses to be finalised, so silence here costs nothing. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { yearEndApi } from "@/lib/api/yearEnd";
import { usePermissions } from "@/lib/auth/AuthContext";
import { Callout } from "@/components/ui/callout";

export function GratuityNotice({ clientId, className }: { clientId: string; className?: string }) {
  const { can } = usePermissions();
  const mayRead = can("year_end", "read");
  const [said, setSaid] = useState<string | null>(null);
  useEffect(() => {
    if (!mayRead || !clientId || clientId === "_placeholder") return;
    let live = true;
    yearEndApi.gratuity.open(clientId)
      .then((res) => { if (live) setSaid(res.success && (res.data?.state === "open" || res.data?.state === "prepared") ? res.data.said : null); })
      .catch(() => { /* a notice that could not be read is not shown; the year end asks the same question itself */ });
    return () => { live = false; };
  }, [clientId, mayRead]);
  if (!said) return null;
  return (
    <Callout tone="problem" className={className}>
      {said} <Link href={`/clients/${clientId}/year-end/`} className="underline">Open the year end</Link>
    </Callout>
  );
}
