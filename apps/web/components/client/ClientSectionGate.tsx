"use client";

import type { ReactNode } from "react";
import { usePathname } from "next/navigation";
import { PageHeader } from "@/components/ui/page-header";
import RequestAccess from "@/components/auth/RequestAccess";
import { usePermissions } from "@/lib/auth/AuthContext";
import { missingPairFor, sectionAsked } from "@/lib/workspace/ClientNavContext";
import { PRODUCT_NAME } from "@/lib/brand";

/**
 * A SECTION OF A CLIENT THAT IS NOT THE PERSON'S SAYS SO, WHEREVER THE ADDRESS CAME FROM (POST-A-447).
 *
 * The client menu hides a section whose first read would refuse the person (`CLIENT_SECTIONS`). An address typed, bookmarked or followed from somebody else's
 * link still opened it, and the screen then showed what the server's refusal left behind: "You cannot perform 'read' on 'accounting'", a dash under every total,
 * or "Purchase bill not found" for a bill that exists. This asks the SAME table the menu asks, in the one layout every section shares, so the two cannot
 * disagree, and says what the firm's own gate says for a firm screen (`ScreenAccessGate`), with the same way to ask a Partner for it.
 *
 * Until the permissions are known nothing is withheld, as everywhere else. This is what is SHOWN: the server's `rbac()` is the control.
 */
export function ClientSectionGate({ children }: { children: ReactNode }) {
  const { can, resolved } = usePermissions();
  const { section, inside } = sectionAsked(usePathname());
  const missing = resolved && section ? missingPairFor(section, inside, can) : null;
  if (!missing || !section) return <>{children}</>;
  const [resource, action] = missing;
  return (
    <div className="mx-auto max-w-2xl p-4 sm:p-6" role="status" data-tick-gate={`${resource}:${action}`}>
      <PageHeader
        title={`${section.label} is not part of your access`}
        subtitle={`Your Partner decides which parts of ${PRODUCT_NAME} each person can open.`}
      />
      <p className="mt-4 text-sm text-ps-body">
        Nothing about this client is shown to you here, and that is not the same as there being nothing. If you need this screen, ask for
        it below: a Partner can switch it on for you.
      </p>
      <RequestAccess key={`${resource}:${action}`} resource={resource} action={action} askedFrom={`${section.label} of a client`} />
    </div>
  );
}
